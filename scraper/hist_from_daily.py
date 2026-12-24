"""日ごとのデータ（data/YYYYMMDD.json）から、学習用の過去データ（data/history/YYYYMMDD.json）を作る。

12/11 殿：公式の過去データ（mbrace）の取り込みが 11/19 で止まり、AIの学習も止まっていた。
日ごとのデータには 1〜3着・進入（スリット順）・スタート・決まり手・天候・払戻があるので、それで足す。
足りないもの：4〜6着の着順（3着より後ろは区別できないので「5着」として入れる＝4〜6着の平均）、
欠場・転覆・失格などの細かい区別（フライングはスタートの「F」で分かる）。

使い方: python scraper/hist_from_daily.py --data data [--until YYYYMMDD] [--overwrite]
  --until  この日までを作る（検証で「この日までのデータで学習」するとき）。省略時は昨日まで。
"""
import argparse
import datetime as dt
import json
from pathlib import Path


def stv(x):
    s = str(x).strip()
    if s[:1] in ("F", "L"):
        return None, s[:1]
    try:
        return float(s), None
    except ValueError:
        return None, None


def convert(day: dict) -> list:
    out = []
    for r in day.get("races", []):
        res = r.get("result") or {}
        order = res.get("order")
        sts = res.get("st") or []
        if r.get("cancel") or not order or len(sts) != 6 or not r.get("boats") or len(r["boats"]) != 6:
            continue
        top = [int(x) for x in order.split("-")]
        course = {}
        stmap = {}
        for i, (w, s) in enumerate(sts):
            course[int(w)] = i + 1
            stmap[int(w)] = stv(s)
        if len(course) != 6:
            continue
        bf = ((r.get("before") or {}).get("boats")) or {}
        wx = res.get("wx") or {}
        boats = []
        for b in r["boats"]:
            w = b["waku"]
            st, code = stmap.get(w, (None, None))
            fin = top.index(w) + 1 if w in top else (None if code else 5)
            f46 = (res.get("fin") or {}).get(str(w))  # 12/24：4〜6着が結果にあればそれを使う（無ければ今まで通り5着扱い）
            if w not in top and not code and isinstance(f46, int) and 4 <= f46 <= 6:
                fin = f46
            boats.append({
                "waku": w, "toban": b.get("toban"), "name": b.get("name"), "branch": b.get("branch"), "age": b.get("age"),
                "weight": (bf.get(str(w)) or {}).get("weight") or b.get("weight"), "cls": b.get("cls"),
                "natWin": b.get("natWin"), "nat2": b.get("nat2"), "locWin": b.get("locWin"), "loc2": b.get("loc2"),
                "motor": b.get("motor"), "motor2": b.get("motor2"), "boat": b.get("boat"), "boat2": b.get("boat2"),
                "finish": fin, "finEst": (fin == 5 and not (isinstance(f46, int) and f46 == 5)) or None, "code": code or (f"{fin:02d}" if fin else ""),
                "course": course[w], "exTime": (bf.get(str(w)) or {}).get("exTime"), "st": st, "flying": code == "F",
            })
        out.append({
            "date": r["date"], "jcd": r["jcd"], "rno": r["rno"], "name": r.get("name", ""), "distance": r.get("distance", 1800),
            "deadline": r.get("deadline"), "weather": wx.get("weather"), "windDir": wx.get("windCompass"),
            "windSpeed": wx.get("windSpeed"), "wave": wx.get("wave"),
            "tri": {"order": order, "payout": res.get("payout"), "pop": res.get("pop")},
            "kimarite": res.get("km"), "boats": boats, "src": "daily",
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--until")
    ap.add_argument("--overwrite", action="store_true")
    a = ap.parse_args()
    root = Path(a.data)
    until = a.until or (dt.date.today() - dt.timedelta(days=1)).strftime("%Y%m%d")
    hist, ori = root / "history", root / "oriten"
    hist.mkdir(exist_ok=True)
    ori.mkdir(exist_ok=True)
    n = 0
    for f in sorted(root.glob("2*.json")):
        d = f.stem
        if not d.isdigit() or len(d) != 8 or d > until:
            continue
        h = hist / f.name
        if h.exists() and not a.overwrite:
            try:
                if json.loads(h.read_text(encoding="utf-8")).get("races"):
                    continue
            except Exception:
                pass
        day = json.loads(f.read_text(encoding="utf-8"))
        races = convert(day)
        if not races:
            continue
        h.write_text(json.dumps({"races": races, "km": 1, "nm": 1, "src": "daily"}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        o = ori / f.name
        if not o.exists():
            oo = {}
            for r in day.get("races", []):
                x = (r.get("before") or {}).get("ori")
                if x and x.get("boats"):
                    oo[f'{r["jcd"]:02d}-{r["rno"]:02d}'] = {"items": x.get("items"), "boats": x.get("boats")}
            if oo:
                o.write_text(json.dumps({"races": oo}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        n += 1
        print(d, len(races), "R", flush=True)
    print(f"日ごとのデータから過去データを作った日 {n}日", flush=True)
    Path("/tmp/history_new").write_text(str(n))


if __name__ == "__main__":
    main()
