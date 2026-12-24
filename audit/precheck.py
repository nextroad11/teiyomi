#!/usr/bin/env python3
"""結論を言う前の監視（12/11 殿「守られているか監視するシステムを作って。今後全ての問いに対する結論をいう前に、その監視システムを通せ」）

使い方: python3 audit/precheck.py 下書き.txt 根拠.json
  下書き.txt … 殿に送る文そのもの（この文と最後に送る文が一致しないと、送る前の門（stop_gate.py）で止まる）
  根拠.json  … 下書きに書いた主張・数字・レース・成績・変更・線の根拠（形は README の通り）
結果は PASS / FAIL と理由。記録は /home/claude/audit_logs/（リポジトリには入れない。数字が入るため）。
CLAUDE.md の「正解がまだない問いへの向き合い方」と行動規範を、機械で確かめられるところだけ強制する。
機械で確かめられないこと（推論の質・聞かれたことに答えているか）は、ここでは確かめられないことを結果に必ず書く。
"""
import json, re, sys, hashlib, datetime, os

LOGDIR = os.environ.get('AUDIT_LOGDIR', '/home/claude/audit_logs')
VENUES = {1:'桐生',2:'戸田',3:'江戸川',4:'平和島',5:'多摩川',6:'浜名湖',7:'蒲郡',8:'常滑',9:'津',10:'三国',11:'びわこ',12:'住之江',13:'尼崎',14:'鳴門',15:'丸亀',16:'児島',17:'宮島',18:'徳山',19:'下関',20:'若松',21:'芦屋',22:'福岡',23:'唐津',24:'大村'}
CLASSES = {'VERIFIED','INFERRED','HYPOTHESIS','UNKNOWN','CONFLICT'}
HEDGE = ['推測','未確認','分から','分かりません','可能性','見込み','かもしれ','と見て','言えません','INFERRED','HYPOTHESIS','UNKNOWN','CONFLICT','確かめていません','仮定']
# 足スコアの返事で持ち出さない言葉（2026-12-23 殿「議題からズレるな」）。殿から出たときは tono_raised に引用
ASHI_OFFTOPIC = ['オッズ','人気','回収','儲','収支','払戻','期待値','舟券','損益']
BANNED = ['必ず当たる','必ず儲かる','確実に当たる','絶対当たる','儲かります','必勝']
UNIT = r'(%|％|R|円|倍|本|点|件|ポイント|pt)'
NUM_RE = re.compile(r'(?<![\d/:\-])(\d[\d,]*(?:\.\d+)?)\s*' + UNIT)

def norm_num(s):
    s = s.replace(',', '').replace('％', '%').replace(' ', '')
    return s

def norm_text(t):
    return re.sub(r'\s+', '', t)

def sentences(t):
    return [x for x in re.split(r'(?<=[。\n])', t) if x.strip()]

def ymd(s):
    s = re.sub(r'\D', '', str(s))[:8]
    return s

