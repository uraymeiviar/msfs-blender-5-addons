"""The UV packer per texture set (UV journal decisions 112 to 121): density first with one t per set, underflow,
fit and overflow with k and the needed size (256 to 8192, "does not fit even at 8192"), direction marks, linked
duplicates, islands split by material, islands without UV area kept, Pack and its undo, Check All writing nothing,
Keep UVs, objects included that were not selected, Find Faces Without Area, Find Faces Without UV Area and the report's
needle warning, the migration to square sizes, the texture set list and the Packing panel in the 3D viewport and the
UV editor, and the raster step that uses free space (uv_fill): islands inside a ring, direction marks, its fallback to
Pack Islands. The synthetic cases are those of tests/uv_prototype/pack_density_proto.py, run through uv_pack.

To run:
"<blender>" -b --factory-startup --python tests/test_uv_pack.py
"""

import math
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import bmesh
import bpy
import numpy as np

# If an addons_core copy was loaded during Blender startup, unregister and purge it
if 'fss_blender_tools' in sys.modules:
    try:
        sys.modules['fss_blender_tools'].unregister()
    except Exception:
        pass
    for mod in list(sys.modules.keys()):
        if mod == 'fss_blender_tools' or mod.startswith('fss_blender_tools.'):
            del sys.modules[mod]

REPO_ROOT = Path(__file__).resolve().parents[1]
repo_root_str = str(REPO_ROOT)
while repo_root_str in sys.path:
    sys.path.remove(repo_root_str)
sys.path.insert(0, repo_root_str)

import fss_blender_tools  # noqa: E402
from fss_blender_tools import (checks, uv_align, uv_align_draw, uv_autoseam, uv_fill, uv_islands, uv_marks, uv_pack,  # noqa: E402
                               uv_problems, visibility_core)

fss_blender_tools.register()
assert Path(uv_pack.__file__).resolve().is_relative_to(REPO_ROOT), uv_pack.__file__

RANGE_TOL = 1e-4  # relative: density inside its range within rounding


def reset(fmin=1.0, fmax=1.0, target=20.48):
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    scene.fss_uv_target_density = target
    scene.fss_uv_density_freedom_min = fmin
    scene.fss_uv_density_freedom_max = fmax


def quad_obj(name, rects, mats=None, scale=(1, 1, 1), uv_rects=None, mesh=None):
    """An object of separate quads: rects are (x, y, w, h) in metres in the XY plane; UV per quad = its own rect
    times 0.1 (or uv_rects); mats: material per quad."""
    if mesh is None:
        me = bpy.data.meshes.new(name)
        verts, faces = [], []
        for x, y, w, h in rects:
            b = len(verts)
            verts += [(x, y, 0), (x + w, y, 0), (x + w, y + h, 0), (x, y + h, 0)]
            faces.append((b, b + 1, b + 2, b + 3))
        me.from_pydata(verts, [], faces)
        uvl = me.uv_layers.new(name='UVMap')
        lv = np.zeros(len(me.loops), np.int64)
        me.loops.foreach_get('vertex_index', lv)
        if uv_rects is None:
            uvc = np.array(verts)[:, :2] * 0.1
        else:
            uvc = np.array([c for (u, v, w, h) in uv_rects for c in ((u, v), (u + w, v), (u + w, v + h), (u, v + h))])
        uvl.data.foreach_set('uv', uvc[lv].ravel())
        if mats:
            unique = list(dict.fromkeys(mats))
            for m in unique:
                me.materials.append(m)
            me.polygons.foreach_set('material_index', [unique.index(m) for m in mats])
        mesh = me
    obj = bpy.data.objects.new(name, mesh)
    obj.scale = scale
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.update()
    return obj


def mat(name, size=4096, margin=8):
    m = bpy.data.materials.new(name)
    m.fss_uv_texture_size = str(size)
    m.fss_uv_margin_px = margin
    return m


def uvs(obj):
    me = obj.data
    uv = np.zeros(len(me.loops) * 2)
    me.uv_layers.active.data.foreach_get('uv', uv)
    return uv.reshape(-1, 2)


def quad_density(q_px, w_cm, h_cm):
    a_px = uv_pack.tri_area(q_px[[0, 1, 2]][None])[0] + uv_pack.tri_area(q_px[[0, 2, 3]][None])[0]
    return math.sqrt(a_px / (w_cm * h_cm))


def ok(r):
    """0 margin violations, 0 overlaps, every island inside its range, fill at most 100 %."""
    return (r['margin_violations'] == 0 and r['overlap_tri_pairs'] == 0 and r['density_out_of_range_max'] <= RANGE_TOL
            and r['fill_pct'] <= 100.0)


def test_repair():
    """Decision 156: islands outside the texture, wholly or in part, go into its free space, largest first; what fits
    nowhere goes wholly beyond the right edge; the islands inside do not move."""
    limit, gap = 100.0, 2.0
    rects = {'A': (1, 1, 60, 98), 'B': (62, 1, 98, 40),  # inside; free: x 62 to 98, y 42 to 98
             'C': (90, 90, 110, 110),  # half outside, fits the free space
             'D': (120, 0, 170, 50),  # outside, larger than any free space
             'E': (-15, 10, -5, 20)}  # outside below the origin, small
    names = list(rects)
    tri, tri_isl = [], []
    for i, name in enumerate(names):
        x0, y0, x1, y1 = rects[name]
        tri += [[(x0, y0), (x1, y0), (x1, y1)], [(x0, y0), (x1, y1), (x0, y1)]]
        tri_isl += [i, i]
    tri = np.array(tri, np.float64)
    tri_isl = np.array(tri_isl)
    n = len(names)
    moved, turns, origin, offset, outside, outside_px2 = uv_fill.repair(
        tri, tri_isl, n, np.ones(n, bool), np.full(n, uv_fill.QUARTER, np.uint8), gap, limit)
    assert moved.tolist() == [False, False, True, True, True], moved
    assert outside.tolist() == [False, False, False, True, False] and outside_px2 == 2500.0, (outside, outside_px2)
    points = uv_fill.apply(tri.reshape(-1, 2), np.repeat(tri_isl, 3), moved, turns, origin, offset).reshape(-1, 3, 2)
    boxes = {}
    for i, name in enumerate(names):
        p = points[tri_isl == i].reshape(-1, 2)
        boxes[name] = (p.min(0), p.max(0))
    for name in ('A', 'B'):
        assert np.allclose(boxes[name][0], rects[name][:2]), (name, boxes[name])
    for name in ('A', 'B', 'C', 'E'):
        assert (boxes[name][0] >= 0).all() and (boxes[name][1] <= limit).all(), (name, boxes[name])
    for name in ('C', 'E'):  # half the gap to the texture's edges
        assert (boxes[name][0] >= gap / 2 - 1e-9).all() and (boxes[name][1] <= limit - gap / 2 + 1e-9).all(), (name, boxes[name])
    assert boxes['D'][0][0] >= limit + gap, boxes['D']
    for a in names:
        for b in names:
            if a < b:
                (alo, ahi), (blo, bhi) = boxes[a], boxes[b]
                d = np.maximum(np.maximum(blo - ahi, alo - bhi), 0.0)
                assert np.hypot(*d) >= gap * (1 - 1e-9), (a, b, boxes[a], boxes[b])
    # Nothing outside: nothing moves
    inside = tri_isl < 2
    nothing = uv_fill.repair(tri[inside], tri_isl[inside], 2, np.ones(2, bool), np.full(2, uv_fill.QUARTER, np.uint8), gap,
                             limit)
    assert not nothing[0].any() and not nothing[4].any()
    print("PASS: test_repair (half-outside and below-origin islands placed inside with the gap, the large one beyond the edge)")


def test_keep_pinned():
    """Decision 157: with Keep Pinned Islands, an island with a pinned UV keeps its UVs and the others are packed around
    it; off, it is packed like the others. The pins themselves stay either way."""
    # the repair alone: an island inside the texture too close to a pinned one moves, the pinned one does not
    limit, gap = 100.0, 2.0
    rects = [(40, 40, 60, 60), (50, 50, 70, 70), (2, 2, 20, 20)]  # pinned; overlapping it; clear of it
    tri = np.array([t for x0, y0, x1, y1 in rects for t in ([(x0, y0), (x1, y0), (x1, y1)], [(x0, y0), (x1, y1), (x0, y1)])],
                   np.float64)
    tri_isl = np.repeat(np.arange(3), 2)
    fixed = np.array([True, False, False])
    moved, turns, origin, offset, outside, _area = uv_fill.repair(tri, tri_isl, 3, np.ones(3, bool),
                                                                  np.full(3, uv_fill.QUARTER, np.uint8), gap, limit, fixed=fixed)
    assert moved.tolist() == [False, True, False] and not outside.any(), (moved, outside)
    points = uv_fill.apply(tri.reshape(-1, 2), np.repeat(tri_isl, 3), moved, turns, origin, offset).reshape(-1, 3, 2)
    boxes = [(points[tri_isl == i].reshape(-1, 2).min(0), points[tri_isl == i].reshape(-1, 2).max(0)) for i in range(3)]
    assert np.allclose(boxes[0][0], (40, 40)) and np.allclose(boxes[2][0], (2, 2)), boxes
    for a, b in ((0, 1), (1, 2)):
        d = np.maximum(np.maximum(boxes[b][0] - boxes[a][1], boxes[a][0] - boxes[b][1]), 0.0)
        assert np.hypot(*d) >= gap * (1 - 1e-9), (a, b, boxes)
    # Pack: a pinned island in the middle of the texture, four others around it
    reset()
    scene = bpy.context.scene
    m = mat('PINS', 1024)
    rects = [(0, 0, 0.3, 0.3)] + [(1 + 0.5 * i, 0, 0.15, 0.15) for i in range(4)]
    uv_rects = [(0.4, 0.4, 0.2, 0.2)] + [(0.45, 0.45, 0.05, 0.05)] * 4
    obj = quad_obj('PINS', rects, mats=[m] * 5, uv_rects=uv_rects)
    me = obj.data
    if len(me.uv_layers.active.pin) == 0:
        me.attributes.new(name='.pn.' + me.uv_layers.active.name, type='BOOLEAN', domain='CORNER')
    pins = np.zeros(len(me.loops), bool)
    pins[:2] = True  # two corners of the first quad
    me.uv_layers.active.pin.foreach_set('value', pins)
    before = uvs(obj).copy()
    assert m.fss_uv_keep_pinned, 'Keep Pinned Islands is on by default'
    scene.fss_uv_pack_corner = 'TOP_RIGHT'
    r = uv_pack.pack(m)
    after = uvs(obj)
    assert np.array_equal(after[:4], before[:4]), (after[:4], before[:4])
    assert r['kept_pinned'] and r['pinned_islands'] == 1 and r['mode'] == 'underflow' and ok(r), r
    assert r['corner'] == 'BOTTOM_LEFT', "the layout must not move under the pinned island"
    assert (after[4:] >= 0).all() and (after[4:] <= 1).all() and not np.allclose(after[4:], before[4:])
    for q in after[4:].reshape(-1, 4, 2) * 1024:
        assert abs(quad_density(q, 15.0, 15.0) - 20.48) / 20.48 < 1e-4
    report = chr(10).join(uv_pack._set_block(r))
    assert 'Pinned islands kept as they are: 1' in report, report
    # Off: packed like the others, and the pins stay
    m.fss_uv_keep_pinned = False
    r = uv_pack.pack(m)
    assert not r['kept_pinned'] and r['pinned_islands'] == 1 and ok(r), r
    assert not np.allclose(uvs(obj)[:4], before[:4]), "Keep Pinned Islands off: the pinned island is packed"
    assert '1 pinned island(s) packed like the others' in chr(10).join(uv_pack._set_block(r))
    got = np.zeros(len(me.loops), bool)
    me.uv_layers.active.pin.foreach_get('value', got)
    assert np.array_equal(got, pins), "the pins themselves must stay"
    # The tick sits in the set's block, above Pack All
    m.fss_uv_keep_pinned = True
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    calls, _labels = draw_panel()
    names = [(name, args[1] if name == 'prop' else args[0]) for name, args, _kw in calls if name in ('prop', 'operator')]
    assert names.index(('prop', uv_marks.KEEP_PINNED_PROP)) < names.index(('operator', 'fss.uv_pack_all')), names
    scene.fss_uv_pack_corner = 'BOTTOM_LEFT'
    print("PASS: test_keep_pinned (pinned island unchanged, four packed around it at 20.48 px/cm, corner not moved; "
          "off: packed, pins kept; the tick above Pack All)")


def test_target_area():
    """Decision 158: a texture set with Target Area is packed into that part of its texture at the same density; the
    islands that do not fit start at the overflow position; a kept pinned island outside the area stays out of it."""
    reset()
    scene = bpy.context.scene
    m = mat('AREA', 1024)
    assert uv_marks.target_area(m, 1024) == (0.0, 0.0, 1.0, 1.0) and uv_marks.overflow_at(m) is None
    m.fss_uv_area_use = True
    m.fss_uv_area = (0.9, 0.2, 0.5, 0.3)  # wider than what is left of the texture: clamped, on whole pixels
    x, y, w, h = uv_marks.target_area(m, 1024)
    assert (round(x * 1024), round(y * 1024), round(w * 1024), round(h * 1024)) == (922, 205, 102, 307), (x, y, w, h)
    area = (0.5, 0.25, 0.25, 0.5)  # 256 x 512 px
    m.fss_uv_area = area
    m.fss_uv_overflow_at = (0.0, 0.8)
    lo_a, hi_a = np.array(area[:2]), np.array(area[:2]) + np.array(area[2:])
    # four quads of 5 cm (102.4 px): inside the area, at the density
    rects = [(i * 0.2, 0, 0.05, 0.05) for i in range(4)]
    obj = quad_obj('AREA', rects, mats=[m] * 4)
    for corner in ('BOTTOM_LEFT', 'TOP_RIGHT'):
        scene.fss_uv_pack_corner = corner
        r = uv_pack.pack(m)
        uv = uvs(obj)
        assert r['mode'] == 'underflow' and ok(r) and r['k'] <= 1.0 and r['area'] == list(area), r
        assert (uv >= lo_a - 1e-6).all() and (uv <= hi_a + 1e-6).all(), (corner, uv.min(0), uv.max(0))
        for q in uv.reshape(-1, 4, 2) * 1024:
            assert abs(quad_density(q, 5.0, 5.0) - 20.48) / 20.48 < 1e-4
        if corner == 'TOP_RIGHT':  # the far corner of the area, not of the texture
            assert (hi_a - uv.max(0) < 16 / 1024).all(), uv.max(0)
        else:
            assert (uv.min(0) - lo_a < 16 / 1024).all(), uv.min(0)
    assert 'Target area x 512 y 256, 256 x 512 of 1024' in chr(10).join(uv_pack._set_block(r)), uv_pack._set_block(r)
    assert abs(uv_marks.result_used(r) - r['extent_px'][0] * r['extent_px'][1] / (256 * 512)) < 1e-9
    scene.fss_uv_pack_corner = 'BOTTOM_LEFT'
    # a quad of 20 cm (409.6 px) fits nowhere in the area: it goes to the overflow position, the others stay inside
    bpy.data.objects.remove(obj)
    rects = [(i * 0.2, 0, 0.05, 0.05) for i in range(4)] + [(2, 0, 0.2, 0.2)]
    obj = quad_obj('AREA_OVER', rects, mats=[m] * 5)
    r = uv_pack.pack(m)
    uv = uvs(obj)
    assert r['mode'] == 'overflow' and r['outside_islands'] == 1, r
    assert (uv[:16] >= lo_a - 1e-6).all() and (uv[:16] <= hi_a + 1e-6).all(), (uv[:16].min(0), uv[:16].max(0))
    big = uv[16:]
    assert (big.min(0) >= np.array([0.0, 0.8]) - 1e-6).all() and (big.min(0) < np.array([0.0, 0.8]) + 16 / 1024).all(), big
    assert abs(quad_density(big * 1024, 20.0, 20.0) - 20.48) / 20.48 < 1e-4
    assert 'at the overflow position' in chr(10).join(uv_pack._set_block(r))
    # Keep Pinned Islands (decision 159): pinned islands keep their UVs and are no obstacle, inside the area too; the
    # others go into the area as if it were empty, and the layout corner applies
    bpy.data.objects.remove(obj)
    rects = [(i * 0.2, 0, 0.05, 0.05) for i in range(4)] + [(2, 0, 0.1, 0.1), (3, 0, 0.1, 0.1)]
    uv_rects = [(0.0, 0.0, 0.05, 0.05)] * 4 + [(0.05, 0.05, 0.2, 0.2), (0.55, 0.3, 0.1, 0.1)]
    obj = quad_obj('AREA_PIN', rects, mats=[m] * 6, uv_rects=uv_rects)
    me = obj.data
    if len(me.uv_layers.active.pin) == 0:
        me.attributes.new(name='.pn.' + me.uv_layers.active.name, type='BOOLEAN', domain='CORNER')
    pins = np.zeros(len(me.loops), bool)
    pins[[16, 20]] = True  # one pinned island outside the area, one inside it
    me.uv_layers.active.pin.foreach_set('value', pins)
    before = uvs(obj).copy()
    assert m.fss_uv_keep_pinned
    scene.fss_uv_pack_corner = 'TOP_LEFT'
    r = uv_pack.pack(m)
    uv = uvs(obj)
    assert np.array_equal(uv[16:], before[16:]) and r['pinned_aside'] == 2 and r['kept_pinned'], r
    assert r['mode'] == 'underflow' and ok(r) and r['corner'] == 'TOP_LEFT', r
    assert (uv[:16] >= lo_a - 1e-6).all() and (uv[:16] <= hi_a + 1e-6).all(), (uv[:16].min(0), uv[:16].max(0))
    assert uv[:16, 0].min() - lo_a[0] < 16 / 1024 and hi_a[1] - uv[:16, 1].max() < 16 / 1024, uv[:16]  # top left
    assert 'the target area is packed as if empty' in chr(10).join(uv_pack._set_block(r))
    scene.fss_uv_pack_corner = 'BOTTOM_LEFT'
    # the panel: the highlighted set's tick beside Keep Pinned Islands, its grid when ticked
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.context.window_manager.fss_uv_pack_active_name = m.name
    calls, labels = draw_panel()
    props = [(args[1], kw.get('index')) for name, args, kw in calls if name == 'prop' and args[0] == m]
    assert ('fss_uv_area_use', None) in props, props
    assert [p for p in props if p[0] in ('fss_uv_area', 'fss_uv_overflow_at')] == [
        ('fss_uv_area', 0), ('fss_uv_area', 2), ('fss_uv_overflow_at', 0),
        ('fss_uv_area', 1), ('fss_uv_area', 3), ('fss_uv_overflow_at', 1)], props
    names = [(name, args[1] if name == 'prop' else args[0]) for name, args, _kw in calls if name in ('prop', 'operator')]
    assert names.index(('prop', uv_marks.AREA_USE_PROP)) < names.index(('operator', 'fss.uv_pack_all')), names
    m.fss_uv_area_use = False
    calls, labels = draw_panel()
    assert not [1 for name, args, kw in calls if name == 'prop' and args[1] == 'fss_uv_area'], 'no grid when unticked'
    bpy.context.window_manager.fss_uv_pack_active_name = ''
    print("PASS: test_target_area (clamped on pixels; 4 quads inside the area at 20.48 px/cm on two corners; overflow "
          "at its position; pinned islands inside and outside the area kept and no obstacle, the corner applied; the "
          "grid when ticked)")


def test_scale_to_fill():
    """Native UV packer decisions 9 and 19: with Scale to Fill the islands scale by one factor until the set fills its
    texture (or the target area); the ratios between them stay, every mark at its Min; kept pinned islands do not scale."""
    reset(0.5, 2.0)  # the scene's Min and Max are not used
    m = mat('SCALE', 1024)
    assert not uv_marks.scale_to_fill(m)
    a = quad_obj('SCALE_A', [(i * 0.2, 0, 0.05, 0.05) for i in range(6)], mats=[m] * 6)
    b = quad_obj('SCALE_B', [(i * 0.2, 1, 0.05, 0.05) for i in range(6)], mats=[m] * 6)
    b.fss_uv_density_own, b.fss_uv_density_min, b.fss_uv_density_max = True, 2.0, 3.0  # its Min: twice A's
    plain = uv_pack.measure(m)
    assert plain['mode'] == 'fit' and plain['scale'] is None, plain  # fits at the bottom of the ranges
    m.fss_uv_scale_fill = True
    r = uv_pack.pack(m)
    assert r['mode'] == 'scaled' and r['scale_fill'] and ok(r) and r['k'] <= 1.0, r
    assert r['k'] > 1.0 - 2 * uv_pack.SCALE_TOL - 0.02, r['k']  # the set fills the texture (up to one island's step)
    da = [quad_density(q, 5.0, 5.0) for q in uvs(a).reshape(-1, 4, 2) * 1024]
    db = [quad_density(q, 5.0, 5.0) for q in uvs(b).reshape(-1, 4, 2) * 1024]
    assert max(da) / min(da) < 1 + 1e-6 and max(db) / min(db) < 1 + 1e-6, (da, db)
    assert abs(db[0] / da[0] - 2.0) < 1e-5, (da[0], db[0])  # the ratio of the Mins, no facing, no Max
    assert abs(da[0] - 20.48 * r['scale']) / da[0] < 1e-5 and abs(r['target_reached'] - da[0]) < 1e-3, (da, r)
    assert r['scale'] > 1.0 and r['packs'] <= uv_pack.SCALE_PACKS, r
    text = chr(10).join(uv_pack._set_block(r))
    assert 'scaled to fill' in text and uv_pack.result_text(r).startswith('scaled x'), text
    # into a target area: the set fills the area instead
    m.fss_uv_area_use = True
    m.fss_uv_area = (0.0, 0.0, 0.5, 0.5)
    r2 = uv_pack.measure(m)
    assert r2['mode'] == 'scaled' and ok(r2) and abs(r2['scale'] / r['scale'] - 0.5) < 0.1, (r2['scale'], r['scale'])
    m.fss_uv_area_use = False
    m.fss_uv_scale_fill = False
    r3 = uv_pack.measure(m)
    assert r3['mode'] == 'fit' and r3['k'] < r['k'], r3
    print(f"PASS: test_scale_to_fill (x{r['scale']:.3f}, k {r['k']:.4f} in {r['packs']} packs, ratio of the Mins 2.0 "
          f"kept; in a quarter area x{r2['scale']:.3f}; off: fit at k {r3['k']:.3f})")


