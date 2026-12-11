"""The C++ DLL (fss_ao_copy.dll) of Apply and of the bake (apply-native-copy and bake-post-native journals).

Plain Python with numpy (Blender's own Python, so the numpy is the one Apply runs with); no Blender needed but for
the PNG reads compared with Blender's. ao_bake_core.py and ao_bake_copy.py are loaded by their paths, as the bake's
second Blender loads the core. Decision 6 (apply-native-copy journal, Session 15) removed the Python code each part of
the DLL replaced; before that, the Python code's outputs of every case below were recorded (tests/data/
ao_native_reference.json, tests/ao_native_reference.py): each case now compares the DLL's outputs with them (REF), and
the DLL at 1, 12 and os.cpu_count() threads with itself. Checked, each on seeded random inputs, every float as its 64
bits:
- the sums: the DLL's pairwise summation equals np.add.reduce (1 to 300 values) and the row sums of 2D arrays;
- the raster: the owners of every sub-sample (overlapping, degenerate and far triangles, grids at any origin, 1 to 16
  samples per pixel axis);
- read(): the DLL's values and clamped points, with and without the surface-aware read, from whole arrays and from
  page files of tiles;
- copy_master: the image, the owners, the steps and every count of info on synthetic meshes (creased height fields,
  stacked UV copies, holes in the master's filled mask), for small and large chunks, whole and paged masters;
- the opening (Session 4): masters written by the add-on's writers (MasterWriter, the JPEG XL Writer; sizes not
  multiples of 256, 1 px wide or high, more than one tile row, an empty map), each kind (AO, curvature, raw): both
  page files; a truncated .jxl, a truncated or corrupt .ao.map, a wrong size, a page file that cannot be created: an
  OSError naming the file, no page file left;
- PNG files (Session 7, decision 4): images of random and smooth values (1 x 1 to 1300 x 1100 px, 1 to 4 channels, 8
  and 16 bits) written by the C++ writer in 5 row blockings: the bytes the same, each file decoded by the C++ reader
  and by Blender (one background Blender, Non-Color) to the rows handed in; the reader on files with each of the five
  filters and mixed (a numpy filter encoder, checked by the byte loop and by Python's zlib) and on real textures with
  Average or Paeth rows (read from G:\\e-jets-e2, never written) against Blender's read; the errors (truncated,
  corrupt, an unknown colour type, a palette, interlace, a bad filter type, a missing folder, a full disk simulated by
  fss_ao_png_test_limit, rows missing, abort): an OSError naming the file, no file left by the writer;
- the per-pixel work around the copy (Session 11, interface version 4): the raster (owners and counts of
  rasterize_ids and raster_window; random, stacked, degenerate, sliver and far triangles, corners on pixel centres and
  edges, NaN and inf corners, k 1 to 16, windows clipped by the grid, more triangles than a band; island_labels of
  several meshes), the dilation (dilate_ids' owners and steps; masks, 0 to 40 iterations, grids 1 px wide or high),
  the UV islands (uv_islands' labels; seams, UVs moved about the tolerance, stacked and degenerate triangles, NaN UVs),
  Soften (called directly and inside copy_master; convex and concave folds, several edges near a pixel, whole and
  paged masters, surface-aware and plain read; the folds by soften_context with a brute-force KD-tree when mathutils
  is missing);
- the bake's post-processing (bake-post-native journal, interface version 5): compose_block (corner pairs, skirt
  faces, rectangles at window edges, empty windows, windows of 1 px, halos clamped at the master's edges, no skirt, no
  corner pairs, stray baked pixels), compose_whole and bake_paged (strips of several windows); the .ao.map writer's
  bytes for any thread count and blocking of the rows, its errors;
- Refresh's scene rule and mesh hash (bake-post-native journal Session 5, interface version 6): the own boxes, their
  separating-axis gaps, the motion test of (object, occluder) pairs, near of whole scenes (queries at a gap exactly and
  just under it), mesh_hash with and without the CPU's SHA instructions, on the seeded cases of
  tests/ao_scene_rule_cases.py, bit for bit equal to the Python code's values (tests/data/ao_scene_rule_reference.json);
- Apply's Occlusion (light-occlusion journal Session 34, interface version 10): fss_ao_occlusion against numpy's
  version of the Preview's two formulas on random 16-bit AO and LO (every pair of values at the edges too), random
  Level, Contrast, Pivot and B, with the mask of texels without an LO value: byte for byte, at 1, 12 and
  os.cpu_count() threads, in place;
- decision 6: with the DLL not loadable (its folder moved) or libjxl not loadable (FSS_AO_BAKE_NO_JXL), unavailable()
  says why on one line and every part refuses with that reason (an OSError); back in place, all runs again;
- auto-bake decision 118 (interface version 13): every texel a face touches filled (test_touch_fill), the run's
  priority keys (test_run under both rules); the cases above run with TOUCH_FILL False;
- To Master from a source (bake panel journal hand-off 3c, interface version 15): fss_ao_source_window against
  0.192.0's numpy bake_tile (kept here as the oracle) on random windows for every kind of source, fss_ao_source_blend
  against its blend for every method, the sRGB curve against ao_bake_core's, bit for bit, at 1, 12 and
  os.cpu_count() threads (test_source_window); the masters themselves against 0.192.0's recorded values in
  tests/test_bake_paths.py;
- the occlusion dither (occlusion-dither journal hand-off 2, interface version 17; test_dither, only=dither): on ramps
  of the occlusion at 4, 7 and 64 texels per 8-bit step and random values, with and without a mask, both row orders:
  the same bytes at 1, 12 and os.cpu_count() threads and again; through the model (fss_ao_dither_model) no texel more
  than one level from its undithered level, nothing outside the mask or in another channel moved, the 7 and 64 px
  ramps' error of the local mean lower at mips 0 to 2; flat and whole-level images unchanged; the row order mirrored;
  the time on 4096 x 4096 (a measurement);
- a layout per layer (bake panel journal hand-off 7, interface version 18; test_layers, only=layers): the Normal
  master opened into a page file of tiles (fss_ao_normal_open) bit for bit the whole read, From Master through it the
  same pixels as through the whole master; fss_ao_resample into the same layout (the source's values) and into a
  scaled one (a linear function within 1/255), the same bytes at every thread count; the runner's decision 89
  Multiply through fss_ao_source_blend byte for byte its numpy rows of 0.195.0.

To run (the DLL's threads under the CPU cap; the argument only=pixels stops after the Session 11 tests, only=compose
runs the bake-post-native composition tests alone, only=scene_rule the scene rule's, only=occlusion Apply's
Occlusion's, only=touch decision 118's, only=source hand-off 3c's, only=normal hand-off 6's, only=dither the occlusion
dither's, only=layers hand-off 7's):
C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\5.2\\python\\bin\\python.exe
    tests/test_ao_copy_native.py
"""

import hashlib
import importlib.util
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import time
import zlib

import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location('_fss_ao_bake_core', os.path.join(REPO, 'fss_blender_tools',
                                                                                 'ao_bake_core.py'))
core = importlib.util.module_from_spec(spec)
sys.modules['_fss_ao_bake_core'] = core
spec.loader.exec_module(core)
nat = core.native_copy()
assert nat.load() is not None, nat.error()
assert nat.unavailable() is None, nat.unavailable()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ao_native_reference import Reference  # noqa: E402  (decision 6: the Python code's values, recorded)

REF = Reference('harness')
INFO_SKIP = ('copy', 'copy_why', 'copy_threads', 'raster', 'dilate', 'soften', 'padding_at_folds', 'blend', 'edge_filter',
             'touch_dist')
# the references were recorded before auto-bake decision 78: the padding hinged across every edge, also sharp folds
# (test_fold_padding checks the rule of decision 78)
core.PADDING_FOLD_COS = -2.0
core.APPLY_BLEND = False  # and before auto-bake decision 108 (test_blend checks the blend)
core.MASTER_PACKER = False  # and with the island rectangles on shelves (bake panel redesign hand-off 1, step 7)
# and before light-occlusion journal decision 46: numpy's lstsq for the hinge and the KD-tree path for Soften's
# candidates (test_cpp_fit and test_cpp_soften compare the C++ ones)
core.COPY_FIT = 'PYTHON'
core.SOFTEN_KD = 'PYTHON'
# and before auto-bake decision 118: only the texels whose centre a face covers and their padding (test_touch_fill
# checks the rule of decision 118, test_run both rules)
core.TOUCH_FILL = False


def copy_values(res):
    """What a copy_master result is compared by: the image, the owners, the steps, the counts, info but which code
    ran."""
    return (res[0], res[2], res[3], res[4], {k: v for k, v in res[1].items() if k not in INFO_SKIP})


def rng_of(name):
    """Each test's own seeded generator, so a test's inputs do not depend on the tests before it."""
    return np.random.default_rng([20261114, zlib.crc32(name.encode())])


def bits(a):
    return np.ascontiguousarray(np.asarray(a, np.float64)).view(np.uint64)


def same_bits(a, b):
    return np.array_equal(bits(a), bits(b))


def test_sums(rng):
    n_cases = 0
    for n in list(range(1, 301)) + [512, 1000]:
        for scale in (1.0, 1e-3, 1e6):
            a = rng.standard_normal(n) * scale
            assert nat.total(a) == np.add.reduce(a), (n, nat.total(a), np.add.reduce(a))
            n_cases += 1
    for L in range(1, 17):
        a = rng.uniform(0, 1, (300, L * L)) * (rng.uniform(0, 1, (300, L * L)) > 0.4)
        s = a.sum(axis=1)
        m = a.reshape(300, L * L).mean(axis=1)
        for i in range(300):
            assert nat.total(a[i]) == s[i], (L, i)
            assert nat.total(a[i]) / float(L * L) == m[i], (L, i)
        n_cases += 300
    print(f'PASS: sums ({n_cases} arrays: pairwise summation as np.add.reduce, row sums and means of 1 to 256 values)')


def random_tris(rng, n, W, H):
    """Triangles in px: most small, some large, some stacked copies, some degenerate, some far away."""
    c = rng.uniform([0, 0], [W, H], (n, 1, 2))
    size = np.where(rng.uniform(0, 1, (n, 1, 1)) < 0.8, rng.uniform(0.5, 6, (n, 1, 1)), rng.uniform(6, 40, (n, 1, 1)))
    tri = c + rng.uniform(-1, 1, (n, 3, 2)) * size
    k = n // 10
    tri[:k] = tri[k:2 * k]  # stacked: the same triangles twice
    tri[2 * k:2 * k + 3, 2] = tri[2 * k:2 * k + 3, 0]  # degenerate
    tri[-3:] = -1e6
    snap = rng.uniform(0, 1, n) < 0.2  # vertices on the sample grid: ties on edges
    tri[snap] = np.round(tri[snap] * 4) / 4
    return tri


def test_raster(rng):
    n_s = 0
    for case in range(60):
        W, H = int(rng.integers(8, 40)), int(rng.integers(8, 40))
        uvpx = random_tris(rng, int(rng.integers(5, 80)), W, H)
        L = int(rng.integers(1, 17))
        gx, gy = int(rng.integers(-3, W // 2)), int(rng.integers(-3, H // 2))
        gw, gh = int(rng.integers(1, W)), int(rng.integers(1, H))
        ref, _cnt = core.rasterize_ids(uvpx, gw, gh, L, gx, gy)
        REF.check(f'raster/{case:02d}', ref)
        got = nat.raster(uvpx, gw, gh, L, gx, gy)
        assert np.array_equal(ref, got), (case, int((ref != got).sum()))
        n_s += ref.size
    print(f'PASS: raster (60 grids, {n_s} sub-samples: the owners of rasterize_ids)')


def height_mesh(rng, n=10, crease=True):
    """A height field of n x n quads over 2 cm, with a crease (sharp fold) through it: pos, tris, corner normals."""
    xs = np.linspace(0, 0.02, n + 1)
    X, Y = np.meshgrid(xs, xs)
    Z = 0.002 * np.sin(X * 300) * np.cos(Y * 250)
    if crease:
        Z += np.where(X > 0.01, (X - 0.01) * 1.5, 0.0)
    Z += rng.uniform(-1e-4, 1e-4, Z.shape)
    pos = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)
    tris = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            tris += [(a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1)]
    tris = np.array(tris, np.int64)
    P = pos[tris]
    fn = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    fn /= np.linalg.norm(fn, axis=1, keepdims=True)
    return pos, tris, np.repeat(fn[:, None], 3, axis=1)


def make_master(rng, pos, tris, cn, holes=0.02, density=3000.0):
    m = core.build_master(pos, tris, cn, density, gutter=core.GUTTER, order=core.ORDER, mirror_open=core.MIRROR_OPEN,
                          fold_split=core.FOLD_SPLIT)
    owner, _cnt = core.rasterize_ids(m['muv'], m['W'], m['H'])
    grown, _st = core.dilate_ids(owner, 2)
    img = rng.integers(0, 65536, owner.shape).astype(np.uint16)
    img = np.where(owner >= 0, (np.arange(owner.size).reshape(owner.shape) * 37) % 65536, img).astype(np.uint16)
    filled = (grown >= 0) & (rng.uniform(0, 1, owner.shape) > holes)
    return dict(m, image=img, filled=filled, face_map=grown)


def target_uv(rng, pos, tris, W, H, stack=True):
    """UVs in target px: the flat layout scaled into the target, rotated a little, part of it stacked again."""
    uv = pos[:, :2] / 0.02
    ang = rng.uniform(-0.3, 0.3)
    R = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
    uv = (uv - 0.5) @ R.T + 0.5
    uvpx = (uv[tris] * np.array([W * 0.8, H * 0.8]) + np.array([W * 0.1, H * 0.1]))
    if stack:
        k = len(tris) // 4
        uvpx[-k:] = uvpx[:k] + rng.uniform(-0.3, 0.3, (1, 1, 2))  # the last quarter over the first: stacked
    return uvpx


def write_tiles(path, a, T=core.PAGE_TILE):
    """An (H, W) array as open_master's page file (core.PagedArray reads it): tiles of T x T px in the array's order
    (tile (ty, tx) holds rows ty * T.., columns tx * T..; row 0 the bottom), padded with zeros."""
    H, W = a.shape
    ntx, nty = -(-W // T), -(-H // T)
    buf = np.zeros((nty * T, ntx * T), a.dtype)
    buf[:H, :W] = a
    with open(path, 'wb') as f:
        f.write(np.ascontiguousarray(buf.reshape(nty, T, ntx, T).transpose(0, 2, 1, 3)).tobytes())


def paged_copy(master, folder, cache_bytes):
    """The master as open_master pages it: tiled scratch files of the image and the map codes, a cache of tiles."""
    H, W = master['image'].shape
    pimg, pmap = os.path.join(folder, 'm.ao.page'), os.path.join(folder, 'm.ao.mappage')
    write_tiles(pimg, np.asarray(master['image'], np.uint16))
    write_tiles(pmap, core.map_code(master['face_map'], master['filled']))
    img = core.PagedArray(pimg, H, W, np.uint16, cache_bytes // 3)
    code = core.PagedArray(pmap, H, W, np.int32, cache_bytes - cache_bytes // 3)
    out = {k: v for k, v in master.items() if k not in ('image', 'filled', 'face_map', '_native')}
    out.update(image=img, filled=code.view(core.code_filled, bool), face_map=code.view(core.code_face, np.int32))
    return out, (img, code)


def test_read(rng, folder):
    n_pts = 0
    n_clamped = 0
    for case in range(6):
        pos, tris, cn = height_mesh(rng, n=int(rng.integers(4, 12)), crease=case % 2 == 0)
        master = make_master(rng, pos, tris, cn, holes=0.05)
        uvpx = target_uv(rng, pos, tris, 64, 64, stack=False)
        ctx = core.copy_context(pos, tris, uvpx, master, core.K_MIN, core.K_MAX)
        paged, arrays = paged_copy(master, folder, 4 * core.PAGE_TILE * core.PAGE_TILE * 6)
        try:
            for mst, label in ((master, 'whole'), (paged, 'paged')):
                for sc in (core.SURFACE_COS, None):
                    n = 20000
                    t = rng.integers(0, len(tris), n)
                    b = rng.uniform(-0.3, 1.3, (n, 3))
                    b[: n // 2] /= b[: n // 2].sum(axis=1, keepdims=True)
                    prep = nat.prepare(mst, (core.PagedArray, core._PagedView))
                    got, cl = nat.read(prep, ctx['tri_normal'], sc, sc is not None, t, b)
                    n_cl = int(cl.sum())
                    REF.check(f'read/{case}/{label}/{"surface" if sc is not None else "plain"}', got, n_cl)
                    n_pts += n
                    n_clamped += n_cl
        finally:
            for a in arrays:
                a.close()
    print(f'PASS: read ({n_pts} points, {n_clamped} clamped: values and clamped points as recorded, surface-aware and '
          f'plain, whole and paged)')


def compare_copy(pos, tris, uvpx, master, crop, chunk, threads=None, pad=4):
    """copy_master at each of `threads` (default 1, 12 and os.cpu_count()): the image (its bits), the owners, the
    steps and info (but the threads) the same. Returns the first."""
    threads = THREADS_ALL if threads is None else threads
    kw = dict(padding=pad, outside_mode='tri', kmax=core.K_MAX, surface_cos=core.SURFACE_COS, chunk=chunk)
    ctx = core.copy_context(pos, tris, uvpx, master, core.K_MIN, core.K_MAX)
    tisl = np.zeros(len(tris), np.int64)
    res = [core.copy_master(pos, tris, uvpx, tisl, master, crop, core.K_MIN, ctx=ctx, threads=t, **kw)
           for t in threads]
    ref = res[0]
    for t, got in zip(threads, res):
        assert got[1]['copy'] == 'native' and got[1]['copy_threads'] == nat.threads_of(t), got[1]
        assert same_bits(ref[0], got[0]), (int((bits(ref[0]) != bits(got[0])).sum()), crop, chunk, t)
        for a, b in zip(ref[2:], got[2:]):
            assert np.array_equal(a, b)
        assert copy_values(ref)[4] == copy_values(got)[4], (ref[1], got[1])
    return ref


def test_copy(rng, folder):
    px = 0
    stats = dict(inside=0, padding=0, clamped_in=0, clamped_pad=0, stacked=0, levels=set())
    t_nat = 0.0
    for case in range(8):
        pos, tris, cn = height_mesh(rng, n=int(rng.integers(4, 14)), crease=case % 2 == 0)
        # master px per target px from about 0.3 to over 8: 2 to 16 sub-samples per pixel axis
        master = make_master(rng, pos, tris, cn, holes=0.03 if case % 3 else 0.0,
                             density=(3000.0, 12000.0, 30000.0, 45000.0)[case % 4])
        W = H = int(rng.choice([48, 96, 160]))
        uvpx = target_uv(rng, pos, tris, W, H, stack=case % 4 != 3)
        if case == 5:  # part of the mesh not in the texture set, as Apply marks it
            uvpx[: len(tris) // 3] = -1e6
        bands = [(0, 0, W, H), (3, H // 3, W - 6, H // 4 + 9)]
        for bi, crop in enumerate(bands):
            for chunk in (core.COPY_CHUNK, 2000):
                t0 = time.time()
                ref = compare_copy(pos, tris, uvpx, master, crop, chunk)
                REF.check(f'copy/{case}/{bi}/{chunk}', *copy_values(ref))
                t_nat += (time.time() - t0) / len(THREADS_ALL)
                info = ref[1]
                px += int((ref[0] >= 0).sum())
                stats['inside'] += info['inside_px']
                stats['padding'] += info['padding_px']
                stats['clamped_in'] += info['clamped_inside_points']
                stats['clamped_pad'] += info['clamped_padding_points']
                stats['stacked'] += info['stacked_px']
                stats['levels'] |= set(info['k_levels'])
        # the same through page files with a cache of 4 tiles (tiles dropped and read again)
        paged, arrays = paged_copy(master, folder, 4 * core.PAGE_TILE * core.PAGE_TILE * 6)
        try:
            ref = compare_copy(pos, tris, uvpx, master, (0, 0, W, H), core.COPY_CHUNK, (12,))
            ref_p = compare_copy(pos, tris, uvpx, paged, (0, 0, W, H), core.COPY_CHUNK, (12,))
            REF.check(f'copy/{case}/paged', *copy_values(ref_p))
            assert same_bits(ref[0], ref_p[0])
        finally:
            for a in arrays:
                a.close()
    lv = stats['levels']
    assert {2, 16} <= lv and any(3 <= L <= 11 for L in lv) and any(12 <= L < 16 for L in lv), lv
    print(f"PASS: copy_master (8 meshes, 2 windows, 2 chunk sizes: as recorded, at {THREADS_ALL} threads bit-identical, "
          f"{px} px written, {stats['inside']} inside, {stats['padding']} padding, {stats['clamped_in']} + "
          f"{stats['clamped_pad']} clamped points, {stats['stacked']} stacked px, levels {sorted(stats['levels'])}; "
          f"paged with a 4-tile cache equal to whole; {t_nat:.1f} s per thread count)")


OPEN_SIZES = [(1, 1), (1, 700), (700, 1), (255, 257), (256, 256), (513, 300), (1300, 1100), (2600, 2300)]


def master_image(rng, W, H, k):
    """A master-like uint16 image: smooth shading, flat areas, noise."""
    y, x = np.mgrid[0:H, 0:W]
    img = 30000 + 20000 * np.sin(x / (7.0 + k)) * np.cos(y / 11.0)
    img += rng.normal(0, 300 * (k % 3), (H, W))
    img[(x // 37 + y // 29) % 5 == 0] = 65535
    return np.clip(img, 0, 65535).astype(np.uint16)


def write_master(folder, stem, img, code, extra=()):
    """A master's files as the bake writes them (MasterWriter: the AO as JPEG XL, the .ao.map, the layout), and
    images of other kinds (curvature, raw) of the same size as the JPEG XL Writer writes them."""
    H, W = img.shape
    m = dict(muv=np.zeros((1, 3, 2)), island=np.zeros(1, np.int64), density=1.0, W=W, H=H,
             rects=np.zeros((1, 4), np.int64), gutter=2, degenerate=np.zeros(0, np.int64))
    w = core.MasterWriter(folder, stem, W, H, threads=4)
    assert w.format == 'jxl' and w.map.by == 'C++ (4 threads)', (w.format, w.map.by)
    try:
        for top in range(0, H, 256):
            bot = min(H, top + 256)
            w.write_rows(img[H - bot:H - top][::-1], code[H - bot:H - top][::-1])
        w.finish(m, np.zeros(1, np.int64), {})
    except BaseException:
        w.abort()
        raise
    lib = core.jxl()
    for kind, other in extra:
        jw = lib.Writer(core.image_paths(folder, stem, kind)[0], W, H, threads=4)
        jw.write(other[::-1])
        jw.close()


def page_bytes(folder, stem, kind, threads):
    """open_master's two page files (bytes), its 'open', the image read through its pages, its stats; the files are
    gone after close()."""
    m = core.open_master(folder, stem, kind=kind, threads=threads)
    try:
        paths = [p.path for p in m['pages']]
        data = []
        for p in paths:
            with open(p, 'rb') as f:
                data.append(f.read())
        img = m['image'][np.arange(m['H'])[:, None], np.arange(m['W'])[None, :]]
    finally:
        m['close']()
    assert not any(os.path.exists(p) for p in paths), paths
    return data, m['open'], img, m.get('open_stats')


def scratch_left(folder):
    return [f for f in os.listdir(folder) if f.endswith(('.page', '.mappage', '.tmp', '.raw'))]


def test_fold_padding():
    """Auto-bake decision 78: a padding pixel beyond an edge where the faces fold by more than 30 degrees continues its
    own face (a wall's padding holds the wall's AO, not the top's past its rim); below 30 degrees (a smooth seam) it
    still reads the neighbour hinged flat across the edge, as before."""
    s, c = 0.01 * math.sin(math.radians(10)), 0.01 * math.cos(math.radians(10))
    pos = np.array([(0, 0, 0), (0.01, 0, 0), (0.01, 0, 0.01), (0, 0, 0.01),  # wall A (normal -y)
                    (0.01, 0.01, 0.01), (0, 0.01, 0.01),  # top B, folded 90 degrees at A's upper edge (normal +z)
                    (0.05, 0, 0), (0.06, 0, 0), (0.06, 0, 0.01), (0.05, 0, 0.01),  # wall A2
                    (0.06, -s, 0.01 + c), (0.05, -s, 0.01 + c)], np.float64)  # B2, on at 10 degrees: a smooth seam
    tris = np.array([(0, 1, 2), (0, 2, 3), (3, 2, 4), (3, 4, 5), (6, 7, 8), (6, 8, 9), (9, 8, 10), (9, 10, 11)], np.int64)
    P = pos[tris]
    fn = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    fn /= np.linalg.norm(fn, axis=1, keepdims=True)
    m = core.build_master(pos, tris, np.repeat(fn[:, None], 3, axis=1), 6000.0, gutter=core.GUTTER, order=core.ORDER,
                          mirror_open=core.MIRROR_OPEN, fold_split=core.FOLD_SPLIT)
    owner, _cnt = core.rasterize_ids(m['muv'], m['W'], m['H'])
    grown, _st = core.dilate_ids(owner, 2)
    dark = np.isin(grown, (0, 1, 4, 5))  # the walls dark, the tops light
    master = dict(m, image=np.where(dark, 20000, 60000).astype(np.uint16), filled=grown >= 0, face_map=grown)
    # the target: each face pair in its own two islands (UV seams at the fold), 30 px apart
    W = H = 160
    uv = np.zeros((len(pos), 2))
    uvpx = np.zeros((len(tris), 3, 2))
    for t, (a, b, cc) in enumerate(tris):
        for k, v in enumerate((a, b, cc)):
            x, y, z = pos[v]
            if t < 2:
                uvpx[t, k] = (10 + x * 1500, 10 + z * 1500)
            elif t < 4:
                uvpx[t, k] = (70 + x * 1500, 10 + y * 1500)
            elif t < 6:
                uvpx[t, k] = (10 + (x - 0.05) * 1500, 80 + z * 1500)
            else:
                uvpx[t, k] = (70 + (x - 0.05) * 1500, 80 + (0.0 if v in (8, 9) else 0.01) * 1500)
    del uv
    tisl = np.zeros(len(tris), np.int64)
    kw = dict(padding=6, outside_mode='tri', kmax=core.K_MAX, surface_cos=core.SURFACE_COS, threads=1)
    new = core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), core.K_MIN, fold_cos=core.SURFACE_COS, **kw)
    old = core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), core.K_MIN, fold_cos=-2.0, **kw)
    out_n, info_n, own, steps = new[0], new[1], new[2], new[3]
    out_o = old[0]
    gw, _ = core.dilate_ids(own, 6)
    pad = (own < 0) & (out_n >= 0)
    wall_val = float(np.median(out_n[(own == 0) | (own == 1)]))
    top_val = float(np.median(out_n[(own == 2) | (own == 3)]))
    wall_pad = pad & np.isin(gw, (0, 1))
    top_pad = pad & np.isin(gw, (2, 3))
    assert abs(wall_val - 20000 / 65535) < 2e-3 and abs(top_val - 60000 / 65535) < 2e-3, (wall_val, top_val)
    # decision 78: every padding pixel of the fold pair holds its own face's AO
    err_wall = float(np.abs(out_n[wall_pad] - wall_val).max())
    err_top = float(np.abs(out_n[top_pad] - top_val).max())
    assert err_wall < 2e-3 and err_top < 2e-3, (err_wall, err_top)
    # before it, the wall's padding past the rim took the top's AO
    took = int((np.abs(out_o[wall_pad] - top_val) < 2e-3).sum())
    assert took > 0 and info_n['padding_at_folds'] > 0 and old[1]['padding_at_folds'] == 0, (took, info_n)
    # the smooth seam (10 degrees): as before, bit for bit
    smooth = (gw >= 4) | (own >= 4)
    assert same_bits(np.where(smooth, out_n, 0.0), np.where(smooth, out_o, 0.0))
    print(f"PASS: test_fold_padding (90 degree fold: {int(wall_pad.sum())} wall and {int(top_pad.sum())} top padding "
          f"px within {max(err_wall, err_top):.5f} of their own face, {info_n['padding_at_folds']} px at folds; the "
          f"old rule gave {took} wall padding px the top's AO; the 10 degree seam unchanged)")


def test_blend():
    """Auto-bake decision 108: a 90 degree fold (a dark wall, a light top) unwrapped as one island, the fold 0.3 px into
    a texel row: with the blend each pixel of that row is the wall's and the top's AO in proportion to their area in it
    (within one sub-sample row, 1/L); without it (the rule the references were recorded with) the top's alone, the face
    at the pixel's centre. Pixels inside one face are the same either way."""
    pos = np.array([(0, 0, 0), (0.01, 0, 0), (0.01, 0, 0.01), (0, 0, 0.01),  # wall (normal -y)
                    (0.01, 0.01, 0.01), (0, 0.01, 0.01)], np.float64)  # top, folded 90 degrees at the wall's upper edge
    tris = np.array([(0, 1, 2), (0, 2, 3), (3, 2, 4), (3, 4, 5)], np.int64)
    P = pos[tris]
    fn = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    fn /= np.linalg.norm(fn, axis=1, keepdims=True)
    m = core.build_master(pos, tris, np.repeat(fn[:, None], 3, axis=1), 6000.0, gutter=core.GUTTER, order=core.ORDER,
                          mirror_open=core.MIRROR_OPEN, fold_split=core.FOLD_SPLIT)
    owner, _cnt = core.rasterize_ids(m['muv'], m['W'], m['H'])
    grown, _st = core.dilate_ids(owner, 2)
    master = dict(m, image=np.where(np.isin(grown, (0, 1)), 20000, 60000).astype(np.uint16), filled=grown >= 0,
                  face_map=grown)
    dark, light = 20000 / 65535, 60000 / 65535
    W = H = 64
    uvpx = np.zeros((len(tris), 3, 2))
    for t, (a, b, c) in enumerate(tris):
        for k, v in enumerate((a, b, c)):
            x, y, z = pos[v]
            # one island: the wall below v = 25.3, the top above it
            uvpx[t, k] = (10 + x * 1500, 10.3 + (z * 1500 if t < 2 else 15 + y * 1500))
    tisl = np.zeros(len(tris), np.int64)
    kw = dict(padding=4, outside_mode='tri', kmax=core.K_MAX, surface_cos=core.SURFACE_COS, threads=1)
    new = core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), core.K_MIN, blend=True, **kw)
    old = core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), core.K_MIN, blend=False, **kw)
    cols = slice(12, 23)
    frac_new = (light - new[0][25, cols]) / (light - dark)
    frac_old = (light - old[0][25, cols]) / (light - dark)
    levels = sorted(new[1]['k_levels'])
    tol = 1.0 / min(levels) + 0.01
    assert np.abs(frac_new - 0.3).max() <= tol, (frac_new, levels)
    assert np.abs(frac_old).max() < 0.01, frac_old
    assert new[1]['blend'] and not old[1]['blend']
    rows = np.r_[13:23, 28:38]
    d_in = float(np.abs(new[0][rows][:, cols] - old[0][rows][:, cols]).max())
    assert d_in < 1e-6, d_in
    print(f"PASS: test_blend (the fold row's wall share {frac_new.min():.3f} to {frac_new.max():.3f} for 0.3 with "
          f"{levels} sub-samples per axis, {np.abs(frac_old).max():.3f} without the blend; inside pixels within {d_in:.1e})")


def test_edge_filter():
    """Auto-bake decision 109: a dark wall and a light top joined in one island, the fold 0.3 px into a texel row, at
    fold angles of 0 (flat), 45 and 90 degrees. Edge Filter Box: the row's wall share the share of sub-sample rows on
    the wall; Adaptive: those rows weighted by 1 - s 2|d| (s the angle over 90 degrees, d the row's offset from the
    pixel centre), exactly as computed here; on the flat join (s 0) the same as Box. Pixels inside one face are the
    same with either filter."""
    res = []
    for deg in (0.0, 45.0, 90.0):
        a = math.radians(deg)
        e = 0.01
        top = np.array([0.0, math.sin(a), math.cos(a)]) * e  # the top continues the wall turned by deg
        pos = np.array([(0, 0, 0), (e, 0, 0), (e, 0, e), (0, 0, e), (e, 0, e) + top, (0, 0, e) + top], np.float64)
        tris = np.array([(0, 1, 2), (0, 2, 3), (3, 2, 4), (3, 4, 5)], np.int64)
        P = pos[tris]
        fn = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
        fn /= np.linalg.norm(fn, axis=1, keepdims=True)
        m = core.build_master(pos, tris, np.repeat(fn[:, None], 3, axis=1), 6000.0, gutter=core.GUTTER,
                              order=core.ORDER, mirror_open=core.MIRROR_OPEN, fold_split=core.FOLD_SPLIT)
        owner, _cnt = core.rasterize_ids(m['muv'], m['W'], m['H'])
        grown, _st = core.dilate_ids(owner, 2)
        # each face's own value wherever its pixels are (the surface-aware read keeps the two apart)
        master = dict(m, image=np.where(np.isin(grown, (0, 1)), 20000, 60000).astype(np.uint16), filled=grown >= 0,
                      face_map=grown)
        dark, light = 20000 / 65535, 60000 / 65535
        W = H = 64
        uvpx = np.zeros((len(tris), 3, 2))
        for t, (va, vb, vc) in enumerate(tris):
            for k, v in enumerate((va, vb, vc)):
                d_top = np.linalg.norm(pos[v] - pos[3] - (pos[v][0] - pos[3][0]) * np.array([1.0, 0, 0])) if t >= 2 else 0
                uvpx[t, k] = (10 + pos[v][0] * 1500, 10.3 + (pos[v][2] * 1500 if t < 2 else 15 + d_top * 1500))
        kw = dict(padding=4, outside_mode='tri', kmax=9, surface_cos=0.99999, threads=1, blend=True)  # 9 x 9
        tisl = np.zeros(len(tris), np.int64)
        box = core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), 9, edge_filter='BOX', **kw)
        ada = core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), 9, edge_filter='ADAPTIVE', **kw)
        assert ada[1]['edge_filter'] == 'ADAPTIVE' and box[1]['edge_filter'] == 'BOX'
        L = int(sorted(ada[1]['k_levels'])[0])
        sub = (np.arange(L) + 0.5) / L
        wall = sub < 0.3  # the sub-sample rows of row 25 on the wall
        sh = min(1.0, deg / 90.0)
        wy = 1.0 - sh * 2.0 * np.abs(sub - 0.5)
        want_box = wall.sum() / L
        want_ada = wy[wall].sum() / wy.sum()
        cols = slice(12, 23)
        f_box = (light - box[0][25, cols]) / (light - dark)
        f_ada = (light - ada[0][25, cols]) / (light - dark)
        assert len(ada[1]['k_levels']) == 1, ada[1]['k_levels']
        if deg == 0.0:  # one flat island: the master's values blend across the join; Adaptive gives Box's weights
            assert np.abs(f_ada - f_box).max() < 1e-12, (f_ada, f_box)
            res.append('0 deg: adaptive = box')
            continue
        assert np.abs(f_box - want_box).max() < 1e-6, (deg, f_box, want_box, L)
        assert np.abs(f_ada - want_ada).max() < 1e-6, (deg, f_ada, want_ada, L)
        rows = np.r_[13:23, 28:38]
        d_in = float(np.abs(box[0][rows][:, cols] - ada[0][rows][:, cols]).max())
        assert d_in < 1e-12, (deg, d_in)
        res.append(f'{deg:g} deg: box {want_box:.3f}, adaptive {want_ada:.3f}')
    print(f"PASS: test_edge_filter (the fold row's wall share for 0.3 at {L} sub-samples per axis: {'; '.join(res)}; "
          f"inside pixels the same)")


