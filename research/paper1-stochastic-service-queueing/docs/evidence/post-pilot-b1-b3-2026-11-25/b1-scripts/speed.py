import time, random
from capsim import *
par = world_params(1.0)
t=time.time(); print('mu16 i', mu16(par,'i',40000), time.time()-t)
t=time.time(); print('mu16 ii', mu16(par,'ii',20000), time.time()-t)
rng=random.Random(5)
t=time.time()
for _ in range(20): single_probe_pass(par,'i',3.5,rng,1500)
print('20 probes', time.time()-t)
t=time.time()
for _ in range(5): capacity_search(make_probe(par,'i',rng,1500), CFG)
print('5 searches', time.time()-t)
print({k:(len(v), sum(v)/len(v)) for k,v in N2.items()})
