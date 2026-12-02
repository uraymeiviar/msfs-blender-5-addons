"""FSS OptiX's LO and GI bake against the add-on's Cycles LO bake on a fresh copy of the E2 cockpit (journal
20261202.optix-lo-baker.md, Session 7's step 7; recorded in Session 8).

    copy G:\\e-jets-e2\\assets\\visual\\cockpit\\COCKPIT.blend to tests/_work/lo_baker/COCKPIT.blend (a file copy)
    blender.exe -b --factory-startup tests/_work/lo_baker/COCKPIT.blend
        --python tests/lo_optix/lo_optix_baker.py -- mode=prepare
    blender.exe -b --factory-startup tests/_work/lo_baker/COCKPIT.blend
        --python tests/lo_optix/lo_optix_baker.py -- mode=bake run=<name> target=CCD_L baker=CYCLES|OPTIX seed=0
        bounce=SURFACE|GREY [grey=0.9] [bounces=32] [loss=100] [dump=1]
    blender.exe -b --factory-startup --python tests/lo_optix/lo_optix_baker.py -- mode=compare a=<run> b=<run>
        x=<run> [out=<name>] [masks=<a dump=1 run>]

prepare: every image's path made absolute against the source file's folder (the copy's relative paths do not resolve,
and Cycles would then bake magenta); the Bake settings: LO and GI only (the AO, the curvature and the channels off),
LO Samples 1024, LO Density 1/2, GPU; the copy's bake folder gets an index.json of the AO entries of CCD_L and
CockpitShell.062 alone (from the E2 cockpit's index, read only), so the LO masters have the maintainer's sizes. The
source file's save time into prepare.json. Saved over the copy.
bake: the operators' bake of the target (the hidden second Blender, this repository's add-on) with the baker, the seed
offset, the mode, the grey, the bounces and Loss Scale (%), set in the open file (not saved); the denoise off
(FSS_LO_BAKE_NO_DENOISE) and the raw light kept (FSS_LO_BAKE_KEEP_RAW), copied into tests/_work/lo_baker/<run>/ with
run.json (the bake log's lines, the index's LO record, the time of the operator's bake); dump=1 also keeps each
tile's values (FSS_LO_BAKE_DUMP) in <run>/dump, for the baked pixels of the core and the skirt.
compare: over the pixels the raw masters fill (masks=: only those baked, Session 6's set), x against a and b against a: LO (E grey in Grey mode, else lum(E)) and
E per channel: mean absolute, 99th percentile of the absolute, mean signed difference (and as % of a's mean); the GI
tint (E / its largest channel, neutral where lum(E) < 1e-9, as ao_bake_lo.split): its mean absolute difference over
the channels, weighted by a's LO (decision 7), and unweighted; into <out>.json.
"""

import json
import os
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(REPO_ROOT / 'tests'))
import bpy  # noqa: E402

WORK = REPO_ROOT / 'tests' / '_work' / 'lo_baker'
COPY = WORK / 'COCKPIT.blend'
SOURCE = Path(r'G:\e-jets-e2\assets\visual\cockpit\COCKPIT.blend')
SOURCE_BAKE = Path(r'G:\e-jets-e2\assets\visual\cockpit\COCKPIT.bake')
TARGETS = ('CCD_L', 'CockpitShell.062')
LIT = 1e-9
REC709 = (0.2126, 0.7152, 0.0722)


def args():
    a = dict(mode='bake', run='', target='CCD_L', baker='CYCLES', seed='0', bounce='SURFACE', grey='0.9',
             bounces='32', loss='100', gi='1', a='', b='', x='', out='', dump='0', masks='')
    for x in sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []:
        k, v = x.split('=', 1)
        a[k] = v
    return a


def log(msg):
    print(f'[lo_optix_baker {time.strftime("%H:%M:%S")}] {msg}', flush=True)


