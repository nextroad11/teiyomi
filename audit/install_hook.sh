#!/bin/bash
# 送る前の門（stop_gate.py）をこの作業環境の Stop フックに入れる。新しい作業環境では最初に1回実行する。
set -e
mkdir -p /home/claude/.claude /home/claude/audit_logs
python3 - <<'PY'
import json,os
p='/home/claude/.claude/settings.json'
d=json.load(open(p)) if os.path.exists(p) else {}
H=d.setdefault('hooks',{}).setdefault('Stop',[])
cmd='python3 /home/claude/teiyomi/audit/stop_gate.py'
if not any(h.get('command')==cmd for e in H for h in e.get('hooks',[])):
    H.append({'matcher':'','hooks':[{'type':'command','command':cmd}]})
json.dump(d,open(p,'w'),ensure_ascii=False,indent=1)
print('入れました:',p)
PY
