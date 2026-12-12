exec(open('toku_rev.py').read())
res=[];mis=0
for var,vals in (('lose',[0,0.35,0.40,0.45,0.50,0.55,0.60]),('acnt',[0,1,2,3,4,5])):
  for v in vals:
    ids=tsel(lose=v) if var=='lose' else tsel(acnt=v)
    for N,lo,mode,lab in ((12,5,'al','ア'),(15,5,'al','イ')):
      A=truns(ids,N,lo,mode,'A');B=truns(ids,N,lo,mode,'B')
      s1,s2,sa=st([z for z in A if P1(z[0])]),st([z for z in A if P2(z[0])]),st(A)
      mis+=(s1,s2,sa)!=(st([z for z in B if P1(z[0])]),st([z for z in B if P2(z[0])]),st(B))
      res.append((var,v,lab,s1,s2,sa,passes(s1,s2),passes(s2,s1)))
print('不一致',mis,'候補',len(res),'合格',sum(r[6] and r[7] for r in res))
for r in res:
  s=r[5];print(r[0],r[1],r[2],'計',s['n'],s['h'],s['hr'],s['roi'],s['rmx'],s['pl'],'前',r[3]['n'],r[3]['roi'],r[3]['rmx'],'後',r[4]['n'],r[4]['roi'],r[4]['rmx'],'連敗',s['ls'],'落込',s['ddx'],'合格' if r[6] and r[7] else ('片方' if r[6] or r[7] else '×'))
json.dump(res,open('toku_sel.json','w'))
