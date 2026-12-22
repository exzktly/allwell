import sys, subprocess, pathlib
root = pathlib.Path("/tmp/claude-0/s/965629431244/scratchpad/r31rev2/mut")
name, path, old, new, *tests = sys.argv[1:]
p = root / path
src = p.read_text()
n = src.count(old)
if n != 1:
    print(f"{name}: pattern found {n} times — NOT APPLIED"); sys.exit(2)
p.write_text(src.replace(old, new))
try:
    r = subprocess.run(["scripts/test.sh", *tests, "-q", "-p", "no:cacheprovider", "-x", "--tb=line"], cwd=root,
                       capture_output=True, text=True, env={**__import__("os").environ, "ALLWELL_TEST_WORKERS": "0"}, timeout=900)
    out = r.stdout + r.stderr
    lines = [l for l in out.splitlines() if ("Error" in l or "assert" in l.lower() or "passed" in l or "failed" in l) and "scripts/test.sh" not in l]
    print(f"== {name}:"); print("\n".join(lines[-6:]))
finally:
    p.write_text(src)
