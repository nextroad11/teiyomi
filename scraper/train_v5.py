"""新モデル v5 の学習（本番の train.py とは別。train.py の出力・挙動は変えない）。

  python scraper/train_v5.py --data data            # その日（日本時間）の分がもうあれば何もしない
  python scraper/train_v5.py --data data --force    # 作り直す
  python scraper/train_v5.py --data data --date 20261223   # その日の朝に作るはずだったものを作る（ドライラン用）

作るもの（合言葉で暗号化。予想の中身なので平文は残さない）：
  data/enc/model_v5.json      … 長期モデル（M1_plus・決まり手・tenkai_km）と、直前7日で決めた市場統合・校正・スリッページ
  data/enc/model_v5_meta.json … 作った日だけ（平文。学習結果は入れない）
ログ（公開）には、件数・時間・成否だけを出す。重み・成績は出さない。

手順（その日を R とする）
  1. 学習用の行：R の前日までの全 history（本番の進入）。基礎の割合（決まり手の全体の割合など）も R より前のレースだけで数える。
  2. 直前7日（締切前オッズのある日）の検証：その7日より前で学んだ長期モデルで、7日のレースを「展示の進入」で予測し、
     M_blend の重み・2・3着ブレンド u・市場温度 τ（参考）・校正・s_highEV を決める。決まり手の差の L2 もここで選ぶ。
  3. 本番用：R の前日までで長期モデルを学び直し、2. の値と一緒に保存する。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import train as T  # noqa: E402
import v5_core as V  # noqa: E402

VERSION = "v5.0"


def jst_today():
    return (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=9)).strftime("%Y%m%d")


def load_day(root, d, _c={}):
    if d not in _c:
        f = root / f"{d}.json"
        _c[d] = {r["id"]: r for r in json.loads(f.read_text(encoding="utf-8")).get("races", [])} if f.exists() else {}
    return _c[d]


def load_odds(root, d, _c={}):
    if d not in _c:
        f = root / "odds" / f"{d}.json"
        _c[d] = json.loads(f.read_text(encoding="utf-8")).get("races", {}) if f.exists() else {}
    return _c[d]


def full120(o):
    return o is not None and all((o.get(k) or 0) > 0 for k in V.KEYS)


def ex_boats(r, day):
    """展示の進入に置き換えた6艇（無ければ None）"""
    q = day.get(V.rid(r)); bb = ((q or {}).get("before") or {}).get("boats") or {}
    ex = {w: (bb.get(str(w)) or {}).get("course") for w in range(1, 7)}
    if any(v is None for v in ex.values()) or len(set(ex.values())) != 6:
        return None
    return [dict(b, course=int(ex[b["waku"]])) for b in r["boats"]]


def make_row(B, r, boats, ori, before, finished=True):
    f = B.feats(r, boats, ori)
    t, ws, wave, a1 = V.race_extra(r, before)
    row = dict(f, id=V.rid(r), jcd=r["jcd"], tw=t, ws=ws, x5=V.x5_of(f["course"], t, ws, wave, a1))
    if finished:
        fin = {b["finish"]: b["waku"] - 1 for b in r["boats"] if b.get("finish")}
        row.update(w1=fin[1], w2=fin.get(2, -1), w3=fin.get(3, -1), km=V.km_label(r.get("kimarite") or ""))
    return row


def build_pass(races, root, cutoff, pred_dates):
    """cutoff より前のレースで基礎の割合を数え、cutoff より前の全レースを順に足していく。
    学習の行（本番の進入・終わったレース）と、pred_dates のレースの予測の行（展示の進入、同じ状態から）を返す"""
    B = V.Builder([r for r in races if r["date"] < cutoff], T.renew_dates([r for r in races if r["date"] < cutoff]))
    tr, pr = [], []
    for r in races:
        if r["date"] >= cutoff:
            break
        fin = {b["finish"] for b in r["boats"] if b.get("finish")}
        ori = T.ORI.get(r["date"], {}).get(f'{r["jcd"]:02d}-{r["rno"]:02d}')
        day = load_day(root, r["date"]) if r["date"] >= "20261105" else {}
        q = day.get(V.rid(r)) or {}
        if V.ok_courses(r["boats"]) and 1 in fin:
            tr.append(make_row(B, r, r["boats"], ori, q.get("before")))
            if r["date"] in pred_dates:
                eb = ex_boats(r, day)
                if eb is not None:
                    pr.append(make_row(B, r, eb, (q.get("before") or {}).get("ori") or ori, q.get("before")))
        B.update(r)
    return B, tr, pr


def odds_mat(root, ids, kind="pre"):
    O = np.full((len(ids), 120), np.nan)
    for n, i in enumerate(ids):
        e = load_odds(root, i[:8]).get(i) or {}; o = (e.get(kind) or {}).get("o")
        if full120(o):
            O[n] = [o[k] for k in V.KEYS]
    return O


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data"); ap.add_argument("--date"); ap.add_argument("--force", action="store_true")
    ap.add_argument("--out"); ap.add_argument("--plain", help="ドライラン用：暗号化しないで書く先（リポジトリの外に）")
    a = ap.parse_args(); root = Path(a.data); R = a.date or jst_today()
    out = Path(a.out) if a.out else root / "enc" / "model_v5.json"; meta_f = out.with_name("model_v5_meta.json")
    if not a.force and meta_f.exists():
        try:
            if json.loads(meta_f.read_text()).get("date") == R:
                print(f"v5：{R} の分は作成済み（--force で作り直し）"); return 0
        except Exception:
            pass
    pw = os.environ.get("APP_PASS")
    if not pw and not a.plain:
        print("v5：APP_PASS が無いので作らない"); return 0
    t0 = time.time()
    races = T.load(root)  # T.ORI（オリジナル展示）もここで読まれる
    races = [r for r in races if r["date"] < R]
    pre_dates = sorted({d for d in (f.stem for f in (root / "odds").glob("2*.json")) if d < R})
    val = []
    for d in reversed(pre_dates):
        od = load_odds(root, d)
        if sum(1 for e in od.values() if full120((e.get("pre") or {}).get("o"))) >= 50:
            val.append(d)
        if len(val) == 7:
            break
    val = sorted(val)
    if len(val) < 7:
        print("v5：締切前オッズのある日が7日に足りない"); return 0
    VS = val[0]
    # ---- 検証（その7日より前で学ぶ）
    _, trV, _ = build_pass(races, root, VS, set())
    # 7日の予測の行：成績の積み上げは各レースの直前まで、基礎の割合は VS より前だけ、コースは展示の進入
    prV = rebase_pred(races, root, VS, set(val))
    DtrV = V.stack_rows(trV)
    MV = V.fit_long(DtrV); KV = V.fit_km(DtrV)
    ids = [r["id"] for r in prV]; O = odds_mat(root, ids); F = odds_mat(root, ids, "final")
    keep = np.isfinite(O[:, 0])
    res = []
    for n, i in enumerate(ids):
        g = (load_day(root, i[:8]).get(i) or {}).get("result") or {}
        res.append(V.KI.get(g.get("order"), -1))
    res = np.array(res); keep &= res >= 0
    prV = [r for r, k in zip(prV, keep) if k]; O, F, y3 = O[keep], F[keep], res[keep]
    DV = V.stack_rows(prV); y1 = DV["w1"]
    LwV, _, _ = V.long_pred(MV, DV); Q, P1 = V.market(O); OFFm = np.log(P1 + 1e-4)
    Ck, vll, p0 = {}, {}, None
    for lam in (10, 100, 1000):
        p = V.fit_tkm(MV, DtrV, lam, p0); p0 = p; Ck[lam] = (p, V.cond_tkm(p, MV, KV, DV))
        vll[lam] = float(-np.log(np.clip(Ck[lam][1][np.arange(len(y3)), y3], 1e-12, 1)).mean())
    lamD = min(vll, key=vll.get); CkV = Ck[lamD][1]
    dv = DV["date"]; h = dv <= val[len(val) // 2 - 1]; cv = {}
    for use in (False, True):
        tot = 0.0
        for A_, B_ in ((h, ~h), (~h, h)):
            w = V.stack_fit(OFFm[A_], LwV[A_], V.subset(DV, A_), y1[A_], use)
            P = V.stack_pred(w, OFFm[B_], LwV[B_], V.subset(DV, B_), use); tot += -np.log(P[np.arange(B_.sum()), y1[B_]]).sum()
        cv[use] = tot / len(y1)
    use = bool(cv[True] < cv[False]); wS = V.stack_fit(OFFm, LwV, DV, y1, use); PB = V.stack_pred(wS, OFFm, LwV, DV, use)
    Cm = V.cond_of(Q); u = V.fit_u(Cm, CkV, y3)
    P3 = V.tri_from(PB, V.blend23(Cm, CkV, u)); wc = V.fit_cal(P3, O, y3); Pc = V.cal(P3, O, wc)
    sh, shn, shraw = V.s_high(Pc, O, F)
    # 市場温度（参考。(5) の計算には使わない）：R より前の締切前オッズの日すべて
    tau = gamma = None
    try:
        allq, ally = [], []
        for d in pre_dates:
            for i, e in load_odds(root, d).items():
                o = (e.get("pre") or {}).get("o"); g = (load_day(root, d).get(i) or {}).get("result") or {}
                if full120(o) and g.get("order") in V.KI:
                    allq.append([1 / o[k] for k in V.KEYS]); ally.append(V.KI[g["order"]])
        Qa = np.array(allq); Qa /= Qa.sum(1, keepdims=True); ya = np.array(ally); tau = V.fit_tau(Qa, ya)
        P1a = np.zeros((len(ya), 6))
        for n_, (a_, b_, c_) in enumerate(V.PERMS):
            P1a[:, a_] += Qa[:, n_]
        # 比べる相手の M0（市場＋γ）の γ も、R より前の締切前オッズの日だけで
        gamma = float(V.clogit_fit(np.zeros((len(ya), 6, 0)), V.PERMS[ya, 0], 0.0, np.log(P1a + 1e-4), np.zeros(1, bool))[0])
    except Exception as e:
        print("v5：市場温度・γは計算できず", type(e).__name__)
    # ---- 本番用（R の前日まで）
    _, trT, _ = build_pass(races, root, R, set())
    DtrT = V.stack_rows(trT); MT = V.fit_long(DtrT); KT = V.fit_km(DtrT); pT = V.fit_tkm(MT, DtrT, lamD, Ck[lamD][0])
    model = {"version": VERSION, "date": R, "val": val, "lamD": lamD, "stack_alpha": use, "wS": wS, "u": u, "cal": wc,
             "s_high": sh, "s_high_n": shn, "s_high_raw": shraw, "tau": tau, "gamma": gamma, "long": MT, "km": KT, "tkm": pT,
             "n": {"train": len(trT), "val": int(len(y3)), "trainV": len(trV)}, "made": dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z"}
    mj = V.model_to_json(model)
    if a.plain:
        Path(a.plain).write_text(json.dumps(mj), encoding="utf-8")
    else:
        import crypt
        key = crypt.data_key(crypt._pass())
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(V.pack(mj, key)), encoding="utf-8")
        meta_f.write_text(json.dumps({"date": R, "version": VERSION}), encoding="utf-8")
    print(f"v5：{R} の分を作成（学習 {len(trT)}R・検証 {len(y3)}R・{time.time() - t0:.0f}秒）")
    return 0


def rebase_pred(races, root, cutoff, pred_dates):
    """予測の行：成績の積み上げは各レースの直前まで（同じ日の前のレースまで）、基礎の割合は cutoff より前だけ"""
    pre = [r for r in races if r["date"] < cutoff]
    B = V.Builder(pre, T.renew_dates(pre)); out = []
    last = max(pred_dates)
    for r in races:
        if r["date"] > last:
            break
        fin = {b["finish"] for b in r["boats"] if b.get("finish")}
        if r["date"] in pred_dates and V.ok_courses(r["boats"]) and 1 in fin:
            day = load_day(root, r["date"]); q = day.get(V.rid(r)) or {}; eb = ex_boats(r, day)
            if eb is not None:
                ori = (q.get("before") or {}).get("ori") or T.ORI.get(r["date"], {}).get(f'{r["jcd"]:02d}-{r["rno"]:02d}')
                out.append(make_row(B, r, eb, ori, q.get("before")))
        B.update(r)
    return out


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # v5 の失敗は本番の学習に影響させない
        print("v5：学習に失敗（本番の学習には影響なし）", type(e).__name__)
        sys.exit(0)
