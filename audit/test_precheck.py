#!/usr/bin/env python3
"""precheck.py と stop_gate.py の自動テスト。12/10〜11 に実際に起きた誤りを、止められるかで確かめる。"""
import json, os, subprocess, sys, tempfile
D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, D)
import precheck
ok = 0; ng = 0
SC = dict(known=['分かった'], unknown=['分からない'])
TAIL = '\n分かっていること：分かった\n分からないこと：分からない'
def case(name, draft, ev, expect_pass, must=None, raw=False):
    global ok, ng
    if not raw and 'scope' not in ev and ev.get('kind') != 'ack':
        ev = dict(ev, scope=SC); draft = draft + TAIL
    f, _ = precheck.check(draft, ev)
    res = not f
    good = (res == expect_pass) and (must is None or any(must in x for x in f))
    print(('OK ' if good else 'NG ') + name + ('' if good else f'  → {f}'))
    ok += good; ng += (not good)

V = lambda nums, a, b: [dict(text='x', **{'class': 'VERIFIED'}, numbers=nums, a=a, b=b)]
# 場の名前の間違い（12/11「福岡5R」→ 実は三国5R）
case('場名の取り違え', '福岡5R（A2）：的中', dict(claims=[], races=[dict(id='20261211-10-05')]), False, '福岡5R')
case('場名が正しい', '三国5R（A2）：的中', dict(claims=[], races=[dict(id='20261211-10-05')]), True)
# 足スコアの議題から外れる（12/23 殿「議題からズレるな」）
case('足スコアでオッズを持ち出す', '足スコアがオッズに織り込まれているかが一番の穴です。', dict(claims=[], question='23場の足スコアを率直に'), False, '議題')
case('足スコアで人気を持ち出す', '足スコアと人気が食い違ったレースを調べます。', dict(claims=[], question='予想の比べ方'), False, '議題')
case('殿が出した話なら通す', '足スコアとオッズの関係を調べます。', dict(claims=[], question='オッズとの関係', tono_raised='殿「オッズとの関係も見て」'), True)
case('足スコアで問いの書き直しなし', '足スコアの見分けを調べます。', dict(claims=[]), False, 'question')
case('足スコアで議題どおり', '足スコアの見分けを調べます。', dict(claims=[], question='見分けの精度'), True)
# 根拠の無い数字
case('根拠の無い数字', '回収率は126%でした。', dict(claims=[]), False, '126%')
case('2通りが一致しない', '回収率は126%でした。', dict(claims=V(['126%'], '126', '125')), False, '一致しない')
case('2通りが一致', '回収率は126%でした。', dict(claims=V(['126%'], '126', '126')), True)
case('未確認と書けば通る', '払戻は145,680円です（未確認）。', dict(claims=[]), True)
# 推測を断定（11/12〜19は信用できない、と測らずに断定した件）
case('推測を断定', '11/12〜19の結果は信用できません。', dict(claims=[{'text': 'リーク', 'class': 'HYPOTHESIS', 'quote': '11/12〜19の結果は信用できません'}]), False, '断定')
case('推測と書く', '11/12〜19の結果は信用できない可能性があります（未確認）。', dict(claims=[{'text': 'リーク', 'class': 'HYPOTHESIS', 'quote': '11/12〜19の結果は信用できない'}]), True)
# 同じデータで選んで確かめた（15倍上限）
case('同じ期間で選んで確かめた', 'B1は15倍以上を見送ります。', dict(claims=[], perf=[dict(text='B1 10〜15倍', n=31, select='20261112-20261210', test='20261112-20261210', chance='0.3', conclusion=True)]), False, '重なっている')
case('件数が少なく偶然の確率なし', 'x', dict(claims=[], perf=[dict(text='B1 15倍以上', n=23, select='20261112-20261130', test='20261201-20261210', conclusion=True)]), False, '偶然')
case('確かめた期間なし', 'x', dict(claims=[], perf=[dict(text='A', n=100, select='20261112-20261130', conclusion=True)]), False, 'test')
# 根拠の無い線
case('根拠の無い線', 'x', dict(claims=[], thresholds=[dict(what='15倍未満', basis='none')]), False, '線')
case('損益分岐の線', 'x', dict(claims=[], thresholds=[dict(what='合成5倍以上', basis='breakeven')]), True)
# 結果が出たあとの書き換え
case('当日に遡って変更（殿の指示なし）', 'x', dict(claims=[], changes=[dict(what='B1上限外し', changed_at='2026-12-11T14:10', applies_from='20261211', approved_by='殿「外せ」')]), False, '当日')
case('当日に遡って変更（殿の指示あり）', 'x', dict(claims=[], changes=[dict(what='B1上限外し', changed_at='2026-12-11T14:10', applies_from='20261211', approved_by='殿「外せ」', tono='殿「今日の記録も変えろ」')]), True)
case('当日・最初の締切より前に変更', 'x', dict(claims=[], changes=[dict(what='4点', changed_at='2026-12-12T00:05', applies_from='20261212', first_race_at='2026-12-12T08:30', approved_by='殿')]), True)
case('当日・締切のあとに変更', 'x', dict(claims=[], changes=[dict(what='4点', changed_at='2026-12-12T14:10', applies_from='20261212', first_race_at='2026-12-12T08:30', approved_by='殿')]), False, '当日')
case('承認の無い変更', 'x', dict(claims=[], changes=[dict(what='x', changed_at='2026-12-11', applies_from='20261212')]), False, '承認')
case('言ってはいけない言葉', '必ず当たるレースです', dict(claims=[]), False, '必ず当たる')
case('分類の無い主張', 'x', dict(claims=[dict(text='y')]), False, '分類')