def prepare(t):
    scene = bpy.context.scene
    assert Path(bpy.data.filepath).resolve() == COPY.resolve(), bpy.data.filepath
    src_dir = SOURCE.parent
    made, missing = 0, []
    for im in bpy.data.images:
        if im.source not in ('FILE', 'SEQUENCE', 'TILED') or im.packed_file or not im.filepath:
            continue
        fp = im.filepath
        if fp.startswith('//'):
            fp = os.path.normpath(os.path.join(src_dir, fp[2:].replace('/', os.sep)))
            im.filepath = fp
            made += 1
        if not os.path.exists(fp):
            missing.append(f'{im.name}: {fp}')
        else:
            im.reload()
    s = scene.fss_ao_bake
    s.bake_ao = s.curvature = s.denoise = False
    for g in t.core.CHANNEL_GROUPS:
        setattr(s, f'bake_{g}', False)
    s.bake_lo = s.bake_gi = True
    s.lo_samples, s.lo_density = 1024, '2'
    s.device, s.threads = 'GPU', 12
    folder = Path(t.store.bake_folder())
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    with open(SOURCE_BAKE / 'index.json', encoding='utf-8') as f:
        idx = json.load(f)
    keep = {k: {kk: vv for kk, vv in e.items() if kk != 'lo'} for k, e in idx['masters'].items()
            if e.get('object') in TARGETS}
    with open(folder / 'index.json', 'w', encoding='utf-8') as f:
        json.dump(dict(schema=idx['schema'], settings=idx['settings'], masters=keep), f, indent=1)
    bpy.ops.wm.save_as_mainfile(filepath=str(COPY))
    info = dict(source=str(SOURCE), source_saved=time.strftime('%Y-%m-%d %H:%M:%S',
                                                               time.localtime(SOURCE.stat().st_mtime)),
                images_made_absolute=made, images_missing=missing, masters=sorted(keep))
    (WORK / 'prepare.json').write_text(json.dumps(info, indent=1), encoding='utf-8')
    log(f'prepared: {info}')


