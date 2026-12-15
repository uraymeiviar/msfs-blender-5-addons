"""FSS OptiX in the bake (OptiX baker journal 20261114.optix-baker.md, Session 9's finish lines): bakes through the
panel's operator and the runner, in a hidden second Blender. FSS OptiX is the reference (bake panel journal decision
82): nothing here is compared with Cycles, and a PC without an NVIDIA card is not tested.

The AO suite's scene (default), in tests/_work/ao_bake_native_job/:
  - every master baked by FSS OptiX: the log, the status, the index entry, the curvature and the OIDN denoise name it;
    an object with the Skip-AO-Bake tag has its curvature alone; Apply into a separate file works on the result;
  - Cancel inside a tile: a master baked at so many samples that one tile takes a minute, cancelled two seconds into
    its first tile: the bake ends within seconds, the master is cancelled and its old files unchanged.
With --cockpit, on the copy of the E2 cockpit opened by the command line (tests/_work/ao_baker_cycles/COCKPIT.blend,
its own bake folder): the 10 masters of the log in one job, with curvature and the OIDN denoise, timed end to end;
Apply into separate files in the work folder on their texture sets.

    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b
        --factory-startup --python tests\\test_ao_bake_native_job.py -- [--out r.json]
    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b
        --factory-startup tests\\_work\\ao_baker_cycles\\COCKPIT.blend
        --python tests\\test_ao_bake_native_job.py -- --cockpit
"""
import argparse
import hashlib
import json
import re
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_ao_bake as tb  # noqa: E402  (the deployed add-ons purged, this repository's enabled)
from test_ao_bake import bpy, core, store  # noqa: E402
from test_ao_baker_static import check, RESULTS  # noqa: E402

native = sys.modules['fss_blender_tools.ao_bake_native']
WORK = tb.REPO_ROOT / 'tests' / '_work' / 'ao_bake_native_job'
COCKPIT_WORK = tb.REPO_ROOT / 'tests' / '_work' / 'ao_baker_cycles'
REAL_INDEX = Path(r'G:\e-jets-e2\assets\visual\cockpit\COCKPIT.bake\index.json')  # read only
LOG_MASTERS = ('MESH_SEAT_HEADREST_PILOT', 'MESH_SEAT_BACK_SHELL_PILOT', 'SEAT_OBS', 'SEAT_OBS_SIT_FOAM',
               'SEAT_CUSHION_GUSSET_PILOT', 'YOKE_BASE_PILOT', 'YOKE_BASE_COPILOT', 'SEAT_CUSHION_GUSSET_COPILOT',
               'MESH_SEAT_ARMREST_RT_PILOT.001', 'MESH_SEAT_ARMREST_LT_PILOT.001')
SUFFIXES = ('.ao.jxl', '.ao.png', '.ao.raw.jxl', '.ao.raw.png', '.ao.map', '.ao.npz', '.curv.jxl', '.curv.png')
CANCEL_SAMPLES = 4_000_000  # one tile of a suite master takes about a minute
CANCEL_AFTER_S = 2.0


def args_after_dashes():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cockpit', action='store_true')
    ap.add_argument('--out')
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    return ap.parse_args(argv)


def files_of(folder):
    """{stem: {suffix: sha256}} of every master in a bake folder."""
    out = {}
    for p in Path(folder).iterdir():
        for suf in SUFFIXES:
            if p.name.endswith(suf):
                out.setdefault(p.name[:-len(suf)], {})[suf] = hashlib.sha256(p.read_bytes()).hexdigest()
                break
    return out


def bake_all():
    """Every master of the suite's scene baked; returns (status, log, seconds)."""
    folder = Path(store.bake_folder())
    tb.refresh()
    t = time.time()
    res = bpy.ops.fss.ao_bake_start(scope='STALE', hidden=True, wait=True)
    assert res == {'FINISHED'}, res
    return (store.read_status(str(folder)) or {}, (folder / 'bake.log').read_text(encoding='utf-8'),
            time.time() - t)