def test_eighth_mark():
    # Eighth islands turn in 45-degree steps only; the mark is the fifth direction
    reset()
    assert [d[0] for d in uv_marks.DIRECTIONS] == ['FREE', 'UPRIGHT', 'FLIP', 'QUARTER', 'EIGHTH']
    m = mat('EIGHTH')
    obj = quad_obj('EIGHTH', [(i * 0.3, 0, 0.3, 0.02) for i in range(12)] + [(0, 1, 0.5, 0.5)], mats=[m] * 13)
    obj.fss_uv_direction_mark = 'EIGHTH'
    assert obj['fss_uv_direction'] == 'EIGHTH'
    r = uv_pack.pack(m)
    angles = turn_of(uvs(obj).reshape(-1, 4, 2))
    assert ok(r) and np.abs(angles - np.round(angles / 45.0) * 45.0).max() < 1e-3, angles
    for q, (w, h) in zip(uvs(obj).reshape(-1, 4, 2) * 4096, [(30, 2)] * 12 + [(50, 50)]):
        assert abs(quad_density(q, w, h) - 20.48) / 20.48 < 1e-4
    print(f"PASS: test_eighth_mark (13 islands in 45-degree steps, turns used {sorted(set(np.round(angles).tolist()))}, "
          f"densities kept)")


def test_object_priority():
    """Native UV packer decisions 18 and 21: at 1 each object's islands lie in their own rectangle, apart from the
    other object's; at 0 they mix; between, the object's largest islands (that share of its island area) stay together."""
    reset()
    m = mat('PRIO')  # 4096 px: everything fits, no repair
    assert uv_marks.priority(m) == 0.0

    def islands(y):  # one large island and twelve small ones, the small ones in a row beside it
        return [(0, y, 0.5, 0.5)] + [(1.2 + 0.3 * i, y, 0.15, 0.1 + 0.02 * (i % 3)) for i in range(12)]

    a = quad_obj('PRIO_A', islands(0), mats=[m] * 13)
    b = quad_obj('PRIO_B', islands(3), mats=[m] * 13)

    def boxes():
        out = []
        for obj in (a, b):
            q = uvs(obj).reshape(-1, 4, 2) * 4096
            out.append((q.reshape(-1, 2).min(0), q.reshape(-1, 2).max(0), q))
        return out

    def apart(box_a, box_b):
        d = np.maximum(np.maximum(box_b[0] - box_a[1], box_a[0] - box_b[1]), 0.0)
        return float(np.hypot(*d))

    free = uv_pack.pack(m)
    assert ok(free) and free['priority'] == 0.0 and free['priority_groups'] == 0, free
    mixed = apart(*boxes())
    m.fss_uv_priority = 1.0
    r = uv_pack.pack(m)
    assert ok(r) and r['priority_groups'] == 2 and r['k'] <= 1.0 and not r['repaired'], r
    gap = apart(*boxes())
    assert gap >= uv_marks.margin(m) - 1e-6, gap  # the two objects' rectangles do not meet
    assert any('Object priority 1.00' in line for line in uv_pack._set_block(r))
    for _lo, _hi, q in boxes():  # only moved and turned
        assert abs(quad_density(q[0], 50, 50) - 20.48) / 20.48 < 1e-4
    # an overflow at 2048 px: the repair moves each group as one piece, the objects stay apart and each keeps its shape
    shape = [q.mean(1) - q[0].mean(0) for _lo, _hi, q in boxes()]  # the quads' centres
    m.fss_uv_texture_size = '2048'
    over = uv_pack.pack(m)
    assert over['repaired'] and over['margin_violations'] == 0 and over['overlap_tri_pairs'] == 0, over
    after = boxes()
    assert apart(after[0][:2], after[1][:2]) >= uv_marks.margin(m) - 1e-6
    for before, (_lo, _hi, q) in zip(shape, after):
        # the same arrangement (moved, maybe turned): each island as far from the object's large island as before;
        # sorted, since islands of equal size may trade places
        d0 = np.sort(np.linalg.norm(before, axis=1))  # pixels of the 4096 texture
        d1 = np.sort(np.linalg.norm(q.mean(1) - q[0].mean(0), axis=1) * 2048 / 4096)  # boxes() scales by 4096
        assert np.abs(d0 - d1).max() < 1e-3, np.abs(d0 - d1).max()
    m.fss_uv_texture_size = '4096'
    m.fss_uv_priority = 0.5  # the large island holds most of each object's area: it alone stays, no group
    half = uv_pack.measure(m)
    assert ok(half) and half['priority_groups'] == 0, half
    m.fss_uv_priority = 0.95  # the large island and the largest small ones
    most = uv_pack.measure(m)
    assert ok(most) and most['priority_groups'] == 2, most
    print(f"PASS: test_object_priority (0: the objects' boxes {mixed:.0f} px apart (they mix), k {free['k']:.3f}; 1: "
          f"two rectangles {gap:.1f} px apart, k {r['k']:.3f}; 0.5: no group of two; 0.95: two groups, k "
          f"{most['k']:.3f}; an overflow at 2048 px repaired with each group whole and apart; 0 violations)")


def mark_face_edge(obj, face, kind):
    """Mark the edge from a face's first corner to its second with a UV Align kind (1 to 3), in Object Mode."""
    me = obj.data
    attribute = me.attributes.get(uv_align.ALIGN_KEY) or me.attributes.new(uv_align.ALIGN_KEY, 'INT', 'EDGE')
    attribute.data[me.loops[me.polygons[face].loop_start].edge_index].value = kind


def first_edge_angle(obj, face, size=4096):
    q = uvs(obj).reshape(-1, 4, 2)[face] * size
    e = q[1] - q[0]
    return math.degrees(math.atan2(e[1], e[0]))


def test_uv_align():
    """Native UV packer decisions 7 and 12: edges marked Horizontal, Vertical or Either turn their island to that axis,
    with the turn that fits all of them best (weighted by UV length); what stays off by more than 0.5 degrees is
    reported. Marked in Edit Mode from the Edge menus."""
    deg = math.radians
    turn, off = uv_align.best_fit([deg(10)], [1.0], [uv_align.HORIZONTAL])
    assert abs(math.degrees(turn) + 10) < 0.02 and off < deg(0.02), (turn, off)
    turn, _off = uv_align.best_fit([deg(80)], [1.0], [uv_align.VERTICAL])
    assert abs(math.degrees(turn) - 10) < 0.02, turn
    turn, _off = uv_align.best_fit([deg(50)], [1.0], [uv_align.EITHER])  # the nearer axis: 90 degrees
    assert abs(math.degrees(turn) - 40) < 0.02, turn
    turn, off = uv_align.best_fit([deg(10), deg(12)], [1.0, 3.0], [uv_align.HORIZONTAL] * 2)  # weighted by length
    assert abs(math.degrees(turn) + 11.5) < 0.02 and abs(math.degrees(off) - 1.5) < 0.02, (turn, off)
    # the operators, on the edges selected in Edit Mode; Clear removes the attribute with the last mark
    reset()
    m = mat('ALIGN')
    obj = quad_obj('ALIGN', [(0, 0, 0.2, 0.1), (1, 0, 0.2, 0.1)], mats=[m, m])
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    import bmesh
    bm = bmesh.from_edit_mesh(obj.data)
    for e in bm.edges:
        e.select = e.index in (0, 1)
    bmesh.update_edit_mesh(obj.data)
    # in the UV editor without sync selection, the edges selected there (on the loops)
    bm.faces.ensure_lookup_table()
    for face in bm.faces:
        for loop in face.loops:
            loop.uv_select_edge_set(False)
    picked = bm.faces[1].loops[0]
    picked.uv_select_edge_set(True)
    assert [e.index for e in uv_align._selected_edges(bm, True)] == [picked.edge.index]
    assert bpy.ops.fss.uv_mark_align(kind='VERTICAL') == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')
    marks = uv_align.edge_marks(obj.data)
    assert marks is not None and marks[:2].tolist() == [2, 2] and not marks[2:].any(), marks
    bpy.ops.object.mode_set(mode='EDIT')
    assert bpy.ops.fss.uv_clear_align() == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')
    assert uv_align.edge_marks(obj.data) is None and obj.data.attributes.get(uv_align.ALIGN_KEY) is None
    for menu in uv_align.MENUS:
        assert uv_align._menu in getattr(bpy.types, menu)._dyn_ui_initialize(), menu
    # Pack: an Upright island tilted by 30 degrees with its first edge marked Horizontal comes out level
    reset()
    m = mat('ALIGN_PACK')
    obj = quad_obj('ALIGN_UP', [(0, 0, 0.3, 0.1), (1, 0, 0.1, 0.1)], mats=[m, m])
    obj['fss_uv_direction'] = 'UPRIGHT'
    tilt_uvs(obj, 30.0)
    mark_face_edge(obj, 0, uv_align.HORIZONTAL)
    other = quad_obj('ALIGN_VERT', [(3, 0, 0.3, 0.1)], mats=[m])  # Quarter with a Vertical edge: 90 or 270 degrees
    other['fss_uv_direction'] = 'QUARTER'
    tilt_uvs(other, 20.0)
    mark_face_edge(other, 0, uv_align.VERTICAL)
    r = uv_pack.pack(m)
    a0, a1, a2 = first_edge_angle(obj, 0), first_edge_angle(obj, 1), first_edge_angle(other, 0)
    assert min(abs(a0), abs(abs(a0) - 180)) < 0.01, a0  # level, and Upright: not turned further
    assert abs(a1 - 30.0) < 1e-3, a1  # the unmarked Upright island keeps its tilt
    assert abs(abs(a2) - 90.0) < 0.01, a2
    assert ok(r) and r['aligned_islands'] == 2 and r['align_off_edges'] == 0 and r['upright_rotation_err_rad'] < 1e-4, r
    assert any('UV Align: 2 island(s)' in line for line in uv_pack._set_block(r))
    q = uvs(obj).reshape(-1, 4, 2)[0] * 4096
    assert abs(quad_density(q, 30, 10) - 20.48) / 20.48 < 1e-4
    # two edges of one quad that meet at a right angle, both Horizontal: no turn holds both; 45 degrees each, reported
    reset()
    m = mat('ALIGN_BAD')
    bad = quad_obj('ALIGN_BAD', [(0, 0, 0.2, 0.2)], mats=[m])
    me = bad.data
    attribute = me.attributes.new(uv_align.ALIGN_KEY, 'INT', 'EDGE')
    start = me.polygons[0].loop_start
    for corner in (0, 1):
        attribute.data[me.loops[start + corner].edge_index].value = uv_align.HORIZONTAL
    r = uv_pack.measure(m)
    assert r['align_off_edges'] == 2 and abs(r['align_off_max_deg'] - 45.0) < 0.05, r
    assert r['align_off_objects'] == ['ALIGN_BAD'], r['align_off_objects']
    assert any('2 edge(s) more than 0.5 degrees off their axis' in line for line in uv_pack._set_block(r))
    print(f"PASS: test_uv_align (best fit by length, Either to the nearer axis; Mark Vertical and Clear from Edit Mode; "
          f"an Upright island tilted 30 degrees packed level ({a0:.3f}), a Quarter one vertical ({a2:.3f}); two "
          f"perpendicular Horizontal edges reported 45 degrees off)")


def test_uv_align_overlay():
    """Decision 12, second delivery: the overlay's geometry (dashed lines and the symbols), the cache that follows
    edits, Select UV Align Edges and the Show toggle."""
    import bmesh
    # dashes: whole dashes and gaps stretched to the line, from end to end
    d = uv_align_draw.dashes((0.0, 0.0), (50.0, 0.0), 50.0)
    assert len(d) == 5 and np.allclose(d[0][0], (0, 0)) and np.allclose(d[-1][1], (50, 0)), d
    on = sum(float(np.linalg.norm(q - p)) for p, q in d)
    assert abs(on - 5 * 50.0 * 0.6 / (5 - 0.4)) < 1e-9, on  # 5 dashes of 6 / 10 of a step, 5 - 0.4 steps long
    assert len(uv_align_draw.dashes((0, 0), (3, 0), 3.0)) == 1  # shorter than a dash: one line
    centre, right, up = np.zeros(3), np.array([1.0, 0, 0]), np.array([0, 1.0, 0])
    assert [len(uv_align_draw.symbol(k, centre, right, up)) for k in (1, 2, 3)] == [1, 1, 2]
    reset()
    m = mat('OVERLAY')
    obj = quad_obj('OVERLAY', [(0, 0, 0.1, 0.1), (1, 0, 0.1, 0.1)], mats=[m, m])
    mark_face_edge(obj, 0, uv_align.HORIZONTAL)
    mark_face_edge(obj, 1, uv_align.EITHER)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    def fresh():  # what the draw handlers get: a depsgraph update drops the copies, the timer refreshes them
        bpy.context.view_layer.update()
        assert obj.data.name not in uv_align_draw._cache
        uv_align_draw.refresh([obj])
        return uv_align_draw._cache[obj.data.name]

    data = fresh()
    assert sorted(data['kind'].tolist()) == [uv_align.HORIZONTAL, uv_align.EITHER], data
    # the refresh's temporary mesh does not drop the copies again (it would refresh without end)
    bpy.context.view_layer.update()
    assert uv_align_draw._cache.get(obj.data.name) is data
    # the 3D view: a view straight down the z axis, 1000 x 1000 px for 2 x 2 world units (0.1 m is 50 px)
    P = np.diag([1.0, 1.0, 1.0, 1.0])
    pts = uv_align_draw.lines_3d([obj], P, np.array([0, 0, 10.0]), np.array([0, 0, -1.0]), np.array([1.0, 0, 0]),
                                 np.array([0, 1.0, 0]), (1000, 1000), False)
    # each edge 50 px: 5 dashes; symbols: 1 stroke (Horizontal) and 2 (Either)
    assert len(pts) == 2 * (5 + 5 + 1 + 2), len(pts)
    assert all(abs(p[2] - uv_align_draw.NUDGE) < 1e-9 for p in pts)  # towards the eye
    # the UV editor: with UV sync every face shows; without, only the selected faces
    to_px = lambda u, v: (u * 1000.0, v * 1000.0)  # noqa: E731
    assert len(uv_align_draw.lines_uv([obj], True, to_px)) > 0
    bpy.ops.mesh.select_all(action='DESELECT')
    fresh()
    assert uv_align_draw.lines_uv([obj], False, to_px) == []
    # Select UV Align Edges: the two marked edges
    assert bpy.ops.fss.uv_select_align() == {'FINISHED'}
    bm = bmesh.from_edit_mesh(obj.data)
    layer = bm.edges.layers.int.get(uv_align.ALIGN_KEY)
    assert sorted(e.index for e in bm.edges if e.select) == sorted(e.index for e in bm.edges if e[layer])
    # a new mark: the depsgraph update drops the copies and the overlay shows three edges
    for e in bm.edges:
        e.select = not e[layer] and e.index == max(i.index for i in bm.edges if not i[layer])
    bmesh.update_edit_mesh(obj.data)
    del bm, layer
    assert bpy.ops.fss.uv_mark_align(kind='VERTICAL') == {'FINISHED'}
    assert len(fresh()['kind']) == 3, uv_align_draw._cache
    # the artist's crashes: Edit Mode left and entered (Blender frees and rebuilds the edit mesh) and the UVs moved,
    # then a draw. The copies follow the moved UVs and hold only numpy arrays, no BMesh data
    x0 = uv_align_draw._cache[obj.data.name]['uv_a'][:, 0].copy()
    for _round in range(3):
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bm = bmesh.from_edit_mesh(obj.data)
        uv = bm.loops.layers.uv.active
        for face in bm.faces:
            for loop in face.loops:
                loop[uv].uv.x += 0.01
        bmesh.update_edit_mesh(obj.data)
        del bm, uv
        data = fresh()
        assert uv_align_draw.lines_uv([obj], True, to_px)
    assert np.allclose(data['uv_a'][:, 0], x0 + 0.03), (data['uv_a'][:, 0], x0)
    assert all(isinstance(v, np.ndarray) for d in uv_align_draw._cache.values() if d for v in d.values())
    bpy.ops.object.mode_set(mode='OBJECT')
    wm = bpy.context.window_manager
    assert getattr(wm, uv_align_draw.SHOW_PROP) is True
    setattr(wm, uv_align_draw.SHOW_PROP, False)
    assert not uv_align_draw.show()
    setattr(wm, uv_align_draw.SHOW_PROP, True)
    print(f"PASS: test_uv_align_overlay (5 dashes on 50 px, symbols 1 / 1 / 2 strokes; 3D lines {len(pts) // 2} "
          f"nudged to the eye; UV lines with sync, none for unselected faces without; Select UV Align Edges; the "
          f"copies follow a new mark and UVs moved across Edit Mode toggles, no refresh loop; Show toggles)")


def test_exact_density():
    reset()
    m = mat('EXACT')
    rects = [(0, 0, 0.5, 0.2), (1, 0, 0.1, 0.3), (2, 0, 0.25, 0.25)]
    quad_obj('EX_A', rects, mats=[m] * 3, scale=(2.0, 1.0, 1.0))
    quad_obj('EX_B', [(0, 0, 0.3, 0.3)], mats=[m], scale=(1.0, 1.0, 0.5))
    r = uv_pack.pack(m)
    errs = []
    for name, sizes, sc in (('EX_A', rects, (2.0, 1.0)), ('EX_B', [(0, 0, 0.3, 0.3)], (1.0, 1.0))):
        for q, (_x, _y, w, h) in zip(uvs(bpy.data.objects[name]).reshape(-1, 4, 2) * 4096, sizes):
            errs.append(abs(quad_density(q, w * sc[0] * 100, h * sc[1] * 100) - 20.48) / 20.48)
    assert max(errs) < 1e-4 and ok(r) and r['written'] and r['islands'] == 4, (max(errs), r)
    print(f"PASS: test_exact_density (non-uniform scale, px/cm error {max(errs):.1e}, {r['mode']})")


def test_material_factor():
    reset()
    scene = bpy.context.scene
    target = uv_marks.target_density(scene)
    half, full = mat('HALF'), mat('FULL')
    # Two faces joined in UV with different materials: the packer makes them two islands, one per material
    me = bpy.data.meshes.new('JOINED')
    verts = [(0, 0, 0), (0.5, 0, 0), (1, 0, 0), (0, 0.5, 0), (0.5, 0.5, 0), (1, 0.5, 0)]
    me.from_pydata(verts, [], [(0, 1, 4, 3), (1, 2, 5, 4)])
    uvl = me.uv_layers.new(name='UVMap')
    lv = np.zeros(len(me.loops), np.int64)
    me.loops.foreach_get('vertex_index', lv)
    uvl.data.foreach_set('uv', (np.array(verts)[:, :2] * 0.1)[lv].ravel())
    me.materials.append(half)
    me.materials.append(full)
    me.polygons.foreach_set('material_index', [0, 1])
    obj = quad_obj('JOINED', [], mesh=me)
    view_layer = bpy.context.view_layer

    def rows():
        return {row['material'].name: row for row in uv_pack.object_islands(obj, scene, view_layer)[0]}

    assert len(uv_pack.object_islands(obj, scene, view_layer)[0]) == 2 and abs(rows()['HALF']['high'] - target) < 1e-6
    key = uv_islands._key(obj, scene)
    setattr(half, uv_marks.MATERIAL_FACTOR_PROP, 0.5)
    assert uv_islands._key(obj, scene) != key, "the island list must follow the material's factor"
    got = rows()
    assert abs(got['HALF']['low'] - target * 0.5) < 1e-6 and abs(got['HALF']['high'] - target * 0.5) < 1e-6, got['HALF']
    assert abs(got['FULL']['high'] - target) < 1e-6, got['FULL']
    # The real pack: the density on the texture, each set by its own factor
    r = uv_pack.pack(half)
    q = uvs(obj).reshape(-1, 4, 2)[0] * 4096
    assert ok(r) and abs(quad_density(q, 50.0, 50.0) - target * 0.5) / (target * 0.5) < 1e-4, (quad_density(q, 50.0, 50.0), r)
    r = uv_pack.pack(full)
    q = uvs(obj).reshape(-1, 4, 2)[1] * 4096
    assert ok(r) and abs(quad_density(q, 50.0, 50.0) - target) / target < 1e-4, (quad_density(q, 50.0, 50.0), r)
    # Unticked: ignored, the number stays
    setattr(half, uv_marks.MATERIAL_TICK_PROP, False)
    assert abs(rows()['HALF']['high'] - target) < 1e-6 and getattr(half, uv_marks.MATERIAL_FACTOR_PROP) == 0.5
    setattr(half, uv_marks.MATERIAL_TICK_PROP, True)
    # A multiplier set by hand on an island stays final
    uv_marks.set_face_overrides(me, np.array([0]), 2.0)
    assert abs(rows()['HALF']['high'] - target * 2.0) < 1e-5, rows()['HALF']
    print("PASS: test_material_factor (x0.5 on the texture, per material, tick, an island's own multiplier stays final)")


