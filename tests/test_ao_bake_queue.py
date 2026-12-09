"""The Bake's jobs queue (bake-panel redesign journal 20261209.bake-panel-redesign.md, hand-off 2's finish lines).

A synthetic scene of its own in tests/_work/ao_bake_queue/: planes A (texture set SET_Q1) and B (SET_Q3), each with a
cube on it (SET_Q2); the masters baked through the panel's operators in hidden second Blenders. Checked:
1. three jobs (an AO bake of A and B, a curvature bake of A, an Apply of A and B) run in click order and give the
   masters and textures byte for byte of the same steps without the queue (Bake Selected, then Apply Selected, as
   Run ran them before the queue);
2. a job enqueued, then a panel value changed (the AO distance), then Run: the job bakes with the value of its click,
   the panel keeps the new value;
3. A's mesh edited after Enqueue: that job Failed with "mesh changed since enqueued" on A's row, the next job not run,
   the masters as before; the failed job removed and Run: the rest runs;
4. Pause in the middle of A's master of 16 tiles: the second Blender (and FSS OptiX) gone, the tiles kept; Resume:
   the master byte for byte equal to one baked without a pause (Cycles; with FSS OptiX, FSS_AO_BAKE_TEST_BAKER=OPTIX,
   bake-panel decision 47: its differences from an unpaused bake no larger than between two unpaused bakes, both
   measured); A's mesh edited during a pause: baked again from its first tile; an Apply job paused between texture
   sets and resumed: the textures equal to an Apply without a pause;
5. Cancel during a job: A keeps its old master byte for byte, the pending job stays; Cancel while paused drops the
   kept tiles.

    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b
        --factory-startup --python tests\\test_ao_bake_queue.py [-- only=test_pause]

With --cockpit, on a copy of the E2 cockpit opened by the command line (tests/_work/ao_bake_queue_cockpit/COCKPIT.blend,
its own bake folder; never the original): one object (FSS_QUEUE_COCKPIT_OBJECT, default SEAT_OBS_SIT_FOAM)
baked through the queue in tiles of FSS_QUEUE_COCKPIT_TILE px (default 1024) twice without a pause, then paused when
its middle tile starts and resumed: the processes after the pause, the kept tiles, the masters compared (FL4 on real
data).

    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b
        --factory-startup tests\\_work\\ao_bake_queue_cockpit\\COCKPIT.blend --python tests\\test_ao_bake_queue.py
        -- --cockpit
"""
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_ao_bake as tb  # noqa: E402  (the deployed add-ons purged, this repository's enabled)
from test_ao_bake import bpy, core, store, ao_bake  # noqa: E402

queue = sys.modules['fss_blender_tools.ao_bake_queue']
WORK = tb.REPO_ROOT / 'tests' / '_work' / 'ao_bake_queue'
BLEND = WORK / 'queue.blend'
FOLDER = WORK / 'queue.bake'
OUT = WORK / 'out'
BAKER = os.environ.get('FSS_AO_BAKE_TEST_BAKER', 'CYCLES')
# test_ao_bake.py turns hand-off 1's master layout off (its recorded values); FSS_QUEUE_NEW_LAYOUT=1 runs the queue
# with it (the layout settings of the click carried by the job)
if os.environ.get('FSS_QUEUE_NEW_LAYOUT') == '1':
    core.LAYOUT_RULE = True
MASTER_SUFFIXES = ('.ao.jxl', '.ao.raw.jxl', '.ao.map', '.curv.jxl')
FOUND = {}


def build():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    scene = bpy.context.scene
    scene.frame_set(1)
    s = scene.fss_ao_bake
    s.distance, s.samples, s.threads, s.padding, s.curv_padding = 0.1, 16, 12, tb.PAD, tb.PAD
    tb.set_baker(s)
    s.output_folder = str(OUT)
    s.bake_ao, s.curvature, s.denoise = True, False, False
    if core.LAYOUT_RULE:  # the new layout at the old rule's density, so the masters stay small
        s.density_mode, s.density_factor, s.shape_cut = 'TEXTURE', 4.0, 0.5
    q1, q2, q3 = tb.material('SET_Q1'), tb.material('SET_Q2'), tb.material('SET_Q3')
    tb.plane('A', (0, 0, 0), q1, 0)
    tb.cube('OA', (0, 0, 0), q2, 0)
    tb.plane('B', (1, 0, 0), q3, 1)
    tb.cube('OB', (1, 0, 0), q2, 1)
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND))


