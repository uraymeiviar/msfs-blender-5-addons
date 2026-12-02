"""The FSS OptiX LO prototype against the add-on's Cycles LO bake (journal 20261202.optix-lo-baker.md, Session 1's
steps 3 and 4). Plain Python with numpy (no Blender).

    python tests/lo_optix/lo_optix_compare.py calib
        writes tests/_work/lo_optix/calib.bin: a 1 m plane under an open-sky hemisphere portal of radius 20 m (as
        tests/test_lo_gi_bake.py test_calibration), 64 x 64 items over it
    python tests/lo_optix/lo_optix_compare.py calibcheck <calib output .f32>
        the plane's LO: mean, min, max, the spread between items, against 1
    python tests/lo_optix/lo_optix_compare.py compare2 <prototype output .f32> <run A> <run B> SURFACE|GREY [p2]
        phase 2 (Session 3's step 4): a colour prototype output (E R, G, B, E grey per item) against two Cycles runs of
        a mode with GI (in tests/_work/lo_optix/p2): the LO, E per channel and the GI tint, each beside B - A, into
        compare2_*.json and .png
    python tests/lo_optix/lo_optix_compare.py compare <prototype output .f32> [seedA] [seedB]
        over the filled master pixels both Cycles runs baked (input_items.npz; each run's dumped tiles, core or skirt
        as the item's stream): the prototype against Cycles seed A and seed B against seed A: mean absolute, 99th
        percentile of the absolute and mean signed difference, the means, and the differences by LO level; into
        compare.json and compare.png (A, prototype, prototype - A, B - A)

Speed phase (Session 5):
    python tests/lo_optix/lo_optix_compare.py probes <work>
        writes <work>/probes.f32 from <work>/input_colour.json: per image 4096 texel centres and 4096 points between
        them (some outside 0 .. 1), for lo-proto.exe --probe
    python tests/lo_optix/lo_optix_compare.py probecheck <work>
        the texture objects' reads against Session 4's (lo-proto.exe's two RGBA per point): at the centres, between them
    python tests/lo_optix/lo_optix_compare.py decals <work> <prototype full .f32> <prototype no decals .f32>
            <Cycles full run> <Cycles no decals run> SURFACE|GREY
        what leaving the decals out changes (no decals - full: LO and E per channel, Session 4's three numbers), in
        the prototype and in Cycles, beside Cycles' seed noise (B - A of compare2), into decals_<mode>.json
    python tests/lo_optix/lo_optix_compare.py steps <work> <run> [<run> ...]
        each prototype run's tracing time, rays and G rays/s, and its output against the run before it (the same seed:
        what the fix changed): LO (lum of E colour, and E grey) mean absolute, maximum and mean signed difference
    compare2 also writes the noise of one run per pixel (Session 2's way): Cycles' std(B - A) / sqrt 2, the
    prototype's sqrt(var(prototype - A) - Cycles' squared), for the time at the same noise.
"""

import json
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
WORK = REPO_ROOT / 'tests' / '_work' / 'lo_optix'
PIECE = np.dtype([('position', '<f4', (9,)), ('normal', '<f4', (9,)), ('jacobian', '<f4', (4,)), ('skip', '<u4'),
                  ('padding', '<u4', (3,))])
ITEM = np.dtype([('x', '<u4'), ('y', '<u4'), ('piece', '<u4'), ('stream', '<u4'), ('l1', '<f4'), ('l2', '<f4')])
TRI = np.dtype([('normal', '<f4', (9,)), ('alpha', '<f4'), ('flags', '<u4'), ('padding', '<u4')])


def hemisphere(radius=20.0, segments=64, rings=16):
    """Triangles (n, 3, 3) of a hemisphere over z = 0, from the horizon to the pole."""
    tris = []
    el = np.linspace(0.0, np.pi / 2, rings + 1)
    az = np.linspace(0.0, 2 * np.pi, segments + 1)

    def p(e, a):
        return radius * np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])
    for i in range(rings):
        for j in range(segments):
            a, b, c, d = p(el[i], az[j]), p(el[i], az[j + 1]), p(el[i + 1], az[j + 1]), p(el[i + 1], az[j])
            tris.append((a, b, c))
            if i < rings - 1:
                tris.append((a, c, d))
    return np.array(tris)