def test_underflow_and_sizes():
    reset(0.9, 1.1)
    m = mat('UNDER')
    quad_obj('UN', [(i * 0.6, 0, 0.3 + 0.02 * i, 0.2) for i in range(10)], mats=[m] * 10)
    r = uv_pack.measure(m)
    ext = max(r['extent_px'])
    need = r['needed_size']
    assert r['mode'] == 'underflow' and r['t'] == 1.0 and r['packs'] == 1 and ok(r), r
    assert need >= ext and need / 2 < ext and need == 4096, (ext, need)
    text = uv_pack.result_text(r)
    assert text.startswith('fits ') and text.endswith(' %') and 'would do' not in text, text
    # a tiny set: the needed size is clamped to 256 at the bottom
    reset(0.9, 1.1)
    m = mat('TINY')
    quad_obj('TI', [(0, 0, 0.02, 0.02), (1, 0, 0.03, 0.01)], mats=[m, m])
    r = uv_pack.measure(m)
    assert r['mode'] == 'underflow' and r['k'] * 4096 < 128 and r['needed_size'] == 256, r
    assert r['fill_pct'] <= 100.0 and uv_pack.result_text(r).endswith('256 x 256 would do'), uv_pack.result_text(r)
    print(f"PASS: test_underflow_and_sizes (t=1, 1 pack, extent {ext:.0f} px needs 4096; tiny set k={r['k']:.4f} "
          f"needs 256 x 256, not {uv_pack.next_pow2(r['k'] * 4096)})")


def test_fit():
    reset(0.8, 1.25)
    m = mat('MID', 1024)
    rng = np.random.default_rng(5)
    rects = [(i * 0.5, 0, float(s), float(s)) for i, s in enumerate(rng.uniform(0.05, 0.12, 24))]
    quad_obj('MI', rects, mats=[m] * len(rects))
    r = uv_pack.measure(m)
    # decision 156: no density between the ends of the range: it fits at the bottom after the top overflowed
    assert r['mode'] == 'fit' and r['t'] == 0.0 and r['k'] <= 1 and ok(r), r
    assert r['needed_size'] == 1024 and r['fill_pct'] == r['fill_current_pct'], r
    print(f"PASS: test_fit (t={r['t']:.3f}, k={r['k']:.4f}, {r['packs']} packs, fill {r['fill_pct']:.1f} %)")


def test_overflow_and_clamp():
    reset(0.9, 1.1)
    m = mat('OVER', 1024)
    rng = np.random.default_rng(5)
    rng.uniform(0.05, 0.12, 24)
    rects = [(i * 0.8, 0, float(s), float(s * 0.7)) for i, s in enumerate(rng.uniform(0.15, 0.4, 20))]
    obj = quad_obj('OV', rects, mats=[m] * len(rects))
    r = uv_pack.measure(m)
    k_check = max(r['extent_px']) / 1024
    assert r['mode'] == 'overflow' and r['t'] == 0 and r['k'] > 1 and abs(k_check - r['k']) < 1e-6 and ok(r), r
    assert r['needed_size'] == uv_pack.next_pow2(r['k'] * 1024) and r['fits_8192'], r
    outside = f", {r['outside_islands']} island(s) outside" if r['outside_islands'] else ''
    assert uv_pack.result_text(r) == f"needs x{r['k']:.2f}: {r['needed_size']} x {r['needed_size']}{outside}", uv_pack.result_text(r)
    k1 = r['k']
    # the same islands at 4096 px for 1024 px of texture: k x 4096 is above 8192
    m.fss_uv_texture_size = '4096'
    bpy.context.scene.fss_uv_target_density = 20.48 * 4
    obj.data.update()
    r = uv_pack.measure(m)
    assert r['mode'] == 'overflow' and not r['fits_8192'] and r['needed_size'] is None and r['k'] * 4096 > 8192, r
    assert uv_pack.result_text(r) == f"does not fit even at 8192 (x{r['k']:.2f})", uv_pack.result_text(r)
    assert r['fill_pct'] <= 100.0, r['fill_pct']
    print(f"PASS: test_overflow_and_clamp (k={k1:.3f} needs {uv_pack.next_pow2(k1 * 1024)}; at 4096 k={r['k']:.3f}: "
          f"'{uv_pack.result_text(r)}', fill {r['fill_pct']:.1f} % of the layout)")


def test_directions():
    reset()
    m = mat('DIR')
    up = quad_obj('UP', [(0, 0, 0.6, 0.1), (1, 0, 0.1, 0.5)], mats=[m, m])
    up['fss_uv_direction'] = 'UPRIGHT'
    fl = quad_obj('FLIPPED', [(0, 1, 0.5, 0.05)], mats=[m])
    fl['fss_uv_direction'] = 'FLIP'
    quad_obj('FREE', [(i * 0.5, 2, 0.3, 0.07) for i in range(12)], mats=[m] * 12)
    r = uv_pack.pack(m)
    angles = []
    for obj in (up, fl):
        q = uvs(obj).reshape(-1, 4, 2)
        e = q[:, 1] - q[:, 0]
        a = np.abs(np.arctan2(e[:, 1], e[:, 0]))
        if obj is fl:  # Flip: no turn or 180 degrees
            a = np.minimum(a, np.abs(np.pi - a))
        angles.append(float(a.max()))
    assert max(angles) < 1e-4 and r['upright_rotation_err_rad'] < 1e-4 and r['upright_islands'] == 2 and ok(r), r
    assert not r['quarter']
    up['fss_uv_direction'] = 'QUARTER'
    r = uv_pack.measure(m)
    assert r['quarter'] and ok(r), r
    print(f"PASS: test_directions (UPRIGHT keeps its rotation, FLIP turns by 0 or 180 degrees, {max(angles):.1e} rad; "
          f"QUARTER packs)")


def test_linked_and_split():
    reset()
    m = mat('LINK')
    a = quad_obj('LA', [(0, 0, 0.3, 0.2), (1, 0, 0.2, 0.2)], mats=[m, m])
    quad_obj('LB', None, mesh=a.data).location = (5, 0, 0)
    quad_obj('LC', None, mesh=a.data).location = (9, 0, 0)
    r = uv_pack.measure(m)
    assert r['islands'] == 2 and r['objects'] == ['LA', 'LB', 'LC'] and ok(r), r
    # an island spanning two materials is split, each half at its density in its own texture
    reset()
    ma, mb = mat('SPLIT_A'), mat('SPLIT_B', 2048)
    me = bpy.data.meshes.new('SP')
    me.from_pydata([(0, 0, 0), (0.3, 0, 0), (0.6, 0, 0), (0.6, 0.3, 0), (0.3, 0.3, 0), (0, 0.3, 0)], [],
                   [(0, 1, 4, 5), (1, 2, 3, 4)])
    uvl = me.uv_layers.new(name='UVMap')
    lv = np.zeros(8, np.int64)
    me.loops.foreach_get('vertex_index', lv)
    co = np.array([(0, 0), (0.3, 0), (0.6, 0), (0.6, 0.3), (0.3, 0.3), (0, 0.3)]) * 0.5
    uvl.data.foreach_set('uv', co[lv].ravel())
    me.materials.append(ma)
    me.materials.append(mb)
    me.polygons.foreach_set('material_index', [0, 1])
    obj = quad_obj('SP', None, mesh=me)
    assert [m_.name for m_ in uv_pack.texture_sets()] == ['SPLIT_A', 'SPLIT_B']
    rows = [uv_pack.pack(ma), uv_pack.pack(mb)]
    uv = uvs(obj)
    d = [quad_density(uv[f * 4:(f + 1) * 4] * np.array([w, w]), 30, 30) for f, w in ((0, 4096), (1, 2048))]
    assert all(r_['islands'] == 1 and ok(r_) for r_ in rows) and max(abs(x - 20.48) for x in d) / 20.48 < 1e-4, d
    print(f"PASS: test_linked_and_split (3 users, 2 islands packed once; split halves {[round(x, 4) for x in d]} "
          "px/cm)")


def test_zero_area_and_spike():
    reset()
    m = mat('ZERO')
    zo = quad_obj('ZO', [(0, 0, 0.3, 0.3), (1, 0, 0.2, 0.2)], mats=[m, m],
                  uv_rects=[(0.1, 0.1, 0.2, 0.2), (0.5, 0.5, 0.3, 0.0)])
    before = uvs(zo)
    r = uv_pack.pack(m)
    after = uvs(zo)
    assert r['zero_area_islands'] == 1 and np.abs(after[4:] - before[4:]).max() < 1e-7 and ok(r), r
    assert np.abs(after[:4] - before[:4]).max() > 1e-3  # the other island moved
    assert r['uv_zero_islands'] == 0, r  # the line island is left out, so its triangles are no needles
    # islands with a zero-area spike (a degenerate UV triangle sticking out) among small islands
    reset()
    m = mat('SPIKE', 1024)
    verts, faces, uv_co = [], [], []
    for i in range(6):
        b = len(verts)
        x = i * 1.0
        verts += [(x, 0, 0), (x + 0.2, 0, 0), (x + 0.2, 0.2, 0), (x, 0.2, 0), (x + 0.5, 0.1, 0)]
        faces += [(b, b + 1, b + 2, b + 3), (b + 1, b + 4, b + 2)]
        uv_co += [(0.0, 0.0), (0.2, 0.0), (0.2, 0.2), (0.0, 0.2), (0.2, 1.0)]  # vertex b+4 on the line x = 0.2
    me = bpy.data.meshes.new('SPK')
    me.from_pydata(verts, [], faces)
    uvl = me.uv_layers.new(name='UVMap')
    lv = np.zeros(len(me.loops), np.int64)
    me.loops.foreach_get('vertex_index', lv)
    uvl.data.foreach_set('uv', (np.array(uv_co) * 0.1)[lv].ravel())
    me.materials.append(m)
    quad_obj('SPK', None, mesh=me)
    quad_obj('SPK_SMALL', [(i * 0.3, 3, 0.04 + 0.01 * (i % 4), 0.05) for i in range(40)], mats=[m] * 40)
    r = uv_pack.measure(m)
    # the spikes are needles (3D area, no UV area) inside islands with area (decision 118)
    assert ok(r) and r['uv_zero_islands'] == 6 and r['uv_zero_objects'] == ['SPK'], r
    print(f"PASS: test_zero_area_and_spike (line island kept unchanged; spike set gap {r['min_gap_px']:.2f} px, "
          f"0 overlaps, 6 needle islands reported)")


def build_shared():
    """SHARED on SEL_A (selected) and OTHER (not selected), PRIVATE on SEL_A, FUR (Keep UVs) on HAIR."""
    reset()
    shared, private, fur = mat('SHARED'), mat('PRIVATE'), mat('FUR')
    fur.fss_uv_keep_uvs = True
    a = quad_obj('SEL_A', [(0, 0, 0.3, 0.2), (1, 0, 0.2, 0.2)], mats=[shared, private])
    b = quad_obj('OTHER', [(0, 1, 0.3, 0.3), (1, 1, 0.1, 0.4)], mats=[shared, shared])
    c = quad_obj('HAIR', [(0, 2, 0.1, 0.4)], mats=[fur])
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj == a)
    bpy.context.view_layer.objects.active = a
    return a, b, c, shared, private, fur


def all_uvs():
    return {obj.name: uvs(obj).copy() for obj in bpy.data.objects if obj.type == 'MESH'}


def test_pack_operator_and_undo():
    a, b, c, shared, _private, fur = build_shared()
    pins_before = {o.name: o.data.uv_layers.active.name for o in (a, b, c)}
    bpy.ops.ed.undo_push(message='before pack')
    before = all_uvs()
    assert bpy.ops.fss.uv_pack_texture_set(material='SHARED') == {'FINISHED'}
    after = all_uvs()
    # every face of SHARED moved, also on OTHER (not selected); PRIVATE and FUR untouched
    assert np.abs(after['OTHER'] - before['OTHER']).max() > 1e-3
    assert np.abs(after['SEL_A'][:4] - before['SEL_A'][:4]).max() > 1e-3
    assert np.abs(after['SEL_A'][4:] - before['SEL_A'][4:]).max() == 0.0
    assert np.abs(after['HAIR'] - before['HAIR']).max() == 0.0
    # selection, active object, active UV maps restored; no temporary data left
    assert [o.name for o in bpy.context.selected_objects] == ['SEL_A'] and bpy.context.active_object == a
    assert {o.name: o.data.uv_layers.active.name for o in (a, b, c)} == pins_before
    assert not [m for m in bpy.data.meshes if m.name.startswith('FSS_PACK_TMP')]
    assert not [o for o in bpy.data.objects if o.name.startswith('FSS_PACK_TMP')]
    report = bpy.data.texts[uv_pack.REPORT_TEXT_NAME].as_string()
    assert '# Pack: 1 texture set(s)' in report and '## SHARED: ' in report, report
    assert 'Included, not selected: 1 object(s): OTHER' in report, report
    assert uv_marks._results['SHARED']['written']
    # undo restores the UVs
    undone = 'not testable'
    try:
        bpy.ops.ed.undo()
        restored = all_uvs()
        if all(np.array_equal(restored[name], before[name]) for name in before):
            undone = 'restored'
        else:
            undone = 'NOT restored'
    except RuntimeError as ex:
        undone = f'not testable in background ({ex})'
    assert undone != 'NOT restored', undone
    print(f"PASS: test_pack_operator_and_undo (OTHER packed and reported, PRIVATE and FUR unchanged, selection "
          f"restored; undo: {undone})")


def test_edit_mode():
    a, b, _c, shared, _private, _fur = build_shared()
    bpy.ops.object.mode_set(mode='EDIT')
    r = uv_pack.pack(shared)
    assert bpy.context.mode == 'EDIT_MESH' and bpy.context.active_object == a, bpy.context.mode
    bpy.ops.object.mode_set(mode='OBJECT')
    assert r['written'] and ok(r)
    # the written UVs survive leaving Edit Mode: SHARED islands at 20.48 px/cm
    q = uvs(b).reshape(-1, 4, 2) * 4096
    d = quad_density(q[0], 30, 30)
    assert abs(d - 20.48) / 20.48 < 1e-4, d
    print(f"PASS: test_edit_mode (packed from Edit Mode, back in Edit Mode, OTHER at {d:.4f} px/cm)")


def test_check_all_and_keep():
    a, b, c, shared, private, fur = build_shared()
    before = all_uvs()
    assert bpy.ops.fss.uv_pack_check_all() == {'FINISHED'}
    after = all_uvs()
    assert all(np.array_equal(after[name], before[name]) for name in before), 'Check All wrote UVs'
    results = {name: r['mode'] for name, r in uv_marks._results.items()}
    assert results == {'SHARED': 'underflow', 'PRIVATE': 'underflow', 'FUR': 'kept'}, results
    assert not any(r['written'] for r in uv_marks._results.values())
    report = bpy.data.texts[uv_pack.REPORT_TEXT_NAME].as_string()
    assert '# Check All: 3 texture set(s)' in report and 'no UVs written' in report, report
    assert '## FUR: kept' in report and 'Keep UVs: left out, UVs unchanged' in report, report
    assert 'Included, not selected' not in report
    # Pack refuses a kept set
    assert bpy.ops.fss.uv_pack_texture_set(material='FUR') == {'CANCELLED'}
    assert np.array_equal(uvs(c), before['HAIR'])
    print(f"PASS: test_check_all_and_keep (UVs identical after Check All; {results})")


def test_faces_without_area():
    reset()
    m = mat('NOAREA')
    me = bpy.data.meshes.new('BROKEN')
    # a quad and a collapsed triangle (two vertices at the same place) with UVs that make a needle
    me.from_pydata([(0, 0, 0), (0.2, 0, 0), (0.2, 0.2, 0), (0, 0.2, 0), (0.2, 0.2, 0)], [],
                   [(0, 1, 2, 3), (1, 4, 2)])
    uvl = me.uv_layers.new(name='UVMap')
    lv = np.zeros(len(me.loops), np.int64)
    me.loops.foreach_get('vertex_index', lv)
    uvl.data.foreach_set('uv', (np.array([(0, 0), (0.2, 0), (0.2, 0.2), (0, 0.2), (0.25, 0.1)]) * 0.1)[lv].ravel())
    me.materials.append(m)
    broken = quad_obj('BROKEN', None, mesh=me)
    clean = quad_obj('CLEAN', [(1, 0, 0.2, 0.2)], mats=[m])
    found = checks.faces_without_area(bpy.context.view_layer)
    assert list(found) == [broken] and found[broken].tolist() == [1], found
    clean.select_set(True)
    assert bpy.ops.fss.find_faces_without_area() == {'FINISHED'}
    assert [o.name for o in bpy.context.selected_objects] == ['BROKEN'] and bpy.context.active_object == broken
    sel = [p.select for p in broken.data.polygons]
    assert sel == [False, True], sel
    r = uv_pack.measure(m)
    assert r['no_area_objects'] == ['BROKEN'], r['no_area_objects']
    uv_pack.write_report([r], 'Check All', 0.1)
    report = bpy.data.texts[uv_pack.REPORT_TEXT_NAME].as_string()
    assert 'WARNING faces without area in 1 object(s): BROKEN' in report, report
    # a triangle without 3D area is not a needle: the UV check leaves it to this check
    assert checks.faces_without_uv_area(bpy.context.view_layer)[0] == {} and r['uv_zero_islands'] == 0, r
    print(f"PASS: test_faces_without_area (threshold {uv_pack.FACE_AREA_MIN_CM2:g} cm2: BROKEN found and selected, its "
          "face 1 selected; the packer's report warns)")


def test_bent_ngons():
    """Decision 104: Find Bent N-gons. A rim face of 20 corners, 10 of them in a line on each long side (100 x 20 mm):
    flat, Blender splits it cleanly (not found); one corner 0.2 mm off the plane, the split has slivers far off the
    face (found, on both users of its mesh); a bent quad (one corner 5 mm up) is no n-gon (not found)."""
    reset()

    def rim(name, lift):
        xs = np.linspace(0, 0.1, 10)
        pts = [(x, 0, 0) for x in xs] + [(x, 0.02, 0) for x in xs[::-1]]
        pts[13] = (pts[13][0], pts[13][1], lift)
        me = bpy.data.meshes.new(name)
        me.from_pydata(pts, [], [list(range(len(pts)))])
        me.update()
        obj = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(obj)
        return obj
    flat = rim('RIM_FLAT', 0.0)
    bent = rim('RIM_BENT', 0.0002)
    twin = bpy.data.objects.new('RIM_BENT_TWIN', bent.data)
    bpy.context.scene.collection.objects.link(twin)
    me = bpy.data.meshes.new('QUAD_BENT')
    me.from_pydata([(0, 0, 0), (0.1, 0, 0), (0.1, 0.1, 0.005), (0, 0.1, 0)], [], [(0, 1, 2, 3)])
    quad = bpy.data.objects.new('QUAD_BENT', me)
    bpy.context.scene.collection.objects.link(quad)
    bpy.context.view_layer.update()  # the new objects join the view layer
    found, faces = checks.bent_ngons(bpy.context.view_layer)
    assert sorted(o.name for o in found) == ['RIM_BENT', 'RIM_BENT_TWIN'] and faces == 1, (found, faces)
    assert found[bent].tolist() == [0]
    flat.select_set(True)
    assert bpy.ops.fss.find_bent_ngons() == {'FINISHED'}
    assert sorted(o.name for o in bpy.context.selected_objects) == ['RIM_BENT', 'RIM_BENT_TWIN']
    assert bent.data.polygons[0].select
    # flattened again: none
    bent.data.vertices[13].co.z = 0.0
    bent.data.update()
    assert checks.bent_ngons(bpy.context.view_layer) == ({}, 0)
    for o in (flat, bent, twin, quad):
        bpy.data.objects.remove(o)
    print(f"PASS: test_bent_ngons (over {checks.BENT_NGON_DEG:g} degrees: the rim bent by 0.2 mm found on both "
          "users and selected; flat, flattened again and a bent quad not found)")


class _Layout:
    """Records what a panel draws (background Blender has no UI to draw into)."""

    def __init__(self, calls):
        self.calls = calls

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            if name == 'operator':
                op = SimpleNamespace()  # panels set operator properties on it
                self.calls.append(('_op', (args[0], op), kwargs))
                return op
            return self if name in ('row', 'column', 'box', 'split', 'grid_flow', 'column_flow') else None
        return call


def draw_panel(cls_name='FSS_PT_uv_marks'):
    calls = []
    getattr(bpy.types, cls_name).draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
    labels = [kw.get('text') for name, _a, kw in calls if name == 'label']
    return calls, labels


def draw_row(material):
    """The block of a texture set in the Packing section (decision 159), through uv_marks.draw_texture_set."""
    calls = []
    uv_marks.draw_texture_set(_Layout(calls), bpy.context, material)
    return calls


