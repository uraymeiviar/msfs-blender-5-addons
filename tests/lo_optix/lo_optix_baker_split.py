"""Session 8's comparison split by where a pixel lies (journal 20261202.optix-lo-baker.md): the core and the skirt
pixels baked (from the tiles of a run baked with dump=1: masks=<run>; the skirt's inside an island rectangle where the
core baked none, as bake_tile keeps them) and the pixels the compose filled from their neighbours; and the core by a's
LO level. x against a beside b against a, LO only, with each run's noise
per pixel (Session 2's way: Cycles' std(b - a) / sqrt 2, x's sqrt(var(x - a) - Cycles' squared)).

    blender.exe -b --factory-startup --python tests/lo_optix/lo_optix_baker_split.py -- a=<run> b=<run> x=<run> masks=<run>
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0]))
sys.path.insert(0, str(HERE))
import numpy as np  # noqa: E402
from test_ao_bake import core  # noqa: E402

WORK = HERE.parents[0] / '_work' / 'lo_baker'
REC709 = np.array([0.2126, 0.7152, 0.0722])


def args():
    a = {}
    for x in sys.argv[sys.argv.index('--') + 1:]:
        k, v = x.split('=', 1)
        a[k] = v
    return a


def load(name):
    run = WORK / name
    info = json.loads((run / 'run.json').read_text(encoding='utf-8'))
    key = info['key']
    grey = info['bounce'] == 'GREY'
    kinds = ['lo_raw_y'] if grey else ['lo_raw_r', 'lo_raw_g', 'lo_raw_b']
    first = core.load_master(str(run), key, kinds[0])
    raw = [first['image']] + [core.read_image(core.image_paths(str(run), key, k)[0]) for k in kinds[1:]]
    vals = [core.srgb_decode(r.astype(np.float64) / 65535.0) for r in raw]
    lo = vals[0] if grey else np.stack(vals, -1) @ REC709
    return lo, first


def main():
    a = args()
    LA, m = load(a['a'])
    LB, _ = load(a['b'])
    LX, _ = load(a['x'])
    W, H = m['W'], m['H']
    valid = m['face_map'] >= 0
    # the baked pixels, from a dump=1 run's tiles (bake_tile's rule: the core's, else the skirt's inside a rectangle)
    core_b = np.zeros((H, W), bool)
    skirt_b = np.zeros((H, W), bool)
    for p in sorted((WORK / a['masks'] / 'dump').glob('*.v0.p*.npz')):
        t = int(p.name.split('.t')[1].split('.')[0])
        x0, y0, w, h = core.tile_grid(W, H, int(json.loads((WORK / a['masks'] / 'run.json').read_text())['result']
                                               .get('tile') or max(W, H)))[t]
        with np.load(p) as z:
            ok = (z['rgb'][..., 0] if 'rgb' in z else z['y']) >= 0
        (core_b if p.name.endswith('.p0.npz') else skirt_b)[y0:y0 + h, x0:x0 + w] |= ok
    rect = core.rect_window(m['rects'], 0, 0, W, H) >= 0
    skirt_b &= ~core_b & rect
    parts = dict(core=core_b, skirt=skirt_b, filled=valid & ~core_b & ~skirt_b)
    out = {}

    def row(sel):
        dx, db = (LX - LA)[sel], (LB - LA)[sel]
        sc = db.std() / np.sqrt(2)
        sx = np.sqrt(max(dx.var() - sc ** 2, 0.0))
        return dict(pixels=int(sel.sum()), x_mean_abs=float(np.abs(dx).mean()), b_mean_abs=float(np.abs(db).mean()),
                    x_p99=float(np.percentile(np.abs(dx), 99)), b_p99=float(np.percentile(np.abs(db), 99)),
                    x_signed=float(dx.mean()), b_signed=float(db.mean()), mean_a=float(LA[sel].mean()),
                    noise_cycles=float(sc), noise_x=float(sx), noise_ratio=float(sx / sc) if sc else None)
    for k, sel in parts.items():
        if sel.any():
            out[k] = row(sel)
    for lo, hi in ((0.0, 0.01), (0.01, 0.05), (0.05, 0.2), (0.2, 10.0)):
        sel = core_b & (LA >= lo) & (LA < hi)
        if sel.any():
            out[f'core LO {lo}..{hi}'] = row(sel)
    print(json.dumps(out, indent=1))
    (WORK / f"split_{a['x']}.json").write_text(json.dumps(out, indent=1), encoding='utf-8')


main()
