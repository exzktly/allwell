"""Check that the teaching material still agrees with the code and the simulations behind it.

    python check.py            # quick: about a minute
    python check.py --sims     # also rerun every simulation at its stored seed and size (about 20 minutes on 4 cores)

What it checks:
1. The example plate's derived values: sims/example_plate.py is rerun and must reproduce results/example_plate.json.
   This also catches a change in the app's fitting code, which every value here goes through.
2. The deck: deck/build.py is rerun on a copy of deck/ and every slide must come out byte for byte as stored.
3. The chapter, which is edited by hand: every quoted value listed in CLAIMS below must appear in
   chapter/detecting-rare-responders.html, formatted from the current results.
4. The chapter's drawn figures: chapter/figures.py --check must find every figure between its markers as the script
   draws it from the current results.
5. With --sims, each simulation is rerun and its results file must be reproduced exactly.
Exit status 0 means everything agreed; the first disagreement is printed.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / 'results'
PY = sys.executable
SIMS = ['example_plate.py', 'null_gain.py', 'loo_variance.py', 'cutoff_tradeoff.py', 'end_to_end_null.py', 'calibration.py', 'power.py']
fails = []


def m(x, d=2):
    """A number as the documents print it, with a true minus sign."""
    return f'{x:.{d}f}'.replace('-', '−')


def claims():
    plate = json.loads((RES / 'example_plate.json').read_text())
    ex, B, C = plate['A'], plate['B'], plate['C']
    ng = json.loads((RES / 'null_gain.json').read_text())
    cal = json.loads((RES / 'calibration.json').read_text())['designs']
    e2e = json.loads((RES / 'end_to_end_null.json').read_text())['rates']
    loo = json.loads((RES / 'loo_variance.json').read_text())
    cut = {r['scenario']: r['cells'] for r in json.loads((RES / 'cutoff_tradeoff.json').read_text())['rows']}
    import math
    return [m(ex['l1']), m(ex['l0']), f"{ex['D']:.2f}", f"{ex['z']:.2f}", f"r = {ex['r0']:.4f}", m(ex['alpha']), f"{ex['delta']:.2f}",
            f"{ex['ci'][0]:.1f} to {ex['ci'][1]:.1f}", f"{ng['gain_p95']:.2f}", f"{ng['example_gain']:.2f}", '7, 8, 14', '21, 24, 28',
            # the what-if fit with r forced to 0, and the profile interval of the gap
            m(ex['l0_r0']), f"{ex['l1'] - ex['l0_r0']:.2f}", f"{math.log(ex['ci'][0]):.2f} to {math.log(ex['ci'][1]):.2f}",
            # molecules B and C beside A
            '9, 10, 64, 13', '13, 15, 15, 14', m(B['l1']), m(B['l0']), f"{B['D']:.2f}", f"{B['z']:.2f}", f"{B['p']:.2f}",
            f"{B['mu_c'] * 1000:.1f} for the control group and {B['mu_t'] * 1000:.1f} for B", m(C['l1']), m(C['l0']),
            f"{C['z']:.2f}", f"{C['p']:.3f}", f"q is 0.0{round(C['q'] * 1000)}", f"{C['ci'][0]:.2f} to {C['ci'][1]:.1f}",
            f"{ex['sep_z']:.2f}", f"{B['sep_z']:.2f}",
            # calibration, the end-to-end simulation, leave-one-out and the cutoff trade-off
            f"{cal['4+4']['tcrit']:.2f}", f"{e2e['0.05']['share'] * 100:.1f} % passed", f"{e2e['0.001']['share'] * 100:.2f} % passed 0.001",
            f"about {loo['own_var']:.0f}", f"it is about {loo['loo_var']:.0f}", f"about {loo['known_var']:.0f}",
            ' / '.join(f"{v['share'] * 100:.1f} %" for v in cut['no effect'].values()).replace(' / ', '</td><td class="n">')]


def run(args, cwd):
    r = subprocess.run([PY] + args, cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        fails.append(f'{" ".join(args)} failed:\n{r.stderr[-2000:]}')
    return r


def same_json(a, b, keys_to_skip=('seconds',)):
    A, B = json.loads(Path(a).read_text()), json.loads(Path(b).read_text())
    for k in keys_to_skip:
        A.pop(k, None); B.pop(k, None)
    return A == B


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        # 1 and 4: rerun simulations on a copy, so the stored results stay untouched
        shutil.copytree(HERE, tmp / 'pkg', ignore=shutil.ignore_patterns('__pycache__', '*.png'))
        # the copy must sit at the same depth below the repository root for the scripts' imports
        root = HERE.parents[2]
        work = root / '_Docs' / 'teaching' / ('.check_' + tmp.name)
        shutil.copytree(tmp / 'pkg', work)
        try:
            for script in (SIMS if '--sims' in sys.argv else SIMS[:1]):
                run([script], work / 'sims')
                out = {'null_gain.py': 'null_gain.json'}.get(script, script.replace('.py', '.json'))
                if not fails and not same_json(work / 'results' / out, RES / out):
                    fails.append(f'{script} did not reproduce results/{out}')
                if script == 'null_gain.py' and not fails:
                    if (work / 'results' / 'null_gain.npy').read_bytes() != (RES / 'null_gain.npy').read_bytes():
                        fails.append('null_gain.py did not reproduce results/null_gain.npy')
                if fails:
                    break
            # 2: rebuild the deck on the copy and compare every slide
            if not fails:
                run(['build.py'], work / 'deck')
                for f in (work / 'deck' / 'project' / 'slides').glob('*.html'):
                    ref = HERE / 'deck' / 'project' / 'slides' / f.name
                    if ref.exists() and f.read_bytes() != ref.read_bytes():
                        fails.append(f'deck: slide {f.name} differs from the stored one')
        finally:
            shutil.rmtree(work, ignore_errors=True)
    # 3: the chapter's quoted values
    text = (HERE / 'chapter' / 'detecting-rare-responders.html').read_text()
    for c in claims():
        if c not in text:
            fails.append(f'chapter: expected to find "{c}"')
    # 4: the drawn figures
    r = subprocess.run([PY, 'figures.py', '--check'], cwd=HERE / 'chapter', capture_output=True, text=True)
    if r.returncode:
        fails.append('chapter: ' + (r.stdout + r.stderr).strip()[-1000:])
    if fails:
        print('\n'.join(fails)); sys.exit(1)
    print('All checks agree.')


if __name__ == '__main__':
    main()
