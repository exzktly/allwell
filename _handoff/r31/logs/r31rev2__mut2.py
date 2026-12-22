import sys, subprocess, pathlib, os
root = pathlib.Path("/home/user/allwell/.claude/worktrees/r31")
name, path, old, new, *tests = sys.argv[1:]
p = root / path; src = p.read_text(); n = src.count(old)
if n != 1:
    print(f"{name}: pattern found {n} times — NOT APPLIED"); sys.exit(2)
p.write_text(src.replace(old, new))
try:
    r = subprocess.run(["scripts/test.sh", *tests, "-q", "-p", "no:cacheprovider", "--tb=line"], cwd=root, capture_output=True,
                       text=True, env={**os.environ, "ALLWELL_TEST_WORKERS": "0"}, timeout=1200)
    lines = [l for l in (r.stdout + r.stderr).splitlines() if ("Error" in l or "passed" in l or "failed" in l) and "scripts/test.sh" not in l]
    print(f"== {name}:"); print("\n".join(lines[-4:]))
finally:
    p.write_text(src)