def index_entries(folder):
    with open(Path(folder) / 'index.json', encoding='utf-8') as f:
        return json.load(f)['masters']


def settings(s, optix_samples=None):
    s.baker = 'OPTIX'
    s.optix_samples = optix_samples or s.samples
    s.curvature = True
    s.denoise = True
    s.dn_method = 'OIDN'
    s.dn_strength = 1.0


def suite():
    tb.WORK = WORK
    tb.BLEND = WORK / 'suite.blend'
    tb.FOLDER = WORK / 'suite.bake'
    tb.OUT = WORK / 'suite_ao'
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    tb.build_scene()
    s = bpy.context.scene.fss_ao_bake
    settings(s)
    st, log, seconds = bake_all()
    # a Flatten LO White record (light-occlusion journal decision 54) is a job item without rays and without a baker
    results = [r for r in st.get('results', []) if not r.get('flatten_only')]
    entries = index_entries(store.bake_folder())
    ao = {k: e for k, e in entries.items() if e.get('baker')}
    by = sorted({r.get('baker') for r in results if r['key'] in ao})
    ao_by = sorted({e['baker'].get('name') for e in ao.values()})
    curv_by = sorted({str((e.get('curvature') or {}).get('baker')) for e in entries.values()})
    dn_by = sorted({str((e.get('denoise') or {}).get('baker')) for e in ao.values()})
    named = sum(1 for x in log.splitlines() if re.search(r'\] \d+/\d+ .*: baked by FSS OptiX', x))  # a master's line
    ok = (st.get('state') == 'done' and len(ao) > 0 and len(results) == len(entries) and named == len(ao)
          and by == ao_by == curv_by == dn_by == [native.NAME] and f'baker {native.NAME}' in log)
    check('optix-bakes-all', ok, masters=len(entries), with_ao=len(ao), status_bakers=by, index_bakers=ao_by,
          log_lines=named, curvature_by=curv_by, denoise_by=dn_by, seconds=round(seconds, 1))
    # hand-off 8: the Skip-AO-Bake object has its curvature alone
    skipped = sorted(e['object'] for k, e in entries.items() if k not in ao)
    check('skip-ao-curvature-alone', skipped == ['K'], without_ao=skipped)
    rep = tb.apply_set('SET_A', file_name='native_set_a.png')
    out = Path(s.output_folder) / 'native_set_a.png'
    check('optix-apply', out.is_file() and not rep.get('error'), file=str(out),
          bytes=out.stat().st_size if out.is_file() else None)
    cancel_in_tile(s)


def cancel_in_tile(s):
    """Finish line 3: Cancel two seconds into a minute-long tile of FSS OptiX keeps the master as it was."""
    tb.refresh()
    stem = store._state['by_object']['A']
    folder = store.bake_folder()
    before = files_of(folder).get(stem)
    settings(s, CANCEL_SAMPLES)
    path = store.make_job(bpy.context, [stem], what={stem: (True, False, False)})
    proc = store.start_bake(path, hidden=True)
    t0 = time.time()
    tile_seen = None
    try:
        while proc.poll() is None and time.time() - t0 < 300:
            st = store.read_status(folder) or {}
            if st.get('tile', 0) >= 1 and st.get('n_tiles') and tile_seen is None:
                tile_seen = time.time()
            if tile_seen is not None and time.time() - tile_seen >= CANCEL_AFTER_S:
                break
            time.sleep(0.1)
        tc = time.time()
        store.cancel()
        proc.wait(timeout=120)
        stop_s = time.time() - tc
    finally:
        if proc.poll() is None:
            proc.kill()
        store.finish_run()
        settings(s)
    st = store.read_status(folder) or {}
    after = files_of(folder).get(stem)
    res = (st.get('results') or [{}])[0]
    log = (Path(folder) / 'bake.log').read_text(encoding='utf-8')
    check('optix-cancel-in-tile', tile_seen is not None and res.get('status') == 'cancelled' and before == after
          and bool(before), status=res.get('status'), reason=res.get('reason'), stop_s=round(stop_s, 2),
          files_unchanged=before == after, baker_log=[x for x in log.splitlines() if '] baker ' in x][-1:])


