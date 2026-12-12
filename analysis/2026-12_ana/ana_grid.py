exec(open('ana_rev.py').read())
def passes(s,t): return s['roi']>100 and t['n']>=15 and t['roi']>100 and t['rmx']>100
res=[];mis=0
for cls in ('A2','B1'):
  for N in (3,4,6,9,12):
    for lo in (0,3,5,7,10,15,20):
      for mode in ('eq','al'):
        A=races(cls,N,lo,mode,'A');B=races(cls,N,lo,mode,'B')
        s1,s2,sa=st([z for z in A if P1(z[0])]),st([z for z in A if P2(z[0])]),st(A)
        mis+=(s1,s2,sa)!=(st([z for z in B if P1(z[0])]),st([z for z in B if P2(z[0])]),st(B))
        res.append((cls,N,lo,mode,s1,s2,sa,passes(s1,s2),passes(s2,s1)))
print('不一致',mis,'候補',len(res))
for cls in ('A2','B1'):
  R=[r for r in res if r[0]==cls]
  print(cls,'区切り1合格',sum(r[7] for r in R),'区切り2合格',sum(r[8] for r in R),'両方',[(r[1],r[2],r[3]) for r in R if r[7] and r[8]])
  for r in R:
    if r[7] or r[8]: print('  ',r[1],r[2],r[3],'計',r[6]['n'],r[6]['roi'],'前',r[4]['n'],r[4]['roi'],r[4]['rmx'],'後',r[5]['n'],r[5]['roi'],r[5]['rmx'],r[7],r[8])
# 今のルール
for cls,N,lo,mode in (('A2',6,7,'al'),('B1',6,10,'eq')):
  r=[x for x in res if x[:4]==(cls,N,lo,mode)][0];print('今',cls,r[6],'前',r[4]['n'],r[4]['roi'],r[4]['rmx'],'後',r[5]['n'],r[5]['roi'],r[5]['rmx'],r[7],r[8])
json.dump(res,open('ana_grid.json','w'))
