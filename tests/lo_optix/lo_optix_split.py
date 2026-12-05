"""FSS OptiX's bake does not depend on how its samples are split into launches (LoTileBaker.h, AoTileBaker.h in
F:\\glider): the same scene and seed baked with launches of a fixed number of samples (FSS_AO_BAKER_LAUNCH_SAMPLES,
read by the baker) give byte-identical results.

    blender.exe -b --factory-startup --python tests/lo_optix/lo_optix_split.py -- baker=optix [splits=1,7,0,100000]
        [samples=64] [repeat=1]

splits: the samples per launch of each bake; 0 the baker's own sizing (about 100 ms per launch), 100000 every sample of
a view in one launch. repeat: each split baked this many times. The scene: test_lo_gi_bake's decal scene (a grey floor
under a hemisphere Light Portal, a white ceiling over it, a red Decal on the floor) plus a half-transparent plane, a
two-copy shared mesh and a box; LO and GI (denoise off, the raw light kept) and the AO, all by FSS OptiX. Compared
byte for byte against the first bake: each view's tile values (FSS_LO_BAKE_DUMP, the baker's floats), every image
of the bake folder (the AO, the LO and GI masters, the raw light). Prints SPLIT TEST PASSED or the files that differ.
"""

import hashlib
import os
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(REPO_ROOT / 'tests'))
import test_lo_gi_bake as lg  # noqa: E402  (baker=optix from the command line)
from test_lo_gi_bake import bpy, store, tags  # noqa: E402

WORK = REPO_ROOT / 'tests' / '_work' / 'lo_split'
IMAGE_EXT = ('.png', '.jxl', '.exr', '.npz', '.npy', '.bin')


def args():
    a = dict(splits='1,7,0,100000', samples='64', repeat='1')
    for x in sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []:
        if '=' in x:
            k, v = x.split('=', 1)
            a[k] = v
    return a


def log(msg):
    print(f'[lo_optix_split {time.strftime("%H:%M:%S")}] {msg}', flush=True)


def build(samples):
    blend = lg.new_scene('split')
    s = bpy.context.scene.fss_ao_bake
    s.lo_samples = samples
    s.bake_ao = True
    s.samples = samples
    grey = lg.material('GREY_M', (0.2, 0.2, 0.2))
    white = lg.material('WHITE_M', (0.8, 0.8, 0.8))
    red = lg.material('RED_M', (0.2 / 0.2126, 0.0, 0.0))
    half = lg.material('HALF_M', (0.3, 0.6, 0.9))
    p = next(n for n in half.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    p.inputs['Alpha'].default_value = 0.5
    lg.plane('FLOOR', grey, size=1.0, n=8)
    lg.hemisphere()
    lg.plane('CEIL', white, size=0.7, location=(0, 0, 0.25))
    decal = lg.plane('DECAL', red, size=0.2, location=(0, 0, 0.001), n=2)
    tags.set_tags(decal, ['decal'])
    lg.plane('HALF', half, size=0.3, location=(0.25, 0.25, 0.12))
    a = lg.box('BOXA', white, half=0.06, inward=False, faces=('+z', '+x', '-x', '+y', '-y'), n=2,
               location=(-0.3, -0.3, 0.06))
    b = a.copy()  # a shared mesh: two copies (the LO's Average of the copies)
    b.name = 'BOXB'
    b.location = (-0.3, 0.3, 0.06)
    bpy.context.scene.collection.objects.link(b)
    lg.save(blend)
    return ['FLOOR', 'CEIL', 'HALF', 'BOXA']


def files_of(folder):
    out = {}
    for root, _dirs, files in os.walk(folder):
        for f in files:
            if f.lower().endswith(IMAGE_EXT):
                p = Path(root, f)
                out[str(p.relative_to(folder))] = hashlib.md5(p.read_bytes()).hexdigest()
    return out


def main():
    a = args()
    assert lg.BAKER == 'OPTIX', 'run with -- baker=optix'
    splits = [int(x) for x in a['splits'].split(',')]
    samples = int(a['samples'])
    repeat = int(a['repeat'])
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    names = build(samples)
    runs = []
    t0 = time.time()
    for split in splits:
        for r in range(repeat):
            run = f'n{split}_r{r}'
            dump = WORK / run / 'dump'
            env = dict(FSS_LO_BAKE_DUMP=str(dump), FSS_LO_BAKE_NO_DENOISE=1, FSS_LO_BAKE_KEEP_RAW=1)
            if split:
                env['FSS_AO_BAKER_LAUNCH_SAMPLES'] = split
            os.environ.pop('FSS_AO_BAKER_LAUNCH_SAMPLES', None)
            t = time.time()
            lg.bake(names, env=env)
            shutil.copytree(store.bake_folder(), WORK / run / 'bake')
            got = files_of(WORK / run)
            runs.append((run, got))
            log(f'{run}: {len(got)} files in {time.time() - t:.1f} s')
    base_run, base = runs[0]
    bad = []
    for run, got in runs[1:]:
        keys = sorted(set(base) | set(got))
        diff = [k for k in keys if base.get(k) != got.get(k)]
        log(f'{run} against {base_run}: {len(keys)} files, {len(diff)} differ')
        for k in [k for k in diff if k.startswith('dump')][:12]:
            with lg.np.load(WORK / base_run / k) as x, lg.np.load(WORK / run / k) as y:
                d = max(float(lg.np.abs(x[c] - y[c]).max()) for c in x.files)
                n = sum(int((x[c] != y[c]).sum()) for c in x.files)
            log(f'    {k}: {n} values differ, largest {d:.2e}')
        for k in [k for k in diff if not k.startswith('dump')][:8]:
            log(f'    {k}')
        if diff:
            bad.append((run, diff))
    dumps = sum(1 for k in base if k.startswith('dump'))
    assert dumps > 0, 'no dump files: FSS_LO_BAKE_DUMP not written'
    if bad:
        print(f'SPLIT TEST FAILED: {", ".join(r for r, _ in bad)} differ from {base_run} ({time.time() - t0:.1f} s)')
        sys.exit(1)
    print(f'SPLIT TEST PASSED: {len(runs)} bakes (splits {a["splits"]}, {repeat} each, {samples} samples), '
          f'{len(base)} files byte-identical ({dumps} view dumps) ({time.time() - t0:.1f} s)')


if __name__ == '__main__':
    try:
        main()
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        sys.exit(1)