def jacobians(uv):
    e1 = uv[:, 1] - uv[:, 0]
    e2 = uv[:, 2] - uv[:, 0]
    det = e1[:, 0] * e2[:, 1] - e2[:, 0] * e1[:, 1]
    return np.stack([e2[:, 1] / det, -e2[:, 0] / det, -e1[:, 1] / det, e1[:, 0] / det], axis=1)


def calib():
    n = 64
    plane = np.array([[[-0.5, -0.5, 0], [0.5, -0.5, 0], [0.5, 0.5, 0]], [[-0.5, -0.5, 0], [0.5, 0.5, 0], [-0.5, 0.5, 0]]])
    uv = (plane[:, :, :2] + 0.5) * n
    sky = hemisphere()
    verts = np.concatenate([plane, sky]).reshape(-1, 9)
    tri = np.zeros(len(verts), TRI)
    tri['normal'][:2] = np.tile([0, 0, 1], 3)
    sn = np.cross(sky[:, 1] - sky[:, 0], sky[:, 2] - sky[:, 0])
    sn /= np.linalg.norm(sn, axis=1, keepdims=True)
    tri['normal'][2:] = np.repeat(sn, 3, axis=0).reshape(-1, 9)
    tri['alpha'] = 1.0
    tri['flags'][2:] = 1
    pieces = np.zeros(2, PIECE)
    pieces['position'] = plane.reshape(2, 9)
    pieces['normal'] = np.tile([0, 0, 1], 3)
    pieces['jacobian'] = jacobians(uv)
    pieces['skip'] = [0, 1]
    ys, xs = np.mgrid[0:n, 0:n]
    xs, ys = xs.ravel(), ys.ravel()
    c = np.stack([xs + 0.5, ys + 0.5], axis=1)
    first = (c[:, 0] - c[:, 1]) >= 0  # below the diagonal: triangle 0
    items = np.zeros(len(xs), ITEM)
    items['x'], items['y'], items['piece'] = xs, ys, np.where(first, 0, 1)
    for k in (0, 1):
        sel = items['piece'] == k
        a, b, cc = uv[k]
        v0, v1, w = b - a, cc - a, c[sel] - a
        d = v0[0] * v1[1] - v0[1] * v1[0]
        items['l1'][sel] = (w[:, 0] * v1[1] - w[:, 1] * v1[0]) / d
        items['l2'][sel] = (v0[0] * w[:, 1] - v0[1] * w[:, 0]) / d
    WORK.mkdir(parents=True, exist_ok=True)
    with open(WORK / 'calib.bin', 'wb') as f:
        f.write(b'FSSLOIN1')
        f.write(np.array([len(verts), len(pieces), len(items), n, n], '<u4').tobytes())
        f.write(verts.astype('<f4').tobytes())
        f.write(tri.tobytes())
        f.write(pieces.tobytes())
        f.write(items.tobytes())
    print(f'calib.bin: {len(verts)} triangles ({len(sky)} sky), {len(items)} items')
    # phase 2: the same scene as an FSSLOIN2 input, the plane a white material (constant programs), the sky none
    code = [0, 1.0, 17, 0, 1.0, 0, 1.0, 0, 1.0, 17]  # alpha: const 1, end; colour: const 1 x 3, end
    entries = np.array([[0, 3]], '<u4')
    tri_mat = np.full(len(verts), 0xFFFFFFFF, '<u4')
    tri_mat[:2] = 0
    with open(WORK / 'calib_colour.bin', 'wb') as f:
        f.write(b'FSSLOIN2')
        f.write(np.array([len(verts), len(pieces), len(items), n, n, 0, 0, 1, len(code), 0], '<u4').tobytes())
        f.write(verts.astype('<f4').tobytes())
        f.write(tri.tobytes())
        f.write(pieces.tobytes())
        f.write(items.tobytes())
        f.write(tri_mat.tobytes())
        f.write(entries.tobytes())
        f.write(np.array(code, '<f4').tobytes())
    print('calib_colour.bin: the same, white plane material')


