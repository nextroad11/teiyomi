import json,os,math,itertools
exec(open('alloc_cmp.py').read().split("FX=")[0])
FX={f['id']:f for f in json.load(open('/home/claude/keys/fx.json'))+json.load(open('/home/claude/keys/fx1211.json'))}
IDS=json.load(open('ana_ids.json'))['ids']
def races(cls,N,lo,mode,src):
  Z=[]
  for i,c in IDS:
    if c!=cls:continue
    f=FX[i];P=dict(zip(K,f['p']))
    ks=sorted([k for k in K if k[0]!='1'],key=lambda k:-P[k])[:N]
    if src=='A': O=dict(zip(K,f['od']));res,pay=f['res'],f['pay']
    else:
      o=(RAWO.get(i) or {}).get('pre',{}).get('o',{});O={k:o.get(k) for k in ks};rr=RAWR[i]['result'];res,pay=rr['order'],rr['payout']
    if not all(O.get(k) for k in ks):continue
    syn=1/sum(1/O[k] for k in ks)
    if syn<lo:continue
    if mode=='eq': u=12000//N//100*100;stk={k:u for k in ks}
    else: stk,_=alloc(ks,O,12000)
    Z.append((i,sum(stk.values()),stk.get(res,0)*pay//100,syn))
  return Z
def st(Z):
  Z=sorted(Z);n=len(Z)
  if not n:return dict(n=0,h=0,roi=0,rmx=0,pl=0,ls=0,ddx=0,hr=0,be=0)
  I=sum(z[1] for z in Z);G=sum(z[2] for z in Z);mx=max(z[2] for z in Z);h=sum(z[2]>0 for z in Z)
  ls=cur=0;bal=peak=dd=0
  for z in Z:
    cur=0 if z[2] else cur+1;ls=max(ls,cur);bal+=z[2]-z[1];peak=max(peak,bal);dd=max(dd,peak-bal)
  return dict(n=n,h=h,hr=round(h/n*100,1),be=round(sum(1/z[3] for z in Z)/n*100,1),roi=round(G/I*100),rmx=round((G-mx)/I*100),pl=G-I,ls=ls,ddx=round(dd/12000,1))
P1=lambda i:i[:8]<='20261130';P2=lambda i:i[:8]>='20261201'
