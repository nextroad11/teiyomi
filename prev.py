"""前回の数字を出し直す（前回レポートは封をしてあり読めないため）。daily.py を動かす前（データ追記前）に実行する。

使い方: python3 prev.py > /tmp/prev.txt     # 保存済みの data/*.txt だけを使い、数分で終わる。何も書き換えない
判定・95%区間・全体最良は出さない（時間がかかるため）。計算は daily.py と同じ lib を使う。
"""
import json, os, sys, datetime
import numpy as np, pandas as pd
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, 'lib'))
import gama as G
from search_g import stats
CFG = json.load(open(os.path.join(HERE, 'config.json'))); grades = json.load(open(os.path.join(HERE, 'data', 'grades.json')))
KEYS = ['一周', 'まわり足', '直線', '展示']
src = open(os.path.join(HERE, 'daily.py'), encoding='utf-8').read()
def grab(name):  # daily.py の関数をそのまま使う（写し間違いを防ぐ）
    i = src.index('def ' + name + '('); j = src.index('\ndef ', i + 1); exec(src[i:j], globals())
for f in ('series_of', 'est_corr', 'rez'): grab(f)
p = lambda x: f'{x*100:.1f}'
for j, v in CFG['venues'].items():
    F = {k: dict(zip(KEYS, w)) for k, w in {**CFG['forms'], **v.get('extra_forms', {})}.items()}
    if v.get('no_straight'): F = {k: dict(w, 直線=0) for k, w in F.items()}
    d, _ = G.load_compact([os.path.join(HERE, v['file'])]); d['day'] = d.race.str[:8]
    d = d[d.day >= v.get('since', '0')].copy(); g = d.day.map(grades[j]).fillna('不明')
    for a, b, gg, t in CFG['official_grade_periods'].get(j, []): g[d.day.between(a, b)] = gg
    g[(g == '不明') & d.day.str[:4].isin(CFG['official_grade_years'])] = 'G3以下'
    a1 = d[g == '不明'].groupby('day')['級別'].apply(lambda s: (s == 'A1').mean())
    inf = sorted(a1[a1 >= .6].index); unk = sorted(a1[(a1 >= .3) & (a1 < .6)].index)
    d = d[~(g.isin(CFG['exclude_grades']) | d.day.isin(inf))].copy()
    if v.get('corr'): d = rez(d, {k: {int(w): x for w, x in c.items()} for k, c in v['corr'].items()})
    allr = d; HO = v.get('holdout_from')
    if HO: d = d[d.day < HO].copy()
    d['節'] = d.day.map(series_of(d.day.unique()))
    cut = (datetime.datetime.strptime(d.day.max(), '%Y%m%d') - datetime.timedelta(days=30)).strftime('%Y%m%d')
    print(f"## {v['name']}（採用式: {v['adopted']}） 一般戦 {d.race.nunique()}R（〜{d.day.max()}） 推定除外 {inf} グレード不明 {unk}")
    for k, w in F.items():
        s = stats(d, w); lo = [stats(x, w)['sep'] for _, x in d.groupby('節') if x.race.nunique() >= 12]
        print(f"| {k} | sep {p(s['sep'])} | 1位艇3連対 {p(s['top1_3'])}% | 節ごとの検証 {p(np.mean(lo))} | 直近30日 {p(stats(d[d.day >= cut], w)['sep'])} |")
    FT = v.get('forward_test')
    for lab, x, names in ([('先行テスト', allr[allr.day >= FT['from']], [FT['base']] + FT['forms'])] if FT else []) + ([('新モーター照合', allr[allr.day >= HO], list(F))] if HO else []):
        n = x.race.nunique()
        print(f'{lab} {n}R: ' + ('、'.join(f"{k} {p(stats(x, F[k])['sep'])}" for k in names) if n >= 12 else 'まだ少ない'))
    e = est_corr(d); print('補正の最新推定（1〜6枠） ' + ' ／ '.join(f"{k} " + ' '.join(f'{e[k][w]:+.2f}' for w in range(1, 7)) for k in KEYS) + '\n')