def test_panel_rows():
    a, b, c, shared, private, fur = build_shared()
    c.select_set(True)
    uv_marks._results.clear()
    bpy.context.window_manager.fss_uv_pack_active = -1
    r = uv_pack.measure(shared)
    uv_marks._results['SHARED'] = r
    calls, labels = draw_panel()
    assert not [1 for name, _a, _kw in calls if name == 'template_list'], "no list: a block per texture set"
    # the blocks: the selection's texture sets, the active object's first
    assert [m_.name for m_ in uv_marks.texture_set_materials(bpy.context)] == ['SHARED', 'PRIVATE', 'FUR']
    blocks = [args[1].material for name, args, _kw in calls if name == '_op' and args[0] == 'fss.uv_pack_texture_set']
    assert blocks == ['SHARED', 'PRIVATE', 'FUR'], blocks
    assert not [label for label in labels if label and label.startswith('Texture set: ')] and 'Last run' not in labels
    ops = [kw.get('text') for name, _a, kw in calls if name == 'operator' and kw.get('text')]
    # the table's Material rows SHARED and PRIVATE, the object, then the blocks; FUR is Keep UVs; no set highlighted,
    # so the Problems list has a hint and no Recheck
    assert ops == ['Check', 'SHARED', 'PRIVATE', 'SEL_A', 'SHARED', 'Pack', 'PRIVATE', 'Pack', 'FUR', 'Pack',
                   'Pack All (2)'], ops
    assert "Click a texture set's name to see its problems" in labels, labels
    for material, kept in ((shared, False), (private, False), (fur, True)):
        row = draw_row(material)
        props = [args[1] for name, args, kw in row if name == 'prop']
        assert props == ['fss_uv_keep_uvs', 'fss_uv_set_open', 'fss_uv_texture_size', 'fss_uv_margin_px',
                         'fss_uv_keep_pinned', 'fss_uv_scale_fill', 'fss_uv_priority', 'fss_uv_area_use'], props
        texts = [kw.get('text') for name, _a, kw in row if name == 'operator']
        assert texts == ['', material.name, 'Pack'], texts
        packs = [args[1].material for name, args, _kw in row if name == '_op' and args[0] == 'fss.uv_pack_texture_set']
        assert packs == [material.name], packs
    # a closed block shows only its head
    private.fss_uv_set_open = False
    assert [args[1] for name, args, kw in draw_row(private) if name == 'prop'] == ['fss_uv_keep_uvs', 'fss_uv_set_open']
    private.fss_uv_set_open = True
    # the highlighted set's name is drawn pressed
    bpy.context.window_manager.fss_uv_pack_active_name = 'PRIVATE'
    pressed = [kw.get('depress') for name, _a, kw in draw_row(private) if name == 'operator' and kw.get('text') == 'PRIVATE']
    assert pressed == [True], pressed
    bpy.context.window_manager.fss_uv_pack_active_name = ''
    # the name's tooltip: the last run and what is wrong; the warning icon
    tip = uv_marks.FSS_OT_UvTextureSetInfo.description(bpy.context, SimpleNamespace(material='SHARED'))
    assert uv_pack.result_text(r) + ' (checked)' in tip and tip.startswith('SHARED'), tip
    icons = [kw['icon'] for name, _a, kw in draw_row(shared) if name == 'operator' and kw.get('text') == 'SHARED']
    assert icons == ['NONE'], icons
    shared.fss_uv_margin_px = 2
    icons = [kw['icon'] for name, _a, kw in draw_row(shared) if name == 'operator' and kw.get('text') == 'SHARED']
    assert icons == ['ERROR'] and 'Margin under' in uv_marks.FSS_OT_UvTextureSetInfo.description(
        bpy.context, SimpleNamespace(material='SHARED')), icons
    shared.fss_uv_margin_px = 8
    uv_marks._results['SHARED'] = dict(r, mode='overflow', fits_8192=True)
    assert uv_marks.set_problems(shared) == ['Does not fit this texture size'], uv_marks.set_problems(shared)
    uv_marks._results['SHARED'] = r
    assert 'kept' in uv_marks.FSS_OT_UvTextureSetInfo.description(bpy.context, SimpleNamespace(material='FUR'))
    # nothing selected: no list, a hint
    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    bpy.context.view_layer.objects.active = None
    calls, labels = draw_panel()
    assert not [1 for name, _a, _kw in calls if name == 'template_list']
    assert 'Select objects to list their texture sets' in labels, labels
    # while running, only the progress
    uv_marks._progress = {'verb': 'Checking', 'index': 2, 'count': 3, 'set': 'PRIVATE', 'stage': 'Trying layout 1',
                          'fraction': 0.5}
    try:
        calls, _labels = draw_panel()
    finally:
        uv_marks._progress = None
    names = [name for name, _a, _kw in calls]
    ops = [kw.get('text') for name, _a, kw in calls if name == 'operator']
    assert 'progress' in names and ops == ['Cancel'], (names, ops)
    # Pack All with several sets can be cancelled too; one set packing cannot
    uv_marks._progress = {'verb': 'Packing', 'index': 2, 'count': 3, 'set': 'PRIVATE', 'stage': '', 'fraction': 0.5}
    try:
        cancel, _labels = draw_panel()
        assert [kw.get('text') for name, _a, kw in cancel if name == 'operator'] == ['Cancel']
        uv_marks._progress['count'] = 1
        single, _labels = draw_panel()
        assert not [1 for name, _a, _kw in single if name == 'operator']
    finally:
        uv_marks._progress = None
    # half of the second of three sets
    assert [abs(kw['factor'] - 0.5) < 1e-9 for name, _a, kw in calls if name == 'progress'] == [True], calls
    print("PASS: test_panel_rows (a block per texture set with tick, open, select, name and Pack, then size, margin, "
          "Keep Pinned Islands and Target Area; closed shows the head; the highlighted name pressed; the last run in the "
          "tooltip; Pack All (2); progress only while running)")


def test_check_results():
    reset(fmin=0.8, fmax=1.2)
    uv_marks._results.clear()
    panel = bpy.types.FSS_PT_uv_marks_results
    assert not panel.poll(bpy.context), "no results yet: no sub-panel"
    assert bpy.types.FSS_PT_uv_marks_image_results.draw is panel.draw
    sets = {'ROOM': (4096, 1.0), 'SQUEEZED': (2048, 1.0), 'OVER': (2048, 2.0)}
    objects = {}
    for name, (size, side) in sets.items():
        objects[name] = quad_obj('OBJ_' + name, [(0, 0, side, side)], mats=[mat(name, size=size)])
    kept = mat('KEPT')
    kept.fss_uv_keep_uvs = True
    quad_obj('OBJ_KEPT', [(0, 0, 0.5, 0.5)], mats=[kept])
    before = {name: uvs(obj).copy() for name, obj in objects.items()}
    assert bpy.ops.fss.uv_pack_check_all() == {'FINISHED'}
    for name, obj in objects.items():
        assert np.array_equal(uvs(obj), before[name]), f'{name}: Check wrote UVs'
    results = uv_marks._results
    assert {name: results[name]['mode'] for name in sets} == {'ROOM': 'underflow', 'SQUEEZED': 'fit', 'OVER': 'overflow'}, results
    assert panel.poll(bpy.context) and len(uv_marks.measured_results()) == 3, "the kept set has no row"
    # Room: 1 / k with room left, none for a set lowered inside its range, below 1 for an overflow
    assert abs(uv_marks.result_room(results['ROOM']) - 1.0 / results['ROOM']['k']) < 1e-9 and uv_marks.result_room(results['ROOM']) > 1.5
    assert uv_marks.result_room(results['SQUEEZED']) == 1.0 and uv_marks.result_room(results['OVER']) < 1.0
    width, height = results['ROOM']['extent_px']
    assert abs(uv_marks.result_used(results['ROOM']) - width * height / 4096 ** 2) < 1e-9 and uv_marks.result_used(results['OVER']) == 1.0
    # Tightest first, and only the measured sets
    ui_list = SimpleNamespace(filter_name='', bitflag_filter_item=1 << 30)
    flags, order = uv_marks.FSS_UL_CheckResults.filter_items(ui_list, bpy.context, bpy.data, 'materials')
    shown = sorted((position, m.name) for m, flag, position in zip(bpy.data.materials, flags, order) if flag)
    assert [name for _position, name in shown] == ['OVER', 'SQUEEZED', 'ROOM'], shown
    assert sorted(order) == list(range(len(bpy.data.materials))), order

    def row_of(material):
        layout = _Layout([])
        uv_marks.FSS_UL_CheckResults.draw_item(None, bpy.context, layout, bpy.data, bpy.data.materials[material], 0, None, '', 0)
        return layout, layout.calls

    layout, calls = row_of('ROOM')
    bars = [kw for name, _a, kw in calls if name == 'progress']
    assert bars == [{'factor': uv_marks.result_used(results['ROOM']), 'type': 'BAR', 'text': f'{width:.0f} x {height:.0f} / 4096'}], bars
    params = {p.identifier for p in bpy.types.UILayout.bl_rna.functions['progress'].parameters}
    assert set(bars[0]) <= params, params
    assert layout.active is True
    assert f"x{uv_marks.result_room(results['ROOM']):.2f}" in [kw.get('text') for name, _a, kw in calls if name == 'label']
    assert [kw['icon'] for name, _a, kw in calls if name == 'operator'] == ['RESTRICT_SELECT_OFF']
    _layout, calls = row_of('OVER')
    assert [kw['icon'] for name, _a, kw in calls if name == 'operator'] == ['ERROR']
    _layout, calls = row_of('SQUEEZED')
    assert 'full' in [kw.get('text') for name, _a, kw in calls if name == 'label']
    tip = uv_marks.FSS_OT_UvCheckSelect.description(bpy.context, SimpleNamespace(material='ROOM'))
    assert uv_pack.result_text(results['ROOM']) + ' (checked)' in tip and 'select the objects' in tip, tip
    # A click selects every object with the material
    assert bpy.ops.fss.uv_check_select(material='OVER') == {'FINISHED'}
    assert bpy.context.selected_objects == [objects['OVER']], bpy.context.selected_objects
    # The summary: the overflow first, the target it would take
    target = uv_marks.target_density(bpy.context.scene)
    calls, labels = draw_panel('FSS_PT_uv_marks_results')
    drop = uv_marks.result_room(results['OVER'])
    assert '1 of 3 sets overflow' in labels and f'Target {target * drop:.2f} px/cm (x{drop:.2f}), or larger textures' in labels, labels
    assert not [label for label in labels if label and label.startswith('Numbers changed')], labels
    lists = [args[0] for name, args, _kw in calls if name == 'template_list']
    assert lists == ['FSS_UL_check_results'], lists
    # A setting changes: the result is out of date until it is measured again
    for change in (lambda: setattr(bpy.context.scene, 'fss_uv_target_density', 25.0),
                   lambda: setattr(bpy.data.materials['ROOM'], 'fss_uv_margin_px', 4),
                   lambda: setattr(bpy.data.materials['ROOM'], 'fss_uv_texture_size', '2048'),
                   lambda: setattr(bpy.data.materials['ROOM'], uv_marks.MATERIAL_FACTOR_PROP, 0.5),
                   lambda: setattr(objects['ROOM'], 'fss_uv_direction_mark', 'UPRIGHT')):
        for name in results:
            results[name]['generation'] = uv_marks._settings_generation
        change()
        assert uv_marks.is_stale(results['ROOM']), "a change did not mark the results"
    _calls, labels = draw_panel('FSS_PT_uv_marks_results')
    assert 'Numbers changed: press Check again' in labels, labels
    assert row_of('ROOM')[0].active is False
    # Everything fits, one set full; then all have room: how far the target can rise
    bpy.context.scene.fss_uv_target_density = target
    bpy.data.materials['ROOM'].fss_uv_texture_size = '4096'
    setattr(bpy.data.materials['ROOM'], uv_marks.MATERIAL_FACTOR_PROP, 1.0)
    bpy.data.materials['OVER'].fss_uv_texture_size = '8192'
    assert bpy.ops.fss.uv_pack_check_all() == {'FINISHED'}
    assert not any(uv_marks.is_stale(result) for result in uv_marks.measured_results())
    icon, headline, detail = uv_marks.results_summary(target)
    assert (icon, headline) == ('CHECKMARK', 'All 3 sets fit') and detail.startswith('1 full, typical room x'), (headline, detail)
    bpy.data.materials['SQUEEZED'].fss_uv_texture_size = '4096'
    assert bpy.ops.fss.uv_pack_check_all() == {'FINISHED'}
    rooms = [uv_marks.result_room(result) for result in uv_marks.measured_results()]
    assert uv_marks.results_summary(target)[2] == f'Target can rise x{min(rooms):.2f}, to {target * min(rooms):.2f} px/cm', uv_marks.results_summary(target)
    print(f"PASS: test_check_results (no UVs written, tightest first, room x{min(rooms):.2f}, bar, tooltip, select, out of date)")


def test_pack_all():
    a, b, c, shared, private, fur = build_shared()
    uv_marks._results.clear()
    c.select_set(True)  # FUR is listed too, but is Keep UVs
    before = all_uvs()
    assert bpy.ops.fss.uv_pack_all() == {'FINISHED'}
    assert set(uv_marks._results) == {'SHARED', 'PRIVATE'} and all(
        result['written'] for result in uv_marks._results.values()), uv_marks._results
    after_uvs = all_uvs()
    assert not np.array_equal(before['SEL_A'], after_uvs['SEL_A']) and not np.array_equal(before['OTHER'], after_uvs['OTHER'])
    assert np.array_equal(before['HAIR'], after_uvs['HAIR'])  # the unticked set stays
    assert {obj.name for obj in bpy.context.selected_objects} == {'SEL_A', 'HAIR'}
    report = bpy.data.texts[uv_pack.REPORT_TEXT_NAME].as_string()
    assert '# Pack: 2 texture set(s)' in report and 'no UVs written' not in report, report
    # An untick leaves it out, and the button counts what is ticked
    private.fss_uv_keep_uvs = True
    _calls, _labels = draw_panel()
    assert 'Pack All (1)' in [kw.get('text') for name, _a, kw in _calls if name == 'operator']
    private.fss_uv_keep_uvs = False
    print("PASS: test_pack_all (the ticked sets packed in turn, the unticked one left alone, selection kept, reported)")


def test_texture_set_list():
    # more than 5 texture sets: every one is listed, in order, none capped
    reset()
    many = [mat(f'MANY_{index}') for index in range(7)]
    a = quad_obj('MANY_A', [(i * 0.5, 0, 0.2, 0.2) for i in range(7)], mats=many)
    extra = mat('EXTRA_B')
    b = quad_obj('MANY_B', [(0, 2, 0.2, 0.2)], mats=[extra])
    outside = mat('NOT_SELECTED')
    quad_obj('MANY_C', [(0, 4, 0.2, 0.2)], mats=[outside])
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj in (a, b))
    bpy.context.view_layer.objects.active = b
    expected = ['EXTRA_B'] + [f'MANY_{index}' for index in range(7)]
    assert [m_.name for m_ in uv_marks.texture_set_materials(bpy.context)] == expected
    # drawing wrote nothing: the material count and the active index are unchanged; a block per set, in that order
    before = (len(bpy.data.materials), bpy.context.window_manager.fss_uv_pack_active)
    calls, labels = draw_panel()
    assert (len(bpy.data.materials), bpy.context.window_manager.fss_uv_pack_active) == before
    blocks = [args[1].material for name, args, _kw in calls if name == '_op' and args[0] == 'fss.uv_pack_texture_set']
    assert blocks == expected, blocks
    assert not [label for label in labels if label and 'more' in label], labels
    # the active row is kept by name: a new material moving the indices of bpy.data.materials keeps it
    wm = bpy.context.window_manager
    wm.fss_uv_pack_active = list(bpy.data.materials).index(bpy.data.materials['MANY_3'])
    index_before = wm.fss_uv_pack_active
    mat('AAA_FIRST')  # sorts before every other material
    assert wm.fss_uv_pack_active != index_before and bpy.data.materials[wm.fss_uv_pack_active].name == 'MANY_3'
    bpy.data.materials['MANY_3'].name = 'MANY_3_RENAMED'  # a renamed material has no highlighted row any more
    assert wm.fss_uv_pack_active == -1
    # A button on each block selects the objects using that set's material
    buttons = [args[1] for name, args, _kw in draw_row(bpy.data.materials['EXTRA_B'])
               if name == '_op' and args[0] == 'fss.materials_select']
    assert [button.material for button in buttons] == ['EXTRA_B'], buttons
    assert bpy.ops.fss.materials_select(material='EXTRA_B') == {'FINISHED'}
    assert [obj.name for obj in bpy.context.selected_objects] == ['MANY_B'] and bpy.context.view_layer.objects.active.name == 'MANY_B'
    print(f"PASS: test_texture_set_list ({len(expected)} texture sets of 2 selected objects listed, the active "
          "object's first; NOT_SELECTED left out; drawing writes nothing; the highlighted set follows its material "
          "when indices move)")


def test_uv_editor_panel():
    # decision 119: the same Packing section in the UV editor's sidebar, drawn by the same code
    build_shared()
    view3d, image = bpy.types.FSS_PT_uv_marks, bpy.types.FSS_PT_uv_marks_image
    assert (image.bl_space_type, image.bl_region_type, image.bl_category, image.bl_label) == (
        'IMAGE_EDITOR', 'UI', 'FSS MSFS Tools', 'UV Auto Packing'), image
    assert view3d.bl_space_type == 'VIEW_3D' and view3d.draw is image.draw  # one draw function, not a copy
    # only in the UV editor, not in the image viewer
    assert image.poll(SimpleNamespace(space_data=SimpleNamespace(mode='UV')))
    assert not image.poll(SimpleNamespace(space_data=SimpleNamespace(mode='VIEW')))
    calls_3d, _labels = draw_panel('FSS_PT_uv_marks')
    calls_uv, labels = draw_panel('FSS_PT_uv_marks_image')
    strip = [[(name, kw.get('text')) for name, _a, kw in calls] for calls in (calls_3d, calls_uv)]
    assert strip[0] == strip[1], strip[1]
    texts = [kw.get('text') for name, _a, kw in calls_uv if name == 'operator']
    assert 'Pack All (2)' in texts and 'Check' in texts, texts
    # Visibility Scoring stays in the 3D viewport
    assert bpy.types.FSS_PT_visibility.bl_parent_id == 'FSS_PT_uv_marks'
    # the redraw helper tags the UV editor too
    assert set(uv_marks.SPACES) == {'VIEW_3D', 'IMAGE_EDITOR'}
    print(f"PASS: test_uv_editor_panel (IMAGE_EDITOR UI 'FSS MSFS Tools' > Packing draws the same {len(strip[1])} calls "
          "as the 3D viewport's)")


def test_square_size_migration():
    reset()
    sizes = {'OLD_2048_1024': (3, 2), 'OLD_HEIGHT_8192': (None, 5), 'OLD_WIDTH_512': (1, None)}
    for name, (width, height) in sizes.items():
        material = bpy.data.materials.new(name)
        system = material.bl_system_properties_get(do_create=True)
        for key, value in zip(uv_marks.OLD_SIZE_KEYS, (width, height)):
            if value is not None:
                system[key] = value  # the enum's item index, as 0.30.0 to 0.32.0 stored it
    scripted = bpy.data.materials.new('OLD_SCRIPTED')
    scripted['fss_uv_texture_width'] = '8192'  # a custom property written by a script
    untouched = mat('NEW_1024', 1024)
    report = uv_marks.run_migration()
    got = {m_.name: uv_marks.texture_size(m_) for m_ in bpy.data.materials}
    assert got == {'OLD_2048_1024': 2048, 'OLD_HEIGHT_8192': 8192, 'OLD_WIDTH_512': 4096, 'OLD_SCRIPTED': 8192,
                   'NEW_1024': 1024}, got
    assert report['size'] == 4 and report['kept'] == 0, report
    for m_ in bpy.data.materials:
        system = m_.bl_system_properties_get()
        for key in uv_marks.OLD_SIZE_KEYS:
            assert key not in m_ and (system is None or key not in system), (m_.name, key)
    assert uv_marks._migration['size'] == 4
    # idempotent: a second run converts nothing and changes nothing
    again = uv_marks.run_migration()
    assert again['size'] == 0 and {m_.name: uv_marks.texture_size(m_) for m_ in bpy.data.materials} == got, again
    # an old key written again next to a square size: the square size is kept, the old key removed
    untouched.bl_system_properties_get()['fss_uv_texture_width'] = 5
    kept = uv_marks.run_migration()
    assert kept['kept'] == 1 and kept['size'] == 0 and uv_marks.texture_size(untouched) == 1024, kept
    assert 'fss_uv_texture_width' not in untouched.bl_system_properties_get()
    print(f"PASS: test_square_size_migration (2048 x 1024 -> 2048, height 8192 -> 8192, width 512 -> 4096, scripted "
          f"8192; {report['size']} converted, second run none, a newer size kept)")