def calibcheck(path, channels='1'):
    v = np.fromfile(path, '<f4')
    if int(channels) > 1:  # a colour output: every channel (E R, G, B, E grey) and lum(E)
        v = v.reshape(-1, int(channels)).astype(np.float64)
        out = {}
        for i, ch in enumerate('RGBY'[:v.shape[1]]):
            x = v[:, i]
            out[ch] = dict(mean=float(x.mean()), min=float(x.min()), max=float(x.max()),
                           std_of_mean=float(x.std() / np.sqrt(len(x))), worst_abs=float(np.abs(x - 1).max()))
        lum = v[:, :3] @ np.array([0.2126, 0.7152, 0.0722])
        out['lum'] = dict(mean=float(lum.mean()), worst_abs=float(np.abs(lum - 1).max()))
        print(json.dumps(out, indent=1))
        return out
    res = dict(items=int(len(v)), mean=float(v.mean()), min=float(v.min()), max=float(v.max()),
               std_between_items=float(v.std()), std_of_mean=float(v.std() / np.sqrt(len(v))),
               worst_abs=float(np.abs(v - 1).max()))
    print(json.dumps(res, indent=1))
    return res


def cycles_maps(run, W, H):
    """(core, skirt) maps (H, W) of a Cycles run's dumped tiles, -1 where not baked."""
    r = json.loads((WORK / run / 'run.json').read_text(encoding='utf-8'))
    tile = int(r['tile'])
    grid = [(x0, y0, min(tile, W - x0), min(tile, H - y0)) for y0 in range(0, H, tile) for x0 in range(0, W, tile)]
    maps = [np.full((H, W), -1.0), np.full((H, W), -1.0)]
    for i, (x0, y0, w, h) in enumerate(grid):
        for part in (0, 1):
            p = WORK / run / 'dump' / f"{r['key']}.t{i}.v0.p{part}.npz"
            if p.exists():
                with np.load(p) as z:
                    y = z['y']
                assert y.shape == (h, w), (p, y.shape, (h, w))
                maps[part][y0:y0 + h, x0:x0 + w] = y
    return maps, r


def stats(d):
    a = np.abs(d)
    return dict(mean_abs=float(a.mean()), p99_abs=float(np.percentile(a, 99)), mean_signed=float(d.mean()),
                rms=float(np.sqrt((d * d).mean())))


