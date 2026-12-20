"""実験（本番には使わない）：チルト・体重（増減）・調整重量を1着モデルの材料に足すと、学習に使っていない期間で良くなるか。
事前の書き残し：audit_logs/prereg/20261220_tilt_weight.md（候補5つ・区切りA/B・合格の決まり）。出すのは成績の数字だけ。"""
import sys, json, types
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))
src = open(Path(__file__).parent / "train.py", encoding="utf-8").read()
old = '"date": r["date"], "jcd": r["jcd"], "course"'
assert src.count(old) == 1
src = src.replace(old, '"date": r["date"], "jcd": r["jcd"], "rno": r["rno"], "course"')
T = types.ModuleType("train_x"); T.__file__ = str(Path(__file__).parent / "train.py"); exec(compile(src, "train.py", "exec"), T.__dict__)

root = Path(sys.argv[1]); out = sys.argv[2]
races = T.load(root); rows = T.build(races)
keep = [i for i, r in enumerate(rows) if r["date"] >= "20261120"]
rows = [rows[i] for i in keep]
# 日別ファイルから before.boats
B = {}
for d in sorted({r["date"] for r in rows}):
    f = root / f"{d}.json"
    if not f.exists(): continue
    for rc in json.load(open(f)).get("races", []):
        B[(d, rc["jcd"], rc["rno"])] = (rc.get("before") or {}).get("boats") or {}, [b.get("toban") for b in sorted(rc.get("boats") or [], key=lambda b: b.get("waku", 0))]
NEW = np.zeros((len(rows), 6, 5)); has = np.zeros(len(rows), bool)
lastw = {}
for i, r in enumerate(rows):
    bb, tob = B.get((r["date"], r["jcd"], r["rno"]), ({}, []))
    if not bb or len(tob) != 6: continue
    ok = True
    for w in range(6):
        v = bb.get(str(w + 1)) or {}
        t, wt = v.get("tilt"), v.get("weight")
        if t is None or wt is None: ok = False; break
        adj = int(v.get("parts") or 0) / 10
        prev = lastw.get(tob[w]); dlt = 0.0
        if prev and (int(r["date"]) - int(prev[0])) <= 10 and prev[0] < r["date"]: dlt = wt - prev[1]
        NEW[i, w] = [1.0 if t >= 0.5 else 0.0, t, dlt, 0, adj]
    if ok:
        has[i] = True
        for w in range(6):
            v = bb.get(str(w + 1)); lastw[tob[w]] = (r["date"], v["weight"])
rows = [r for i, r in enumerate(rows) if has[i]]; NEW = NEW[has]
D = T.stack(rows); dates = np.array([r["date"] for r in rows]); ud = np.unique(dates)
CAND = {"C1_tilt_up": [0], "C2_tilt": [1], "C3_wdelta": [2], "C4_all3": [0, 1, 2], "C5_adj": [4]}
FE0 = list(T.FEATS)
def fit_eval(tr, te, cols):
    Dx = dict(D)
    if cols:
        Dx["x"] = np.concatenate([D["x"], NEW[:, :, cols]], 2)
        T.FEATS = FE0 + [f"n{c}" for c in cols]
    else:
        T.FEATS = FE0
    a, beta, g = T.fit_win(T.subset(Dx, tr))
    Dt = T.subset(Dx, te)
    L = a[Dt["venue"][:, None], Dt["course"]] + Dt["x"] @ beta + g * Dt["f"]
    L = L - L.max(1, keepdims=True); P = np.exp(L); P /= P.sum(1, keepdims=True)
    y = Dt["w1"]; ll = -np.log(P[np.arange(len(y)), y])
    # 3連単上位10点（ハービル式の近似）
    hit10 = []
    for k in range(len(y)):
        p = P[k]; sc = []
        for i in range(6):
            for j in range(6):
                if j == i: continue
                for m in range(6):
                    if m in (i, j): continue
                    sc.append((p[i] * p[j] / (1 - p[i]) * p[m] / (1 - p[i] - p[j]), (i, j, m)))
        sc.sort(reverse=True); top = {c for _, c in sc[:10]}
        hit10.append((Dt["w1"][k], Dt["w2"][k], Dt["w3"][k]) in top)
    return ll, float((P.argmax(1) == y).mean()), float(np.mean(hit10)), [float(x) for x in beta[len(FE0):]]
res = {"races": int(len(rows)), "days": [str(ud[0]), str(ud[-1]), int(len(ud))]}
cut = int(len(ud) * 0.7); cutB = int(len(ud) * 0.3)
splits = {"A": (dates < ud[cut], dates >= ud[cut]), "B": (dates >= ud[cutB], dates < ud[cutB])}
rng = np.random.default_rng(0)
for sn, (tr, te) in splits.items():
    base, h0, t0, _ = fit_eval(tr, te, [])
    R = {"train": int(tr.sum()), "test": int(te.sum()), "base": {"logLoss": float(base.mean()), "topHit": h0, "tri10": t0}}
    for cn, cols in CAND.items():
        ll, h, t, bw = fit_eval(tr, te, cols)
        d = ll - base; bs = [d[rng.integers(0, len(d), len(d))].mean() for _ in range(2000)]
        R[cn] = {"logLoss": float(ll.mean()), "topHit": h, "tri10": t, "diff": [float(d.mean()), float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))], "w": bw}
    res[sn] = R
T.FEATS = FE0
# 参考：材料の分布
res["dist"] = {"tilt_up_share": float(NEW[:, :, 0].mean()), "wdelta_nonzero": float((NEW[:, :, 2] != 0).mean()), "adj_share": float((NEW[:, :, 4] > 0).mean())}
json.dump(res, open(out, "w"), ensure_ascii=False)
print("実験おわり", res["races"], res["days"])
