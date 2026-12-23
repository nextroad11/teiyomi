"""v5 のシャドー記録（締切前の予想を、本番とは別のファイルに暗号化して残す。通知・画面には出さない）。

  python scraper/shadow_v5.py --data data          # alert.js の最後から呼ばれる（失敗しても本番に影響しない）
  ドライラン：python scraper/shadow_v5.py --data DIR --date 20261222 --dry-run --model-plain M.json --out OUT.json

記録：data/enc/predlog_v5/YYYYMMDD/JJ-RR.json（1レース1ファイル。既存の enc/predlog とは別。合言葉で暗号化、中身は zlib で縮める）
  1日1ファイルにすると、毎分の書き直しのたびに暗号化した全体が変わり、data ブランチが大きく育つため、レースごとに分けた。
  レースごとに：予想した時刻・締切までの分・使った締切前オッズの時刻と値（×10の整数）、p1_blend（6艇）、
  p3_cal（120通り、百万分率の整数）、s_highEV、事前に決めたシャドー買い目（15〜100倍・実効EV≥1.15/1.25、P1/P2/P4）、特別戦2bの印。
締切を過ぎたレースは書き換えない（最後に記録した締切前の値のまま）。
特徴量のコースは必ず展示の進入。成績の積み上げは、その日のうち終わったレースまで（場ごとにレース番号の順）。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pickle
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import train as T  # noqa: E402
import v5_core as V  # noqa: E402
import hist_from_daily as HD  # noqa: E402

CACHE = Path(os.environ.get("V5_CACHE", "/tmp/teiyomi_v5"))


def jst_now():
    t = os.environ.get("V5_NOW")  # 試験用（YYYYMMDDHHMM）。本番では使わない
    return dt.datetime.strptime(t, "%Y%m%d%H%M") if t else dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=9)


def hist_boats(r, before):
    """日ごとのデータのレースを、特徴量の計算に使う形にする（展示の進入・展示タイム）"""
    bb = (before or {}).get("boats") or {}
    out = []
    for b in sorted(r.get("boats") or [], key=lambda x: x["waku"]):
        q = bb.get(str(b["waku"])) or {}
        out.append(dict(b, course=q.get("course"), exTime=q.get("exTime")))
    return out


def get_state(root, D, rebuild=False):
    """D の前日までの全 history を足した状態（基礎の割合も D より前だけ）。同じ実行機の中では /tmp に置いて使い回す"""
    CACHE.mkdir(parents=True, exist_ok=True)
    hs = sorted((root / "history").glob("2*.json")); last = hs[-1].stem if hs else ""
    f = CACHE / f"state_{D}_{last}.pkl"
    if f.exists() and not rebuild:
        try:
            return pickle.loads(f.read_bytes()), f
        except Exception:
            pass
    races = [r for r in T.load(root) if r["date"] < D]
    B = V.Builder(races, T.renew_dates(races))
    for r in races:
        B.update(r)
    st = {"B": B, "applied": set()}
    f.write_bytes(pickle.dumps(st))
    return st, f


def load_model(root, args, key):
    if args.model_plain:
        return V.model_from_json(json.loads(Path(args.model_plain).read_text()))
    f = root / "enc" / "model_v5.json"
    if not f.exists():
        return None
    return V.model_from_json(V.unpack_box(json.loads(f.read_text()), key))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data"); ap.add_argument("--date"); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--model-plain"); ap.add_argument("--out")
    a = ap.parse_args(); root = Path(a.data); now = jst_now(); D = a.date or now.strftime("%Y%m%d")
    pw = os.environ.get("APP_PASS")
    if not pw and not a.dry_run:
        print("v5 シャドー：APP_PASS が無いので記録しない"); return 0
    key = None
    if pw:
        import crypt
        key = crypt.data_key(crypt._pass())
    model = load_model(root, a, key)
    if model is None:
        print("v5 シャドー：モデルがまだ無い"); return 0
    if (dt.datetime.strptime(D, "%Y%m%d") - dt.datetime.strptime(model["date"], "%Y%m%d")).days > 3:
        print("v5 シャドー：モデルが古い（3日より前）ので記録しない"); return 0
    dayf = root / f"{D}.json"; oddf = root / "odds" / f"{D}.json"
    if not dayf.exists() or not oddf.exists():
        print("v5 シャドー：その日のデータが無い"); return 0
    day = json.loads(dayf.read_text(encoding="utf-8")); races = day.get("races", [])
    odds = json.loads(oddf.read_text(encoding="utf-8")).get("races", {})
    st, sf = get_state(root, D)
    B = st["B"]
    outd = Path(a.out) if a.out else root / "enc" / "predlog_v5" / D
    seen = st.setdefault("seen", {})  # レース → 記録した締切前オッズの時刻（同じなら書き直さない）
    log = {}
    finished = {V.rid(h): h for h in HD.convert(day)}
    for h in finished.values():
        h["_ori"] = ((next((r for r in races if r["id"] == V.rid(h)), {}).get("before") or {}).get("ori"))
    nowmin = now.hour * 60 + now.minute
    changed = 0; t0 = time.time()
    # 場ごとにレース番号の順。ドライランでは「予想してから、そのレースの結果を足す」を順に行う（学習と同じ順）
    order = sorted(races, key=lambda r: (r["jcd"], r["rno"]))
    if not a.dry_run:
        for i in sorted(set(finished) - st["applied"], key=lambda x: (x[9:11], x[12:14])):
            B.update(finished[i]); st["applied"].add(i)
    for r in order:
        try:
            i = r["id"]; e = odds.get(i) or {}; pre = (e.get("pre") or {}); o = pre.get("o")
            ok = not r.get("cancel") and r.get("deadline") and (r.get("before") or {}).get("complete") and V.ok_courses(hist_boats(r, r.get("before"))) and \
                o is not None and all((o.get(k) or 0) > 0 for k in V.KEYS) and len(r.get("boats") or []) == 6
            if a.dry_run:
                if ok and pre.get("at"):
                    rec = predict_one(model, B, r, o, pre, D, races)
                    if rec:
                        log[i] = rec; changed += 1
                if i in finished:
                    B.update(finished[i])
                continue
            if not ok or i in finished or (r.get("result") or {}).get("order"):
                continue
            h, m = map(int, r["deadline"].split(":"))
            if h * 60 + m <= nowmin:
                continue  # 締切を過ぎたら、最後に記録した値のまま
            if seen.get(i) == pre.get("at") and (outd / f"{i[9:]}.json").exists():
                continue
            rec = predict_one(model, B, r, o, pre, D, races)
            if rec:
                log[i] = rec; seen[i] = pre.get("at"); changed += 1
        except Exception as ex:  # 1レースの失敗はほかのレースに影響させない
            print("v5 シャドー：1レース失敗", type(ex).__name__)
    if log:
        outd.mkdir(parents=True, exist_ok=True)
        for i, rec in log.items():
            (outd / f"{i[9:]}.json").write_text(json.dumps(rec, separators=(",", ":")) if a.dry_run else json.dumps(V.pack(rec, key)), encoding="utf-8")
    if not a.dry_run:
        sf.write_bytes(pickle.dumps(st))
    n_all = len(list(outd.glob("*.json"))) if outd.exists() else 0
    print(f"v5 シャドー：{changed}件を記録（今日 {n_all}R・{time.time() - t0:.1f}秒）")
    return 0


def predict_one(model, B, r, o, pre, D, races):
    bf = r.get("before") or {}
    boats = hist_boats(r, bf)
    hr = {"date": D, "jcd": r["jcd"], "rno": r["rno"], "boats": boats, "windDir": None, "windSpeed": None, "wave": None}
    f = B.feats(hr, boats, bf.get("ori"))
    t, ws, wave, a1 = V.race_extra(hr, bf)
    row = dict(f, id=r["id"], jcd=r["jcd"], tw=t, ws=ws, x5=V.x5_of(f["course"], t, ws, wave, a1))
    Dx = V.stack_rows([row]); O = np.array([[o[k] for k in V.KEYS]], float)
    PB, P3 = V.predict(model, Dx, O)
    sh = list(model["s_high"])
    dl = dt.datetime.strptime(D + r["deadline"], "%Y%m%d%H:%M")
    return {"at": (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=9)).isoformat(timespec="seconds"), "model": model["date"],
            "oddsAt": pre.get("at"), "mins": pre.get("mins"),
            "o10": [int(round(o[k] * 10)) for k in V.KEYS],
            "p1": [int(round(x * 1e6)) for x in PB[0]], "p3": [int(round(x * 1e6)) for x in P3[0]],
            "s": [round(x, 4) for x in sh], "bets": V.shadow_bets(P3[0], O[0], sh), "toku2b": bool(V.toku2b(r, races)),
            "c": [int(c) + 1 for c in f["course"]], "dl": dl.strftime("%H:%M")}


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # v5 の失敗は本番に影響させない
        print("v5 シャドー：失敗（本番には影響なし）", type(e).__name__)
        sys.exit(0)
