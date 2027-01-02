import sys,os,subprocess,json,time,signal,io,zipfile,shutil
from pathlib import Path
import numpy as np,tifffile,itertools
W=Path(os.environ["W"]); HEAD=os.getcwd(); BASE=str(W/"base")
WELLS=["A01","A02","A03","A04","A05","B02"]
yy,xx=np.mgrid[:400,:400]
def plate(d):
    d.mkdir(); rng=np.random.default_rng(0)
    m=np.zeros(yy.shape,bool)
    for a,b in itertools.product(range(30,400,50),repeat=2): m|=(yy-a)**2+(xx-b)**2<64
    for w in WELLS+["H12"]:
        with zipfile.ZipFile(d/f"{w}.zip","w") as z:
            for ch in("DAPI","GFP"):
              for f in("F001","F002"):
                im=((300+rng.normal(0,5,yy.shape)+(0 if w=="H12" else 800)*m)*(.4+1.2*xx/399)).astype(np.uint16)
                b=io.BytesIO(); tifffile.imwrite(b,im); z.writestr(f"exp_{ch}_{w}_{f}_0h.tif",b.getvalue())
P=W/"plate"
if not P.exists(): plate(P)
def cmd(tree,out,*fl,bg="empty_well",ff="empty_well"):
    return [sys.executable,f"{tree}/process_microscopy.py","--input_dir",str(P),"--output_dir",str(out),"--nuclear_token","DAPI","--fluor_tokens","GFP","--filename_schema","experiment:channel:well:fov:timepoint","--workers","1","--background",bg,"--flatfield",ff,"--background_well","H12","--segmentation_method","classical_threshold","--no_auto_threshold",*fl]
def env(): return {**os.environ,"ALLWELL_SCRATCH_DIR":str(W/"scr")}
def csvs(out): return {w:next(iter(out.glob(f"measurements_{w}.csv.gz")),None) for w in WELLS}
def st(out): return {w:(p.stat().st_mtime_ns if p else None) for w,p in csvs(out).items()}
def key(out): return json.loads((out/"pipeline_info.json").read_text())["qc_options"].get("segmentation_frames_flatfielded")
def run(name,tree,out,*fl,stop_after=None,**k):
    b=st(out) if out.exists() else {w:None for w in WELLS}
    log=open(W/"log.txt","w"); p=subprocess.Popen(cmd(tree,out,*fl,**k),cwd=tree,env=env(),stdout=log,stderr=subprocess.STDOUT)
    if stop_after:
        while p.poll() is None:
            n=st(out) if out.exists() else b
            if sum(n[w]!=b[w] for w in WELLS)>=stop_after: p.send_signal(signal.SIGTERM); break
            time.sleep(.02)
    p.wait(); a=st(out)
    print(f"  {name}: rc={p.returncode} rewrote={[w for w in WELLS if a[w]!=b[w]]} key={key(out)}",flush=True)
    t=(W/"log.txt").read_text()
    return t
def o(n):
    d=W/n; shutil.rmtree(d,ignore_errors=True); return d
which=sys.argv[1:]
print("S4 base stopped, resumed at head"); d=o("s4")
run("base stopped",BASE,d,stop_after=1); print("   scratch v3 markers",[str(x.parent.name[-4:]+x.name) for x in (W/"scr").rglob(".fov_*.done")]); t=run("head plain",HEAD,d); print([l[-160:] for l in t.splitlines() if "esum" in l or "checkpoint" in l or "SKIP" in l])
print("S5 fresh, rerun, only, incr"); d=o("s5")
run("head",HEAD,d); run("again",HEAD,d); run("only",HEAD,d,"--only_wells","A01","--force"); run("inc",HEAD,d,"--incremental")
print("S6 force_wells all over old"); d=o("s6")
run("base",BASE,d); run("force_wells all",HEAD,d,"--force_wells",*WELLS)
