exec(open("ana_rev.py").read())
import collections
FXL=json.load(open('/home/claude/keys/fx.json'))+json.load(open('/home/claude/keys/fx1211.json'))
by=collections.defaultdict(list)
for f in FXL:
  if f.get('tobu0') is not None: by[f['id'][:8]].append(f)
RANK={}
for d,L in by.items():
  n=len(L)
  for i,f in enumerate(sorted(L,key=lambda f:-f['tobu0'])): RANK[f['id']]=(i,n)
def eligible(f): return f['gr'] in('ippan','G3','G3b') and not f['toku'] and f['jcd']!=3 and f['ex'] and f['od'] and f.get('preAt') and f['res'] and not f.get('cancel')
def sel(kind,v):
  out=[]
  for f in FXL:
    if f.get('tobu0') is None or not eligible(f): continue
    if kind=='share':
      i,n=RANK[f['id']]
      if i>=max(1,round(n*v)): continue
    else:
      if f['tobu0']<v: continue
    out.append(f['id'])
  return out
FORMS=[('A2',6,0,'①'),('A2',6,3,'②'),('A2',6,5,'③'),('B1',3,20,'④'),('B1',6,10,'⑤')]
def races_ids(ids,cls,N,lo,src):
  Z=[]
  for i in ids:
    f=FX[i]
    if f['cls'][0]!=cls: continue
    P=dict(zip(K,f['p']));ks=sorted([k for k in K if k[0]!='1'],key=lambda k:-P[k])[:N]
    if src=='A': O=dict(zip(K,f['od']));res,pay=f['res'],f['pay']
    else:
      o=(RAWO.get(i) or {}).get('pre',{}).get('o',{});O={k:o.get(k) for k in ks};rr=RAWR[i]['result'];res,pay=rr['order'],rr['payout']
    if not all(O.get(k) for k in ks): continue
    syn=1/sum(1/O[k] for k in ks)
    if syn<lo: continue
    u=12000//N//100*100;Z.append((i,u*N,u*pay//100 if res in ks else 0,syn))
  return Z
FX={f['id']:f for f in FXL}
def passes(s,t): return s['roi']>100 and t['n']>=15 and t['roi']>100 and t['rmx']>100
res=[];mis=0
for kind,vals in (('share',[0.05,0.10,0.15,0.20,0.30,0.40,0.50,0.70,1.0]),('abs',[0.3,0.4,0.5,0.6,0.7,0.8])):
  for v in vals:
    ids=sel(kind,v)
    for cls,N,lo,lab in FORMS:
      A=races_ids(ids,cls,N,lo,'A');B=races_ids(ids,cls,N,lo,'B')
      s1,s2,sa=st([z for z in A if P1(z[0])]),st([z for z in A if P2(z[0])]),st(A)
      mis+=(s1,s2,sa)!=(st([z for z in B if P1(z[0])]),st([z for z in B if P2(z[0])]),st(B))
      res.append((kind,v,lab,s1,s2,sa,passes(s1,s2),passes(s2,s1)))
print('不一致',mis,'候補',len(res))
for r in res: print(r[0],r[1],r[2],'計',r[5]['n'],r[5]['h'],r[5]['roi'],r[5]['rmx'],'前',r[3]['n'],r[3]['roi'],r[3]['rmx'],'後',r[4]['n'],r[4]['roi'],r[4]['rmx'],'連敗',r[5]['ls'],'落込',r[5]['ddx'],'合格' if r[6] and r[7] else ('片方' if r[6] or r[7] else ''))
json.dump(res,open('ana_sel.json','w'))