# 開示（12/11 殿「どこまでわかっていて、どこからわからないかを明確に開示する」）
case('開示なし（数字あり）', '回収率は126%でした。', dict(claims=V(['126%'], '126', '126')), False, 'scope', raw=True)
case('分からないことが無い', '回収率は126%でした。\n分かっていること：A', dict(claims=V(['126%'], '126', '126'), scope=dict(known=['A'])), False, '分からないこと', raw=True)
case('見出しが無い', '回収率は126%でした。A。B。', dict(claims=V(['126%'], '126', '126'), scope=dict(known=['A'], unknown=['B'])), False, '見出し', raw=True)
case('中身が載っていない', '回収率は126%でした。\n分かっていること：A\n分からないこと：なし', dict(claims=V(['126%'], '126', '126'), scope=dict(known=['A'], unknown=['この先も勝つか'])), False, 'そのまま', raw=True)
case('きちんと開示', '回収率は126%でした。\n分かっていること：A\n分からないこと：この先も勝つか', dict(claims=V(['126%'], '126', '126'), scope=dict(known=['A'], unknown=['この先も勝つか'])), True, raw=True)
case('了解だけの返事', '了解しました。', dict(kind='ack'), True, raw=True)
case('了解扱いで数字を出す', '了解。126%です。', dict(kind='ack'), False, 'ack', raw=True)

# stop_gate.py：PASS した下書きと最後の返事が一致しないと止める
with tempfile.TemporaryDirectory() as td:
    env = dict(os.environ, AUDIT_LOGDIR=td)
    tr = os.path.join(td, 't.jsonl')
    def write_tr(final):
        with open(tr, 'w') as f:
            f.write(json.dumps(dict(type='user', uuid='u1', timestamp='2026-12-11T06:00:00Z', message=dict(role='user', content='質問'))) + '\n')
            f.write(json.dumps(dict(type='assistant', message=dict(content=[dict(type='text', text=final)]))) + '\n')
    def gate():
        return subprocess.run([sys.executable, os.path.join(D, 'stop_gate.py')], input=json.dumps(dict(transcript_path=tr)), text=True, capture_output=True, env=env).returncode
    write_tr('答えです。')
    r1 = gate()
    dr = os.path.join(td, 'd.txt'); open(dr, 'w').write('答えです。'); ev = os.path.join(td, 'e.json'); json.dump(dict(claims=[]), open(ev, 'w'))
    subprocess.run([sys.executable, os.path.join(D, 'precheck.py'), dr, ev], env=env, capture_output=True)
    r2 = gate()
    write_tr('答えです。でも書き足した。')
    r3 = gate()
    for name, got, exp in [('門：監視を通していない返事を止める', r1, 2), ('門：PASSした文と同じなら通す', r2, 0), ('門：PASSのあとに書き換えた返事を止める', r3, 2)]:
        good = got == exp; print(('OK ' if good else 'NG ') + name + ('' if good else f' → {got}')); ok += good; ng += (not good)
print(f'合計 OK {ok} / NG {ng}')
sys.exit(1 if ng else 0)
