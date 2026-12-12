import json,os,math
K=[f'{x}-{y}-{z}' for x in range(1,7) for y in range(1,7) for z in range(1,7) if len({x,y,z})==3]
def alloc(keys,O,money):
  odds=[O[k] for k in keys];I=sum(1/x for x in odds);st=[max(100,math.floor(money/I/x/100)*100) for x in odds];tot=sum(st)
  while tot+100<=money:
    i=min(range(len(st)),key=lambda j:st[j]*odds[j]);st[i]+=100;tot+=100
  while tot>money:
    i=max(range(len(st)),key=lambda j:st[j]*odds[j]);st[i]-=100;tot-=100
  return dict(zip(keys,st)),tot
RAWO={};RAWR={}
for fn in os.listdir('/home/claude/raw/odds'):
  if os.path.getsize('/home/claude/raw/odds/'+fn)>0: RAWO.update(json.load(open('/home/claude/raw/odds/'+fn)).get('races') or {})
RAWO.update(json.load(open('odds1211.json'))['races'])
for fn in os.listdir('/home/claude/raw'):
  if fn.endswith('.json'):
    for r in json.load(open('/home/claude/raw/'+fn)).get('races',[]): RAWR[r['id']]=r
for r in json.load(open('raw1211.json'))['races']: RAWR[r['id']]=r
FX=json.load(open('/home/claude/keys/fx.json'))+json.load(open('/home/claude/keys/fx1211.json'))
RULE={'yo':(9,0.35,2.0,3.0,11700),'tk':(4,0.25,3.0,1e9,12000)}
out={kd:{m:{s:[] for s in 'AB'} for m in ('eq','al')} for kd in RULE}
for f in FX:
  if f.get('cancel') or not f['p'] or not f['res'] or not f['ex'] or not f['od'] or not f.get('preAt'): continue
  if f['gr'] not in ('ippan','G3','G3b') or f['kd'] not in RULE: continue
  N,ml,lo,hi,T=RULE[f['kd']];P=dict(zip(K,f['p']))
  if 1-sum(P[k] for k in K if k[0]=='1')>ml: continue
  ks=sorted([k for k in K if k[0]=='1'],key=lambda k:-P[k])[:N]
  for src in 'AB':
    if src=='A': O=dict(zip(K,f['od']));res,pay=f['res'],f['pay']
    else:
      o=(RAWO.get(f['id']) or {}).get('pre',{}).get('o',{});O={k:o.get(k) for k in ks};rr=RAWR[f['id']]['result'];res,pay=rr['order'],rr['payout']
    if not all(O.get(k) for k in ks): continue
    syn=1/sum(1/O[k] for k in ks)
    if not(lo<=syn<hi): continue
    u=T//N//100*100;eq={k:u for k in ks};al,_=alloc(ks,O,T)
    for m,stk in (('eq',eq),('al',al)):
      out[f['kd']][m][src].append((f['id'],sum(stk.values()),stk.get(res,0)*pay//100))
def st(Z):
  Z=sorted(Z);I=sum(z[1] for z in Z);G=sum(z[2] for z in Z);mx=max([z[2] for z in Z] or [0])
  ls=cur=0;bal=peak=dd=0
  for z in Z:
    cur=0 if z[2] else cur+1;ls=max(ls,cur);bal+=z[2]-z[1];peak=max(peak,bal);dd=max(dd,peak-bal)
  per=Z[0][1] if Z else 1
  return dict(n=len(Z),I=I,G=G,pl=G-I,roi=round(G/I*100) if I else 0,rmx=round((G-mx)/I*100) if I else 0,ls=ls,dd=dd,ddx=round(dd/per,1))
for kd in RULE:
  for m in ('eq','al'):
    for nm,f in [('前',lambda i:i[:8]<='20261130'),('後',lambda i:i[:8]>='20261201'),('計',lambda i:True)]:
      a=st([z for z in out[kd][m]['A'] if f(z[0])]);b=st([z for z in out[kd][m]['B'] if f(z[0])])
      print(kd,m,nm,a,'一致' if a==b else ('B',b))
