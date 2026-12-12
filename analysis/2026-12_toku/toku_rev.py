exec(open("ana_rev.py").read())
FXL=json.load(open('/home/claude/keys/fx.json'))+json.load(open('/home/claude/keys/fx1211.json'))
FX={f['id']:f for f in FXL}
def tsel(lose=0.45,acnt=3,cls1='A1'):
  out=[]
  for f in FXL:
    c=f['cls'];c1=c[0] or ''
    if f['jcd']==3 or f['gr'] not in('ippan','G3','G3b'): continue
    if cls1=='A1' and c1!='A1': continue
    if cls1=='A' and not c1.startswith('A'): continue
    if sum(1 for x in c[1:] if (x or '').startswith('A'))<acnt: continue
    if f.get('ink0') is None or f['ink0']<lose: continue
    if not(f['ex'] and f['od'] and f.get('preAt') and f['res'] and not f.get('cancel')): continue
    out.append(f['id'])
  return out
def truns(ids,N,lo,mode,src):
  Z=[]
  for i in ids:
    f=FX[i];P=dict(zip(K,f['p']));ks=sorted([k for k in K if k[0]!='1'],key=lambda k:-P[k])[:N]
    if src=='A': O=dict(zip(K,f['od']));res,pay=f['res'],f['pay']
    else:
      o=(RAWO.get(i) or {}).get('pre',{}).get('o',{});O={k:o.get(k) for k in ks};rr=RAWR[i]['result'];res,pay=rr['order'],rr['payout']
    if not all(O.get(k) for k in ks): continue
    syn=1/sum(1/O[k] for k in ks)
    if syn<lo: continue
    if mode=='eq': u=12000//N//100*100;stk={k:u for k in ks}
    else: stk,_=alloc(ks,O,12000)
    Z.append((i,sum(stk.values()),stk.get(res,0)*pay//100,syn))
  return Z
def passes(s,t): return s['roi']>100 and t['n']>=15 and t['roi']>100 and t['rmx']>100