def test_faces_without_uv_area():
    reset()
    m = mat('NEEDLE', 1024)
    me = bpy.data.meshes.new('NEEDLE')
    # a quad and a triangle with 3D area whose UVs lie on the quad's edge line: a needle inside the quad's island
    me.from_pydata([(0, 0, 0), (0.2, 0, 0), (0.2, 0.2, 0), (0, 0.2, 0), (0.5, 0.1, 0)], [],
                   [(0, 1, 2, 3), (1, 4, 2)])
    uvl = me.uv_layers.new(name='UVMap')
    lv = np.zeros(len(me.loops), np.int64)
    me.loops.foreach_get('vertex_index', lv)
    uvl.data.foreach_set('uv', (np.array([(0, 0), (0.2, 0), (0.2, 0.2), (0, 0.2), (0.2, 1.0)]) * 0.1)[lv].ravel())
    me.materials.append(m)
    needle = quad_obj('NEEDLE', None, mesh=me)
    clean = quad_obj('CLEAN', [(1, 0, 0.2, 0.2)], mats=[m])
    # an island with no UV area at all (a line) is left out of packing: its triangles are not needles
    quad_obj('LINE', [(2, 0, 0.2, 0.2)], mats=[m], uv_rects=[(0.5, 0.5, 0.3, 0.0)])
    # a triangle that is a line in 3D too (its middle vertex 0.01 um off the quad's edge, as an n-gon with a vertex on
    # a straight edge triangulates), with area above FACE_AREA_MIN_CM2 and UVs as its shape: not a needle (decision 153)
    sm = bpy.data.meshes.new('SLIVER')
    sm.from_pydata([(0, 0, 0), (0.2, 0, 0), (0.2, 0.2, 0), (0, 0.2, 0), (0.1, -1e-8, 0)], [],
                   [(0, 1, 2, 3), (0, 4, 1)])
    sl = sm.uv_layers.new(name='UVMap')
    lv = np.zeros(len(sm.loops), np.int64)
    sm.loops.foreach_get('vertex_index', lv)
    sl.data.foreach_set('uv', (np.array([(0, 0), (0.2, 0), (0.2, 0.2), (0, 0.2), (0.1, -1e-8)]) * 0.1 + 0.6)[lv].ravel())
    sm.materials.append(m)
    sliver = quad_obj('SLIVER', None, mesh=sm)
    smd = uv_pack.MeshData(sm)
    cm2 = uv_pack._cm_per_unit(bpy.context.scene) ** 2
    T = smd.UV[smd.TL] * 1024
    a_uv = uv_pack.tri_area(T)
    edge2 = np.max([((T[:, (i + 1) % 3] - T[:, i]) ** 2).sum(1) for i in range(3)], axis=0)
    thin = np.flatnonzero(a_uv <= uv_pack.FLAT_RATIO * edge2)
    a3 = smd.tri_areas_world(sliver.matrix_world, cm2)
    assert smd.TP[thin].tolist() == [1] and a3[thin][0] > uv_pack.FACE_AREA_MIN_CM2, (thin, a3)  # flagged before 153
    found, faces, islands = checks.faces_without_uv_area(bpy.context.view_layer)
    assert list(found) == [needle] and found[needle].tolist() == [1] and (faces, islands) == (1, 1), found
    clean.select_set(True)
    assert bpy.ops.fss.find_faces_without_uv_area() == {'FINISHED'}
    assert [o.name for o in bpy.context.selected_objects] == ['NEEDLE'] and bpy.context.active_object == needle
    sel = [p.select for p in needle.data.polygons]
    assert sel == [False, True], sel
    # the reports list it per texture set: Pack's and Check All's
    r = uv_pack.measure(m)
    assert r['uv_zero_islands'] == 1 and r['uv_zero_objects'] == ['NEEDLE'] and r['zero_area_islands'] == 1, r
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj == clean)
    bpy.context.view_layer.objects.active = clean
    assert bpy.ops.fss.uv_pack_texture_set(material='NEEDLE') == {'FINISHED'}
    warning = ('WARNING triangles without UV area in 1 island(s) of 1 object(s), largest in the layout first: NEEDLE. '
               'They push islands out of the layout')
    for kind in ('Pack', 'Check All'):
        if kind == 'Check All':
            assert bpy.ops.fss.uv_pack_check_all() == {'FINISHED'}
        report = bpy.data.texts[uv_pack.REPORT_TEXT_NAME].as_string()
        block = report[report.index('## NEEDLE: '):]
        assert f'# {kind}: 1 texture set(s)' in report and warning in block and 'Accept + Unwrap' in block, report
    assert [kw['icon'] for name, _a, kw in draw_row(m) if name == 'operator' and kw.get('text') == 'NEEDLE'] == ['ERROR']
    tip = uv_marks.FSS_OT_UvTextureSetInfo.description(bpy.context, SimpleNamespace(material='NEEDLE'))
    assert 'No UV area: NEEDLE (1 face(s))' in tip, tip
    print(f"PASS: test_faces_without_uv_area (threshold {uv_pack.UV_TRI_AREA_MIN_PX2:g} px2: NEEDLE found and its face "
          "1 selected, the line island not counted, the triangle flat in 3D too not counted; Pack and Check All "
          "reports warn per texture set; the row and the details flag it)")


def test_report_order():
    # the report names the objects whose needle islands span the most layout pixels first, not by name
    parts = [(None, [SimpleNamespace(name=n)], None) for n in ('A_SCREW', 'B_CEILING', 'C_BAR')]
    ts = SimpleNamespace(p_uv=np.array([5.0, 900.0, 300.0, 40.0]), lo=np.array([20.0, 20.0, 20.0, 20.0]),
                         cur=np.array([10.0, 10.0, 10.0, 10.0]), part_of=np.array([0, 1, 2, 0]), parts=parts)
    mask = np.array([True, True, True, False])
    names = uv_pack.TextureSet.objects_by_layout_size(ts, mask)
    assert names == ['B_CEILING', 'C_BAR', 'A_SCREW'], names
    print("PASS: test_report_order (B_CEILING 1800 px, C_BAR 600 px, A_SCREW 10 px: largest first)")


def needle_mesh(name, material):
    """A quad and a triangle with 3D area whose UVs lie on the quad's edge line (a needle in the quad's island)."""
    me = bpy.data.meshes.new(name)
    me.from_pydata([(0, 0, 0), (0.2, 0, 0), (0.2, 0.2, 0), (0, 0.2, 0), (0.5, 0.1, 0)], [],
                   [(0, 1, 2, 3), (1, 4, 2)])
    uvl = me.uv_layers.new(name='UVMap')
    lv = np.zeros(len(me.loops), np.int64)
    me.loops.foreach_get('vertex_index', lv)
    uvl.data.foreach_set('uv', (np.array([(0, 0), (0.2, 0), (0.2, 0.2), (0, 0.2), (0.2, 1.0)]) * 0.1)[lv].ravel())
    me.materials.append(material)
    return me


def problem_rows(context=None):
    """The Problems box as drawn: [(operator or 'label', text, icon, operator properties)]."""
    calls = []
    uv_problems.draw(_Layout(calls), context or bpy.context)
    out = []
    for name, args, kw in calls:
        if name == '_op' and args[0] == 'fss.uv_problem_show':
            out.append(('row', kw.get('text'), kw.get('icon'), args[1]))
        elif name == 'label':
            out.append(('label', kw.get('text'), kw.get('icon'), None))
    return out


def test_problem_list():
    # each problem of a texture set is a row; a click checks it again, then shows its faces in Edit Mode, or ticks it
    # as fixed; Recheck collects the rows again; the set's name only has the tooltip
    reset()
    ma, mb = mat('NEEDLE_A', 1024), mat('NEEDLE_B', 1024)
    a = quad_obj('NA', None, mesh=needle_mesh('NA', ma))
    b = quad_obj('NB', None, mesh=needle_mesh('NB', mb))
    b.location = (3, 0, 0)
    found, faces, islands = checks.faces_without_uv_area(bpy.context.view_layer)
    assert set(found) == {a, b} and (faces, islands) == (2, 2), found
    found, faces, islands = checks.faces_without_uv_area(bpy.context.view_layer, mb)
    assert list(found) == [b] and found[b].tolist() == [1] and (faces, islands) == (1, 1), found
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj == a)
    bpy.context.view_layer.objects.active = a
    # no row highlighted: a hint; the name of a set highlights its row and the list shows that set, not checked yet
    bpy.context.window_manager.fss_uv_pack_active_name = ''
    assert problem_rows() == [('label', "Click a texture set's name to see its problems", 'INFO', None)]
    tip = uv_marks.FSS_OT_UvTextureSetInfo.description(bpy.context, SimpleNamespace(material='NEEDLE_A'))
    assert tip.endswith('Click: list its problems below'), tip
    assert bpy.ops.fss.uv_texture_set_info(material='NEEDLE_A') == {'FINISHED'}
    assert problem_rows() == [('label', 'Problems: NEEDLE_A', None, None),
                              ('label', 'Not checked yet: Recheck, Pack or Check All', 'INFO', None)], problem_rows()
    # only the highlighted row's set: NEEDLE_B is not in the table while only NA is selected
    assert bpy.ops.fss.uv_problems_recheck(material='NEEDLE_B') == {'FINISHED'}
    assert problem_rows() == [('label', "Click a texture set's name to see its problems", 'INFO', None)]
    b.select_set(True)
    rows = [r for r in problem_rows() if r[0] == 'row']
    assert [r[1:3] for r in rows] == [('No UV area: NB (1 face(s))', 'UV')], problem_rows()
    assert rows[0][3].material == 'NEEDLE_B' and rows[0][3].index == 0
    tip = uv_problems.FSS_OT_UvProblemShow.description(bpy.context, rows[0][3])
    assert 'Re-unwrap' in tip and 'Click: check it again, then Edit Mode with only those faces selected' in tip, tip
    assert uv_marks.set_problems(mb) == ['No UV area: NB (1 face(s))'], uv_marks.set_problems(mb)
    for v in b.data.vertices:
        v.select = True  # an earlier selection: only the needle face's vertices stay selected
    assert bpy.ops.fss.uv_problem_show(material='NEEDLE_B', index=0) == {'FINISHED'}
    assert bpy.context.mode == 'EDIT_MESH', bpy.context.mode
    assert [o.name for o in bpy.context.selected_objects] == ['NB'] and bpy.context.active_object == b
    bm = bmesh.from_edit_mesh(b.data)
    assert [f.select for f in bm.faces] == [False, True]
    bm.verts.index_update()
    assert [v.select for v in bm.verts] == [False, True, True, False, True]
    assert sorted(tuple(sorted(x.index for x in e.verts)) for e in bm.edges if e.select) == [(1, 2), (1, 4), (2, 4)]
    bpy.ops.object.mode_set(mode='OBJECT')
    # fixed (the needle gets UV area): the click ticks the row, Recheck drops it
    uvl = b.data.uv_layers.active.data
    for loop in b.data.polygons[1].loop_indices:
        if b.data.loops[loop].vertex_index == 4:
            uvl[loop].uv = (0.04, 0.01)
    assert bpy.ops.fss.uv_problem_show(material='NEEDLE_B', index=0) == {'FINISHED'}
    assert bpy.context.mode == 'OBJECT' and uv_problems.rows(mb)[0]['fixed']
    assert [r[2] for r in problem_rows() if r[0] == 'row'] == ['CHECKMARK'] and uv_marks.set_problems(mb) == []
    assert bpy.ops.fss.uv_problems_recheck(material='NEEDLE_B') == {'FINISHED'}
    assert uv_problems.rows(mb) == [] and ('label', 'No problems found', 'CHECKMARK', None) in problem_rows()
    # Check All fills the list of every set it checks
    assert bpy.ops.fss.uv_pack_check_all() == {'FINISHED'}
    assert [r['text'] for r in uv_problems.rows(ma)] == ['No UV area: NA (1 face(s))'], uv_problems.rows(ma)
    print("PASS: test_problem_list (not checked, Recheck, a row per mesh, its click shows the face in Edit Mode, "
          "fixed ticks it, Recheck drops it, Check All fills it)")


def test_shared_material_differences():
    # a shared mesh is packed with its first user's materials: where that user shows another material (here none),
    # the mesh is left out of the set; the report and the set's warning name it and the users without a material
    reset()
    m, other = mat('SHARED'), mat('OTHER')
    solo = quad_obj('SOLO', [(0, 0, 0.2, 0.2)], mats=[m])
    me = quad_obj('A_FIRST', [(0, 0, 0.3, 0.2)]).data
    me.name = 'MESH_LEFT_OUT'
    me.materials.append(None)  # one empty slot: the first user (by name) shows no material
    for name in ('B_USER', 'C_USER'):
        u = quad_obj(name, None, mesh=me)
        u.location = (2, 0, 0)
        u.material_slots[0].link = 'OBJECT'
        u.material_slots[0].material = m
    # packed with the set, one user without a material and one with another
    kept = quad_obj('D_FIRST', [(1, 0, 0.2, 0.2)], mats=[m])
    kept.data.name = 'MESH_IN_SET'
    e = quad_obj('E_USER', None, mesh=kept.data)
    e.material_slots[0].link = 'OBJECT'  # object slot left empty
    f = quad_obj('F_USER', None, mesh=kept.data)
    f.material_slots[0].link = 'OBJECT'
    f.material_slots[0].material = other
    diffs = uv_pack.shared_differences(bpy.context.view_layer, m)
    assert [(d['mesh'], d['in_set'], d['first_user']) for d in diffs] == [
        ('MESH_LEFT_OUT', False, 'A_FIRST'), ('MESH_IN_SET', True, 'D_FIRST')], diffs
    assert diffs[0]['first_shows'] == [None] and diffs[0]['users'] == [('B_USER', ['SHARED']), ('C_USER', ['SHARED'])]
    assert diffs[1]['users'] == [('E_USER', [None]), ('F_USER', ['OTHER'])], diffs[1]
    assert uv_pack.no_material_users(diffs) == ['A_FIRST', 'E_USER'], diffs
    assert uv_pack.shared_differences(bpy.context.view_layer, other)[0]['in_set'] is False  # F_USER's set: left out
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj == solo)
    bpy.context.view_layer.objects.active = solo
    assert bpy.ops.fss.uv_pack_texture_set(material='SHARED') == {'FINISHED'}
    report = bpy.data.texts[uv_pack.REPORT_TEXT_NAME].as_string()
    block = report[report.index('## SHARED: '):]
    assert ("WARNING shared mesh MESH_LEFT_OUT left out, its UVs unchanged: the materials of its first user by name "
            "count, and A_FIRST shows no material where 2 other user(s) show this set: B_USER, C_USER"
            in block), block
    assert ("Shared mesh MESH_IN_SET: packed with the material of its first user D_FIRST; on 1 face(s) other users "
            "show: E_USER no material; F_USER OTHER" in block), block
    assert "WARNING no material on 2 user(s) of shared meshes" in block and "A_FIRST, E_USER" in block, block
    assert 'MESH_LEFT_OUT' not in [p[0].me.name for p in uv_pack.gather(bpy.context.view_layer, m)[0]]
    # the Problems list: a row for the mesh left out (its first user named there), one for the other user without
    # a material; the name's tooltip lists them and the row has the warning icon
    rows = [r for r in problem_rows() if r[0] == 'row']
    assert [r[1:3] for r in rows] == [('Left out: MESH_LEFT_OUT (A_FIRST)', 'UNLINKED'),
                                      ('No material: E_USER', 'MATERIAL')], rows
    tip = uv_marks.FSS_OT_UvTextureSetInfo.description(bpy.context, SimpleNamespace(material='SHARED'))
    assert 'Left out: MESH_LEFT_OUT (A_FIRST)' in tip and 'No material: E_USER' in tip, tip
    assert [kw['icon'] for name, _a, kw in draw_row(m) if name == 'operator' and kw.get('text') == 'SHARED'] == ['ERROR']
    tip = uv_problems.FSS_OT_UvProblemShow.description(bpy.context, rows[0][3])
    assert 'first user by name, A_FIRST, which shows no material where 2 other user(s)' in tip, tip
    # a click makes the first user active (Object Mode) and keeps the selection, so the set stays in the table and
    # its list stays; with the material given, the next click ticks it as fixed
    assert bpy.ops.fss.uv_problem_show(material='SHARED', index=0) == {'FINISHED'}
    assert bpy.context.mode == 'OBJECT' and bpy.context.active_object.name == 'A_FIRST'
    assert sorted(o.name for o in bpy.context.selected_objects) == ['A_FIRST', 'SOLO']
    assert ('label', 'Problems: SHARED', None, None) in problem_rows(), problem_rows()
    first = bpy.data.objects['A_FIRST'].material_slots[0]
    first.link = 'OBJECT'
    first.material = m
    assert bpy.ops.fss.uv_problem_show(material='SHARED', index=0) == {'FINISHED'}
    assert uv_problems.rows(m)[0]['fixed'] and not uv_problems.rows(m)[1]['fixed']
    assert bpy.ops.fss.uv_problem_show(material='SHARED', index=1) == {'FINISHED'}
    assert bpy.context.active_object.name == 'E_USER' and not uv_problems.rows(m)[1]['fixed']
    assert ('label', 'Problems: SHARED', None, None) in problem_rows(), problem_rows()
    print("PASS: test_shared_material_differences (MESH_LEFT_OUT left out by its first user A_FIRST without a "
          "material, MESH_IN_SET packed with F_USER showing OTHER; report, warning, Problems rows and their clicks)")


def ring_obj(name, m, outer=1.0, inner=0.6, y=0.0):
    """A square ring in the XY plane, one island, UVs = its coordinates x 0.1."""
    a, b = (outer - inner) / 2, (outer + inner) / 2
    out = [(0, 0), (outer, 0), (outer, outer), (0, outer)]
    ins = [(a, a), (b, a), (b, b), (a, b)]
    verts = [(px, py + y, 0) for px, py in out + ins]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], [(i, (i + 1) % 4, 4 + (i + 1) % 4, 4 + i) for i in range(4)])
    uvl = me.uv_layers.new(name='UVMap')
    lv = np.zeros(len(me.loops), np.int64)
    me.loops.foreach_get('vertex_index', lv)
    uvl.data.foreach_set('uv', (np.array(verts)[:, :2] * 0.1)[lv].ravel())
    me.materials.append(m)
    return quad_obj(name, None, mesh=me)


def inside_ring(ring, obj, m):
    """How many of the object's quads (4 corners each) lie inside the ring's hole, with the set's gap."""
    q = uvs(ring).reshape(-1, 4, 2) * 4096
    # each of the ring's 4 quads has its outer corners first: corner 3 is on the inner side
    inner = np.array([q[i, 3] for i in range(4)])
    lo, hi = inner.min(0), inner.max(0)
    gap = uv_marks.margin(m)
    corners = uvs(obj).reshape(-1, 4, 2) * 4096
    return int(((corners.min(1) >= lo + gap - 1e-3) & (corners.max(1) <= hi - gap + 1e-3)).all(1).sum())