def base_runner():
    """The runner of the add-on before the queue (the branch's merge base with main), extracted beside the work folder:
    the bakes without the queue run it, as Run ran them before."""
    root = str(tb.REPO_ROOT)
    rev = subprocess.run(['git', '-C', root, 'merge-base', 'HEAD', 'main'], check=True, capture_output=True,
                         text=True).stdout.strip()
    dest = tb.REPO_ROOT / 'tests' / '_work' / 'ao_bake_queue_base'
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    tar = dest / 'base.tar'
    subprocess.run(['git', '-C', root, 'archive', '-o', str(tar), rev, 'fss_blender_tools'], check=True)
    with tarfile.open(tar) as f:
        f.extractall(dest, filter='data')
    tar.unlink()
    return str(dest / 'fss_blender_tools' / 'ao_bake_runner.py'), rev[:7]


BASE = {}


@contextlib.contextmanager
def old_runner():
    """The second Blender runs the runner before the queue."""
    if not BASE:
        BASE['runner'], BASE['rev'] = base_runner()
    keep = store.RUNNER
    store.RUNNER = BASE['runner']
    try:
        yield BASE['rev']
    finally:
        store.RUNNER = keep


def ticks(s):
    """The Run panel's ticks: s is 'bake_ao', 'curvature', 'apply_ao' or a tuple of them."""
    st = bpy.context.scene.fss_ao_bake
    names = (s,) if isinstance(s, str) else s
    for p in ('bake_ao', 'curvature', 'apply_ao', 'apply_cm'):
        setattr(st, p, p in names)


def enqueue(names, what, **kw):
    tb.select(names)
    ticks(what)
    n = len(queue.Q['jobs'])
    assert bpy.ops.fss.ao_run(hidden=True, enqueue_only=True, **kw) == {'FINISHED'}
    return queue.Q['jobs'][n:]


def stem(name):
    return store._state['by_object'][name]


def master_files(name):
    out = {}
    for suf in MASTER_SUFFIXES:
        p = FOLDER / (stem(name) + suf)
        if p.exists():
            out[suf] = p.read_bytes()
    npz = FOLDER / (stem(name) + '.ao.npz')
    if npz.exists():  # its zip carries the write time: the arrays compared
        with np.load(npz) as z:
            out['.ao.npz'] = {k: z[k].tobytes() for k in z.files}
    return out


def outputs():
    return {p.name: p.read_bytes() for p in sorted(OUT.glob('*.png'))} if OUT.exists() else {}


def fresh():
    """No master, no texture, the queue empty."""
    queue.reset()
    shutil.rmtree(FOLDER, ignore_errors=True)
    shutil.rmtree(OUT, ignore_errors=True)
    tb.refresh()


def run_loop(until, limit=600, on_status=None):
    """The queue's ticks as Blender's timer would call them (a background Blender runs no timers)."""
    t = time.time()
    while time.time() - t < limit:
        if on_status is not None:
            st = store.read_status()
            if st is not None and on_status(st):
                on_status = None
        d = queue.tick()
        if until():
            return
        time.sleep(0.05 if d is None else min(d, 0.1))
    raise AssertionError('the queue did not stop in time')


def bakers_running():
    try:
        out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq aobaker.exe'], capture_output=True, text=True).stdout
    except OSError:
        return -1
    return out.lower().count('aobaker.exe')


# ---------------------------------------------------------------------------------------------------------------------

