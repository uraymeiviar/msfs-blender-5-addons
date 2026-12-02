"""The add-on's Cycles LO bake of CCD_L on a copy of the E2 cockpit, the reference of the FSS OptiX LO prototype
(journal 20261202.optix-lo-baker.md, Session 1's steps 1 and 3).

    copy G:\\e-jets-e2\\assets\\visual\\cockpit\\COCKPIT.blend to tests/_work/lo_optix/COCKPIT.blend (a file copy)
    cpucap.exe 50 blender.exe -b --factory-startup tests/_work/lo_optix/COCKPIT.blend
        --python tests/lo_optix/lo_optix_cycles.py -- mode=prepare
    cpucap.exe 50 blender.exe -b --factory-startup tests/_work/lo_optix/COCKPIT.blend
        --python tests/lo_optix/lo_optix_cycles.py -- mode=bake run=seedA seed=0

prepare: the copy's textures read from the E2 texture folder (read only); its Bake settings the comparison's: LO only
(GI, the AO, the curvature and the channels off), Bounce Surfaces Grey 0.9, 32 bounces, 1024 samples, LO Density 1/2,
GPU; the copy's bake folder gets an index.json of CCD_L's AO entry alone (from the E2 cockpit's index, read only), so
its LO master has the size of the maintainer's bakes (1/2 of the AO master's density, 2076 x 2120). Saved over the
copy.
Phase 2 (Session 3): work=p2 uses tests/_work/lo_optix/p2/ (its own copy, bake folder and runs) in place of
tests/_work/lo_optix/; bake's bounce=SURFACE|GREY and gi=1 set the copy's Bounce Surfaces and GI for that run (in the
open file, not saved), e.g. mode=bake work=p2 run=colourA seed=0 bounce=SURFACE gi=1.
bake: the operators' bake of CCD_L (the hidden second Blender) with the seed offset `seed`, the denoise off
(FSS_LO_BAKE_NO_DENOISE), the raw light kept (FSS_LO_BAKE_KEEP_RAW) and each tile's values dumped
(FSS_LO_BAKE_DUMP) into tests/_work/lo_optix/<run>/dump; the bake log's lines and the index entry's LO record into
<run>/run.json, the job into <run>/job.json.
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

WORK = REPO_ROOT / 'tests' / '_work' / 'lo_optix'
COPY = WORK / 'COCKPIT.blend'
SOURCE_BAKE = Path(r'G:\e-jets-e2\assets\visual\cockpit\COCKPIT.bake')
TEXTURES = r'G:\e-jets-e2\assets\visual\texture'
TARGET = 'CCD_L'
SETTINGS = dict(lo_bounce='GREY', lo_grey=0.9, lo_bounces=32, lo_samples=1024, lo_density='2')


def args():
    a = dict(mode='bake', run='seedA', seed='0', work='', bounce='', gi='')
    for x in sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []:
        k, v = x.split('=', 1)
        a[k] = v
    return a


def log(msg):
    print(f'[lo_optix {time.strftime("%H:%M:%S")}] {msg}', flush=True)


def relink():
    done, missing = 0, []
    for im in bpy.data.images:
        if im.source != 'FILE' or im.packed_file or not im.filepath:
            continue
        if os.path.exists(bpy.path.abspath(im.filepath)):
            continue
        alt = os.path.join(TEXTURES, os.path.basename(im.filepath.replace('\\', '/')))
        if os.path.exists(alt):
            im.filepath = alt
            im.reload()
            done += 1
        else:
            missing.append(im.name)
    return done, missing


def prepare(t):
    scene = bpy.context.scene
    assert Path(bpy.data.filepath).resolve() == COPY.resolve(), bpy.data.filepath
    done, missing = relink()
    s = scene.fss_ao_bake
    s.bake_ao = s.curvature = s.bake_gi = False
    for g in t.core.CHANNEL_GROUPS:
        setattr(s, f'bake_{g}', False)
    s.bake_lo = True
    for k, v in SETTINGS.items():
        setattr(s, k, v)
    s.device, s.threads = 'GPU', 12
    folder = Path(t.store.bake_folder())
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    with open(SOURCE_BAKE / 'index.json', encoding='utf-8') as f:
        idx = json.load(f)
    key = next(k for k, e in idx['masters'].items() if e.get('object') == TARGET)
    entry = {k: v for k, v in idx['masters'][key].items() if k != 'lo'}
    with open(folder / 'index.json', 'w', encoding='utf-8') as f:
        json.dump(dict(schema=idx['schema'], settings=idx['settings'], masters={key: entry}), f, indent=1)
    bpy.ops.wm.save_as_mainfile(filepath=str(COPY))
    info = dict(textures_relinked=done, textures_missing=missing, key=key, ao_density=entry['density'],
                lo=t.store.lo_settings(scene), device=s.device)
    (WORK / 'prepare.json').write_text(json.dumps(info, indent=1), encoding='utf-8')
    log(f'prepared: {info}')


def bake(t, a):
    run = WORK / a['run']
    if run.exists():
        shutil.rmtree(run)
    dump = run / 'dump'
    dump.mkdir(parents=True)
    t.tb.refresh()
    s = bpy.context.scene.fss_ao_bake
    if a['bounce']:
        s.lo_bounce = a['bounce']
    if a['gi']:
        s.bake_gi = a['gi'] == '1'
    env = {'FSS_AO_BAKE_SEED_OFFSET': a['seed'], 'FSS_LO_BAKE_DUMP': str(dump), 'FSS_LO_BAKE_NO_DENOISE': '1',
           'FSS_LO_BAKE_KEEP_RAW': '1'}
    t0 = time.time()
    st = t.bake([TARGET], env=env)
    wall = time.time() - t0
    folder = Path(t.store.bake_folder())
    idx = t.store.read_index(str(folder), use_cache=False)['masters']
    key = t.store._state['by_object'][TARGET]
    e = idx[key]['lo']
    lines = (folder / 'bake.log').read_text(encoding='utf-8').splitlines()
    last = max(i for i, x in enumerate(lines) if 'AO bake of' in x)
    shutil.copy(folder / 'job.json', run / 'job.json')
    for p in folder.glob(f'{key}.lo*'):  # the LO layout and the raw and split images of this run
        shutil.copy(p, run / p.name)
    res = dict(seed=int(a['seed']), bounce=s.lo_bounce, gi=bool(s.bake_gi), grey=float(s.lo_grey), wall_s=round(wall, 1), state=st.get('state'), key=key, W=e['W'], H=e['H'],
               density=e['density'], times=e['times'], calls=e['calls'], tile=e['tile'], n_tiles=e['n_tiles'],
               log=lines[last:])
    (run / 'run.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    log(f"run {a['run']}: {wall:.1f} s; {e['W']} x {e['H']}, {e['times']}")


def main():
    global WORK, COPY
    a = args()
    if a['work']:
        WORK = WORK / a['work']
        COPY = WORK / 'COCKPIT.blend'
    import test_lo_gi_bake as t  # the deployed add-ons purged, this repository's enabled
    if a['mode'] == 'prepare':
        prepare(t)
    elif a['mode'] == 'bake':
        assert Path(bpy.data.filepath).resolve() == COPY.resolve(), bpy.data.filepath
        bake(t, a)
    else:
        raise SystemExit(f"unknown mode {a['mode']}")


main()
