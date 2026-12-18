"""平和島・浜名湖 足スコア 日次更新＋分析レポート

使い方: python3 daily.py DATA_DIR [--no-update]
  DATA_DIR = teiyomi の data ブランチを clone したフォルダ（history/ oriten/ と当日の YYYYMMDD.json）
  - 新しいレースを data/*.txt に追記、グレードを data/grades.json に記録
  - reports/YYYYMMDD.md を書き、内容を標準出力にも出す
"""
import json, os, sys, glob, subprocess, datetime
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'lib'))
import gama as G
from search_g import ranks, stats, grid, score

DATA = sys.argv[1]
UPDATE = '--no-update' not in sys.argv
ONLY = sys.argv[sys.argv.index('--only') + 1].split(',') if '--only' in sys.argv else None  # 例: --only 15
CFG = json.load(open(os.path.join(HERE, 'config.json')))
KEYS = ['一周', 'まわり足', '直線', '展示']
FORMS = FORMS0 = {k: dict(zip(KEYS, v)) for k, v in CFG['forms'].items()}
GR_PATH = os.path.join(HERE, 'data', 'grades.json')
grades = json.load(open(GR_PATH))
today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).strftime('%Y%m%d')

def git(*a):
    return subprocess.run(['git', '-C', DATA, *a], capture_output=True, text=True).stdout

def grade_from_root(day, jcd):
    """その日の出走表ファイル（data ブランチ直下 YYYYMMDD.json）からグレードを読む。消えていれば git 履歴から。"""
    txt = None
    p = os.path.join(DATA, day + '.json')
    if os.path.exists(p):
        txt = open(p, encoding='utf-8').read()
    else:
        h = git('log', '-n1', '--format=%H', '--diff-filter=D', '--', day + '.json').strip()
        if h: txt = git('show', f'{h}^:{day}.json')
    if not txt: return None
    try: rs = json.loads(txt)['races']
    except Exception: return None
    gs = {r.get('grade') for r in rs if r.get('jcd') == jcd}
    gs.discard(None)
    return sorted(gs)[0] if gs else None

def fmt(x): return '' if x is None else f'{x:.2f}'

def convert(jcd, have):
    out = []
    for of in sorted(glob.glob(os.path.join(DATA, 'oriten', '2*.json'))):
        day = os.path.basename(of)[:8]
        hf = os.path.join(DATA, 'history', day + '.json')
        if not os.path.exists(hf): continue
        ori = json.load(open(of))['races']
        for r in json.load(open(hf))['races']:
            if r['jcd'] != jcd: continue
            key = f"{day}_{r['rno']}"
            if key in have: continue
            o = ori.get(f"{jcd:02d}-{r['rno']:02d}")
            if not o: continue
            boats = []
            for b in sorted(r['boats'], key=lambda b: b['waku']):
                v = o['boats'].get(str(b['waku']))
                if not v: continue
                m = dict(zip(o['items'], v))
                fin = str(b['finish']) if b.get('finish') else (b.get('code') or '')
                boats.append(','.join([str(b['waku']), b.get('cls') or '', fmt(b.get('exTime')), fmt(m.get('一周', m.get('半周ラップ'))),
                                       fmt(m.get('まわり足')), fmt(m.get('直線')), fin, str(b.get('course') or '')]))
            if len(boats) < 5: continue
            t = r.get('tri') or {}
            out.append(f"{key}|{';'.join(boats)}|,0,{t.get('order','')},{t.get('payout') or 0},,0")
    return out

BC = 'bc'  # 当日ファイル（BOATCAST）から作った行の印（払戻欄の4番目）。history が届いたら正式な行で置き換える

def is_bc(line):
    p = line.strip().split('|')
    return len(p) == 3 and p[2].split(',')[4:5] == [BC]