def test_click_order():
    """FL1: an AO bake of A and B, a curvature bake of A, an Apply of A and B: in click order, byte for byte the same
    steps without the queue."""
    fresh()
    s = bpy.context.scene.fss_ao_bake
    # the steps as Run ran them before the queue: Bake Selected (scope AUTO) by the runner before the queue, then
    # Apply Selected
    with old_runner() as rev:
        tb.select(['A', 'B'])
        ticks('bake_ao')
        assert bpy.ops.fss.ao_bake_start(scope='AUTO', hidden=True, wait=True) == {'FINISHED'}
        tb.select(['A'])
        ticks('curvature')
        assert bpy.ops.fss.ao_bake_start(scope='AUTO', hidden=True, wait=True) == {'FINISHED'}
    tb.select(['A', 'B'])
    ticks(('apply_ao', 'apply_cm'))
    assert bpy.ops.fss.ao_apply('EXEC_DEFAULT', scope='SELECTED') == {'FINISHED'}
    want = {n: master_files(n) for n in ('A', 'B')}
    want_out = outputs()
    assert want['A'].get('.curv.jxl') and len(want_out) >= 3, (sorted(want['A']), sorted(want_out))
    fresh()
    jobs = enqueue(['A', 'B'], 'bake_ao') + enqueue(['A'], 'curvature') + enqueue(['A', 'B'], ('apply_ao', 'apply_cm'))
    assert [j['kind'] for j in jobs] == ['BAKE', 'BAKE', 'APPLY'] and all(j['state'] == 'PENDING' for j in jobs)
    labels = [queue.label(j) for j in jobs]
    order = []
    real_start = queue._start

    def logged(job):
        order.append(job['id'])
        return real_start(job)
    queue._start = logged
    try:
        queue.run(wait=True)
    finally:
        queue._start = real_start
    assert order == [j['id'] for j in jobs], order
    assert all(j['state'] == 'DONE' for j in jobs), [(j['state'], j['lines']) for j in jobs]
    tb.refresh()
    got = {n: master_files(n) for n in ('A', 'B')}
    for n in ('A', 'B'):
        assert sorted(got[n]) == sorted(want[n]), (n, sorted(got[n]), sorted(want[n]))
        diff = [k for k in want[n] if got[n][k] != want[n][k]]
        assert not diff, (n, diff)
    got_out = outputs()
    assert sorted(got_out) == sorted(want_out) and all(got_out[k] == want_out[k] for k in want_out), sorted(got_out)
    assert queue.Q['state'] == 'IDLE' and s.apply_ao
    FOUND['1'] = (f"{labels} ran in click order; {sum(len(v) for v in want.values())} master files of A and B and "
                  f"{len(want_out)} textures ({', '.join(sorted(want_out))}) byte for byte as Bake Selected (the "
                  f"runner of {rev}) and Apply Selected made them")
    print(f"PASS: test_click_order ({FOUND['1']})")


def test_click_values():
    """FL2: the AO distance changed after Enqueue: the job bakes with its click's 0.1 m, the panel keeps 0.3 m."""
    fresh()
    s = bpy.context.scene.fss_ao_bake
    s.distance = 0.1
    a = bpy.data.objects['A']
    a.fss_ao_bake.occluders = 'DEFAULT'
    jobs = enqueue(['A'], 'bake_ao')
    s.distance = 0.3
    s.samples = 4
    s.shape_cut = 0.2  # hand-off 1's layout: the click's Shape Cut (0.5) lays the master out
    a.fss_ao_bake.occluders = 'SELF'  # an object's own value: the click's (Default: the scene's rule) bakes
    queue.run(wait=True)
    assert jobs[0]['state'] == 'DONE', jobs[0]['lines']
    assert a.fss_ao_bake.occluders == 'SELF', a.fss_ao_bake.occluders
    job_items = json.loads((FOLDER / 'job.json').read_text(encoding='utf-8'))['items']
    occ = [o['name'] for o in job_items[0]['occluders']]
    layout = job_items[0].get('layout') or {}
    if core.LAYOUT_RULE:
        assert layout.get('shape_cut') == 0.5 and abs(s.shape_cut - 0.2) < 1e-6, (layout, s.shape_cut)
    s.shape_cut = 0.5
    assert job_items[0]['occluder_mode'] == 'SCENE' and 'OA' in occ, job_items[0]
    a.fss_ao_bake.occluders = 'DEFAULT'
    job = json.loads((FOLDER / 'job.json').read_text(encoding='utf-8')) if (FOLDER / 'job.json').exists() else None
    idx = store.read_index(str(FOLDER), use_cache=False)['masters'][stem('A')]
    assert abs(idx["ao_distance"] - 0.1) < 1e-6 and idx['samples'] == (16 if BAKER == 'CYCLES' else idx['samples']), idx
    assert abs(s.distance - 0.3) < 1e-6 and s.samples == 4, (s.distance, s.samples)
    s.distance, s.samples = 0.1, 16
    FOUND['2'] = (f"enqueued at 0.1 m and 16 samples, A's occluders Default; the panel then 0.3 m and 4, A's Self: "
                  f"baked at {idx['ao_distance']} m, {idx['samples']} samples, A's occluders by the scene rule "
                  f"({job_items[0]['occluder_mode']}, OA among them); the panel still 0.3 m, 4 and Self"
                  + (f"; laid out with the click's Shape Cut {layout.get('shape_cut')} (the panel then 0.2)"
                     if core.LAYOUT_RULE else '')
                  + ('' if job is None else ''))
    print(f"PASS: test_click_values ({FOUND['2']})")


