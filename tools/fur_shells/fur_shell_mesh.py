"""Fur shell mesh: rebuild the shared fur shell mesh of the E2 cockpit seats from the hard cushion, with fewer vertices,
a deeper pile, and the pile pressed down under the seat belts (both seats' belts, mirrored onto the shared mesh).
Fur shells journal (docs/journal/20261125.fur-shells.md).

Run in a background Blender on the cockpit file:
blender -b COCKPIT.blend --python tools/fur_shells/fur_shell_mesh.py -- --out <dir> [--apply] [options]

What it does:
- The island layout (back, seat) comes from the original fur mesh: offset copies of the cushion with the same vertex
  order, kept as `MESH_SHARED_SEAT_CUSHION_FUR.old` by the first --apply. Both islands are scaled into tile 0 of a
  `--grid` x `--grid` layout; layer L is the same placement in tile L (left to right, top to bottom).
- The cushion is reduced with Un-Subdivide (`--unsubdiv` iterations) except within `--keep-near` mm of a belt. The
  reduced mesh cuts corners on convex curves; its vertices are raised until no sample of the full cushion lies above
  it ("sag").
- Layer heights: layer L at pile * ((L + 1) / layers) ** p, p chosen so the inner layer is at `--first-gap`: gaps
  widen outward, where fewer strands remain.
- Pile height per vertex: full height, lowered where a belt, buckle or harness guide lies within the pile (a ray along
  the normal) to `--clearance` under its underside; within `--hug-width` of a belt's edge it may rise
  `--hug-height` above the belt (the fur hugs it); it rises no faster than `--slope` (mm per mm) away from a belt.
  A check casts rays from the full-resolution cushion (16 samples per quad) through the outer layer: wherever the
  outer layer would end above a belt's top surface (past the hug band), the heights there are lowered and the check
  runs again.
- Writes `<out>/layout.json` (tiles, mm per UV unit, the mean lean direction per island, layer heights),
  `<out>/uv_layers.npz` (the UVs of every layer and the triangles, for the texture generator) and
  `<out>/mesh_report.json`.
- `--apply`: assigns the new mesh to SEAT_CUSHION_FUR_PILOT and _COPILOT (keeping the original as `.old` on the
  first apply, removing an earlier generated mesh), and saves the file. Without it nothing is saved.
"""
import argparse
import heapq
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

CUSHION = 'SEAT_CUSHION_PILOT'
FUR_OBJECTS = ('SEAT_CUSHION_FUR_PILOT', 'SEAT_CUSHION_FUR_COPILOT')
BELTS = ('SEAT_BELT_LAP', 'SEAT_BELT_SHOULDER', 'SEAT_BELT_BUCKLE', 'SEAT_HARNESS_GUIDE')
SIDES = ('PILOT', 'COPILOT')
LAYERS = 10


def parse():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument('--out', required=True)
    p.add_argument('--apply', action='store_true')
    p.add_argument('--unsubdiv', type=int, default=1)
    p.add_argument('--pile', type=float, default=30.0, help='mm, height of the outer layer over the cushion')
    p.add_argument('--first-gap', type=float, default=1.5, help='mm, height of the inner layer over the cushion')
    p.add_argument('--clearance', type=float, default=0.8, help='mm kept under a belt')
    p.add_argument('--min-pile', type=float, default=0.6, help='mm, the pile height under a belt')
    p.add_argument('--slope', type=float, default=1.5, help='mm of pile per mm of distance from a belt')
    p.add_argument('--normal-smooth', type=int, default=4, help='smoothing passes of the offset normals')
    p.add_argument('--keep-near', type=float, default=40.0, help='mm, vertices this close to a belt are not reduced')
    p.add_argument('--hug-width', type=float, default=5.0, help='mm inside a belt edge where the fur may lap over it')
    p.add_argument('--hug-height', type=float, default=3.0, help='mm the fur may rise above a belt top at its edge')
    p.add_argument('--layers', type=int, default=9)
    p.add_argument('--grid', type=int, default=3, help='tiles per side of the texture, one layer per tile')
    p.add_argument('--tile-margin', type=float, default=8.0, help='texture pixels kept free inside each tile edge')
    p.add_argument('--size', type=int, default=4096, help='texture size in pixels')
    return p.parse_args(argv)