def test_fill_ring():
    # 25 squares fit the ring's hole: the packer puts all of them inside, and the layout is the ring (Pack Islands, which
    # the packer replaced, left one out and grew beyond the ring)
    reset()
    m = mat('RING')
    ring = ring_obj('RING', m)
    small = quad_obj('SMALL', [(2 + 0.2 * (i % 5), 0.2 * (i // 5), 0.1, 0.1) for i in range(25)], mats=[m] * 25)
    measured = uv_pack.measure(m)
    before = uvs(small).copy()
    r = uv_pack.pack(m)
    assert r['k'] == measured['k'] and np.abs(uvs(small) - before).max() > 1e-3, r
    assert ok(r) and r['margin_violations'] == 0 and r['overlap_tri_pairs'] == 0 and r['fallbacks'] == 0, r
    inside = inside_ring(ring, small, m)
    assert inside == 25, inside
    assert max(r['extent_px']) < 2048 * 1.01, r  # the layout is the ring
    # only moved and turned: the density of every square as asked
    q = uvs(small).reshape(-1, 4, 2) * 4096
    d = [quad_density(p, 10, 10) for p in q]
    assert max(abs(x - 20.48) for x in d) / 20.48 < 1e-4, d
    report_row = uv_pack._set_block(r)
    assert any('placed by the FSS packer' in line for line in report_row), report_row
    # the same input gives the same layout: a set rebuilt the same way
    first = uvs(small).copy()
    reset()
    m = mat('RING')
    ring_obj('RING', m)
    small = quad_obj('SMALL', [(2 + 0.2 * (i % 5), 0.2 * (i // 5), 0.1, 0.1) for i in range(25)], mats=[m] * 25)
    uv_pack.pack(m)
    assert np.array_equal(first, uvs(small)), 'not deterministic'
    print(f"PASS: test_fill_ring (25 of 25 squares inside the ring, k {r['k']:.3f}; gap {r['min_gap_px']:.2f} px, "
          f"0 violations, 0 overlaps; deterministic)")


def turn_of(q):
    """Per quad, the angle of its first edge in degrees."""
    e = q[:, 1] - q[:, 0]
    return np.degrees(np.arctan2(e[:, 1], e[:, 0]))


def tilt_uvs(obj, degrees):
    """Turn each quad's UVs of obj about its own centre."""
    me = obj.data
    uv = uvs(obj).reshape(-1, 4, 2)
    c = uv.mean(1, keepdims=True)
    a = math.radians(degrees)
    R = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    me.uv_layers.active.data.foreach_set('uv', ((uv - c) @ R.T + c).reshape(-1).astype(np.float32))
    me.update()


def test_fill_directions():
    # Upright islands never turn; Flip ones by 0 or 180 degrees; Quarter ones in 90-degree steps; Free ones are
    # straightened by their tightest box first (native UV packer decision 20)
    reset()
    m = mat('FILL_DIR')
    ring = ring_obj('DIR_RING', m)
    up = quad_obj('DIR_UP', [(2 + 0.3 * i, 0, 0.1, 0.1) for i in range(10)], mats=[m] * 10)
    up['fss_uv_direction'] = 'UPRIGHT'
    fl = quad_obj('DIR_FLIP', [(2 + 0.3 * i, 1, 0.1, 0.1) for i in range(10)], mats=[m] * 10)
    fl['fss_uv_direction'] = 'FLIP'
    quarter = quad_obj('DIR_QUARTER', [(2 + 0.3 * i, 2, 0.1, 0.05) for i in range(10)], mats=[m] * 10)
    quarter['fss_uv_direction'] = 'QUARTER'
    free = quad_obj('DIR_FREE', [(2 + 0.3 * i, 3, 0.1, 0.05) for i in range(5)], mats=[m] * 5)
    tilt_uvs(free, 30.0)  # tilted: straightened by the packer
    r = uv_pack.pack(m)
    assert ok(r) and r['upright_rotation_err_rad'] < 1e-4 and r['upright_islands'] == 10, r
    assert r['straightened_islands'] == 5 and r['fallbacks'] == 0, r

    def off_steps(obj, step):
        angles = turn_of(uvs(obj).reshape(-1, 4, 2))
        return float(np.abs(angles - np.round(angles / step) * step).max())

    assert np.abs(turn_of(uvs(up).reshape(-1, 4, 2))).max() < 1e-3
    assert off_steps(fl, 180.0) < 1e-3 and off_steps(quarter, 90.0) < 1e-3 and off_steps(free, 90.0) < 1e-3
    inside = inside_ring(ring, up, m) + inside_ring(ring, fl, m)
    assert inside == 20, inside  # the marked islands were moved into the ring
    for obj, w, h in ((quarter, 10, 5), (free, 10, 5)):  # their size stays
        q = uvs(obj).reshape(-1, 4, 2) * 4096
        assert max(abs(quad_density(p, w, h) - 20.48) for p in q) / 20.48 < 1e-4, obj.name
    print(f"PASS: test_fill_directions (Upright unturned, Flip in 180-degree steps, Quarter in 90-degree steps, five "
          f"Free islands tilted by 30 degrees straightened; k {r['k']:.3f})")


def test_fill_per_island_values():
    """Native UV packer Session 11: the library reads one turn set, base angle and active flag per island. A single
    value given for all (uv_fill.QUARTER, True) once reached the library as an array of one, and fss_uv_place_once read
    past it (an access violation with 16,465 islands). A single value is now repeated, any other length refused."""
    rng = np.random.default_rng(11)
    n, gap = 600, 4.0
    x, y = rng.uniform(0, 3000, (2, n))
    a, b = rng.uniform(3, 60, (2, n))
    tri = np.stack([np.stack([x, y], 1), np.stack([x + a, y], 1), np.stack([x + a * 0.3, y + b], 1)], 1)
    isl = np.arange(n)
    every = np.ones(n, bool)
    full = np.full(n, uv_fill.QUARTER, np.uint8)
    base = uv_fill.straighten(tri, isl, n, every)
    assert np.array_equal(uv_fill.straighten(tri, isl, n, True), base)
    one = uv_fill.place(tri, isl, n, every, uv_fill.QUARTER, gap, base=base, powers=(uv_fill.BOX_POWER,))
    per = uv_fill.place(tri, isl, n, every, full, gap, base=base, powers=(uv_fill.BOX_POWER,))
    assert one is not None and per is not None
    for u, v in zip(one, per):
        assert np.array_equal(u, v)
    assert (per[0] % 2 == 0).all() and (per[0] != 0).any(), np.unique(per[0])  # quarter turns, some taken
    limit = 1200.0
    r_one = uv_fill.repair(tri, isl, n, True, uv_fill.QUARTER, gap, limit, base=base)
    r_per = uv_fill.repair(tri, isl, n, every, full, gap, limit, base=base)
    for u, v in zip(r_one, r_per):
        assert np.array_equal(u, v)
    assert r_per[0].any()
    for bad in (full[:1], full[:-1], np.full(n + 1, uv_fill.QUARTER, np.uint8), full.reshape(-1, 1)):
        for call in (lambda: uv_fill.place(tri, isl, n, every, bad, gap, powers=(uv_fill.BOX_POWER,)),
                     lambda: uv_fill.repair(tri, isl, n, every, bad, gap, limit)):
            try:
                call()
            except ValueError:
                continue
            raise AssertionError(f'turn sets of shape {bad.shape} for {n} islands accepted')
    print(f"PASS: test_fill_per_island_values (one turn set, base or active flag for all equals a full array: "
          f"place, repair, straighten on {n} islands; arrays of other lengths refused)")


def test_fill_rectangle():
    """Native UV packer Session 12 (bake panel decisions 37 and 49): rect=True places each island where the layout's
    width x height grows least, with no limit on the aspect; the default stays the smallest square."""
    rng = np.random.default_rng(12)
    tri, isl = [], []
    sizes = [(1000.0, 12.0)] * 10 + [tuple(rng.uniform(4, 30, 2)) for _ in range(60)]
    for i, (a, b) in enumerate(sizes):
        x, y = rng.uniform(0, 3000, 2)
        tri += [[(x, y), (x + a, y), (x + a, y + b)], [(x, y), (x + a, y + b), (x, y + b)]]
        isl += [i, i]
    tri, isl = np.array(tri), np.array(isl)
    n, gap = len(sizes), 4.0
    active = np.ones(n, bool)
    quarter = np.full(n, uv_fill.QUARTER, np.uint8)
    spans = {}
    for rect in (False, True):
        t, origin, offset = uv_fill.place(tri, isl, n, active, quarter, gap, rect=rect)
        moved = uv_fill.apply(tri.reshape(-1, 2), np.repeat(isl, 3), active, t, origin, offset).reshape(-1, 3, 2)
        seg = np.concatenate([moved[:, [0, 1]], moved[:, [1, 2]], moved[:, [2, 0]]])
        metrics, _offenders = uv_pack.layout_metrics(moved, isl, seg, np.tile(isl, 3), n, gap)
        assert metrics['margin_violations'] == 0 and metrics['overlap_tri_pairs'] == 0, (rect, metrics)
        assert np.abs(uv_pack.tri_area(moved) - uv_pack.tri_area(tri)).max() < 1e-6
        spans[rect] = np.sort(moved.reshape(-1, 2).max(0) - moved.reshape(-1, 2).min(0))
    default = uv_fill.place(tri, isl, n, active, quarter, gap)
    square = uv_fill.place(tri, isl, n, active, quarter, gap, rect=False)
    assert all(np.array_equal(u, v) for u, v in zip(default, square))
    (s0, s1), (r0, r1) = spans[False], spans[True]
    assert s1 >= 1000.0 and r1 >= 1000.0  # the strips' length bounds both
    assert r0 * r1 < 0.6 * s0 * s1, (spans[False], spans[True])  # the rectangle is far smaller (measured 0.48)
    assert r1 / r0 > 4.0, spans[True]  # and far from square
    print(f"PASS: test_fill_rectangle (ten 1000 px strips and 60 small islands: square {s1:.0f} x {s0:.0f} px, "
          f"rectangle {r1:.0f} x {r0:.0f} px, both without overlap and with the gap; the default stays square)")


def test_fill_footprints():
    # the raster's promise: for random triangles, every point of a triangle lies in a cell of its spans
    rng = np.random.default_rng(3)
    T = rng.uniform(0, 40, (400, 3, 2))
    T[:50, 2] = T[:50, 0] + (T[:50, 1] - T[:50, 0]) * 0.3  # lines
    T[50:60, 1:] = T[50:60, 0:1]  # points
    mask = uv_fill.solid_mask_of(T)  # the C++ footprint
    w = rng.dirichlet((1, 1, 1), (len(T), 200))
    P = np.einsum('nsv,nvi->nsi', w, T).reshape(-1, 2)
    cy, cx = np.floor(P[:, 1]).astype(int), np.floor(P[:, 0]).astype(int)
    assert mask[cy, cx].all()
    # placing many shapes: the exact distance between any two is at least the gap
    gap = 8.1
    tri = []
    isl = []
    for i in range(120):
        x, y = rng.uniform(0, 9000, 2)
        a, b = rng.uniform(5, 200, 2)
        c = rng.uniform(0.1, 1.0)
        tri += [[(x, y), (x + a, y), (x + a, y + b * c)], [(x, y), (x + a, y + b * c), (x + a * 0.2, y + b)]]
        isl += [i, i]
    tri = np.array(tri)
    isl = np.array(isl)
    active = np.ones(120, bool)
    active[7] = False  # not placed: stays where it is
    t, origin, offset = uv_fill.place(tri[isl != 7], isl[isl != 7], 120, active, np.full(120, uv_fill.QUARTER, np.uint8), gap)
    moved = uv_fill.apply(tri.reshape(-1, 2), np.repeat(isl, 3), active, t, origin, offset).reshape(-1, 3, 2)
    assert np.array_equal(moved[isl == 7], tri[isl == 7])
    keep = isl != 7
    seg = np.concatenate([moved[keep][:, [0, 1]], moved[keep][:, [1, 2]], moved[keep][:, [2, 0]]])
    seg_isl = np.tile(isl[keep], 3)
    remap = np.searchsorted(np.unique(isl[keep]), isl[keep])
    metrics, _offenders = uv_pack.layout_metrics(moved[keep], remap, seg, np.tile(remap, 3), 119, gap)
    assert metrics['margin_violations'] == 0 and metrics['overlap_tri_pairs'] == 0, metrics
    assert len(seg_isl) == len(seg)
    assert moved[keep].reshape(-1, 2).min() >= gap * 0.5 - 1e-6
    # scale unchanged: the triangles' areas
    assert np.abs(uv_pack.tri_area(moved) - uv_pack.tri_area(tri)).max() < 1e-6
    print(f"PASS: test_fill_footprints (conservative spans for triangles, lines and points; 119 shapes placed, gap "
          f"{metrics['min_gap_px']:.2f} px for {gap} px, areas unchanged)")


def _reference_fill():
    """tests/uv_fill_reference.py: the Python placement the C++ library replaced (native UV packer step b)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('uv_fill_reference', REPO_ROOT / 'tests' / 'uv_fill_reference.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_fill_native_matches_reference():
    # for islands that do not turn, the C++ placement and repair give the Python reference's layouts exactly (step b;
    # the turns of step c are not in the reference)
    ref = _reference_fill()
    assert uv_fill.error() is None, uv_fill.error()
    rng = np.random.default_rng(11)
    T = rng.uniform(0, 60, (300, 3, 2))
    T[:40, 2] = T[:40, 0] + (T[:40, 1] - T[:40, 0]) * 0.4
    T[40:50, 1:] = T[40:50, 0:1]
    assert np.array_equal(uv_fill.solid_mask_of(T), ref.solid_mask(*ref.spans(T)))
    cases = 0
    for seed in range(12):
        rng = np.random.default_rng(100 + seed)
        n = int(rng.integers(20, 160))
        tri, isl = [], []
        for i in range(n):
            x, y = rng.uniform(-300, 2400, 2)
            a, b = rng.uniform(3, 260, 2)
            c = rng.uniform(0.05, 1.0)
            tri += [[(x, y), (x + a, y), (x + a, y + b * c)], [(x, y), (x + a, y + b * c), (x + a * c, y + b)]]
            isl += [i, i]
            if i % 7 == 3:  # a ring: islands go inside
                tri += [[(x, y + b), (x + a, y + b), (x + a, y + b + 6)], [(x, y + b), (x + 6, y + b), (x, y - 40)]]
                isl += [i, i]
        tri, isl = np.array(tri, np.float64), np.array(isl)
        active = rng.random(n) > 0.05
        rng.random(n)  # (the turns the reference allowed: drawn to keep the sets as they were)
        gap = float(rng.choice([2.0, 4.0, 8.1, 16.0]))
        fixed = (rng.random(n) > 0.85) if seed % 2 else None
        a = uv_fill.place(tri, isl, n, active, None, gap, fixed, powers=(uv_fill.BOX_POWER,))  # the reference's order
        b = ref.place(tri, isl, n, active, np.zeros(n, bool), gap, fixed)
        assert (a is None) == (b is None), seed
        if a is not None:
            for x_, y_ in zip(a, b):
                assert np.array_equal(x_, y_), (seed, 'place')
        limit = 2048.0 if seed % 3 else (1600.0, 900.0)
        fixed_r = (rng.random(n) > 0.8) if seed % 2 == 0 else None
        a = uv_fill.repair(tri, isl, n, active, None, gap, limit, fixed_r)
        b = ref.repair(tri, isl, n, active, np.zeros(n, bool), gap, limit, fixed_r)
        for x_, y_ in zip(a[:5], b[:5]):
            assert np.array_equal(x_, y_), (seed, 'repair')
        assert a[5] == b[5], (seed, 'repair area')
        cases += 1
    print(f"PASS: test_fill_native_matches_reference (footprints of 300 triangles, lines and points; {cases} random "
          f"sets placed and repaired, rings, pinned islands, square and oblong limits, no turns: identical to the Python "
          f"reference)")


def test_refuses_without_library():
    # no Python fallback (native UV packer decision 13): without the C++ library Pack and Check refuse, UVs untouched
    reset()
    m = mat('NOLIB', 1024)
    obj = quad_obj('NOLIB', [(0, 0, 1, 1), (2, 0, 1, 1)], mats=[m, m])
    before = uvs(obj).copy()
    saved = dict(uv_fill._lib)
    uv_fill._lib.update(tried=True, dll=None, error='the C++ packer (fss_uv_pack.dll) could not be loaded: test')
    try:
        for op in (lambda: bpy.ops.fss.uv_pack_texture_set(material='NOLIB'), bpy.ops.fss.uv_pack_check_all):
            try:
                result = op()
            except RuntimeError as exc:  # background Blender raises the operator's ERROR report
                assert 'cannot run' in str(exc), exc
            else:
                assert result == {'CANCELLED'}, result
    finally:
        uv_fill._lib.clear()
        uv_fill._lib.update(saved)
    assert np.array_equal(uvs(obj), before)
    assert uv_fill.error() is None
    print("PASS: test_refuses_without_library (Pack and Check All refuse with the reason, UVs unchanged)")


def test_pack_fallback():
    # should the raster hold no layout, the islands stay on the shelves of the preparation: apart, at their densities,
    # and the report says so
    reset()
    m = mat('SHELVES', 1024)
    quad_obj('SHELF', [(i * 0.3, 3, 0.04 + 0.01 * (i % 4), 0.05) for i in range(40)], mats=[m] * 40)
    original = uv_fill.place
    calls = []

    def nothing(*args, **kwargs):
        calls.append(1)
        return None

    uv_fill.place = nothing
    try:
        r = uv_pack.measure(m)
    finally:
        uv_fill.place = original
    assert calls and r['fallbacks'] == len(calls) and ok(r), r
    assert any('could not hold' in line for line in uv_pack._set_block(r))
    r = uv_pack.measure(m)
    assert r['fallbacks'] == 0 and ok(r), r
    print(f"PASS: test_pack_fallback (no raster layout: {len(calls)} pack(s) left on shelves, 0 violations, reported)")


def test_layout_corner():
    """The block moves to the scene's corner, by whole pixels, and nothing else changes; measuring moves nothing."""
    reset(0.9, 1.1)
    scene = bpy.context.scene
    assert scene.fss_uv_pack_corner == 'BOTTOM_LEFT'
    m = mat('CORNER')
    rects = [(i * 0.6, 0, 0.3 + 0.02 * i, 0.2) for i in range(10)] + [(7, 0, 0.1, 0.1)]
    uv_rects = [(0.01 * i, 0.02, 0.1, 0.1) for i in range(10)] + [(0.7, 0.7, 0.0, 0.1)]  # the last has no UV area
    obj = quad_obj('CO', rects, mats=[m] * len(rects), uv_rects=uv_rects)
    line = np.array([(0.7, 0.7), (0.7, 0.7), (0.7, 0.8), (0.7, 0.8)])

    def block():
        uv = uvs(obj)
        assert np.abs(uv[-4:] - line).max() < 1e-6, uv[-4:]  # the island without UV area keeps its UVs
        return uv[:-4], uv[:-4].min(0), uv[:-4].max(0)

    base = uv_pack.pack(m)
    _uv, lo0, hi0 = block()
    assert ok(base) and base['mode'] == 'underflow' and base['corner'] == 'BOTTOM_LEFT' and hi0.max() < 0.9, base
    pixel = 1 / 4096
    for corner, right, top in (('TOP_LEFT', False, True), ('TOP_RIGHT', True, True), ('BOTTOM_RIGHT', True, False),
                               ('BOTTOM_LEFT', False, False)):
        scene.fss_uv_pack_corner = corner
        before = uvs(obj).copy()
        measured = uv_pack.measure(m)
        assert np.array_equal(uvs(obj), before), corner  # Check All's measure writes nothing, on any corner
        r = uv_pack.pack(m)
        _uv, lo, hi = block()
        assert ok(r) and r['corner'] == corner and abs(r['k'] - base['k']) < 1e-3, (corner, r)
        assert abs(measured['k'] - r['k']) < 1e-9, (measured['k'], r['k'])
        assert np.abs((hi - lo) - (hi0 - lo0)).max() < 2e-3, (corner, hi - lo, hi0 - lo0)  # the same extent
        for axis, far in ((0, right), (1, top)):
            if far:  # as far from the far edge as the layout is from the origin, on the whole pixel below
                assert hi[axis] <= 1.0 - lo0[axis] + 2e-3 and 1.0 - hi[axis] < lo0[axis] + 2 * pixel + 2e-3, (corner, hi)
            else:
                assert lo[axis] < lo0[axis] + 2e-3, (corner, lo)
    # beyond the texture: the layout keeps the corner and spills past the opposite edges; the size asked for stays
    m.fss_uv_texture_size = '256'
    scene.fss_uv_pack_corner = 'BOTTOM_LEFT'
    over = uv_pack.pack(m)
    assert over['mode'] == 'overflow' and over['k'] > 1.0, over
    scene.fss_uv_pack_corner = 'TOP_LEFT'
    r = uv_pack.pack(m)
    _uv, lo, hi = block()
    assert abs(r['k'] - over['k']) < 1e-2 and r['needed_size'] == over['needed_size'], (r['k'], over['k'])
    assert hi[1] <= 1.0 and lo[1] < 0.0 and lo[0] >= 0.0, (lo, hi)
    assert any('corner Top-Left' in text for text in uv_pack._set_block(r)), uv_pack._set_block(r)
    scene.fss_uv_pack_corner = 'BOTTOM_LEFT'
    print(f"PASS: test_layout_corner (4 corners at k {base['k']:.3f}, overflow k {r['k']:.2f} spills to V {lo[1]:.2f})")


class _Recorder:
    """Records what a panel draws (background Blender has no UI to draw into)."""

    def __init__(self, calls):
        self.calls = calls

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return self if name in ('row', 'column', 'box', 'split', 'operator') else None
        return call


def draw_islands(obj):
    calls = []
    uv_islands.draw(_Recorder(calls), bpy.context, obj)
    return calls, [kwargs.get('text') for name, _args, kwargs in calls if name == 'label']


def test_island_list():
    reset(0.9, 1.1)
    wm = bpy.context.window_manager
    scene = bpy.context.scene
    view_layer = bpy.context.view_layer
    a, b = mat('ISL_A'), mat('ISL_B')
    # four islands of 1 x 1 m, 1 x 1, 2 x 1 and 1 x 1, seen 1.0, 0.5, not at all, 0.25; the last in another texture set
    rects = [(0, 0, 1, 1), (2, 0, 1, 1), (4, 0, 2, 1), (7, 0, 1, 1)]
    obj = quad_obj('ISL', rects, mats=[a, a, a, b])
    other = quad_obj('ISL_OTHER', [(0, 3, 3, 3)], mats=[a])  # in the same set: the list reads this mesh only
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    # No visibility data: every multiplier x1.00, and the list says so
    uv_islands.sync(obj, scene, view_layer, wm)
    assert [row.factor for row in wm.fss_uv_island_rows] == [1.0] * 4 and uv_islands._state['stale']
    wm.fss_uv_islands_open = True
    _calls, labels = draw_islands(obj)
    assert 'No visibility data: multipliers are x1.00' in labels, labels

    # With data, through the packer's own path (a saved file is what makes it read visibility)
    folder = Path(tempfile.mkdtemp(prefix='fss_islands_'))
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'islands.blend'))
    obj = bpy.data.objects['ISL']
    other = bpy.data.objects['ISL_OTHER']
    a, b = bpy.data.materials['ISL_A'], bpy.data.materials['ISL_B']
    scene = bpy.context.scene
    view_layer = bpy.context.view_layer
    scores = {'ISL': np.array([1.0, 0.5, 0.0, 0.25], np.float32), 'ISL_OTHER': np.array([1.0], np.float32)}
    facing = {'ISL': np.array([1.0, 0.5, 0.0, 0.5], np.float32), 'ISL_OTHER': np.array([1.0], np.float32)}

    def stand_in(user, uv_name=None, vis_path=None, use_cache=True):
        areas = np.array([p.area for p in user.data.polygons], np.float32)
        return {'stale': False, 'face_scores': scores[user.data.name], 'orig_areas': areas, 'vis_omega': None,
                'unocc_omega': None, 'object_score': 0.5, 'island_values': {}, 'face_facing': facing[user.data.name],
                # a file with Ambient 0.1 (decision 133): never-lit faces are flagged, islands floored at 0.1
                'ambient': 0.1, 'face_never_seen': scores[user.data.name] <= 0.0}

    real = visibility_core.get_object_visibility
    visibility_core.get_object_visibility = stand_in
    try:
        uv_islands.sync(obj, scene, view_layer, wm)
        rows = wm.fss_uv_island_rows
        # highest density first; a never-lit island takes the file's Ambient x0.10; the numbers stay with the islands
        got = [(row.number, row.material, round(row.factor, 3)) for row in rows]
        assert got == [(1, 'ISL_A', 1.0), (2, 'ISL_A', 0.5), (4, 'ISL_B', 0.25), (3, 'ISL_A', 0.1)], got
        assert [row.high for row in rows] == sorted((row.high for row in rows), reverse=True)
        # the packer's own values: the texture set with all its objects gives each island the same numbers
        parts, _conflicts = uv_pack.gather(view_layer, a)
        ts = uv_pack.TextureSet(a, parts, scene, {})
        part = next(i for i, p in enumerate(parts) if p[1][0] == obj)
        isl = ts.face_isl[part]
        for row, position in zip(rows, range(len(rows))):
            if row.material != 'ISL_A':
                continue
            k = isl[np.searchsorted(parts[part][2], uv_islands._state['faces'][position][0])]
            assert abs(row.low - ts.lo[k]) < 1e-4 and abs(row.high - ts.hi[k]) < 1e-4, (row.low, ts.lo[k])
            assert abs(row.area - ts.a3[k]) < 1e-1 and abs(row.now - ts.cur[k]) < 1e-3, (row.area, ts.a3[k])
        by_number = {row.number: row for row in rows}
        target = uv_marks.target_density(scene)
        assert abs(by_number[1].high - target * 1.1) < 1e-4 and abs(by_number[3].low - target * 0.9 * 0.1) < 1e-4
        assert (by_number[1].seen, by_number[3].seen) == (1.0, 0.0) and by_number[3].faces == 1
        assert abs(by_number[3].area - 20000.0) < 1e-1, by_number[3].area

        # The Islands tick off: every island of this object counts as fully visible and faces the cameras (decision 139)
        obj.fss_uv_use_visibility = False
        uv_islands.sync(obj, scene, view_layer, wm)
        assert all(abs(row.high - target * 1.1) < 1e-4 and abs(row.low - target * 0.9) < 1e-4 for row in rows)
        obj.fss_uv_use_visibility = True
        uv_islands.sync(obj, scene, view_layer, wm)
        by_number = {row.number: row for row in rows}
        assert abs(by_number[3].low - target * 0.9 * 0.1) < 1e-4

        # Visibility off on the material ISL_A: its islands count as fully visible on every object; ISL_B keeps it
        setattr(a, uv_marks.MATERIAL_VIS_PROP, False)
        uv_islands.sync(obj, scene, view_layer, wm)
        by_number = {row.number: row for row in rows}
        for number in (1, 2, 3):
            row = by_number[number]
            assert row.factor == 1.0 and abs(row.high - target * 1.1) < 1e-4 and abs(row.low - target * 0.9) < 1e-4, number
        assert abs(by_number[4].factor - 0.25) < 1e-6, by_number[4].factor
        ts_off = uv_pack.TextureSet(a, parts, scene, {})
        assert np.allclose(ts_off.vis, 1.0), "the packer ignores visibility for the whole material, other objects too"
        setattr(a, uv_marks.MATERIAL_VIS_PROP, True)
        uv_islands.sync(obj, scene, view_layer, wm)
        by_number = {row.number: row for row in rows}
        assert abs(by_number[3].low - target * 0.9 * 0.1) < 1e-4

        # Density: the range; after Pack or Check All, the value at that set's t; a kept set says so
        row = by_number[1]
        assert uv_islands.density_text(row) == f'{row.low:.2f} - {row.high:.2f}', uv_islands.density_text(row)
        uv_marks._results['ISL_A'] = {'t': 0.5, 'mode': 'fit'}
        assert uv_islands.density_text(row) == f'{(row.low + row.high) / 2:.2f}', uv_islands.density_text(row)
        uv_marks._results.pop('ISL_A')

        # A refill keeps the active island: island 3 was the first row without data, and is still active
        assert rows[wm.fss_uv_island_active].number == 3, rows[wm.fss_uv_island_active].number
        assert obj.mode == 'OBJECT'  # a refill is not a click
        wm.fss_uv_island_active = 0
        assert obj.mode == 'EDIT'  # a click is
        bpy.ops.object.mode_set(mode='OBJECT')
        uv_islands.sync(obj, scene, view_layer, wm)
        assert wm.fss_uv_island_active == 0 and obj.mode == 'OBJECT'

        # Drawing writes nothing and asks for no refill while the key holds
        calls, labels = draw_islands(obj)
        assert not uv_islands._pending and not any(
            name == 'operator' and args[0] not in ('fss.uv_island_select', 'fss.uv_island_sort', 'fss.uv_island_override_set',
                                                   'fss.uv_island_override_clear', 'fss.uv_island_untick')
            for name, args, _kw in calls)
        assert labels[0] == '#', labels
        titles = [kw['text'] for name, args, kw in calls if name == 'operator' and args[0] == 'fss.uv_island_sort']
        assert titles == ['Area', 'Multiplier', 'Density px/cm'], titles
        assert [name for name, _args, _kw in calls].count('template_list') == 1
        assert ['Material', 'ISL_A'] == labels[1:3] and '100 % of its surface' in labels, labels
        assert labels[labels.index('Facing') + 1] == '1.00', labels
        assert labels[labels.index('Visibility') + 1] == 'x1.00', labels
        # Multiplier is the final number: the scene's 1.1 at full facing, and the floor x0.10 with no range left at facing 0
        assert abs(by_number[1].multiplier - 1.1) < 1e-4 and abs(by_number[3].multiplier - 0.09) < 1e-4, (
            by_number[1].multiplier, by_number[3].multiplier)
        # facing moves the top of the range: the never-seen island, facing 0, has no range left
        assert by_number[3].high == by_number[3].low and abs(by_number[2].high - by_number[2].low - target * 0.2 * 0.5 * 0.5) < 1e-4
        # Sorting: a click on a title sorts by that column, highest first, and a second click reverses. The rows keep their
        # indices, so the list's active row and its faces stay right
        rows = wm.fss_uv_island_rows
        assert wm.fss_uv_island_sort == 'DENSITY' and not wm.fss_uv_island_sort_reverse

        def shown(value):
            order = uv_islands.island_order(rows, wm.fss_uv_island_sort, wm.fss_uv_island_sort_reverse)
            assert sorted(order) == list(range(len(rows))), order
            return [value(rows[i]) for i in sorted(range(len(rows)), key=order.__getitem__)]

        numbers_before = [row.number for row in rows]
        for key, value in (('AREA', lambda r: r.area), ('MULTIPLIER', lambda r: r.multiplier), ('DENSITY', uv_islands.density_value)):
            bpy.ops.fss.uv_island_sort(sort_by=key)
            assert wm.fss_uv_island_sort == key and not wm.fss_uv_island_sort_reverse
            values = shown(value)
            assert values == sorted(values, reverse=True) and values[0] > values[-1], (key, values)
        bpy.ops.fss.uv_island_sort(sort_by='DENSITY')
        assert wm.fss_uv_island_sort_reverse
        values = shown(uv_islands.density_value)
        assert values == sorted(values), values
        bpy.ops.fss.uv_island_sort(sort_by='DENSITY')
        assert not wm.fss_uv_island_sort_reverse and [row.number for row in rows] == numbers_before
        # An island without an area stays last either way
        fake = [SimpleNamespace(area=9.0, multiplier=0.0, high=0.0, low=0.0, kept=False, material='', status='no UV area', number=9),
                SimpleNamespace(area=1.0, multiplier=1.0, high=1.0, low=1.0, kept=False, material='', status='', number=1),
                SimpleNamespace(area=2.0, multiplier=1.0, high=1.0, low=1.0, kept=False, material='', status='', number=2)]
        assert uv_islands.island_order(fake, 'AREA', False) == [2, 1, 0] and uv_islands.island_order(fake, 'AREA', True) == [2, 0, 1]
        # What the list asks: the order, and the filter field still works
        ask = uv_islands.FSS_UL_UvIslands.filter_items
        plain = SimpleNamespace(filter_name='', bitflag_filter_item=1 << 30, use_filter_invert=False)
        flags, order = ask(plain, bpy.context, wm, 'fss_uv_island_rows')
        assert flags == [] and order == uv_islands.island_order(rows, 'DENSITY', False), (flags, order)
        plain.filter_name = f'{rows[0].number} *'
        flags, _order = ask(plain, bpy.context, wm, 'fss_uv_island_rows')
        assert flags[0] and sum(1 for flag in flags if flag) == 1, flags
        # A bar under each number, against the list's largest; the largest row fills it
        fills = {'AREA': [], 'MULTIPLIER': [], 'DENSITY': []}
        for index, row in enumerate(rows):
            calls = []
            uv_islands.FSS_UL_UvIslands.draw_item(None, bpy.context, _Recorder(calls), wm, row, 0, wm, 'fss_uv_island_active', index)
            bars = [kw['factor'] for name, _a, kw in calls if name == 'progress']
            assert len(bars) == 3 and all(0.0 <= bar <= 1.0 for bar in bars), bars
            assert all(kw['text'] == ' ' for name, _a, kw in calls if name == 'progress')
            for key, bar in zip(fills, bars):
                fills[key].append(bar)
        assert all(abs(max(values) - 1.0) < 1e-6 for values in fills.values()), fills
        assert abs(fills['AREA'][[row.number for row in rows].index(3)] - 1.0) < 1e-6, fills  # the 2 x 1 m island

        # visibility data from before facing: the list says so
        facing_before = dict(facing)
        facing.update(ISL=None)
        uv_islands.sync(obj, scene, view_layer, wm)
        _calls, labels = draw_islands(obj)
        assert labels[0] == 'No facing data: run Update Visibility once', labels
        assert labels[labels.index('Facing') + 1] == 'no data: top of the range', labels
        facing.update(facing_before)
        uv_islands.sync(obj, scene, view_layer, wm)
        rows = wm.fss_uv_island_rows

        # What makes the rows out of date: a mark, a kept set, a changed UV
        key = uv_islands._key(obj, scene)
        obj.fss_uv_density_own, obj.fss_uv_density_min, obj.fss_uv_density_max = True, 0.5, 0.5
        assert uv_islands._key(obj, scene) != key
        draw_islands(obj)
        assert uv_islands._pending  # the refill is scheduled, not done in the draw
        assert abs(rows[0].high - target * 1.1) < 1e-4
        uv_islands._pending = False
        uv_islands.sync(obj, scene, view_layer, wm)
        assert abs(wm.fss_uv_island_rows[0].high - target * 1.1 * 0.5) < 1e-4  # the scene freedom x the mark
        obj.fss_uv_density_own = False
        uv_islands.sync(obj, scene, view_layer, wm)
        key = uv_islands._key(obj, scene)
        obj.data.update()
        bpy.context.view_layer.update()
        assert uv_islands._key(obj, scene) != key, 'a geometry update must refresh the list'
        uv_islands.sync(obj, scene, view_layer, wm)

        # A click on a row, from Object Mode, enters Edit Mode with the island's faces; the next click moves the selection
        rows = wm.fss_uv_island_rows
        assert obj.mode == 'OBJECT'
        wm.fss_uv_island_active = 3
        assert obj.mode == 'EDIT'

        def selected():
            bm = bmesh.from_edit_mesh(obj.data)
            return [face.index for face in bm.faces if face.select]

        assert selected() == [2], selected()  # island 3, the never-seen one, is the last row
        wm.fss_uv_island_active = 0
        assert selected() == [0], selected()
        # Select Faces, for the row already active, from Object Mode too
        bpy.ops.object.mode_set(mode='OBJECT')
        assert bpy.ops.fss.uv_island_select() == {'FINISHED'} and obj.mode == 'EDIT'
        assert selected() == [0], selected()
        _calls, labels = draw_islands(obj)  # in Edit Mode the rows stay
        assert '#' in labels and not uv_islands._pending
        bpy.ops.object.mode_set(mode='OBJECT')

        # A shared mesh, an object with no list yet in Edit Mode, and a mesh the packer does not take
        twin = bpy.data.objects.new('ISL_TWIN', obj.data)
        scene.collection.objects.link(twin)
        view_layer.update()
        uv_islands.sync(obj, scene, view_layer, wm)
        assert uv_islands._state['users'] == 2
        _calls, labels = draw_islands(obj)
        assert any(text and text.startswith('Mesh shared by 2') for text in labels), labels
        no_uv = bpy.data.meshes.new('ISL_NO_UV')
        no_uv.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0)], [], [(0, 1, 2)])
        plain = bpy.data.objects.new('ISL_NO_UV', no_uv)
        scene.collection.objects.link(plain)
        view_layer.update()
        uv_islands.sync(plain, scene, view_layer, wm)
        _calls, labels = draw_islands(plain)
        assert len(wm.fss_uv_island_rows) == 0 and any('no UV map' in (text or '') for text in labels), labels
        assert uv_pack.object_islands(plain, scene, view_layer) is None
    finally:
        visibility_core.get_object_visibility = real
        wm.fss_uv_islands_open = False
    print("PASS: test_island_list (the packer's values per island, highest density first, floor x0.10, seen share, "
          "range or value at t, refill after the draw, Select Faces and a click in Edit Mode, shared mesh, no UV map)")


def test_island_override():
    """Set by hand: a multiplier or a density on ticked islands, stored on the faces, final for Pack."""
    reset(0.9, 1.1)
    wm = bpy.context.window_manager
    scene = bpy.context.scene
    view_layer = bpy.context.view_layer
    target = uv_marks.target_density(scene)
    m = mat('OVR')
    obj = quad_obj('OVR', [(0, 0, 0.2, 0.2), (1, 0, 0.2, 0.2), (2, 0, 0.2, 0.2), (3, 0, 0.2, 0.2)], mats=[m, m, m, m])
    view_layer.objects.active = obj
    obj.select_set(True)
    uv_islands.sync(obj, scene, view_layer, wm)
    rows = wm.fss_uv_island_rows
    assert uv_marks.face_overrides(obj.data) is None and all(row.override == 0.0 for row in rows)

    # Nothing ticked: Set and Clear cannot run
    assert not bpy.ops.fss.uv_island_override_set.poll() and not bpy.ops.fss.uv_island_override_clear.poll()

    def by_number():
        return {row.number: row for row in wm.fss_uv_island_rows}

    # A multiplier on two islands: final, whatever the marks say (no range left)
    by_number()[1].ticked = by_number()[2].ticked = True
    wm.fss_uv_override_kind, wm.fss_uv_override_multiplier = 'MULTIPLIER', 0.5
    assert bpy.ops.fss.uv_island_override_set() == {'FINISHED'}
    rows = by_number()
    for number in (1, 2):
        assert abs(rows[number].low - target * 0.5) < 1e-4 and abs(rows[number].high - target * 0.5) < 1e-4
        assert abs(rows[number].multiplier - 0.5) < 1e-4 and abs(rows[number].override - 0.5) < 1e-6
        assert rows[number].ticked and not rows[number].override_mixed
    assert rows[3].override == 0.0 and abs(rows[3].high - target * 1.1) < 1e-4  # the others keep theirs

    # A density is stored as a multiplier of the target density: only the multiplier is on the faces
    for number in (1, 2):
        rows[number].ticked = False
    rows[3].ticked = True
    wm.fss_uv_override_kind, wm.fss_uv_override_density = 'DENSITY', 40.96
    assert bpy.ops.fss.uv_island_override_set() == {'FINISHED'}
    rows = by_number()
    assert abs(rows[3].override - 2.0) < 1e-5 and abs(rows[3].low - 40.96) < 1e-3, rows[3].override
    values = uv_marks.face_overrides(obj.data)
    assert sorted(np.round(values, 4).tolist()) == [0.0, 0.5, 0.5, 2.0], values

    # Pack gives exactly that, the other island at the top of its range (the set fits)
    r = uv_pack.pack(m)
    assert r['written'] and r['t'] == 1.0, r
    q = uvs(obj).reshape(-1, 4, 2) * uv_marks.texture_size(m)
    got = [quad_density(q[i], 20, 20) for i in range(4)]
    wanted = sorted([target * 0.5, target * 0.5, target * 2.0, target * 1.1])
    assert np.allclose(sorted(got), wanted, atol=0.05), (got, wanted)

    # Saved with the file, and a new sync reads it back
    folder = Path(tempfile.mkdtemp(prefix='fss_override_'))
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'override.blend'))
    bpy.ops.wm.open_mainfile(filepath=str(folder / 'override.blend'))
    obj = bpy.data.objects['OVR']
    scene, view_layer, wm = bpy.context.scene, bpy.context.view_layer, bpy.context.window_manager
    assert sorted(np.round(uv_marks.face_overrides(obj.data), 4).tolist()) == [0.0, 0.5, 0.5, 2.0]
    view_layer.objects.active = obj
    uv_islands.sync(obj, scene, view_layer, wm)

    # From Edit Mode (a click on a row goes there): it stays there, and the value is on the mesh after leaving
    rows = by_number()
    three = next(row for row in rows.values() if abs(row.override - 2.0) < 1e-5)
    three.ticked = True
    wm.fss_uv_override_kind, wm.fss_uv_override_multiplier = 'MULTIPLIER', 1.5
    bpy.ops.object.mode_set(mode='EDIT')
    assert bpy.ops.fss.uv_island_override_set() == {'FINISHED'} and obj.mode == 'EDIT'
    bpy.ops.object.mode_set(mode='OBJECT')
    assert sorted(np.round(uv_marks.face_overrides(obj.data), 4).tolist()) == [0.0, 0.5, 0.5, 1.5]

    # The highest value of an island counts, and the list warns (faces joined, or seams removed, after setting)
    me = obj.data
    uv_marks.set_face_overrides(me, np.array([0]), 3.0)
    md = uv_pack.MeshData(me)
    faces = np.arange(len(me.polygons))
    isl, _bl, _bl_isl = uv_pack.part_islands(md, faces)
    joined = uv_pack.TextureSet(bpy.data.materials['OVR'], [(md, [obj], faces)], scene, {})
    assert joined.override[isl[0]] == 3.0 and not joined.override_mixed[isl[0]], joined.override
    obj2 = quad_obj('OVR2', [(0, 3, 2, 1)], mats=[bpy.data.materials['OVR']], uv_rects=None)
    bm = bmesh.new()
    bm.from_mesh(obj2.data)
    bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if abs(e.verts[0].co.x - e.verts[1].co.x) > 0.5], cuts=1, use_grid_fill=True)
    bm.to_mesh(obj2.data)
    bm.free()
    uv_marks.set_face_overrides(obj2.data, np.array([0]), 0.7)
    md2 = uv_pack.MeshData(obj2.data)
    faces2 = np.arange(len(obj2.data.polygons))
    mix = uv_pack.TextureSet(bpy.data.materials['OVR'], [(md2, [obj2], faces2)], scene, {})
    assert mix.n == 1 and abs(mix.override[0] - 0.7) < 1e-6 and mix.override_mixed[0] and abs(mix.lo[0] - target * 0.7) < 1e-4, (
        mix.n, mix.override, mix.override_mixed)

    # Clear: back to the marks; the mesh loses the attribute when none is left
    view_layer.objects.active = obj
    uv_islands.sync(obj, scene, view_layer, wm)
    for row in wm.fss_uv_island_rows:
        row.ticked = True
    assert bpy.ops.fss.uv_island_untick() == {'FINISHED'} and not any(row.ticked for row in wm.fss_uv_island_rows)
    for row in wm.fss_uv_island_rows:
        row.ticked = True
    assert bpy.ops.fss.uv_island_override_clear() == {'FINISHED'}
    assert uv_marks.face_overrides(obj.data) is None and uv_marks.OVERRIDE_KEY not in obj.data.attributes
    assert all(row.override == 0.0 and abs(row.high - target * uv_marks.scene_freedom(scene)[1]) < 1e-4 for row in wm.fss_uv_island_rows)

    # A row Pack leaves alone has no tick box; a tick does not reach it
    row = wm.fss_uv_island_rows[0]
    row.status = 'no UV area'
    assert not uv_islands.can_override(row)
    calls = []
    uv_islands.FSS_UL_UvIslands.draw_item(None, bpy.context, _Recorder(calls), wm, row, 0, wm, 'fss_uv_island_active', 0)
    assert not any(name == 'prop' for name, _a, _k in calls), calls
    print('PASS: test_island_override (multiplier and density final for Pack, saved with the file, from Edit Mode, highest wins with a warning, Clear)')