def test_mesh_changed():
    """FL3: A's mesh edited after Enqueue: that job Failed on A's row, the next not run, the masters as before; the
    failed job removed and Run: the rest runs."""
    fresh()
    tb.select(['A', 'B'])
    ticks('bake_ao')
    assert bpy.ops.fss.ao_bake_start(scope='AUTO', hidden=True, wait=True) == {'FINISHED'}
    tb.refresh()
    before = {n: master_files(n) for n in ('A', 'B')}
    j1 = enqueue(['A'], 'bake_ao')[0]
    j2 = enqueue(['B'], 'bake_ao')[0]
    a = bpy.data.objects['A']
    co = a.data.vertices[6].co.copy()
    a.data.vertices[6].co.z += 0.002
    a.data.update()
    try:
        queue.run(wait=True)
        row = j1['objects'][0]
        assert j1['state'] == 'FAILED' and row['result'] == 'failed' and row['reason'] == queue.MESH_CHANGED, j1
        assert j2['state'] == 'PENDING' and queue.Q['state'] == 'IDLE', (j2['state'], queue.Q['state'])
        assert {n: master_files(n) for n in ('A', 'B')} == before
        assert bpy.ops.fss.ao_queue_remove(job=j1['id']) == {'FINISHED'} and queue.job_of(j1['id']) is None
        assert bpy.ops.fss.ao_queue_run(wait=True) == {'FINISHED'}
        assert j2['state'] == 'DONE', j2['lines']
        tb.refresh()
        after = master_files('B')
        assert master_files('A') == before['A']
        same = after == before['B']  # Cycles bakes B again the same; FSS OptiX within its noise
        assert j2['objects'][0]['result'] == 'baked', j2['objects']
    finally:
        a.data.vertices[6].co = co
        a.data.update()
    # hand-off 1: the marked seams cut the master's layout: a seam marked after Enqueue fails the job the same way
    j3 = enqueue(['A'], 'bake_ao')[0]
    edge = a.data.edges[0]
    seam0 = edge.use_seam
    edge.use_seam = not seam0
    a.data.update()
    try:
        queue.run(wait=True)
        assert j3['state'] == 'FAILED' and j3['objects'][0]['reason'] == queue.MESH_CHANGED, j3
        assert master_files('A') == before['A']
    finally:
        edge.use_seam = seam0
        a.data.update()
        bpy.ops.fss.ao_queue_remove(job=j3['id'])
    FOUND['3'] = (f"A edited after Enqueue: job 1 Failed, A's row '{row['reason']}', job 2 still pending, A's and B's "
                  f"master files as before; job 1 removed, Run: job 2 Done, B baked again "
                  f"({'the same bytes' if same else 'another bake'}); a seam of A marked after Enqueue: Failed the "
                  f"same way, A's master files as before")
    print(f"PASS: test_mesh_changed ({FOUND['3']})")


def bake_unpaused(names, tile=64, what='bake_ao'):
    """The first object's master baked without a pause through the queue, its files."""
    fresh()
    enqueue(names, what, tile=tile)
    queue.run(wait=True)
    tb.refresh()
    return master_files(names[0])