def convert_bcast(jcd, have):
    """history/ がまだ無い日を、data ブランチ直下の当日ファイル（BOATCAST の出走表・展示・オリ展・結果）から作る。
    公式配布（mbrace）は 11/18 から自動取得できず、history/ は手動で置いた分しか増えないため。
    BOATCAST の結果は1〜3着しか無いので、4着以下はまとめて「4」にする（足スコアの判定は1着・3連対しか使わない）。
    進入は結果の ST の並び（コース順）から取る。ST に出てこない艇は欠場扱い。"""
    out = []
    for f in sorted(glob.glob(os.path.join(DATA, '2*.json'))):
        day = os.path.basename(f)[:8]
        if not day.isdigit() or os.path.exists(os.path.join(DATA, 'history', day + '.json')): continue
        try: rs = json.load(open(f, encoding='utf-8'))['races']
        except Exception: continue
        for r in rs:
            if r.get('jcd') != jcd: continue
            key = f"{day}_{r['rno']}"
            if key in have: continue
            res = r.get('result') or {}; bf = r.get('before') or {}
            order = [int(x) for x in (res.get('order') or '').split('-') if x.isdigit()]
            st = res.get('st') or []
            o = bf.get('ori') or {}
            if len(order) != 3 or not st or not o.get('boats') or not r.get('boats'): continue
            # ST が空の艇は欠場・出遅れ（進入なし）。進入は ST のある艇だけを並び順に数える
            ran = [int(w) for w, s in st if str(s).strip()]
            course = {w: i + 1 for i, w in enumerate(ran)}
            stv = {int(w): str(s) for w, s in st}
            exs = {w: x.get('exTime') for w, x in (bf.get('boats') or {}).items()}
            if any(exs.get(str(w)) is None for w in ran): continue  # 展示タイムがそろっていないレースは次回に回す
            boats = []
            for b in sorted(r['boats'], key=lambda b: b['waku']):
                w = b['waku']; v = o['boats'].get(str(w))
                if not v: continue
                m = dict(zip(o.get('items', []), v))
                ex = exs.get(str(w)) if w in course else None  # 欠場艇は history と同じく展示なし扱い（集計から外れる）
                if w in order: fin = str(order.index(w) + 1)
                elif w not in course: fin = '欠'
                elif stv[w].startswith('F'): fin = 'F'
                elif stv[w].startswith('L'): fin = 'L'
                else: fin = '4'
                boats.append(','.join([str(w), b.get('cls') or '', fmt(ex), fmt(m.get('一周', m.get('半周ラップ'))),
                                       fmt(m.get('まわり足')), fmt(m.get('直線')), fin, str(course.get(w, ''))]))
            if len(boats) < 5: continue
            out.append(f"{key}|{';'.join(boats)}|,0,{res['order']},{res.get('payout') or 0},{BC},0")
    return out

def series_of(days):
    """連続する開催日を1節とみなす（2日以上空いたら別の節）"""
    days = sorted(set(days)); lab = {}; start = prev = None
    for d in days:
        dt = datetime.datetime.strptime(d, '%Y%m%d')
        if prev is None or (dt - prev).days > 1: start = d
        lab[d] = start; prev = dt
    return lab

def best(d, GR):
    res = [(score(stats(d, w)), w) for w in GR]
    res.sort(key=lambda x: -x[0]); return res

def boot(d, wa, wb, B=300, seed=0):
    d = d[d.fin.notna()]
    races = d.race.unique(); rng = np.random.default_rng(seed)
    A = dict(tuple(d.assign(rk=ranks(d, wa)).groupby('race'))); Bm = dict(tuple(d.assign(rk=ranks(d, wb)).groupby('race')))
    def sep(x):
        num = den = 0
        for c, g in x.groupby('進入'):
            u = g[g.rk <= 3].top3.mean(); l = g[g.rk > 3].top3.mean()
            if not (np.isnan(u) or np.isnan(l)): num += (u - l) * len(g); den += len(g)
        return num / den * 100
    out = []
    for _ in range(B):
        s = rng.choice(races, len(races))
        out.append(sep(pd.concat([A[r] for r in s])) - sep(pd.concat([Bm[r] for r in s])))
    return np.percentile(out, [2.5, 50, 97.5])


# ---- 補正値の調整（場ごとに計測のくせを推定。結果は使わない） ----
CUR_CORR = {k: {w: G.CORR[w][i] for w in range(1, 7)} for i, k in enumerate(KEYS)}

