"""The AO Baker's curvature in C++ (OptiX baker journal 20261114.optix-baker.md; Glider plan
PLAN-20261114.optix-ao-baker.md, step (d), finish line 1): the curvature master's rows from the baker
(CurvatureLoad, CurvatureRows) against the add-on's own curvature_context and curvature_at, run as write_curvature
runs them (the same loop over the .ao.map's codes in bands of 256 rows), for every master of the AO suite's scene and,
with --cockpit, the 10 masters of the 1024-sample log on the cockpit copy. Reported per master: the pixels computed,
the count and size of any differing pixel, and the times. The map codes come from the master composed with the
add-on's bake_paged (baked through the baker at 1 sample: the codes do not depend on the AO).

Each master is checked twice (bake panel journal, hand-off C):
  - curvature-<master>: the baker's CPU rows (AoCurvature, asked for with the CPU flag) equal the Python rows byte
    for byte, with the same sharp edges;
  - curvature-gpu-<master>: the baker's GPU rows (decision 55) within one 8-bit step (257 in 16 bits) of the CPU rows
    at every pixel, the rows reported as run on the GPU; the largest and mean difference reported.

With --folder and --names, the masters are those of a bake folder (the runner's own layout and .ao.map), the mesh as
the runner's curvature-only path builds it from the open file (the copy the folder belongs to).

    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b --factory-startup
        --python tests\\test_ao_baker_curvature.py -- --exe F:\\glider\\out\\bin\\x64\\Release\\aobaker.exe [--out r.json]
    (the same with tests\\_work\\ao_baker_cycles\\COCKPIT.blend before --python, and --cockpit, for the cockpit; with
    a copy's .blend before --python, and --folder <its .bake> --names A,B, for masters of a bake folder)
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_ao_baker_scenes as ts  # noqa: E402  (imports test_ao_bake: the deployed add-ons purged)
from test_ao_baker_scenes import tb, core, store  # noqa: E402
import ao_baker_client as client  # noqa: E402
import ao_baker_master as bm  # noqa: E402
from test_ao_baker_static import Baker, check, RESULTS  # noqa: E402

BAND = 256  # write_curvature's rows per band
STEP_8BIT = 257  # one 8-bit step in 16 bits (65535 / 255): decision 55's tolerance of the GPU against the CPU


def args_after_dashes():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exe', required=True)
    ap.add_argument('--cockpit', action='store_true')
    ap.add_argument('--folder', help='a bake folder of the open file: its masters')
    ap.add_argument('--names', help='with --folder: the masters by name, comma separated')
    ap.add_argument('--out')
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    return ap.parse_args(argv)


def map_codes(ch, sc, label):
    """The master's .ao.map codes (rows from the top), composed from a bake at 1 sample."""
    views = [dict(v, samples=1) for v in sc['views']]
    b = bm.bake_master(core, ch, f'codes-{label}-{os.getpid()}', sc['pos'], sc['tris'], sc['cnm'], sc['m'], sc['dist'], 1,
                       2048, occluders=sc['occluders'], views=views, falloff=sc['falloff'], combine=sc['combine'],
                       keep_tiles=False, keep_rows=True)
    return b.codes


def python_rows(cc, m, pos, tris, codes):
    """write_curvature's loop (ao_bake_core.py) over the codes, without the file: uint16 rows from the top."""
    H, W = codes.shape
    muv = m['muv']
    P = pos[tris]
    out_all = np.empty((H, W), np.uint16)
    for top in range(0, H, BAND):
        block = codes[top:top + BAND]
        n = block.shape[0]
        out = np.full((n, W), core.CURV_FLAT, np.uint16)
        filled, face = core.code_filled(block), core.code_face(block)
        rr, xx = np.nonzero(filled & (face >= 0))
        if len(rr):
            f = face[rr, xx]
            py = (H - 1 - (top + rr)) + 0.5
            a, b, c = muv[f, 0], muv[f, 1], muv[f, 2]
            v1, v2 = b - a, c - a
            vx, vy = xx + 0.5 - a[:, 0], py - a[:, 1]
            den = v1[:, 0] * v2[:, 1] - v1[:, 1] * v2[:, 0]
            den = np.where(np.abs(den) > 1e-12, den, 1e-12)
            l1 = (vx * v2[:, 1] - vy * v2[:, 0]) / den
            l2 = (v1[:, 0] * vy - v1[:, 1] * vx) / den
            bary = np.stack([1 - l1 - l2, l1, l2], 1)
            P3 = np.einsum('nk,nkd->nd', bary, P[f])
            out[rr, xx] = np.rint((0.5 + 0.5 * core.curvature_at(cc, f, bary, P3)) * 65535.0).astype(np.uint16)
        out_all[top:top + n] = out
    return out_all