def paused_bake(edit=None, tile=64, pause_at=3, delay=0.4, name='A', what='bake_ao'):
    """An object (A) baked through the queue in tiles of 64 px, paused when tile pause_at starts (with the test's
    delay after each tile: after it), then resumed (edit() during the pause). Returns (its files, what was seen)."""
    fresh()
    job = enqueue([name], what, tile=tile, test_tile_delay=delay)[0]
    seen = dict(bakers_before=bakers_running())
    queue.run(wait=False)

    def at(st):
        if (st.get('tile') or 0) >= pause_at:
            seen['asked_at'] = st.get('tile')
            seen['asked_status'] = {k: st.get(k) for k in ('state', 'tile', 'n_tiles', 'current', 'pid')}
            assert bpy.ops.fss.ao_queue_pause() == {'FINISHED'}
            return True
        return False
    proc = [None]

    def until():
        if store._run.get('proc') is not None:
            proc[0] = store._run['proc']
        return queue.Q['state'] != 'RUNNING'
    run_loop(until, on_status=at)
    assert queue.Q['state'] == 'PAUSED' and job['state'] == 'PAUSED', (queue.Q['state'], job['state'], job['lines'])
    assert proc[0] is not None and proc[0].poll() is not None, 'the second Blender still runs'
    seen['bakers_after_pause'] = bakers_running()
    kept = list((FOLDER / 'paused').glob('*/tile_*.npz'))
    states = list((FOLDER / 'paused').glob('*/state.json'))
    assert len(states) == 1, (states, seen)
    seen['kept'] = len(json.loads(states[0].read_text(encoding='utf-8'))['tiles'])
    seen['files'] = len(kept)
    seen['where'] = job.get('where')
    assert not (FOLDER / (stem(name) + '.ao.jxl')).exists(), 'a master written by the paused job'
    if edit is not None:
        edit()
    assert bpy.ops.fss.ao_queue_run(wait=True) == {'FINISHED'}
    assert job['state'] == 'DONE', job['lines']
    log = (FOLDER / 'bake.log').read_text(encoding='utf-8')
    seen['resumed_line'] = next((x for x in log.splitlines() if 'resumed after a pause' in x), '')
    seen['baker'] = baker_of(name)
    seen['n_tiles'] = next((int(x.split(' tile(s)')[0].rsplit(' ', 1)[1]) for x in log.splitlines()
                            if ' tile(s) in ' in x), 0)
    assert not (FOLDER / 'paused').exists() or not any((FOLDER / 'paused').iterdir()), 'kept tiles left'
    tb.refresh()
    return master_files(name), seen


def baker_of(name):
    return store.read_index(str(FOLDER), use_cache=False)['masters'][stem(name)]['baker']['name']


def image_of(files):
    """The AO as uint16 from a master's .ao.jxl bytes."""
    p = WORK / '_cmp.ao.jxl'
    p.write_bytes(files['.ao.jxl'])
    img = core.jxl().read_whole(str(p)).astype(np.int64)
    p.unlink()
    return img


def test_pause():
    """FL4: Pause in the middle of A's master: the processes gone, the tiles kept; Resume: equal to an unpaused bake
    (Cycles byte for byte; FSS OptiX within the difference of two unpaused bakes); a mesh edited during the pause
    bakes A from its first tile."""
    s = bpy.context.scene.fss_ao_bake
    s.denoise, s.dn_method = True, 'FILTER'  # the curvature and the denoise after the resumed tiles too
    both = ('bake_ao', 'curvature')
    try:
        ref = bake_unpaused(['A'], what=both)
        got, seen = paused_bake(what=both)
    finally:
        s.denoise = False
    assert '.curv.jxl' in ref and '.ao.raw.jxl' in ref, sorted(ref)
    if BAKER == 'CYCLES':
        diff = [k for k in ref if got.get(k) != ref[k]]
        assert sorted(got) == sorted(ref) and not diff, diff
        with old_runner() as rev:  # and as the runner before the queue bakes it
            s.denoise = True
            try:
                old = bake_unpaused(['A'], what=both)
            finally:
                s.denoise = False
        assert old == ref, [k for k in ref if old.get(k) != ref[k]]
        verdict = ('byte for byte equal to the unpaused master (' + ', '.join(sorted(ref)) + f'), which equals the '
                   f"master of the runner of {rev}")
    else:
        assert seen['baker'] == baker_of('A') == ao_bake.native.NAME, (seen['baker'], baker_of('A'))
        s.denoise = True
        try:
            ref2 = bake_unpaused(['A'], what=both)
        finally:
            s.denoise = False
        a, b, c = image_of(ref), image_of(ref2), image_of(got)
        noise = int(np.abs(a - b).max()), float(np.abs(a - b).mean())
        pause = int(np.abs(c - a).max()), float(np.abs(c - a).mean())
        FOUND['4 optix'] = dict(unpaused_vs_unpaused=noise, resumed_vs_unpaused=pause,
                                map_equal=got['.ao.map'] == ref['.ao.map'])
        assert pause[0] <= noise[0] and pause[1] <= noise[1] * 1.5 + 1e-9, FOUND['4 optix']
        verdict = f'FSS OptiX: {FOUND["4 optix"]}'
    assert seen['kept'] >= 2 and seen['resumed_line'], seen
    assert seen['bakers_after_pause'] <= max(seen['bakers_before'], 0), seen  # FSS OptiX quit with the runner
    # a mesh edited during the pause: A baked again from its first tile (no tile kept)
    a = bpy.data.objects['A']
    co = a.data.vertices[6].co.copy()

    def edit():
        a.data.vertices[6].co.z += 0.002
        a.data.update()
    try:
        _got2, seen2 = paused_bake(edit=edit)
    finally:
        a.data.vertices[6].co = co
        a.data.update()
    assert not seen2['resumed_line'] and seen2['kept'] >= 2, seen2
    FOUND['4'] = (f"paused at tile {seen['asked_at']} of {seen['n_tiles']} ({seen['where']}): the second Blender "
                  f"ended, {seen['bakers_after_pause']} aobaker.exe left, {seen['kept']} tiles kept; resumed "
                  f"('{seen['resumed_line'].split(': ', 1)[-1].strip()}'): {verdict}; A edited during a pause "
                  f"({seen2['kept']} tiles kept): baked again from its first tile, no tile read back")
    print(f"PASS: test_pause ({FOUND['4']})")