def est_corr(dd):
    """レース平均からのずれを 枠＋級別 で最小二乗。ずれを打ち消す値を6号艇基準で返す"""
    dv = pd.DataFrame({k: dd[k] - dd.groupby('race')[k].transform('mean') for k in KEYS})
    X = pd.get_dummies(dd['枠'].astype(int).astype(str), prefix='w').astype(float)
    X = X.join(pd.get_dummies(dd['級別'], prefix='c', drop_first=True).astype(float))
    X = X[[c for c in X.columns if c.startswith('w')] + [c for c in X.columns if c.startswith('c')]]
    out = {}
    for k in KEYS:
        m = dv[k].notna().values
        if m.sum() == 0:  # 直線タイムが出ない場など、その項目がない
            out[k] = {w: 0.0 for w in range(1, 7)}; continue
        coef = np.linalg.lstsq(X.values[m], dv[k].values[m], rcond=None)[0][:6]
        c = -(coef - coef[5])
        out[k] = {w: round(float(c[w - 1]), 2) for w in range(1, 7)}
    return out

def rez(dd, corr):
    dd = dd.copy()
    for k in KEYS:
        x = (dd[k] + dd['枠'].map(lambda w: corr[k][int(w)])).round(2); g = x.groupby(dd.race)
        dd['Z' + k] = ((g.transform('mean') - x) / g.transform('std')).fillna(0)
    return dd

def boot2(da, wa, db, wb, B=300, seed=0):
    da = da[da.fin.notna()].assign(rk=lambda x: ranks(x, wa)); db = db[db.fin.notna()].assign(rk=lambda x: ranks(x, wb))
    A = dict(tuple(da.groupby('race'))); Bm = dict(tuple(db.groupby('race')))
    races = da.race.unique(); rng = np.random.default_rng(seed)
    def sep(x):
        num = den = 0
        for c, g in x.groupby('進入'):
            u = g[g.rk <= 3].top3.mean(); l = g[g.rk > 3].top3.mean()
            if not (np.isnan(u) or np.isnan(l)): num += (u - l) * len(g); den += len(g)
        return num / den * 100
    o = []
    for _ in range(B):
        s = rng.choice(races, len(races)); a = pd.concat([A[r] for r in s]); b = pd.concat([Bm[r] for r in s])
        o.append((sep(a) - sep(b), (a[a.rk == 1].top3.mean() - b[b.rk == 1].top3.mean()) * 100))
    o = np.array(o); return np.percentile(o[:, 0], [2.5, 50, 97.5]), np.percentile(o[:, 1], [2.5, 50, 97.5])

def corr_section(d, W0, adopted, jcd_s, AC=None):
    AC = AC or CUR_CORR
    L = ["", "### 補正値の調整（この場専用の補正）", "",
         "枠ごとの計測のくせ（級別の偏りを除く）をこの場のデータから推定し、それを打ち消す補正に替えた場合の検証です。補正は結果を使わずに決めています。", ""]
    nc = est_corr(d)
    prev = CFG.get('_corr_hist', {}).get(jcd_s)
    L += ["| 枠 | " + " | ".join(f"{k} 採用中→最新推定" for k in KEYS) + " |", "|---|" + "---|" * len(KEYS)]
    for w in range(1, 7):
        cells = []
        for k in KEYS:
            cur = AC[k][w] - AC[k][6]
            cells.append(f"{cur:+.2f}→{nc[k][w]:+.2f}")
        L.append(f"| {w} | " + " | ".join(cells) + " |")
    L.append("（6号艇を0にそろえた値。全艇に同じ数を足しても結果は同じ）")
    dN = rez(d, nc)
    # その場だけの候補式（extra_forms）は式の比較で見ているので、補正の比較には入れない（採用中なら入れる）
    FORMS = {fn: fw for fn, fw in globals()['FORMS'].items() if fn not in CORR_SKIP}
    names = sorted(d['節'].unique()); lo = {fn: [] for fn in FORMS}; loC = []; nr = []
    for n in names:
        tr = d[d['節'] != n]; te = d[d['節'] == n]
        if te.race.nunique() < 12: continue
        teN = rez(te, est_corr(tr)); nr.append(te.race.nunique())
        loC.append((stats(te, W0)['sep'], stats(te, W0)['top1_3']))
        for fn, fw in FORMS.items():
            s = stats(teN, fw); lo[fn].append((s['sep'], s['top1_3']))
    wavg = lambda xs, i: np.average([x[i] for x in xs], weights=nr) * 100 if xs else np.nan
    L += ["", "| 組み合わせ | sep | 1位艇3連対 | 節ごとの検証 sep | 節ごとの検証 1位艇3連対 |", "|---|---|---|---|---|"]
    s0 = stats(d, W0)
    L.append(f"| **採用中の補正 × {adopted}（採用）** | {pct(s0['sep'])} | {pct(s0['top1_3'])}% | {wavg(loC,0):.1f} | {wavg(loC,1):.1f}% |")
    res = {}
    for fn, fw in FORMS.items():
        s = stats(dN, fw); res[fn] = wavg(lo[fn], 0)
        L.append(f"| 場専用補正 × {fn} | {pct(s['sep'])} | {pct(s['top1_3'])}% | {res[fn]:.1f} | {wavg(lo[fn],1):.1f}% |")
    bf = max(res, key=res.get)
    (sl, sm, sh), (tl, tm, th) = boot2(dN, FORMS[bf], d, W0)
    tagc = '現行維持'
    if sl > 0 and res[bf] - wavg(loC, 0) >= 1.5: tagc = '切り替え候補あり'
    L.append("")
    L.append(f"- 場専用補正で一番良い式: {bf}。採用式との差 sep {sm:+.1f}（95%区間 {sl:+.1f}〜{sh:+.1f}）、1位艇3連対 {tm:+.1f}（{tl:+.1f}〜{th:+.1f}）")
    if tl > 0 and sl > -1.5:
        L.append("- 1位艇の3連対率ははっきり上がっています。ただし今の補正は内枠を不利にしすぎているので、この上がり分には「内枠が正当な割合で1位に戻った」分も含まれます。足の見分け（sep）で判断してください。")
    L.append(f"- **補正調整の判定: {tagc}**" + ("（区間が0をまたがず、節ごとの検証でも1.5ポイント以上上回った）" if tagc != '現行維持' else "（差が誤差の範囲）"))
    return L, tagc, bf

