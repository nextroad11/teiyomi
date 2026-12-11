#!/usr/bin/env python3
"""送る前の門（Stop フック）：殿の質問への最後の返事が、precheck.py を PASS した下書きと同じでなければ止める。
（12/11 殿「今後全ての問いに対する結論をいう前に、その監視システムを通せ」）
- 殿の本物のメッセージ（ツールの結果・自動の通知を除く）のあとの最後の返事が対象。
- 同じ質問で2回止めても直らないときは、止めるのをやめて violations.jsonl に違反として残す（無限に止まらないように）。
"""
import json, sys, os, re, hashlib, datetime
LOGDIR = os.environ.get('AUDIT_LOGDIR', '/home/claude/audit_logs')

def norm_text(t): return re.sub(r'\s+', '', t)

def is_human(o):
    if o.get('type') != 'user' or o.get('isMeta'): return False
    c = (o.get('message') or {}).get('content')
    if isinstance(c, list):
        if any(isinstance(x, dict) and x.get('type') == 'tool_result' for x in c): return False
        c = ''.join(x.get('text', '') for x in c if isinstance(x, dict))
    if not isinstance(c, str) or not c.strip(): return False
    body = re.sub(r'<system-reminder>.*?</system-reminder>', '', c, flags=re.S).strip()
    if not body or body.startswith('<task-notification>') or 'SYSTEM NOTIFICATION - NOT USER INPUT' in c: return False
    return True

def main():
    try: inp = json.load(sys.stdin)
    except Exception: sys.exit(0)
    tp = inp.get('transcript_path')
    if not tp or not os.path.exists(tp): sys.exit(0)
    L = []
    for line in open(tp, encoding='utf8'):
        try: L.append(json.loads(line))
        except Exception: pass
    ui = max((i for i, o in enumerate(L) if is_human(o)), default=None)
    if ui is None: sys.exit(0)
    uts = L[ui].get('timestamp', '')
    final = ''
    for o in L[ui + 1:]:
        if o.get('type') == 'assistant':
            c = (o.get('message') or {}).get('content') or []
            t = ''.join(x.get('text', '') for x in c if isinstance(x, dict) and x.get('type') == 'text')
            if t.strip(): final = t
    if not final.strip(): sys.exit(0)
    h = hashlib.sha256(norm_text(final).encode()).hexdigest()
    ok = False
    p = os.path.join(LOGDIR, 'checks.jsonl')
    if os.path.exists(p):
        for line in open(p, encoding='utf8'):
            try: r = json.loads(line)
            except Exception: continue
            if r.get('result') == 'PASS' and r.get('hash') == h:
                ok = True
    if ok: sys.exit(0)
    # 何回止めたか（同じ質問ごと）
    os.makedirs(LOGDIR, exist_ok=True)
    cp = os.path.join(LOGDIR, 'gate_blocks.json')
    try: cnt = json.load(open(cp))
    except Exception: cnt = {}
    key = L[ui].get('uuid', uts)
    cnt[key] = cnt.get(key, 0) + 1
    json.dump(cnt, open(cp, 'w'))
    if cnt[key] > 2:
        with open(os.path.join(LOGDIR, 'violations.jsonl'), 'a', encoding='utf8') as f:
            f.write(json.dumps(dict(at=datetime.datetime.now().isoformat(), question_at=uts, final_head=final[:80]), ensure_ascii=False) + '\n')
        print('監視の門：2回止めても通らなかったので違反として記録しました（audit_logs/violations.jsonl）。殿にそのことを伝えること。', file=sys.stderr)
        sys.exit(0)
    print('監視の門：この返事は precheck.py を PASS した下書きと一致しません。返事の文を下書きファイルに書き、'
          '根拠.json を作って `python3 /home/claude/teiyomi/audit/precheck.py 下書き 根拠.json` を通し、PASS した文をそのまま返事として出し直すこと。', file=sys.stderr)
    sys.exit(2)

if __name__ == '__main__':
    main()