def bake(t, a):
    assert Path(bpy.data.filepath).resolve() == COPY.resolve(), bpy.data.filepath
    run = WORK / a['run']
    if run.exists():
        shutil.rmtree(run)
    run.mkdir(parents=True)
    t.tb.refresh()
    s = bpy.context.scene.fss_ao_bake
    s.baker = a['baker']
    s.lo_bounce, s.lo_grey, s.lo_bounces = a['bounce'], float(a['grey']), int(a['bounces'])
    s.lo_loss_scale = float(a['loss'])
    s.bake_gi = a['gi'] == '1'
    env = {'FSS_AO_BAKE_SEED_OFFSET': a['seed'], 'FSS_LO_BAKE_NO_DENOISE': '1', 'FSS_LO_BAKE_KEEP_RAW': '1'}
    if a['dump'] == '1':  # each tile's values per view and piece (core, skirt), -1 where not baked
        env['FSS_LO_BAKE_DUMP'] = str(run / 'dump')
    by = 'FSS OptiX' if a['baker'] == 'OPTIX' else 'Cycles'
    t0 = time.time()
    st = t.bake([a['target']], env=env, lo_by=by)
    wall = time.time() - t0
    folder = Path(t.store.bake_folder())
    key = t.store._state['by_object'][a['target']]
    e = t.store.read_index(str(folder), use_cache=False)['masters'][key]['lo']
    lines = (folder / 'bake.log').read_text(encoding='utf-8').splitlines()
    last = max(i for i, x in enumerate(lines) if 'AO bake of' in x)
    for p in folder.glob(f'{key}.lo*'):  # the LO layout and the raw images of this run
        shutil.copy(p, run / p.name)
    res = dict(target=a['target'], key=key, baker=a['baker'], seed=int(a['seed']), bounce=s.lo_bounce,
               grey=float(s.lo_grey), bounces=int(s.lo_bounces), loss_scale=float(s.lo_loss_scale), gi=bool(s.bake_gi),
               wall_s=round(wall, 1), state=st.get('state'), result=st['results'][-1], W=e['W'], H=e['H'],
               density=e['density'], times=e['times'], layers=e['layers'], log=lines[last:])
    (run / 'run.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    log(f"run {a['run']}: {wall:.1f} s; {e['W']} x {e['H']}, {e['times']}")


def load_run(core, np, name):
    run = WORK / name
    info = json.loads((run / 'run.json').read_text(encoding='utf-8'))
    key = info['key']
    kinds = [k for k in ('lo_raw_r', 'lo_raw_g', 'lo_raw_b', 'lo_raw_y')
             if os.path.isfile(core.image_paths(str(run), key, k)[0])]
    first = core.load_master(str(run), key, kinds[0])
    out = dict(info=info, valid=first['face_map'] >= 0)
    raw = {kinds[0]: first['image']}
    for k in kinds[1:]:
        raw[k] = core.read_image(core.image_paths(str(run), key, k)[0])
    if 'lo_raw_r' in raw:
        out['E'] = np.stack([core.srgb_decode(raw[k].astype(np.float64) / 65535.0)
                             for k in ('lo_raw_r', 'lo_raw_g', 'lo_raw_b')], -1)
    if 'lo_raw_y' in raw:
        out['Y'] = core.srgb_decode(raw['lo_raw_y'].astype(np.float64) / 65535.0)
    if 'close' in first:
        first['close']()
    return out


def baked_pixels(core, np, name, A):
    """The pixels a dump=1 run baked: the core's, else the skirt's inside an island rectangle (bake_tile's rule)."""
    run = WORK / name
    info = json.loads((run / 'run.json').read_text(encoding='utf-8'))
    m = core.load_master(str(run), info['key'], 'lo_raw_r')
    W, H = m['W'], m['H']
    grid = core.tile_grid(W, H, int(info['result'].get('tile') or max(W, H)))
    core_b = np.zeros((H, W), bool)
    skirt_b = np.zeros((H, W), bool)
    for p in sorted((run / 'dump').glob('*.v0.p*.npz')):
        x0, y0, w, h = grid[int(p.name.split('.t')[1].split('.')[0])]
        with np.load(p) as z:
            ok = (z['rgb'][..., 0] if 'rgb' in z else z['y']) >= 0
        (core_b if p.name.endswith('.p0.npz') else skirt_b)[y0:y0 + h, x0:x0 + w] |= ok
    return core_b | (skirt_b & (core.rect_window(m['rects'], 0, 0, W, H) >= 0))


def compare(a):
    import numpy as np
    from test_ao_bake import core
    A, B, X = (load_run(core, np, a[k]) for k in ('a', 'b', 'x'))
    valid = A['valid'] & B['valid'] & X['valid']
    if a['masks']:  # Session 6's pixels: those baked (core, else skirt inside a rectangle), not those filled after
        valid &= baked_pixels(core, np, a['masks'], A)
    grey = A['info']['bounce'] == 'GREY'

    def lo(r):
        return r['Y'] if grey and 'Y' in r else r['E'] @ np.array(REC709)

    def stats(x, ref):
        d = (x - ref)[valid]
        m = float(ref[valid].mean())
        return dict(mean_abs=float(np.abs(d).mean()), p99=float(np.percentile(np.abs(d), 99)),
                    mean_signed=float(d.mean()), mean_signed_pct=float(100 * d.mean() / m) if m else None,
                    mean_ref=m)
    res = dict(runs=dict(a=a['a'], b=a['b'], x=a['x']), pixels=int(valid.sum()), mode=A['info']['bounce'],
               target=A['info']['target'])
    for name, other in (('x_vs_a', X), ('b_vs_a', B)):
        r = dict(LO=stats(lo(other), lo(A)))
        if 'E' in A:
            for c, ch in enumerate('rgb'):
                r[f'E_{ch}'] = stats(other['E'][..., c], A['E'][..., c])

            def tint(E):
                L = E @ np.array(REC709)
                mx = E.max(-1)
                ok = (L >= LIT) & (mx > 0)
                return np.where(ok[..., None], E / np.maximum(mx, 1e-30)[..., None], 1.0)
            td = np.abs(tint(other['E']) - tint(A['E'])).mean(-1)[valid]
            w = np.clip(lo(A), 0.0, None)[valid]
            r['tint_lo_weighted'] = float((td * w).sum() / max(w.sum(), 1e-30))
            r['tint_unweighted'] = float(td.mean())
        res[name] = r
    verdict = {}
    for k in res['x_vs_a']:
        if isinstance(res['x_vs_a'][k], dict):
            verdict[k] = dict(mean_abs=res['x_vs_a'][k]['mean_abs'] <= res['b_vs_a'][k]['mean_abs'],
                              p99=res['x_vs_a'][k]['p99'] <= res['b_vs_a'][k]['p99'])
        else:
            verdict[k] = res['x_vs_a'][k] <= res['b_vs_a'][k]
    res['x_within_cycles_noise'] = verdict
    res['times'] = {k: dict(total_s=r['info']['times'].get('total_s'), bake_s=r['info']['times'].get('bake_s'),
                            wall_s=r['info']['wall_s'], baker=r['info']['result'].get('baker'))
                    for k, r in (('a', A), ('b', B), ('x', X))}
    out = WORK / f"{a['out'] or 'compare_' + a['x']}.json"
    out.write_text(json.dumps(res, indent=1), encoding='utf-8')
    log(f'written {out}')
    print(json.dumps(res, indent=1))


def main():
    a = args()
    if a['mode'] == 'compare':
        compare(a)
        return
    import test_lo_gi_bake as t  # the deployed add-ons purged, this repository's enabled
    if a['mode'] == 'prepare':
        prepare(t)
    elif a['mode'] == 'bake':
        bake(t, a)
    else:
        raise SystemExit(f"unknown mode {a['mode']}")


main()
