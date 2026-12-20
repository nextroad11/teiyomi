"""実験（本番には使わない）：①3・4コースにAIが1着40%以上を付けたときの信じすぎ ②3コースがまくり屋のときの4・5コースの1着。
事前の書き残し：audit_logs/prereg/20261220_overconf_makuri.md。出すのは数字だけ。"""
import sys, json, types
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))
import train as T
from train import *
root = Path(sys.argv[1]); out = sys.argv[2]
races = T.load(root); rows = T.build(races); D = T.stack(rows)
dates = np.array([r["date"] for r in rows]); ud = np.unique(dates)
cut_val, cut_test = ud[int(len(ud) * 0.70)], ud[int(len(ud) * 0.85)]
tr, va, te = dates < cut_val, (dates >= cut_val) & (dates < cut_test), dates >= cut_test
def fit_all(m):
    Dt = subset(D, m)
    A, beta, g = fit_win(Dt)
    place, kPl = fit_place(Dt, beta)
    lnbase = A - logsumexp(A, 1)[:, None]
    lnplace = np.log(place)
    th, c0 = fit_market(Dt, lnbase, lnplace)
    s_ = Dt["x"] @ beta
    TK = fit_tenkai(Dt, lnplace[Dt["course"]] + kPl * s_, s_)
    return dict(A=A, beta=beta, g=g, place=place, kPl=kPl, lnbase=lnbase, lnplace=lnplace, th=th, c0=c0, TK=TK)

def predict(M, Dx):
    s = Dx["x"] @ M["beta"]
    Lw = M["lnbase"][Dx["venue"][:, None], Dx["course"]] + s + M["g"] * Dx["f"]
    Lp = M["lnplace"][Dx["course"]] + M["kPl"] * s
    PA = tri_probs_t(Lw, Lp, Dx["course"], M["TK"], Dx["zan"], s)
    mw, mp = market_logits(Dx, M["lnbase"], M["lnplace"], M["th"])
    PM = tri_probs(mw, mp)
    win = np.exp(Lw - logsumexp(Lw, 1)[:, None])
    return PA, PM, win

M = fit_all(tr)
def p1(Dx):
    PA, PM, win = predict(M, Dx)
    P = np.asarray(PA).reshape(len(Dx["w1"]), -1)
    return P, win
def wilson(k, n):
    if n == 0: return [None, None]
    p = k / n; z = 1.96; c = (p + z*z/(2*n)) / (1 + z*z/n); h = z*np.sqrt(p*(1-p)/n + z*z/(4*n*n)) / (1 + z*z/n); return [float(c-h), float(c+h)]
res = {"rows": int(len(rows)), "dates": [str(ud[0]), str(cut_val), str(cut_test), str(ud[-1])], "n": [int(tr.sum()), int(va.sum()), int(te.sum())]}
Dv, Dt = T.subset(D, va), T.subset(D, te)
PAv, PMv, Wv = predict(M, Dv); PAt, PMt, Wt = predict(M, Dt)
def first_marg(PA, n):
    PA = np.asarray(PA)
    if PA.ndim == 2 and PA.shape[1] == 120:
        perms = [tuple(x) for x in T.PERMS]
        m = np.zeros((n, 6))
        for c, (i, j, k) in enumerate(perms): m[:, i] += PA[:, c]
        return m
    if PA.ndim == 4: return PA.sum((2, 3))
    raise SystemExit("PA の形が想定外 %s" % (PA.shape,))
Fv, Ft = first_marg(PAv, len(Dv["w1"])), first_marg(PAt, len(Dt["w1"]))
res["shapePA"] = list(np.asarray(PAt).shape)
for name, Pv, Pt in (("tri", Fv, Ft), ("win", Wv, Wt)):
    R = {}
    for c in (2, 3):  # course index 2=3コース, 3=4コース
        def sel(Dx, P):
            m = (Dx["course"] == c) & (P >= 0.40); return m
        mv = sel(Dv, Pv); yv = (np.arange(6)[None, :] == Dv["w1"][:, None])
        ratio = float(yv[mv].mean() / Pv[mv].mean()) if mv.sum() else None
        mt = sel(Dt, Pt); yt = (np.arange(6)[None, :] == Dt["w1"][:, None])
        n = int(mt.sum()); k = int(yt[mt].sum()); ai = float(Pt[mt].mean()) if n else None
        R[f"c{c+1}"] = {"val_n": int(mv.sum()), "val_ai": float(Pv[mv].mean()) if mv.sum() else None, "val_act": float(yv[mv].mean()) if mv.sum() else None, "ratio": ratio,
                         "test_n": n, "test_ai": ai, "test_act": k / n if n else None, "ci": wilson(k, n), "test_ai_cal": float(np.minimum(Pt[mt] * ratio, 0.99).mean()) if (n and ratio) else None}
    res["q1_" + name] = R
# ② まくり屋
ia = T.FEATS.index("amk")
Dtr = T.subset(D, tr)
amk3_tr = Dtr["x"][Dtr["course"] == 2][:, ia]
th = float(np.percentile(amk3_tr, 75))
def amk3(Dx):
    m = Dx["course"] == 2; v = np.full(len(Dx["w1"]), np.nan); r_, w_ = np.where(m); v[r_] = Dx["x"][r_, w_, ia]; return v
a3 = amk3(Dt); yt = (np.arange(6)[None, :] == Dt["w1"][:, None])
R2 = {"th": th}
for lab, mk in (("makuriya", a3 >= th), ("other", a3 < th)):
    for c in (3, 4):
        m = (Dt["course"] == c) & mk[:, None]
        n = int(m.sum()); k = int(yt[m].sum())
        R2[f"{lab}_c{c+1}"] = {"n": n, "ai_tri": float(Ft[m].mean()), "ai_win": float(Wt[m].mean()), "act": k / n, "ci": wilson(k, n)}
res["q2"] = R2
json.dump(res, open(out, "w"), ensure_ascii=False)
print("実験おわり", res["n"], res["dates"])