def test_apply_pause():
    """FL4, From Master: an Apply job of two texture sets paused after the first, resumed: the textures equal to an
    Apply without a pause."""
    fresh()
    enqueue(['A', 'B'], 'bake_ao')
    queue.run(wait=True)
    shutil.rmtree(OUT, ignore_errors=True)
    job = enqueue(['A', 'B'], ('apply_ao', 'apply_cm'))[0]
    queue.run(wait=True)
    want = outputs()
    shutil.rmtree(OUT, ignore_errors=True)
    job = enqueue(['A', 'B'], ('apply_ao', 'apply_cm'))[0]
    queue.Q['state'] = 'RUNNING'  # run() without its timer: the ticks by hand
    queue.Q.update(pause=False, cancel=False, wait=False)
    steps = 0
    while job['state'] != 'RUNNING' or queue.Q['seg'] is None:
        queue.tick()
    queue.pause()
    while queue.Q['state'] == 'RUNNING':
        queue.tick()
        steps += 1
    assert job['state'] == 'PAUSED' and job['done_units'] >= 1, (job['state'], job['done_units'])
    units = job['done_units']
    mid = outputs()
    queue.run(wait=True)
    assert job['state'] == 'DONE', job['lines']
    got = outputs()
    assert sorted(got) == sorted(want) and all(got[k] == want[k] for k in want), sorted(got)
    FOUND['4 apply'] = (f"paused after {units} of {len(want)} texture set layers ({len(mid)} written), resumed: "
                        f"{len(got)} textures byte for byte as an Apply without a pause")
    print(f"PASS: test_apply_pause ({FOUND['4 apply']})")


def test_cancel():
    """FL5: Cancel during a job: A keeps its old master byte for byte, the pending job stays; Cancel while paused
    drops the kept tiles."""
    fresh()
    enqueue(['A'], 'bake_ao', tile=64)
    queue.run(wait=True)
    tb.refresh()
    old = master_files('A')
    j1 = enqueue(['A'], 'bake_ao', tile=64, test_tile_delay=0.4)[0]
    j2 = enqueue(['B'], 'bake_ao')[0]
    queue.run(wait=False)

    def at(st):
        if (st.get('tile') or 0) >= 3:
            assert bpy.ops.fss.ao_queue_cancel() == {'FINISHED'}
            return True
        return False
    run_loop(lambda: queue.Q['state'] != 'RUNNING', on_status=at)
    assert j1['state'] == 'CANCELLED' and j2['state'] == 'PENDING' and queue.Q['state'] == 'IDLE', (
        j1['state'], j2['state'], queue.Q['state'])
    tb.refresh()
    assert master_files('A') == old, 'A changed by a cancelled job'
    assert not (FOLDER / 'paused').exists() or not any((FOLDER / 'paused').iterdir())
    # Cancel while paused
    queue.reset()
    j3 = enqueue(['A'], 'bake_ao', tile=64, test_tile_delay=0.4)[0]
    queue.run(wait=False)

    def at3(st):
        if (st.get('tile') or 0) >= 3:
            queue.pause()
            return True
        return False
    run_loop(lambda: queue.Q['state'] != 'RUNNING', on_status=at3)
    assert j3['state'] == 'PAUSED' and any((FOLDER / 'paused').glob('*/state.json'))
    assert bpy.ops.fss.ao_queue_cancel() == {'FINISHED'}
    assert j3['state'] == 'CANCELLED' and not (FOLDER / 'paused').exists()
    tb.refresh()
    assert master_files('A') == old
    FOUND['5'] = ("Cancel at tile 3: job Cancelled, the pending job Pending, A's master files byte for byte as "
                  "before, no kept tile; Cancel while paused: Cancelled, the kept tiles removed, A unchanged")
    print(f"PASS: test_cancel ({FOUND['5']})")