def test_pack_progress():
    """The bar of a Pack: real stages in order, between 0 and 1; it never goes back."""
    reset(0.5, 1.5)
    m = mat('PROGRESS')
    quad_obj('PROGRESS', [(0, 0, 1, 1), (2, 0, 1, 1)], mats=[m, m])
    bpy.context.view_layer.update()
    stages = []
    assert uv_pack.pack(m, progress=lambda text, fraction: stages.append((text, fraction)))['written']
    texts = [text for text, _f in stages]
    assert texts[0] == 'Reading the islands' and texts[-1] == 'Writing the UVs' and texts[-2] == 'Measuring the layout', texts
    assert any(text.startswith('Trying layout 1 of at most') for text in texts), texts
    fractions = [fraction for _t, fraction in stages]
    assert fractions == sorted(fractions) and all(0.0 <= f <= 1.0 for f in fractions), stages
    stages.clear()
    assert not uv_pack.measure(m, progress=lambda text, fraction: stages.append(text))['written'] and 'Writing the UVs' not in stages, stages
    # A later round of packs does not take the bar back
    real = uv_autoseam._redraw_sidebar_now
    uv_autoseam._redraw_sidebar_now = lambda spaces: None
    uv_marks._progress = {'verb': 'Packing', 'index': 1, 'count': 1, 'set': 'X', 'stage': '', 'fraction': 0.0}
    try:
        uv_marks._on_stage('one', 0.9)
        uv_marks._on_stage('two', 0.2)
        assert uv_marks._progress['fraction'] == 0.9 and uv_marks._progress['stage'] == 'two', uv_marks._progress
    finally:
        uv_marks._progress = None
        uv_autoseam._redraw_sidebar_now = real
    print("PASS: test_pack_progress (stages in order, the bar only goes forward)")