def test_wide():
    """Light-occlusion journal decision 29: Edge Filter Wide. Decision 109's dark wall and light top at 90 degrees,
    the fold 0.3 px into texel row 25: each row near the fold the tent-weighted share of its sub-samples on the wall,
    over its rows extended by half a pixel on each side (ceil(L / 2) sub-samples, weights 1 - |y - the pixel's
    centre|), exactly as computed here; rows away from the fold their face's value, as Box gives."""
    e = 0.01
    top = np.array([0.0, 1.0, 0.0]) * e
    pos = np.array([(0, 0, 0), (e, 0, 0), (e, 0, e), (0, 0, e), (e, 0, e) + top, (0, 0, e) + top], np.float64)
    tris = np.array([(0, 1, 2), (0, 2, 3), (3, 2, 4), (3, 4, 5)], np.int64)
    P = pos[tris]
    fn = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    fn /= np.linalg.norm(fn, axis=1, keepdims=True)
    m = core.build_master(pos, tris, np.repeat(fn[:, None], 3, axis=1), 6000.0, gutter=core.GUTTER,
                          order=core.ORDER, mirror_open=core.MIRROR_OPEN, fold_split=core.FOLD_SPLIT)
    owner, _cnt = core.rasterize_ids(m['muv'], m['W'], m['H'])
    grown, _st = core.dilate_ids(owner, 2)
    master = dict(m, image=np.where(np.isin(grown, (0, 1)), 20000, 60000).astype(np.uint16), filled=grown >= 0,
                  face_map=grown)
    dark, light = 20000 / 65535, 60000 / 65535
    W = H = 64
    uvpx = np.zeros((len(tris), 3, 2))
    for t, (va, vb, vc) in enumerate(tris):
        for k, v in enumerate((va, vb, vc)):
            d_top = np.linalg.norm(pos[v] - pos[3] - (pos[v][0] - pos[3][0]) * np.array([1.0, 0, 0])) if t >= 2 else 0
            uvpx[t, k] = (10 + pos[v][0] * 1500, 10.3 + (pos[v][2] * 1500 if t < 2 else 15 + d_top * 1500))
    kw = dict(padding=4, outside_mode='tri', kmax=9, surface_cos=0.99999, threads=1, blend=True)  # 9 x 9
    tisl = np.zeros(len(tris), np.int64)
    box = core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), 9, edge_filter='BOX', **kw)
    wide = core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), 9, edge_filter='WIDE', **kw)
    assert wide[1]['edge_filter'] == 'WIDE' and len(wide[1]['k_levels']) == 1, wide[1]
    L = int(sorted(wide[1]['k_levels'])[0])
    E = (L + 1) // 2
    cols = slice(12, 23)
    got = []
    for row in (24, 25, 26):
        y = row + (np.arange(L + 2 * E) - E + 0.5) / L
        w = 1.0 - np.abs(y - (row + 0.5))
        want = w[y < 25.3].sum() / w.sum()  # the wall below the fold at 25.3
        f = (light - wide[0][row, cols]) / (light - dark)
        assert np.abs(f - want).max() < 1e-6, (row, f, want, L)
        got.append(f'row {row} {want:.3f}')
    rows = np.r_[13:23, 28:38]
    d_in = float(np.abs(box[0][rows][:, cols] - wide[0][rows][:, cols]).max())
    assert d_in < 1e-12, d_in
    f_box = float(((light - box[0][25, cols]) / (light - dark)).mean())
    print(f"PASS: test_wide (the wall's share near the fold at 0.3 of row 25, {L} sub-samples per axis and {E} more "
          f"on each side: {', '.join(got)} against Box's {f_box:.3f} in row 25 alone; rows away from the fold as Box)")


def _clip_area(tri, X, Y):
    """The area of the UV triangle tri (3 x 2) inside the texel X..X+1, Y..Y+1 (Sutherland-Hodgman)."""
    poly = [np.asarray(p, np.float64) for p in tri]
    for k, v, keep_ge in ((0, X, True), (0, X + 1, False), (1, Y, True), (1, Y + 1, False)):
        out = []
        for i in range(len(poly)):
            a, b = poly[i], poly[(i + 1) % len(poly)]
            ia = a[k] >= v if keep_ge else a[k] <= v
            ib = b[k] >= v if keep_ge else b[k] <= v
            if ia:
                out.append(a)
            if ia != ib:
                out.append(a + (v - a[k]) / (b[k] - a[k]) * (b - a))
        poly = out
        if len(poly) < 3:
            return 0.0
    p = np.array(poly)
    return 0.5 * abs(float(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1))))


def _point_tri_distance(p, tri):
    """The distance from p to the UV triangle tri (0 inside): the nearest of its three edges' segments."""
    a, b, c = (np.asarray(q, np.float64) for q in tri)
    def cross(u, v):
        return u[0] * v[1] - u[1] * v[0]
    s = [cross(b - a, p - a), cross(c - b, p - b), cross(a - c, p - c)]
    if all(v >= 0 for v in s) or all(v <= 0 for v in s):
        return 0.0
    best = np.inf
    for u, v in ((a, b), (b, c), (c, a)):
        t = np.clip(np.dot(p - u, v - u) / max(np.dot(v - u, v - u), 1e-300), 0.0, 1.0)
        best = min(best, float(np.linalg.norm(p - (u + t * (v - u)))))
    return best


def _cheb(mask, limit):
    """Each texel's Chebyshev distance (8-neighbour steps) to the texels of mask, limit + 1 beyond limit."""
    d = np.where(mask, 0, limit + 1)
    cur = mask.copy()
    for s in range(1, limit + 1):
        g = cur.copy()
        g[1:] |= cur[:-1]
        g[:-1] |= cur[1:]
        h = g.copy()
        h[:, 1:] |= g[:, :-1]
        h[:, :-1] |= g[:, 1:]
        d[h & ~cur] = s
        cur = h
    return d


