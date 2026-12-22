import sys, time
sys.path.insert(0, sys.argv[1])
import numpy as np
import process_microscopy as pm
rng=np.random.default_rng(0)
img=(rng.random((2048,2048))*4000).astype(np.uint16)
ff=np.ones((2048,2048),np.float32); bg=np.full((2048,2048),100,np.float32)
for ffm,bgm,kw in [("none","fft_bandpass",{}),("none","fov_median",{}),("empty_well","none",{"ff_field":ff}),("none","empty_well",{"bg_field":bg}),("basic","none",{"ff_field":ff}),("gaussian","none",{}),("none","sliding_disk",{}),("none","robust_mesh",{}),("none","top_hat",{})]:
    t=time.perf_counter()
    pm.correct_single_frame(img,flatfield_mode=ffm,background_method=bgm,radius=50,**kw)
    print(ffm,bgm,f"{time.perf_counter()-t:.2f}s/plane",flush=True)
