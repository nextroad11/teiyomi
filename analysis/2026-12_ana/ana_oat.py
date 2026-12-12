exec(open('ana_rev.py').read())
def bandrows(cls,N,mode,bands):
  A=races(cls,N,0,mode,'A');B=races(cls,N,0,mode,'B')
  for lo,hi in bands:
    a=[z for z in A if lo<=z[3]<hi];b=[z for z in B if lo<=z[3]<hi]
    sa=st(a);sb=st(b)
    print(cls,N,mode,f'{lo}-{hi}',sa['n'],sa['hr'],sa['be'],sa['roi'],'前',st([z for z in a if P1(z[0])])['roi'],'後',st([z for z in a if P2(z[0])])['roi'],'一致' if sa==sb else 'B不一致')
for cls in ('A2','B1'):
  print('■',cls,'合成の帯（6点）')
  for mode in ('eq','al'): bandrows(cls,6,mode,[(0,3),(3,5),(5,7),(7,10),(10,15),(15,20),(20,999)])
  print('■',cls,'点数（合成の下限は今の線、均等と配分）')
  lo=7 if cls=='A2' else 10
  for mode in ('eq','al'):
    for N in (3,4,6,9,12):
      A=races(cls,N,lo,mode,'A');B=races(cls,N,lo,mode,'B');sa=st(A)
      print(cls,mode,N,sa['n'],sa['hr'],sa['roi'],'前',st([z for z in A if P1(z[0])])['roi'],'後',st([z for z in A if P2(z[0])])['roi'],'一致' if sa==st(B) else 'B不一致')