def touch_scene():
    """Auto-bake decision 118's synthetic mesh: flat quads (1 mm per target px), each its own island and value: A a
    strip 0.2 px high between two rows of texel centres (no centre covered), B a strip 0.15 px high above it in the
    same texel row (A nearer the centres where both touch), C a ring 0.4 px wide round a texel corner (no centre
    covered, as the seat rail's bolt hole), D an ordinary island, E a strip 0.3 px high in the row above D (its texels
    D's step-1 padding before decision 118). Returns pos, tris, uvpx, the master, each triangle's value (0..1)."""
    quads = [((10.2, 20.55), (30.7, 20.75), 15000), ((5.3, 20.80), (25.6, 20.95), 25000),
             ((40.0, 10.0), (56.0, 24.0), 45000), ((40.3, 24.6), (55.7, 24.9), 55000)]
    pos, tris, vals = [], [], []
    for (u0, v0), (u1, v1), val in quads:
        b = len(pos)
        pos += [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
        tris += [(b, b + 1, b + 2), (b, b + 2, b + 3)]
        vals += [val, val]
    b = len(pos)  # the ring: a hexagon's outer corners at 1.3 px, inner at 0.9 px round (50, 50)
    ang = np.radians(np.arange(6) * 60.0 + 15.0)
    pos += [(50 + 1.3 * math.cos(a), 50 + 1.3 * math.sin(a)) for a in ang]
    pos += [(50 + 0.9 * math.cos(a), 50 + 0.9 * math.sin(a)) for a in ang]
    for i in range(6):
        j = (i + 1) % 6
        tris += [(b + i, b + j, b + 6 + j), (b + i, b + 6 + j, b + 6 + i)]
        vals += [35000, 35000]
    uv = np.array(pos, np.float64)
    pos3 = np.c_[uv / 1000.0, np.zeros(len(uv))]
    tris = np.array(tris, np.int64)
    uvpx = uv[tris]
    cn = np.zeros((len(tris), 3, 3))
    cn[..., 2] = 1.0
    m = core.build_master(pos3, tris, cn, 6000.0, gutter=core.GUTTER, order=core.ORDER, mirror_open=core.MIRROR_OPEN,
                          fold_split=core.FOLD_SPLIT)
    owner, _cnt = core.rasterize_ids(m['muv'], m['W'], m['H'])
    grown, _st = core.dilate_ids(owner, 2)
    v16 = np.array(vals, np.int64)
    master = dict(m, image=np.where(grown >= 0, v16[np.maximum(grown, 0)], 0).astype(np.uint16), filled=grown >= 0,
                  face_map=grown)
    return pos3, tris, uvpx, master, v16 / 65535.0


def test_touch_fill():
    """Auto-bake decision 118: every texel a face touches is filled. On touch_scene's islands, at 4 px padding: every
    texel a face overlaps (exact polygon clipping) that no face's centre covers is written as padding step 1 with the
    value of the touching face nearest its centre (A over B where both touch; E over D's padding); the steps are
    exactly min(Chebyshev distance to the owned texels, 1 + that to the touched texels), written up to 4 and none
    beyond; the inside texels bit for bit as before; at 1, 12 and all threads the same. The old rule (TOUCH_FILL
    False): the steps the owned texels' distance alone, the thin islands' texels unwritten."""
    pos, tris, uvpx, master, tval = touch_scene()
    W = H = 72
    pad = 4
    tisl = np.zeros(len(tris), np.int64)
    kw = dict(padding=pad, outside_mode='tri', kmax=core.K_MAX, surface_cos=core.SURFACE_COS, threads=1)
    keep = core.TOUCH_FILL
    try:
        core.TOUCH_FILL = False
        old = core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), core.K_MIN, **kw)
        core.TOUCH_FILL = True
        new = compare_copy(pos, tris, uvpx, master, (0, 0, W, H), core.COPY_CHUNK, pad=pad)
        for t in THREADS_ALL:  # the distances too
            got = core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), core.K_MIN, **dict(kw, threads=t))
            assert same_bits(got[1]['touch_dist'], new[1]['touch_dist']), t
    finally:
        core.TOUCH_FILL = keep
    out_o, own_o, st_o = old[0], old[2], old[3]
    out_n, info, own_n, st_n = new[0], new[1], new[2], new[3]
    assert 'touched_px' not in old[1] and 'touch_dist' not in old[1], old[1]
    owned = own_n >= 0
    assert np.array_equal(owned, own_o >= 0)
    # the texels each face overlaps, and the nearest of them to the texel's centre
    near_t = np.full((H, W), -1, np.int64)
    near_d = np.full((H, W), np.inf)
    for t, tri in enumerate(uvpx):
        lo, hi = np.floor(tri.min(0)).astype(int), np.ceil(tri.max(0)).astype(int)
        for Y in range(lo[1], hi[1]):
            for X in range(lo[0], hi[0]):
                if owned[Y, X] or _clip_area(tri, X, Y) <= 1e-9:
                    continue
                d = _point_tri_distance(np.array([X + 0.5, Y + 0.5]), tri)
                if d < near_d[Y, X]:
                    near_d[Y, X], near_t[Y, X] = d, t
    touched = near_t >= 0
    n_touch = int(touched.sum())
    assert info['touched_px'] == n_touch, (info['touched_px'], n_touch)
    td = info['touch_dist']
    assert np.array_equal(td >= 0, touched) and np.abs(td[touched] - near_d[touched]).max() < 1e-9
    # the steps: owned 0, touched 1, else the nearer of the owned (n steps) and the touched (1 + n steps)
    want = np.minimum(_cheb(owned, pad + 2), 1 + _cheb(touched, pad + 2))
    want[owned] = 0
    assert np.array_equal(st_n, np.where(want <= pad, want, -1)), np.argwhere(st_n != np.where(want <= pad, want, -1))[:5]
    assert np.array_equal(out_n >= 0, want <= pad) and int(st_n.max()) == pad
    want_o = _cheb(owned, pad + 2)
    assert np.array_equal(st_o, np.where(want_o <= pad, want_o, -1)) and np.array_equal(out_o >= 0, want_o <= pad)
    # every touched texel holds its nearest face's value
    err = float(np.abs(out_n[touched] - tval[near_t[touched]]).max())
    assert err < 2e-3, err
    # A nearer than B in their shared row; B alone left of A; E's row above D E's, not D's padding
    row = 20
    assert np.all(near_t[row, 10:26] // 2 == 0) and np.all(near_t[row, 5:10] // 2 == 1), near_t[row, 5:31]
    assert np.all(near_t[24, 41:55] // 2 == 3)
    e_val, d_val = 55000 / 65535, 45000 / 65535
    assert np.abs(out_n[24, 41:55] - e_val).max() < 2e-3 and np.abs(out_o[24, 41:55] - d_val).max() < 2e-3
    # the inside texels as before, bit for bit; the old rule left the thin islands' touched texels unwritten
    assert same_bits(np.where(owned, out_n, 0.0), np.where(owned, out_o, 0.0))
    lost_old = int((touched & (out_o < 0)).sum())
    lost_new = int((touched & (out_n < 0)).sum())
    ring = touched[47:53, 47:53]
    assert lost_new == 0 and lost_old >= 30 and int(ring.sum()) == 12 and not owned[44:56, 44:56].any(), (
        lost_old, lost_new, int(ring.sum()))
    changed = int((~same_bits_mask(out_n, out_o)).sum())
    print(f"PASS: test_touch_fill ({n_touch} touched texels written as step 1 with their nearest face's value (within "
          f"{err:.1e}), {lost_old} of them unwritten by the old rule; steps up to {pad} counted from them as 1, none "
          f"beyond; the ring's 12 texels without an owned centre filled; {int(owned.sum())} inside texels bit for bit; "
          f"{changed} texels changed; the same at {THREADS_ALL} threads)")


def occlusion_numpy(ao, lo, no_lo, formula, level, contrast, pivot, base):
    """Light-occlusion journal Session 34: the Preview's formulas (ao_bake_preview.build's nodes) in numpy on the
    16-bit values, quantized as Apply quantizes (ao_bake_apply._quantize); texels without an LO value keep the AO."""
    a = ao.astype(np.float64) / 65535.0
    lo_ = lo.astype(np.float64) / 65535.0
    m = np.minimum(np.maximum(level * np.power(lo_ / pivot, contrast), 0.0), 1.0)  # decision 32
    v = base * a + (1.0 - base) * m if formula == 'AO_LO_MIX' else a * (base + (1.0 - base) * m)  # decision 38
    out = np.rint(np.clip(v, 0.0, 1.0) * 65535.0).astype(np.uint16)
    if no_lo is not None:
        out[no_lo] = ao[no_lo]
    return out


def test_preview_images(rng):
    """Performance-pass journal (interface version 12): the Bake Preview's passes over every texel in C++ equal numpy's
    bit for bit, at 1, 12 and all threads: preview_scale (uint16 rows x float32 1 / 65535), preview_rgba (with the alpha
    1 and with a bool mask), preview_grey3 (np.repeat of grey into R, G and B) and preview_owner (the stored copy's
    owner bits of ao_bake_preview_files). Prints the times on 4096 x 4096 (a measurement)."""
    scale = np.float32(1.0 / 65535.0)
    edge = np.array([0, 1, 2, 32767, 32768, 49151, 65533, 65534, 65535], np.uint16)
    cases = 0
    for H, W in [(1, 1), (1, 300), (300, 1), (257, 129), (1000, 700)]:
        rows = rng.integers(0, 65536, (H, W, 3), dtype=np.uint16)
        rows.ravel()[:min(len(edge), rows.size)] = edge[:rows.size]
        alpha = rng.random((H, W)) < 0.5
        grey = rng.integers(0, 65536, (H, W, 1), dtype=np.uint16)
        own = rng.integers(0, 65536, (H, W), dtype=np.uint16)
        own.ravel()[:min(len(edge), own.size)] = edge[:own.size]
        want_v = rows * scale
        want_px = [np.empty((H, W, 4), np.float32) for _k in range(2)]
        for px_, al in zip(want_px, (None, alpha)):
            px_[..., :3] = want_v
            px_[..., 3] = 1.0 if al is None else al
        want_o = ((own & np.uint16((1 << 14) - 1)).astype(np.uint16), (own & np.uint16(1 << 15)) != 0,
                  (own & np.uint16(1 << 14)) != 0)
        for threads in (1, 12, os.cpu_count() or 2):
            v = nat.preview_scale(rows, scale, threads)
            assert v.dtype == np.float32 and np.array_equal(v.view(np.uint32), want_v.view(np.uint32)), (H, W)
            for px_, al in zip(want_px, (None, alpha)):
                got = nat.preview_rgba(want_v, al, threads)
                assert np.array_equal(got.view(np.uint32), px_.view(np.uint32)), (H, W, al is None)
            assert np.array_equal(nat.preview_grey3(grey, threads), np.repeat(grey, 3, axis=2)), (H, W)
            got_o = nat.preview_owner(own, (1 << 14) - 1, 1 << 15, 1 << 14, threads)
            assert all(g.dtype == w.dtype and np.array_equal(g, w) for g, w in zip(got_o, want_o)), (H, W)
            cases += 1
    rows = rng.integers(0, 65536, (4096, 4096, 3), dtype=np.uint16)
    t = time.perf_counter()
    v = rows * scale
    px = np.empty((4096, 4096, 4), np.float32)
    px[..., :3] = v
    px[..., 3] = 1.0
    t_np = time.perf_counter() - t
    t = time.perf_counter()
    nat.preview_rgba(nat.preview_scale(rows, scale, 0), None, 0)
    t_cpp = time.perf_counter() - t
    print(f'PASS: preview images ({cases} cases equal to numpy at 1, 12 and all threads; 4096 x 4096 scale and RGBA: '
          f'numpy {t_np:.3f} s, C++ {t_cpp:.3f} s)')


def test_occlusion(rng):
    """Light-occlusion journal Session 34, finish line 1: fss_ao_occlusion equals occlusion_numpy byte for byte on
    random inputs of both formulas, the mask included; the same at any thread count and in place."""
    cases, px, differ = 0, 0, 0
    sizes = [(1, 1), (1, 300), (300, 1), (257, 129), (64, 4096 // 16), (1000, 700)]
    params = [(0.18, 1.0, 0.18, 0.21), (0.6, 0.5, 0.25, 0.3), (1.0, 2.0, 1.0, 0.0), (1.0, 1.0, 1.0, 1.0),
              (3.0, 0.0, 0.05, 0.5)]  # the defaults, test_preview's, the LO alone, the AO alone, Contrast 0
    params += [(float(rng.uniform(0, 4)), float(rng.uniform(0, 4)), float(rng.uniform(0.01, 1)),
                float(rng.uniform(0, 1))) for _k in range(12)]
    edge = np.array([0, 1, 2, 32767, 32768, 65533, 65534, 65535], np.uint16)
    for formula in nat.OCCLUSION_FORMULAS:
        for i, (H, W) in enumerate(sizes):
            for level, contrast, pivot, base in params[i::len(sizes)] + params[:1]:
                ao = rng.integers(0, 65536, (H, W), dtype=np.uint16)
                lo = rng.integers(0, 65536, (H, W), dtype=np.uint16)
                if H * W >= 64:  # every pair of the edge values
                    n = min(len(edge) ** 2, H * W)
                    ao.ravel()[:n] = np.repeat(edge, len(edge))[:n]
                    lo.ravel()[:n] = np.tile(edge, len(edge))[:n]
                no_lo = rng.random((H, W)) < 0.2
                want = occlusion_numpy(ao, lo, no_lo, formula, level, contrast, pivot, base)
                for threads in (1, 12, os.cpu_count() or 2):
                    got = nat.occlusion(ao, lo, no_lo, formula, level, contrast, pivot, base, threads=threads)
                    assert np.array_equal(got, want), (formula, H, W, level, contrast, pivot, base, threads,
                                                       int(np.count_nonzero(got != want)))
                inplace = ao.copy()
                assert nat.occlusion(inplace, lo, no_lo, formula, level, contrast, pivot, base,
                                     out=inplace) is inplace
                assert np.array_equal(inplace, want), 'in place'
                assert np.array_equal(nat.occlusion(ao, lo, None, formula, level, contrast, pivot, base),
                                      occlusion_numpy(ao, lo, None, formula, level, contrast, pivot, base))
                assert np.array_equal(want[no_lo], ao[no_lo])
                differ += int(np.count_nonzero(want[~no_lo] != ao[~no_lo]))
                cases += 1
                px += H * W
    for bad in (dict(pivot=0.0), dict(formula='AO')):  # refused
        kw = dict(formula='AO_LO_MIX', level=1.0, contrast=1.0, pivot=0.5, base=0.5)
        kw.update(bad)
        try:
            nat.occlusion(np.zeros((2, 2), np.uint16), np.zeros((2, 2), np.uint16), None, **kw)
        except (KeyError, OSError):
            continue
        raise AssertionError(f'occlusion accepted {bad}')
    # Session 34 finish line 6: the combine on a 4096 x 4096 target (a measurement), the best of 3
    ao = rng.integers(0, 65536, (4096, 4096), dtype=np.uint16)
    lo = rng.integers(0, 65536, (4096, 4096), dtype=np.uint16)
    no_lo = rng.random((4096, 4096)) < 0.2
    times = {}
    for threads in (1, 12, 0):
        best = None
        for _k in range(3):
            t_ = time.perf_counter()
            nat.occlusion(ao, lo, no_lo, 'AO_BASE_LOM', 0.6, 0.5, 0.25, 0.3, threads=threads)
            best = min(best or 1e9, time.perf_counter() - t_)
        times['Auto' if threads == 0 else threads] = best
    t_ = time.perf_counter()
    occlusion_numpy(ao, lo, no_lo, 'AO_BASE_LOM', 0.6, 0.5, 0.25, 0.3)
    t_np = time.perf_counter() - t_
    print(f'PASS: test_occlusion ({cases} cases of both formulas, {px} texels, the 20 % without an LO value the AO, '
          f'{differ} texels changed by the formula: byte for byte as numpy at 1, 12 and {os.cpu_count()} threads, '
          f'in place too; 4096 x 4096: ' + ', '.join(f'{t:.3f} s at {k} thread(s)' for k, t in times.items())
          + f', numpy {t_np:.3f} s)')


def level_values(c):
    """The 16-bit values of continuous levels c under the model's curve (the inputs of test_dither)."""
    c = np.clip(np.asarray(c, np.float64), 0.0, 255.0) / 255.0
    return np.rint(65535.0 * c * c).astype(np.uint16)


def test_dither(rng):
    """Occlusion-dither journal hand-off 2 (interface version 17), finish lines 2 to 5 on the DLL's functions: the
    dither of fss_ao_dither and the model's comparison of fss_ao_dither_model."""
    H, W = 128, 512
    x = np.arange(W, dtype=np.float64)[None, :] + np.zeros((H, 1))
    cases = {f'ramp {s} px/step': level_values(120.0 + x / s) for s in (4, 7, 64)}
    cases['random'] = rng.integers(0, 65536, (H, W), dtype=np.uint16)
    others = rng.integers(0, 65536, (H, W, 3), dtype=np.uint16)
    lines, n = [], 0
    for name, occ in cases.items():
        for masked in (False, True):
            for bottom_up in (True, False):
                img = others.copy()
                img[:, :, 1] = occ
                mask = None
                if masked:  # texels without a value: a random half of the 8 x 8 blocks
                    mask = np.kron(rng.random((H // 8, W // 8)) < 0.5, np.ones((8, 8), bool))
                runs = []
                for threads in (1, 12, os.cpu_count() or 2, 12):
                    d = img.copy()
                    got = nat.dither(d, mask, channel=1, bottom_up=bottom_up, threads=threads)
                    runs.append((d, got))
                d, got = runs[0]
                assert all(np.array_equal(r[0], d) and r[1] == got for r in runs[1:]), (name, 'threads')
                mips, rest = nat.dither_model(img, d, mask, channel=1, bottom_up=bottom_up, threads=12)
                assert rest == dict(other=0, outside=0), (name, masked, rest)
                assert mips[0]['most_moved'] <= 1, (name, mips[0])
                assert got['band'] > 0 and got['levels'] > 0, (name, got)
                if name in ('ramp 7 px/step', 'ramp 64 px/step') and not masked:
                    for k, m in enumerate(mips):
                        assert m['error_dither'] < m['error_raw'], (name, k, m)
                if not masked:
                    lines.append(f"{name}{'' if bottom_up else ' (top first)'}: " + ', '.join(
                        f"mip {k} band {m['run_raw']:.0f}/{m['run_dither']:.0f} error {m['error_raw']:.4f}/"
                        f"{m['error_dither']:.4f}" for k, m in enumerate(mips)))
                n += 1
    # the row order: an image dithered bottom-up equals its mirror dithered top-first, mirrored back
    occ = cases['ramp 7 px/step'].copy()
    occ[:] = level_values(180.0 + x / 7 + np.arange(H)[:, None] / 13.0)
    a, b = occ.copy(), np.ascontiguousarray(occ[::-1])
    nat.dither(a, bottom_up=True)
    nat.dither(b, bottom_up=False)
    assert np.array_equal(a, b[::-1]), 'row order'
    # flat values, and values at whole levels: not moved
    for flat in (np.full((H, W), 40000, np.uint16), level_values(np.floor(180.0 + x / 7))):
        f = flat.copy()
        got = nat.dither(f)
        assert np.array_equal(f, flat) and got['changed'] == 0, got
    for bad in (np.zeros((4, 4), np.float32), np.zeros((4, 4, 2), np.uint16)[:, :, :1]):
        try:
            nat.dither(bad)
        except ValueError:
            continue
        raise AssertionError('dither accepted a bad array')
    # the time on a texture of 4096 x 4096 (a measurement)
    big = level_values(150.0 + np.arange(4096, dtype=np.float64)[None, :] / 37.0
                       + np.arange(4096, dtype=np.float64)[:, None] / 53.0)
    times = {}
    for threads in (1, 12):
        t_ = time.perf_counter()
        nat.dither(big.copy(), threads=threads)
        times[threads] = time.perf_counter() - t_
    print(f'PASS: test_dither ({n} cases at 1, 12, {os.cpu_count()} threads and again byte for byte; within one '
          f'level; nothing outside the mask or in another channel moved; ' + '; '.join(lines)
          + '; the row order mirrored; flat and whole-level images unchanged; 4096 x 4096: '
          + ', '.join(f'{t:.2f} s at {k} thread(s)' for k, t in times.items()) + ')')


def test_open(rng, folder):
    lib = core.jxl()
    assert lib.available(), lib.error()
    n_masters = n_files = n_bytes = 0
    t_nat = 0.0
    most_open = 0
    for k, (W, H) in enumerate(OPEN_SIZES):
        stem = f'open{k}'
        img = master_image(rng, W, H, k)
        if k == 3:  # an empty map: no face, nothing filled
            code = np.zeros((H, W), np.int32)
        elif k % 2:
            code = rng.integers(0, 2 ** 31 - 1, (H, W)).astype(np.int32)
        else:
            face = (np.arange(W)[None, :] // 5 + np.arange(H)[:, None] // 3) % 400 - 1
            code = core.map_code(face, rng.uniform(0, 1, (H, W)) > 0.2)
        write_master(folder, stem, img, code, extra=(('curv', img[::-1, ::-1].copy()), ('ao.raw', img ^ 0x2A55)))
        n_masters += 1
        for kind in ('ao', 'curv', 'ao.raw'):
            want = img if kind == 'ao' else (img[::-1, ::-1] if kind == 'curv' else img ^ 0x2A55)
            T = core.PAGE_TILE
            ref = None
            for threads in THREADS_ALL:
                t0 = time.time()
                got, how, got_img, st = page_bytes(folder, stem, kind, threads)
                t_nat += time.time() - t0
                assert how == f"C++ ({threads} thread{'s' if threads != 1 else ''})", how
                if ref is None:
                    ref = got
                    REF.check(f'open/{k}/{kind}', ref[0], ref[1])
                    assert len(ref[0]) == -(-W // T) * -(-H // T) * T * T * 2 and len(ref[1]) == 2 * len(ref[0])
                assert got[0] == ref[0], (W, H, kind, threads, 'image')
                assert got[1] == ref[1], (W, H, kind, threads, 'map')
                assert np.array_equal(got_img, want), (W, H, kind, threads)
                most_open = max(most_open, st['most_open_tile_rows'])
                n_files += 2
                n_bytes += len(got[0]) + len(got[1])
        assert not scratch_left(folder), scratch_left(folder)
    print(f"PASS: open ({n_masters} masters of {OPEN_SIZES[0]} to {OPEN_SIZES[-1]} px, AO, curvature and raw: "
          f"{n_files} page files of the DLL at {THREADS_ALL} threads byte-identical and as recorded, "
          f"{n_bytes / 2 ** 20:.0f} MiB compared; at most {most_open} rows of tiles mapped at a time; "
          f"{t_nat / len(THREADS_ALL):.1f} s per thread count)")


def expect_open_error(folder, stem, words, kind='ao'):
    """open_master by the DLL fails with an OSError naming the file (words: in the message); no page file left."""
    try:
        m = core.open_master(folder, stem, kind=kind, threads=12)
    except OSError as exc:
        err = exc
    else:
        m['close']()
        raise AssertionError(f'{stem}: opened, an error expected ({words})')
    msg = str(err)
    assert isinstance(err, nat.OpenError), type(err)
    assert all(w in msg for w in words), (msg, words)
    assert not scratch_left(folder), scratch_left(folder)
    return msg


def test_open_errors(rng, folder):
    W, H = 700, 530
    img = master_image(rng, W, H, 1)
    code = rng.integers(0, 2 ** 31 - 1, (H, W)).astype(np.int32)
    msgs = {}

    def fresh(stem):
        write_master(folder, stem, img, code)
        return core.master_paths(folder, stem)

    def cut(path, keep):
        with open(path, 'rb') as f:
            data = f.read()
        with open(path, 'wb') as f:
            f.write(keep(bytearray(data)))
    # a truncated .jxl
    jx, mp, _npz = fresh('err_jxl')
    cut(jx, lambda d: bytes(d[:len(d) // 2]))
    msgs['truncated jxl'] = expect_open_error(folder, 'err_jxl', ['err_jxl.ao.jxl'])
    # a truncated .ao.map
    jx, mp, _npz = fresh('err_map')
    cut(mp, lambda d: bytes(d[:len(d) // 2]))
    msgs['truncated map'] = expect_open_error(folder, 'err_map', ['err_map.ao.map', f'of {H} rows'])

    def corrupt(d):
        for i in range(len(d) // 3, len(d) // 3 + 64):
            d[i] ^= 0xA5
        return bytes(d)
    # a corrupt .ao.map (bytes of its zlib stream changed)
    jx, mp, _npz = fresh('err_zlib')
    cut(mp, corrupt)
    msgs['corrupt map'] = expect_open_error(folder, 'err_zlib', ['err_zlib.ao.map'])

    def magic(d):
        d[:8] = b'NOTAOMAP'
        return bytes(d)
    # not an AO map
    jx, mp, _npz = fresh('err_magic')
    cut(mp, magic)
    msgs['not a map'] = expect_open_error(folder, 'err_magic', ['err_magic.ao.map', 'not an AO map'])
    # a wrong size: the map 1 px wider, the image 1 px higher than the layout
    jx, mp, _npz = fresh('err_wmap')
    w = nat.MapWriter(mp, W + 1, H, level=1, threads=4)
    w.write(np.zeros((H, W + 1), np.int32))
    w.close()
    msgs['map size'] = expect_open_error(folder, 'err_wmap', ['err_wmap.ao.map', f'{W + 1} x {H} px',
                                                              f'the layout says {W} x {H}'])
    jx, mp, _npz = fresh('err_wimg')
    jw = core.jxl().Writer(jx, W, H + 1, threads=4)
    jw.write(np.zeros((H + 1, W), np.uint16))
    jw.close()
    msgs['image size'] = expect_open_error(folder, 'err_wimg', ['err_wimg.ao.jxl', f'{W} x {H + 1} px',
                                                                f'the layout says {W} x {H}'])
    # a page file that cannot be created (its folder missing): the other one not left either
    jx, mp, _npz = fresh('err_io')
    bad = os.path.join(folder, 'missing_folder', 'x.ao.mappage')
    good = os.path.join(folder, 'err_io.ao.page')
    try:
        nat.open_pages(core.jxl().LIB_DIR, jx, mp, good, bad, W, H, core.PAGE_TILE, 12)
    except nat.OpenError as exc:
        msgs['page not created'] = str(exc)
    else:
        raise AssertionError('a page file in a missing folder was created')
    assert 'x.ao.mappage' in msgs['page not created'] and not os.path.exists(good), msgs['page not created']
    # libjxl not in the folder given
    try:
        nat.open_pages(os.path.join(folder, 'no_jxl'), jx, mp, good, good + 'map', W, H, core.PAGE_TILE, 12)
    except nat.OpenError as exc:
        msgs['no libjxl'] = str(exc)
    else:
        raise AssertionError('opened without libjxl')
    assert 'jxl.dll' in msgs['no libjxl'] and not os.path.exists(good), msgs['no libjxl']
    assert not scratch_left(folder), scratch_left(folder)
    print('PASS: open errors (each an OSError naming the file, no page file left): '
          + '; '.join(f'{k}: {v}' for k, v in msgs.items()))


def refuses(fn, words):
    """fn raises an OSError with all of `words` in its message (no Python code runs instead). Returns the message."""
    try:
        fn()
    except OSError as exc:
        msg = str(exc)
        assert all(w in msg for w in words), (msg, words)
        return msg
    raise AssertionError(f'ran without the library ({words})')


def test_unavailable(rng, folder):
    """Decision 6: the DLL and libjxl are required. With the DLL not loadable (ao_bake_copy.LIB_DIR pointed at a
    missing folder) or libjxl not loadable (FSS_AO_BAKE_NO_JXL): unavailable() says why on one line, require() raises
    it, and each part refuses with an OSError (the raster, the dilation, the UV islands, island labels, the copy, the
    opening, the composition, the master's writer, the PNG writer and reader); back in place, all runs again."""
    W, H = 300, 200
    write_master(folder, 'na', master_image(rng, W, H, 2), rng.integers(0, 1000, (H, W)).astype(np.int32))
    pages = page_bytes(folder, 'na', 'ao', 12)[0]
    png = os.path.join(folder, 'na.png')
    core.write_png_int(png, rng.integers(0, 65536, (20, 30, 3)).astype(np.uint16), 16)
    pos, tris, cn = height_mesh(rng, n=6)
    master = make_master(rng, pos, tris, cn)
    uvpx = target_uv(rng, pos, tris, 48, 48)
    wt = core.weld_ids(pos)[tris]
    isl = core.uv_islands(wt, uvpx)
    owner = core.rasterize_ids(uvpx, 48, 48)[0]
    m_c, M16, baked = compose_master(rng, 3)
    parts = dict(
        rasterize_ids=lambda: core.rasterize_ids(uvpx, 48, 48),
        raster_window=lambda: core.raster_window(uvpx, 48, 48),
        dilate_ids=lambda: core.dilate_ids(owner, 3),
        uv_islands=lambda: core.uv_islands(wt, uvpx),
        island_labels=lambda: core.island_labels([(uvpx, isl)], 48, 48, 3),
        copy_master=lambda: core.copy_master(pos, tris, uvpx, np.zeros(len(tris), np.int64), master, (0, 0, 48, 48),
                                             core.K_MIN, 4, surface_cos=core.SURFACE_COS),
        open_master=lambda: core.open_master(folder, 'na', threads=4),
        compose_whole=lambda: core.compose_whole(m_c, M16, baked),
        MasterWriter=lambda: core.MasterWriter(folder, 'na2', W, H, threads=4),
        png_writer=lambda: core.png_writer(os.path.join(folder, 'na2.png'), W, H, 16, 1),
        read_png=lambda: core.read_png(png),
        mesh_hash=lambda: core.mesh_hash(dict(tris=tris, co=pos, cn=cn)),
        scene_near=lambda: nat.SceneRule(np.zeros((1, 8, 3)), np.eye(4)[None], np.eye(4)[None, None], [False], [0],
                                         1e-4, 1e-4).near([0], [0], [0.1], [0]),
        scene_moves=lambda: nat.SceneRule(np.zeros((2, 8, 3)), np.eye(4)[None].repeat(2, 0),
                                          np.eye(4)[None, None].repeat(2, 0), [False, False], [], 1e-4,
                                          1e-4).moves([(0, 1)]))
    old = nat.LIB_DIR
    nat.LIB_DIR = os.path.join(folder, 'no_dll_here')
    nat.reset()
    try:
        why_dll = nat.unavailable()
        assert why_dll.startswith(f'{nat.DLL} could not be loaded (OSError: ') and 'missing' in why_dll, why_dll
        assert '\n' not in why_dll
        msg = refuses(nat.require, ['AO Bake not available: ', why_dll])
        n_dll = 0
        for name, fn in parts.items():
            refuses(fn, ['AO Bake not available', f'{nat.DLL} could not be loaded'])
            n_dll += 1
    finally:
        nat.LIB_DIR = old
        nat.reset()
    lib = core.jxl()
    os.environ[lib.DISABLE_ENV] = '1'
    lib.reset()
    try:
        why_jxl = nat.unavailable()
        assert why_jxl == f'the JPEG XL library (libjxl) could not be loaded (OSError: {lib.DISABLE_ENV} is set)', \
            why_jxl
        refuses(nat.require, ['AO Bake not available: ', why_jxl])
        refuses(parts['open_master'], ['JPEG XL library is not loaded', 'na.ao.jxl'])
        refuses(parts['MasterWriter'], ['JPEG XL library is not loaded', 'na2.ao.jxl'])
    finally:
        del os.environ[lib.DISABLE_ENV]
        lib.reset()
    assert nat.unavailable() is None and lib.available()
    assert page_bytes(folder, 'na', 'ao', 12)[0] == pages
    for name in ('na2.ao.jxl.tmp', 'na2.ao.map.tmp', 'na2.png', 'na2.ao.jxl', 'na2.ao.map'):
        assert not os.path.exists(os.path.join(folder, name)), name
    for name in os.listdir(folder):
        if name.startswith('na'):
            os.remove(os.path.join(folder, name))
    print(f'PASS: unavailable (the DLL not loadable: "{why_dll}", {n_dll} parts refuse ("{msg[:40]}..."); libjxl not '
          f'loadable: "{why_jxl}", the opening and the master\'s writer refuse; back in place: the same page files)')


# ---------------------------------------------------------------------------------------------------------------------
# Session 11: the raster, the dilation, the UV islands and Soften in C++ (interface version 4)
# ---------------------------------------------------------------------------------------------------------------------

THREADS_ALL = (1, 12, os.cpu_count() or 2)


def raster_tris(rng, n, W, H):
    """random_tris plus slivers, corners on pixel centres and on pixel edges, and triangles with NaN or inf corners."""
    tri = random_tris(rng, n, W, H)
    k = max(1, n // 12)
    tri[3 * k:4 * k, 2] = tri[3 * k:4 * k, 0] + rng.uniform(-1e-7, 1e-7, (k, 2))  # slivers
    tri[4 * k:5 * k] = np.floor(tri[4 * k:5 * k]) + 0.5  # corners on pixel centres
    tri[5 * k:6 * k] = np.round(tri[5 * k:6 * k])  # corners on pixel edges
    if n > 20:
        tri[6 * k, 1, 0] = np.nan
        tri[6 * k + 1, 2, 1] = np.inf
        tri[6 * k + 2, 0, 0] = -np.inf
    return tri


def test_raster_ids(rng):
    """fss_ao_copy_raster_ids against rasterize_ids and raster_window (owners and counts)."""
    n_s = n_grids = 0
    for case in range(80):
        W, H = int(rng.integers(1, 50)), int(rng.integers(1, 50))
        if case % 9 == 0:
            W = 1
        elif case % 9 == 1:
            H = 1
        n = int(rng.integers(1, 30)) if case % 3 else int(rng.integers(100, 600))  # more triangles than a band
        uvpx = raster_tris(rng, n, max(W, 4), max(H, 4))
        k = int(rng.integers(1, 17)) if case % 4 else 1
        gx, gy = int(rng.integers(-6, max(W // 2, 1))), int(rng.integers(-6, max(H // 2, 1)))
        gw, gh = int(rng.integers(1, W + 8)), int(rng.integers(1, H + 8))  # windows clipped by the triangles' grid
        eps = (1e-9, 0.0, -1e-7)[case % 3]
        ref = core.rasterize_ids(uvpx, gw, gh, k, gx, gy, eps, threads=1)
        ref_w = core.raster_window(uvpx, gw, gh, k, gx, gy, eps, threads=1)
        REF.check(f'raster_ids/{case:02d}', ref[0], ref[1], ref_w[0], ref_w[1])
        for threads in THREADS_ALL:
            got = core.rasterize_ids(uvpx, gw, gh, k, gx, gy, eps, threads=threads)
            assert np.array_equal(ref[0], got[0]) and np.array_equal(ref[1], got[1]), (case, threads, 'ids')
            assert got[0].dtype == ref[0].dtype and got[1].dtype == ref[1].dtype
            got = core.raster_window(uvpx, gw, gh, k, gx, gy, eps, threads=threads)
            assert np.array_equal(ref_w[0], got[0]) and np.array_equal(ref_w[1], got[1]), (case, threads, 'window')
        n_s += ref[0].size
        n_grids += 1
    # island_labels: several meshes' labels rasterized into one image (keep) and grown
    n_px = 0
    for case in range(6):
        S = int(rng.choice([64, 96, 130]))
        parts = []
        for m in range(3):
            uvpx = raster_tris(rng, int(rng.integers(20, 120)), S, S)
            parts.append((uvpx, rng.integers(0, 5, len(uvpx)).astype(np.int64)))
        ref = core.island_labels(parts, S, S, 3 + case, threads=1)
        REF.check(f'island_labels/{case}', ref)
        for threads in THREADS_ALL:
            got = core.island_labels(parts, S, S, 3 + case, threads=threads)
            assert np.array_equal(ref, got) and ref.dtype == got.dtype, (case, threads)
        n_px += ref.size
    print(f'PASS: raster_ids ({n_grids} grids, {n_s} samples, k 1 to 16, eps 1e-9, 0 and -1e-7, slivers, corners on '
          f'pixel centres and edges, NaN and inf corners, windows clipped, up to 600 triangles: owners and counts of '
          f'rasterize_ids and raster_window as recorded, the same at {THREADS_ALL} threads; island_labels of 3 meshes, '
          f'{n_px} px, the same)')


def test_dilate(rng):
    """fss_ao_copy_dilate against dilate_ids (owners and steps), with and without a mask."""
    n_px = 0
    iters = set()
    for case in range(48):
        H, W = int(rng.integers(1, 90)), int(rng.integers(1, 90))
        if case % 8 == 0:
            W = 1
        elif case % 8 == 1:
            H = 1
        owner = np.full((H, W), -1, np.int64)
        seeds = rng.uniform(0, 1, (H, W)) < rng.choice([0.002, 0.02, 0.2])
        owner[seeds] = rng.integers(0, 1000, int(seeds.sum()))
        mask = None if case % 3 == 0 else rng.uniform(0, 1, (H, W)) > 0.3
        it = int((0, 1, 2, 8, 40)[case % 5])
        iters.add(it)
        ref = core.dilate_ids(owner, it, mask, threads=1)
        for threads in THREADS_ALL:
            got = core.dilate_ids(owner, it, mask, threads=threads)
            assert np.array_equal(ref[0], got[0]) and np.array_equal(ref[1], got[1]), (case, threads)
            assert ref[0].dtype == got[0].dtype and ref[1].dtype == got[1].dtype
        o32 = owner.astype(np.int32)
        ref32, got32 = core.dilate_ids(o32, it, mask, threads=1), core.dilate_ids(o32, it, mask, threads=12)
        assert ref32[0].dtype == got32[0].dtype == np.int32 and np.array_equal(ref32[0], got32[0])
        REF.check(f'dilate/{case:02d}', ref[0], ref[1], ref32[0], ref32[1])
        n_px += owner.size
    print(f'PASS: dilate ({n_px} px of 48 grids, 1 px wide and high among them, masks and none, iterations '
          f'{sorted(iters)}: owners and steps of dilate_ids as recorded, the same at {THREADS_ALL} threads, int64 and '
          f'int32)')


def test_uv_islands(rng):
    """fss_ao_copy_uv_islands against uv_islands: seams, welded copies, stacked (non-manifold) and degenerate
    triangles, NaN UVs."""
    n_tris = n_isl = 0
    for case in range(30):
        n = int(rng.integers(2, 16))
        pos, tris, _cn = height_mesh(rng, n=n, crease=case % 2 == 0)
        T = len(tris)
        uv = pos[tris][:, :, :2] / 0.02
        cut = rng.uniform(0, 1, T) < rng.choice([0.0, 0.05, 0.3])  # seams: triangles moved in UV
        uv[cut] += rng.uniform(-0.5, 0.5, (int(cut.sum()), 1, 2))
        near = rng.uniform(0, 1, T) < 0.05  # UVs moved by about the tolerance
        uv[near] += rng.choice([-1, 1], (int(near.sum()), 1, 1)) * rng.choice([5e-7, 2e-6])
        wt = core.weld_ids(pos)[tris]
        if case % 5 == 1:  # stacked copies: three or more triangles on one edge
            wt = np.concatenate([wt, wt[: T // 3]])
            uv = np.concatenate([uv, uv[: T // 3] + (case % 2) * 1e-7])
        if case % 5 == 2:  # degenerate: two corners welded together
            wt[: 3, 1] = wt[: 3, 0]
        if case % 7 == 3:
            uv[rng.integers(0, len(uv), 3), 1, 0] = np.nan
        tol = (1e-6, 1e-5, 0.0)[case % 3]
        ref = core.uv_islands(wt, uv, tol, threads=1)
        REF.check(f'uv_islands/{case:02d}', ref)
        for threads in THREADS_ALL:
            got = core.uv_islands(wt, uv, tol, threads=threads)
            assert np.array_equal(ref, got) and ref.dtype == got.dtype, (case, threads)
        n_tris += len(wt)
        n_isl += int(ref.max()) + 1
    print(f'PASS: uv_islands (30 meshes, {n_tris} triangles, {n_isl} islands: seams, UVs moved about the tolerance, '
          f'stacked and degenerate triangles, NaN UVs; tol 1e-6, 1e-5, 0: the labels of uv_islands as recorded, the '
          f'same at {THREADS_ALL} threads)')


class _FakeKDTree:
    """mathutils.kdtree.KDTree for soften_context outside Blender: a brute-force search (the candidates are an input
    of the C++ Soften; any valid lists test it)."""

    def __init__(self, n):
        self.co = np.zeros((n, 3))

    def insert(self, co, i):
        self.co[i] = co

    def balance(self):
        pass

    def find_range(self, co, radius):
        d = np.linalg.norm(self.co - np.asarray(co, float), axis=1)
        return [(self.co[i], int(i), float(d[i])) for i in np.nonzero(d <= radius)[0]]


def _mathutils():
    try:
        import mathutils  # noqa: F401
        import mathutils.kdtree  # noqa: F401
        return 'a brute-force KD-tree' if getattr(mathutils, 'FAKE', False) else 'mathutils'
    except ImportError:
        import types
        mu = types.ModuleType('mathutils')
        mu.FAKE = True
        mu.Vector = lambda v: np.asarray(v, float)
        kd = types.ModuleType('mathutils.kdtree')
        kd.KDTree = _FakeKDTree
        mu.kdtree = kd
        sys.modules['mathutils'], sys.modules['mathutils.kdtree'] = mu, kd
        return 'a brute-force KD-tree'


def fold_mesh(rng, n, fold, bumps):
    """A height field of n x n quads over 2 cm with a fold along x = 1 cm: fold +1 rising (concave seen from above),
    -1 falling (convex), 0 none; bumps: the amplitude of a sine relief (more folds, several edges near a pixel)."""
    xs = np.linspace(0, 0.02, n + 1)
    X, Y = np.meshgrid(xs, xs)
    Z = bumps * np.sin(X * 400) * np.cos(Y * 330) + fold * np.where(X > 0.01, (X - 0.01) * 1.5, 0.0)
    Z += rng.uniform(-1e-5, 1e-5, Z.shape)
    pos = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)
    tris = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            tris += [(a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1)]
    tris = np.array(tris, np.int64)
    P = pos[tris]
    fn = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    fn /= np.linalg.norm(fn, axis=1, keepdims=True)
    return pos, tris, np.repeat(fn[:, None], 3, axis=1)


def test_soften(rng, folder):
    """fss_ao_copy_soften called directly and inside copy_master (inside and padding pixels), convex and concave folds,
    several edges near a pixel, whole and paged masters, with and without the surface-aware read."""
    kdt = _mathutils()
    n_direct = n_changed = n_copy_px = n_soft_px = 0
    n_convex = n_concave = 0
    most_cand = 0
    for case in range(8):
        fold = (1, -1, 1, -1, 0, 1, -1, 0)[case]
        bumps = (0.0, 0.0, 0.0008, 0.0008, 0.0015, 0.0015, 0.0003, 0.002)[case]
        pos, tris, cn = fold_mesh(rng, int(rng.integers(5, 13)), fold, bumps)
        master = make_master(rng, pos, tris, cn, holes=0.02 if case % 2 else 0.0,
                             density=(3000.0, 12000.0, 30000.0)[case % 3])
        W = H = int(rng.choice([64, 96]))
        uvpx = target_uv(rng, pos, tris, W, H, stack=case % 3 == 2)
        ctx = core.copy_context(pos, tris, uvpx, master, core.K_MIN, core.K_MAX)
        width = (0.0005, 0.0015, 0.004)[case % 3]
        sc = core.soften_context(pos, tris, uvpx, ctx, width, cn=None)
        assert sc is not None, case
        n_convex += int(sc['convex'].sum())
        n_concave += int((~sc['convex']).sum())
        most_cand = max(most_cand, int(np.diff(sc['start']).max()))
        paged, arrays = paged_copy(master, folder, 4 * core.PAGE_TILE * core.PAGE_TILE * 6)
        try:
            for mst, label in ((master, 'whole'), (paged, 'paged')):
                for scos in (core.SURFACE_COS, None):
                    # direct: points on random triangles, values random
                    n = 6000
                    t = rng.integers(0, len(tris), n)
                    b = rng.dirichlet((1, 1, 1), n)
                    if case % 2:
                        b = rng.uniform(-0.05, 1.05, (n, 3))  # also just off the triangles
                    p3 = np.einsum('nk,nkd->nd', b, pos[tris[t]])
                    vals = rng.uniform(0, 1, n)
                    prep = nat.prepare(mst, (core.PagedArray, core._PagedView))
                    ref, n_ref = nat.soften(prep, ctx['tri_normal'], scos, scos is not None, sc, core.SURFACE_COS, t,
                                            p3, vals, 1)
                    direct = (ref, n_ref)
                    for threads in THREADS_ALL:
                        got, n_got = nat.soften(prep, ctx['tri_normal'], scos, scos is not None, sc,
                                                core.SURFACE_COS, t, p3, vals, threads)
                        assert same_bits(ref, got) and n_ref == n_got, \
                            (case, label, scos, threads, int((bits(ref) != bits(got)).sum()), n_ref, n_got)
                    n_direct += n
                    n_changed += n_ref
                    # inside copy_master: the inside and the padding pixels softened
                    kw = dict(padding=4, outside_mode='tri', kmax=core.K_MAX, surface_cos=scos, ctx=ctx, soften=sc)
                    tisl = np.zeros(len(tris), np.int64)
                    ref = core.copy_master(pos, tris, uvpx, tisl, mst, (0, 0, W, H), core.K_MIN, threads=1, **kw)
                    REF.check(f'soften/{case}/{label}/{"surface" if scos is not None else "plain"}', direct,
                              *copy_values(ref))
                    for threads in THREADS_ALL:
                        got = core.copy_master(pos, tris, uvpx, tisl, mst, (0, 0, W, H), core.K_MIN,
                                               threads=threads, **kw)
                        assert got[1]['copy'] == 'native'
                        assert same_bits(ref[0], got[0]), (case, label, scos, threads)
                        assert ref[1]['softened_px'] == got[1]['softened_px'], (case, label, scos, threads)
                        for x, y in zip(ref[2:], got[2:]):
                            assert np.array_equal(x, y)
                    n_copy_px += int((ref[0] >= 0).sum())
                    n_soft_px += ref[1]['softened_px']
        finally:
            for a in arrays:
                a.close()
    assert n_convex and n_concave and n_changed and n_soft_px
    print(f'PASS: soften ({n_convex} convex and {n_concave} concave folds, up to {most_cand} candidate edges per '
          f'triangle, candidates by {kdt}; {n_direct} points called directly, {n_changed} changed; copy_master '
          f'{n_copy_px} px, {n_soft_px} softened; whole and paged, surface-aware and plain read: as recorded, '
          f'bit-identical at {THREADS_ALL} threads)')


# ---------------------------------------------------------------------------------------------------------------------
# The bake's post-processing (bake-post-native journal, interface version 5): compose_block and the .ao.map writer
# ---------------------------------------------------------------------------------------------------------------------

def compose_master(rng, case):
    """A master's layout (build_master, corner_pairs) and a bake of it as the runner's rule fills it: the core
    triangles' pixel centres, then the skirt's inside the rectangles; smooth values with noise, some corner pixels
    brighter than their inward pixel (decision 57), some baked pixels dropped (holes for the nearest fill) and, in some
    cases, stray baked pixels outside the rectangles. Returns (m, M16, baked)."""
    kind = case % 4
    if kind == 3:
        pos, tris, cn = fold_mesh(rng, int(rng.integers(4, 10)), 1, 0.0008)  # concave folds: corner pairs
    else:
        pos, tris, cn = height_mesh(rng, n=int(rng.integers(3, 12)), crease=kind != 1)
    density = float(rng.choice([1500.0, 4000.0, 9000.0, 16000.0]))
    m = core.build_master(pos, tris, cn, density, gutter=core.GUTTER, order=core.ORDER, mirror_open=core.MIRROR_OPEN,
                          fold_split=core.FOLD_SPLIT)
    m['corner_pairs'] = core.corner_pairs(m, pos, tris)
    if case % 7 == 5:  # no skirt
        m['skirt_pos'] = np.zeros((0, 3, 3))
        m['skirt_uv'] = np.zeros((0, 3, 2))
        m['skirt_src'] = np.zeros(0, np.int64)
    if case % 9 == 4:
        m['corner_pairs'] = None
    W, H = m['W'], m['H']
    own, _c = core.rasterize_ids(m['muv'][m['core_tris']], W, H)
    cm = own >= 0
    baked = cm.copy()
    if len(m['skirt_pos']):
        sown, _c = core.rasterize_ids(m['skirt_uv'], W, H)
        baked |= (~cm) & (sown >= 0) & (core.rect_window(m['rects'], 0, 0, W, H) >= 0)
    ys, xs = np.mgrid[0:H, 0:W]
    v = 32768 + 20000 * np.sin(xs / 7.0) * np.cos(ys / 5.0) + rng.normal(0, 400, (H, W))
    M16 = np.clip(np.round(v), 0, 65535).astype(np.uint16)
    if m['corner_pairs'] is not None and len(m['corner_pairs'][0]):
        cy, cx, iy, ix = m['corner_pairs']
        pick = rng.uniform(0, 1, len(cy)) < 0.5
        M16[cy[pick], cx[pick]] = np.minimum(65535, M16[iy[pick], ix[pick]].astype(np.int64)
                                             + rng.choice([500, 1310, 1311, 6000], int(pick.sum())))
    baked &= rng.uniform(0, 1, (H, W)) > rng.choice([0.0, 0.05, 0.3])
    if case % 5 == 2:
        baked |= rng.uniform(0, 1, (H, W)) < 0.002
    return m, M16, baked


def same_compose(a, b):
    """(counts, values, filled, face) equal, dtypes too, the counts' keys in the same order."""
    return (list(a[0].items()) == list(b[0].items()) and all(np.array_equal(x, y) and x.dtype == y.dtype
                                                             for x, y in zip(a[1:], b[1:])))


def test_compose(rng):
    """fss_ao_compose_block through compose_block, compose_whole and bake_paged, as recorded and the same at 1, 12 and
    os.cpu_count() threads: rectangles at window edges, corner pairs, skirt faces, empty windows, windows of 1 px,
    halos clamped at the master's edges, no skirt, no corner pairs, stray baked pixels."""
    n_masters = n_blocks = n_px = n_corner = n_fill = n_skirt = n_one = n_empty = 0
    for case in range(36):
        m, M16, baked = compose_master(rng, case)
        H, W = M16.shape
        n_masters += 1
        n_skirt += int(len(m['skirt_pos']) > 0)
        window = int(rng.choice([2048, 64, 37, 9]))
        ref = core.compose_whole(m, M16, baked, window=window, threads=1)
        parts = [ref]  # the reference values of this master: compose_whole, the blocks, bake_paged's rows
        for threads in THREADS_ALL:
            got = core.compose_whole(m, M16, baked, window=window, threads=threads)
            assert same_compose(ref, got), (case, window, threads, ref[0], got[0])
        n_px += W * H
        n_corner += ref[0].get('corner_px', 0)
        n_fill += ref[0].get('nearest_fill_px', 0)
        layout = core.compose_layout(m)
        for b in range(24):  # windows anywhere: at the edges, 1 px, empty, larger than the master's halo
            w = int(rng.integers(1, min(W, 90) + 1)) if b % 4 else 1
            h = int(rng.integers(1, min(H, 90) + 1)) if b % 3 else 1
            x0 = int(rng.choice([0, W - w, int(rng.integers(0, W - w + 1))]))
            y0 = int(rng.choice([0, H - h, int(rng.integers(0, H - h + 1))]))
            halo = int(rng.choice([core.FILL, 0, 3, 20]))
            ex0, ey0 = max(0, x0 - halo), max(0, y0 - halo)
            ex1, ey1 = min(W, x0 + w + halo), min(H, y0 + h + halo)
            Me, Be = M16[ey0:ey1, ex0:ex1], baked[ey0:ey1, ex0:ex1]
            if b == 23:  # an empty block: nothing baked
                Be = np.zeros_like(Be)
            r = core.compose_block(m, Me, Be, ex0, ey0, (x0, y0, w, h), threads=1)
            parts.append(r)
            for threads in THREADS_ALL:
                g = core.compose_block(m, Me, Be, ex0, ey0, (x0, y0, w, h), threads=threads, layout=layout)
                assert same_compose(r, g), (case, b, (x0, y0, w, h), threads, r[0], g[0])
            n_blocks += 1
            n_one += int(w == 1 or h == 1)
            n_empty += int(not Be.any())
        # bake_paged as the runner calls it (the strips' rows into write_rows), several windows per strip
        old = core.COMPOSE_WINDOW, core.COMPOSE_STRIP
        core.COMPOSE_WINDOW, core.COMPOSE_STRIP = int(rng.choice([2048, 41, 23])), int(rng.choice([256, 30, 13]))
        try:
            tile = int(rng.choice([16, 40, 64, 4096]))
            outs = []
            for threads in THREADS_ALL:
                rows_v, rows_c = [], []

                def bake_tile(i, rect, win, bk):
                    x0, y0, w, h = rect
                    win[:] = M16[y0:y0 + h, x0:x0 + w]
                    bk[:] = baked[y0:y0 + h, x0:x0 + w]
                    yield i

                def write_rows(v, c):
                    rows_v.append(np.array(v))
                    rows_c.append(np.array(c))
                counts = {}
                for _ in core.bake_paged(m, tile, bake_tile, write_rows, counts, threads=threads):
                    pass
                outs.append((list(counts.items()), np.concatenate(rows_v), np.concatenate(rows_c)))
            for o in outs[1:]:
                assert o[0] == outs[0][0] and np.array_equal(o[1], outs[0][1]) and np.array_equal(o[2], outs[0][2]), \
                    (case, tile, core.COMPOSE_WINDOW, core.COMPOSE_STRIP)
            assert outs[0][1].shape == (H, W)
            parts.append(outs[0])
            REF.check(f'compose/{case:02d}', *parts)
        finally:
            core.COMPOSE_WINDOW, core.COMPOSE_STRIP = old
    assert n_corner and n_fill and n_one and n_empty
    print(f'PASS: compose ({n_masters} masters, {n_px} px, {n_skirt} with a skirt, compose_whole in windows of 9 to '
          f'2048 px: {n_corner} corner px, {n_fill} px filled; {n_blocks} blocks at the edges, {n_one} of 1 px rows or '
          f'columns, {n_empty} empty, halos 0 to 20 px clamped; bake_paged in tiles of 16 to 4096 px with strips of 13 '
          f'to 256 rows and windows of 23 to 2048 px: values, filled flags, faces, codes and counts as recorded, the '
          f'same at {THREADS_ALL} threads)')


MAP_SIZES = [(1, 1), (1, 700), (700, 1), (255, 257), (1300, 1100), (3000, 900)]


def test_map_writer(rng, folder):
    """ao_bake_copy.MapWriter: the recorded bytes for random, smooth and real-looking codes, the same for any blocking
    of the rows (negative strides among them), at 1, 2, 12 and os.cpu_count() threads; the errors."""
    n_files = n_bytes = 0
    for (W, H) in MAP_SIZES:
        for kind in ('random', 'runs', 'zeros'):
            if kind == 'random':
                codes = rng.integers(-2 ** 31, 2 ** 31, (H, W)).astype(np.int32)
            elif kind == 'runs':
                face = np.repeat(rng.integers(-1, 5000, (H, max(1, W // 37) + 1)), 37, axis=1)[:, :W]
                codes = core.map_code(face, rng.uniform(0, 1, (H, W)) < 0.7)
            else:
                codes = np.zeros((H, W), np.int32)
            ref = os.path.join(folder, f'ref_{W}_{H}_{kind}.ao.map')
            w = nat.MapWriter(ref, W, H, level=1, threads=1)
            for top in range(0, H, 256):
                w.write(codes[top:top + 256])
            w.close()
            want = file_bytes(ref)
            REF.check(f'map/{W}x{H}/{kind}', want)
            for threads in (1, 2, 12, os.cpu_count() or 2):
                for blocking in ('one', 'rows', 'random', 'flipped'):
                    path = os.path.join(folder, f'map_{W}_{H}_{kind}_{threads}_{blocking}.ao.map')
                    w = nat.MapWriter(path, W, H, level=1, threads=threads)
                    if blocking == 'one':
                        w.write(codes)
                    elif blocking == 'rows':
                        for r in range(H):
                            w.write(codes[r:r + 1])
                    elif blocking == 'random':
                        top = 0
                        while top < H:
                            n = int(rng.integers(1, 300))
                            w.write(codes[top:top + n].astype(np.int64) if n % 5 == 0 else codes[top:top + n])
                            top += n
                    else:  # as bake_paged hands them: a strip composed bottom up, written flipped (negative stride)
                        for top in range(0, H, 77):
                            strip = np.ascontiguousarray(codes[top:top + 77][::-1])
                            w.write(strip[::-1])
                    w.close()
                    assert file_bytes(path) == want, (W, H, kind, threads, blocking)
                    assert w.map_stats['file_bytes'] == len(want) and w.map_stats['threads'] == int(threads >= 2)
                    os.remove(path)
                    n_files += 1
            n_bytes += len(want)
            # read back by map_rows
            mW, mH, gen = core.map_rows(ref)
            back = np.concatenate(list(gen))
            assert (mW, mH) == (W, H) and np.array_equal(back, codes)
            os.remove(ref)
    # errors: a missing folder, rows missing at close, too many rows, abort: an OSError naming the file, no file left
    W, H = 300, 200
    codes = rng.integers(0, 1000, (H, W)).astype(np.int32)
    bad = os.path.join(folder, 'missing', 'x.ao.map')
    try:
        nat.MapWriter(bad, W, H)
        raise AssertionError('a map in a missing folder')
    except nat.MapError as exc:
        assert 'x.ao.map' in str(exc) and 'not created' in str(exc), exc
        assert isinstance(exc, OSError)
    msgs = []
    for threads in (1, 12):
        p = os.path.join(folder, f'short_{threads}.ao.map')
        w = nat.MapWriter(p, W, H, threads=threads)
        w.write(codes[:50])
        try:
            w.close()
            raise AssertionError('a map with rows missing')
        except nat.MapError as exc:
            assert '50 of 200 rows' in str(exc) and 'short_' in str(exc), exc
            msgs.append(str(exc))
        assert not os.path.exists(p)
        p = os.path.join(folder, f'long_{threads}.ao.map')
        w = nat.MapWriter(p, W, H, threads=threads)
        w.write(codes)
        try:
            w.write(codes[:1])
            raise AssertionError('a map with a row too many')
        except nat.MapError as exc:
            assert '201 rows handed in' in str(exc), exc
        w.abort()
        assert not os.path.exists(p)
        p = os.path.join(folder, f'abort_{threads}.ao.map')
        w = nat.MapWriter(p, W, H, threads=threads)
        w.write(codes[:120])
        w.abort()
        assert not os.path.exists(p)
    print(f'PASS: map writer ({n_files} files of {len(MAP_SIZES)} sizes, 1 x 1 to 3000 x 900, random, run and zero '
          f'codes, written whole, row by row, in random blocks and flipped, at 1, 2, 12 and {os.cpu_count()} threads: '
          f'the recorded bytes ({n_bytes} bytes); errors: "{msgs[0]}", a missing folder, a row too many, abort, no file '
          f'left)')


# ---------------------------------------------------------------------------------------------------------------------
# PNG files (Session 7, decision 4): the C++ writer and reader
# ---------------------------------------------------------------------------------------------------------------------

PNG_SIZES = [(1, 1), (1, 700), (700, 1), (255, 257), (513, 300), (1300, 1100)]
BLENDER = os.environ.get('FSS_TEST_BLENDER', r'G:\e-jets-e2\tools\blender\blender.exe')
REAL_TEXTURES = [r'G:\e-jets-e2\assets\visual\texture\WINDSHIELD_WIPER_MASK.png',  # 16-bit RGBA, filters 0 to 4
                 r'G:\e-jets-e2\assets\visual\texture\Insects_Helico_Windshield_mask.png',  # 16-bit grey, Paeth
                 r'G:\e-jets-e2\assets\visual\texture\Checklist_E1_albd.png']  # 8-bit RGBA, Average and Paeth
# Blender's read of PNG files (a background Blender, Non-Color, channels packed): the md5 of each file's values as
# (H, W, C) uint16 in the file's depth, row 0 at the bottom
BLENDER_DECODE = r'''
import bpy, hashlib, json, sys
import numpy as np
args = sys.argv[sys.argv.index('--') + 1:]
with open(args[0]) as f:
    items = json.load(f)
out = {}
for path, w, h, bits, ct in items:
    image = bpy.data.images.load(path, check_existing=False)
    try:
        image.colorspace_settings.name = 'Non-Color'
        image.alpha_mode = 'CHANNEL_PACKED'
        buf = np.empty(w * h * 4, np.float32)
        image.pixels.foreach_get(buf)
    finally:
        bpy.data.images.remove(image)
    top = 65535 if bits == 16 else 255
    v = np.floor(buf.reshape(h, w, 4).astype(np.float64) * top + 0.5).astype(np.uint16)
    v = np.ascontiguousarray(v[:, :, {0: [0], 2: [0, 1, 2], 4: [0, 3], 6: [0, 1, 2, 3]}[ct]])
    out[path] = hashlib.md5(v.tobytes()).hexdigest()
with open(args[1], 'w') as f:
    json.dump(out, f)
'''


def md5_of(values):
    v = np.asarray(values, np.uint16)
    v = v if v.ndim == 3 else v[:, :, None]
    return hashlib.md5(np.ascontiguousarray(v).tobytes()).hexdigest()


def blender_md5s(folder, items):
    """{path: md5 of Blender's values} for items [(path, w, h, bits, colour type)]: one background Blender (the
    harness's cap holds for it), started in the scratch folder."""
    lst, res = os.path.join(folder, 'blender_items.json'), os.path.join(folder, 'blender_md5.json')
    with open(lst, 'w') as f:
        json.dump([[str(p), int(w), int(h), int(b), int(c)] for p, w, h, b, c in items], f)
    t0 = time.time()
    run = subprocess.run([BLENDER, '-b', '--factory-startup', '--python-exit-code', '1', '--python-expr',
                          BLENDER_DECODE, '--', lst, res], cwd=folder, capture_output=True, text=True)
    assert run.returncode == 0 and os.path.isfile(res), (run.returncode, run.stdout[-2000:], run.stderr[-2000:])
    with open(res) as f:
        got = json.load(f)
    os.remove(lst)
    os.remove(res)
    return got, time.time() - t0


def png_values(rng, W, H, C, bits, smooth):
    """(H, W, C) uint16 values in the depth's range: random, or smooth gradients with flat areas (as a baked AO)."""
    top = 65535 if bits == 16 else 255
    if not smooth:
        v = rng.integers(0, top + 1, (H, W, C))
    else:
        y, x = np.mgrid[0:H, 0:W]
        v = np.empty((H, W, C))
        for c in range(C):
            v[:, :, c] = 0.5 + 0.4 * np.sin(x / (9.0 + 3 * c)) * np.cos(y / (13.0 + c))
        v[(x // 41 + y // 23) % 4 == 0] = 1.0
        v = np.rint(np.clip(v, 0, 1) * top)
    v = v.astype(np.uint16)
    v[0, 0] = 0
    v[-1, -1] = top
    return v


def write_cpp(path, values, bits, threads, rows):
    """values (H, W, C), row 0 at the bottom, written by the C++ writer `rows` rows at a time from the top (rows 0:
    blocks of random sizes)."""
    H, W, C = values.shape
    w = nat.PngWriter(path, W, H, bits, C, threads)
    try:
        top, k = 0, 0
        while top < H:
            n = rows if rows else int(1 + (k * 7919) % 97)
            n = min(n, H - top)
            block = values[H - top - n:H - top][::-1]
            w.write(block[:, :, 0] if C == 1 and k % 2 else block)  # (n, W) and (n, W, 1) both taken
            top += n
            k += 1
        w.close()
    except BaseException:
        w.abort()
        raise
    return w.png_stats


def with_threads(n):
    """ao_bake_copy.THREADS raised for a test at n threads (threads_of caps at THREADS); returns the old value."""
    old = nat.THREADS
    nat.THREADS = max(old, n)
    return old


def cpp_read(path):
    """The C++ reader's values at 1 thread, (H, W, C), row 0 at the bottom (the header from png_info)."""
    w, h, bits, ct, _il = core.png_info(path)
    return nat.read_png(path, w, h, core.CHANNELS[ct], bits, 1)[0]


def test_png_write(rng, folder):
    cpus = os.cpu_count() or 1
    n_cfg = n_files = 0
    sizes = []
    blender_items, expect = [], {}
    t_cpp = 0.0
    for k, (W, H) in enumerate(PNG_SIZES):
        for C in (1, 2, 3, 4):
            for bits in (8, 16):
                smooth = (k + C + bits) % 2 == 0
                vals = png_values(rng, W, H, C, bits, smooth)
                stem = os.path.join(folder, f'w{k}_{C}_{bits}')
                ref = None
                for threads in (1, 12, cpus):
                    for kb, rows in enumerate((1, 7, 256, H, 0)):
                        p = f'{stem}_{threads}_{kb}.png'
                        old = with_threads(threads)
                        try:
                            t0 = time.time()
                            st = write_cpp(p, vals, bits, threads, rows)
                            t_cpp += time.time() - t0
                        finally:
                            nat.THREADS = old
                        assert st['threads'] == min(threads, max(1, -(-st['raw_bytes'] // (512 << 10)))), st
                        with open(p, 'rb') as f:
                            data = f.read()
                        if ref is None:
                            ref = (p, data)
                        else:
                            assert data == ref[1], (W, H, C, bits, threads, rows)
                            os.remove(p)
                        n_files += 1
                p = ref[0]
                # decoded by the C++ reader (1, 12 and all threads): the values written, as recorded
                REF.check(f'png_write/{k}/{C}/{bits}', cpp_read(p))
                for threads in (1, 12, cpus):
                    old = with_threads(threads)
                    try:
                        got, st = nat.read_png(p, W, H, C, bits, threads)
                    finally:
                        nat.THREADS = old
                    assert np.array_equal(got, vals), (W, H, C, bits, threads, 'C++ reader')
                    assert st['threads'] == (2 if threads > 1 else 1), st
                ct = core.COLOUR_TYPE[C]
                blender_items.append((p, W, H, bits, ct))
                expect[p] = md5_of(vals)
                # write_png_int (the add-on's whole-image writer, through png_writer): the same bytes
                pp = f'{stem}_whole.png'
                core.write_png_int(pp, vals if C > 1 else vals[:, :, 0], bits)
                assert file_bytes(pp) == ref[1], (W, H, C, bits, 'write_png_int')
                sizes.append(os.path.getsize(p))
                os.remove(pp)
                n_cfg += 1
    got, t_bl = blender_md5s(folder, blender_items)
    bad = [p for p in expect if got.get(str(p)) != expect[p]]
    assert not bad, bad[:5]
    for p, *_r in blender_items:
        os.remove(p)
    print(f'PASS: png write ({n_cfg} images of {PNG_SIZES[0]} to {PNG_SIZES[-1]} px, 1 to 4 channels, 8 and 16 bits, '
          f'random and smooth: {n_files} files of the C++ writer at 1, 12 and {cpus} threads and 5 row blockings, '
          f'byte-identical per image, and write_png_int\'s the same; each decoded to the rows handed in (as recorded) '
          f'by the C++ reader at 1, 12 and {cpus} threads and by Blender ({len(blender_items)} files, {t_bl:.1f} s); '
          f'{sum(sizes)} bytes; {t_cpp:.1f} s for {n_files} writes)')


def filter_rows(raw, bpp, kinds):
    """raw (H, n) uint8 unfiltered rows from the top; kinds (H,) filter types: the filtered rows (H, n) (numpy)."""
    raw = raw.astype(np.int32)
    prev = np.zeros_like(raw)
    prev[1:] = raw[:-1]
    a = np.zeros_like(raw)
    a[:, bpp:] = raw[:, :-bpp] if bpp < raw.shape[1] else 0
    c = np.zeros_like(raw)
    c[:, bpp:] = prev[:, :-bpp] if bpp < raw.shape[1] else 0
    b = prev
    p = a + b - c
    pa, pb, pc = np.abs(p - a), np.abs(p - b), np.abs(p - c)
    pred = np.where((pa <= pb) & (pa <= pc), a, np.where(pb <= pc, b, c))
    out = np.stack([raw, raw - a, raw - b, raw - (a + b) // 2, raw - pred])  # (5, H, n)
    return (out[np.asarray(kinds), np.arange(raw.shape[0])] % 256).astype(np.uint8)


def unfilter_slow(stream, h, n, bpp):
    """The PNG unfilter byte by byte (the specification's loop), to check filter_rows on small images."""
    rows, prev = [], bytearray(n)
    for y in range(h):
        kind = stream[y * (n + 1)]
        line = bytearray(stream[y * (n + 1) + 1:(y + 1) * (n + 1)])
        for i in range(n):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if kind == 1:
                line[i] = (line[i] + a) & 0xFF
            elif kind == 2:
                line[i] = (line[i] + b) & 0xFF
            elif kind == 3:
                line[i] = (line[i] + (a + b) // 2) & 0xFF
            elif kind == 4:
                q = a + b - c
                qa, qb, qc = abs(q - a), abs(q - b), abs(q - c)
                line[i] = (line[i] + (a if qa <= qb and qa <= qc else b if qb <= qc else c)) & 0xFF
        rows.append(bytes(line))
        prev = line
    return b''.join(rows)


def chunk(tag, data):
    """A PNG chunk: length, tag, data, CRC."""
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)


def write_filtered(path, vals, bits, kinds, rng, extra=True):
    """A PNG of vals (H, W, C), row 0 at the bottom, with filter kinds[y] on file row y; the zlib stream (Python's
    zlib) cut into IDAT chunks of random sizes (an empty one among them), an ancillary chunk before them. Returns the
    filtered stream."""
    H, W, C = vals.shape
    bpp = C * bits // 8
    top_first = vals[::-1]
    raw = np.ascontiguousarray(top_first.astype('>u2' if bits == 16 else np.uint8)).view(np.uint8).reshape(H, -1)
    f = filter_rows(raw, bpp, kinds)
    stream = np.concatenate([np.asarray(kinds, np.uint8)[:, None], f], axis=1).tobytes()
    z = zlib.compress(stream, 1)
    assert zlib.decompress(z) == stream
    parts, at = [], 0
    while at < len(z):
        n = int(rng.integers(1, 70000))
        parts.append(z[at:at + n])
        at += n
    parts.insert(min(1, len(parts)), b'')
    data = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, bits, core.COLOUR_TYPE[C], 0, 0, 0))
    if extra:
        data += chunk(b'tEXt', b'Comment\x00a chunk the readers skip')
    data += b''.join(chunk(b'IDAT', p) for p in parts) + chunk(b'IEND', b'')
    with open(path, 'wb') as fh:
        fh.write(data)
    return stream, raw


def test_png_read(rng, folder):
    cpus = os.cpu_count() or 1
    n_files = n_slow = n_ref = 0
    blender_items, expect = [], {}
    for k, (W, H) in enumerate([(1, 1), (3, 50), (64, 64), (255, 257), (700, 9), (1300, 1100)]):
        for C in (1, 2, 3, 4):
            for bits in (8, 16):
                vals = png_values(rng, W, H, C, bits, (k + C) % 2 == 0)
                bpp = C * bits // 8
                for kind in ('0', '1', '2', '3', '4', 'mixed'):
                    kinds = rng.integers(0, 5, H) if kind == 'mixed' else np.full(H, int(kind))
                    p = os.path.join(folder, f'r{k}_{C}_{bits}_{kind}.png')
                    stream, raw = write_filtered(p, vals, bits, kinds, rng)
                    if W * H * bpp <= 64 * 64 * 8:  # the numpy filter checked by the specification's loop
                        assert unfilter_slow(stream, H, W * bpp, bpp) == raw.tobytes(), (W, H, C, bits, kind)
                        n_slow += 1
                    for threads in (1, 12, cpus):
                        old = with_threads(threads)
                        try:
                            got, _st = nat.read_png(p, W, H, C, bits, threads)
                        finally:
                            nat.THREADS = old
                        assert np.array_equal(got, vals), (W, H, C, bits, kind, threads)
                    how = {}
                    v, b, ct = core.read_png(p, how=how)
                    assert how['read'] == 'C++ (2 threads)' and b == bits and np.array_equal(
                        v if v.ndim == 3 else v[:, :, None], vals), how
                    if kind in ('0', '1', '2'):  # the files the Python reader decoded: as recorded
                        REF.check(f'png_read/{k}/{C}/{bits}/{kind}', cpp_read(p))
                        n_ref += 1
                    if kind in ('3', '4', 'mixed') and k in (2, 3):
                        blender_items.append((p, W, H, bits, core.COLOUR_TYPE[C]))
                        expect[p] = md5_of(vals)
                    n_files += 1
    # real textures with Average or Paeth rows (read from G:\e-jets-e2, never written)
    real = []
    for p in REAL_TEXTURES:
        if not os.path.isfile(p):
            print(f'  real texture missing: {p}')
            continue
        w, h, bits, ct, il = core.png_info(p)
        t0 = time.time()
        got, st = nat.read_png(p, w, h, core.CHANNELS[ct], bits, 12)
        dt = time.time() - t0
        blender_items.append((p, w, h, bits, ct))
        expect[p] = md5_of(got)
        real.append(f'{os.path.basename(p)} {w} x {h} {bits}-bit colour type {ct}: C++ {dt:.2f} s')
    assert real, 'no real texture found'
    got, t_bl = blender_md5s(folder, blender_items)
    bad = [p for p in expect if got.get(str(p)) != expect[p]]
    assert not bad, bad
    for f in os.listdir(folder):
        if f.startswith('r') and f.endswith('.png'):
            os.remove(os.path.join(folder, f))
    print(f'PASS: png read ({n_files} files with filters None, Sub, Up, Average, Paeth and mixed, 1 to 4 channels, '
          f'8 and 16 bits, several IDAT chunks (an empty one) and a tEXt chunk: the C++ reader at 1, 12 and {cpus} '
          f'threads gives the values written; the numpy filter checked by the byte loop on {n_slow}; {n_ref} files '
          f'(None, Sub, Up) as recorded; {len(blender_items)} files equal to Blender\'s read ({t_bl:.1f} s), among '
          f'them the real textures: ' + '; '.join(real) + ')')


def expect_png_error(fn, words, cls=None):
    try:
        fn()
    except OSError as exc:
        assert isinstance(exc, cls or nat.PngError), type(exc)
        assert all(w in str(exc) for w in words), (str(exc), words)
        return str(exc)
    raise AssertionError(f'no error ({words})')


def test_png_errors(rng, folder):
    msgs = {}
    W, H = 300, 200
    vals = png_values(rng, W, H, 3, 16, False)
    good = os.path.join(folder, 'e_good.png')
    write_cpp(good, vals, 16, 12, 64)
    with open(good, 'rb') as f:
        data = f.read()

    def variant(name, d):
        p = os.path.join(folder, name)
        with open(p, 'wb') as f:
            f.write(d)
        return p
    # the reader: truncated, corrupt, an unknown colour type, a palette, interlace, a bad filter type
    p = variant('e_cut.png', data[:len(data) // 2])
    msgs['truncated'] = expect_png_error(lambda: core.read_png(p), ['e_cut.png', f'of {H} rows'])
    d = bytearray(data)
    for i in range(len(d) // 2, len(d) // 2 + 64):
        d[i] ^= 0x5A
    p = variant('e_corrupt.png', bytes(d))
    msgs['corrupt'] = expect_png_error(lambda: core.read_png(p), ['e_corrupt.png', 'corrupt'])

    def header(ct=2, bits=16, il=0):
        ihdr = struct.pack('>IIBBBBB', W, H, bits, ct, 0, 0, il)
        return data[:8] + chunk(b'IHDR', ihdr) + data[33:]
    for name, kw in (('e_ct5.png', dict(ct=5)), ('e_palette.png', dict(ct=3, bits=8)),
                     ('e_interlace.png', dict(il=1)), ('e_bits4.png', dict(bits=4, ct=0))):
        p = variant(name, header(**kw))
        msgs[name] = expect_png_error(lambda: nat.read_png(p, W, H, 3, 16, 12), [name, 'not read here'],
                                      nat.PngUnsupported)
        try:  # read_png leaves these to Blender (Apply's read_texture)
            core.read_png(p)
        except core.PngNotDecoded:
            pass
        else:
            raise AssertionError(name)
    stream = bytearray(zlib.decompress(b''.join(
        data[i + 8:i + 8 + struct.unpack('>I', data[i:i + 4])[0]] for i in idat_offsets(data))))
    stream[(1 + W * 6) * 5] = 7  # row 5: filter type 7
    p = variant('e_filter.png', data[:33] + chunk(b'IDAT', zlib.compress(bytes(stream))) + chunk(b'IEND', b''))
    msgs['filter type'] = expect_png_error(lambda: core.read_png(p), ['e_filter.png', 'filter type 7'])
    msgs['missing file'] = expect_png_error(lambda: nat.read_png(os.path.join(folder, 'none.png'), W, H, 3, 16, 1),
                                            ['none.png', 'not opened'])
    # the writer: a folder that does not exist, a full disk, rows missing, an abort: nothing left
    bad = os.path.join(folder, 'missing_folder', 'e_w.png')
    msgs['missing folder'] = expect_png_error(lambda: nat.PngWriter(bad, W, H, 16, 3, 12), ['e_w.png', 'not created'])
    big = png_values(rng, 1000, 600, 3, 16, False)  # 3.6 MB of rows: 7 blocks
    for threads in (1, 12):
        p = os.path.join(folder, f'e_full_{threads}.png')
        w = nat.PngWriter(p, 1000, 600, 16, 3, threads)
        w.test_limit(1000000)  # as a disk that is full after 1,000,000 bytes

        def full():
            try:
                for top in range(0, 600, 20):
                    w.write(big[600 - top - 20:600 - top][::-1])
                w.close()
            except BaseException:
                w.abort()
                raise
        msgs[f'full disk {threads}'] = expect_png_error(full, [f'e_full_{threads}.png', 'not written', 'Windows error 112'])
        assert not os.path.exists(p), p
    p = os.path.join(folder, 'e_rows.png')
    w = nat.PngWriter(p, W, H, 16, 3, 12)
    w.write(vals[H - 50:][::-1])
    msgs['rows missing'] = expect_png_error(w.close, ['e_rows.png', f'50 of {H} rows'])
    assert not os.path.exists(p)
    p = os.path.join(folder, 'e_abort.png')
    w = nat.PngWriter(p, W, H, 16, 3, 12)
    w.write(vals[H - 50:][::-1])
    w.abort()
    assert not os.path.exists(p)
    left = [f for f in os.listdir(folder) if f.startswith(('e_w', 'e_full', 'e_rows', 'e_abort'))]
    assert not left and not os.path.exists(os.path.dirname(bad)), left
    for f in os.listdir(folder):
        if f.startswith('e_'):
            os.remove(os.path.join(folder, f))
    print('PASS: png errors (each an OSError naming the file; the writer leaves no file): '
          + '; '.join(f'{k}: {v}' for k, v in msgs.items()))


def idat_offsets(data):
    pos, out = 8, []
    while pos < len(data):
        n, tag = struct.unpack('>I4s', data[pos:pos + 8])
        if tag == b'IDAT':
            out.append(pos)
        pos += 12 + n
    return out


def test_threads(rng, opening, png):
    """Decision 5: Threads 0 is Auto, half the PC's logical processors and at least 2; a number is capped at the
    logical processors; the DLL takes more than 64 threads with the same bytes."""
    lib = core.jxl()
    cpus = os.cpu_count() or 2
    for mod in (nat, lib):
        assert mod.CPUS == cpus and mod.THREADS == max(2, cpus // 2), (mod.__name__, mod.CPUS, mod.THREADS)
    old = (nat.CPUS, nat.THREADS, lib.CPUS, lib.THREADS)
    rows = []
    try:
        for n in (1, 2, 3, 4, 8, 24, 128):
            for mod in (nat, lib):
                mod.CPUS, mod.THREADS = n, max(2, n // 2)
                got = (mod.threads_of(0), mod.threads_of(None), mod.threads_of(1), mod.threads_of(10 ** 6))
                assert got == (max(2, n // 2), max(2, n // 2), 1, max(n, 2)), (mod.__name__, n, got)
            rows.append(f'{n}: Auto {max(2, n // 2)}')
        nat.CPUS = lib.CPUS = 128  # as on a PC of 128 logical processors
        stem, kind = 'open1', 'ao'
        ref = page_bytes(opening, stem, kind, 12)[0]
        got, how, _img, _st = page_bytes(opening, stem, kind, 100)
        assert how == 'C++ (100 threads)' and got == ref, how
        W, H = 700, 520
        img = rng.integers(0, 65536, (H, W, 3)).astype(np.uint16)
        files = []
        for threads in (1, 100):
            path = os.path.join(png, f'threads_{threads}.png')
            w = nat.PngWriter(path, W, H, 16, 3, threads)
            w.write(img)
            w.close()
            files.append(file_bytes(path))
        assert files[0] == files[1]
    finally:
        nat.CPUS, nat.THREADS, lib.CPUS, lib.THREADS = old
    print(f"PASS: threads (this PC: {cpus} logical processors, Auto {max(2, cpus // 2)}; {', '.join(rows)}; "
          f"a number capped at the logical processors; the opening and the PNG writer at 100 threads byte-identical)")


def file_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def test_scene_rule():
    """Bake-post-native journal Session 5 (interface version 6): Refresh's scene-rule geometry and mesh hash in C++
    against the values the Python code gave on the seeded cases of tests/ao_scene_rule_cases.py (recorded in
    tests/data/ao_scene_rule_reference.json before it was removed), at 1, 12 and all threads: the own boxes
    (oriented_boxes_at) and their gaps (oriented_gaps) bit for bit, moves_against's booleans, near's occluder lists and
    gaps (bit for bit; queries at a gap exactly kept, just under it dropped) and mesh_hash's digests (with the CPU's
    SHA instructions and without)."""
    import ao_scene_rule_cases as cases
    from ao_native_reference import digest
    from ao_scene_rule_reference import load
    want = load('synthetic')
    assert want and all(len(want[k]) for k in ('boxes', 'gaps', 'moves', 'near', 'mesh_hash')), list(want)
    counts = dict(placed=0, not_ok=0, pairs=0, moves=0, against=0, queries=0, kept=0, at_gap=0, meshes=0)
    worst_gap = 0.0
    box_cases = cases.box_cases()
    assert len(box_cases) == len(want['boxes'])
    for (lo, hi, mats), w in zip(box_cases, want['boxes']):
        assert digest(lo, hi, mats) == w['in'], 'the box cases are not the recorded inputs'
        c, a, h, ok = nat.own_boxes(lo, hi, mats, cases.ORTHO_TOL)
        assert digest(c, a, h, ok) == w['out'], (w, ok)
        counts['placed'] += ok.size
        counts['not_ok'] += int((~np.atleast_1d(ok)).sum())
    gap_cases = cases.gap_cases()
    assert len(gap_cases) == len(want['gaps'])
    for (box, centres, axes, halves), w in zip(gap_cases, want['gaps']):
        assert digest(box[0], box[1], box[2], centres, axes, halves) == w['in']
        g = nat.box_gaps(box, centres, axes, halves)
        assert same_bits(g, np.array(w['out'], np.float64).reshape(-1)), (g, w['out'])
        counts['pairs'] += len(g)
    moves_cases = cases.moves_cases()
    near_cases = cases.near_cases()
    closest = dict(world=np.inf, own=np.inf, motion=np.inf, within=0)
    for threads in (1, 12, os.cpu_count() or 2):
        for (M, pairs), w in zip(moves_cases, want['moves']):
            assert digest(M, pairs) == w['in']
            n = len(M)
            rule = nat.SceneRule(np.zeros((n, 8, 3)), M[:, 0], M, cases.moving_of(M), np.zeros(0, np.int64),
                                 cases.ORTHO_TOL, cases.MOTION_TOL)
            moved, singular = rule.moves(pairs, threads)
            assert not singular.any()
            got = ''.join('1' if x else '0' for x in moved.tolist())
            assert got == w['out'], (threads, got, w['out'])
            if len(pairs) and rule.stats['moving_pairs']:
                closest['motion'] = min(closest['motion'], rule.stats['closest_motion'])
            if threads == 1:
                counts['moves'] += len(pairs)
                counts['against'] += got.count('1')
        for case, w in zip(near_cases, want['near']):
            assert digest(case['lo'], case['hi'], case['now'], case['M'], case['occ_rows'],
                          [list(q) for q in case['queries']]) == w['in']
            n = len(case['lo'])
            corners = np.array([cases.corners(case['lo'][r], case['hi'][r]) for r in range(n)])
            rule = nat.SceneRule(corners, case['now'], case['M'], cases.moving_of(case['M']), case['occ_rows'],
                                 cases.ORTHO_TOL, cases.MOTION_TOL)
            queries = [tuple(q) for q in case['queries']] + [tuple(q) for q in w['extra']]
            pos = {int(r): i for i, r in enumerate(case['occ_rows'])}
            res = rule.near([q[0] for q in queries], [q[1] for q in queries], [q[2] for q in queries],
                            [pos.get(int(q[0]), -1) for q in queries], threads)
            assert len(res) == len(w['out'])
            for (idx, gap), wl, wg in zip(res, w['out'], w['gaps']):
                rows = [int(case['occ_rows'][i]) for i in idx.tolist()]
                assert rows == wl, (threads, rows, wl)
                assert same_bits(gap, np.array(wg, np.float64).reshape(-1)), (gap, wg)
                if len(wg):
                    worst_gap = max(worst_gap, float(np.max(np.abs(gap - np.array(wg)))))
            closest['world'] = min(closest['world'], rule.stats['closest_world'])
            closest['own'] = min(closest['own'], rule.stats['closest_own'])
            if threads == 1:
                counts['queries'] += len(queries)
                counts['kept'] += sum(len(x) for x in w['out'])
                counts['at_gap'] += len(w['extra']) // 2
                closest['within'] += rule.stats['within']
    # a moving object of zero scale: its matrix has no inverse (np.linalg.inv raised in the Python code): flagged
    M = np.array([cases.poses(rng_of('singular'), cases.matrix(np.diag([0.0, 1.0, 1.0]), np.zeros(3)), 3, 'slide'),
                  np.array([np.eye(4)] * 3)])
    rule = nat.SceneRule(np.zeros((2, 8, 3)), M[:, 0], M, cases.moving_of(M), [], cases.ORTHO_TOL, cases.MOTION_TOL)
    moved, singular = rule.moves([(0, 1), (1, 0)])
    assert singular.tolist() == [True, False] and not moved[0], (moved, singular)
    mesh_cases = cases.mesh_cases()
    assert len(mesh_cases) == len(want['mesh_hash'])
    has_sha = True
    for ev, w in zip(mesh_cases, want['mesh_hash']):
        assert digest(ev['tris'], ev['co'], ev['cn']) == w['in']
        for threads in (1, 12, os.cpu_count() or 2):
            for impl in (0, 1, 2):
                try:
                    h = nat.mesh_hash(ev['tris'], ev['co'], ev['cn'], threads, impl)[:20]
                except nat.CopyError:
                    assert impl == 2
                    has_sha = False
                    continue
                assert h == w['out'], (threads, impl, h, w['out'])
            assert core.mesh_hash(ev, threads) == w['out']
        counts['meshes'] += 1
    print(f"PASS: scene rule (bake-post-native Session 5; at 1, 12 and {os.cpu_count()} threads, equal to the Python "
          f"code's recorded values: {len(box_cases)} own-box cases ({counts['placed']} placed, {counts['not_ok']} not "
          f"ok), {len(gap_cases)} gap cases ({counts['pairs']} pairs) bit for bit, {len(moves_cases)} motion cases "
          f"({counts['moves']} pairs, {counts['against']} moving against), {len(near_cases)} scenes "
          f"({counts['queries']} queries, {counts['kept']} occluders kept, {counts['at_gap']} queries at a gap exactly "
          f"and just under it; gaps bit for bit, largest difference {worst_gap:.3g} m), {counts['meshes']} mesh hashes "
          f"(the SHA instructions {'and' if has_sha else 'not on this CPU;'} plain C++); the closest gap to its "
          f"distance {closest['world']:.3g} m (world boxes), {closest['own']:.3g} m (own boxes), "
          f"{closest['within']} tests within 1e-9 m (the dyadic scenes), the closest motion to MOTION_TOL "
          f"{closest['motion']:.3g})")


# ---------------------------------------------------------------------------------------------------------------------
# Light-occlusion journal decision 46 (Sessions 45 on, interface version 11): the copy of a master in C++
# ---------------------------------------------------------------------------------------------------------------------

def soften_folds_numpy(pos, tris, ctx, uvpx, width, use=None, sharp_deg=None, cn=None):
    """soften_context's folds as its numpy code gave them before decision 46 (0.156.0): (E, A, B, mX, mY, hX, hY,
    convex, Wt), or None without folds. The reference the C++ folds are compared with, bit for bit."""
    sharp_cos = math.cos(math.radians(core.SURFACE_DEG if sharp_deg is None else sharp_deg))
    wt, tn = ctx['wt'], ctx['tri_normal']
    T = len(tris)
    use = np.ones(T, bool) if use is None else np.asarray(use, bool)
    if cn is not None:
        cn = np.asarray(cn, np.float64)
        cn = cn / np.maximum(np.linalg.norm(cn, axis=2, keepdims=True), 1e-30)
    rows, convex = [], []
    g_tri, g_ci, g_cj, g_start, g_count = core.edge_groups(wt)
    two = g_start[g_count == 2]
    if len(two):
        dots = np.einsum('nd,nd->n', tn[g_tri[two]], tn[g_tri[two + 1]])
        maybe = (use[g_tri[two]] | use[g_tri[two + 1]]) & ~(dots >= sharp_cos + 1e-9)
        two = two[maybe]
    for e0 in two.tolist():
        t1, i1, j1 = int(g_tri[e0]), int(g_ci[e0]), int(g_cj[e0])
        t2, i2, j2 = int(g_tri[e0 + 1]), int(g_ci[e0 + 1]), int(g_cj[e0 + 1])
        if not (use[t1] or use[t2]) or float(tn[t1] @ tn[t2]) >= sharp_cos:
            continue
        iy, jy = (i2, j2) if wt[t2, i2] == wt[t1, i1] else (j2, i2)
        if cn is not None and not (float(cn[t1, i1] @ cn[t2, iy]) >= core.SOFT_SMOOTH_COS
                                   and float(cn[t1, j1] @ cn[t2, jy]) >= core.SOFT_SMOOTH_COS):
            continue
        a = pos[tris[t1, i1]]
        f1, f2 = pos[tris[t1, 3 - i1 - j1]], pos[tris[t2, 3 - i2 - j2]]
        ab = pos[tris[t1, j1]] - a
        ab = ab / max(float(np.linalg.norm(ab)), 1e-30)
        if min(float(np.linalg.norm((f - a) - ((f - a) @ ab) * ab)) for f in (f1, f2)) < core.SOFT_FLAT:
            continue
        convex.append(bool((f2 - a) @ tn[t1] < 0 and (f1 - a) @ tn[t2] < 0))
        rows.append((t1, i1, j1, t2, iy, jy))
    if not rows:
        return None
    E = np.array(rows, dtype=np.int64)
    A, B = pos[tris[E[:, 0], E[:, 1]]], pos[tris[E[:, 0], E[:, 2]]]
    d = B - A
    L = np.linalg.norm(d, axis=1)
    dn = d / np.maximum(L, 1e-30)[:, None]

    def inward(t, far):
        v = pos[tris[t, far]] - A
        v = v - (v * dn).sum(axis=1, keepdims=True) * dn
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-30)
    mX = inward(E[:, 0], 3 - E[:, 1] - E[:, 2])
    mY = inward(E[:, 3], 3 - E[:, 4] - E[:, 5])
    hX = ((pos[tris[E[:, 0], 3 - E[:, 1] - E[:, 2]]] - A) * mX).sum(axis=1)
    hY = ((pos[tris[E[:, 3], 3 - E[:, 4] - E[:, 5]]] - A) * mY).sum(axis=1)
    a3 = core.tri_areas_3d(pos, tris)
    with np.errstate(all='ignore'):
        texel = np.sqrt(a3 / np.abs(core.tri_areas_2d(uvpx)))
    texel = np.where(use & np.isfinite(texel), texel, 0.0)
    Wt = np.maximum(float(width), texel)
    return E, A, B, mX, mY, hX, hY, np.array(convex, bool), Wt


def welded_mesh(rng, case):
    """Meshes for the edge tests: a height field, the fold mesh, a fan of an n-gon (flat triangles), a fin (three faces on
    one edge), a triangle twice (the same corners), a degenerate one (two corners welded), a corner off by under the
    weld tolerance."""
    if case < 3:
        pos, tris, cn = height_mesh(rng, n=int(rng.integers(3, 9)), crease=case != 1)
    elif case < 6:
        pos, tris, cn = fold_mesh(rng, int(rng.integers(3, 8)), (1, -1, 0)[case - 3], 0.0008 * (case - 3))
    else:
        pos, tris, cn = height_mesh(rng, n=4, crease=True)
    tris = tris.copy()
    if case >= 6:
        n = len(pos)
        extra = rng.uniform(0, 0.02, (4, 3))
        pos = np.concatenate([pos, extra, pos[:1] + 1e-9])  # the last: vertex 0 within the weld tolerance
        fin = (tris[0, 0], tris[0, 1], n)  # a third face on the first triangle's first edge
        add = [fin, tuple(tris[1]), (n + 1, n + 1, n + 2), (n + 4, tris[2, 1], tris[2, 2]), (n + 2, n + 3, n + 1)]
        tris = np.concatenate([tris, np.array(add, np.int64)])
        cn = np.concatenate([cn, np.repeat(cn[:1], len(add), axis=0)])
    return pos, tris, cn


def test_neighbours(rng):
    """copy_context's neighbours in C++ (fss_ao_copy_neighbours) as _neighbours (edge_groups) gives them."""
    n_tris = n_edges = 0
    for case in range(9):
        pos, tris, _cn = welded_mesh(rng, case)
        wt = core.weld_ids(pos)[tris]
        ref = core._neighbours(wt)
        got = nat.neighbours(wt)
        assert np.array_equal(ref, got), (case, int((ref != got).sum()))
        n_tris += len(tris)
        n_edges += int((ref >= 0).sum())
    assert np.array_equal(nat.neighbours(np.zeros((0, 3), np.int64)), np.zeros((0, 3), np.int64))
    print(f'PASS: neighbours ({n_tris} triangles of 9 meshes, fins, a triangle twice, degenerate and welded corners, '
          f'{n_edges} neighbours: as _neighbours)')


def test_soften_folds(rng):
    """soften_context's folds in C++ (fss_ao_soften_build) as its numpy code gave them, bit for bit: the edges, ends,
    directions, heights, convexity and widths; with and without the corner normals, a part of the triangles in use,
    another angle."""
    n_folds = n_cases = 0
    for case in range(9):
        pos, tris, cn = welded_mesh(rng, case)
        master = make_master(rng, pos, tris, cn[:len(tris)] if len(cn) >= len(tris) else None)
        uvpx = target_uv(rng, pos, tris, 64, 64, stack=case % 2 == 0)
        if case % 3 == 1:
            uvpx[: len(tris) // 4] = -1e6
        ctx = core.copy_context(pos, tris, uvpx, master, core.K_MIN, core.K_MAX)
        cn_s = cn.copy()
        cn_s[::5, 1] = cn_s[::5, 1] * -1.0 + 0.3  # some corners split: hard edges
        for width in (0.0003, 0.002):
            for use in (None, rng.uniform(0, 1, len(tris)) > 0.4):
                for corner in (None, cn_s):
                    for deg in (None, 12.0):
                        use_b = np.ones(len(tris), bool) if use is None else use
                        ref = soften_folds_numpy(pos, tris, ctx, uvpx, width, use=use, sharp_deg=deg, cn=corner)
                        sharp_cos = math.cos(math.radians(core.SURFACE_DEG if deg is None else deg))
                        for threads in THREADS_ALL:
                            got = nat.soften_build(pos, tris, ctx['wt'], ctx['tri_normal'], uvpx, use_b, corner,
                                                   sharp_cos, width, 512, False, threads)
                            if ref is None:
                                assert got is None, (case, width, deg)
                                continue
                            for name, a, b in zip(('E', 'A', 'B', 'mX', 'mY', 'hX', 'hY', 'convex', 'Wt'), ref, got):
                                if a.dtype.kind == 'f':
                                    assert same_bits(a, b), (case, name, int((bits(a) != bits(b)).sum()))
                                else:
                                    assert np.array_equal(a, b), (case, name)
                        n_cases += 1
                        n_folds += 0 if ref is None else len(ref[0])
    print(f'PASS: soften folds ({n_cases} cases of 9 meshes, {n_folds} folds: the C++ folds, ends, directions, heights, '
          f'convexity and widths bit for bit as the numpy code, at {THREADS_ALL} threads)')


def test_cover(rng):
    """The cover of a window in C++ (fss_ao_copy_cover) as raster_window's owners >= 0, in bands of any height."""
    n_px = 0
    for case in range(20):
        W, H = int(rng.integers(8, 90)), int(rng.integers(8, 90))
        uv = raster_tris(rng, int(rng.integers(1, 60)), W, H)
        x0, y0 = int(rng.integers(-5, 10)), int(rng.integers(-5, 10))
        w, h = int(rng.integers(1, W)), int(rng.integers(1, H))
        own, _cnt = core.raster_window(uv, w, h, 1, x0, y0, threads=1)
        for rows in (1, 7, 256):
            for threads in (1, 12):
                got = nat.cover(uv, x0, y0, w, h, rows, threads)
                assert np.array_equal(got, own >= 0), (case, rows, threads)
        n_px += w * h
    print(f'PASS: cover (20 windows, {n_px} px, bands of 1, 7 and 256 rows: as raster_window)')


def copy_by_bands(pos, tris, uvpx, ctx, masters, crop, pad, band_rows, W, flat, strength, n_q, sctx, threads):
    """apply_set_steps' worker band by band as before decision 46 (0.156.0's loop, copy_master per band and component):
    (inside (h, w), the inside values per component, the padding's index, values per component, steps, stacked_px,
    softened_px)."""
    x0, y0, w, h = crop
    halo = pad + 2
    inside_all = np.zeros((h, w), bool)
    vals_all = [[] for _ in range(min(n_q, len(masters)))]
    pend_idx, pend_vals, pend_steps = [], [[] for _ in masters], []
    stacked = softened = 0
    tisl = np.zeros(len(tris), np.int64)
    for yb in range(y0, y0 + h, band_rows):
        yb1, hy0, hy1 = min(y0 + h, yb + band_rows), max(y0, yb - halo), min(y0 + h, min(y0 + h, yb + band_rows) + halo)
        outs = []
        for m in masters:
            out, info, owner_c, steps, count_c = core.copy_master(
                pos, tris, uvpx, tisl, m, (x0, hy0, w, hy1 - hy0), core.K_MIN, pad, outside_mode='tri',
                kmax=core.K_MAX, surface_cos=core.SURFACE_COS, same_face=False, ctx=ctx, soften=sctx, threads=threads)
            outs.append(out)
        if flat is not None:
            outs = [np.where(o_ >= 0, flat, o_) for o_ in outs]
        if strength != 1.0:
            outs = [np.where(o_ >= 0, 1.0 - strength * (1.0 - o_), o_) for o_ in outs]
        r = slice(yb - hy0, yb1 - hy0)
        outs, owner_c, steps = [o_[r] for o_ in outs], owner_c[r], steps[r]
        stacked += int((count_c[r] > 1).sum())
        softened += int(info.get('softened_px', 0))
        inside = (owner_c >= 0) & (outs[0] >= 0)
        inside_all[yb - y0:yb1 - y0] = inside
        for i, o_ in enumerate(outs[:n_q]):
            vals_all[i].append(np.rint(np.clip(o_[inside], 0, 1) * 65535.0).astype(np.uint16))
        padm = (owner_c < 0) & (steps > 0) & (steps <= pad) & (outs[0] >= 0)
        jj, ii = np.nonzero(padm)
        pend_idx.append((jj + yb) * W + ii + x0)
        for i, o_ in enumerate(outs):
            pend_vals[i].append(np.rint(np.clip(o_[jj, ii], 0, 1) * 65535.0).astype(np.uint16))
        st = steps[jj, ii].astype(np.int64)
        if 'touch_dist' in info:  # decision 118: the priority key, step x PAD_KEY + the touched distance or PAD_KEY - 1
            K = nat.PAD_KEY
            d = info['touch_dist'][r][jj, ii]
            st = st * K + np.where(d >= 0, np.minimum(K - 2, np.floor(np.maximum(d, 0) * K)), K - 1).astype(np.int64)
        pend_steps.append(st.astype(np.int32))
    cat = np.concatenate
    return (inside_all, [cat(v) for v in vals_all], cat(pend_idx), [cat(v) for v in pend_vals], cat(pend_steps),
            stacked, softened)


def run_native(pos, tris, uvpx, ctx, masters, crop, pad, band_rows, W, H, flat, strength, n_q, sctx, threads,
               stop=None, progress=None):
    """ao_bake_copy.run as apply_set_steps calls it (one master's bands in one call)."""
    preps = [nat.prepare(m, (core.PagedArray, core._PagedView)) for m in masters]
    mesh, keep = nat.mesh_struct(pos, tris, uvpx, ctx)
    errors = nat.HingeError()
    rule = core.copy_rule(pos, tris, uvpx, ctx, pad, core.K_MAX, core.APPLY_BLEND, 'BOX', None, core.COPY_CHUNK, sctx,
                          core.SURFACE_COS, errors)
    x0, y0, w, h = crop
    stop = np.zeros(1, np.int64) if stop is None else stop
    progress = np.zeros(1, np.float64) if progress is None else progress
    job = nat.CopyJob(W=W, H=H, x0=x0, y0=y0, w=w, h=h, band_rows=band_rows, halo=pad + 2,
                      flat=float('nan') if flat is None else float(flat), strength=float(strength), n_q=n_q,
                      stop=stop.ctypes.data, progress=progress.ctypes.data, running=None, threads_all=threads,
                      threads_min=4, threads_fixed=threads)
    got = nat.run(preps, ctx['tri_normal'], core.SURFACE_COS, [m.get('face_map') is not None for m in masters], mesh,
                  rule, job, errors)
    del keep
    return got


def test_run(rng, folder):
    """A master's bands in one C++ call (fss_ao_copy_run) as apply_set_steps' worker gave them band by band: the inside
    texels and values, the padding texels, values and steps, the stacked and softened counts; one component and three
    (a channel's), n_q under the components (the albedo without its alpha), LO's mean, AO Strength, Soften on and off,
    bands of 5 to 256 rows, whole and paged masters; at 1, 12 and all threads; the stop flag."""
    _mathutils()
    n_in = n_pad = n_key = 0
    for case in range(8):
        pos, tris, cn = fold_mesh(rng, int(rng.integers(5, 11)), (1, -1, 1, -1, 0, 1, -1, 0)[case],
                                  (0.0, 0.0008, 0.0015, 0.0003, 0.002, 0.0, 0.0008, 0.0)[case])
        master = make_master(rng, pos, tris, cn, holes=0.02 if case % 2 else 0.0,
                             density=(3000.0, 12000.0, 30000.0)[case % 3])
        masters = [master]
        if case % 4 == 1:  # a channel's three components (the same layout, other images)
            for _ in range(2):
                masters.append(dict(master, image=rng.integers(0, 65536, master['image'].shape).astype(np.uint16)))
        W = H = int(rng.choice([64, 96]))
        uvpx = target_uv(rng, pos, tris, W, H, stack=case % 3 == 2)
        if case == 5:
            uvpx[: len(tris) // 3] = -1e6
        ctx = core.copy_context(pos, tris, uvpx, master, core.K_MIN, core.K_MAX)
        sctx = core.soften_context(pos, tris, uvpx, ctx, (0.0005, 0.0015)[case % 2]) if case % 4 != 1 else None
        crop = (2, 3, W - 5, H - 4) if case % 2 else (0, 0, W, H)
        flat = 0.4 if case == 3 else None
        strength = 0.7 if case in (2, 6) else 1.0
        n_q = 2 if case == 5 and len(masters) > 2 else len(masters)
        pad = (4, 8)[case % 2]
        paged, arrays = paged_copy(master, folder, 4 * core.PAGE_TILE * core.PAGE_TILE * 6)
        keep = core.TOUCH_FILL
        try:
            for touch in (False, True):  # the rule before auto-bake decision 118 and decision 118's
                core.TOUCH_FILL = touch
                for mst in ((masters, 'whole'), ([paged] + masters[1:], 'paged')):
                    for rows in (5, 17, 256):
                        ref = copy_by_bands(pos, tris, uvpx, ctx, mst[0], crop, pad, rows, W, flat, strength, n_q,
                                            sctx, 12)
                        for threads in THREADS_ALL:
                            inside, vals, pidx, pstep, pvals, counts = run_native(
                                pos, tris, uvpx, ctx, mst[0], crop, pad, rows, W, H, flat, strength, n_q, sctx,
                                threads)
                            assert np.array_equal(inside, ref[0]), (case, mst[1], rows, threads)
                            assert len(vals) == len(ref[1]) and all(np.array_equal(a, b) for a, b in zip(vals, ref[1]))
                            assert np.array_equal(pidx, ref[2]) and np.array_equal(pstep, ref[4]), (case, rows, threads)
                            assert len(pvals) == len(ref[3]) and all(np.array_equal(a, b) for a, b in zip(pvals, ref[3]))
                            assert (int(counts[2]), int(counts[3])) == (ref[5], ref[6]), (counts, ref[5:])
                        n_in += int(ref[0].sum())
                        n_pad += len(ref[2])
                        n_key += int((ref[4] % nat.PAD_KEY != nat.PAD_KEY - 1).sum()) if touch else 0
        finally:
            core.TOUCH_FILL = keep
            for a in arrays:
                a.close()
    # the stop flag: set before the call, nothing is kept and StopCopy is raised; the progress is the last band's
    pos, tris, cn = fold_mesh(rng, 6, 1, 0.0008)
    master = make_master(rng, pos, tris, cn)
    uvpx = target_uv(rng, pos, tris, 64, 64)
    ctx = core.copy_context(pos, tris, uvpx, master, core.K_MIN, core.K_MAX)
    stop = np.ones(1, np.int64)
    try:
        run_native(pos, tris, uvpx, ctx, [master], (0, 0, 64, 64), 4, 8, 64, 64, None, 1.0, 1, None, 12, stop=stop)
        raise AssertionError('the run did not stop')
    except nat.StopCopy:
        pass
    prog = np.zeros(1)
    run_native(pos, tris, uvpx, ctx, [master], (0, 0, 64, 64), 4, 8, 64, 64, None, 1.0, 1, None, 12, progress=prog)
    assert prog[0] == 56 / 64, prog
    print(f'PASS: run (8 meshes, 1 and 3 components, LO\'s mean, AO Strength, Soften, bands of 5, 17 and 256 rows, '
          f'whole and paged, the rule before decision 118 and its: {n_in} inside and {n_pad} padding texels ({n_key} '
          f'touched, their keys) as the band-by-band copy, at {THREADS_ALL} threads; stopped by its flag, its progress '
          f'the last band\'s)')


def code16(v):
    return np.rint(np.clip(v, 0, 1) * 65535.0).astype(np.int64)


def test_cpp_fit(rng, folder):
    """Decision 46, finish line P5: the hinge in C++ (COPY_FIT 'C++') against numpy's lstsq (_hinged_uv): the hinged UV
    corners, then copy_master's values with each, at 1, 12 and all threads (C++ the same at each); the differences
    reported. Tolerance proposed: the hinged corners within 1e-9 px, the values within 2 16-bit codes."""
    worst_uv = 0.0
    n_hinges = n_uv_diff = 0
    n_px = n_px_diff = 0
    worst_code = 0
    keep_fit = core.COPY_FIT
    try:
        for case in range(8):
            pos, tris, cn = (height_mesh(rng, n=int(rng.integers(4, 12)), crease=case % 2 == 0) if case < 5
                             else fold_mesh(rng, int(rng.integers(5, 11)), (1, -1, 1)[case - 5], 0.001))
            master = make_master(rng, pos, tris, cn, holes=0.03 if case % 3 else 0.0,
                                 density=(3000.0, 12000.0, 30000.0)[case % 3])
            W = H = int(rng.choice([48, 96]))
            uvpx = target_uv(rng, pos, tris, W, H, stack=case % 4 != 3)
            ctx = core.copy_context(pos, tris, uvpx, master, core.K_MIN, core.K_MAX)
            for t in range(len(tris)):
                for k in range(3):
                    u = int(ctx['nb'][t, k])
                    if u < 0:
                        continue
                    ref = core._hinged_uv(pos, tris, ctx['wt'], uvpx, t, k, u)
                    got = nat.hinge(pos, tris, ctx['wt'], uvpx, t, k, u)
                    d = float(np.abs(ref - got).max())
                    worst_uv = max(worst_uv, d)
                    n_uv_diff += int(not same_bits(ref, got))
                    n_hinges += 1
            kw = dict(padding=6, outside_mode='tri', kmax=core.K_MAX, surface_cos=core.SURFACE_COS, ctx=ctx,
                      fold_cos=-2.0)  # every edge hinged: the most hinges
            tisl = np.zeros(len(tris), np.int64)
            core.COPY_FIT = 'PYTHON'
            ctx.pop('hinged', None)
            py = core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), core.K_MIN, threads=12, **kw)
            core.COPY_FIT = 'C++'
            cpp = [core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), core.K_MIN, threads=t, **kw)
                   for t in THREADS_ALL]
            for got in cpp[1:]:
                assert same_bits(cpp[0][0], got[0]) and copy_values(cpp[0])[4] == copy_values(got)[4]
            for a, b in zip(py[2:], cpp[0][2:]):
                assert np.array_equal(a, b)  # the owners, steps and counts: the fit moves values only
            diff = ~same_bits_mask(py[0], cpp[0][0])
            n_px += int((py[0] >= 0).sum())
            n_px_diff += int(diff.sum())
            if diff.any():
                worst_code = max(worst_code, int(np.abs(code16(py[0][diff]) - code16(cpp[0][0][diff])).max()))
    finally:
        core.COPY_FIT = keep_fit
    assert worst_uv < 1e-9, worst_uv
    assert worst_code <= 2, worst_code
    FOUND['fit'] = (f'{n_hinges} hinges, {n_uv_diff} not bit-identical, largest {worst_uv:.2e} px; copy_master '
                    f'{n_px_diff} of {n_px} px not bit-identical, largest {worst_code} 16-bit codes')
    print(f"PASS: C++ fit ({FOUND['fit']}; the C++ fit the same at {THREADS_ALL} threads)")


def same_bits_mask(a, b):
    return bits(a) == bits(b)


def test_cpp_soften(rng, folder):
    """Decision 46, finish line P5: Soften's candidates in C++ (SOFTEN_KD 'C++', a range search in float64) against the
    KD-tree path (here outside Blender the brute-force KD-tree in float64; mathutils' float32 tree is compared on the
    cockpit, Session 45): the candidate lists, and copy_master's values with each, at 1, 12 and all threads (C++ the
    same at each); the differences reported. Tolerance proposed: every candidate list a superset or subset differing
    only by edges no point of the triangle reaches, the values bit for bit."""
    kdt = _mathutils()
    keep_kd = core.SOFTEN_KD
    n_lists = n_diff = n_px = n_px_diff = 0
    try:
        for case in range(8):
            fold = (1, -1, 1, -1, 0, 1, -1, 0)[case]
            pos, tris, cn = fold_mesh(rng, int(rng.integers(5, 13)), fold, (0.0, 0.0008, 0.0015, 0.0003, 0.002)[case % 5])
            master = make_master(rng, pos, tris, cn, holes=0.02 if case % 2 else 0.0)
            W = H = int(rng.choice([64, 96]))
            uvpx = target_uv(rng, pos, tris, W, H, stack=case % 3 == 2)
            ctx = core.copy_context(pos, tris, uvpx, master, core.K_MIN, core.K_MAX)
            width = (0.0005, 0.0015, 0.004)[case % 3]
            use = None if case % 2 else rng.uniform(0, 1, len(tris)) > 0.3
            core.SOFTEN_KD = 'PYTHON'
            sp = core.soften_context(pos, tris, uvpx, ctx, width, use=use)
            core.SOFTEN_KD = 'C++'
            sc = [core.soften_context(pos, tris, uvpx, ctx, width, use=use, threads=t) for t in THREADS_ALL]
            for s_ in sc[1:]:
                assert np.array_equal(s_['start'], sc[0]['start']) and np.array_equal(s_['cand'], sc[0]['cand'])
            for t in range(len(tris)):
                a = set(sp['cand'][sp['start'][t]:sp['start'][t + 1]].tolist())
                b = set(sc[0]['cand'][sc[0]['start'][t]:sc[0]['start'][t + 1]].tolist())
                n_lists += 1
                n_diff += int(a != b)
            kw = dict(padding=4, outside_mode='tri', kmax=core.K_MAX, surface_cos=core.SURFACE_COS, ctx=ctx)
            tisl = np.zeros(len(tris), np.int64)
            ref = core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), core.K_MIN, threads=12, soften=sp, **kw)
            got = [core.copy_master(pos, tris, uvpx, tisl, master, (0, 0, W, H), core.K_MIN, threads=t, soften=sc[0],
                                    **kw) for t in THREADS_ALL]
            for g_ in got[1:]:
                assert same_bits(got[0][0], g_[0])
            diff = ~same_bits_mask(ref[0], got[0][0])
            n_px += int((ref[0] >= 0).sum())
            n_px_diff += int(diff.sum())
    finally:
        core.SOFTEN_KD = keep_kd
    assert n_px_diff == 0, n_px_diff
    FOUND['soften'] = (f'{n_lists} candidate lists, {n_diff} differing from the KD-tree path ({kdt}); copy_master '
                       f'{n_px_diff} of {n_px} px not bit-identical')
    print(f"PASS: C++ Soften candidates ({FOUND['soften']}; the same at {THREADS_ALL} threads)")


FOUND = {}


# ---------------------------------------------------------------------------------------------------------------------
# To Master from a source (bake panel journal hand-off 3c, interface version 15): 0.192.0's numpy code of
# ao_bake_source.py, kept here as the oracle of fss_ao_source_window and fss_ao_source_blend
# ---------------------------------------------------------------------------------------------------------------------

def sample_numpy(tex, uv):
    """0.192.0's ao_bake_source.sample: tex (H, W, C) float64 bilinearly at uv (n, 2), Repeat."""
    Ht, Wt = tex.shape[:2]
    x = uv[:, 0] * Wt - 0.5
    y = uv[:, 1] * Ht - 0.5
    x0 = np.floor(x)
    y0 = np.floor(y)
    fx = (x - x0)[:, None]
    fy = (y - y0)[:, None]
    x0 = x0.astype(np.int64)
    y0 = y0.astype(np.int64)
    xa, xb = np.mod(x0, Wt), np.mod(x0 + 1, Wt)
    ya, yb = np.mod(y0, Ht), np.mod(y0 + 1, Ht)
    return ((1 - fx) * (1 - fy) * tex[ya, xa] + fx * (1 - fy) * tex[ya, xb]
            + (1 - fx) * fy * tex[yb, xa] + fx * fy * tex[yb, xb])


def pick_numpy(vals, grey, comp):
    """0.192.0's ao_bake_source.pick."""
    C = vals.shape[1]
    if not grey:
        return vals[:, :3] if C >= 3 else np.repeat(vals[:, :1], 3, axis=1)
    if comp == 3:
        if C in (2, 4):
            return vals[:, C - 1:C]
        return np.ones((len(vals), 1))
    if C <= 2:
        return vals[:, :1]
    return vals[:, comp:comp + 1]


def values_numpy(src, tri, wts):
    """0.192.0's ao_bake_source.Plan.values of a source described as in test_source_window."""
    n_out = src['n_out']
    if src['kind'] == 'CONSTANT':
        return np.repeat(np.asarray(src['value'], np.float64)[None, :], len(tri), axis=0)
    v = np.einsum('nk,nkd->nd', wts, src['corners'][tri])
    if src['kind'] == 'COLOR':
        out = pick_numpy(v, n_out == 1, src['comp'])
        return core.srgb_encode(out) if src['srgb'] else np.clip(out, 0.0, 1.0)
    out = np.zeros((len(tri), n_out))
    which = src['tex_of'][tri]
    for t, tex in enumerate(src['tex_f64']):
        sel = which == t
        if sel.any():
            out[sel] = pick_numpy(sample_numpy(tex, v[sel]), n_out == 1, src['comp'])
    return np.clip(out, 0.0, 1.0)


def window_numpy(srcs, x0, y0, w, h, core_win, skirt_win):
    """0.192.0's bake_tile of ao_bake_source.direct_item: the window's images and baked masks."""
    n_out = sum(s['n_out'] for s in srcs)
    vals = [np.zeros((h, w), np.uint16) for _ in range(n_out)]
    baked = [np.zeros((h, w), bool) for _ in range(n_out)]
    cm = np.zeros((h, w), bool)
    parts = []
    if core_win is not None:
        own, csel, cuv, core_tris = core_win
        cm = own >= 0
        iy, ix = np.nonzero(cm)
        t = csel[own[iy, ix]]
        p = np.stack([ix + x0 + 0.5, iy + y0 + 0.5], axis=-1).astype(np.float64)
        parts.append((iy, ix, core_tris[t], core.barycentric_many(p, cuv[t])))
    if skirt_win is not None:
        own, ssel, suv, ssrc, Bs, rect_ok = skirt_win
        sm = (own >= 0) & ~cm & rect_ok
        iy, ix = np.nonzero(sm)
        s = ssel[own[iy, ix]]
        p = np.stack([ix + x0 + 0.5, iy + y0 + 0.5], axis=-1).astype(np.float64)
        b = core.barycentric_many(p, suv[s])
        parts.append((iy, ix, ssrc[s], np.einsum('nk,nkj->nj', b, Bs[s])))
    for iy, ix, tri, wts in parts:
        if not len(iy):
            continue
        j = 0
        for src in srcs:
            got = values_numpy(src, tri, np.nan_to_num(wts))
            for c in range(src['n_out']):
                vals[j][iy, ix] = core.quantize16(got[:, c])
                baked[j][iy, ix] = True
                j += 1
    return vals, baked


def blend_numpy(old, src, codes, mode, weight, srgb):
    """0.192.0's ao_bake_source.blend and blend_rows on rows of 16-bit values."""
    a = old.astype(np.float64) / 65535.0
    b = src.astype(np.float64) / 65535.0
    if mode == 'LIGHTEST':
        out = np.maximum(a, b)
    elif mode == 'DARKEST':
        out = np.minimum(a, b)
    else:
        if srgb:
            a, b = core.srgb_decode(a), core.srgb_decode(b)
        out = a * b if mode == 'MULTIPLY' else a * (1.0 - float(weight)) + b * float(weight)
        if srgb:
            out = core.srgb_encode(out)
    return np.where(core.code_filled(codes), core.quantize16(out), old).astype(np.uint16)


def source_cases(rng, T):
    """Sources of every kind for T triangles: Custom, a vertex colour (grey components, sRGB RGB, linear RGB), and
    textures (16 and 8 bits, grey, grey + alpha, RGB, RGBA, Blender's float32 with a channel map, two textures of a
    slot), corner UVs reaching outside 0..1 (Repeat)."""
    cases = []
    cases.append(dict(kind='CONSTANT', n_out=1, comp=0, value=[0.3]))
    cases.append(dict(kind='CONSTANT', n_out=3, comp=-1, value=[0.2, 0.55, 1.0]))
    cols = rng.uniform(-0.1, 1.1, (T, 3, 4))
    for comp in range(4):
        cases.append(dict(kind='COLOR', n_out=1, comp=comp, srgb=False, corners=cols))
    cases.append(dict(kind='COLOR', n_out=3, comp=-1, srgb=True, corners=cols))
    cases.append(dict(kind='COLOR', n_out=3, comp=-1, srgb=False, corners=cols))
    uvs = rng.uniform(-1.5, 2.5, (T, 3, 2))
    textures = []
    for C, bits, (Ht, Wt) in ((4, 16, (17, 23)), (1, 16, (8, 8)), (2, 8, (5, 31)), (3, 8, (64, 64)), (4, 8, (1, 9))):
        top = 65535 if bits == 16 else 255
        px = rng.integers(0, top + 1, (Ht, Wt, C), dtype=np.uint16)
        if C == 1:
            px = px[:, :, 0]  # the reader's 2-D grey
        f64 = (px[:, :, None] if px.ndim == 2 else px).astype(np.float64) / (65535.0 if bits == 16 else 255.0)
        textures.append((nat.Texture(px, bits=bits), f64))
    rgba = rng.uniform(-0.2, 1.3, (13, 11, 4)).astype(np.float32)  # Blender's float pixels of another format
    for idx in ([0], [0, 3], [0, 1, 2], [0, 1, 2, 3]):
        textures.append((nat.Texture(rgba, channels=idx), rgba.astype(np.float64)[:, :, idx]))
    for tex, f64 in textures:
        for n_out, comp in ((1, 0), (1, 1), (1, 2), (1, 3), (3, -1)):
            cases.append(dict(kind='TEXTURE', n_out=n_out, comp=comp, corners=uvs, textures=[tex], tex_f64=[f64],
                              tex_of=np.zeros(T, np.int64)))
    two = [textures[0], textures[3]]  # a Texture Slot: a texture per material
    tex_of = rng.integers(0, 2, T)
    for n_out, comp in ((1, 1), (3, -1)):
        cases.append(dict(kind='TEXTURE', n_out=n_out, comp=comp, corners=uvs, textures=[t for t, _f in two],
                          tex_f64=[f for _t, f in two], tex_of=tex_of))
    for c in cases:
        c['src'] = nat.Source(c['kind'], c['n_out'], comp=max(c['comp'], 0), srgb=c.get('srgb', False),
                              value=c.get('value'), corners=c.get('corners'), textures=c.get('textures', ()),
                              tex_of=c.get('tex_of'))
    return cases


def test_source_window(rng):
    """Hand-off 3c: fss_ao_source_window equals 0.192.0's numpy bake_tile byte for byte (values and baked masks) on
    random windows of random core and skirt triangles (degenerate ones too) for every kind of source, at 1, 12 and
    os.cpu_count() threads, written into band views with a row stride; fss_ao_source_blend equals its blend for every
    method in sRGB and linear; fss_ao_source_srgb equals ao_bake_core.srgb_encode and srgb_decode bit for bit."""
    n_cases = texels = 0
    for case in range(24):
        T, S = int(rng.integers(1, 40)), int(rng.integers(0, 20))
        Wm, Hm = int(rng.integers(8, 90)), int(rng.integers(8, 70))
        muv = rng.uniform(-4, max(Wm, Hm) + 4, (T, 3, 2))
        if T > 3:
            muv[1, 2] = muv[1, 0]  # degenerate: two corners on one point
            muv[2, :, 1] = muv[2, 0, 1]  # degenerate: a line
        core_tris = rng.permutation(T + 5)[:T]  # master triangle per core triangle
        Tm = T + 5
        suv = rng.uniform(-4, max(Wm, Hm) + 4, (S, 3, 2))
        ssrc = rng.integers(0, Tm, S)
        Bs = rng.uniform(-0.5, 1.5, (S, 3, 3))
        srcs = source_cases(rng, Tm)
        sel = [srcs[int(i)] for i in rng.choice(len(srcs), size=int(rng.integers(1, 6)), replace=False)]
        x0, y0 = int(rng.integers(0, Wm // 2)), int(rng.integers(0, Hm // 2))
        w, h = int(rng.integers(1, Wm - x0 + 1)), int(rng.integers(1, Hm - y0 + 1))
        csel = core.tris_in_window(muv, x0, y0, w, h)
        ssel = core.tris_in_window(suv, x0, y0, w, h) if S else np.zeros(0, np.int64)
        core_win = skirt_win = None
        if len(csel):
            own, _c = nat.raster_ids(muv[csel], w, h, 1, x0, y0, 1e-9, select=True)
            core_win = (own, csel, muv, core_tris)
        if len(ssel):
            own, _c = nat.raster_ids(suv[ssel], w, h, 1, x0, y0, 1e-9, select=True)
            skirt_win = (own, ssel, suv, ssrc, Bs, rng.random((h, w)) < 0.8)
        want_v, want_b = window_numpy(sel, x0, y0, w, h, core_win, skirt_win)
        n_out = sum(s['n_out'] for s in sel)
        for threads in (1, 12, os.cpu_count() or 2):
            band_v = [np.full((h, w + 7), 7, np.uint16) for _ in range(n_out)]
            band_b = [np.zeros((h, w + 7), bool) for _ in range(n_out)]
            # the texels not written keep the band's values: the oracle's zeros where it writes nothing
            got = nat.source_window([s['src'] for s in sel], x0, y0, w, h, [v[:, 3:3 + w] for v in band_v],
                                    [b[:, 3:3 + w] for b in band_b], core=core_win, skirt=skirt_win, threads=threads)
            for j in range(n_out):
                gv, gb = band_v[j][:, 3:3 + w], band_b[j][:, 3:3 + w]
                assert np.array_equal(gb, want_b[j]), (case, threads, j, 'baked')
                assert np.array_equal(gv[gb], want_v[j][want_b[j]]), (case, threads, j, int(
                    np.count_nonzero(gv[gb] != want_v[j][want_b[j]])))
                assert (gv[~gb] == 7).all() and (band_v[j][:, :3] == 7).all() and (band_v[j][:, 3 + w:] == 7).all()
            assert got[0] + got[1] == int(want_b[0].sum()), (case, got)
        n_cases += 1
        texels += int(want_b[0].sum()) * n_out
    # Blend with Master
    blends = 0
    for H, W in ((1, 1), (3, 700), (257, 129)):
        old = rng.integers(0, 65536, (H, W), dtype=np.uint16)
        src = rng.integers(0, 65536, (H, W), dtype=np.uint16)
        codes = rng.integers(-1, 400, (H, W)).astype(np.int32)
        for mode in nat.BLEND_MODES:
            for srgb in (False, True):
                for weight in (0.3, 0.0, 1.0, float(rng.uniform(0, 1))):
                    want = blend_numpy(old, src, codes, mode, weight, srgb)
                    for threads in (1, 12, os.cpu_count() or 2):
                        got = nat.source_blend(old, src, codes, mode, weight, srgb, threads=threads)
                        assert np.array_equal(got, want), (mode, srgb, weight, threads,
                                                           int(np.count_nonzero(got != want)))
                    blends += 1
    # the sRGB curve: random values, the curve's knees and the bounds
    v = np.concatenate([rng.uniform(-0.2, 1.2, 200000), np.linspace(0, 1, 65536), [0.0031308, 0.04045, 0.0, 1.0,
                                                                                   -0.0, 1e-300]])
    assert same_bits(nat.source_srgb(v), core.srgb_encode(v)), 'srgb encode'
    assert same_bits(nat.source_srgb(v, decode=True), core.srgb_decode(v)), 'srgb decode'
    print(f'PASS: test_source_window ({n_cases} windows, {texels} texel images equal to 0.192.0\'s numpy at 1, 12 and '
          f'{os.cpu_count()} threads; {blends} blends equal; the sRGB curve bit for bit on {len(v)} values)')


def test_normal(rng, folder):
    """Bake panel journal hand-off 6 (interface version 16): the Normal layer's functions. The master's file
    (fss_ao_normal_write, _read): random float32 normals (zero rows, negative values, sizes 1 x 1 to 1030 x 7) read back
    bit for bit at 1, 12 and os.cpu_count() threads, the file's size reported; fss_ao_normal_master (Mesh: the corner
    normals interpolated at each filled texel's centre on its face, normalized) against numpy within 1e-6 and bit for
    bit across the threads; fss_ao_normal_grow and fss_ao_normal_apply (tangent and object space, padding) bit for bit
    across the threads; apply's object space of a master of one constant normal writes that normal at every texel it
    owns."""
    threads_all = (1, 12, os.cpu_count() or 2)
    sizes = []
    for H, W in ((1, 1), (257, 300), (7, 1030), (64, 64)):
        v = rng.normal(size=(H, W, 3)).astype(np.float32)
        v /= np.linalg.norm(v, axis=2, keepdims=True)
        v[: max(1, H // 10)] = 0.0
        path = os.path.join(folder, f'n_{W}x{H}.normal.jxl')
        nbytes = {nat.normal_write(path, v, threads=t) for t in threads_all}
        assert len(nbytes) == 1, nbytes
        for t in threads_all:
            back = nat.normal_read(path, threads=t)
            assert back.dtype == np.float32 and back.tobytes() == v.tobytes(), (W, H, t)
        sizes.append((W, H, nbytes.pop()))
    # normal_master, Mesh: a grid of triangles in a master of 48 x 40 px, every texel filled by its face
    W, H = 48, 40
    xs, ys = np.meshgrid(np.arange(0, W + 1, 8.0), np.arange(0, H + 1, 8.0))
    tris = []
    for j in range(ys.shape[0] - 1):
        for i in range(xs.shape[1] - 1):
            a, b = (xs[j, i], ys[j, i]), (xs[j, i + 1], ys[j, i + 1])
            c, d = (xs[j + 1, i + 1], ys[j + 1, i + 1]), (xs[j + 1, i], ys[j + 1, i])
            tris += [(a, b, c), (a, c, d)]
    muv = np.array(tris, np.float64)
    T = len(muv)
    cn = rng.normal(size=(T, 3, 3)) + (0, 0, 3)
    cn /= np.linalg.norm(cn, axis=2, keepdims=True)
    codes = np.zeros((H, W), np.int32)
    py, px = np.mgrid[0:H, 0:W] + 0.5
    pts = np.stack([px.ravel(), py.ravel()], -1)
    want = np.zeros((H * W, 3))
    for t in range(T):
        a, b, c = muv[t]
        v0, v1, v2 = b - a, c - a, pts - a
        den = v0[0] * v1[1] - v1[0] * v0[1]
        l1 = (v2[:, 0] * v1[1] - v1[0] * v2[:, 1]) / den
        l2 = (v0[0] * v2[:, 1] - v2[:, 0] * v0[1]) / den
        w = np.stack([1 - l1 - l2, l1, l2], 1)
        hit = (w >= 0).all(1) & (codes.ravel() == 0)
        codes.ravel()[hit] = (t + 1) * 2 + 1
        n = w[hit] @ cn[t]
        want[hit] = n / np.linalg.norm(n, axis=1, keepdims=True)
    src = nat.NormalSource('MESH', cn)
    outs = [nat.normal_master(src, muv, codes, threads=t)[0] for t in threads_all]
    assert all(o.tobytes() == outs[0].tobytes() for o in outs), 'normal_master threads'
    off = float(np.abs(outs[0].reshape(-1, 3) - want).max())
    assert off <= 1e-6, off
    # normal_grow: half the values removed, grown back from their neighbours; the same at every thread count
    have = (rng.random((H, W)) < 0.5).astype(np.uint8)
    grown = []
    for t in threads_all:
        v, hv = outs[0].copy(), have.copy()
        g, left = nat.normal_grow(codes, v, hv, 8, threads=t)
        grown.append((v.tobytes(), hv.tobytes(), g, left))
    assert all(x == grown[0] for x in grown), 'normal_grow threads'
    # normal_apply: the master into a 64 x 64 target through random UVs, tangent and object space, padding 4
    uv = muv / [W, H] * 0.9 + 0.05
    tg = rng.normal(size=(T, 3, 3))
    sg = np.where(rng.random((T, 3)) < 0.5, -1.0, 1.0)
    master = np.ascontiguousarray(outs[0])
    for space in ('TANGENT', 'OBJECT'):
        res = []
        for t in threads_all:
            pix = np.full((64, 64, 4), 7, np.uint16)
            wr = np.zeros((64, 64), np.uint8)
            ow = np.zeros((64, 64), np.uint16)
            part = nat.NormalPart(uv, cn, tg, sg, muv=muv, master=master, write=True, label=3)
            cnt = nat.normal_apply(pix, [part], 65535, 4, space, written=wr, owner=ow, threads=t)
            res.append((pix.tobytes(), wr.tobytes(), ow.tobytes(), tuple(sorted(cnt.items()))))
            assert (pix[:, :, 3] == 7).all(), 'the alpha kept'
        assert all(r == res[0] for r in res), ('normal_apply threads', space)
    const = np.zeros((H, W, 3), np.float32)
    const[:] = (0.6, 0.0, 0.8)
    pix = np.zeros((64, 64, 3), np.uint16)
    wr = np.zeros((64, 64), np.uint8)
    nat.normal_apply(pix, [nat.NormalPart(uv, cn, muv=muv, master=const, write=True, label=1)], 65535, 0, 'OBJECT',
                     written=wr)
    want_px = np.round((0.5 + 0.5 * np.array([0.6, 0.0, 0.8])) * 65535)
    assert wr.any() and (np.abs(pix[wr > 0].astype(np.float64) - want_px) <= 1).all(), 'object space constant'
    print(f'PASS: test_normal (files {sizes} (W, H, bytes) read back bit for bit at {threads_all} threads; '
          f'normal_master within {off:.2e} of numpy; master, grow, apply equal at every thread count)')


def _layout_master(muv, W, H, image=None):
    """A whole (not paged) master of the triangles muv (T, 3, 2) for the DLL: each texel's face the last triangle
    whose barycentric weights at its centre are all >= 0 (filled), the island of every triangle its own rectangle (its
    bounds), image (H, W) uint16 or zeros."""
    T = len(muv)
    py, px = np.mgrid[0:H, 0:W] + 0.5
    pts = np.stack([px.ravel(), py.ravel()], -1)
    face = np.full(H * W, -1, np.int64)
    for t in range(T):
        a, b, c = muv[t]
        v0, v1, v2 = b - a, c - a, pts - a
        den = v0[0] * v1[1] - v1[0] * v0[1]
        l1 = (v2[:, 0] * v1[1] - v1[0] * v2[:, 1]) / den
        l2 = (v0[0] * v2[:, 1] - v2[:, 0] * v0[1]) / den
        hit = (l1 >= 0) & (l2 >= 0) & (1 - l1 - l2 >= 0)
        face[hit] = t
    face = face.reshape(H, W)
    rects = np.array([[0, 0, W, H]], np.int64)
    return dict(image=np.zeros((H, W), np.uint16) if image is None else image, filled=face >= 0, face_map=face,
                muv=np.asarray(muv, np.float64), island=np.zeros(T, np.int64), rects=rects)


def test_layers(rng, folder):
    """Bake panel journal hand-off 7 (interface version 18): fss_ao_normal_write on normals its predictors refused
    before (read back bit for bit at every effort); fss_ao_normal_open (the Normal master decoded into a page
    file of tiles: every texel the whole read's, bit for bit; From Master through the page file the same pixels as
    through the whole master, at 1, 12 and os.cpu_count() threads); fss_ao_resample (a master's values in another
    layout of the same triangles: the same layout gives the source's values at every filled texel, a layout scaled by
    0.7 and moved gives a linear function's values within one 16-bit step plus the bilinear read's error, 1/255 at
    most; the same bytes at every thread count); the decision 89 Multiply of the runner through fss_ao_source_blend:
    byte for byte the numpy rows of 0.195.0 (the AO and its product, the colours in linear), on random rows."""
    threads_all = (1, 12, os.cpu_count() or 2)
    # the normal master's file (interface 18): images libjxl's default predictors refused (encoder error 1; smooth and
    # random normals of both signs, no texel 0), every effort, read back bit for bit
    written = []
    for H, W, kind in ((256, 256, 'smooth'), (520, 600, 'smooth'), (520, 600, 'random'), (1024, 1024, 'smooth'),
                       (683, 97, 'signs')):
        if kind == 'smooth':
            gy, gx = np.mgrid[0:H, 0:W] / 37.0
            v = np.stack([0.4 * np.sin(gx), 0.3 * np.cos(1.3 * gy), np.ones_like(gx)], -1)
        elif kind == 'random':
            v = rng.normal(size=(H, W, 3))
        else:
            v = np.sign(rng.normal(size=(H, W, 3)))
        v = (v / np.linalg.norm(v, axis=2, keepdims=True)).astype(np.float32)
        path = os.path.join(folder, f'w_{W}x{H}.normal.jxl')
        for effort in (1, 4, 7, 9):
            nb = nat.normal_write(path, v, effort=effort, threads=12)
            assert nat.normal_read(path, threads=12).tobytes() == v.tobytes(), (W, H, kind, effort)
        written.append((W, H, kind, nb))
    # the master's file written in tiles (review of hand-off 7: fss_ao_normal_write_tiles) from a mapped page file:
    # streamed, the same pixels as fss_ao_normal_write; libjxl's chunked input alone, its bytes; every thread count
    tiles_w = []
    for H, W in ((257, 300), (7, 1030), (2100, 2300)):
        page = os.path.join(folder, f't_{W}x{H}.page')
        v = np.memmap(page, np.float32, 'w+', shape=(H, W, 3))
        gy, gx = np.mgrid[0:H, 0:W] / 37.0
        a_ = np.stack([0.4 * np.sin(gx), -0.3 * np.cos(1.3 * gy), np.ones_like(gx)], -1)
        v[:] = a_ / np.linalg.norm(a_, axis=2, keepdims=True)
        v[: max(1, H // 10)] = 0.0
        ref = os.path.join(folder, f't_{W}x{H}.whole.jxl')
        n_whole = nat.normal_write(ref, np.array(v), threads=12)
        whole_bytes = open(ref, 'rb').read()
        for t in threads_all:
            got_st = {}
            for stream in (True, False):
                path = os.path.join(folder, f't_{W}x{H}.{int(stream)}.{t}.jxl')
                st = got_st.setdefault(stream, {})
                nb = nat.normal_write_tiles(path, v, threads=t, stats=st, stream=stream)
                assert nb == os.path.getsize(path), (W, H, t, stream)
                assert nat.normal_read(path, threads=12).tobytes() == np.asarray(v).tobytes(), (W, H, t, stream)
                if not stream:
                    assert open(path, 'rb').read() == whole_bytes, ('chunked input: the same bytes', W, H, t)
                assert st['regions'] >= 1 and st['most_held'] <= W * H * 12, st
                if stream:
                    n_stream = nb
                os.remove(path)
            tiles_w.append((W, H, t, n_whole, n_stream, got_st[True]['regions'], got_st[True]['most_held']))
        del v
        os.remove(page)
        os.remove(ref)
    # the Normal master paged
    sizes = []
    for H, W in ((257, 300), (7, 1030), (520, 600)):
        v = rng.normal(size=(H, W, 3)).astype(np.float32)
        v /= np.linalg.norm(v, axis=2, keepdims=True)
        v[: max(1, H // 10)] = 0.0
        path = os.path.join(folder, f'p_{W}x{H}.normal.jxl')
        nat.normal_write(path, v, threads=12)
        for t in threads_all:
            pg = nat.PagedNormal(path, path + f'.{t}.page', threads=t)
            try:
                T_ = pg.tile
                ntx, nty = -(-W // T_), -(-H // T_)
                tiles = np.frombuffer(pg._mm, np.float32).reshape(nty, ntx, T_, T_, 3)
                whole = tiles.transpose(0, 2, 1, 3, 4).reshape(nty * T_, ntx * T_, 3)[:H, :W]
                assert whole.tobytes() == v.tobytes(), ('paged normal', W, H, t)
                del tiles, whole
            finally:
                pg.close()
            assert not os.path.exists(path + f'.{t}.page'), 'the page file removed'
        sizes.append((W, H))
    # From Master through the page file: a grid master of 600 x 520 px (more than one tile), random UVs
    W, H = 600, 520
    xs, ys = np.meshgrid(np.arange(0, W + 1, 40.0), np.arange(0, H + 1, 40.0))
    tris = []
    for j in range(ys.shape[0] - 1):
        for i in range(xs.shape[1] - 1):
            a, b = (xs[j, i], ys[j, i]), (xs[j, i + 1], ys[j, i + 1])
            c, d = (xs[j + 1, i + 1], ys[j + 1, i + 1]), (xs[j + 1, i], ys[j + 1, i])
            tris += [(a, b, c), (a, c, d)]
    muv = np.array(tris, np.float64)
    T = len(muv)
    cn = rng.normal(size=(T, 3, 3)) + (0, 0, 3)
    cn /= np.linalg.norm(cn, axis=2, keepdims=True)
    gy, gx = np.mgrid[0:H, 0:W] / 37.0
    master = np.stack([0.4 * np.sin(gx), 0.3 * np.cos(1.3 * gy), np.ones_like(gx)], -1).astype(np.float32)
    master /= np.linalg.norm(master, axis=2, keepdims=True)
    path = os.path.join(folder, 'grid.normal.jxl')
    nat.normal_write(path, master, threads=12)
    uv = muv / [W, H] * 0.9 + 0.05
    tg = rng.normal(size=(T, 3, 3))
    sg = np.where(rng.random((T, 3)) < 0.5, -1.0, 1.0)
    for space in ('TANGENT', 'OBJECT'):
        got = []
        for t in threads_all:
            for paged in (False, True):
                src = nat.PagedNormal(path, path + '.page', threads=t) if paged else nat.normal_read(path, threads=t)
                try:
                    pix = np.full((256, 256, 4), 7, np.uint16)
                    wr = np.zeros((256, 256), np.uint8)
                    part = nat.NormalPart(uv, cn, tg, sg, muv=muv, master=src, write=True, label=2)
                    cnt = nat.normal_apply(pix, [part], 65535, 4, space, written=wr, threads=t)
                    got.append((pix.tobytes(), wr.tobytes(), tuple(sorted(cnt.items()))))
                    del part
                finally:
                    if paged:
                        src.close()
        assert all(g == got[0] for g in got), ('From Master paged against whole', space)
    # fss_ao_resample: the same layout, then a scaled and moved one, of the grid's triangles
    W, H = 160, 120
    xs, ys = np.meshgrid(np.arange(2, W - 1, 13.0), np.arange(2, H - 1, 13.0))
    tris = []
    for j in range(ys.shape[0] - 1):
        for i in range(xs.shape[1] - 1):
            a, b = (xs[j, i], ys[j, i]), (xs[j, i + 1], ys[j, i + 1])
            c, d = (xs[j + 1, i + 1], ys[j + 1, i + 1]), (xs[j + 1, i], ys[j + 1, i])
            tris += [(a, b, c), (a, c, d)]
    src_uv = np.array(tris, np.float64)
    T = len(src_uv)
    # a linear function of the surface (the source layout's px as its coordinates), its values at the texel centres
    py, px = np.mgrid[0:H, 0:W] + 0.5
    f = (0.2 + 0.6 * (px / W) * 0.7 + 0.3 * (py / H) * 0.5)
    src = _layout_master(src_uv, W, H, core.quantize16(f))
    sp = nat.prepare(src, (core.PagedArray, core._PagedView))
    s_struct, s_keep = sp.struct(np.zeros((T, 3)), None, 0)
    res = {}
    for name, dst_uv, dW, dH in (('same', src_uv, W, H), ('scaled', src_uv * 0.7 + (5.0, 3.0), 120, 90)):
        dst = _layout_master(dst_uv, dW, dH)
        dp = nat.prepare(dst, (core.PagedArray, core._PagedView))
        d_struct, d_keep = dp.struct(np.zeros((T, 3)), None, 0)
        outs = []
        for t in threads_all:
            out = np.zeros((dH, dW), np.uint16)
            cnt = nat.resample(s_struct, d_struct, np.arange(T), 32768, out.ctypes.data, threads=t)
            outs.append((out.tobytes(), tuple(sorted(cnt.items()))))
        assert all(o == outs[0] for o in outs), ('resample threads', name)
        out = np.frombuffer(outs[0][0], np.uint16).reshape(dH, dW)
        filled = dst['filled']
        assert (out[~filled] == 32768).all(), 'fill outside'
        if name == 'same':
            d = int(np.abs(out[filled].astype(np.int64) - src['image'][filled]).max())
            assert d == 0, d
        else:
            # the dst texel's point on its face mapped to the source layout's px: (p - (5, 3)) / 0.7
            qx, qy = (np.mgrid[0:dH, 0:dW][1] + 0.5 - 5.0) / 0.7, (np.mgrid[0:dH, 0:dW][0] + 0.5 - 3.0) / 0.7
            want = core.quantize16(0.2 + 0.6 * (qx / W) * 0.7 + 0.3 * (qy / H) * 0.5)
            # the texels whose source point's bilinear footprint lies inside the source's filled texels
            inside = filled.copy()
            fx, fy = np.floor(qx - 0.5).astype(int), np.floor(qy - 0.5).astype(int)
            for dx in (0, 1):
                for dy in (0, 1):
                    xx, yy = np.clip(fx + dx, 0, W - 1), np.clip(fy + dy, 0, H - 1)
                    inside &= src['filled'][yy, xx]
            d = int(np.abs(out[inside].astype(np.int64) - want[inside]).max())
            assert d <= 65535 // 255, d
        res[name] = dict(max_steps=d, filled=int(filled.sum()), counts=dict(outs[0][1]))
        del d_keep
    del s_keep
    # the runner's decision 89 Multiply (rows_base, vc product, multiply_product) against its numpy rows of 0.195.0
    n_rows, W = 37, 211
    old = rng.integers(0, 65536, (n_rows, W)).astype(np.uint16)
    val = rng.integers(0, 65536, (n_rows, W)).astype(np.uint16)
    old[0, :5] = (0, 65535, 1, 32768, 65534)
    val[0, :5] = (65535, 65535, 1, 32768, 2)
    codes = ((rng.integers(0, 50, (n_rows, W)) + 1) * 2 + (rng.random((n_rows, W)) < 0.7)).astype(np.int32)
    filled = core.code_filled(codes)
    a_, b_ = old.astype(np.float64) / 65535.0, val.astype(np.float64) / 65535.0
    diffs = {}
    for srgb in (False, True):
        prod = core.srgb_encode(core.srgb_decode(a_) * core.srgb_decode(b_)) if srgb else a_ * b_
        want = np.where(filled, core.quantize16(prod), old).astype(np.uint16)
        for t in threads_all:
            got = nat.source_blend(old, val, codes, 'MULTIPLY', 0.0, srgb, threads=t)
            diffs[(srgb, t)] = int((got != want).sum())
    one = np.full(old.shape, 65535, np.uint16)
    for prev in (None, old):
        pv = prev.astype(np.float64) / 65535.0 if prev is not None else 1.0
        want = np.where(filled, core.quantize16(pv * b_), 65535).astype(np.uint16)
        p16 = prev if prev is not None else one
        got = nat.source_blend(one, nat.source_blend(p16, val, codes, 'MULTIPLY', 0.0, False), codes, 'DARKEST', 0.0,
                               False)
        diffs[('product', prev is not None)] = int((got != want).sum())
    every = np.full(old.shape, 3, np.int32)
    want = core.quantize16(old / 65535.0 * (val / 65535.0))
    diffs['whole'] = int((nat.source_blend(old, val, every, 'MULTIPLY', 0.0, False) != want).sum())
    assert all(v == 0 for v in diffs.values()), diffs
    print(f'PASS: test_layers (normal masters written and read back at efforts 1, 4, 7, 9: {written} (W, H, kind, '
          f'bytes at 9); written in tiles from a page file {tiles_w} (W, H, threads, bytes whole, bytes streamed, '
          f'regions, most bytes held): streamed the same pixels, chunked input alone the same bytes; '
          f'paged Normal masters {sizes} bit for bit the whole read at {threads_all} threads, '
          f'From Master paged = whole in tangent and object space; resample {res}; Multiply byte for byte the numpy '
          f'rows on {old.size} texels x {len(diffs)} cases)')


def test_master_cpp(folder):
    """Light-occlusion journal decision 46: the neighbours, Soften's folds, the cover and a master's bands in C++
    (bit for bit), then the C++ fit and Soften candidates against the Python ones (the differences reported)."""
    test_neighbours(rng_of('neighbours'))
    test_soften_folds(rng_of('soften_folds'))
    test_cover(rng_of('cover'))
    test_run(rng_of('run'), folder)
    test_cpp_fit(rng_of('cpp_fit'), folder)
    test_cpp_soften(rng_of('cpp_soften'), folder)


if __name__ == '__main__':
    t0 = time.time()
    folder = os.path.join(REPO, 'tests', '_work', 'ao_copy_native')
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    try:
        only = next((a[5:].split(',') for a in sys.argv if a.startswith('only=')), None)
        if only == ['compose']:  # the bake-post-native tests alone: -- only=compose
            compose_dir = os.path.join(folder, 'compose')
            os.makedirs(compose_dir)
            test_compose(rng_of('compose'))
            test_map_writer(rng_of('map_writer'), compose_dir)
            print(f'COMPOSE TESTS PASSED ({time.time() - t0:.1f} s)')
            sys.exit(0)
        if only == ['occlusion']:  # light-occlusion journal Session 34 alone: -- only=occlusion
            test_occlusion(rng_of('occlusion'))
            print(f'OCCLUSION TESTS PASSED ({time.time() - t0:.1f} s)')
            sys.exit(0)
        if only == ['preview']:  # the performance pass's Preview passes alone: -- only=preview
            test_preview_images(rng_of('preview'))
            print(f'PREVIEW TESTS PASSED ({time.time() - t0:.1f} s)')
            sys.exit(0)
        if only == ['master']:  # light-occlusion journal decision 46 alone: -- only=master
            test_master_cpp(folder)
            print(f'MASTER TESTS PASSED ({time.time() - t0:.1f} s)')
            sys.exit(0)
        if only == ['touch']:  # auto-bake decision 118 alone: -- only=touch
            test_touch_fill()
            test_run(rng_of('run'), folder)
            print(f'TOUCH TESTS PASSED ({time.time() - t0:.1f} s)')
            sys.exit(0)
        if only == ['normal']:  # bake panel journal hand-off 6 alone: -- only=normal
            test_normal(rng_of('normal'), folder)
            print(f'NORMAL TESTS PASSED ({time.time() - t0:.1f} s)')
            sys.exit(0)
        if only == ['layers']:  # bake panel journal hand-off 7 alone: -- only=layers
            test_layers(rng_of('layers'), folder)
            print(f'LAYERS TESTS PASSED ({time.time() - t0:.1f} s)')
            sys.exit(0)
        if only == ['dither']:  # occlusion-dither journal hand-off 2 alone: -- only=dither
            test_dither(rng_of('dither'))
            print(f'DITHER TESTS PASSED ({time.time() - t0:.1f} s)')
            sys.exit(0)
        if only == ['source']:  # bake panel journal hand-off 3c alone: -- only=source
            test_source_window(rng_of('source_window'))
            print(f'SOURCE TESTS PASSED ({time.time() - t0:.1f} s)')
            sys.exit(0)
        if only == ['scene_rule']:  # the bake-post-native Session 5 tests alone: -- only=scene_rule
            test_scene_rule()
            print(f'SCENE RULE TESTS PASSED ({time.time() - t0:.1f} s)')
            sys.exit(0)
        test_sums(rng_of('sums'))
        test_raster(rng_of('raster'))
        test_read(rng_of('read'), folder)
        test_copy(rng_of('copy'), folder)
        test_raster_ids(rng_of('raster_ids'))  # Session 11: the raster, the dilation, the UV islands, Soften
        test_dilate(rng_of('dilate'))
        test_uv_islands(rng_of('uv_islands'))
        test_soften(rng_of('soften'), folder)
        test_fold_padding()  # auto-bake decision 78
        test_blend()  # auto-bake decision 108
        test_edge_filter()  # auto-bake decision 109
        test_wide()  # light-occlusion journal decision 29
        test_touch_fill()  # auto-bake decision 118
        test_occlusion(rng_of('occlusion'))  # light-occlusion journal Session 34: Apply's Occlusion
        test_preview_images(rng_of('preview'))  # performance-pass journal: the Preview's passes in C++
        test_master_cpp(folder)  # light-occlusion journal decision 46: the copy of a master in C++
        test_source_window(rng_of('source_window'))  # bake panel journal hand-off 3c: To Master from a source
        test_normal(rng_of('normal'), folder)  # bake panel journal hand-off 6: the Normal layer
        test_dither(rng_of('dither'))  # occlusion-dither journal hand-off 2: the occlusion dither
        test_layers(rng_of('layers'), folder)  # bake panel journal hand-off 7: a layout per layer
        if only == ['pixels']:  # a quicker run of the tests above: -- only=pixels
            print(f'PIXELS TESTS PASSED ({time.time() - t0:.1f} s)')
            sys.exit(0)
        opening = os.path.join(folder, 'open')  # its own folder: no other page file in it
        os.makedirs(opening)
        test_open(rng_of('open'), opening)
        test_open_errors(rng_of('open_errors'), opening)
        png = os.path.join(folder, 'png')  # Session 7: the PNG writer and reader
        os.makedirs(png)
        test_png_write(rng_of('png_write'), png)
        test_png_read(rng_of('png_read'), png)
        test_png_errors(rng_of('png_errors'), png)
        test_threads(rng_of('threads'), opening, png)  # decision 5
        compose_dir = os.path.join(folder, 'compose')  # bake-post-native journal: the composition, the map writer
        os.makedirs(compose_dir)
        test_compose(rng_of('compose'))
        test_map_writer(rng_of('map_writer'), compose_dir)
        test_scene_rule()  # bake-post-native journal Session 5: Refresh's scene rule and mesh hash
        test_unavailable(rng_of('unavailable'), opening)  # decision 6: the DLL and libjxl required
        n_ref = REF.done(complete=True)
        print(f'PASS: reference values ({n_ref} cases equal to the values the Python code gave before decision 6)')
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    print(f'ALL AO COPY NATIVE TESTS PASSED ({time.time() - t0:.1f} s)')
