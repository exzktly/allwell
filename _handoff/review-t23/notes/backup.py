"""One backup pass (CLAUDE.md section 6): worktree snapshots, hand-off branches, transcripts, test-run records."""
import glob, gzip, os, re, subprocess, sys, tempfile, time
from pathlib import Path
ROOT = Path("/home/user/allwell"); SP = Path("/tmp/claude-0/s/590469379016/scratchpad")
AGENTS = Path("/root/.claude/projects/-home-user-allwell/d2714722-7e74-5f72-aa1e-76e7940abce8/subagents")
REPORTS = Path("/tmp/allwell-test-reports")
SECRET_FILE = re.compile(r"(^|/)(\.env|.*credential.*\.(json|ya?ml|txt)|.*secret.*\.(json|ya?ml|txt)|id_rsa.*|.*\.pem)$", re.I)
TOKEN = re.compile(rb"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|sk-ant-[\w-]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY")
EMAIL = re.compile(rb"[\w.+-]+@(?:icloud|gmail|me|outlook|hotmail)\.com", re.I)
def git(*a, cwd=ROOT, env=None, data=None):
    r = subprocess.run(["git", *a], cwd=cwd, env={**os.environ, **(env or {})}, input=data, capture_output=True)
    if r.returncode: raise RuntimeError(f"git {a[0]}: {r.stderr.decode()[-300:]}")
    return r.stdout.decode().strip()
def commit(parent, files, msg, cwd=ROOT, add_all=False):
    with tempfile.TemporaryDirectory(dir=SP) as d:
        env = {"GIT_INDEX_FILE": d + "/index"}
        git("read-tree", parent, cwd=cwd, env=env) if parent else git("read-tree", "--empty", cwd=cwd, env=env)
        if add_all: git("add", "-A", cwd=cwd, env=env)
        for path, blob in files.items():
            sha = git("hash-object", "-w", "--stdin", cwd=cwd, data=blob)
            git("update-index", "--add", "--cacheinfo", f"100644,{sha},{path}", cwd=cwd, env=env)
        tree = git("write-tree", cwd=cwd, env=env)
    return git("commit-tree", tree, *(["-p", parent] if parent else []), "-m", msg, cwd=cwd)
def push(sha, name): git("push", "-f", "origin", f"{sha}:refs/heads/wip/{name}"); print("pushed", name, sha[:7])
def clean(path):
    data = EMAIL.sub(b"[email]", Path(path).read_bytes())
    if TOKEN.search(data): print("REFUSED (token)", path); return None
    return gzip.compress(data, mtime=0)
def attempt(fn, *a):
    try: fn(*a)
    except Exception as e: print("FAILED", fn.__name__, a, e)
def trans(row=None):
    out = {}
    for f in AGENTS.glob("*.jsonl"):
        if row is None or f"worktrees/{row}".encode() in f.read_bytes()[:60000]:
            for g in (f, f.with_suffix(".meta.json")):
                if g.exists() and (b := clean(g)): out[g.name + ".gz"] = b
    return out
def notes(): return {p.name: p.read_bytes() for p in (SP/"coord").iterdir() if p.suffix in (".md", ".py")}
def worktree(w):
    row = Path(w).name; head = git("rev-parse", "HEAD", cwd=w)
    changed = [l[3:] for l in git("status", "--porcelain", "-uall", cwd=w).splitlines()]
    if any(SECRET_FILE.search(c) for c in changed): print("REFUSED (secret file)", w)
    else: push(commit(head, {}, f"Snapshot of {row}", cwd=w, add_all=True) if changed else head, f"inspector-{row}")
    base = f"_handoff/{row}/"
    readme = (f"# Row {row.upper()} hand-off\n\nIts brief: `_Docs/Markdowns/INSPECTOR_CLARITY_TRACKER.md`. This branch is the row's committed head {head[:7]}; "
              f"uncommitted work is on `wip/inspector-{row}`. Rulings and next steps: `notes/NOTES.md`.\n").encode()
    files = {base+"README.md": readme, **{base+"transcripts/"+k: v for k, v in trans(row).items()}, **{base+"notes/"+k: v for k, v in notes().items()}}
    push(commit(head, files, f"Hand-off of row {row.upper()}"), f"inspector-{row}-handoff")
def transcripts(): push(commit(None, {**trans(), **{"notes/"+k: v for k, v in notes().items()}}, "Agent transcripts and coordinator notes"), "inspector-transcripts")
def reports():
    new = time.time() - 2*86400; files = {}
    for f in REPORTS.iterdir():
        if f.suffix in (".results", ".collected", ".mem") and f.stat().st_mtime > new and (b := clean(f)): files[f.name+".gz"] = b
    push(commit(None, files, "Test-run records"), "inspector-test-reports")
for w in sorted(glob.glob(str(ROOT/".claude/worktrees/*"))): attempt(worktree, w)
attempt(transcripts); attempt(reports); print("pass done", time.strftime("%H:%M:%S"), flush=True)