def wstr(w): return '/'.join(f"{w[k]:.2g}" for k in KEYS)
def pct(x): return f"{x*100:.1f}"

GR = list(grid())
lines = [f"# 足スコア日次レポート（23場） {today[:4]}/{today[4:6]}/{today[6:]}", "",
         "式の重みは 一周/まわり足/直線/展示。sep＝同じ進入コース内で足スコア上位3艇と下位3艇の3連対率の差（ポイント）。SG・G1・G2は除外、G3は含む。", ""]
summary = []
for jcd_s, v in CFG['venues'].items():
    if ONLY and jcd_s not in ONLY: continue
    jcd = int(jcd_s); path = os.path.join(HERE, v['file'])
    # 直線タイムが出ない場（住之江・尼崎・徳山）は、各式の直線の重みを0にして使う（同じ形になった式は1つにまとめる）
    NS = bool(v.get('no_straight'))
    FORMS = {}
    for k, w in FORMS0.items():
        w2 = dict(w, 直線=0) if NS else w
        if NS and k != v['adopted'] and any(wstr(w2) == wstr(x) for x in FORMS.values()): continue
        FORMS[k] = w2
    # その場だけで見る式（切り替え候補の固定の重みなど）。adopted にも使える
    for k, w in v.get('extra_forms', {}).items():
        FORMS[k] = dict(zip(KEYS, w))
    CORR_SKIP = set(v.get('extra_forms', {})) - {v['adopted']}
    GRv =[w for w in GR if w['直線'] == 0] if NS else GR
    alll = [l for l in open(path) if l.strip()]
    bck = {l.split('|')[0] for l in alll if is_bc(l)}  # 当日ファイルから作った仮の行（history が届いたら置き換える）
    have = {l.split('|')[0] for l in alll} - bck
    added = []
    if UPDATE:
        for day in sorted({os.path.basename(f)[:8] for f in glob.glob(os.path.join(DATA, 'oriten', '2*.json')) + glob.glob(os.path.join(DATA, '2*.json'))} | {today}):
            if day not in grades[jcd_s]:
                g = grade_from_root(day, jcd)
                if g: grades[jcd_s][day] = g
        hl = convert(jcd, have)
        hk = {l.split('|')[0] for l in hl}
        bl = convert_bcast(jcd, have | bck | hk)
        upd = hl + bl
        added = [l for l in upd if l.split('|')[0] not in bck]  # 仮の行を正式な行に置き換えた分は「追加」に数えない
        if upd:
            allk = {l.split('|')[0]: l.strip() for l in open(path) if l.strip()}
            for l in upd: allk[l.split('|')[0]] = l
            ks = sorted(allk, key=lambda k: (k[:8], int(k[9:])))
            open(path, 'w').write('\n'.join(allk[k] for k in ks) + '\n')
    d, _ = G.load_compact([path])
    d['day'] = d.race.str[:8]
    since = v.get('since', '00000000')
    d = d[d.day >= since].copy()  # 新モーター導入後のデータだけを使う
    d['grade'] = d.day.map(grades[jcd_s]).fillna('不明')
    # 公式のグレード別日程（SG・PG1／G1・G2）で確定させる。載っていない日は G3以下（一般・G3）として扱う
    for a, b, g, t in CFG.get('official_grade_periods', {}).get(jcd_s, []):
        d.loc[d.day.between(a, b), 'grade'] = g
    yrs = set(CFG.get('official_grade_years', []))
    d.loc[(d.grade == '不明') & d.day.str[:4].isin(yrs), 'grade'] = 'G3以下'
    # 出走表が残っていない過去の日は、その日の出場選手のA1の割合でグレードを推定する
    # （SG・G1はほぼ全員A1、一般戦は1〜3割）。0.6以上→SG/G1扱いで除外、0.3〜0.6→一般扱いだが要確認
    a1 = d[d.grade == '不明'].groupby('day')['級別'].apply(lambda s: (s == 'A1').mean())
    inferred = {}
    for day, r in a1.items():
        inferred[day] = '推定SG/G1' if r >= 0.6 else ('推定一般(要確認)' if r >= 0.3 else '推定一般')
    d.loc[d.grade == '不明', 'grade'] = d.day.map(inferred)
    unknown = sorted(k for k, g in inferred.items() if g == '推定一般(要確認)')
    ex_inf = sorted(k for k, g in inferred.items() if g == '推定SG/G1')
    ex = set(CFG['exclude_grades']) | {'推定SG/G1'}
    d = d[~d.grade.isin(ex)].copy()
    AC = {k: {int(w): x for w, x in c.items()} for k, c in v['corr'].items()} if v.get('corr') else None
    if AC: d = rez(d, AC)  # 採用中の場専用補正でz値を計算し直す
    # holdout_from がある場は、その日より前（旧モーター）で式・補正を作り、それ以降（新モーター）は照合だけに使う
    HO = v.get('holdout_from'); dall = d; dnew = None
    if HO:
        dnew = d[d.day >= HO].copy(); d = d[d.day < HO].copy()
    lab = series_of(d.day.unique()); d['節'] = d.day.map(lab)
    W0 = FORMS[v['adopted']]
    newdays = sorted({l[:8] for l in added})
    lines += [f"## {v['name']}（採用式: {v['adopted']} {wstr(W0)}・補正: {'場専用（' + v.get('corr_note', '') + '）' if AC else '全場共通'}{'・直線タイムなし' if NS else ''}）", ""]
    if since > '0': lines.append(f"- 対象期間: {since[:4]}/{since[4:6]}/{since[6:]} 以降（{v.get('since_note', '新モーター導入後')}）")
    lines.append(f"- データ: 一般戦 {d.race.nunique()}R・{d['節'].nunique()}節（{d.day.min()}〜{d.day.max()}）。今回追加 {len(added)}R" + (f"（{', '.join(x[4:6]+'/'+x[6:] for x in newdays)}）" if newdays else "（新しい結果なし）"))
    offx = sorted({f"{a[4:6]}/{a[6:]}〜{b[4:6]}/{b[6:]} {t}" for a, b, g, t in CFG.get('official_grade_periods', {}).get(jcd_s, []) if b >= since and a <= today})
    if offx: lines.append(f"- 公式日程でSG・G1・G2として除外: {', '.join(offx)}")
    if inferred: lines.append(f"- 出走表が残っていない日 {len(inferred)}日はA1の割合でグレードを推定（SG/G1と推定して除外 {len(ex_inf)}日" + (f": {', '.join(ex_inf)}" if ex_inf else "") + "）")
    if unknown: lines.append(f"- ⚠ グレード不明の日（A1が3〜6割。一般戦として分析に含めています）: {', '.join(unknown)}")
    # 追加分の当たり具合
    if added:
        nd = dall[dall.race.isin({l.split('|')[0] for l in added})]
        if len(nd):
            x = nd.assign(rk=ranks(nd, W0)); x = x[x.fin.notna() & (x.rk == 1)]
            lines.append(f"- 追加分で採用式の1位艇: 3連対 {int((x.fin<=3).sum())}/{len(x)}、1着 {int((x.fin==1).sum())}/{len(x)}")
        else:
            lines.append("- 追加分はSG・G1等のため分析対象外")
    # 全体
    allres = best(d, GRv); Wb = allres[0][1]
    names = sorted(d['節'].unique())
    loso_pick = []
    loso = {k: [] for k in list(FORMS) + ['選び直し']}
    if len(names) >= 3:
        for n in names:
            tr = d[d['節'] != n]; te = d[d['節'] == n]
            if te.race.nunique() < 12: continue
            w = best(tr, GRv)[0][1]; loso_pick.append(wstr(w))
            loso['選び直し'].append(stats(te, w)['sep'])
            for fn, fw in FORMS.items(): loso[fn].append(stats(te, fw)['sep'])
    recent = d[d.day >= (datetime.datetime.strptime(d.day.max(), '%Y%m%d') - datetime.timedelta(days=30)).strftime('%Y%m%d')]
    lines += ["", "| 式 | 重み | sep | 1位艇3連対 | 1位艇1着 | 節ごとの検証 sep平均 | 直近30日 sep |", "|---|---|---|---|---|---|---|"]
    rows = [(f"**{v['adopted']}（採用）**", W0, v['adopted'])] + [(k, w, k) for k, w in FORMS.items() if k != v['adopted']] + [("全体最良（参考）", Wb, '選び直し')]
    for lab_, w, lk in rows:
        s = stats(d, w); r = stats(recent, w)
        lo = f"{np.mean(loso[lk])*100:.1f}" if loso[lk] else '-'
        lines.append(f"| {lab_} | {wstr(w)} | {pct(s['sep'])} | {pct(s['top1_3'])}% | {pct(s['top1_1'])}% | {lo} | {pct(r['sep'])} |")
    lines.append("")
    lines.append("「全体最良」の節ごとの検証欄は、毎回その節を除いて式を選び直したときの成績（過学習を差し引いた実力）です。")
    # G3 抜き
    g3 = d[d.grade.astype(str) != 'G3']
    if g3.race.nunique() < d.race.nunique():
        s1 = stats(g3, W0); s2 = stats(g3, FORMS['戸田新'])
        lines.append(f"- G3を除くと（{g3.race.nunique()}R）: 採用式 sep {pct(s1['sep'])}・1位艇3連対 {pct(s1['top1_3'])}% ／ 戸田新 sep {pct(s2['sep'])}")
    # 判定
    lo_b, med, hi = boot(d, Wb, W0)
    sel = np.mean(loso['選び直し']) * 100 if loso['選び直し'] else np.nan
    cur = np.mean(loso[v['adopted']]) * 100 if loso[v['adopted']] else np.nan
    tag = '現行維持'
    if wstr(Wb) != wstr(W0) and lo_b > 0 and sel - cur >= 1.5: tag = '切り替え候補あり'
    # 先行テスト中の候補は、この全データから選んだ重みなので節ごとの検証が甘くなる。比較の「一番良い既存の式」からは外す
    ft_skip = set((v.get('forward_test') or {}).get('forms', [])) - {v['adopted']}
    alt = {k: np.mean(x) * 100 for k, x in loso.items() if x and k in FORMS and k not in ft_skip}
    best_fixed = max(alt, key=alt.get) if alt else v['adopted']
    lines.append(f"- 全体最良 {wstr(Wb)} と採用式の sep 差: {med:+.1f}（95%区間 {lo_b:+.1f}〜{hi:+.1f}）")
    lines.append(f"- 節ごとの検証で一番良い既存の式: {best_fixed}（{alt.get(best_fixed, float('nan')):.1f}）／採用式 {cur:.1f}")
    if loso_pick: lines.append(f"- 節ごとに選び直した重み: {', '.join(loso_pick)}（ばらつきが大きいほど式が安定していない）")
    lines.append(f"- **判定: {tag}**" + ("（区間が0をまたがず、検証でも1.5ポイント以上上回った）" if tag != '現行維持' else ""))
    if tag != '現行維持':
        lines.append("- 注意: この判定だけでは切り替えない。2026/12/10の検証（他の22場で約500Rずつ135区間を試した）では、この判定が出た5区間すべてで、選ばれた式はその後のレースで採用式より悪かった（平均 -1.1）。候補を固定して先行テストで確かめてから判断する")
    # 先行テスト: 固定した候補式を、決めた日以降のレース（式選びに使っていないデータ）だけで比べる
    FT = v.get('forward_test')
    if FT:
        df_ = d[d.day >= FT['from']]
        base = FT['base']; nR = df_.race.nunique()
        lines += ["", f"### 先行テスト（{FT['from'][:4]}/{FT['from'][4:6]}/{FT['from'][6:]} 以降・一般戦 {nR}R）", "",
                  "固定した候補式を、決めた日より後のレースだけで比べます（このレースは式選びに使っていません）。", ""]
        if nR >= 12:
            sb = stats(df_, FORMS[base])
            lines += ["| 式 | 重み | sep | 1位艇3連対 | 1位艇1着 | " + base + "との sep 差（95%区間） |", "|---|---|---|---|---|---|"]
            for nm in [base] + [x for x in FT['forms'] if x != base]:
                s = stats(df_, FORMS[nm])
                if nm == base: dif = '-'
                else:
                    lo_, md_, hi_ = boot(df_, FORMS[nm], FORMS[base], B=500)
                    dif = f"{md_:+.1f}（{lo_:+.1f}〜{hi_:+.1f}）"
                mark = '（採用）' if nm == v['adopted'] else ''
                lines.append(f"| {nm}{mark} | {wstr(FORMS[nm])} | {pct(s['sep'])} | {pct(s['top1_3'])}% | {pct(s['top1_1'])}% | {dif} |")
        else:
            lines.append("- まだレースが少ないため省略")
        if FT.get('rule'): lines.append(f"- 決めてある判断の決まり: {FT['rule']}")
        if set(FT['forms']) - {v['adopted']}:
            lines.append("- 上の表の候補式の「節ごとの検証」は、候補をその同じデータから選んだので甘めの値です。判断はこの先行テスト欄で行います")
    CL, tagc, bfc = corr_section(d, W0, v['adopted'], jcd_s, AC)
    lines += CL
    hos = ''
    if dnew is not None:
        nn = dnew.race.nunique()
        lines += ["", f"### 新モーターでの照合（{HO[:4]}/{HO[4:6]}/{HO[6:]}〜・一般戦 {nn}R）", "",
                  "上の式と補正は旧モーターのデータだけで作ったものです。それを新モーターのレースにそのまま当てた成績です（新モーターのデータは式選びにも補正にも使っていません）。", ""]
        if nn >= 12:
            lines += ["| 式 | sep | 1位艇3連対 | 1位艇1着 |", "|---|---|---|---|"]
            for fn, fw in FORMS.items():
                s = stats(dnew, fw)
                lines.append(f"| {'**' + fn + '（採用）**' if fn == v['adopted'] else fn} | {pct(s['sep'])} | {pct(s['top1_3'])}% | {pct(s['top1_1'])}% |")
            s0 = stats(dnew, W0); hos = f"、新モーター照合 {nn}R sep {pct(s0['sep'])}"
            if nn >= 100:
                ne = est_corr(dnew); cur = AC or CUR_CORR
                lines.append("")
                lines.append("- 新モーターのデータで推定した一周の補正（採用中→新モーターで推定）: " + '、'.join(f"{w}号艇 {cur['一周'][w]:+.2f}→{ne['一周'][w]:+.2f}" for w in range(1, 7)))
            lines.append(f"- 新モーターの一般戦が1,000Rを超えたら、新モーターだけで作り直す目安（いま {nn}R。300R未満は sep が±7程度ぶれる）")
        else:
            lines.append("- まだレースが少ないため省略")
    lines.append("")
    summary.append(f"{v['name']}: 追加{len(added)}R／計{d.race.nunique()}R、採用式 sep {pct(stats(d, W0)['sep'])}、{tag}、補正調整 {tagc}（最良 場専用補正×{bfc}）{hos}")
json.dump(grades, open(GR_PATH, 'w'), indent=0, sort_keys=True)
lines = lines[:1] + ["", "**要約** " + ' ／ '.join(summary)] + lines[1:]
rep = '\n'.join(lines)
os.makedirs(os.path.join(HERE, 'reports'), exist_ok=True)
open(os.path.join(HERE, 'reports', today + '.md'), 'w').write(rep)
print(rep)
