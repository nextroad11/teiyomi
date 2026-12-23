"""新モデル v5（M_blend ＋ tenkai_blend ＋ 直前7日の動的校正 ＋ 高EVのスリッページ）の共通部品。

本番の予想（docs/index.html・scraper/train.py）とは別。train_v5.py・shadow_v5.py・eval_v5.py から使う。
リークを入れないための決まり：
  - 特徴量は train.py の build と同じ式。ただし build が全期間で先に数える「決まり手の全体の割合・2・3着に残る割合」
    （aPL・aPW・zp23）は、学習の締切日より前のレースだけで数える。
  - 予測（締切前）に使う特徴量のコースは、必ず展示の進入。学習の行は本番の進入（train.py と同じ）。
  - その日の成績の積み上げは、レースが終わった後にだけ足す（場ごとにレース番号の順）。
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import zlib
import base64
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

import train as T  # 既存の train.py は読むだけ（関数を借りる）。書き換えない

FEATS = list(T.FEATS)
PLUS = ["tw_c2", "ws_c3", "ws_c6", "wave_c1", "a1xA"]
PERMS = T.PERMS
KEYS = [f"{a + 1}-{b + 1}-{c + 1}" for a, b, c in PERMS]
KI = {k: i for i, k in enumerate(KEYS)}
KM3, INK, ZAN_K, PTS, CADJ, MF_K, MA_K, CLS = T.KM3, T.INK, T.ZAN_K, T.PTS, T.CADJ, T.MF_K, T.MA_K, T.CLS
KMN = ["逃げ", "差し", "まくり", "まくり差し", "その他"]
BANDS = (10, 30, 100)  # <10 / 10〜30 / 30〜100 / 100以上
DIRS = ['北', '北北東', '北東', '東北東', '東', '東南東', '南東', '南南東', '南', '南南西', '南西', '西南西', '西', '西北西', '北西', '北北西']
OFF = {1: 5, 2: 7, 3: 11, 4: 12, 5: 0, 6: 4, 7: 2, 8: 0, 9: 15, 10: 5, 11: 4, 12: 4, 13: 1, 14: 6, 15: 14, 16: 4, 17: 2, 18: 14, 19: 2, 20: 1, 21: 8, 22: 9, 23: 3, 24: 10}


def wind_code(jcd, compass, speed):
    """bcast.py の wind_code と同じ（bcast を読み込むと requests が要るので写した）"""
    if speed == 0 or compass == "無風":
        return 17
    if compass in DIRS:
        return (DIRS.index(compass) + OFF[jcd]) % 16 + 1
    return None


def rid(r):
    return f"{r['date']}-{r['jcd']:02d}-{r['rno']:02d}"


def band(o):
    return np.where(o < BANDS[0], 0, np.where(o < BANDS[1], 1, np.where(o < BANDS[2], 2, 3)))


def ok_courses(boats):
    cs = [b.get("course") for b in boats]
    return all(c in range(1, 7) for c in cs) and len(set(cs)) == 6


# ============================================================ 特徴量（train.build と同じ式）
class Builder:
    """train.build の中身を「1レースずつ」に分けたもの。feats() は状態を変えない。update() で結果を足す。"""

    def __init__(self, prepass_races, renew):
        self.renew = renew
        okr = [r for r in prepass_races if ok_courses(r["boats"]) and 1 in {b["finish"] for b in r["boats"] if b.get("finish")}]
        tot = np.zeros(5); totw = np.zeros((6, 4)); zb = np.zeros((6, 2))
        for r in okr:
            km = r.get("kimarite"); f1 = [b for b in r["boats"] if b.get("finish") == 1][0]; wc = f1["course"]
            tot[0] += 1
            if wc != 1:
                tot[1 + KM3.index(km) if km in KM3 else 4] += 1
            for b in r["boats"]:
                totw[b["course"] - 1][0] += 1
                if b.get("finish") == 1 and km in KM3:
                    totw[b["course"] - 1][1 + KM3.index(km)] += 1
                if b is not f1:
                    zb[b["course"] - 1] += [1, b.get("finish") in (2, 3)]
        self.aPL = tot[1:4] / max(tot[0], 1)
        self.aPW = np.clip(totw[:, 1:] / np.maximum(totw[:, :1], 1), 1e-4, 1)
        self.zp23 = zb[:, 1] / np.maximum(zb[:, 0], 1)
        self.n_prepass = len(okr)
        self.st_hist, self.f_dates, self.cw, self.recent, self.motorf, self.mh = {}, {}, {}, {}, {}, {}
        self.alose, self.awin, self.zacc = {}, {}, {}

    def _arate(self, a, n, p):
        return (a + INK * p) / (n + INK)

    def feats(self, r, boats, ori):
        """boats: 6艇（course は使いたい進入）。ori: オリジナル展示（train.py と同じ形）。返り値 dict（状態は変えない）"""
        d = dt.datetime.strptime(r["date"], "%Y%m%d").date()
        exs = [b.get("exTime") for b in boats]
        ex_ok = all(e and 6.0 <= e <= 7.8 for e in exs)
        ex_mean = float(np.mean(exs)) if ex_ok else None
        x = np.zeros((6, len(FEATS))); fflag = np.zeros(6); stz = np.zeros(6); crs = np.zeros(6, dtype=int)
        of = T.ori_feats(ori)
        for i, b in enumerate(boats):
            nat = b["natWin"] or 5.0
            loc = b["locWin"] if b["locWin"] and b["locWin"] > 0 else nat
            m2 = b["motor2"] if b["motor2"] and b["motor2"] > 0 else 33.0
            b2 = b["boat2"] if b["boat2"] and b["boat2"] > 0 else 33.0
            hist = self.st_hist.get(b["toban"], [])[-30:]
            st_avg = (sum(hist) + 0.16 * 3) / (len(hist) + 3)
            ex = -np.clip((exs[i] - ex_mean) / 0.07, -2.5, 2.5) if ex_ok else 0.0
            c = b.get("course") if b.get("course") in range(1, 7) else b["waku"]
            fs, rs_ = self.mh.get(T.motor_key(self.renew, r["jcd"], r["date"], b["motor"]), ([], []))
            cwv = self.cw.get(b["toban"])
            v = {"skill": (nat - 5.5) / 1.2, "local": (loc - nat) / 1.2, "motor": (m2 - 35) / 8, "boat": (b2 - 33) / 6,
                 "st": -np.clip((st_avg - 0.16) / 0.025, -2.5, 2.5), "ex": ex,
                 "cwin": T.cwin_of(cwv[c - 1] if cwv else [0, 0], c), "form": T.form_of(self.recent.get(b["toban"], [])[-10:], 3),
                 "mform": T.form_of(self.motorf.get(f'{r["jcd"]}-{b["motor"]}', [])[-20:], 5),
                 "mfoot": sum(fs) / (len(fs) + MF_K), "madj": sum(rs_) / (len(rs_) + MA_K) / 2,
                 "olap": of[b["waku"] - 1][0], "oturn": of[b["waku"] - 1][1], "ostr": of[b["waku"] - 1][2],
                 "nozoki": 0.0, "wall": 0.0, "dash": 0.0, "asa": 0.0, "amk": 0.0, "ams": 0.0, "av1": 0.0}
            x[i] = [v[k] for k in FEATS]
            stz[i] = v["st"]; crs[i] = c - 1
            fflag[i] = 1.0 if any((d - fd).days <= 180 for fd in self.f_dates.get(b["toban"], [])) else 0.0
        if len(set(crs.tolist())) == 6:
            byc = np.zeros(6); byc[crs] = stz
            for i in range(6):
                c = crs[i]
                x[i, FEATS.index("nozoki")] = np.clip(stz[i] - byc[c - 1], -4, 4) if c > 0 else 0.0
                x[i, FEATS.index("wall")] = np.clip(stz[i] - byc[1], -4, 4) if c == 0 else 0.0
                x[i, FEATS.index("dash")] = np.clip(stz[i] - byc[:3].mean(), -4, 4) if c >= 3 else 0.0
        if ok_courses(boats):
            c1b = [b for b in boats if b["course"] == 1][0]; l = self.alose.get(c1b["toban"], np.zeros(5))
            V = np.log(np.clip([self._arate(l[1 + j], l[0], self.aPL[j]) for j in range(3)], 1e-4, 1) / np.clip(self.aPL, 1e-4, 1))
            for i, b in enumerate(boats):
                c = b["course"]
                if c == 1:
                    x[i, FEATS.index("av1")] = np.clip(-V.mean(), -6, 6)
                else:
                    w_ = self.awin.get(b["toban"], np.zeros((6, 4)))[c - 1]
                    A = np.log(np.clip([self._arate(w_[1 + j], w_[0], self.aPW[c - 1][j]) for j in range(3)], 1e-4, 1) / self.aPW[c - 1])
                    for j, k in enumerate(("asa", "amk", "ams")):
                        x[i, FEATS.index(k)] = np.clip(A[j] + V[j], -6, 6)
        zan = np.array([self.zacc.get(b["toban"], [0.0, 0])[0] / (self.zacc.get(b["toban"], [0.0, 0])[1] + ZAN_K) * 3 for b in boats])
        return {"x": x, "f": fflag, "zan": zan, "course": crs.copy()}

    def update(self, r):
        """終わったレースの結果を足す（本番の進入・着順。train.build の更新と同じ）"""
        boats = r["boats"]; d = dt.datetime.strptime(r["date"], "%Y%m%d").date()
        fin = {b["finish"] for b in boats if b.get("finish")}
        ok = ok_courses(boats) and 1 in fin
        if ok:
            c1b = [b for b in boats if b["course"] == 1][0]
            l = self.alose.setdefault(c1b["toban"], np.zeros(5))
            wc = [b["course"] for b in boats if b.get("finish") == 1][0]; km = r.get("kimarite")
            l[0] += 1
            if wc != 1:
                l[1 + KM3.index(km) if km in KM3 else 4] += 1
            for b in boats:
                w_ = self.awin.setdefault(b["toban"], np.zeros((6, 4)))[b["course"] - 1]; w_[0] += 1
                if b.get("finish") == 1 and km in KM3:
                    w_[1 + KM3.index(km)] += 1
            for b in boats:
                if b.get("finish") != 1:
                    a_ = self.zacc.setdefault(b["toban"], [0.0, 0]); a_[0] += (b.get("finish") in (2, 3)) - self.zp23[b["course"] - 1]; a_[1] += 1
        exs = [b.get("exTime") for b in boats]
        ex_ok = all(e and 6.0 <= e <= 7.8 for e in exs); ex_mean = float(np.mean(exs)) if ex_ok else None
        of = T.ori_feats(T.ORI.get(r["date"], {}).get(f'{r["jcd"]:02d}-{r["rno"]:02d}') if r.get("_ori") is None else r["_ori"])
        has = [ex_ok] + [bool(np.any(of[:, g] != 0)) for g in range(3)]
        for i, b in enumerate(boats):
            comp = ([-np.clip((exs[i] - ex_mean) / 0.07, -2.5, 2.5)] if ex_ok else []) + [of[i, g] for g in range(3) if has[g + 1]]
            mk = T.motor_key(self.renew, r["jcd"], r["date"], b["motor"]); m = self.mh.setdefault(mk, ([], []))
            if comp:
                m[0].append(float(np.mean(comp)))
            c0 = b.get("course") if b.get("course") in range(1, 7) else b["waku"]
            if b.get("finish") in PTS and b.get("natWin"):
                m[1].append(PTS[b["finish"]] - b["natWin"] - CADJ[c0])
        for b in boats:
            t = b["toban"]
            if b.get("flying"):
                self.f_dates.setdefault(t, []).append(d)
            elif b.get("st") is not None and 0 <= b["st"] <= 0.6:
                self.st_hist[t] = (self.st_hist.get(t, []) + [b["st"]])[-30:]
            c, fin_b = b.get("course"), b.get("finish")
            if c in range(1, 7) and (fin_b or str(b.get("code", "")).startswith(("F", "L", "S"))):
                cwv = self.cw.setdefault(t, [[0, 0] for _ in range(6)]); cwv[c - 1][1] += 1
                if fin_b == 1:
                    cwv[c - 1][0] += 1
            if fin_b:
                self.recent[t] = (self.recent.get(t, []) + [fin_b])[-10:]
                k = f'{r["jcd"]}-{b["motor"]}'
                self.motorf[k] = (self.motorf.get(k, []) + [fin_b])[-20:]


def race_extra(r, before):
    """風・波（直前情報があればそれ、無ければ過去データの値）と、1号艇の級・ほかのA級の数"""
    bf = before or {}
    if bf.get("windDir") is not None or bf.get("windSpeed") is not None:
        nd, v, wave = bf.get("windDir"), bf.get("windSpeed"), bf.get("wave")
    else:
        v = r.get("windSpeed"); nd = wind_code(r["jcd"], r.get("windDir"), v) if v is not None else None; wave = r.get("wave")
    t = ws = 0.0
    if v is not None and nd and 1 <= nd <= 16:
        t = v * np.sin((nd - 1) * np.pi / 8); ws = v
    bs = sorted(r["boats"], key=lambda b: b["waku"])
    nA = sum(1 for b in bs if b["waku"] != 1 and str(b.get("cls", "")).startswith("A"))
    a1 = (bs[0].get("cls") == "A1") * nA if bs[0]["waku"] == 1 else 0
    return t, ws, wave or 0, a1


def x5_of(course0, t, ws, wave, a1):
    c = np.asarray(course0) + 1
    return np.stack([t * (c == 2), ws * (c == 3), ws * (c == 6), wave * (c == 1), a1 * (c == 1)], 1).astype(float)


def km_label(km):
    return 0 if km == "逃げ" else 1 if km == "差し" else 2 if km == "まくり" else 3 if km == "まくり差し" else 4


def stack_rows(rows):
    k = ["x", "f", "zan", "course", "x5"]
    D = {n: np.stack([r[n] for r in rows]) for n in k}
    D["venue"] = np.array([r["jcd"] - 1 for r in rows])
    for n in ("w1", "w2", "w3", "km"):
        D[n] = np.array([r.get(n, -1) for r in rows])
    D["tw"] = np.array([r["tw"] for r in rows]); D["ws"] = np.array([r["ws"] for r in rows])
    D["id"] = [r["id"] for r in rows]; D["date"] = np.array([r["id"][:8] for r in rows])
    return D


def subset(D, m):
    return {k: (v[m] if isinstance(v, np.ndarray) else [v[i] for i in np.where(m)[0]]) for k, v in D.items()}


# ============================================================ モデル
def softmax(L):
    L = L - L.max(1, keepdims=True); E = np.exp(L); return E / E.sum(1, keepdims=True)


def lsm(L):
    return L - T.logsumexp(L, 1)[:, None]


def fit_long(D):
    """M1_plus：train.py の fit_win（lam=2.0）に5特徴量を足したもの。標準化は学習の行で"""
    X = D["x5"]; mu = X.reshape(-1, 5).mean(0); sd = X.reshape(-1, 5).std(0); sd[sd == 0] = 1
    Dt = dict(D); Dt["x"] = np.concatenate([D["x"], (X - mu) / sd], 2)
    old = T.FEATS
    T.FEATS = FEATS + PLUS
    try:
        A, beta, g = T.fit_win(Dt, 2.0)
    finally:
        T.FEATS = old
    place, kPl = T.fit_place(Dt, beta)
    return {"A": A, "beta": beta, "g": g, "place": place, "kPl": kPl, "mu": mu, "sd": sd}


def long_pred(M, D):
    x = np.concatenate([D["x"], (D["x5"] - M["mu"]) / M["sd"]], 2); s = x @ M["beta"]
    lnb = M["A"] - T.logsumexp(M["A"], 1)[:, None]
    Lw = lnb[D["venue"][:, None], D["course"]] + s + M["g"] * D["f"]
    Lp = np.log(M["place"])[D["course"]] + M["kPl"] * s
    return lsm(Lw), Lp, s


KMF = ["ex", "olap", "oturn", "ostr", "st", "nozoki", "dash", "asa", "amk", "ams"]
NKF = 12


def km_x(D):
    x = D["x"][:, :, [FEATS.index(k) for k in KMF]]
    tw = np.repeat(D["tw"][:, None], 6, 1)[:, :, None]; ws = np.repeat(D["ws"][:, None], 6, 1)[:, :, None]
    return np.concatenate([x, tw, ws], 2)


def km_logits(th, C, X):
    A = th[:30].reshape(6, 5); Th = th[30:].reshape(3, NKF)
    L = A[C].copy(); L[:, 1:4] += X @ Th.T
    mask = np.ones((len(C), 5), bool); mask[C == 0, 1:4] = False; mask[C > 0, 0] = False
    L[~mask] = -np.inf
    return L


def fit_km(D):
    w1 = D["w1"]; R0 = len(w1); C = D["course"][np.arange(R0), w1]
    X = km_x(D)[np.arange(R0), w1]; mu = X.mean(0); sd = X.std(0); sd[sd == 0] = 1; X = (X - mu) / sd
    y = D["km"]; ok = ~(((C == 0) & (y >= 1) & (y <= 3)) | ((C > 0) & (y == 0)))
    C, X, y = C[ok], X[ok], y[ok]; R = len(y); oh = np.zeros((R, 5)); oh[np.arange(R), y] = 1

    def f(th):
        L = km_logits(th, C, X); m = np.isfinite(L); Lm = np.where(m, L, -1e30); lse = T.logsumexp(Lm, 1)
        P = np.where(m, np.exp(Lm - lse[:, None]), 0); nll = -(Lm[np.arange(R), y] - lse).sum() + (th[30:] ** 2).sum()
        G = P - oh; gA = np.zeros((6, 5)); np.add.at(gA, C, G); gT = G[:, 1:4].T @ X
        return nll, np.concatenate([gA.ravel(), gT.ravel() + 2 * th[30:]])
    th = minimize(f, np.zeros(30 + 3 * NKF), jac=True, method="L-BFGS-B", options={"maxiter": 3000}).x
    return {"th": th, "mu": mu, "sd": sd}


def km_pred(K, D):
    X = (km_x(D) - K["mu"]) / K["sd"]; C = D["course"]; R = len(C); out = np.zeros((R, 6, 5))
    for i in range(6):
        L = km_logits(K["th"], C[:, i], X[:, i]); m = np.isfinite(L); Lm = np.where(m, L, -1e30)
        out[:, i] = np.where(m, np.exp(Lm - T.logsumexp(Lm, 1)[:, None]), 0)
    return out


NP = 36 * 3 + 2 + 4 + 5 * 36 * 2


def unpack(p):
    return (p[:36].reshape(6, 6), p[36:72].reshape(6, 6), p[72:108].reshape(6, 6), p[108:110], p[110:114],
            p[114:294].reshape(5, 6, 6), p[294:474].reshape(5, 6, 6))


def fit_tkm(M, D, lamD, p0=None):
    """tenkai_km：fit_tenkai の形に、決まり手ごとの差 D2・D3 を足し、L2（lamD）で0へ縮める"""
    ok = (D["w2"] >= 0) & (D["w3"] >= 0); D = subset(D, ok)
    w1, w2, w3 = D["w1"], D["w2"], D["w3"]; _, Lp, s = long_pred(M, D)
    Ci = D["course"]; Z = D["zan"]; R = len(w1); ar = np.arange(R)
    c1 = Ci[ar, w1]; c2 = Ci[ar, w2]; m = D["km"]; I1 = (Ci == 0) * 1.0; S1 = s * I1; Z1 = Z * I1
    oh2 = np.zeros((R, 6)); oh2[ar, w2] = 1; oh3 = np.zeros((R, 6)); oh3[ar, w3] = 1
    cc1 = np.repeat(c1[:, None], 6, 1); cc2 = np.repeat(c2[:, None], 6, 1); mm = np.repeat(m[:, None], 6, 1)

    def f(p):
        B2, B3, C3, kz, e, D2, D3 = unpack(p)
        L2 = Lp + kz[0] * Z + B2[c1[:, None], Ci] + D2[m[:, None], c1[:, None], Ci] + e[0] * S1 + e[2] * Z1; L2[ar, w1] = -np.inf
        L3 = Lp + kz[1] * Z + B3[c1[:, None], Ci] + C3[c2[:, None], Ci] + D3[m[:, None], c1[:, None], Ci] + e[1] * S1 + e[3] * Z1
        L3[ar, w1] = -np.inf; L3[ar, w2] = -np.inf
        l2 = T.logsumexp(L2, 1); l3 = T.logsumexp(L3, 1)
        nll = -((L2[ar, w2] - l2) + (L3[ar, w3] - l3)).sum() + 1e-3 * R * (p[:108] ** 2).sum() + lamD * (p[114:] ** 2).sum()
        G2 = np.exp(L2 - l2[:, None]) - oh2; G3 = np.exp(L3 - l3[:, None]) - oh3
        g = np.zeros(NP); gB2 = np.zeros((6, 6)); gB3 = np.zeros((6, 6)); gC3 = np.zeros((6, 6)); gD2 = np.zeros((5, 6, 6)); gD3 = np.zeros((5, 6, 6))
        np.add.at(gB2, (cc1, Ci), G2); np.add.at(gB3, (cc1, Ci), G3); np.add.at(gC3, (cc2, Ci), G3)
        np.add.at(gD2, (mm, cc1, Ci), G2); np.add.at(gD3, (mm, cc1, Ci), G3)
        g[:36] = gB2.ravel(); g[36:72] = gB3.ravel(); g[72:108] = gC3.ravel()
        g[108] = (G2 * Z).sum(); g[109] = (G3 * Z).sum(); g[110] = (G2 * S1).sum(); g[111] = (G3 * S1).sum()
        g[112] = (G2 * Z1).sum(); g[113] = (G3 * Z1).sum(); g[114:294] = gD2.ravel(); g[294:] = gD3.ravel()
        g[:108] += 2e-3 * R * p[:108]; g[114:] += 2 * lamD * p[114:]
        return nll, g
    return minimize(f, np.zeros(NP) if p0 is None else p0, jac=True, method="L-BFGS-B", options={"maxiter": 3000}).x


def cond_tkm(p, M, K, D):
    """P(2着,3着 | 1着) を決まり手で混ぜたもの (R,120)"""
    B2, B3, C3, kz, e, D2, D3 = unpack(p); _, Lp, s = long_pred(M, D)
    Ci = D["course"]; Z = D["zan"]; R = len(Ci); I1 = (Ci == 0) * 1.0; S1 = s * I1; Z1 = Z * I1
    PK = km_pred(K, D); out = np.zeros((R, 120))
    for i in range(6):
        ci = Ci[:, i]
        for mk in range(5):
            w = PK[:, i, mk]
            if not w.any():
                continue
            L2 = Lp + kz[0] * Z + B2[ci[:, None], Ci] + D2[mk][ci[:, None], Ci] + e[0] * S1 + e[2] * Z1; L2[:, i] = -np.inf
            P2 = np.exp(L2 - T.logsumexp(L2, 1)[:, None])
            for n, (a, b, c) in enumerate(PERMS):
                if a != i:
                    continue
                cj = Ci[:, b]
                L3 = Lp + kz[1] * Z + B3[ci[:, None], Ci] + C3[cj[:, None], Ci] + D3[mk][ci[:, None], Ci] + e[1] * S1 + e[3] * Z1
                L3[:, i] = -np.inf; L3[:, b] = -np.inf
                out[:, n] += w * P2[:, b] * np.exp(L3[:, c] - T.logsumexp(L3, 1))
    return out


def market(O):
    """O: (R,120) 締切前オッズ → 市場の3連単確率と1着確率"""
    Q = 1 / O; Q = Q / Q.sum(1, keepdims=True); P1 = np.zeros((len(O), 6))
    for n, (a, b, c) in enumerate(PERMS):
        P1[:, a] += Q[:, n]
    return Q, P1


def cond_of(Q):
    den = np.zeros_like(Q)
    for a in range(6):
        cols = PERMS[:, 0] == a; den[:, cols] = Q[:, cols].sum(1, keepdims=True)
    return Q / den


def blend23(Cm, Ck, u):
    L = u[0] * np.log(np.clip(Cm, 1e-12, 1)) + u[1] * np.log(np.clip(Ck, 1e-12, 1)); out = np.zeros_like(L)
    for a in range(6):
        cols = PERMS[:, 0] == a; Ls = L[:, cols]; out[:, cols] = np.exp(Ls - T.logsumexp(Ls, 1)[:, None])
    return out


def fit_u(Cm, Ck, y3):
    first = PERMS[y3, 0]

    def f(u):
        L = u[0] * np.log(np.clip(Cm, 1e-12, 1)) + u[1] * np.log(np.clip(Ck, 1e-12, 1)); out = 0.0
        for a in range(6):
            cols = np.where(PERMS[:, 0] == a)[0]; Ls = L[:, cols]; ls = T.logsumexp(Ls, 1); sel = first == a
            if sel.any():
                out -= (Ls[sel, np.searchsorted(cols, y3[sel])] - ls[sel]).sum()
        return out
    return minimize(f, [0.5, 0.5], method="L-BFGS-B").x


def fit_tau(Q, y3):
    def f(t):
        L = t[0] * np.log(Q); L = L - T.logsumexp(L, 1)[:, None]; return -L[np.arange(len(y3)), y3].sum()
    return float(minimize(f, [1.0], method="L-BFGS-B").x[0])


def clogit_fit(X, y, lam, off, pen_mask):
    R, K, F = X.shape; Z = np.concatenate([off[:, :, None], X], 2); oh = np.zeros((R, K)); oh[np.arange(R), y] = 1

    def f(w):
        L = Z @ w; L = L - L.max(1, keepdims=True); lse = np.log(np.exp(L).sum(1))
        nll = -(L[np.arange(R), y] - lse).sum() + lam * (w[pen_mask] ** 2).sum()
        P = np.exp(L - lse[:, None]); g = np.einsum("rk,rkf->f", P - oh, Z); g[pen_mask] += 2 * lam * w[pen_mask]
        return nll, g
    return minimize(f, np.zeros(Z.shape[2]), jac=True, method="L-BFGS-B", options={"maxiter": 2000}).x


AF = [FEATS.index(k) for k in ("ex", "madj", "olap", "amk")]


def stack_X(LA, D, use):
    return np.concatenate([LA[:, :, None]] + ([D["x"][:, :, AF]] if use else []), 2)


def stack_fit(OFFm, LA, D, y, use):
    X = stack_X(LA, D, use); pm = np.ones(X.shape[2] + 1, bool); pm[:2] = False
    return clogit_fit(X, y, 30.0 if use else 0.0, OFFm, pm)


def stack_pred(w, OFFm, LA, D, use):
    Z = np.concatenate([OFFm[:, :, None], stack_X(LA, D, use)], 2); return softmax(Z @ w)


def tri_from(P1, Cn):
    return P1[:, PERMS[:, 0]] * Cn


def fit_cal(P, O, y):
    Bd = band(O); R = len(y)

    def f(w):
        z = w[0] * np.log(np.clip(P, 1e-12, 1)) + np.concatenate([w[1:], [0]])[Bd]; z = z - T.logsumexp(z, 1)[:, None]
        return -z[np.arange(R), y].sum()
    return minimize(f, [1, 0, 0, 0], method="L-BFGS-B").x


def cal(P, O, w):
    z = np.asarray(w[0]) * np.log(np.clip(P, 1e-12, 1)) + np.concatenate([np.asarray(w[1:]), [0]])[band(O)]
    return np.exp(z - T.logsumexp(z, 1)[:, None])


S_MIN_N = 100          # 帯の目がこれより少ないときは、全帯まとめた中央値を使う
S_CLIP = (0.5, 1.0)    # 期待値を上げる向きには使わない（1.0 まで）。極端に下げない（0.5 から）


def s_high(Pc, O, F):
    """p_cal×締切前オッズ ≥1.0 の目だけの「確定÷締切前」の中央値（帯ごと）。F: 確定オッズ (R,120)、無いレースは nan"""
    m = np.isfinite(F[:, 0]); r = F[m] / O[m]; b = band(O[m]); hi = (Pc[m] * O[m]) >= 1.0
    pooled = r[hi]; pm = float(np.median(pooled)) if len(pooled) >= S_MIN_N else 1.0
    out, n = [], []
    for k in range(4):
        v = r[(b == k) & hi]; n.append(int(len(v)))
        out.append(float(np.median(v)) if len(v) >= S_MIN_N else pm)
    raw = list(out)
    return [float(np.clip(x, *S_CLIP)) for x in out], n, raw


# ============================================================ 買い目（シャドーの記録用。事前に決めた形）
def r100(x):
    return int(np.floor(x / 100 + 0.5)) * 100


def capscale(st, per=2000, tot=12000):
    st = {k: min(v, per) for k, v in st.items() if v >= 100}; s = sum(st.values())
    if s > tot:
        st = {k: int(v * tot / s / 100) * 100 for k, v in st.items()}; st = {k: v for k, v in st.items() if v >= 100}
    return st or None


def shadow_bets(p, O, sh, lo=15, hi=100, ths=(1.15, 1.25)):
    """p: 校正後の120通り、O: 締切前オッズ、sh: s_highEV（帯ごと）→ {th: {P1,P2,P4}}"""
    ev = p * O * np.asarray(sh)[band(O)]; out = {}
    for th in ths:
        j = np.where((O >= lo) & (O < hi) & (ev >= th))[0]
        if not len(j):
            out[str(th)] = None; continue
        ks = [KEYS[a] for a in j]
        P1 = {k: 1000 for k in ks}
        P2 = capscale({KEYS[a]: max(100, r100(30000 / O[a])) for a in j})
        I = sum(1 / O[a] for a in j); P4 = {KEYS[a]: max(100, int(12000 / I / O[a] / 100) * 100) for a in j}
        out[str(th)] = {"P1": P1, "P2": P2, "P4": P4}
    return out


def toku2b(r, day_races):
    """特別戦（番組条件だけ）：一般・G3、江戸川以外、その場その日の A1 割合 <0.5、1号艇A1、ほかにA級3艇以上"""
    bs = sorted(r.get("boats") or [], key=lambda b: b["waku"])
    if len(bs) != 6 or r.get("grade") not in ("ippan", "G3", "G3b") or r["jcd"] == 3:
        return False
    L = [b for x in day_races if x["jcd"] == r["jcd"] for b in (x.get("boats") or [])]
    if not L or sum(b.get("cls") == "A1" for b in L) / len(L) >= 0.5:
        return False
    return bs[0].get("cls") == "A1" and sum(1 for b in bs[1:] if str(b.get("cls", "")).startswith("A")) >= 3


# ============================================================ 保存（既存と同じ PBKDF2＋AES-GCM、中身は zlib で縮める）
def pack(obj, key):
    import crypt
    raw = zlib.compress(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode(), 9)
    box = crypt.encrypt_bytes(key, raw); box["z"] = 1
    return box


def unpack_box(box, key):
    import crypt
    raw = crypt.decrypt_bytes(key, box)
    return json.loads(zlib.decompress(raw) if box.get("z") else raw)


def model_to_json(m):
    def cv(v):
        if isinstance(v, np.ndarray):
            return v.tolist()
        if isinstance(v, dict):
            return {k: cv(x) for k, x in v.items()}
        if isinstance(v, (np.floating, np.integer)):
            return v.item()
        return v
    return cv(m)


def model_from_json(m):
    out = dict(m)
    for k in ("long", "km"):
        out[k] = {a: (np.array(b) if isinstance(b, list) else b) for a, b in m[k].items()}
    for k in ("tkm", "wS", "u", "cal", "s_high"):
        out[k] = np.array(m[k])
    return out


def predict(model, D, O):
    """D: 予測の行（展示の進入）、O: 締切前オッズ (R,120) → p1_blend (R,6)・p3_cal (R,120)"""
    M = model["long"]; Lw, _, _ = long_pred(M, D)
    Q, P1 = market(O); OFFm = np.log(P1 + 1e-4)
    PB = stack_pred(model["wS"], OFFm, Lw, D, model["stack_alpha"])
    Ck = cond_tkm(model["tkm"], M, model["km"], D)
    C5 = blend23(cond_of(Q), Ck, model["u"])
    P3 = cal(tri_from(PB, C5), O, model["cal"])
    return PB, P3
