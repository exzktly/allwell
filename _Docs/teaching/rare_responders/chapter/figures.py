"""The chapter's figures that are drawn from the teaching package's results and from the slides' decisions.

Each figure is an SVG written into `detecting-rare-responders.html` between the markers `<!--fig:NAME-->` and
`<!--/fig:NAME-->`; the figure's caption, outside the markers, is written by hand. Numbers come from `../results/*.json`
or are computed here from the same model the slides use, so a change to a result moves the figure with it.

Usage:  python figures.py            rewrite every figure between its markers
        python figures.py --check    exit 1 if any figure in the HTML differs from what this script draws
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

import numpy as np
from scipy import stats

HERE = Path(__file__).resolve().parent
RES = HERE.parent / 'results'
HTML = HERE / 'detecting-rare-responders.html'
sys.path.insert(0, str(HERE.parents[3]))

# The slides' colours: one per condition, and orange only for "past the cutoff".
CTRL, MOL_A, MOL_B, MOL_C, PAST = '#6E8FC9', '#8E5BD0', '#3E9C6E', '#2A9D9D', '#E07A2F'
DC_FILL, DC_EDGE, T_FILL, GOLD = '#EFE0C2', '#8C6E45', '#7FA6E0', '#F2C14E'
W = 690


def f(x: float, nd: int = 1) -> str:
    return f'{x:.{nd}f}'


def svg(height: int, label: str, body: list[str]) -> str:
    return (f'<svg viewBox="0 0 {W} {height}" role="img" aria-label="{label}">' + ''.join(body) + '</svg>')


def text(x, y, s, cls='lab', anchor='start', extra=''):
    a = '' if anchor == 'start' else f' text-anchor="{anchor}"'
    return f'<text class="{cls}" x="{f(x)}" y="{f(y)}"{a}{extra}>{s}</text>'


def bold(x, y, s, anchor='start'):
    return text(x, y, s, 'lab', anchor, ' style="font-weight:600"')


def arrow(x1, y1, x2, y2, colour='var(--muted)', dash=False):
    """A line with a small filled head at (x2, y2)."""
    ang = math.atan2(y2 - y1, x2 - x1)
    hx, hy = x2 - 7 * math.cos(ang), y2 - 7 * math.sin(ang)
    px, py = 3.5 * math.sin(ang), -3.5 * math.cos(ang)
    d = ' stroke-dasharray="4 3"' if dash else ''
    return (f'<path d="M{f(x1)},{f(y1)} L{f(hx)},{f(hy)}" style="stroke:{colour};stroke-width:1.4;fill:none"{d}/>'
            f'<path d="M{f(x2)},{f(y2)} L{f(hx + px)},{f(hy + py)} L{f(hx - px)},{f(hy - py)} Z" style="fill:{colour}"/>')


def tcell(x, y, r=5.0, fill=T_FILL):
    return f'<circle cx="{f(x)}" cy="{f(y)}" r="{f(r)}" style="fill:{fill};stroke:#3B5D9C;stroke-width:0.8"/>'


def dc(x, y, s=1.0, cups=0, cup_colour=MOL_A):
    """A dendritic cell: a lobed blob, with *cups* small MHC cups each holding one drug piece."""
    pts = []
    for i in range(10):
        ang = i * math.pi / 5
        rad = (13 if i % 2 == 0 else 8) * s
        pts.append(f'{f(x + rad * math.cos(ang))},{f(y + rad * math.sin(ang))}')
    out = [f'<polygon points="{" ".join(pts)}" style="fill:{DC_FILL};stroke:{DC_EDGE};stroke-width:0.9;stroke-linejoin:round"/>']
    for i in range(cups):
        ang = -math.pi / 2 + (i - (cups - 1) / 2) * 0.7
        cx, cy = x + 12 * s * math.cos(ang), y + 12 * s * math.sin(ang)
        out.append(f'<circle cx="{f(cx)}" cy="{f(cy)}" r="{f(2.2 * s)}" style="fill:{cup_colour}"/>')
    return ''.join(out)


def antibody(x, y, s=1.0, colour=MOL_A):
    return (f'<path d="M{f(x)},{f(y + 9 * s)} L{f(x)},{f(y)} M{f(x)},{f(y)} L{f(x - 5 * s)},{f(y - 6 * s)} '
            f'M{f(x)},{f(y)} L{f(x + 5 * s)},{f(y - 6 * s)}" style="stroke:{colour};stroke-width:{f(2.2 * s)};'
            f'stroke-linecap:round;fill:none"/>')


# ---------------------------------------------------------------- the assay (slide 2)
def fig_assay() -> str:
    b = []
    xs = [60, 230, 400, 570]
    # 1: the drug
    for dx, dy in ((-18, 4), (0, -8), (18, 6)):
        b.append(antibody(xs[0] + dx, 70 + dy, 1.2))
    # 2: a DC presenting pieces on MHC
    b.append(dc(xs[1], 74, 2.0, cups=3))
    # 3: a matching T cell docks on one piece
    b.append(dc(xs[2] - 10, 80, 1.7, cups=1))
    b.append(tcell(xs[2] - 10, 44, 9))
    b.append(f'<path d="M{xs[2] - 13},53 L{xs[2] - 13},60 M{xs[2] - 7},53 L{xs[2] - 7},60" style="stroke:#3B5D9C;stroke-width:1.4"/>')
    # 4: it divides
    for i, (dx, dy) in enumerate(((0, 0), (16, -6), (-15, -7), (9, 14), (-10, 14), (24, 10), (-24, 8), (2, -18))):
        b.append(tcell(xs[3] + dx, 70 + dy, 7))
    for a, c in zip(xs, xs[1:]):
        b.append(arrow(a + 45, 72, c - 45, 72))
    labels = [('1. A protein drug', 'here a therapeutic antibody'), ('2. A dendritic cell (DC)', 'shows pieces of it on MHC'),
              ('3. A matching CD4 T cell', 'docks with its receptor'), ('4. That T cell divides', 'into a clone')]
    for x, (t1, t2) in zip(xs, labels):
        b.append(bold(x, 122, t1, 'middle'))
        b.append(text(x, 134, t2, 'ax', 'middle'))
    b.append(arrow(xs[3], 142, xs[3], 160, dash=True))
    for dx in (-14, 0, 14):
        b.append(antibody(xs[3] + 42 + dx, 160, 0.7, '#B48AE0'))
    b.append(text(xs[3] - 8, 170, 'in patients: anti-drug antibodies', 'ax', 'end'))
    return svg(178, 'Four steps: a protein drug is taken up by a dendritic cell, which shows pieces of it on MHC; '
                    'a matching CD4 T cell docks and divides; in patients this leads to anti-drug antibodies', b)


# ---------------------------------------------------------------- bulk well against nanowells (slides 3 and 4)
def fig_bulk() -> str:
    rng = np.random.default_rng(3)
    b = [bold(10, 12, 'A. One shared well, day 4'), text(10, 24, '50,000 cells at the start; 2 responders', 'ax')]
    cx, cy, rad = 125, 118, 82
    b.append(f'<circle cx="{cx}" cy="{cy}" r="{rad}" style="fill:var(--tint);stroke:var(--muted);stroke-width:1.2"/>')
    for (gx, gy) in ((95, 95), (160, 140)):
        b.append(f'<circle cx="{gx}" cy="{gy}" r="24" style="fill:{GOLD};fill-opacity:0.35"/>')
    for _ in range(330):
        while True:
            x, y = rng.uniform(-rad + 4, rad - 4, 2)
            if x * x + y * y < (rad - 4) ** 2:
                break
        b.append(f'<circle cx="{f(cx + x)}" cy="{f(cy + y)}" r="1.9" style="fill:var(--muted);fill-opacity:0.55"/>')
    for (gx, gy) in ((95, 95), (160, 140)):
        for _ in range(9):
            dx, dy = rng.normal(0, 4, 2)
            b.append(tcell(gx + dx, gy + dy, 2.6, '#3B6FD0'))
        b.append(f'<circle cx="{gx}" cy="{gy}" r="12" style="fill:none;stroke:var(--ink);stroke-width:1;stroke-dasharray:2 2"/>')
    b += [text(10, 214, 'Flow cytometry samples 20,000 of 63,500 cells:', 'ax'),
          text(10, 225, 'about 20 responder events beside one broad peak', 'ax'),
          text(10, 238, 'Imaging counts all 64 responder cells, but the well', 'ax'),
          text(10, 249, 'ends only 4 % above a control well (63,500 against 61,000)', 'ax'),
          text(10, 260, 'gold: cytokines that spread and lift bystanders too', 'ax')]
    # B: the same footprint divided
    x0, y0, s = 300, 40, 21
    b += [bold(x0, 12, 'B. The same well divided into nanowells'), text(x0, 24, 'about 1,000 per well; a window of 48 drawn', 'ax')]
    full = {(2, 1), (5, 4)}
    for i in range(8):
        for j in range(6):
            x, y = x0 + i * (s + 3), y0 + j * (s + 3)
            fill = GOLD if (i, j) in full else 'var(--paper)'
            op = '0.35' if (i, j) in full else '1'
            b.append(f'<rect x="{x}" y="{y}" width="{s}" height="{s}" style="fill:{fill};fill-opacity:{op};stroke:var(--muted);stroke-width:0.8"/>')
            b.append(f'<circle cx="{x + 6}" cy="{y + 6}" r="3" style="fill:{DC_FILL};stroke:{DC_EDGE};stroke-width:0.6"/>')
            n = 9 if (i, j) in full else int(rng.integers(0, 4))
            for k in range(n):
                tx = x + 10 + (k % 3) * 4.5 - (3 if n > 3 else 0)
                ty = y + 6 + (k // 3) * 5 + (2 if n <= 3 else 0)
                b.append(tcell(tx, ty, 1.9, '#3B6FD0'))
    b += [text(x0, 200, 'each nanowell: one dendritic cell (tan) and 0 to 3 T cells, at random', 'ax'),
          text(x0, 212, 'a responder fills its own nanowell, and the walls keep its cytokines in', 'ax'),
          text(x0, 224, 'cells stay in place, so plain images over time count them: no dye, no reporter', 'ax'),
          text(x0, 236, 'now a responder is one of a few cells in its nanowell, not one of 50,000', 'ax')]
    return svg(266, 'A shared bulk well in which two responder clones are lost among 50,000 cells and their cytokines '
                    'spread, beside the same well divided into nanowells, each holding one dendritic cell and a few '
                    'T cells, two of them filled by a responder', b)


# ---------------------------------------------------------------- one nanowell over time (slides 6 and 7)
def fig_nanowell() -> str:
    b = []
    xs, s = (70, 250, 430), 96
    counts, names = (2, 4, 8), ('Start: 2 T cells', 'Midway: 4 (not used)', 'End of imaging: 8')
    spots = [(0.55, 0.30), (0.75, 0.55), (0.30, 0.72), (0.62, 0.80), (0.82, 0.25), (0.40, 0.45), (0.18, 0.30), (0.85, 0.85)]
    for x, n, name, used in zip(xs, counts, names, (True, False, True)):
        op = '1' if used else '0.45'
        b.append(f'<g style="opacity:{op}"><rect x="{x}" y="30" width="{s}" height="{s}" rx="3" style="fill:var(--paper);stroke:var(--ink);stroke-width:1.2"/>')
        b.append(dc(x + 30, 60, 1.3, cups=2))
        for k in range(n):
            u, v = spots[k]
            b.append(tcell(x + u * s, 30 + v * s, 7))
        b.append('</g>')
        b.append(text(x + s / 2, 22, 'nanowell #417', 'ax', 'middle'))
        b.append(bold(x + s / 2, 142, name, 'middle'))
    b.append(arrow(70, 160, 560, 160))
    b.append(text(565, 163, 'time', 'ax'))
    b += [bold(560, 58, 'Fold change'), text(560, 72, 'FC = 8 ÷ 2 = 4'),
          text(560, 88, 'T cells at the end', 'ax'), text(560, 99, '÷ T cells at the start', 'ax'),
          text(560, 114, 'Every nanowell is counted', 'ax'), text(560, 125, 'at the same two times', 'ax')]
    return svg(170, 'The same nanowell, number 417, imaged at the start, midway and at the end: one dendritic cell '
                    'throughout, and its T cells growing from 2 to 4 to 8, a fold change of 4', b)


# ---------------------------------------------------------------- the plate map (slide 5)
def fig_platemap() -> str:
    b = []
    x0, y0, step = 60, 40, 24
    colours = (CTRL, MOL_A, MOL_B, MOL_C)
    rows = 'ABCDEFGH'
    for j in range(12):
        b.append(text(x0 + j * step, y0 - 12, str(j + 1), 'ax', 'middle'))
    for i, rl in enumerate(rows):
        b.append(text(x0 - 16, y0 + i * step + 3, rl, 'ax', 'middle'))
        for j in range(12):
            col = colours[j % 4]
            b.append(f'<circle cx="{x0 + j * step}" cy="{y0 + i * step}" r="9" style="fill:{col};fill-opacity:0.8;stroke:var(--ink);stroke-width:0.5"/>')
    for j in (4, 8):
        xx = x0 + j * step - step / 2
        b.append(f'<path d="M{xx},{y0 - 12} V{y0 + 7.5 * step}" style="stroke:var(--ink);stroke-width:1;stroke-dasharray:4 3"/>')
    yy = y0 + 3.5 * step
    b.append(f'<path d="M{x0 - 12},{yy} H{x0 + 11.5 * step}" style="stroke:var(--ink);stroke-width:1;stroke-dasharray:4 3"/>')
    for d in range(6):
        bx = x0 + (d % 3) * 4 * step + 1.5 * step
        by = y0 - 26 if d < 3 else y0 + 8 * step - 2
        b.append(bold(bx, by, f'Donor {d + 1}', 'middle'))
    b.append(f'<circle cx="{x0 + step}" cy="{y0}" r="12" style="fill:none;stroke:var(--ink);stroke-width:1.6"/>')
    lx = x0 + 12 * step + 10
    for k, (col, name) in enumerate(zip(colours, ('Control: DCs with no molecule', 'Molecule A', 'Molecule B', 'Molecule C'))):
        b.append(f'<circle cx="{lx + 8}" cy="{y0 + 10 + k * 20}" r="7" style="fill:{col};fill-opacity:0.8;stroke:var(--ink);stroke-width:0.5"/>')
        b.append(text(lx + 22, y0 + 13 + k * 20, name))
    b += [text(lx, y0 + 100, 'Each donor: a block of 4 columns × 4 rows,', 'ax'),
          text(lx, y0 + 112, 'one column per condition, its 4 wells', 'ax'),
          text(lx, y0 + 124, 'the replicates. Comparisons are always', 'ax'),
          text(lx, y0 + 136, 'made within one donor.', 'ax'),
          text(lx, y0 + 156, 'Ringed: donor 1, molecule A, well A2,', 'ax'),
          text(lx, y0 + 168, 'the well the next figures zoom into', 'ax')]
    return svg(y0 + 8 * step + 12, 'A 96-well plate map split by dashed lines into six blocks of four columns by four '
                                   'rows, one per donor; in each block the four columns hold the control and molecules '
                                   'A, B and C, each in four wells down its column', b)


# ---------------------------------------------------------------- the example plate as beeswarms (slides 8 and 9)
def fig_beeswarm() -> str:
    ex = json.loads((RES / 'example_plate.json').read_text())
    groups = [('Control', CTRL, ex['control']), ('Molecule A', MOL_A, ex['A']['T']),
              ('Molecule B', MOL_B, ex['B']['T']), ('Molecule C', MOL_C, ex['C']['T'])]
    rng = np.random.default_rng(9)
    mu, sd, cut = math.log(0.95), math.log(2.2 / 0.95) / stats.norm.ppf(0.99), 2.2
    lo, hi, top, bot = math.log(0.25), math.log(8.0), 36, 196
    y = lambda v: bot - (math.log(v) - lo) / (hi - lo) * (bot - top)
    b = []
    for v in (0.25, 0.5, 1, 2, 4, 8):
        b.append(f'<path class="axis" d="M54,{f(y(v))} H{W - 8}" style="stroke-dasharray:1 3"/>')
        b.append(text(48, y(v) + 3, f'×{v:g}', 'ax', 'end'))
    b.append(text(12, (top + bot) / 2, 'fold change (log scale)', 'ax', 'middle', f' transform="rotate(-90 12 {(top + bot) / 2})"'))
    col_w, x = 36.0, 72.0
    for gi, (name, colour, ks) in enumerate(groups):
        start = x
        for k in ks:
            # 100 blue dots, each standing for 10 of the well's nanowells below the cutoff, by stratified quantiles
            qs = (np.arange(100) + rng.uniform(0.2, 0.8, 100)) / 100 * stats.norm.cdf((math.log(cut) - mu) / sd)
            vals = np.exp(mu + sd * stats.norm.ppf(qs))
            bins: dict = {}
            for v in sorted(vals):
                key = round(y(v) / 4.2)
                n = bins.get(key, 0)
                bins[key] = n + 1
                off = ((n + 1) // 2) * 3.3 * (1 if n % 2 else -1)
                b.append(f'<circle cx="{f(x + col_w / 2 + off)}" cy="{f(y(v))}" r="1.7" style="fill:{colour};fill-opacity:0.75"/>')
            # every nanowell past the cutoff drawn, orange: A's from a higher curve (centred on ×2.8, as in section 4),
            # B's well at 64 spread far out, the rest from the control tail
            if name == 'Molecule A':
                tail = np.exp(rng.normal(math.log(2.8), 0.18, 4 * k))
                tail = tail[tail > cut][:k]
            elif name == 'Molecule B' and k == 64:
                tail = np.exp(rng.uniform(math.log(2.3), math.log(5.5), k))
            else:
                tail = np.exp(mu + sd * stats.norm.ppf(rng.uniform(stats.norm.cdf((math.log(cut) - mu) / sd), 0.9995, k)))
            bins = {}
            for v in sorted(tail):
                key = round(y(v) / 3.4)
                n = bins.get(key, 0)
                while n >= 9:                       # a full row moves up a step rather than out of the column
                    key -= 1
                    n = bins.get(key, 0)
                bins[key] = n + 1
                off = ((n + 1) // 2) * 3.4 * (1 if n % 2 else -1)
                b.append(f'<circle cx="{f(x + col_w / 2 + off)}" cy="{f(key * 3.4)}" r="1.6" style="fill:{PAST}"/>')
            b.append(text(x + col_w / 2, bot + 13, str(k), 'lab', 'middle', ' style="font-weight:600;fill:' + PAST + '"'))
            x += col_w
        b.append(text((start + x) / 2, 24, name, 'lab', 'middle', ' style="font-weight:600"'))
        if gi < 3:
            b.append(f'<path d="M{f(x + 6)},{top - 6} V{bot + 18}" style="stroke:var(--rule);stroke-width:1"/>')
        x += 12
    b.append(f'<path d="M54,{f(y(cut))} H{f(x)}" style="stroke:var(--ink);stroke-width:1.2;stroke-dasharray:5 3"/>')
    b.append(text(x + 2, y(cut) + 3, 'cutoff ×2.2', 'ax'))
    b.append(text(48, bot + 13, 'K =', 'lab', 'end', ' style="font-weight:600"'))
    b.append(text(54, bot + 30, 'one column per well · condition colour: 1 dot = 10 nanowells · orange: 1 dot = 1 nanowell past the cutoff, every one drawn, so their number is K', 'ax'))
    return svg(int(bot + 36), 'Beeswarm of nanowell fold change on a log scale, one column per well: four control wells '
                              'and four wells each of molecules A, B and C. One dashed cutoff line at about ×2.2 crosses '
                              'all sixteen; the orange dots past it are each well’s count K: control 7, 8, 14, 11; '
                              'A 21, 24, 28, 23; B 9, 10, 64, 13; C 13, 15, 15, 14', b)


# ---------------------------------------------------------------- the log-likelihood hill and its interval (slides 15 and 38)
def profile():
    from review.features.nanowell.rare_exceedance_compute import fit_bb
    ex = json.loads((RES / 'example_plate.json').read_text())
    k = np.array(ex['control'] + ex['A']['T'], float)
    n = np.full(8, 1000.0)
    X = np.column_stack([np.ones(8), [0] * 4 + [1] * 4])
    ds = np.linspace(0.0, 1.5, 61)
    return ds, np.array([fit_bb(k, n, X, fixed={1: float(d)}).loglik for d in ds]), ex['A']


def fig_hill() -> str:
    ds, ll, A = profile()
    peak, l0 = A['l1'], A['l0']
    lo_d, hi_d = math.log(A['ci'][0]), math.log(A['ci'][1])
    x0, x1, y0, y1 = 60, 420, 30, 176
    ymin, ymax = -28.5, -19.5
    X = lambda d: x0 + d / 1.5 * (x1 - x0)
    Y = lambda v: y1 - (v - ymin) / (ymax - ymin) * (y1 - y0)
    b = [f'<path class="axis" d="M{x0},{y1} H{x1} M{x0},{y0} V{y1}"/>']
    for v in (-28, -26, -24, -22, -20):
        b.append(f'<path class="axis" d="M{x0},{f(Y(v))} H{x1}" style="stroke-dasharray:1 3"/>')
        b.append(text(x0 - 4, Y(v) + 3, f'−{-v}', 'ax', 'end'))
    for d in (0, 0.5, 1.0, 1.5):
        b.append(text(X(d), y1 + 12, f'{d:g}', 'ax', 'middle'))
    b.append(text((x0 + x1) / 2, y1 + 25, 'the gap δ (log-odds)', 'ax', 'middle'))
    b.append(text(16, (y0 + y1) / 2, 'best log L at that δ', 'ax', 'middle', f' transform="rotate(-90 16 {(y0 + y1) / 2})"'))
    b.append('<path class="bb" d="M' + ' L'.join(f'{f(X(d))},{f(Y(v))}' for d, v in zip(ds, ll)) + '"/>')
    # the interval: every δ whose log L is within 1.92 of the top
    cut = peak - 1.92
    b.append(f'<path d="M{x0},{f(Y(cut))} H{x1}" style="stroke:var(--warn);stroke-width:1.2;stroke-dasharray:5 3"/>')
    b.append(f'<path d="M{f(X(lo_d))},{f(Y(cut))} H{f(X(hi_d))}" style="stroke:var(--warn);stroke-width:3.5"/>')
    b.append(text(x1 - 2, Y(cut) + 13, '1.92 below the top', 'ax', 'end', ' style="fill:var(--warn)"'))
    # the two fits and the search
    b.append(f'<circle cx="{f(X(0))}" cy="{f(Y(l0))}" r="4.5" style="fill:var(--paper);stroke:var(--ink);stroke-width:1.4"/>')
    b.append(f'<circle cx="{f(X(A["delta"]))}" cy="{f(Y(peak))}" r="4.5" style="fill:{MOL_A}"/>')
    for d in (0.15, 0.35, 0.6):
        v = float(np.interp(d, ds, ll))
        b.append(f'<circle cx="{f(X(d))}" cy="{f(Y(v))}" r="2.6" style="fill:var(--muted)"/>')
    b.append(text(X(0) + 8, Y(l0) + 4, f'fit without a gap: δ = 0, log L = −{-l0:.2f}', 'ax'))
    b.append(text(X(A['delta']), Y(peak) - 8, f'best fit: δ = {A["delta"]:.2f}, log L = −{-peak:.2f}', 'lab', 'middle'))
    # right: what it says
    rx = 450
    b += [bold(rx, 40, 'Read upwards: the search'), text(rx, 53, 'start from a guess of α, δ and r,', 'ax'),
          text(rx, 64, 'nudge them the way log L rises,', 'ax'), text(rx, 75, 'stop when no nudge raises it', 'ax'),
          text(rx, 88, f'climb from no gap to the top: {peak - l0:.2f}', 'ax'),
          bold(rx, 110, 'Read sideways: the 95 % interval'),
          text(rx, 123, f'every δ above the dashed line: {lo_d:.2f} to {hi_d:.2f}', 'ax'),
          text(rx, 134, f'as odds ratios e^δ: {A["ci"][0]:.1f} to {A["ci"][1]:.1f}', 'ax'),
          text(rx, 145, '1.92 = 3.84 ÷ 2, and 3.84 = 1.96²: the test', 'ax'),
          text(rx, 156, 'run backwards, two-sided at 5 %', 'ax'),
          text(rx, 167, 'not symmetric: the hill is steeper on one side', 'ax')]
    return svg(206, 'The best log-likelihood at each value of the gap, for molecule A against control: a hill from '
                    f'−{-l0:.2f} at δ = 0 to −{-peak:.2f} at δ = {A["delta"]:.2f}; a dashed line 1.92 below its top '
                    f'crosses it at δ = {lo_d:.2f} and {hi_d:.2f}, the 95 % interval', b)


# ---------------------------------------------------------------- the beta and the beta-binomial (slide 34)
def fig_beta() -> str:
    ex = json.loads((RES / 'example_plate.json').read_text())
    A, B = ex['A'], ex['B']
    cases = [('r = 0 (binomial)', A['mu0'], 0.0, 'var(--muted)', '4 3'),
             (f'A, fit without a gap: π = {A["mu0"] * 100:.1f} %, r = {A["r0"]:.4f}', A['mu0'], A['r0'], 'var(--ink)', ''),
             (f'B’s treated group: π = {B["mu_t"] * 100:.1f} %, r = {B["r1"]:.3f}', B['mu_t'], B['r1'], MOL_B, '')]
    b = [bold(10, 12, '1. The beta: which rates πᵢ a well may have'), bold(360, 12, '2. The beta-binomial: which counts K follow')]
    # left panel: beta densities over 0..6 %
    x0, x1, y0, y1 = 40, 320, 30, 150
    X = lambda p: x0 + p / 0.06 * (x1 - x0)
    ps = np.linspace(0.0005, 0.06, 240)
    dens = []
    for _, mu, r, _, _ in cases[1:]:
        a, bb = mu * (1 - r) / r, (1 - mu) * (1 - r) / r
        dens.append(stats.beta.pdf(ps, a, bb))
    top = max(d.max() for d in dens)
    for (_, mu, r, colour, dash), d in zip(cases[1:], dens):
        pts = ' L'.join(f'{f(X(p))},{f(y1 - v / top * (y1 - y0))}' for p, v in zip(ps, d))
        b.append(f'<path d="M{pts}" style="stroke:{colour};stroke-width:1.8;fill:none"/>')
    b.append(f'<path d="M{f(X(A["mu0"]))},{y0} V{y1}" style="stroke:var(--muted);stroke-width:1;stroke-dasharray:4 3"/>')
    b.append(text(X(A['mu0']) + 3, y0 + 8, 'r = 0: a spike at π', 'ax'))
    b.append(f'<path class="axis" d="M{x0},{y1} H{x1}"/>')
    for p in (0, 0.02, 0.04, 0.06):
        b.append(text(X(p), y1 + 12, f'{p * 100:g} %', 'ax', 'middle'))
    b.append(text((x0 + x1) / 2, y1 + 24, 'a well’s own rate πᵢ', 'ax', 'middle'))
    # right panel: beta-binomial pmf over K 0..70
    x0, x1 = 380, 680
    Xk = lambda k: x0 + k / 70 * (x1 - x0)
    ks = np.arange(0, 71)
    pmfs = []
    for _, mu, r, colour, dash in cases:
        if r <= 1e-6:
            pm = stats.binom.pmf(ks, 1000, mu)
        else:
            pm = stats.betabinom.pmf(ks, 1000, mu * (1 - r) / r, (1 - mu) * (1 - r) / r)
        pmfs.append(pm)
    topk = max(pm.max() for pm in pmfs)
    for (_, _, _, colour, dash), pm in zip(cases, pmfs):
        pts = ' L'.join(f'{f(Xk(k))},{f(y1 - v / topk * (y1 - y0))}' for k, v in zip(ks, pm))
        ds = f';stroke-dasharray:{dash}' if dash else ''
        b.append(f'<path d="M{pts}" style="stroke:{colour};stroke-width:1.8;fill:none{ds}"/>')
    b.append(f'<path d="M{f(Xk(64))},{y0} V{y1}" style="stroke:{MOL_B};stroke-width:1;stroke-dasharray:2 2"/>')
    b.append(text(Xk(64) - 3, y0 + 8, 'K = 64', 'ax', 'end'))
    b.append(f'<path class="axis" d="M{x0},{y1} H{x1}"/>')
    for k in (0, 20, 40, 60):
        b.append(text(Xk(k), y1 + 12, str(k), 'ax', 'middle'))
    b.append(text((x0 + x1) / 2, y1 + 24, 'K, nanowells past the cutoff in a well of 1,000', 'ax', 'middle'))
    for i, (name, _, _, colour, dash) in enumerate(cases):
        ds = f';stroke-dasharray:{dash}' if dash else ''
        b.append(f'<path d="M40,{196 + i * 13} h26" style="stroke:{colour};stroke-width:1.8{ds}"/>')
        b.append(text(72, 199 + i * 13, name, 'ax'))
    a0, b0 = A['mu0'] * (1 - A['r0']) / A['r0'], (1 - A['mu0']) * (1 - A['r0']) / A['r0']
    b.append(text(380, 199, f'πᵢ ~ Beta(a, b), a = π(1 − r) ÷ r, b = (1 − π)(1 − r) ÷ r', 'ax'))
    b.append(text(380, 212, f'A, fit without a gap: a = {a0:.1f}, b = {b0:.0f}', 'ax'))
    b.append(text(380, 225, 'as r → 0 the beta narrows to a spike at π and K becomes binomial', 'ax'))
    return svg(234, 'Left, two beta curves for a well’s own rate: a narrow one for step 4 of A’s test and a wide, '
                    'right-skewed one for B’s treated group. Right, the resulting chances of each count K: the binomial, '
                    'a wider curve, and one with a long right tail under which a count of 64 is unlikely but possible', b)


# ---------------------------------------------------------------- power against the odds ratio (slide 35)
def fig_power() -> str:
    pw = json.loads((RES / 'power.json').read_text())['cells']
    rs = [('0.0', 'r = 0', 'var(--ink)'), ('0.0027', 'r = 0.0027', 'var(--accent)'), ('0.008', 'r = 0.008', MOL_B)]
    ors = sorted({float(k.split('|')[2]) for k in pw})
    b = []
    for pi, design in enumerate(('4+4', '8+4')):
        x0 = 50 + pi * 330
        x1, y0, y1 = x0 + 270, 30, 160
        X = lambda o: x0 + (o - ors[0]) / (ors[-1] - ors[0]) * (x1 - x0)
        Y = lambda v: y1 - v * (y1 - y0)
        c, m = design.split('+')
        b.append(bold((x0 + x1) / 2, 14, f'{c} control + {m} molecule wells', 'middle'))
        b.append(f'<path class="axis" d="M{x0},{y1} H{x1} M{x0},{y0} V{y1}"/>')
        for v in (0, 0.5, 0.8, 1.0):
            b.append(f'<path class="axis" d="M{x0},{f(Y(v))} H{x1}" style="stroke-dasharray:{"4 3" if v == 0.8 else "1 3"}"/>')
            b.append(text(x0 - 4, Y(v) + 3, f'{v * 100:.0f} %', 'ax', 'end'))
        for o in ors:
            b.append(text(X(o), y1 + 12, f'{o:g}', 'ax', 'middle'))
        b.append(text((x0 + x1) / 2, y1 + 25, 'true odds ratio (A’s estimate: 2.4)', 'ax', 'middle'))
        for key, name, colour in rs:
            pts = [(o, pw[f'{design}|{key}|{o:g}' if f'{design}|{key}|{o:g}' in pw else f'{design}|{key}|{o}']['power']) for o in ors]
            b.append('<path d="M' + ' L'.join(f'{f(X(o))},{f(Y(v))}' for o, v in pts) + f'" style="stroke:{colour};stroke-width:1.8;fill:none"/>')
            for o, v in pts:
                b.append(f'<circle cx="{f(X(o))}" cy="{f(Y(v))}" r="2.4" style="fill:{colour}"/>')
    for i, (_, name, colour) in enumerate(rs):
        b.append(f'<path d="M{60 + i * 120},206 h22" style="stroke:{colour};stroke-width:1.8"/>')
        b.append(text(88 + i * 120, 209, name, 'ax'))
    b.append(text(430, 209, 'dashed: 80 %, the usual target', 'ax'))
    return svg(218, 'Two line charts of the share of simulated plates in which the molecule is detected, against the '
                    'true odds ratio from 1.5 to 3, for 4 control and 4 molecule wells and for 8 and 4, with one line '
                    'each for r = 0, 0.0027 and 0.008', b)


# ---------------------------------------------------------------- a shift of the whole distribution (slide 26)
def fig_shift() -> str:
    mu, cut = math.log(0.95), 2.2
    sd = math.log(cut / 0.95) / stats.norm.ppf(0.99)
    # The counts and medians are the slide's wells (control well 2, molecule-A well 2, and the made-up well); the curves
    # are the same distributions drawn smooth.
    panels = [('Control well 2', 'the reference: about 1 % past the cutoff', 0.0, 0.0, 8, 0.92),
              ('Molecule A well 2: rare responders', 'bulk unchanged, 1.5 % far out (×3.5)', 0.0, 0.015, 24, 0.95),
              ('Made up: everything ×1.2', 'every nanowell a little higher', math.log(1.2), 0.0, 35, 1.14)]
    lo, hi = math.log(0.25), math.log(8)
    b = []
    for pi, (name, sub, shift, resp, k, med) in enumerate(panels):
        x0 = 20 + pi * 225
        x1, y0, y1 = x0 + 200, 40, 150
        X = lambda v: x0 + (math.log(v) - lo) / (hi - lo) * (x1 - x0)
        xs = np.exp(np.linspace(lo, hi, 200))
        width = (hi - lo) / 60
        dens = 1000 * (1 - resp) * stats.norm.pdf(np.log(xs), mu + shift, sd) * width
        dens += 1000 * resp * stats.norm.pdf(np.log(xs), math.log(3.5), 0.15) * width
        top = 70.0
        Y = lambda v: y1 - min(v, top) / top * (y1 - y0)
        tail = [(v, d) for v, d in zip(xs, dens) if v >= cut]
        b.append('<path d="M' + f'{f(X(cut))},{y1} L' + ' L'.join(f'{f(X(v))},{f(Y(d))}' for v, d in tail) + f' L{f(X(8))},{y1} Z" style="fill:{PAST};fill-opacity:0.35"/>')
        b.append('<path class="bin" d="M' + ' L'.join(f'{f(X(v))},{f(Y(d))}' for v, d in zip(xs, dens)) + '"/>')
        b.append(f'<path d="M{f(X(cut))},{y0} V{y1}" style="stroke:var(--ink);stroke-width:1;stroke-dasharray:4 3"/>')
        b.append(f'<path d="M{f(X(med))},{y1 + 2} l-4,7 h8 Z" style="fill:var(--ink)"/>')
        b.append(f'<path class="axis" d="M{x0},{y1} H{x1}"/>')
        for v in (0.5, 1, 2, 4):
            b.append(text(X(v), y1 + 20, f'×{v:g}', 'ax', 'middle'))
        b += [bold(x0, 14, name), text(x0, 26, sub, 'ax'),
              text(x1, 52, f'K = {k}', 'lab', 'end', f' style="font-weight:600;fill:{PAST}"'),
              text(x1, 64, f'median ×{med:.2f}', 'ax', 'end')]
    b += [text(20, 186, 'dashed: the cutoff, the controls’ 99th percentile (×2.2) · shaded: nanowells past it · ▲: the well’s median', 'ax'),
          text(20, 199, 'The count rises in both the middle and the right panel: the exceedance test alone cannot tell them apart.', 'ax'),
          text(20, 211, 'The median moves only in the right one, so a test on the wells’ medians, and the shape test, flag the shift.', 'ax')]
    return svg(218, 'Three fold-change distributions of one well against the same cutoff: a control well with about 10 '
                    'nanowells past it; a well with rare responders, bulk unchanged and about 24 past; and a made-up '
                    'well shifted up by a factor of 1.2 with about 35 past, its median moved', b)


# ---------------------------------------------------------------- precision: nanowells against wells (slide 29)
def fig_precision() -> str:
    pi, r = 0.01, 0.01
    se = lambda n, w: math.sqrt((pi * (1 - pi) / n + r * pi * (1 - pi) * (n - 1) / n) / w) * 100
    b = []
    left = [(n, se(n, 4)) for n in (100, 300, 1000, 3000, 10000)]
    right = [(w, se(1000, w)) for w in (2, 4, 6, 9, 12, 16)]
    for pi_, (title, pts, xs_lab, logx) in enumerate((('More nanowells per well (4 wells)', left, 'nanowells per well (log scale)', True),
                                                       ('More replicate wells (1,000 nanowells each)', right, 'replicate wells', False))):
        x0 = 60 + pi_ * 330
        x1, y0, y1 = x0 + 260, 34, 150
        if logx:
            X = lambda v: x0 + (math.log10(v) - 2) / 2 * (x1 - x0)
        else:
            X = lambda v: x0 + (v - 2) / 14 * (x1 - x0)
        Y = lambda v: y1 - v / 0.9 * (y1 - y0)
        b.append(bold((x0 + x1) / 2, 14, title, 'middle'))
        b.append(f'<path class="axis" d="M{x0},{y1} H{x1} M{x0},{y0} V{y1}"/>')
        for v in (0, 0.2, 0.4, 0.6):
            b.append(f'<path class="axis" d="M{x0},{f(Y(v))} H{x1}" style="stroke-dasharray:1 3"/>')
            b.append(text(x0 - 4, Y(v) + 3, f'±{v:.1f}', 'ax', 'end'))
        b.append('<path class="bb" d="M' + ' L'.join(f'{f(X(a))},{f(Y(v))}' for a, v in pts) + '"/>')
        for a, v in pts:
            b.append(f'<circle cx="{f(X(a))}" cy="{f(Y(v))}" r="2.6" style="fill:var(--accent)"/>')
            b.append(text(X(a), Y(v) - 6, f'{v:.2f}', 'ax', 'middle'))
        for a, _ in pts:
            b.append(text(X(a), y1 + 12, f'{a:,}', 'ax', 'middle'))
        b.append(text((x0 + x1) / 2, y1 + 25, xs_lab, 'ax', 'middle'))
    b.append(text(60, 196, 'How precisely a group’s rate is known: ± one standard error, in percentage points, at π = 1 % and r = 0.01', 'ax'))
    return svg(204, 'Two line charts of how precisely a group’s exceedance rate is known. Adding nanowells per well '
                    'levels off at about plus or minus 0.5 percentage points; adding replicate wells keeps shrinking it', b)


FIGURES = {'assay': fig_assay, 'bulk': fig_bulk, 'nanowell': fig_nanowell, 'platemap': fig_platemap,
           'beeswarm': fig_beeswarm, 'hill': fig_hill, 'beta': fig_beta, 'power': fig_power, 'shift': fig_shift,
           'precision': fig_precision}


def main() -> int:
    html = HTML.read_text()
    out, changed = html, []
    for name, draw in FIGURES.items():
        pat = re.compile(rf'(<!--fig:{name}-->)(.*?)(<!--/fig:{name}-->)', re.S)
        if not pat.search(out):
            continue
        new = draw()
        if pat.search(out).group(2) != new:
            changed.append(name)
        out = pat.sub(lambda m: m.group(1) + new + m.group(3), out)
    if '--check' in sys.argv:
        if changed:
            print('figures that differ from figures.py: ' + ', '.join(changed))
            return 1
        print('every marked figure matches figures.py')
        return 0
    HTML.write_text(out)
    print('rewrote: ' + (', '.join(changed) or 'nothing'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