def mesh_arrays(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    verts = [obj.matrix_world @ v.co for v in me.vertices]
    polys = [tuple(p.vertices) for p in me.polygons]
    ev.to_mesh_clear()
    return verts, polys


def belt_tree():
    """BVH of every belt part of both seats in the shared fur mesh's local space: each seat's belts brought into its own
    fur object's space (the two fur objects share the mesh)."""
    verts, polys = [], []
    for side in SIDES:
        to_local = bpy.data.objects[f'SEAT_CUSHION_FUR_{side}'].matrix_world.inverted()
        for base in BELTS:
            vs, ps = mesh_arrays(bpy.data.objects[f'{base}_{side}'])
            off = len(verts)
            verts += [to_local @ v for v in vs]
            polys += [tuple(i + off for i in p) for p in ps]
    return BVHTree.FromPolygons(verts, polys)


def uv_islands(bm, uv_layer):
    """Island index per face, by UV connectivity (an edge joins two faces when its UVs match on both sides)."""
    island = {}
    count = 0
    for f in bm.faces:
        if f.index in island:
            continue
        island[f.index] = count
        stack = [f]
        while stack:
            g = stack.pop()
            for loop in g.loops:
                r = loop.link_loop_radial_next
                o = r.face
                if o is g or o.index in island:
                    continue
                a1, a2 = loop[uv_layer].uv, loop.link_loop_next[uv_layer].uv
                b1, b2 = r.link_loop_next[uv_layer].uv, r[uv_layer].uv
                if (a1 - b1).length < 1e-5 and (a2 - b2).length < 1e-5:
                    island[o.index] = count
                    stack.append(o)
        count += 1
    return island, count


def island_info(faces, uv_layer, to_world):
    """mm per UV unit and the mean lean direction in UV of one island: the fur lies down the back and forward on the
    seat (world down plus forward, projected onto each face)."""
    area3d = area_uv = 0.0
    lean = np.zeros(2)
    uvs_all = []
    inv = to_world.inverted()
    g_world = Vector((0, 0, -1)) + Vector((0, -1, 0)) * 0.7
    for f in faces:
        uvs = [l[uv_layer].uv for l in f.loops]
        uvs_all += [tuple(u) for u in uvs]
        area3d += f.calc_area()
        area_uv += abs(sum(uvs[i].x * uvs[i - 1].y - uvs[i - 1].x * uvs[i].y for i in range(len(uvs)))) / 2
        l0, l1, l2 = f.loops[0], f.loops[1], f.loops[2]
        e1, e2 = l1.vert.co - l0.vert.co, l2.vert.co - l0.vert.co
        d1, d2 = l1[uv_layer].uv - l0[uv_layer].uv, l2[uv_layer].uv - l0[uv_layer].uv
        det = d1.x * d2.y - d2.x * d1.y
        if abs(det) < 1e-12:
            continue
        dpdu = (e1 * d2.y - e2 * d1.y) / det
        dpdv = (e2 * d1.x - e1 * d2.x) / det
        g = inv @ g_world
        g = g - f.normal * g.dot(f.normal)
        ab, *_ = np.linalg.lstsq(np.array([dpdu, dpdv]).T, np.array(g), rcond=None)
        lean += ab * f.calc_area()
    uvs_all = np.array(uvs_all)
    lean = lean / (np.linalg.norm(lean) or 1)
    return {'uv_box_tile0': [float(x) for x in (*uvs_all.min(0), *uvs_all.max(0))],
            'mm_per_uv': math.sqrt(area3d / area_uv) * 1000, 'lean_uv': [float(lean[0]), float(lean[1])]}


def main():
    args = parse()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    global LAYERS
    LAYERS = args.layers
    cushion = bpy.data.objects[CUSHION]
    fur_cur = bpy.data.objects[FUR_OBJECTS[0]].data
    # the source of the island layout: the original mesh (10 copies of the cushion), kept as `.old` by an earlier
    # --apply, else the current mesh
    base_name = fur_cur.name[:-4] if fur_cur.name.endswith('.old') else fur_cur.name
    fur_old = bpy.data.meshes.get(base_name + '.old') or fur_cur
    cm = cushion.data
    n_verts, n_loops = len(cm.vertices), len(cm.loops)
    old_layers = len(fur_old.vertices) // n_verts
    assert len(fur_old.vertices) == old_layers * n_verts, f'{fur_old.name} is not copies of the cushion'
    print('island layout from', fur_old.name, old_layers, 'layers')

    # cushion copy with the source's layer-0 UVs placed in tile 0 of a grid x grid layout (scaled to fit, centred,
    # `--tile-margin` pixels inside the tile); layer L is the same placement moved to tile L
    bm = bmesh.new()
    bm.from_mesh(cm)
    uv_layer = bm.loops.layers.uv.active
    src_uv = np.array([fur_old.uv_layers.active.data[i].uv for i in range(n_loops)])
    lo, hi = src_uv.min(0), src_uv.max(0)
    tile = 1.0 / args.grid
    pad = args.tile_margin / args.size
    scale = (tile - 2 * pad) / (hi - lo).max()
    placed = (hi - lo) * scale
    inset = pad + ((tile - 2 * pad) - placed) / 2

    def tile_origin(L):
        col, row = L % args.grid, L // args.grid
        return np.array([col * tile, 1.0 - (row + 1) * tile])

    shift = [tile_origin(L) - tile_origin(0) for L in range(LAYERS)]
    new_uv0 = tile_origin(0) + inset + (src_uv - lo) * scale
    for f in bm.faces:
        for loop in f.loops:
            loop[uv_layer].uv = new_uv0[loop.index]
    island, n_islands = uv_islands(bm, uv_layer)
    island_layer = bm.faces.layers.int.new('fss_island')
    for f in bm.faces:
        f[island_layer] = island[f.index]
    uv_of = {}  # (cushion vertex, island) -> layer-0 uv
    for f in bm.faces:
        for loop in f.loops:
            uv_of.setdefault((loop.vert.index, island[f.index]), new_uv0[loop.index])
    vert_layer = bm.verts.layers.int.new('fss_old_index')
    for v in bm.verts:
        v[vert_layer] = v.index
    co_old = np.array([v.co for v in fur_old.vertices])
    cush = np.array([v.co for v in cm.vertices])
    old_h = [float(np.median(np.linalg.norm(co_old[L * n_verts:(L + 1) * n_verts] - cush, axis=1)))
             for L in range(old_layers)]
    power = math.log(args.first_gap / args.pile) / math.log(1 / LAYERS)
    layer_h = [args.pile / 1000 * ((L + 1) / LAYERS) ** power for L in range(LAYERS)]
    print('islands', n_islands, 'uv scale against the source', round(scale, 4))
    print('source layer heights mm', [round(h * 1000, 2) for h in old_h])
    print('new layer heights mm', [round(h * 1000, 2) for h in layer_h], 'power', round(power, 3))

    # full-resolution cushion samples for the checks: the vertices and a 4 x 4 grid on every quad (bilinear, with
    # interpolated normals); island data for the textures
    bm.normal_update()
    sample_pts = [v.co.copy() for v in bm.verts]
    sample_nrm = [v.normal.copy() for v in bm.verts]
    for f in bm.faces:
        vs = f.verts
        if len(vs) != 4:
            sample_pts.append(f.calc_center_median())
            sample_nrm.append(f.normal.copy())
            continue
        for a in (0.125, 0.375, 0.625, 0.875):
            for b in (0.125, 0.375, 0.625, 0.875):
                w = ((1 - a) * (1 - b), a * (1 - b), a * b, (1 - a) * b)
                sample_pts.append(sum((vs[k].co * w[k] for k in range(4)), Vector()))
                sample_nrm.append(sum((vs[k].normal * w[k] for k in range(4)), Vector()).normalized())
    by_island = [[f for f in bm.faces if island[f.index] == i] for i in range(n_islands)]
    islands = [island_info(fs, uv_layer, cushion.matrix_world.to_3x3()) for fs in by_island]

    full = layer_h[-1] * 1000  # mm
    belts = belt_tree()

    def belt_span(p, n):
        """Distances (mm) along n to the first belt surface and to that belt's far side, or None."""
        hit = belts.ray_cast(p + n * 1e-5, n, full / 1000 * 2)
        if hit[0] is None:
            return None
        bottom = top = hit[3] * 1000
        q = hit[0]
        for _ in range(4):
            nxt = belts.ray_cast(q + n * 1e-5, n, 0.012)
            if nxt[0] is None:
                break
            top += nxt[3] * 1000
            q = nxt[0]
        return bottom, top

    # under-belt samples: their depth inside the belt's footprint (distance to the nearest sample with no belt above)
    spans = [belt_span(p, n) for p, n in zip(sample_pts, sample_nrm)]
    free = KDTree(sum(1 for sp in spans if sp is None))
    k = 0
    for p, sp in zip(sample_pts, spans):
        if sp is None:
            free.insert(p, k)
            k += 1
    free.balance()

    def depth_mm(p):
        return free.find(p)[2] * 1000

    sample_depth = [depth_mm(p) if sp is not None else 0.0 for p, sp in zip(sample_pts, spans)]
    print('samples', len(sample_pts), 'under a belt', sum(sp is not None for sp in spans))

    if args.unsubdiv:
        far = [v for v in bm.verts if belts.find_nearest(v.co)[3] * 1000 > args.keep_near]
        print('vertices kept at full resolution near the belts', len(bm.verts) - len(far))
        bmesh.ops.unsubdivide(bm, verts=far, iterations=args.unsubdiv)
    bm.normal_update()
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    nrm = {v.index: v.normal.copy() for v in bm.verts}
    for _ in range(args.normal_smooth):  # smoothed, so neighbouring offsets do not cross in creases
        smoothed = {}
        for v in bm.verts:
            acc = nrm[v.index] * 2
            for e in v.link_edges:
                acc += nrm[e.other_vert(v).index]
            smoothed[v.index] = acc.normalized()
        nrm = smoothed
    faces_idx = [[v.index for v in f.verts] for f in bm.faces]

    def surface(offset_m):
        return BVHTree.FromPolygons([v.co + nrm[v.index] * offset_m[v.index] for v in bm.verts], faces_idx)

    # sag: raise each face's vertices by the deepest full-cushion sample above the reduced surface
    extra = {v.index: 0.0 for v in bm.verts}
    sag_log = []
    for it in range(6):
        base = surface(extra)
        worst, raise_by = 0.0, {}
        for p, n in zip(sample_pts, sample_nrm):
            hit = base.ray_cast(p - n * 0.012, n, 0.024)
            if hit[0] is None or hit[1].dot(n) < 0.3:
                continue
            h = hit[3] - 0.012
            if h < -1e-5:
                worst = min(worst, h)
                for i in faces_idx[hit[2]]:
                    raise_by[i] = max(raise_by.get(i, 0.0), -h)
        sag_log.append(round(worst * 1000, 2))
        if not raise_by:
            break
        for i, r in raise_by.items():
            extra[i] += r
    print('sag passes, deepest point inside the cushion mm', sag_log)

    pile = {}
    for v in bm.verts:
        span = belt_span(v.co + nrm[v.index] * extra[v.index], nrm[v.index])
        if span is None:
            pile[v.index] = full
        elif depth_mm(v.co) < args.hug_width:  # at a belt edge: lap over it
            pile[v.index] = max(args.min_pile, min(full, span[1] + args.hug_height * 0.5))
        else:
            pile[v.index] = max(args.min_pile, min(full, span[0] - args.clearance))

    def ramp():
        best = dict(pile)  # pile(v) = min over u of pile(u) + slope * path length (Dijkstra on edges)
        heap = [(h, i) for i, h in best.items() if h < full]
        heapq.heapify(heap)
        while heap:
            h, i = heapq.heappop(heap)
            if h > best[i]:
                continue
            v = bm.verts[i]
            for e in v.link_edges:
                o = e.other_vert(v)
                nh = h + args.slope * e.calc_length() * 1000
                if nh < best[o.index]:
                    best[o.index] = nh
                    heapq.heappush(heap, (nh, o.index))
        return best

    check_log = []
    for it in range(15):
        pile = ramp()
        outer = surface({i: extra[i] + pile[i] / 1000 for i in pile})
        bad, n_bad, bad_list = set(), 0, []
        for p, n, span, depth in zip(sample_pts, sample_nrm, spans, sample_depth):
            if span is None:
                continue
            limit = span[1] + args.hug_height if depth < args.hug_width else span[1] - 0.1
            hit = outer.ray_cast(p + n * 1e-5, n, full / 1000 * 2)
            if hit[0] is not None and hit[3] * 1000 > limit:
                n_bad += 1
                bad_list.append((round(span[0], 2), round(span[1], 2), round(hit[3] * 1000, 2),
                                 tuple(round(x * 1000) for x in p)))
                bad.update(faces_idx[hit[2]])
        check_log.append(n_bad)
        if not n_bad:
            break
        for i in bad:  # under a belt the fur may sink into the cushion: the belt hides it
            pile[i] = max(0.05, pile[i] * 0.6)
            extra[i] *= 0.5
    print('belt check passes, samples where the outer layer is above a belt top (past the hug band)', check_log)
    print('remaining (belt underside mm, belt top mm, outer layer mm, point mm)', bad_list)

    # the mesh: LAYERS copies, UVs per layer and island
    frac = [h / layer_h[-1] for h in layer_h]
    verts, faces, loop_uv = [], [], []
    nv = len(bm.verts)
    for L in range(LAYERS):
        verts += [tuple(v.co + nrm[v.index] * (extra[v.index] + pile[v.index] / 1000 * frac[L])) for v in bm.verts]
        for f in bm.faces:
            faces.append([v.index + L * nv for v in f.verts])
            loop_uv += [tuple(uv_of[(l.vert[vert_layer], f[island_layer])] + shift[L]) for l in f.loops]
    new = bpy.data.meshes.new('MESH_SHARED_SEAT_CUSHION_FUR')
    new.from_pydata(verts, [], faces)
    new.uv_layers.new(name='UVMap').data.foreach_set('uv', np.array(loop_uv, dtype=np.float32).ravel())
    new.shade_smooth()
    new.materials.append(fur_old.materials[0])
    for attr in fur_old.color_attributes:  # constant colour attributes, as on the old mesh
        vals = np.zeros(len(attr.data) * 4, np.float32)
        attr.data.foreach_get('color', vals)
        c = new.color_attributes.new(attr.name, attr.data_type, attr.domain)
        c.data.foreach_set('color', np.tile(vals[:4], len(c.data)))
    new.validate()

    # report
    piles = np.array(list(pile.values()))
    extras = np.array(list(extra.values())) * 1000
    l0 = surface({i: extra[i] + pile[i] / 1000 * frac[0] for i in pile})
    gaps, inside_free = [], 0
    for p, n in zip(sample_pts, sample_nrm):
        hit = l0.ray_cast(p - n * 0.012, n, 0.03)
        if hit[0] is not None and hit[1].dot(n) > 0.3:
            gaps.append((hit[3] - 0.012) * 1000)
            if gaps[-1] < 0 and belt_span(p, n) is None:  # noqa: E501
                inside_free += 1
    gaps = np.array(gaps)
    uv_new = np.array(loop_uv)
    tiles = [[float(tile_origin(L)[0]), float(tile_origin(L)[1]), tile] for L in range(LAYERS)]
    report = {
        'old_triangles': sum(len(p.vertices) - 2 for p in fur_cur.polygons),
        'source_triangles': sum(len(p.vertices) - 2 for p in fur_old.polygons),
        'new_triangles': sum(len(f) - 2 for f in faces), 'new_vertices': len(verts), 'base_vertices': nv,
        'layer_heights_mm': [round(h * 1000, 2) for h in layer_h],
        'source_layer_heights_mm': [round(h * 1000, 2) for h in old_h],
        'uv_scale_against_source': float(scale),
        'sag_raise_mm_p50_p95_max': [round(float(x), 2) for x in np.percentile(extras, [50, 95, 100])],
        'pile_mm_min_p5_median_max': [round(float(x), 2) for x in np.percentile(piles, [0, 5, 50, 100])],
        'vertices_pressed_below_full_pile': int((piles < full - 0.01).sum()),
        'belt_check_passes': check_log, 'check_samples': len(sample_pts),
        'check_samples_under_belt': sum(sp is not None for sp in spans),
        'layer0_over_cushion_mm_min_p1_p50_p99': [round(float(x), 2) for x in np.percentile(gaps, [0, 1, 50, 99])],
        'layer0_samples_inside_cushion': int((gaps < 0).sum()),
        'layer0_samples_inside_cushion_without_belt_above': inside_free, 'samples': len(gaps),
    }
    # world down and forward (-Y) in the mesh's space, for the strand direction map of the texture generator
    to_mesh = cushion.matrix_world.to_3x3().inverted()
    down_mesh = (to_mesh @ Vector((0, 0, -1))).normalized()
    forward_mesh = (to_mesh @ Vector((0, -1, 0))).normalized()
    layout = {'texture_size': args.size, 'tiles': tiles, 'islands': islands,
              'layer_heights_mm': report['layer_heights_mm'], 'pile_mm': full,
              'down_mesh': [float(x) for x in down_mesh], 'forward_mesh': [float(x) for x in forward_mesh]}
    (out / 'layout.json').write_text(json.dumps(layout, indent=1))
    tris = []  # loop indices of the triangles of one layer (fan), the same for every layer
    k = 0
    for f in faces[:len(faces) // LAYERS]:
        for j in range(1, len(f) - 1):
            tris.append((k, k + j, k + j + 1))
        k += len(f)
    loop_vert = [i for f in faces[:len(faces) // LAYERS] for i in f]  # vertex of each loop in layer 0
    np.savez(out / 'uv_layers.npz', uv=np.array(loop_uv, np.float64).reshape(LAYERS, -1, 2),
             tris=np.array(tris, np.int32), loop_vert=np.array(loop_vert, np.int32),
             pos=np.array(verts, np.float64).reshape(LAYERS, -1, 3))
    (out / 'mesh_report.json').write_text(json.dumps(report, indent=1))
    print('REPORT', json.dumps(report))
    print('LAYOUT', json.dumps(layout))

    if args.apply:
        if fur_old is fur_cur:  # first apply: keep the original as `.old`
            fur_cur.name = base_name + '.old'
            fur_cur.use_fake_user = True
        for name in FUR_OBJECTS:
            bpy.data.objects[name].data = new
        if fur_cur is not fur_old and fur_cur.users == 0:  # an earlier generated mesh
            bpy.data.meshes.remove(fur_cur)
        new.name = base_name
        bpy.ops.wm.save_mainfile()
        print('SAVED', bpy.data.filepath)
    bm.free()


main()