def native_rows(ch, pos, tris, cnm, muv, codes, width, label, cpu):
    """The baker's rows of the same codes, on its CPU (cpu) or its GPU; (rows, ready, seconds of the rows, devices)."""
    H, W = codes.shape
    name = f'curv-{label}-{"cpu" if cpu else "gpu"}-{os.getpid()}'
    block, nbytes = client.curvature_block(name + '.geo', pos, tris, cnm, muv, W, H, width)
    try:
        ready = ch.load_curvature(1, name + '.geo', nbytes)
    finally:
        block.close()
    rows_max = min(BAND, H)
    io_block = client.make_block(name + '.rows', rows_max * W * 6)
    out = np.empty((H, W), np.uint16)
    seconds = 0.0
    devices = set()
    try:
        codes_view = np.frombuffer(io_block, np.int32, rows_max * W, 0)
        out_view = np.frombuffer(io_block, np.uint16, rows_max * W, rows_max * W * 4)
        for top in range(0, H, BAND):
            n = min(BAND, H - top)
            codes_view[:n * W] = np.ascontiguousarray(codes[top:top + n], dtype=np.int32).ravel()
            got = ch.curvature_rows(1, top, n, name + '.rows', 0, rows_max * W * 4, cpu=cpu)
            seconds += got['seconds']
            devices.add(got['device'])
            out[top:top + n] = out_view[:n * W].reshape(n, W)
        del codes_view, out_view
    finally:
        io_block.close()
        ch.release_curvature(1)
    return out, ready, seconds, sorted(devices)


def compare(ch, job, item, label):
    sc = ts.item_scene(job, item)
    width = float(job['settings'].get('curv_width') or core.CURV_WIDTH)
    codes = map_codes(ch, sc, label)
    return compare_rows(ch, label, sc['pos'], sc['tris'], sc['cnm'], sc['m'], codes, width)


def compare_rows(ch, label, pos, tris, cnm, m, codes, width):
    """Python, the baker's CPU and the baker's GPU on the same codes; returns the three times (s, wall)."""
    t = time.perf_counter()
    cc = core.curvature_context(pos, tris, cnm, width)
    t_ctx = time.perf_counter() - t
    t = time.perf_counter()
    ref = python_rows(cc, m, pos, tris, codes)
    t_rows = time.perf_counter() - t
    t = time.perf_counter()
    cpu, ready, t_cpu_rows, dev_cpu = native_rows(ch, pos, tris, cnm, m['muv'], codes, width, label, cpu=True)
    t_cpu = time.perf_counter() - t
    t = time.perf_counter()
    gpu, ready_g, t_gpu_rows, dev_gpu = native_rows(ch, pos, tris, cnm, m['muv'], codes, width, label, cpu=False)
    t_gpu = time.perf_counter() - t
    computed = core.code_filled(codes) & (core.code_face(codes) >= 0)
    diff = np.abs(cpu.astype(np.int64) - ref.astype(np.int64))
    nd = int((diff > 0).sum())
    size = f'{codes.shape[1]}x{codes.shape[0]}'
    check(f'curvature-{label}', nd == 0 and ready['edges'] == cc['edges'] and dev_cpu == ['CPU'], master=size,
          pixels=int(computed.sum()), edges_python=int(cc['edges']), edges_native=ready['edges'],
          candidates_python=int(len(cc['cand'])), candidates_native=ready['candidates'], differing=nd,
          max_difference_16bit=int(diff.max()) if diff.size else 0, device=dev_cpu, python_context_s=round(t_ctx, 2),
          python_rows_s=round(t_rows, 2), native_load_s=round(ready['seconds'], 3),
          native_rows_s=round(t_cpu_rows, 2), native_wall_s=round(t_cpu, 2),
          speedup=round((t_ctx + t_rows) / max(t_cpu, 1e-9), 1))
    dg = np.abs(gpu.astype(np.int64) - cpu.astype(np.int64))
    on = dg[computed] if computed.any() else np.zeros(1, np.int64)
    check(f'curvature-gpu-{label}', int(dg.max(initial=0)) <= STEP_8BIT and ready_g['edges'] == ready['edges']
          and dev_gpu == ['GPU'], master=size, pixels=int(computed.sum()), edges_cpu=ready['edges'],
          edges_gpu=ready_g['edges'], device=dev_gpu, differing=int((dg > 0).sum()),
          max_difference_16bit=int(dg.max(initial=0)), max_difference_8bit_steps=round(int(dg.max(initial=0)) / STEP_8BIT, 4),
          mean_difference_16bit=float(on.mean()), python_s=round(t_ctx + t_rows, 2), cpu_wall_s=round(t_cpu, 2),
          cpu_rows_s=round(t_cpu_rows, 2), gpu_wall_s=round(t_gpu, 2), gpu_rows_s=round(t_gpu_rows, 2),
          load_s=round(ready_g['seconds'], 3))
    return t_ctx + t_rows, t_cpu, t_gpu