def test_partly_seen():
    """The scene's Partly Seen Islands: 1 any seen part counts for the whole island, 0.5 the seen share, 0 only an island
    seen whole; 0.75 and 0.25 biased either way; the minimum holds, the list follows."""
    reset(1.0, 1.0)
    m = mat('PARTLY')
    # One island of two faces sharing an edge and its UVs: 1 m and 3 m wide, the first seen; and a second island, a tiny
    # seen face beside a large unseen one
    verts = [(0, 0, 0), (1, 0, 0), (4, 0, 0), (0, 1, 0), (1, 1, 0), (4, 1, 0),
             (0, 2, 0), (0.1, 2, 0), (9.9, 2, 0), (0, 3, 0), (0.1, 3, 0), (9.9, 3, 0)]
    faces = [(0, 1, 4, 3), (1, 2, 5, 4), (6, 7, 10, 9), (7, 8, 11, 10)]
    me = bpy.data.meshes.new('PARTLY')
    me.from_pydata(verts, [], faces)
    layer = me.uv_layers.new(name='UVMap')
    lv = np.zeros(len(me.loops), np.int64)
    me.loops.foreach_get('vertex_index', lv)
    layer.data.foreach_set('uv', (np.array(verts)[:, :2] * 0.05)[lv].ravel())
    me.materials.append(m)
    obj = bpy.data.objects.new('PARTLY', me)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.update()
    folder = Path(tempfile.mkdtemp(prefix='fss_partly_'))
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'partly.blend'))
    obj = bpy.data.objects['PARTLY']
    m = bpy.data.materials['PARTLY']
    scene = bpy.context.scene
    view_layer = bpy.context.view_layer
    scores = np.array([0.8, 0.0, 0.8, 0.0], np.float32)

    def stand_in(user, uv_name=None, vis_path=None, use_cache=True):
        return {'stale': False, 'face_scores': scores, 'orig_areas': np.array([p.area for p in user.data.polygons], np.float32),
                'vis_omega': None, 'unocc_omega': None, 'object_score': 0.5, 'island_values': {}, 'face_facing': None,
                # the brightest face (Island Value 100 %), so only Partly Seen decides how the seen share counts;
                # Partly Seen never takes an island below the file's Ambient
                'island_percentile': 1.0, 'ambient': 0.1}

    def factors():
        parts, _conflicts = uv_pack.gather(view_layer, m)
        ts = uv_pack.TextureSet(m, parts, scene, {})
        return ts.vis[ts.face_isl[0][0]], ts.vis[ts.face_isl[0][2]], ts

    real = visibility_core.get_object_visibility
    visibility_core.get_object_visibility = stand_in
    try:
        # the first island is 25 % seen, the second 0.1 m of 9.9 m, both with score 0.8; the minimum is 0.1
        expected = {1.0: (0.8, 0.8), 0.75: (0.8 * 0.25 ** (1 / 3), 0.8 * (0.1 / 9.9) ** (1 / 3)), 0.5: (0.2, 0.1), 0.25: (0.1, 0.1), 0.0: (0.1, 0.1)}
        assert scene.fss_uv_partly_seen_value == 1.0  # the default (decision 132)
        for value, (want_first, want_second) in expected.items():
            scene.fss_uv_partly_seen_value = value
            first, second, ts = factors()
            assert abs(first - want_first) < 1e-4 and abs(second - want_second) < 1e-4, (value, first, second)
        # 0.25 is the cube of the share, above the minimum for a larger share
        assert abs(uv_marks.partly_seen_factor(0.8, 0.25) - 0.8 ** 3) < 1e-9 and abs(uv_marks.partly_seen_factor(0.5, 0.5) - 0.5) < 1e-9
        # An island seen whole loses nothing at any value, 0 included
        assert all(uv_marks.island_visibility(0.8, 1.0, value) == 0.8 for value in expected)
        scene.fss_uv_partly_seen_value = 0.75
        first, second, ts = factors()
        assert abs(ts.lo[ts.face_isl[0][0]] - scene.fss_uv_target_density * first) < 1e-3
        # The list follows the slider, and Pack still meets the density
        wm = bpy.context.window_manager
        uv_islands.sync(obj, scene, view_layer, wm)
        key = uv_islands._key(obj, scene)
        scene.fss_uv_partly_seen_value = 0.5
        assert uv_islands._key(obj, scene) != key
        uv_islands.sync(obj, scene, view_layer, wm)
        assert abs(max(row.factor for row in wm.fss_uv_island_rows) - 0.2) < 1e-5
        result = uv_pack.pack(m)
        assert result['margin_violations'] == 0 and result['overlap_tri_pairs'] == 0, result
    finally:
        visibility_core.get_object_visibility = real
        scene.fss_uv_partly_seen_value = uv_marks.DEFAULT_PARTLY_SEEN
    # The panel draws it in Advanced
    calls = []
    bpy.types.FSS_PT_uv_marks_advanced.draw(SimpleNamespace(layout=_Recorder(calls)), bpy.context)
    assert any(name == 'prop' and args[1] == 'fss_uv_partly_seen_value' for name, args, _kw in calls), calls
    print("PASS: test_partly_seen (1 whole island, 0.75 and 0.25 biased, 0.5 the seen share, 0 only seen whole; the minimum holds; the list and Pack follow)")


def strip_obj(name, m, uv_pts, xyz_scale=0.01):
    """One island: a row of quads sharing their edges. uv_pts: the lower corners then the upper corners in texture
    pixels of a 256 texture (UV = px / 256); 3D: the same points x xyz_scale metres in the XY plane."""
    n = len(uv_pts) // 2
    verts = [(x * xyz_scale, y * xyz_scale, 0.0) for x, y in uv_pts]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], [(i, i + 1, n + i + 1, n + i) for i in range(n - 1)])
    layer = me.uv_layers.new(name='UVMap')
    lv = np.zeros(len(me.loops), np.int64)
    me.loops.foreach_get('vertex_index', lv)
    layer.data.foreach_set('uv', (np.array(uv_pts, np.float64) / 256.0)[lv].ravel())
    me.materials.append(m)
    return quad_obj(name, None, mesh=me)


def centre_faces_brute(q_px, face_tris):
    """How many faces hold a texel centre: every lattice point (i + .5, j + .5) of each triangle's box tested by the
    signs of its edges (independent of uv_pack.texel_centres_hit). q_px: loop positions; face_tris: per face its
    triangles as loop index triples."""
    count = 0
    for tris in face_tris:
        found = False
        for tri in tris:
            t = q_px[list(tri)]
            lo, hi = t.min(0), t.max(0)
            for x in np.arange(math.ceil(lo[0] - 0.5), math.floor(hi[0] - 0.5) + 1) + 0.5:
                for y in np.arange(math.ceil(lo[1] - 0.5), math.floor(hi[1] - 0.5) + 1) + 0.5:
                    d = [(t[(i + 1) % 3, 0] - t[i, 0]) * (y - t[i, 1]) - (t[(i + 1) % 3, 1] - t[i, 1]) * (x - t[i, 0])
                         for i in range(3)]
                    if min(d) >= -1e-9 or max(d) <= 1e-9:
                        found = True
        count += found
    return count


def face_tris_of(obj):
    me = obj.data
    me.calc_loop_triangles()
    tris = {}
    for lt in me.loop_triangles:
        tris.setdefault(lt.polygon_index, []).append(tuple(lt.loops))
    return [tris[i] for i in range(len(me.polygons))]


def test_thin_face_floor():
    """Decision 160: low visibility never makes an island's thinnest face thinner than 1 texel at the bottom of its
    range; the floor stops at visibility 1.0, an island set by hand keeps its value, MIN_FACE_TEXELS = 0 is the old rule."""
    reset(1.0, 1.0)
    m = mat('THIN')  # 4096, target 20.48 px/cm
    # three islands of one object (UV = 3D x 0.1): 10 x 0.1 cm, 10 x 0.02 cm and 10 x 10 cm; one 10 x 0.02 cm set by hand
    rects = [(0, 0, 0.1, 0.001), (0, 0.01, 0.1, 0.0002), (0, 0.02, 0.1, 0.1)]
    quad_obj('THIN', rects, mats=[m] * 3)
    hand = quad_obj('THIN_HAND', [(0, 0.2, 0.1, 0.0002)], mats=[m])
    uv_marks.set_face_overrides(hand.data, np.array([0]), 0.05)
    folder = Path(tempfile.mkdtemp(prefix='fss_thin_'))
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'thin.blend'))
    m = bpy.data.materials['THIN']
    scene = bpy.context.scene
    view_layer = bpy.context.view_layer

    def stand_in(user, uv_name=None, vis_path=None, use_cache=True):
        n = len(user.data.polygons)
        return {'stale': False, 'face_scores': np.full(n, 0.2, np.float32),
                'orig_areas': np.array([p.area for p in user.data.polygons], np.float32), 'vis_omega': None,
                'unocc_omega': None, 'object_score': 0.2, 'island_values': {}, 'face_facing': None,
                'island_percentile': 1.0, 'ambient': 0.1}

    def texture_set():
        parts, _conflicts = uv_pack.gather(view_layer, m)
        ts = uv_pack.TextureSet(m, parts, scene, {})
        by_part = {p[1][0].name: i for i, p in enumerate(parts)}
        isl = {name: ts.face_isl[i] for name, i in by_part.items()}
        return ts, [isl['THIN'][0], isl['THIN'][1], isl['THIN'][2], isl['THIN_HAND'][0]]

    real = visibility_core.get_object_visibility
    visibility_core.get_object_visibility = stand_in
    try:
        target = uv_marks.target_density(scene)  # 20.48 as a float32
        ts, (a, b, c, h) = texture_set()
        assert np.allclose(ts.vis[[a, b, c]], 0.2), ts.vis
        # a: 0.1 cm thick needs 10 px/cm, x0.49 of the target; b: 0.02 cm would need x2.44, stops at x1.00
        # thinnest face 2 x area / longest edge of a triangle: 0.4096 px now (at 4.096 px/cm)
        assert abs(ts.thin_px[a] - 0.4096) < 1e-3 and abs(ts.cur[a] - 4.096) < 1e-6, (ts.thin_px[a], ts.cur[a])
        assert abs(ts.lo[a] - 4.096 / ts.thin_px[a]) < 1e-6 and abs(ts.lo[a] - 10.0) < 2e-3, ts.lo[a]
        assert abs(ts.raised_to[a] - ts.lo[a] / target) < 1e-9, (ts.lo[a], ts.raised_to[a])
        assert abs(ts.lo[b] - target) < 1e-6 and ts.raised_to[b] == 1.0, (ts.lo[b], ts.raised_to[b])
        assert abs(ts.lo[c] - 0.2 * target) < 1e-6 and not ts.raised[c], ts.lo[c]  # thick enough at x0.20
        assert abs(ts.lo[h] - 0.05 * target) < 1e-6 and not ts.raised[h], ts.lo[h]  # set by hand: final
        # the heatmap reads the same range
        values = uv_pack.face_densities([bpy.data.objects['THIN']], scene, view_layer)['THIN'][0]
        assert abs(values[0] - ts.lo[a]) < 1e-6 and abs(values[1] - target) < 1e-6, values
        r = uv_pack.pack(m)
        assert ok(r) and r['raised_islands'] == 2, r
        report = chr(10).join(uv_pack._set_block(r))
        assert 'Raised above their visibility so that the thinnest face is 1 px thick' in report and '2 island(s) of THIN' in report, report
        q = uvs(bpy.data.objects['THIN']).reshape(-1, 4, 2) * 4096
        d = [quad_density(q[0], 10, 0.1), quad_density(q[1], 10, 0.02), quad_density(q[2], 10, 10)]
        thick = [min(np.linalg.norm(p[1] - p[0]), np.linalg.norm(p[2] - p[1])) for p in q]
        assert abs(d[0] - 10.0) < 3e-3 and thick[0] >= 1.0 - 1e-4, (d, thick)  # 1 texel thick
        assert abs(d[1] - target) < 1e-3 * target and thick[1] < 1.0, (d, thick)  # at most visibility 1.0
        assert abs(d[2] - 0.2 * target) < 1e-3, d
        qh = uvs(bpy.data.objects['THIN_HAND']).reshape(-1, 4, 2) * 4096
        assert abs(quad_density(qh[0], 10, 0.02) - 0.05 * target) < 1e-3, quad_density(qh[0], 10, 0.02)
        # The switch off: the old rule
        uv_pack.MIN_FACE_TEXELS = 0.0
        try:
            ts, (a, b, c, h) = texture_set()
            assert np.allclose(ts.lo[[a, b, c]], 0.2 * target) and not ts.raised.any(), ts.lo
            assert abs(ts.lo[h] - 0.05 * target) < 1e-6
        finally:
            uv_pack.MIN_FACE_TEXELS = 1.0
    finally:
        visibility_core.get_object_visibility = real
    print(f"PASS: test_thin_face_floor (0.1 cm face at visibility 0.2 raised to {d[0]:.2f} px/cm, {thick[0]:.3f} px "
          f"thick; 0.02 cm stops at {d[1]:.2f} px/cm, x1.00; a thick island and one set by hand unchanged; switch off: "
          "the old densities)")


def test_texel_alignment():
    """Decision 161: an island with faces between texel centres moves by less than a texel so that its faces hold one;
    the smallest move between equal counts, the margin kept (else the next best move), the density unchanged, kept
    pinned islands not moved; ALIGN_STEPS = 0 moves nothing; after Pack the count agrees with a brute-force count."""
    reset()
    m = mat('ALIGN', size=256, margin=2)
    m.fss_uv_keep_pinned = True
    # a strip of four quads, 1 x 0.5 px each, y 10.7 to 11.2: no row of centres (10.5, 11.5) inside
    strip = strip_obj('STRIP', m, [(10 + i, 10.7) for i in range(5)] + [(10 + i, 11.2) for i in range(5)])
    # the same strip pinned (Keep Pinned Islands on: kept), far from it
    pinned = strip_obj('PINNED', m, [(100 + i, 100.7) for i in range(5)] + [(100 + i, 101.2) for i in range(5)])
    me = pinned.data
    me.attributes.new(name='.pn.' + me.uv_layers.active.name, type='BOOLEAN', domain='CORNER')
    me.uv_layers.active.pin.foreach_set('value', np.ones(len(me.loops), bool))
    view_layer = bpy.context.view_layer
    scene = bpy.context.scene

    def aligned(steps=8):
        parts, _conflicts = uv_pack.gather(view_layer, m)
        ts = uv_pack.TextureSet(m, parts, scene, {})
        ts.build_layout()
        Q = ts.uv0 - ts.origin
        k, ext = ts._extent(Q)
        res = {'Q': Q, 'k': k, 'ext': ext, 'outside': 0, 'outside_isl': None, 't': 1.0}
        old = uv_pack.ALIGN_STEPS
        uv_pack.ALIGN_STEPS = steps
        try:
            out = uv_pack.align_to_texels(ts, res)
        finally:
            uv_pack.ALIGN_STEPS = old
        moves = {}
        for pi, (_md, users, _faces) in enumerate(parts):
            loops = ts.part_of[ts.loop_isl] == pi
            delta = (out['Q'][loops] - Q[loops]) * 256
            assert np.allclose(delta, delta[0], atol=1e-9), "a move is a translation of the whole island"
            moves[users[0].name] = tuple(np.round(delta[0], 6))
        return out, moves, ts

    out, moves, ts = aligned()
    assert moves['STRIP'] == (0.0, -0.25) and moves['PINNED'] == (0.0, 0.0), moves
    assert out['texel_faces'] == 8 and out['texel_faces_before'] == 8 and out['texel_faces_after'] == 4, out
    assert out['texel_shifted'] == 1 and out['texel_kept_for_margin'] == 0, out
    # switched off: nothing moves, the counts stay
    out, moves, _ts = aligned(0)
    assert moves['STRIP'] == (0.0, 0.0) and out['texel_faces_after'] == 8, (moves, out)
    # a square 2.1 px below the strip (margin 2): the moves down break the margin, the strip goes up 3/8 instead
    below = strip_obj('BELOW', m, [(10, 2.6), (14, 2.6), (10, 8.6), (14, 8.6)])
    out, moves, ts = aligned()
    assert moves['STRIP'] == (0.0, 0.375) and moves['BELOW'] == (0.0, 0.0), moves
    assert out['texel_faces_after'] == 4, out
    px = ts.px(out['Q'])
    kt = ~ts.off[ts.tri_isl]
    ks = ~ts.off[ts.seg_isl]
    metrics, _offenders = uv_pack.layout_metrics(px[ts.TLt][kt], ts.tri_isl[kt], px[ts.seg_loops][ks], ts.seg_isl[ks],
                                                 ts.n, 2)
    assert metrics['margin_violations'] == 0 and metrics['overlap_tri_pairs'] == 0 and metrics['min_gap_px'] >= 2.0, metrics
    for name in ('BELOW', 'PINNED', 'STRIP'):
        bpy.data.objects.remove(bpy.data.objects[name])

    # Pack: rings of thin walls (16 quads, 0.5 px thick, 3 px across); the count after the move agrees with a brute
    # force count of the written UVs, the margin holds, the density is as asked
    reset(target=2.0)
    m = mat('RINGS', size=1024, margin=4)
    uv_pack.MIN_FACE_TEXELS = 0.0  # the walls stay thin: this tests the move alone
    try:
        rings = []
        for k in range(6):
            angles = np.linspace(0.0, 2 * math.pi, 17)[:-1] + 0.1 * k
            inner = [(0.75 * math.cos(t), 0.75 * math.sin(t)) for t in angles]
            outer = [(1.0 * math.cos(t), 1.0 * math.sin(t)) for t in angles]
            verts = [(x * 0.01 + 0.05 * k, y * 0.01, 0.0) for x, y in inner + outer]  # radius 0.75 to 1 cm
            me = bpy.data.meshes.new(f'RING{k}')
            me.from_pydata(verts, [], [(i, (i + 1) % 16, 16 + (i + 1) % 16, 16 + i) for i in range(16)])
            layer = me.uv_layers.new(name='UVMap')
            lv = np.zeros(len(me.loops), np.int64)
            me.loops.foreach_get('vertex_index', lv)
            layer.data.foreach_set('uv', (np.array(verts)[:, :2] * 0.1)[lv].ravel())
            me.materials.append(m)
            rings.append(quad_obj(f'RING{k}', None, mesh=me))
        r = uv_pack.pack(m)
        assert ok(r) and (r['min_gap_px'] is None or r['min_gap_px'] >= 4.0), r
        assert r['texel_faces'] == 96 and r['texel_faces_before'] > 0 and r['texel_shifted'] > 0, r
        assert r['texel_faces_after'] < r['texel_faces_before'], r
        brute = sum(16 - centre_faces_brute(uvs(o) * 1024, face_tris_of(o)) for o in rings)
        assert brute == r['texel_faces_after'], (brute, r['texel_faces_after'])
        report = chr(10).join(uv_pack._set_block(r))
        assert f"Faces without a texel centre: {r['texel_faces_before']} of 96 as placed" in report, report
        for o in rings:  # 2 px/cm: the wall area 16 x 0.25 x ... measured over the ring
            q = uvs(o) * 1024
            area_px = sum(uv_pack.tri_area(q[list(t)][None])[0] for tris in face_tris_of(o) for t in tris)
            area_cm2 = sum(p.area for p in o.data.polygons) * 1e4
            assert abs(math.sqrt(area_px / area_cm2) - 2.0) < 2e-4 * 2.0, math.sqrt(area_px / area_cm2)
    finally:
        uv_pack.MIN_FACE_TEXELS = 1.0
    print(f"PASS: test_texel_alignment (strip moved 0, -1/4 px, 8 faces without a centre to 4; with a square below, "
          f"+3/8 px and the 2 px margin kept; pinned not moved; off: nothing; 6 rings packed: "
          f"{r['texel_faces_before']} of 96 faces without a centre to {r['texel_faces_after']} after "
          f"{r['texel_shifted']} moved, brute force agrees, smallest gap {r['min_gap_px']})")


def main():
    test_thin_face_floor()
    test_texel_alignment()
    test_pack_progress()
    test_partly_seen()
    test_island_list()
    test_island_override()
    test_layout_corner()
    test_fill_per_island_values()
    test_fill_rectangle()
    test_fill_footprints()
    test_fill_native_matches_reference()
    test_refuses_without_library()
    test_fill_ring()
    test_fill_directions()
    test_pack_fallback()
    test_repair()
    test_keep_pinned()
    test_target_area()
    test_scale_to_fill()
    test_eighth_mark()
    test_object_priority()
    test_uv_align()
    test_uv_align_overlay()
    test_exact_density()
    test_material_factor()
    test_underflow_and_sizes()
    test_fit()
    test_overflow_and_clamp()
    test_directions()
    test_linked_and_split()
    test_zero_area_and_spike()
    test_pack_operator_and_undo()
    test_edit_mode()
    test_check_all_and_keep()
    test_faces_without_area()
    test_faces_without_uv_area()
    test_bent_ngons()
    test_square_size_migration()
    test_panel_rows()
    test_pack_all()
    test_check_results()
    test_texture_set_list()
    test_uv_editor_panel()
    test_report_order()
    test_problem_list()
    test_shared_material_differences()
    print("ALL TESTS PASSED")


main()