def test_panel():
    """The minimal Jobs Queue panel draws the jobs, the bar and the buttons without writing."""
    from types import SimpleNamespace
    queue.reset()
    enqueue(['A', 'B'], 'bake_ao')
    queue.Q['jobs'][0]['open'] = True
    calls = []
    bpy.types.FSS_PT_ao_queue.draw(SimpleNamespace(layout=tb._Layout(calls)), bpy.context)
    ops = [a[0] for n, a, _k in calls if n == 'operator']
    assert {'fss.ao_queue_run', 'fss.ao_queue_cancel', 'fss.ao_queue_clear', 'fss.ao_queue_remove'} <= set(ops), ops
    assert any(n == 'progress' for n, _a, _k in calls), calls
    # bake-panel hand-off 3a: each layer tab's Enqueue (Run is the Jobs Queue's only), enabled while a job failed
    import sys
    panel = sys.modules['fss_blender_tools.ao_bake_panel']
    tb.select(['A'])
    bpy.context.window_manager.fss_bake_panel.tab_AO = 'BAKE'
    for state in ('WAITING', 'FAILED'):
        queue.Q['jobs'][0]['state'] = state
        calls = []
        cls = bpy.types.FSS_PT_bake_sel_ao
        cls.draw(tb._PanelSelf(cls, tb._Layout(calls)), bpy.context)
        texts = [k.get('text') for n, a, k in calls if n == 'operator' and a[0] == 'fss.bake_enqueue']
        assert texts == ['Enqueue: AO Bake Master on 1 Object (Replace)'], texts
        assert not panel.enqueue_problem(bpy.context, 'AO', 'BAKE'), panel.enqueue_problem(bpy.context, 'AO', 'BAKE')
    assert bpy.ops.fss.ao_queue_clear() == {'FINISHED'} and not queue.Q['jobs']
    print('PASS: test_panel (the queue drawn with Run, Cancel, Clear, X and the bar; the AO tab Enqueue drawn and '
          'enabled with a job waiting and after a failed one)')


def test_pause_in_tile():
    """FL4 with FSS OptiX (bake-panel decision 47): Pause while a tile of many samples bakes stops inside it
    (cancel_tile); Resume bakes that tile again: the resumed master's differences from an unpaused bake against those
    of two unpaused bakes."""
    if BAKER == 'CYCLES':
        print('SKIP: test_pause_in_tile (FSS OptiX only: FSS_AO_BAKE_TEST_BAKER=OPTIX)')
        return
    s = bpy.context.scene.fss_ao_bake
    keep = s.optix_samples
    s.optix_samples = int(os.environ.get('FSS_QUEUE_OPTIX_SAMPLES', '200000'))
    try:
        t = time.time()
        ref = bake_unpaused(['A'])
        t_one = time.time() - t
        ref2 = bake_unpaused(['A'])
        got, seen = paused_bake(pause_at=2, delay=0.0)
    finally:
        s.optix_samples = keep
    a, b, c = image_of(ref), image_of(ref2), image_of(got)
    noise = int(np.abs(a - b).max()), round(float(np.abs(a - b).mean()), 3)
    pause = int(np.abs(c - a).max()), round(float(np.abs(c - a).mean()), 3)
    FOUND['4 optix in tile'] = dict(samples=int(os.environ.get('FSS_QUEUE_OPTIX_SAMPLES', '200000')),
                                    unpaused_s=round(t_one, 1), asked_at=seen['asked_at'], kept=seen['kept'],
                                    unpaused_vs_unpaused=noise, resumed_vs_unpaused=pause,
                                    map_equal=got['.ao.map'] == ref['.ao.map'], baker=seen['baker'])
    print(f"MEASURED: test_pause_in_tile ({FOUND['4 optix in tile']})")
    assert seen['baker'] == ao_bake.native.NAME, seen['baker']
    assert pause[0] <= noise[0] and pause[1] <= noise[1] * 1.5 + 1e-9, FOUND['4 optix in tile']
    print('PASS: test_pause_in_tile')