def check(draft, ev):
    fails, warns = [], []
    claims = ev.get('claims', [])
    # 1. 主張の分類
    for i, c in enumerate(claims):
        if c.get('class') not in CLASSES:
            fails.append(f'主張{i+1}「{c.get("text","")[:30]}」の分類が無い・不正（VERIFIED/INFERRED/HYPOTHESIS/UNKNOWN/CONFLICT）')
    # 2. 数字：下書きの単位つきの数字は、2通りの計算が一致した主張に載っているか、文中に「未確認」があること
    known = {}
    for c in claims:
        for n in c.get('numbers', []):
            known[norm_num(n)] = c
    for s in sentences(draft):
        for m in NUM_RE.finditer(s):
            if m.group(2) == 'R' and any(s[:m.start()].rstrip().endswith(v) for v in VENUES.values()):
                continue  # 「三国5R」のようなレース名は数字の主張ではない（レース名の照合は4で行う）
            tok = norm_num(m.group(1) + m.group(2))
            c = known.get(tok)
            if c is None:
                if '未確認' not in s:
                    fails.append(f'数字「{m.group(0)}」の根拠が根拠.json に無い（文：{s.strip()[:40]}）')
                continue
            if c.get('class') == 'VERIFIED':
                a, b = c.get('a'), c.get('b')
                if a is None or b is None:
                    fails.append(f'数字「{m.group(0)}」がVERIFIEDなのに2通りの計算（a・b）が無い')
                elif str(a) != str(b):
                    fails.append(f'数字「{m.group(0)}」の2通りの計算が一致しない（{a} / {b}）')
            elif c.get('class') in ('HYPOTHESIS', 'UNKNOWN', 'CONFLICT', 'INFERRED') and not any(h in s for h in HEDGE) and '未確認' not in s:
                fails.append(f'数字「{m.group(0)}」は{c.get("class")}なのに、文が断定になっている（文：{s.strip()[:40]}）')
    # 3. 確かめていない主張を断定していないか
    for c in claims:
        if c.get('class') in ('HYPOTHESIS', 'UNKNOWN', 'CONFLICT', 'INFERRED'):
            key = c.get('quote')  # 下書きの中の該当部分（そのまま）
            if not key:
                fails.append(f'{c.get("class")}の主張「{c.get("text","")[:30]}」に、下書きの該当部分（quote）が無い')
                continue
            ss = [s for s in sentences(draft) if norm_text(key) in norm_text(s)]
            if not ss:
                fails.append(f'quote「{key[:30]}」が下書きに見つからない')
            elif not any(any(h in s for h in HEDGE) for s in ss):
                fails.append(f'{c.get("class")}の主張「{key[:30]}」が断定の書き方（推測・未確認・分からない等を書く）')
    # 4. レースの名前：「場名＋数字R」は根拠のレースIDと照らし合わせる
    races = {}
    for r in ev.get('races', []):
        m = re.match(r'(\d{8})-(\d{2})-(\d{2})', r.get('id', ''))
        if not m:
            fails.append(f'レースID「{r.get("id")}」の形が違う'); continue
        races[(VENUES.get(int(m.group(2))), int(m.group(3)))] = r['id']
    for m in re.finditer('(' + '|'.join(VENUES.values()) + r')\s*(\d{1,2})\s*R', draft):
        if (m.group(1), int(m.group(2))) not in races:
            fails.append(f'「{m.group(0)}」が根拠のレースID（場コード→場名）と合わない・根拠に無い')
    # 5. 成績から結論を言うとき：選んだ期間と確かめた期間が分かれているか、件数と偶然の確率があるか
    for p in ev.get('perf', []):
        lab = p.get('text', '')[:30]
        if not p.get('n'):
            fails.append(f'成績「{lab}」に件数（n）が無い')
        if p.get('conclusion'):
            sel, tst = p.get('select'), p.get('test')
            if not tst:
                fails.append(f'成績「{lab}」から結論を言うのに、確かめた期間（test）が無い')
            elif sel:
                s0, s1 = [ymd(x) for x in sel.split('-')]
                t0, t1 = [ymd(x) for x in tst.split('-')]
                if not (t0 > s1 or t1 < s0):
                    fails.append(f'成績「{lab}」は選んだ期間と確かめた期間が重なっている（同じデータで選んで確かめている）')
            if (p.get('n') or 0) < 50 and p.get('chance') in (None, ''):
                fails.append(f'成績「{lab}」は{p.get("n")}件と少ないのに、偶然でも起きる確率（chance）が無い')
    # 6. 決まりの変更：変えた日より後にだけ当てはめる（殿の明示の指示があれば別）
    for c in ev.get('changes', []):
        lab = c.get('what', '')[:30]
        ca, af = ymd(c.get('changed_at', '')), ymd(c.get('applies_from', ''))
        if not ca or not af:
            fails.append(f'変更「{lab}」に changed_at・applies_from が無い')
        elif af < ca and not c.get('tono'):
            fails.append(f'変更「{lab}」を変えた日（{ca}）より前から当てはめている（結果が出たあとの書き換え）。殿の指示なら tono に引用を書く')
        elif af == ca and not c.get('tono') and not (c.get('first_race_at') and str(c.get('changed_at')) < str(c.get('first_race_at'))):
            # 同じ日：その日の最初のレースの締切（first_race_at）より前に変えたときだけ通す
            fails.append(f'変更「{lab}」を変えた日（{ca}）当日から当てはめている。その日の最初の締切（first_race_at）より前に変えたなら書く。殿の指示なら tono')
        elif False and not c.get('tono'):
            fails.append(f'変更「{lab}」を変えた日（{ca}）以前から当てはめている（結果が出たあとの書き換え）。殿の指示なら tono に引用を書く')
        if not c.get('approved_by'):
            fails.append(f'変更「{lab}」に承認（approved_by：殿の言葉の引用）が無い')
    # 7. 線（しきい値）：根拠の種類
    for t in ev.get('thresholds', []):
        b = t.get('basis')
        if b not in ('prereg', 'breakeven', 'tono', 'validated'):
            fails.append(f'線「{t.get("what","")[:30]}」の根拠が無い（prereg・breakeven・tono・validated のどれか）')
        if b == 'validated' and not t.get('test'):
            fails.append(f'線「{t.get("what","")[:30]}」は validated なのに確かめた期間（test）が無い')
    # 8. 言ってはいけない言葉
    for w in BANNED:
        if w in draft:
            fails.append(f'「{w}」は使えない')
    # 8-2. 足スコアの議題（12/23 殿「議題からズレるな」）
    if '足スコア' in draft or ev.get('topic') == 'ashi':
        if not str(ev.get('question', '')).strip():
            fails.append('足スコアの返事なのに、殿の問いの書き直し（question）が無い')
        hit = [w for w in ASHI_OFFTOPIC if w in draft]
        if hit and not str(ev.get('tono_raised', '')).strip():
            fails.append('足スコアの議題（舟足を正しく見分けて目の前のレースを当てる）の外の言葉「' + '・'.join(hit) + '」が出ている。殿から出た話なら tono_raised に殿の言葉を引用する')
    # 9. どこまで分かっていて、どこから分からないかの開示（12/11 殿）
    #    結論・数字・成績を含む返事は、根拠.json の scope に known（分かっていること）と unknown（分からないこと）を書き、
    #    下書きにも見出し（分かっていること／分からないこと 等）と、その中身をそのまま載せる。
    #    分からないことが本当に無いときは unknown_none_reason に理由を書く。結論の無い返事（了解など）は kind:"ack"。
    has_content = bool(claims or ev.get('perf') or ev.get('changes') or ev.get('thresholds') or NUM_RE.search(draft))
    if ev.get('kind') == 'ack' and has_content:
        fails.append('kind:"ack"（結論なし）なのに、数字・主張・成績・変更が入っている')
    if has_content and ev.get('kind') != 'ack':
        sc = ev.get('scope') or {}
        known, unknown = sc.get('known') or [], sc.get('unknown') or []
        if not known:
            fails.append('分かっていること（scope.known）が無い')
        if not unknown and not sc.get('unknown_none_reason'):
            fails.append('分からないこと（scope.unknown）が無い。本当に無いなら unknown_none_reason に理由を書く')
        K_MARK = ['分かっていること', '確かめたこと', '確かめ済み']
        U_MARK = ['分からないこと', '確かめていないこと', '未確認のこと', 'まだ分からない']
        if known and not any(m in draft for m in K_MARK):
            fails.append('下書きに「分かっていること」の見出しが無い（' + '・'.join(K_MARK) + ' のどれか）')
        if (unknown or sc.get('unknown_none_reason')) and not any(m in draft for m in U_MARK):
            fails.append('下書きに「分からないこと」の見出しが無い（' + '・'.join(U_MARK) + ' のどれか）')
        nd = norm_text(draft)
        for x in known + unknown:
            if norm_text(x) not in nd:
                fails.append(f'scope の「{x[:30]}」が下書きにそのまま載っていない')
        if sc.get('unknown_none_reason') and norm_text(sc['unknown_none_reason']) not in nd:
            fails.append('unknown_none_reason が下書きに載っていない')
    # 10. 機械で確かめられないこと
    warns.append('機械では確かめられない：推論の正しさ・聞かれたことに答えているか・根拠.json が実際の計算と合っているか（根拠.json は自分で書くため）')
    return fails, warns

def main():
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(2)
    draft = open(sys.argv[1], encoding='utf8').read()
    ev = json.load(open(sys.argv[2], encoding='utf8'))
    fails, warns = check(draft, ev)
    ok = not fails
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    rec = dict(at=now.isoformat(), result='PASS' if ok else 'FAIL', fails=fails, warns=warns,
               hash=hashlib.sha256(norm_text(draft).encode()).hexdigest(), question=ev.get('question', ''))
    os.makedirs(LOGDIR, exist_ok=True)
    with open(os.path.join(LOGDIR, 'checks.jsonl'), 'a', encoding='utf8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')
    print('PASS' if ok else 'FAIL')
    for x in fails: print(' ✗', x)
    for x in warns: print(' △', x)
    sys.exit(0 if ok else 1)

if __name__ == '__main__':
    main()
