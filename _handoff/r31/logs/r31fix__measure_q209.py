import resource, sys, time, numpy as np
sys.path.insert(0, ".")
from review.domain.side_views import gaussian_field, flatfielded
rng = np.random.default_rng(0)
stack = rng.integers(0, 60000, size=(11, 2048, 2048), dtype=np.uint16)
import pipeline.flatfield  # noqa  warm imports
from scipy.ndimage import gaussian_filter  # noqa
gaussian_field(stack[:, :64, :64])
base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
mode = sys.argv[1]
t = time.perf_counter()
if mode == "field":
    f = gaussian_field(stack)
else:
    f = flatfielded(stack, None, True)
dt = time.perf_counter() - t
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
print(f"{mode}: {dt:.2f} s, peak RSS +{peak - base:.0f} MiB above the {stack.nbytes / 2**20:.0f} MiB stack")
