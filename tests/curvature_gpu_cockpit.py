"""Bake panel journal (20261209.bake-panel-redesign.md), hand-off C, finish line 1's cockpit masters: on a copy of the
E2 cockpit in tests/_work/ (never the original), the AO of 5 objects that have a master in the maintainer's
COCKPIT.bake (read only), each baked in one frame (decision 56: every object's Frames set to 1 in the copy) by
FSS OptiX at a few samples, with the curvature on, through the add-on's own bake (Start, hidden, waited for). The
masters it leaves in the copy's bake folder are then compared by tests/test_ao_baker_curvature.py --folder (Python,
the baker's CPU and its GPU on the same .ao.map codes). Reported: each master's size, the job's state, the log's
curvature lines and each index entry's curvature record.

    copy G:\\e-jets-e2\\assets\\visual\\cockpit\\COCKPIT.blend to tests\\_work\\curv_gpu\\COCKPIT.blend, then
    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b --factory-startup
        tests\\_work\\curv_gpu\\COCKPIT.blend --python tests\\curvature_gpu_cockpit.py -- [--exe aobaker.exe] [--out r.json]
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import bpy

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_ao_bake as tb  # noqa: E402  (purges the deployed add-ons, imports this repository's)
from fss_blender_tools import ao_bake_core as core, ao_bake_store as store  # noqa: E402

# test_ao_bake sets the legacy layout at import; the cockpit is laid out by the add-on's own rule
core.LAYOUT_RULE = True
core.MASTER_PACKER = True

WORK = tb.REPO_ROOT / 'tests' / '_work'
REAL_INDEX = Path(r'G:\e-jets-e2\assets\visual\cockpit\COCKPIT.bake\index.json')  # read only
# Session 15's picks: masters of the maintainer's COCKPIT.bake, under 50 Mpx each in the add-on's own layout
NAMES = ('@MERGE_LEVER_THROTTLE_LEFT_ARM', 'COCKPIT_REAR_WINDOW_HOLE_R_FRAME', 'FOOT_WARMER_SLIDER_R',
         'PTT_CABLE_COPILOT', 'YOKE_COLUMN_PILOT')
MAX_MPX = 50.0


def args_after_dashes():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exe', help='the baker the bake starts (FSS_AO_BAKER_EXE), else the add-on\'s')
    ap.add_argument('--samples', type=int, default=64)
    ap.add_argument('--out')
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    return ap.parse_args(argv)


def main():
    args = args_after_dashes()
    blend = Path(bpy.data.filepath).resolve()
    assert blend.is_relative_to(WORK.resolve()), blend  # a copy only
    folder = Path(store.bake_folder())
    assert folder.resolve().is_relative_to(WORK.resolve()), folder
    if args.exe:
        os.environ['FSS_AO_BAKER_EXE'] = args.exe
    with open(REAL_INDEX, encoding='utf-8') as f:
        real = {e['name']: e for e in json.load(f)['masters'].values()}
    assert all(n in real for n in NAMES), [n for n in NAMES if n not in real]
    scene = bpy.context.scene
    s = scene.fss_ao_bake
    s.poses = 1  # decision 56: one frame
    n_set = 0
    for o in bpy.data.objects:
        ob = getattr(o, 'fss_ao_bake', None)
        if ob is not None and int(getattr(ob, 'poses', 0) or 0) != 1:
            ob.poses = 1
            n_set += 1
    s.bake_ao = True  # the AO and the curvature only: no material channel, LO or GI
    for g in core.CHANNEL_GROUPS:
        setattr(s, f'bake_{g}', False)
    for g in core.LO_GROUPS:
        if hasattr(s, f'bake_{g}'):
            setattr(s, f'bake_{g}', False)
    s.baker = 'OPTIX'
    s.optix_samples = args.samples
    s.curvature = True
    s.denoise = False
    tb.refresh()
    st = store._state
    objs = [real[n]['object'] for n in NAMES]
    stems = [st['by_object'][o] for o in objs]
    for stem in stems:
        assert not st['items'][stem].get('poses'), (stem, st['items'][stem].get('poses'))
    tb.select(objs)
    t = time.time()
    res = bpy.ops.fss.ao_bake_start(scope='SELECTED', hidden=True, wait=True)
    wall = time.time() - t
    status = store.read_status(str(folder)) or {}
    log = (folder / 'bake.log').read_text(encoding='utf-8') if (folder / 'bake.log').exists() else ''
    with open(folder / 'index.json', encoding='utf-8') as f:
        entries = json.load(f)['masters']
    out = dict(result=sorted(res), wall_s=round(wall, 1), state=status.get('state'), objects_set_to_one_frame=n_set,
               curvature_by=status.get('curvature_by'), curvature_why=status.get('curvature_why'),
               log=[x for x in log.splitlines() if 'curvature' in x], masters={})
    ok = res == {'FINISHED'} and status.get('state') == 'done'
    for n, stem in zip(NAMES, stems):
        e = entries.get(stem) or {}
        mpx = e.get('W', 0) * e.get('H', 0) / 1e6
        ok = ok and bool(e) and mpx < MAX_MPX and e.get('poses') in (None, []) and bool(e.get('curvature'))
        out['masters'][n] = dict(key=stem, W=e.get('W'), H=e.get('H'), mpx=round(mpx, 2), poses=e.get('poses'),
                                 curvature=e.get('curvature'))
    print(('PASS ' if ok else 'FAIL ') + 'cockpit-bake: ' + json.dumps(out, indent=1), flush=True)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump(dict(ok=ok, **out), f, indent=1)


main()