def compare(out_path, run_a='seedA', run_b='seedB', items_name='input_items.npz'):
    with np.load(WORK / items_name) as z:
        xs, ys, stream, W, H = z['x'], z['y'], z['stream'], int(z['W']), int(z['H'])
    P = np.fromfile(out_path, '<f4').astype(np.float64)
    assert len(P) == len(xs), (len(P), len(xs))
    vals, runs = {}, {}
    for name in (run_a, run_b):
        (mc, ms), r = cycles_maps(name, W, H)
        vals[name] = np.where(stream == 0, mc[ys, xs], ms[ys, xs])
        runs[name] = dict(bake_s=r['times']['bake_s'], total_s=r['times']['total_s'], calls=r['calls'],
                          baked_px=int(((mc >= 0) | (ms >= 0)).sum()))
    A, B = vals[run_a], vals[run_b]
    ok = (A >= 0) & (B >= 0)
    res = dict(items=int(len(xs)), compared=int(ok.sum()), not_baked_by_cycles_a=int((A < 0).sum()),
               not_baked_by_cycles_b=int((B < 0).sum()), runs=runs,
               mean=dict(prototype=float(P[ok].mean()), a=float(A[ok].mean()), b=float(B[ok].mean())),
               prototype_vs_a=stats(P[ok] - A[ok]), b_vs_a=stats(B[ok] - A[ok]),
               prototype_vs_mean_ab=stats(P[ok] - (A[ok] + B[ok]) / 2))
    for s, name in ((0, 'core'), (1, 'skirt')):
        k = ok & (stream == s)
        if k.any():
            res[name] = dict(n=int(k.sum()), prototype_vs_a=stats(P[k] - A[k]), b_vs_a=stats(B[k] - A[k]))
    # by LO level (the mean of A and B): where the differences lie
    ref = (A + B) / 2
    levels = []
    for lo, hi in ((0, 0.05), (0.05, 0.15), (0.15, 0.25), (0.25, 0.35), (0.35, 0.5), (0.5, 2.0)):
        k = ok & (ref >= lo) & (ref < hi)
        if k.any():
            levels.append(dict(range=[lo, hi], n=int(k.sum()), prototype_vs_a=stats(P[k] - A[k]),
                               b_vs_a=stats(B[k] - A[k])))
    res['by_level'] = levels
    # bias against the noise: the signed mean over 64 x 64 px blocks
    bx, by = xs // 64, ys // 64
    blk = by * ((W + 63) // 64) + bx
    nb = int(blk.max()) + 1
    cnt = np.bincount(blk[ok], minlength=nb)
    keep = cnt >= 256
    dp = np.bincount(blk[ok], (P - ref)[ok], nb)[keep] / cnt[keep]
    db = np.bincount(blk[ok], (B - A)[ok] / 2, nb)[keep] / cnt[keep]
    res['blocks_64px'] = dict(n=int(keep.sum()), prototype_minus_mean_ab=dict(
        mean_abs=float(np.abs(dp).mean()), max_abs=float(np.abs(dp).max())),
        half_b_minus_a=dict(mean_abs=float(np.abs(db).mean()), max_abs=float(np.abs(db).max())))
    name = Path(out_path).stem
    (WORK / f'compare_{name}.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    print(json.dumps(res, indent=1))
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        imgs = []
        for v in (A, P, P - A, B - A):
            m = np.full((H, W), np.nan)
            m[ys[ok], xs[ok]] = v[ok]
            imgs.append(m)
        fig, ax = plt.subplots(1, 4, figsize=(24, 6.5))
        for a_, im, t, vr in zip(ax, imgs, ('Cycles seed A', 'prototype', 'prototype - A', 'seed B - A'),
                                 ((0, 0.6), (0, 0.6), (-0.1, 0.1), (-0.1, 0.1))):
            h = a_.imshow(im, origin='lower', vmin=vr[0], vmax=vr[1], cmap='gray' if vr[0] == 0 else 'coolwarm')
            a_.set_title(t)
            a_.axis('off')
            fig.colorbar(h, ax=a_, fraction=0.04)
        fig.tight_layout()
        fig.savefig(WORK / f'compare_{name}.png', dpi=90)
    except ImportError:
        pass
    return res


# ---- phase 2 (Session 3's step 4) -----------------------------------------------------------------------------------

REC709 = np.array([0.2126, 0.7152, 0.0722])
LIT = 1e-9  # ao_bake_lo.LIT


def cycles_maps2(run, W, H, work):
    """{'rgb': (core, skirt) (H, W, 3), 'y': (core, skirt) (H, W) or None} of a phase-2 Cycles run's dumped tiles (-1
    where not baked; 'y' only in a Grey run)."""
    r = json.loads((work / run / 'run.json').read_text(encoding='utf-8'))
    tile = int(r['tile'])
    grid = [(x0, y0, min(tile, W - x0), min(tile, H - y0)) for y0 in range(0, H, tile) for x0 in range(0, W, tile)]
    maps = dict(rgb=[np.full((H, W, 3), -1.0), np.full((H, W, 3), -1.0)],
                y=[np.full((H, W), -1.0), np.full((H, W), -1.0)])
    has_y = False
    for i, (x0, y0, w, h) in enumerate(grid):
        for part in (0, 1):
            p = work / run / 'dump' / f"{r['key']}.t{i}.v0.p{part}.npz"
            if p.exists():
                with np.load(p) as z:
                    if 'rgb' in z:
                        maps['rgb'][part][y0:y0 + h, x0:x0 + w] = z['rgb']
                    if 'y' in z:
                        has_y = True
                        maps['y'][part][y0:y0 + h, x0:x0 + w] = z['y']
    if not has_y:
        maps['y'] = None
    return maps, r


def tint(E):
    """ao_bake_lo.split's GI tint: E / its largest channel, neutral (1) where lum(E) < LIT."""
    L = E @ REC709
    mx = E.max(axis=-1)
    lit = (L >= LIT) & (mx > 0)
    return np.where(lit[:, None], E / np.maximum(mx, 1e-30)[:, None], 1.0), lit


def met(p, b):
    """The finish line: the prototype against A no larger than B against A in all three numbers."""
    return bool(p['mean_abs'] <= b['mean_abs'] and p['p99_abs'] <= b['p99_abs']
                and abs(p['mean_signed']) <= abs(b['mean_signed']))


def compare2(out_path, run_a, run_b, mode, work_name='p2', items_name='input_colour_items.npz'):
    """mode SURFACE (LO = lum(E)) or GREY (LO = the grey E): the prototype (4 floats per item: E R, G, B, E grey)
    against Cycles seed A, beside seed B against A, over the pixels both Cycles runs baked: LO, E per channel and the
    GI tint (on the pixels lit in A, B and the prototype)."""
    work = WORK / work_name if work_name else WORK
    with np.load(work / items_name) as z:
        xs, ys, stream, W, H = z['x'], z['y'], z['stream'], int(z['W']), int(z['H'])
    P = np.fromfile(out_path, '<f4').astype(np.float64).reshape(-1, 4)
    assert len(P) == len(xs), (len(P), len(xs))
    val, runs = {}, {}
    for name in (run_a, run_b):
        m, r = cycles_maps2(name, W, H, work)
        rgb = np.where((stream == 0)[:, None], m['rgb'][0][ys, xs], m['rgb'][1][ys, xs])
        y = None
        if m['y'] is not None:
            y = np.where(stream == 0, m['y'][0][ys, xs], m['y'][1][ys, xs])
        val[name] = (rgb, y)
        runs[name] = dict(bake_s=r['times']['bake_s'], total_s=r['times']['total_s'], calls=r['calls'],
                          bounce=r.get('bounce'), gi=r.get('gi'))
    (A, Ay), (B, By) = val[run_a], val[run_b]
    grey = mode.upper() == 'GREY'
    ok = (A[:, 0] >= 0) & (B[:, 0] >= 0)
    if grey:
        assert Ay is not None and By is not None, 'a Grey run without its grey pass'
        ok &= (Ay >= 0) & (By >= 0)
    res = dict(mode=mode, prototype=str(out_path), items=int(len(xs)), compared=int(ok.sum()), runs=runs,
               quantities={})
    q = res['quantities']

    def add(name, p, a, b):
        sp, sb = stats(p - a), stats(b - a)
        q[name] = dict(mean=dict(prototype=float(p.mean()), a=float(a.mean()), b=float(b.mean())),
                       prototype_vs_a=sp, b_vs_a=sb, met=met(sp, sb))
    Pc, Ac, Bc = P[ok, :3], A[ok], B[ok]
    LOp = P[:, 3] if grey else P[:, :3] @ REC709
    LOa = Ay if grey else A @ REC709
    LOb = By if grey else B @ REC709
    add('LO', LOp[ok], LOa[ok], LOb[ok])
    for c, ch in enumerate('RGB'):
        add(f'E_{ch}', Pc[:, c], Ac[:, c], Bc[:, c])
    tp, lp = tint(Pc)
    ta, la = tint(Ac)
    tb, lb = tint(Bc)
    lit = lp & la & lb
    res['tint_lit_pixels'] = int(lit.sum())
    res['tint_lit_in_some_only'] = int((~lit & (lp | la | lb)).sum())
    for c, ch in enumerate('RGB'):
        add(f'tint_{ch}', tp[lit, c], ta[lit, c], tb[lit, c])
    # the tint by light level (lum of the mean of A and B): where it differs
    Lref = ((Ac + Bc) / 2) @ REC709
    tl = []
    for lo, hi in ((LIT, 1e-4), (1e-4, 1e-3), (1e-3, 1e-2), (1e-2, 1e9)):
        k = lit & (Lref >= lo) & (Lref < hi)
        if k.any():
            tl.append(dict(lum=[lo, hi], n=int(k.sum()), **{f'tint_{ch}': dict(
                prototype_vs_a=stats(tp[k, c] - ta[k, c]), b_vs_a=stats(tb[k, c] - ta[k, c]))
                for c, ch in enumerate('RGB')}))
    res['tint_by_level'] = tl
    res['unlit'] = dict(a=int((~la).sum()), b=int((~lb).sum()), prototype=int((~lp).sum()))
    res['met_all'] = all(v['met'] for v in q.values())
    # the noise of one run per pixel (Session 2): Cycles std(B - A) / sqrt 2; the prototype the rest of var(P - A)
    sc = float(np.std((LOb - LOa)[ok]) / np.sqrt(2.0))
    vp = float(np.var((LOp - LOa)[ok])) - sc * sc
    res['noise_LO'] = dict(cycles=sc, prototype=float(np.sqrt(max(vp, 0.0))),
                           prototype_over_cycles_squared=float(max(vp, 0.0) / (sc * sc)))
    # where the LO differs: 64 px blocks of the signed difference against the mean of A and B, by level, core / skirt
    lo_q = q['LO']
    ref = (LOa + LOb) / 2
    bx, by = xs // 64, ys // 64
    blk = by * ((W + 63) // 64) + bx
    nb = int(blk.max()) + 1
    cnt = np.bincount(blk[ok], minlength=nb)
    keep = cnt >= 256
    dp = np.bincount(blk[ok], (LOp - ref)[ok], nb)[keep] / cnt[keep]
    db = np.bincount(blk[ok], (LOb - LOa)[ok] / 2, nb)[keep] / cnt[keep]
    lo_q['blocks_64px'] = dict(n=int(keep.sum()), prototype_minus_mean_ab=dict(
        mean_abs=float(np.abs(dp).mean()), max_abs=float(np.abs(dp).max())),
        half_b_minus_a=dict(mean_abs=float(np.abs(db).mean()), max_abs=float(np.abs(db).max())))
    levels = []
    for lo, hi in ((0, 0.05), (0.05, 0.15), (0.15, 0.25), (0.25, 0.35), (0.35, 0.5), (0.5, 2.0)):
        k = ok & (ref >= lo) & (ref < hi)
        if k.any():
            levels.append(dict(range=[lo, hi], n=int(k.sum()), prototype_vs_a=stats(LOp[k] - LOa[k]),
                               b_vs_a=stats(LOb[k] - LOa[k])))
    lo_q['by_level'] = levels
    for s_, name in ((0, 'core'), (1, 'skirt')):
        k = ok & (stream == s_)
        if k.any():
            lo_q[name] = dict(n=int(k.sum()), prototype_vs_a=stats(LOp[k] - LOa[k]), b_vs_a=stats(LOb[k] - LOa[k]))
    stem = f'{Path(out_path).stem}_{mode.lower()}_{run_a}'
    (work / f'compare2_{stem}.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    short = {n: dict(p=x['prototype_vs_a'], b=x['b_vs_a'], met=x['met']) for n, x in q.items()}
    print(json.dumps(dict(mode=mode, compared=res['compared'], met_all=res['met_all'], quantities=short), indent=1))
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        imgs = []
        for v in (LOa, LOp, LOp - LOa, LOb - LOa):
            m = np.full((H, W), np.nan)
            m[ys[ok], xs[ok]] = v[ok]
            imgs.append(m)
        fig, ax = plt.subplots(1, 4, figsize=(24, 6.5))
        for a_, im, t, vr in zip(ax, imgs, ('Cycles seed A', 'prototype', 'prototype - A', 'seed B - A'),
                                 ((0, 0.6), (0, 0.6), (-0.1, 0.1), (-0.1, 0.1))):
            h = a_.imshow(im, origin='lower', vmin=vr[0], vmax=vr[1], cmap='gray' if vr[0] == 0 else 'coolwarm')
            a_.set_title(f'LO {mode}: {t}')
            a_.axis('off')
            fig.colorbar(h, ax=a_, fraction=0.04)
        fig.tight_layout()
        fig.savefig(work / f'compare2_{stem}.png', dpi=90)
    except ImportError:
        pass
    return res


def probes(work_name):
    """Points for lo-proto.exe --probe (float32 image, u, v, 0): per image 4096 texel centres, 4096 points anywhere
    (a quarter of them outside 0 .. 1, the extension's part)."""
    work = WORK / work_name
    info = json.loads((work / 'input_colour.json').read_text(encoding='utf-8'))
    rng = np.random.default_rng(5)
    pts, kinds = [], []
    for i, im in enumerate(info['images']):
        w, h = im['size']
        x = rng.integers(0, w, 4096)
        y = rng.integers(0, h, 4096)
        pts.append(np.stack([np.full(4096, i), (x + 0.5) / w, (y + 0.5) / h, np.zeros(4096)], axis=1))
        uv = rng.random((4096, 2))
        uv[:1024] = uv[:1024] * 3.0 - 1.0
        pts.append(np.stack([np.full(4096, i), uv[:, 0], uv[:, 1], np.zeros(4096)], axis=1))
        kinds += [0] * 4096 + [1] * 4096
    P = np.concatenate(pts).astype('<f4')
    P.tofile(work / 'probes.f32')
    np.save(work / 'probes_kind.npy', np.array(kinds, np.uint8))
    print(json.dumps(dict(points=int(len(P)), images=len(info['images']))))


def probecheck(work_name):
    work = WORK / work_name
    info = json.loads((work / 'input_colour.json').read_text(encoding='utf-8'))
    P = np.fromfile(work / 'probes.f32', '<f4').reshape(-1, 4)
    kind = np.load(work / 'probes_kind.npy')
    out = np.fromfile(work / 'probes_out.f32', '<f4').reshape(-1, 2, 4).astype(np.float64)
    d = np.abs(out[:, 0] - out[:, 1])
    res = dict(points=int(len(P)))
    for k, name in ((0, 'texel_centres'), (1, 'between')):
        m = kind == k
        res[name] = dict(max_abs=float(d[m].max()), mean_abs=float(d[m].mean()),
                         p99_abs=float(np.percentile(d[m], 99)),
                         max_abs_colour=float(d[m][:, :3].max()), max_abs_alpha=float(d[m][:, 3].max()))
    worst = []
    for i, im in enumerate(info['images']):
        m = (P[:, 0] == i) & (kind == 1)
        worst.append(dict(name=im['name'], extension=im['extension'], interpolation=im['interpolation'],
                          between_max_abs=float(d[m].max()), centres_max_abs=float(d[(P[:, 0] == i) & (kind == 0)].max())))
    res['images'] = worst
    (work / 'probecheck.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in res.items() if k != 'images'}, indent=1))


def decals(work_name, proto_full, proto_none, run_full, run_none, mode):
    """No decals - full, in the prototype and in Cycles (the same seed: the noise mostly cancels), LO and E per
    channel, over the pixels both Cycles runs baked."""
    work = WORK / work_name
    with np.load(work / 'input_colour_items.npz') as z:
        xs, ys, stream, W, H = z['x'], z['y'], z['stream'], int(z['W']), int(z['H'])
    grey = mode.upper() == 'GREY'
    Pf = np.fromfile(proto_full, '<f4').astype(np.float64).reshape(-1, 4)
    Pn = np.fromfile(proto_none, '<f4').astype(np.float64).reshape(-1, 4)
    val = {}
    for name in (run_full, run_none):
        m, _r = cycles_maps2(name, W, H, work)
        rgb = np.where((stream == 0)[:, None], m['rgb'][0][ys, xs], m['rgb'][1][ys, xs])
        y = np.where(stream == 0, m['y'][0][ys, xs], m['y'][1][ys, xs]) if m['y'] is not None else None
        val[name] = (rgb, y)
    (Cf, Cfy), (Cn, Cny) = val[run_full], val[run_none]
    ok = (Cf[:, 0] >= 0) & (Cn[:, 0] >= 0)
    if grey:
        ok &= (Cfy >= 0) & (Cny >= 0)

    def lo(P, C, Cy, which):
        if which == 'P':
            return P[:, 3] if grey else P[:, :3] @ REC709
        return Cy if grey else C @ REC709
    res = dict(mode=mode, compared=int(ok.sum()), quantities={})
    q = res['quantities']
    pairs = [('LO', lo(Pn, None, None, 'P'), lo(Pf, None, None, 'P'), lo(None, Cn, Cny, 'C'), lo(None, Cf, Cfy, 'C'))]
    for c, ch in enumerate('RGB'):
        pairs.append((f'E_{ch}', Pn[:, c], Pf[:, c], Cn[:, c], Cf[:, c]))
    for name, pn, pf, cn, cf in pairs:
        q[name] = dict(prototype=stats((pn - pf)[ok]), cycles=stats((cn - cf)[ok]),
                       means=dict(prototype_full=float(pf[ok].mean()), prototype_none=float(pn[ok].mean()),
                                  cycles_full=float(cf[ok].mean()), cycles_none=float(cn[ok].mean())),
                       prototype_minus_cycles_of_the_change=stats(((pn - pf) - (cn - cf))[ok]))
    (work / f'decals_{mode.lower()}.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    print(json.dumps(res, indent=1))
    return res


def steps(work_name, *runs):
    work = WORK / work_name
    out, prev = [], None
    for r in runs:
        info = json.loads((work / f'proto_{r}.json').read_text(encoding='utf-8'))
        P = np.fromfile(work / f'proto_{r}.f32', '<f4').astype(np.float64).reshape(-1, 4)
        row = dict(run=r, trace_s=info['trace_s'], rays=info['rays'], grays_per_s=info['grays_per_s'],
                   paths=info.get('paths'), opaque=info.get('opaque'), textures=info.get('textures'),
                   direct=info.get('direct'), mean_colour_lum=float((P[:, :3] @ REC709).mean()),
                   mean_grey=float(P[:, 3].mean()))
        if prev is not None:
            pr, Pp = prev
            for name, a, b in (('colour_lum', P[:, :3] @ REC709, Pp[:, :3] @ REC709), ('grey', P[:, 3], Pp[:, 3])):
                if a.any() and b.any():
                    d = a - b
                    row[f'vs_{pr}_{name}'] = dict(mean_abs=float(np.abs(d).mean()), max_abs=float(np.abs(d).max()),
                                                  mean_signed=float(d.mean()), identical=float((d == 0).mean()))
        out.append(row)
        prev = (r, P)
    (work / f"steps_{'_'.join(runs)}.json").write_text(json.dumps(out, indent=1), encoding='utf-8')
    print(json.dumps(out, indent=1))


if __name__ == '__main__':
    mode = sys.argv[1]
    if mode == 'calib':
        calib()
    elif mode == 'calibcheck':
        calibcheck(*sys.argv[2:])
    elif mode == 'compare':
        compare(*sys.argv[2:])
    elif mode == 'compare2':  # <prototype .f32> <run A> <run B> SURFACE|GREY [work]
        compare2(*sys.argv[2:])
    elif mode == 'probes':
        probes(*sys.argv[2:])
    elif mode == 'probecheck':
        probecheck(*sys.argv[2:])
    elif mode == 'decals':
        decals(*sys.argv[2:])
    elif mode == 'steps':
        steps(*sys.argv[2:])
    else:
        raise SystemExit(f'unknown mode {mode}')
