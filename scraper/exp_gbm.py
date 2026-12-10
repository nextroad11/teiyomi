"""実験（本番には使わない）：1着モデルの作り方を、今の条件付きロジットと決定木（勾配ブースティング）で、
train.py と同じデータ・同じテスト期間で比べる。出すのは成績の数字だけ（重みは出さない）。"""
import sys, json
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))
import train as T
from sklearn.ensemble import HistGradientBoostingClassifier

root = Path(sys.argv[1]); out = sys.argv[2]
races = T.load(root); rows = T.build(races); D = T.stack(rows)
dates = np.array([r["date"] for r in rows]); ud = np.unique(dates)
cut_val, cut_test = ud[int(len(ud) * 0.70)], ud[int(len(ud) * 0.85)]
tr = dates < cut_test; te = dates >= cut_test          # 学習＋検証で作り、テストで採点（今のロジットも同じ）
R = len(dates)
# 今の作り方（条件付きロジット）
a, beta, g = T.fit_win(T.subset(D, tr))
def logit_probs(Dx):
    L = a[Dx["venue"][:, None], Dx["course"]] + Dx["x"] @ beta + g * Dx["f"]
    L = L - L.max(1, keepdims=True); E = np.exp(L); return E / E.sum(1, keepdims=True)
Dte = T.subset(D, te); P0 = logit_probs(Dte)
# 決定木：艇ごとの行（特徴＋コース＋場＋F）、レース内で正規化
def boat_rows(Dx):
    n = len(Dx["w1"]); X = []
    for w in range(6):
        X.append(np.column_stack([Dx["x"][:, w, :], Dx["course"][:, w], Dx["venue"], Dx["f"][:, w], Dx["cls"][:, w]]))
    return np.stack(X, 1)  # n x 6 x F
Dtr = T.subset(D, tr); Xtr = boat_rows(Dtr); Xte = boat_rows(Dte)
ytr = (np.arange(6)[None, :] == Dtr["w1"][:, None]).astype(int)
res = {"races": {"train": int(tr.sum()), "test": int(te.sum())}, "testFrom": str(cut_test)}
def score(P, yy):
    return {"logLoss": float(-np.log(P[np.arange(len(yy)), yy]).mean()), "topHit": float((P.argmax(1) == yy).mean())}
res["logit"] = score(P0, Dte["w1"])
for name, kw in (("gbm_small", dict(max_iter=300, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=100)),
                 ("gbm_large", dict(max_iter=600, learning_rate=0.03, max_leaf_nodes=31, min_samples_leaf=50))):
    clf = HistGradientBoostingClassifier(l2_regularization=1.0, random_state=0, categorical_features=[Xtr.shape[2] - 4 + 0, Xtr.shape[2] - 3], **kw)
    clf.fit(Xtr.reshape(-1, Xtr.shape[2]), ytr.ravel())
    p = clf.predict_proba(Xte.reshape(-1, Xte.shape[2]))[:, 1].reshape(-1, 6); p /= p.sum(1, keepdims=True)
    res[name] = score(p, Dte["w1"])
    # ロジットと半々に混ぜたもの
    mix = np.exp(0.5 * np.log(p + 1e-9) + 0.5 * np.log(P0 + 1e-9)); mix /= mix.sum(1, keepdims=True)
    res[name + "_mix"] = score(mix, Dte["w1"])
    d = -np.log(p[np.arange(len(p)), Dte["w1"]]) + np.log(P0[np.arange(len(p)), Dte["w1"]])
    rng = np.random.default_rng(0); bs = [d[rng.integers(0, len(d), len(d))].mean() for _ in range(2000)]
    res[name]["diff_vs_logit"] = [float(d.mean()), float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))]
json.dump(res, open(out, "w"), ensure_ascii=False)
print("実験おわり", res["races"])
