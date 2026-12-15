"""Bake panel journal (20261209.bake-panel-redesign.md), hand-off C, finish line 3: with Baker Cycles the curvature goes
through the Glider baker (decision 54), on its GPU when it has one (decision 55); without the exe the add-on's Python
curvature, and the job says why. In tests/_work/curvature_baker_job/, the AO suite's scene, every master baked anew
with Cycles and the curvature (5 mm):

  - baker: the log names the curvature's baker and its device, every index entry's curvature says FSS OptiX and GPU,
    the job's status (the report) counts them, and the console's report has the line;
  - no exe: the shipped aobaker.exe renamed away for the run (its SHA-256 checked when put back): every curvature by
    the add-on, the log, the index entries and the report say why; the AO files are byte for byte the first run's,
    the curvature masters within one 8-bit step of the baker's;
  - cpu: FSS_AO_BAKER_CURVATURE_CPU set for the baker: the curvature on its CPU, byte for byte the add-on's.

    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b
        --factory-startup --python tests\\test_curvature_baker_job.py -- [--out r.json]
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_ao_bake as tb  # noqa: E402  (the deployed add-ons purged, this repository's enabled)
from test_ao_bake import bpy, core, store  # noqa: E402
from test_ao_baker_static import check, RESULTS  # noqa: E402

native = sys.modules['fss_blender_tools.ao_bake_native']
WORK = tb.REPO_ROOT / 'tests' / '_work' / 'curvature_baker_job'
STEP_8BIT = 257  # one 8-bit step in 16 bits: decision 55
AO_SUFFIXES = ('.ao.jxl', '.ao.raw.jxl', '.ao.map', '.ao.npz')


def args_after_dashes():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out')
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    return ap.parse_args(argv)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def bake(label, env=None):
    """Every master baked anew (the bake folder emptied) with env set for the second Blender; returns (status, log,
    console, index masters, {stem: curvature image}) and keeps a copy of the folder."""
    folder = Path(store.bake_folder())
    if folder.exists():
        shutil.rmtree(folder)
    saved = {k: os.environ.get(k) for k in (env or {})}
    os.environ.update(env or {})
    try:
        tb.refresh()
        console = io.StringIO()
        with contextlib.redirect_stdout(console):
            res = bpy.ops.fss.ao_bake_start(scope='STALE', hidden=True, wait=True)
        assert res == {'FINISHED'}, res
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    status = store.read_status(str(folder)) or {}
    log = (folder / 'bake.log').read_text(encoding='utf-8')
    with open(folder / 'index.json', encoding='utf-8') as f:
        masters = json.load(f)['masters']
    curv = {stem: core.load_master(str(folder), stem, kind='curv')['image'] for stem in masters
            if (masters[stem].get('curvature'))}
    dst = WORK / f'bake_{label}'
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(folder, dst)
    return status, log, console.getvalue(), masters, curv


def ao_files(label):
    out = {}
    for p in sorted((WORK / f'bake_{label}').iterdir()):
        if p.name.endswith(AO_SUFFIXES):
            out[p.name] = sha256(p)
    return out


def main():
    args = args_after_dashes()
    tb.WORK = WORK
    tb.BLEND = WORK / 'suite.blend'
    tb.FOLDER = WORK / 'suite.bake'
    tb.OUT = WORK / 'suite_ao'
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    os.environ.pop('FSS_AO_BAKER_EXE', None)
    os.environ.pop('FSS_AO_BAKER_CURVATURE_CPU', None)
    tb.build_scene()
    s = bpy.context.scene.fss_ao_bake
    s.baker = 'CYCLES'
    s.curvature, s.curv_width = True, 0.005
    s.denoise = False
    exe = Path(native.EXE)
    assert exe.is_file(), exe

    # the baker, on its GPU
    st, log, console, masters, curv_gpu = bake('gpu')
    recs = {k: e['curvature'] for k, e in masters.items() if e.get('curvature')}
    line = [x for x in log.splitlines() if 'curvature by ' in x]
    item_lines = [x for x in log.splitlines() if ': curvature (' in x]
    report = [x for x in console.splitlines() if 'curvature by' in x]
    ok = (len(recs) > 0 and all(r['baker'] == native.NAME and r['device'] == 'GPU' and not r.get('why')
                                for r in recs.values())
          and st.get('curvature_by') == {f'{native.NAME} GPU': len(recs)} and not st.get('curvature_why')
          and any(native.NAME in x for x in line) and all(f'by {native.NAME} GPU' in x for x in item_lines)
          and len(item_lines) == len(recs) and any(f'{native.NAME} GPU' in x for x in report)
          # a Skip-AO-Bake object (K) has a curvature and no AO, so no AO baker (hand-off 8)
          and all(e['baker']['name'] == 'Cycles' for e in masters.values() if e.get('baker'))
          and [e['object'] for e in masters.values() if not e.get('baker')] == ['K'])
    check('curvature-by-baker-gpu', ok, masters=len(masters), curvatures=len(recs), log=line[:2],
          item_line=item_lines[:1], report=report[:1], status=st.get('curvature_by'),
          devices=sorted({(r['baker'], r['device']) for r in recs.values()}))

    # the baker on its CPU (the switch for a test): byte for byte the add-on's, below
    st_c, log_c, _console_c, masters_c, curv_cpu = bake('cpu', env={'FSS_AO_BAKER_CURVATURE_CPU': '1'})
    recs_c = {k: e['curvature'] for k, e in masters_c.items() if e.get('curvature')}
    check('curvature-by-baker-cpu', len(recs_c) == len(recs) and all(
        r['baker'] == native.NAME and r['device'] == 'CPU' for r in recs_c.values()),
        status=st_c.get('curvature_by'))

    # no exe: the add-on's curvature, and why
    moved = exe.with_name(exe.name + '.moved-by-test')
    before = sha256(exe)
    exe.rename(moved)
    try:
        st_p, log_p, console_p, masters_p, curv_py = bake('python')
    finally:
        moved.rename(exe)
    after = sha256(exe)
    check('exe-put-back', before == after, sha256=after[:16])
    recs_p = {k: e['curvature'] for k, e in masters_p.items() if e.get('curvature')}
    why = st_p.get('curvature_why') or ''
    line_p = [x for x in log_p.splitlines() if 'curvature by ' in x]
    item_p = [x for x in log_p.splitlines() if ': curvature (' in x]
    report_p = [x for x in console_p.splitlines() if 'curvature by' in x]
    ok = (len(recs_p) == len(recs) and all(r['baker'] == 'add-on' and r['device'] == 'CPU' and r.get('why') == why
                                           for r in recs_p.values())
          and 'is missing' in why and st_p.get('curvature_by') == {'the add-on': len(recs_p)}
          and any('curvature by the add-on' in x and 'is missing' in x for x in line_p)
          and all('by add-on CPU (' in x for x in item_p) and any("the add-on's because" in x for x in report_p))
    check('curvature-without-exe', ok, why=why, log=line_p[:1], item_line=item_p[:1], report=report_p[:1],
          status=st_p.get('curvature_by'))

    # the files: the AO unchanged by where the curvature runs; the curvature within decision 55's step
    a, b, c = ao_files('gpu'), ao_files('cpu'), ao_files('python')
    check('ao-files-same', a == b == c and len(a) > 0, files=len(a),
          differing=sorted(k for k in a if a.get(k) != c.get(k) or a.get(k) != b.get(k))[:4])
    worst = dict(gpu_python=0, cpu_python=0)
    diff_px = dict(gpu_python=0, cpu_python=0)
    for stem, img in curv_py.items():
        for key, other in (('gpu_python', curv_gpu), ('cpu_python', curv_cpu)):
            d = np.abs(other[stem].astype(np.int64) - img.astype(np.int64))
            worst[key] = max(worst[key], int(d.max(initial=0)))
            diff_px[key] += int((d > 0).sum())
    check('curvature-files', worst['cpu_python'] == 0 and worst['gpu_python'] <= STEP_8BIT
          and set(curv_py) == set(curv_gpu) == set(curv_cpu), masters=len(curv_py), max_difference_16bit=worst,
          differing_pixels=diff_px)

    failed = [r['name'] for r in RESULTS if not r['ok']]
    print(f'{len(RESULTS) - len(failed)} passed, {len(failed)} failed' + (f': {failed}' if failed else ''), flush=True)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump(RESULTS, f, indent=1, default=str)


main()
