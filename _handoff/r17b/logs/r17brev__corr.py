import sys, time, resource, tracemalloc
sys.path.insert(0, sys.argv[1])
import numpy as np
import process_microscopy as pm
from review.features.image_browser.playground._side_views import _correct_stack
rng=np.random.default_rng(0)
stack=(rng.random((11,2048,2048))*4000).astype(np.uint16)
for ff,bg in [("gaussian","none"),("none","top_hat"),("none","sliding_disk"),("none","robust_mesh"),("gaussian","top_hat")]:
    tracemalloc.start()
    t=time.perf_counter()
    out=_correct_stack(stack,(ff,bg,50,0.0,3.0,3.0,None,None))[0]
    dt=time.perf_counter()-t
    cur,peak=tracemalloc.get_traced_memory(); tracemalloc.stop()
    print(ff,bg,f"{dt:.1f}s",out.dtype,f"out {out.nbytes/1e6:.0f}MB peak traced {peak/1e6:.0f}MB",flush=True)
print("maxrss MB",resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1e3)