def cockpit():
    """Finish lines 1 and 4 on the cockpit copy: the 10 masters of the log, timed end to end."""
    folder = Path(store.bake_folder())
    assert folder.resolve().is_relative_to(COCKPIT_WORK.resolve()), folder  # only the copy's bake folder
    s = bpy.context.scene.fss_ao_bake
    settings(s, 4096)
    out_dir = WORK / 'cockpit_apply'
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    s.output_folder = str(out_dir)
    with open(REAL_INDEX, encoding='utf-8') as f:
        real = {e['name']: e for e in json.load(f)['masters'].values()}
    tb.refresh()
    names = [n for n in LOG_MASTERS if n in real]
    objs = [real[n]['object'] for n in names]
    tb.select(objs)
    t = time.time()
    res = bpy.ops.fss.ao_bake_start(scope='SELECTED', hidden=True, wait=True)
    wall = time.time() - t
    assert res == {'FINISHED'}, res
    status = store.read_status(str(folder)) or {}
    log = (folder / 'bake.log').read_text(encoding='utf-8')
    entries = index_entries(folder)
    results = status.get('results', [])
    baked = [r for r in results if r['status'] == 'baked']
    mine = {store._state['by_object'][o] for o in objs if o in store._state['by_object']}
    ent = {k: entries[k] for k in mine if k in entries}
    ok = (len(baked) == len(names) and all(r.get('baker') == native.NAME for r in baked)
          and all((e.get('baker') or {}).get('name') == native.NAME for e in ent.values())
          and all((e.get('curvature') or {}).get('baker') == native.NAME for e in ent.values())
          and all((e.get('denoise') or {}).get('baker') == native.NAME for e in ent.values()))
    ours = dict(wall_s=round(wall, 1), job_s=status.get('elapsed_s'),
                bake_s=round(sum(e['times']['bake_s'] for e in ent.values()), 1),
                compose_s=round(sum(e['times']['compose_s'] for e in ent.values()), 1),
                trace_s=round(sum(e['baker'].get('trace_s') or 0.0 for e in ent.values()), 1),
                denoise_s=round(sum((e.get('denoise') or {}).get('seconds') or 0.0 for e in ent.values()), 1),
                curvature_s=round(sum((e.get('curvature') or {}).get('seconds') or 0.0 for e in ent.values()), 1))
    check('cockpit-optix-job', ok, masters=len(baked), of=len(names), bakers=sorted({r.get('baker') for r in baked}),
          ours=ours,
          baker_line=[x for x in log.splitlines() if x.split('] ', 1)[-1].startswith('baker ')][:1],
          failed=[(r['name'], r.get('reason')) for r in results if r['status'] != 'baked'])
    # Apply on the texture sets of these masters, into separate files in the work folder
    sets = sorted({m for k in mine for m in store._state['items'][k]['sets']})
    reps = []
    for name in sets:
        rep = tb.apply_set(name, file_name=f'native_{core.safe_stem("set", name)}.png')
        reps.append((name, rep.get('error')))
    files = sorted(p.name for p in out_dir.iterdir())
    check('cockpit-apply', len(files) >= len(sets) and not any(e for _n, e in reps), sets=len(sets), files=len(files))


def main():
    args = args_after_dashes()
    have, why = native.available()
    check('native-available', have, why=why, version=native.version())
    if args.cockpit:
        cockpit()
    else:
        suite()
    failed = [r['name'] for r in RESULTS if not r['ok']]
    print(f'{len(RESULTS) - len(failed)} passed, {len(failed)} failed' + (f': {failed}' if failed else ''), flush=True)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump(RESULTS, f, indent=1, default=str)


if __name__ == '__main__':
    main()