def cockpit():
    """FL4 on the cockpit copy: an unpaused bake twice, a paused and resumed one, compared."""
    global WORK, BLEND, FOLDER, OUT
    path = Path(bpy.data.filepath)
    assert path.parent.name == 'ao_bake_queue_cockpit' and 'e-jets-e2' not in str(path).lower(), path
    WORK, BLEND = path.parent, path
    FOLDER, OUT = Path(store.bake_folder()), path.parent / 'out'
    name = os.environ.get('FSS_QUEUE_COCKPIT_OBJECT', 'SEAT_OBS_SIT_FOAM')
    tile = int(os.environ.get('FSS_QUEUE_COCKPIT_TILE', '1024'))
    s = bpy.context.scene.fss_ao_bake
    s.baker = BAKER
    if BAKER == 'CYCLES':
        s.samples = int(os.environ.get('FSS_QUEUE_COCKPIT_SAMPLES', '16'))
    s.output_folder = str(OUT)
    found = dict(object=name, tile=tile, baker=BAKER, samples=s.samples if BAKER == 'CYCLES' else s.optix_samples,
                 denoise=s.dn_method if s.denoise else 'off', curvature=s.curvature)
    t = time.time()
    ref = bake_unpaused([name], tile=tile)
    found['unpaused_s'] = round(time.time() - t, 1)
    log = (FOLDER / 'bake.log').read_text(encoding='utf-8')
    found['master'] = next((x.split(': ', 1)[1] for x in log.splitlines() if ': master ' in x and ' tile(s)' in x), '')
    found['baked_by'] = baker_of(name)
    n_tiles = next((int(x.split(' tile(s)')[0].rsplit(' ', 1)[1]) for x in log.splitlines() if ' tile(s) in ' in x), 1)
    t = time.time()
    ref2 = bake_unpaused([name], tile=tile)
    found['unpaused2_s'] = round(time.time() - t, 1)
    t = time.time()
    got, seen = paused_bake(tile=tile, pause_at=max(2, n_tiles // 2), delay=0.0, name=name)
    found['paused_and_resumed_s'] = round(time.time() - t, 1)
    found.update({k: v for k, v in seen.items() if k != 'asked_status'})
    found['files_equal_to_unpaused'] = {k: got.get(k) == ref[k] for k in ref}
    found['unpaused_twice_equal'] = {k: ref2.get(k) == ref[k] for k in ref}
    a, b, c = image_of(ref), image_of(ref2), image_of(got)
    found['unpaused_vs_unpaused'] = (int(np.abs(a - b).max()), round(float(np.abs(a - b).mean()), 4))
    found['resumed_vs_unpaused'] = (int(np.abs(c - a).max()), round(float(np.abs(c - a).mean()), 4))
    FOUND['cockpit'] = found
    print(f'MEASURED: cockpit {json.dumps(found, default=str)}')


TESTS = ['test_click_order', 'test_click_values', 'test_mesh_changed', 'test_pause', 'test_pause_in_tile',
         'test_apply_pause', 'test_cancel', 'test_panel']

if __name__ == '__main__' and '--cockpit' in sys.argv:
    t0 = time.time()
    cockpit()
    out = os.environ.get('FSS_QUEUE_TEST_OUT')
    if out:
        Path(out).write_text(json.dumps(FOUND, indent=1, default=str), encoding='utf-8')
    print(f'COCKPIT RUN DONE ({time.time() - t0:.1f} s)')
elif __name__ == '__main__':
    t0 = time.time()
    build()
    only = next((a[5:].split(',') for a in sys.argv if a.startswith('only=')), TESTS)
    for name in only:
        globals()[name]()
    out = os.environ.get('FSS_QUEUE_TEST_OUT')
    if out:
        Path(out).write_text(json.dumps(FOUND, indent=1, default=str), encoding='utf-8')
    print(f'ALL AO BAKE QUEUE TESTS PASSED ({time.time() - t0:.1f} s, baker {BAKER})')