def suite(ch):
    tb.WORK = ts.WORK
    tb.BLEND = ts.WORK / 'suite.blend'
    tb.FOLDER = ts.WORK / 'suite.bake'
    tb.OUT = ts.WORK / 'suite_ao'
    tb.build_scene()
    job = ts.job_items()
    for item in job['items']:
        compare(ch, job, item, 'suite-' + item['name'])


def one_frame():
    """Bake panel decision 56: every object of the copy in one frame (the codes' bake renders each pose)."""
    bpy.context.scene.fss_ao_bake.poses = 1
    for o in bpy.data.objects:
        ob = getattr(o, 'fss_ao_bake', None)
        if ob is not None and int(getattr(ob, 'poses', 0) or 0) != 1:
            ob.poses = 1


def cockpit(ch):
    folder = store.bake_folder()
    assert Path(folder).resolve().is_relative_to(ts.COCKPIT_WORK.resolve()), folder
    one_frame()
    tb.refresh()
    st = store._state
    names = {it['name']: stem for stem, it in st['items'].items()}
    stems = [names[n] for n in ts.LOG_MASTERS if n in names]
    path = store.make_job(bpy.context, stems)
    with open(path, encoding='utf-8') as f:
        job = json.load(f)
    tp = tc = tg = 0.0
    for item in job['items']:
        a, b, c = compare(ch, job, item, 'cockpit-' + item['name'])
        tp += a
        tc += b
        tg += c
    check('curvature-cockpit-total', True, masters=len(job['items']), python_s=round(tp, 1), native_s=round(tc, 1),
          gpu_s=round(tg, 1))


def folder_masters(ch, folder, names):
    """--folder: the named masters of a bake folder of the open file, each built as the runner's curvature-only path
    builds it (ao_bake_runner.update_item): the master's muv and tri_src, the mesh at the master's frame moved as
    the AO bake moved it, the codes of its .ao.map."""
    folder = Path(folder)
    assert folder.resolve().is_relative_to((tb.REPO_ROOT / 'tests' / '_work').resolve()), folder  # a copy's only
    with open(folder / 'index.json', encoding='utf-8') as f:
        index = json.load(f)
    by_name = {e['name']: e for e in index['masters'].values()}
    width = float((index.get('settings') or {}).get('curv_width') or core.CURV_WIDTH)
    tp = tc = tg = 0.0
    for name in names:
        e = by_name[name]
        if e.get('frame') is not None:
            bpy.context.scene.frame_set(int(e['frame']))
        obj = bpy.data.objects[e['object']]
        ev = core.evaluated_triangles(obj, bpy.context.evaluated_depsgraph_get(), [e['uv']])
        _img, mp, npz = core.master_paths(str(folder), e['key'])
        with np.load(npz) as z:
            muv, tri_src = z['muv'], z['tri_src']
        pos_w, _ = core.to_world(ev)
        used = np.unique(ev['tris'][tri_src])
        shift = (pos_w[used].min(axis=0) + pos_w[used].max(axis=0)) / 2
        pos, cn = core.to_world(ev, shift)
        tris, cnm = ev['tris'][tri_src], cn[tri_src]
        W, H, gen = core.map_rows(mp, BAND)
        codes = np.concatenate([np.asarray(b, dtype=np.int32) for b in gen], axis=0)
        assert codes.shape == (H, W), (codes.shape, W, H)
        a, b, c = compare_rows(ch, 'folder-' + name, pos, tris, cnm, dict(muv=muv), codes, width)
        tp += a
        tc += b
        tg += c
    check('curvature-folder-total', True, masters=len(names), python_s=round(tp, 1), cpu_s=round(tc, 1),
          gpu_s=round(tg, 1))


def main():
    args = args_after_dashes()
    baker = Baker(args.exe, 'curv')
    try:
        if args.folder:
            folder_masters(baker.ch, args.folder, [n for n in (args.names or '').split(',') if n])
        elif args.cockpit:
            cockpit(baker.ch)
        else:
            suite(baker.ch)
    finally:
        baker.close()
    failed = [r['name'] for r in RESULTS if not r['ok']]
    print(f'{len(RESULTS) - len(failed)} passed, {len(failed)} failed' + (f': {failed}' if failed else ''), flush=True)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump(RESULTS, f, indent=1, default=str)


main()
