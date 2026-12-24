"""v5 のシャドー記録の答え合わせ（凍結した predlog_v5 と、結果・確定払戻・確定オッズを突き合わせる）。

  python scraper/eval_v5.py --data data --to 20261224 [--from 20261224] --out /tmp/eval_v5.json        # 合言葉で記録を開く
  python scraper/eval_v5.py --data data --to 20261224 --seal study/pub.txt                              # 結果を公開鍵で封をして出す（Actions 用）
  ドライラン：--plain-dir DIR（暗号化していない記録 YYYYMMDD/JJ-RR.json の場所）

出すもの（当日と累計）：1着 LogLoss（v5 と 市場 M0＝γ·log p市場、γ はモデルに入っている値。無ければ γ=1）、
3連単 LogLoss（v5 と 市場 q）、オッズ帯ごとの「見込みの合計 対 実際の的中」、実測の s_highEV、
シャドー買い目（全レース・15〜100倍・th1.15/1.25 × P1/P2/P4、特別戦2bのレースだけの同じもの）の
レース数・的中率・回収率・最大1本を除く回収率・最大ドローダウン・最長連敗。
平文の結果は Actions のログに出さない（--seal で封をするか、--out で外に書く）。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import v5_core as V  # noqa: E402

BN = ["<10", "10-30", "30-100", ">=100"]


def days(a, b):
    d = dt.datetime.strptime(a, "%Y%m%d")
    while d.strftime("%Y%m%d") <= b:
        yield d.strftime("%Y%m%d"); d += dt.timedelta(days=1)


def strat(recs):
    """recs: 締切順の (購入, 払戻)"""
    if not recs:
        return {"races": 0}
    s = np.array([a for a, _ in recs], float); g = np.array([b for _, b in recs], float)
    c = np.concatenate([[0], np.cumsum(g - s)]); mdd = float((np.maximum.accumulate(c) - c).max())
    run = best = 0
    for x in g:
        run = run + 1 if x == 0 else 0; best = max(best, run)
    return {"races": len(recs), "stake": float(s.sum()), "ret": float(g.sum()), "hit": float((g > 0).mean()), "roi": float(g.sum() / s.sum()),
            "roi_exmax": float((g.sum() - g.max()) / s.sum()), "maxDD": mdd, "maxRun": best}


def evaluate(root, logs, gamma):
    R = []
    for d, log in logs.items():
        dj = root / f"{d}.json"; oj = root / "odds" / f"{d}.json"
        if not dj.exists():
            continue
        day = {r["id"]: r for r in json.loads(dj.read_text(encoding="utf-8")).get("races", [])}
        od = json.loads(oj.read_text(encoding="utf-8")).get("races", {}) if oj.exists() else {}
        for i, x in log.items():
            res = (day.get(i) or {}).get("result") or {}
            if res.get("order") not in V.KI or res.get("payout") is None:
                continue
            fo = ((od.get(i) or {}).get("final") or {}).get("o")
            F = np.array([fo[k] for k in V.KEYS], float) if fo and all((fo.get(k) or 0) > 0 for k in V.KEYS) else None
            R.append({"d": d, "id": i, "dl": d + x.get("dl", "99:99") + i[9:], "y3": V.KI[res["order"]], "pay": res["payout"],
                      "p1": np.array(x["p1"]) / 1e6, "p3": np.array(x["p3"]) / 1e6, "o": np.array(x["o10"]) / 10, "F": F, "x": x})
    R.sort(key=lambda r: r["dl"])
    if not R:
        return {"races": 0}
    y3 = np.array([r["y3"] for r in R]); y1 = V.PERMS[y3, 0]
    P1 = np.stack([r["p1"] for r in R]); P3 = np.stack([r["p3"] for r in R]); O = np.stack([r["o"] for r in R])
    Q, M1 = V.market(O); M0 = V.softmax((gamma if gamma else 1.0) * np.log(M1 + 1e-4))
    ll = lambda P, y: float(-np.log(np.clip(P[np.arange(len(y)), y], 1e-12, 1)).mean())
    out = {"races": len(R), "days": sorted({r["d"] for r in R}),
           "first_ll": {"v5": ll(P1 / P1.sum(1, keepdims=True), y1), "M0": ll(M0, y1)},
           "tri_ll": {"v5": ll(P3 / P3.sum(1, keepdims=True), y3), "q": ll(Q, y3)}}
    b = V.band(O); hit = np.zeros_like(O, bool); hit[np.arange(len(y3)), y3] = True
    out["calib"] = {BN[k]: {"cells": int((b == k).sum()), "expected": float(P3[b == k].sum()), "hits": int(hit[b == k].sum())} for k in range(4)}
    has = np.array([r["F"] is not None for r in R])
    if has.any():
        Fm = np.stack([r["F"] for r in R if r["F"] is not None]); Om = O[has]; Pm = P3[has]; rt = Fm / Om; bm = V.band(Om); hi = Pm * Om >= 1.0
        out["s_high_measured"] = {BN[k]: ({"n": int(((bm == k) & hi).sum()), "median": float(np.median(rt[(bm == k) & hi]))} if ((bm == k) & hi).any() else {"n": 0})
                                  for k in range(4)}
    st = {}
    for th in ("1.15", "1.25"):
        for P in ("P1", "P2", "P4"):
            for u in ("all", "toku2b"):
                recs = []
                for r in R:
                    if u == "toku2b" and not r["x"].get("toku2b"):
                        continue
                    bt = (r["x"].get("bets") or {}).get(th)
                    if not bt or not bt.get(P):
                        continue
                    stk = bt[P]; recs.append((sum(stk.values()), stk.get(V.KEYS[r["y3"]], 0) * r["pay"] / 100))
                st[f"{u}|{th}|{P}"] = strat(recs)
    out["shadow"] = st
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data"); ap.add_argument("--from", dest="frm"); ap.add_argument("--to", required=True)
    ap.add_argument("--plain-dir"); ap.add_argument("--model-plain"); ap.add_argument("--out"); ap.add_argument("--seal")
    a = ap.parse_args(); root = Path(a.data)
    key = None
    if not a.plain_dir:
        import crypt
        key = crypt.data_key(crypt._pass())
    src = Path(a.plain_dir) if a.plain_dir else root / "enc" / "predlog_v5"
    logs = {}
    for dd in sorted(p for p in src.glob("2*") if p.is_dir()):  # 日ごとのフォルダ、1レース1ファイル（JJ-RR.json）
        if dd.name <= a.to and (not a.frm or dd.name >= a.frm):
            logs[dd.name] = {f"{dd.name}-{f.stem}": (json.loads(f.read_text()) if a.plain_dir else V.unpack_box(json.loads(f.read_text()), key))
                             for f in sorted(dd.glob("*.json"))}
    gamma = None
    try:
        if a.model_plain:
            gamma = json.loads(Path(a.model_plain).read_text()).get("gamma")
        elif key:
            gamma = V.unpack_box(json.loads((root / "enc" / "model_v5.json").read_text()), key).get("gamma")
    except Exception:
        gamma = None
    res = {"to": a.to, "gamma": gamma, "today": evaluate(root, {k: v for k, v in logs.items() if k == a.to}, gamma), "total": evaluate(root, logs, gamma)}
    txt = json.dumps(res, ensure_ascii=False, indent=1)
    if a.seal:
        print(json.dumps(V_seal(Path(a.seal).read_text().strip(), txt.encode())))
    elif a.out:
        Path(a.out).write_text(txt, encoding="utf-8"); print(f"v5 答え合わせ：{res['total'].get('races', 0)}R を {a.out} に書いた")
    else:
        print("v5 答え合わせ：--out か --seal を指定してください（平文の結果はログに出さない）")
    return 0


def V_seal(pub, plain):
    import crypt
    return crypt.seal(pub, plain)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("v5 答え合わせ：失敗", type(e).__name__, "（合言葉が違う・記録が壊れている など）")
        sys.exit(1)
