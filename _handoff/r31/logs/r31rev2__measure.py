import sys, time, resource, numpy as np
mode = sys.argv[1]
rng = np.random.default_rng(0)
st = rng.integers(100, 4000, (11, 2048, 2048), dtype=np.uint16)
import pipeline.flatfield as ffc
from review.domain.side_views import flatfielded
base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
t = time.perf_counter()
if mode == "per_plane":
    out = flatfielded(st, None, True)
elif mode == "mean_of_planes":
    field = ffc.estimate_gaussian_flatfield(st.mean(axis=0))
    out = flatfielded(st, field, False)
elif mode == "one_plane":
    ffc.estimate_gaussian_flatfield(st[0].astype(np.float32)); out = None
dt = time.perf_counter() - t
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print(f"{mode}: {dt:.2f} s, peak RSS above the decoded stack {(peak - base) / 1024:.0f} MiB (stack {st.nbytes / 2**20:.0f} MiB)")
