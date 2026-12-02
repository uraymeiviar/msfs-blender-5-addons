"""The add-on's Cycles LO bake of CCD_L run in this Blender (not the hidden second one), optionally with what the FSS
OptiX LO prototype leaves out made the same in Cycles (journal 20261202.optix-lo-baker.md, Session 2): a diagnostic
of where the prototype and Cycles differ, not the add-on's behaviour.

    cpucap.exe 50 blender.exe -b --factory-startup tests/_work/lo_optix/COCKPIT.blend
        --python tests/lo_optix/lo_optix_variant.py -- run=opaqueA seed=0 opaque=1 [bounces=32] [grey=0.9]

The runner is loaded as lo_optix_input.py loads it, with the job of tests/_work/lo_optix/seedA (the copy's bake
folder, CCD_L's LO item); its LO code bakes the item (lo_item, to the end) with the denoise off and each tile's values
dumped into tests/_work/lo_optix/<run>/dump, as lo_optix_cycles.py's runs. opaque=1: every LO surface whose
Principled BSDF's Alpha is linked (a texture) is made opaque (alpha 1) (ao_bake_lo._lo_shader given
no alpha socket), as the prototype reads it; a decal's back stays transparent. bounces and grey: the job's LO settings
changed for this run. The bake folder's LO master and index entry are overwritten (the copy's, not the artist's).
Phase 2 (Session 3's step 3): lighttree=0 turns Cycles' light tree off in the LO scene (scene.cycles.use_light_tree);
work=p2 and job=<run> take another work folder and run's job.
Speed phase (Session 5's step 6): nodecals=1 leaves the decals out of the LO scene (lo_optix_input.leave_out_decals),
e.g. work=p3 run=vcolourN seed=0 job=colourA opaque=0 nodecals=1 (the job's own Bounce Surfaces and GI).
"""

import json
import os
import shutil
import sys
import time
from pathlib import Path

import bpy  # noqa: F401  (the runner needs it)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
WORK = HERE.parents[1] / 'tests' / '_work' / 'lo_optix'


def args():
    a = dict(run='opaqueA', seed='0', opaque='1', bounces='', grey='', lighttree='', work='', job='seedA', nodecals='0')
    for x in sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []:
        k, v = x.split('=', 1)
        a[k] = v
    return a


def main():
    global WORK
    a = args()
    if a['work']:
        WORK = WORK / a['work']
    run = WORK / a['run']
    if run.exists():
        shutil.rmtree(run)
    dump = run / 'dump'
    dump.mkdir(parents=True)
    os.environ['FSS_AO_BAKE_SEED_OFFSET'] = a['seed']
    os.environ['FSS_LO_BAKE_DUMP'] = str(dump)
    os.environ['FSS_LO_BAKE_NO_DENOISE'] = '1'
    import lo_optix_input as li  # noqa: E402  (its main() runs only as a script)
    R = li.load_runner(WORK / a['job'] / 'job.json')
    decals_left_out = li.leave_out_decals(R) if a['nodecals'] == '1' else 0
    if a['bounces']:
        R.SET['lo']['bounces'] = int(a['bounces'])
    if a['grey']:
        R.SET['lo']['grey'] = float(a['grey'])
    lo = R.lo_module()
    patched = [0]
    if a['opaque'] == '1':
        shader = lo._lo_shader

        def opaque(nt, colour, colour_value, alpha, alpha_value, grey, decal):
            if alpha is not None:
                patched[0] += 1
                alpha_value = 1.0  # as the prototype writes a textured alpha
            return shader(nt, colour, colour_value, None, alpha_value, grey, decal)
        lo._lo_shader = opaque
    tree = [None]
    if a['lighttree'] in ('0', '1'):
        build = lo.lo_scene

        def lo_scene():
            S = build()
            S['scene'].cycles.use_light_tree = a['lighttree'] == '1'
            tree[0] = bool(S['scene'].cycles.use_light_tree)
            return S
        lo.lo_scene = lo_scene
    item = next(it for it in R.ITEMS if it.get('layer') == 'LO')
    t0 = time.time()
    gen = lo.lo_item(item)
    try:
        while True:
            next(gen)
    except StopIteration as stop:
        res = stop.value
    wall = time.time() - t0
    idx = json.loads(Path(R.FOLDER, 'index.json').read_text(encoding='utf-8'))['masters']
    e = idx[item['key']]['lo']
    out = dict(seed=int(a['seed']), opaque=a['opaque'] == '1', light_tree=tree[0], surfaces_made_opaque=patched[0], decals_left_out=decals_left_out, settings=R.SET['lo'],
               wall_s=round(wall, 1), key=item['key'], W=e['W'], H=e['H'], times=e['times'], calls=e['calls'],
               tile=e['tile'], n_tiles=e['n_tiles'], result=res)
    (run / 'run.json').write_text(json.dumps(out, indent=1, default=str), encoding='utf-8')
    print(f"[lo_optix_variant] {a['run']}: {json.dumps(out, default=str)}", flush=True)


main()
