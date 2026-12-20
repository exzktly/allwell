import sys, json, io, contextlib
from pathlib import Path
import pytest
from tests import _track_e2e as e, _zstack_oracle as zo

def test_probe(tmp_path, monkeypatch):
    mode = __import__("os").environ.get("PROBE","2d")
    plate = tmp_path
    interp, log = e.make_interpreter(tmp_path/"x")
    if mode == "2d":
        e.render_plate(plate/"in"); extra=()
    elif mode=="max":
        e.render_plate(plate/"in", planes=3); extra=("--z_handling","max")
    else:
        e.render_volume_plate(plate/"in"); extra=("--z_handling","volume","--z_step_um","1","--pixel_size_um","0.5")
    zo.run_plate(monkeypatch, plate/"in", plate/"out", extra=("--track","greedy","--track_no_drift","--track_python",str(interp),*extra))
    out=open('/tmp/c5x/out_'+mode+'.txt','w')
    print=lambda *a: out.write(' '.join(map(str,a))+'\n')
    for p in sorted((plate/'out').rglob('*')): print(p.relative_to(plate))
    import gzip
    rec = json.loads(next((plate/"out"/"tracks").glob("*record*.json")).read_text()); print(json.dumps(rec)[:1500])
    print(len(e.linker_calls(log))); out.close()
    import sys as _s

    import pandas as pd
    from pipeline import track_tables as tt
    pd.set_option("display.width",250); pd.set_option("display.max_columns",40); pd.set_option("display.max_rows",100)
    out2=open('/tmp/c5x/tab_'+mode+'.txt','w')
    links=tt.read_links(plate/"out"/"tracks"/"A01_links.csv.gz"); table=tt.read_table(plate/"out"/"tracks"/"A01_tracks.csv.gz")
    out2.write(links.to_string()+"\n"+table.to_string()+"\n"+json.dumps({k:v for k,v in rec.items() if k in("fields","parameters","provenance")},indent=0)[:3000])
    for i,c in enumerate(e.linker_calls(log)): out2.write(f"\ncall {i} {c.images.shape} {c.labels.shape} {c.mode} {c.model} {c.volume} imgmax={c.images.max()} labels={sorted(set(c.labels.ravel().tolist()))}")
    out2.close()
