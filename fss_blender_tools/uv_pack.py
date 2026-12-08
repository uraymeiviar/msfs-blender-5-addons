"""UV packing per texture set with the FSS packer (journal 20261019.automated-uv-unwrap.md, decisions 112 to 121; the
native UV packer journal 20261116.native-uv-packer.md, which replaced Blender's Pack Islands in step c).

A texture set is every face of one material over all mesh objects of the view layer, selected or not (decisions 100
and 114), with the mesh's active UV map; a mesh shared by several objects is packed once, with the material slots of
its first user by name (shared_differences finds the shared meshes whose users show different materials, for the report
and the set's warning). Every island is scaled to the density lo + t (hi - lo) in px/cm, where lo = target density x the object's
minimum factor (uv_marks.density) x the island's visibility (decisions 82 and 111), and hi is the same with the maximum
factor, moved towards lo by the island's facing (hi = lo + facing x (top - lo)): an island facing the cameras can reach
the top of the object's range, one facing away stays at its minimum. An island the artist set by hand (the face attribute
uv_marks.OVERRIDE_KEY, the highest value of its faces) has lo = hi = target density x that multiplier: no marks, visibility
or facing, and t does not move it. Visibility never takes an island so low that its thinnest face is under
MIN_FACE_TEXELS on the texture at the bottom of its range (decision 160): its factor rises to what that face needs,
at most to 1.0. One t holds for the whole set (decision 156, replacing the search of 113): 1, the
top of every range; islands outside the texture then go into its free space (uv_fill.repair); with some still outside,
0, the bottom of every range, repaired again; still outside: overflow, the islands left lying beyond the right edge
(decision 112: nothing is squeezed). With Keep Pinned Islands (decision 157) an island with a pinned UV keeps its UVs and
the others are packed around it. Then each island with a face that holds no texel centre moves by less than a texel to
where the most of its faces hold one (decision 161, align_to_texels). When written, the layout moves as one block to the
scene's corner (decision 123, aligned_to_corner); k, the gaps and the densities are measured before that and do not
change, and a layout that does not fit then spills past the edges opposite that corner.

Packing works on arrays of the set's UVs, so the source objects' selection, modes, pins and active UV maps are never
touched. Every pack of the search places the islands on a raster (uv_fill, in C++), into the free space between and
inside each other, each island turned as its direction allows (native UV packer decisions 10 and 20): Upright not at
all, Flip by 180 degrees, Quarter in 90-degree steps, Eighth in 45-degree steps, Free straightened by its tightest box
and then as Quarter. pack() writes only the UVs of the set's faces back; measure() writes nothing. Islands without UV area (lines, points) are left out and keep their UVs. Textures are square (decision
120). Triangles with 3D area but no UV area inside islands that have UV area (needles) push islands far out of the
layout; the packer still packs and the report lists them (decision 118). The core takes a material, not the
selection, so any way of choosing a texture set can call it. No UI here: the operators and the panel rows are in
uv_marks, the Find Faces Without Area and Find Faces Without UV Area checks in checks.
"""

import math
import time

import bpy
import numpy as np

from . import uv_align, uv_fill, uv_marks, visibility_core  # uv_marks imports this module too (its operators call pack and measure)

REPORT_TEXT_NAME = 'FSS Packing Report'
MIN_SIZE, MAX_SIZE = 256, 8192  # square texture sizes (decisions 9, 110 and 120)
GAP_TOL = 1e-3  # px: a gap below margin - GAP_TOL is a violation
MARGIN_EXTRA = 0.1  # px added to the requested gap, so that rounding never leaves a gap just short of the margin
ZERO_AREA_PX2 = 1e-6  # UV area in px^2 at or below which an island is a line or a point
FLAT_RATIO = 1e-5  # UV area / UV bbox diagonal^2 at or below which an island is a line (Blender rescales those)
COLLAPSE_Q = 20.0  # UV bbox diagonal / (3D bbox diagonal x density) at the area-based scale: above it, collapsed
SCALE_PACKS = 10  # Scale to Fill: packs at most in the search for the largest scale that fits
SCALE_TOL = 0.002  # Scale to Fill: the search stops when the largest fitting scale is known to this part
PROGRESS_READ, PROGRESS_MEASURE, PROGRESS_WRITE = 0.05, 0.9, 0.95  # of a set's bar: where these stages begin
FACE_AREA_MIN_CM2 = 1e-6  # world-space face area in cm^2 at or below which a face has no area (decision 117)
# UV area in px^2 of the set's texture at or below which a triangle with 3D area has none in UV (decision 118), the
# island threshold applied per triangle (with FLAT_RATIO for lines, MeshData.uv_zero_faces). Measured on the cockpit:
# no gap in the distribution above it; leaving out the faces with such triangles takes Cockpit_STD from k 2.51 to
# 1.16, wider thresholds (1e-3 and 0.1 px^2) to no less
UV_TRI_AREA_MIN_PX2 = 1e-6
# Decision 160: an island's density is raised until its thinnest face is this many texels thick on the texture, never
# above its density at visibility 1.0. 0 switches the floor off (the rule before it, for the locked test values)
MIN_FACE_TEXELS = 1.0
# Decision 161: after placement an island moves by less than a texel, in steps of 1 / ALIGN_STEPS texel in x and y, so
# that as many of its faces as can hold a texel centre. 0 switches it off
ALIGN_STEPS = 8
ALIGN_HEADROOM = 0.5 * MARGIN_EXTRA  # px: a moved island keeps the margin and this (float32 UVs round)
ALIGN_TRIES = 4  # moves tried per island before it stays where it was
SURE_CENTRE = math.sqrt(2.0)  # px: a triangle holding a disk this wide holds a texel centre wherever it lies


def next_pow2(x):
    return 1 << max(0, int(math.ceil(math.log2(max(x, 1e-9)))))


def needed_size(k, size):
    """(size or None, fits): the power-of-two size that holds a layout of k times the texture, clamped to 256 at the
    bottom; None and False when it would need more than 8192."""
    if k * size > MAX_SIZE * (1 + 1e-9):
        return None, False
    return max(next_pow2(k * size), MIN_SIZE), True


# ------------------------------------------------------------------------------------------------------------------
# Geometry helpers (numpy)
# ------------------------------------------------------------------------------------------------------------------

def _bbox_diag(P, ids, n):
    lo = np.full((n, P.shape[1]), np.inf)
    hi = np.full((n, P.shape[1]), -np.inf)
    np.minimum.at(lo, ids, P)
    np.maximum.at(hi, ids, P)
    return np.linalg.norm(np.where(np.isfinite(hi - lo), hi - lo, 0.0), axis=1)


def components(n, a, b):
    """Connected components of n nodes with edges (a, b): hook roots, then pointer jumping. Returns root labels."""
    parent = np.arange(n, dtype=np.int64)
    a = np.asarray(a, np.int64)
    b = np.asarray(b, np.int64)
    if len(a) == 0:
        return parent
    while True:
        pa, pb = parent[a], parent[b]
        lo, hi = np.minimum(pa, pb), np.maximum(pa, pb)
        m = lo != hi
        if not m.any():
            return parent
        np.minimum.at(parent, hi[m], lo[m])
        while True:
            pp = parent[parent]
            if np.array_equal(pp, parent):
                break
            parent = pp


def tri_area(T):
    """Unsigned areas of 2D triangles (n, 3, 2)."""
    e1 = T[:, 1] - T[:, 0]
    e2 = T[:, 2] - T[:, 0]
    return 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])


def _pt_seg(P, A, B):
    AB = B - A
    L2 = np.maximum((AB * AB).sum(1), 1e-30)
    t = np.clip(((P - A) * AB).sum(1) / L2, 0.0, 1.0)
    D = A + AB * t[:, None] - P
    return np.sqrt((D * D).sum(1))


def _cross(o, a, b):
    return (a[:, 0] - o[:, 0]) * (b[:, 1] - o[:, 1]) - (a[:, 1] - o[:, 1]) * (b[:, 0] - o[:, 0])


def seg_seg_dist(P1, P2, Q1, Q2):
    """Exact distance between 2D segments (vectorised, row-wise)."""
    d = np.minimum(np.minimum(_pt_seg(P1, Q1, Q2), _pt_seg(P2, Q1, Q2)),
                   np.minimum(_pt_seg(Q1, P1, P2), _pt_seg(Q2, P1, P2)))
    d1, d2 = _cross(Q1, Q2, P1), _cross(Q1, Q2, P2)
    d3, d4 = _cross(P1, P2, Q1), _cross(P1, P2, Q2)
    inter = (d1 * d2 < 0) & (d3 * d4 < 0)
    return np.where(inter, 0.0, d)


def sat_overlap(TA, TB, eps=1e-6):
    """True where 2D triangles TA[i] and TB[i] overlap with positive area (separating axis test)."""
    if len(TA) == 0:
        return np.zeros(0, bool)
    sep = np.zeros(len(TA), bool)
    for T in (TA, TB):
        e = np.roll(T, -1, axis=1) - T
        n = np.stack([-e[:, :, 1], e[:, :, 0]], -1)
        pA = np.einsum('nvi,nji->nvj', TA, n)
        pB = np.einsum('nvi,nji->nvj', TB, n)
        sep |= ((pA.max(1) <= pB.min(1) + eps) | (pB.max(1) <= pA.min(1) + eps)).any(1)
    return ~sep


def box_pairs(lo, hi, pad=0.0):
    """Index pairs (i < j) whose boxes [lo - pad, hi + pad] intersect (sweep over x)."""
    lo = lo - pad
    hi = hi + pad
    order = np.argsort(lo[:, 0], kind='stable')
    slo, shi = lo[order], hi[order]
    ia, ib = [], []
    for k in range(len(order)):
        end = np.searchsorted(slo[:, 0], shi[k, 0], side='right')
        if end > k + 1:
            js = np.arange(k + 1, end)
            m = (slo[js, 1] <= shi[k, 1]) & (shi[js, 1] >= slo[k, 1])
            if m.any():
                ia.append(np.full(int(m.sum()), order[k]))
                ib.append(order[js[m]])
    if not ia:
        return np.zeros(0, np.int64), np.zeros(0, np.int64)
    a = np.concatenate(ia)
    b = np.concatenate(ib)
    return np.minimum(a, b), np.maximum(a, b)


def centre_rows(T):
    """The rows of texel centres (y = j + 0.5) that 2D triangles (n, 3, 2) in pixels span, and each triangle's span on
    its rows: (triangle of each row, left x, right x). Exact, edges included."""
    n = len(T)
    y = T[:, :, 1]
    j0 = np.ceil(y.min(1) - 0.5) if n else np.zeros(0)
    count = np.maximum(np.floor(y.max(1) - 0.5) - j0 + 1, 0).astype(np.int64) if n else np.zeros(0, np.int64)
    total = int(count.sum())
    ti = np.repeat(np.arange(n), count)
    row_y = j0[ti] + (np.arange(total) - np.repeat(np.cumsum(count) - count, count)) + 0.5
    xl = np.full(total, np.inf)
    xr = np.full(total, -np.inf)
    for e in range(3):
        a, b = T[ti, e], T[ti, (e + 1) % 3]
        dy = b[:, 1] - a[:, 1]
        on = (np.minimum(a[:, 1], b[:, 1]) <= row_y) & (row_y <= np.maximum(a[:, 1], b[:, 1])) & (dy != 0.0)
        slope = np.divide(b[:, 0] - a[:, 0], dy, out=np.zeros_like(dy), where=dy != 0.0)
        x = a[:, 0] + (row_y - a[:, 1]) * slope
        xl = np.where(on, np.minimum(xl, x), xl)
        xr = np.where(on, np.maximum(xr, x), xr)
    return ti, xl, xr


def texel_centres_hit(T, dx=0.0):
    """Per 2D triangle (n, 3, 2) in pixels, moved by dx in x: True where a texel centre (i + 0.5, j + 0.5) lies inside
    it or on its edge (decision 161)."""
    ti, xl, xr = centre_rows(T)
    out = np.zeros(len(T), bool)
    out[ti[np.ceil(xl + dx - 0.5) <= np.floor(xr + dx - 0.5)]] = True
    return out


def _grouped(ids, n):
    order = np.argsort(ids, kind='stable')
    starts = np.searchsorted(ids[order], np.arange(n + 1))
    return order, starts


def layout_metrics(tri_px, tri_isl, seg_px, seg_isl, n, margin_px):
    """Smallest gap between islands (exact segment distance over island boundaries, measured up to 2 x margin: None
    means every gap is larger), the island pairs closer than the margin, and the overlapping triangle pairs between
    different islands, all in pixels. Returns the metrics and the islands named in a violation or an overlap."""
    reach = 2.0 * margin_px
    tlo = tri_px.min(1)
    thi = tri_px.max(1)
    ilo = np.full((n, 2), np.inf)
    ihi = np.full((n, 2), -np.inf)
    np.minimum.at(ilo, tri_isl, tlo)
    np.maximum.at(ihi, tri_isl, thi)
    s_lo = np.minimum(seg_px[:, 0], seg_px[:, 1])
    s_hi = np.maximum(seg_px[:, 0], seg_px[:, 1])
    s_ord, s_st = _grouped(seg_isl, n)
    t_ord, t_st = _grouped(tri_isl, n)
    # gaps
    a, b = box_pairs(ilo, ihi, pad=reach * 0.5 + 0.5)
    min_gap = math.inf
    offenders = set()
    violations = 0
    for i, j in zip(a.tolist(), b.tolist()):
        si = s_ord[s_st[i]:s_st[i + 1]]
        sj = s_ord[s_st[j]:s_st[j + 1]]
        si = si[((s_hi[si] >= ilo[j] - reach) & (s_lo[si] <= ihi[j] + reach)).all(1)]
        sj = sj[((s_hi[sj] >= ilo[i] - reach) & (s_lo[sj] <= ihi[i] + reach)).all(1)]
        if len(si) == 0 or len(sj) == 0:
            continue
        best = math.inf
        for c in range(0, len(si), 512):
            sc = si[c:c + 512]
            A = np.repeat(sc, len(sj))
            B = np.tile(sj, len(sc))
            # prune by box distance before the exact test
            dx = np.maximum(0, np.maximum(s_lo[B, 0] - s_hi[A, 0], s_lo[A, 0] - s_hi[B, 0]))
            dy = np.maximum(0, np.maximum(s_lo[B, 1] - s_hi[A, 1], s_lo[A, 1] - s_hi[B, 1]))
            m = (dx * dx + dy * dy) < reach * reach
            if not m.any():
                continue
            A, B = A[m], B[m]
            d = seg_seg_dist(seg_px[A, 0], seg_px[A, 1], seg_px[B, 0], seg_px[B, 1])
            best = min(best, float(d.min()))
        min_gap = min(min_gap, best)
        if best < margin_px - GAP_TOL:
            violations += 1
            offenders |= {i, j}
    # overlaps
    a, b = box_pairs(ilo, ihi, pad=0.0)
    overlaps = 0
    for i, j in zip(a.tolist(), b.tolist()):
        ti = t_ord[t_st[i]:t_st[i + 1]]
        tj = t_ord[t_st[j]:t_st[j + 1]]
        ti = ti[((thi[ti] > ilo[j]) & (tlo[ti] < ihi[j])).all(1)]
        tj = tj[((thi[tj] > ilo[i]) & (tlo[tj] < ihi[i])).all(1)]
        if len(ti) == 0 or len(tj) == 0:
            continue
        for c in range(0, len(ti), 256):
            tc = ti[c:c + 256]
            A = np.repeat(tc, len(tj))
            B = np.tile(tj, len(tc))
            m = ((thi[A] > tlo[B]) & (thi[B] > tlo[A])).all(1)
            if not m.any():
                continue
            ov = int(sat_overlap(tri_px[A[m]], tri_px[B[m]], eps=1e-6).sum())
            if ov:
                overlaps += ov
                offenders |= {i, j}
    return {'min_gap_px': None if min_gap == math.inf else min_gap, 'margin_violations': violations,
            'overlap_tri_pairs': overlaps}, offenders


# ------------------------------------------------------------------------------------------------------------------
# Texture sets
# ------------------------------------------------------------------------------------------------------------------

class MeshData:
    """Arrays of one mesh's active UV map, loops, faces and triangles."""

    def __init__(self, me):
        self.me = me
        self.uv_layer = me.uv_layers.active
        nl, nf = len(me.loops), len(me.polygons)
        self.nl, self.nf = nl, nf
        self.LV = np.zeros(nl, np.int64)
        me.loops.foreach_get('vertex_index', self.LV)
        uv = np.zeros(nl * 2, np.float64)
        self.uv_layer.data.foreach_get('uv', uv)
        self.UV = uv.reshape(-1, 2)
        self.PS = np.zeros(nf, np.int64)
        me.polygons.foreach_get('loop_start', self.PS)
        self.PT = np.zeros(nf, np.int64)
        me.polygons.foreach_get('loop_total', self.PT)
        self.MI = np.zeros(nf, np.int64)
        me.polygons.foreach_get('material_index', self.MI)
        self.loop_face = np.repeat(np.arange(nf), self.PT)
        nxt = np.arange(nl) + 1
        nxt[self.PS + self.PT - 1] = self.PS
        self.next = nxt
        me.calc_loop_triangles()
        nt = len(me.loop_triangles)
        tl = np.zeros(nt * 3, np.int64)
        me.loop_triangles.foreach_get('loops', tl)
        self.TL = tl.reshape(-1, 3)
        self.TP = np.zeros(nt, np.int64)
        me.loop_triangles.foreach_get('polygon_index', self.TP)
        co = np.zeros(len(me.vertices) * 3, np.float64)
        me.vertices.foreach_get('co', co)
        self.CO = co.reshape(-1, 3)
        self.tri_verts = self.LV[self.TL]

    def tri_areas_world(self, matrix_world, cm2_per_bu2):
        """Triangle areas in cm^2, from world-space vertices (non-uniform scale exact)."""
        M = np.array(matrix_world, dtype=np.float64)
        W = self.CO @ M[:3, :3].T + M[:3, 3]
        P = W[self.tri_verts]
        return 0.5 * np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1) * cm2_per_bu2

    def face_areas_world(self, matrix_world, cm2_per_bu2):
        """Face areas in cm^2, from world-space vertices and the mesh's triangulation."""
        return np.bincount(self.TP, weights=self.tri_areas_world(matrix_world, cm2_per_bu2), minlength=self.nf)

    def face_uv_areas(self):
        return np.bincount(self.TP, weights=tri_area(self.UV[self.TL]), minlength=self.nf)

    def tri_flags(self, matrix_world, size, cm2_per_bu2):
        """Per triangle: (has 3D area, is a needle in UV, thickness in px). Has 3D area: above FACE_AREA_MIN_CM2 and
        not a line in 3D (at most FLAT_RATIO x its longest 3D edge squared: an n-gon with a vertex on a straight edge
        triangulates into one, it covers no pixel and its UVs are right, decision 153). A needle in UV (decision 118):
        at most UV_TRI_AREA_MIN_PX2 on a texture of `size` px, or a line, at most FLAT_RATIO x its longest UV edge
        squared (the islands' rule). Thickness on that texture as the UVs sit now: 2 x UV area / longest UV edge
        (decision 160)."""
        T = self.UV[self.TL] * size
        a_uv = tri_area(T)
        edge2 = np.max([((T[:, (i + 1) % 3] - T[:, i]) ** 2).sum(1) for i in range(3)], axis=0)
        a3 = self.tri_areas_world(matrix_world, cm2_per_bu2)
        M = np.array(matrix_world, dtype=np.float64)
        P = (self.CO @ M[:3, :3].T + M[:3, 3])[self.tri_verts]
        edge3 = np.max([((P[:, (i + 1) % 3] - P[:, i]) ** 2).sum(1) for i in range(3)], axis=0) * cm2_per_bu2
        with_3d = (a3 > FACE_AREA_MIN_CM2) & (a3 > FLAT_RATIO * edge3)
        # near zero: also a line whose float32 UVs were rotated (a packed needle is a few 1e-3 px wide, not 0)
        needle = (a_uv <= UV_TRI_AREA_MIN_PX2) | (a_uv <= FLAT_RATIO * edge2)
        return with_3d, needle, 2.0 * a_uv / np.maximum(np.sqrt(edge2), 1e-30)

    def uv_zero_faces(self, matrix_world, size, cm2_per_bu2, flags=None):
        """Per face: True where a triangle has 3D area but no UV area, a needle in UV (decision 118, tri_flags). A
        triangle without 3D area is the geometry's fault (Find Faces Without Area); re-unwrapping does not give it UV
        area."""
        with_3d, needle, _thick = flags if flags is not None else self.tri_flags(matrix_world, size, cm2_per_bu2)
        faces = np.zeros(self.nf, bool)
        faces[self.TP[with_3d & needle]] = True
        return faces

    def face_thickness(self, flags):
        """Per face: how thick it is on the texture as the UVs sit now, in px: the thickest of its triangles that have
        3D area and are no needle (decision 160; one thin triangle of an n-gon's fan does not make the face thin); NaN
        where none of its triangles counts."""
        with_3d, needle, thick = flags
        counted = with_3d & ~needle
        face = np.full(self.nf, -np.inf)
        np.maximum.at(face, self.TP[counted], thick[counted])
        return np.where(np.isfinite(face), face, np.nan)

    def island_uv_extent(self, faces, isl, size):
        """Per island of a face subset: UV area in px^2 and UV bounding-box diagonal in px on a texture of `size`."""
        ni = int(isl.max()) + 1 if len(isl) else 0
        a_uv = np.bincount(isl, weights=self.face_uv_areas()[faces], minlength=ni) * size * size
        fl = np.zeros(self.nf, bool)
        fl[faces] = True
        lsel = np.flatnonzero(fl[self.loop_face])
        loc = np.full(self.nf, -1, np.int64)
        loc[faces] = np.arange(len(faces))
        return a_uv, _bbox_diag(self.UV[lsel] * size, isl[loc[self.loop_face[lsel]]], ni)


def without_uv_area(a_uv, p_uv):
    """Islands without UV area (lines and points, left out of packing): UV area (px^2) at most ZERO_AREA_PX2, or at
    most FLAT_RATIO x the UV bounding-box diagonal (px) squared."""
    return (a_uv <= ZERO_AREA_PX2) | (a_uv <= FLAT_RATIO * p_uv ** 2)


def _cm_per_unit(scene):
    return scene.unit_settings.scale_length * 100.0


def face_areas_cm2(obj, scene=None):
    """World-space areas of the object's faces in cm^2 (Object Mode data)."""
    scene = scene or bpy.context.scene
    me = obj.data
    me.calc_loop_triangles()
    nt = len(me.loop_triangles)
    tl = np.zeros(nt * 3, np.int64)
    me.loop_triangles.foreach_get('vertices', tl)
    tp = np.zeros(nt, np.int64)
    me.loop_triangles.foreach_get('polygon_index', tp)
    co = np.zeros(len(me.vertices) * 3, np.float64)
    me.vertices.foreach_get('co', co)
    M = np.array(obj.matrix_world, dtype=np.float64)
    P = (co.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3])[tl.reshape(-1, 3)]
    a = 0.5 * np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1)
    return np.bincount(tp, weights=a, minlength=len(me.polygons)) * _cm_per_unit(scene) ** 2


def _local(obj):
    return not (obj.library or obj.override_library or obj.data.library or obj.data.override_library)


def _meshes(view_layer):
    """{mesh: [users sorted by name]} over the view layer's local mesh objects with faces and an active UV map."""
    by_mesh = {}
    for obj in view_layer.objects:
        if obj.type != 'MESH' or obj.data is None or not _local(obj):
            continue
        me = obj.data
        if me.uv_layers.active is None or len(me.polygons) == 0:
            continue
        by_mesh.setdefault(me, []).append(obj)
    return {me: sorted(users, key=lambda o: o.name) for me, users in by_mesh.items()}


def _slot_match(obj, material):
    """Per material index (plus one past the last slot): True where the face's material is `material`."""
    return np.array([slot.material == material for slot in obj.material_slots] + [material is None], bool)


def _face_material_mask(obj, md, material):
    match = _slot_match(obj, material)
    return match[np.minimum(md.MI, len(match) - 1)]


def texture_sets(view_layer=None):
    """The materials (None for faces without one) that faces with a UV map use in the view layer, by name."""
    view_layer = view_layer or bpy.context.view_layer
    found = {}
    for me, users in _meshes(view_layer).items():
        mi = np.zeros(len(me.polygons), np.int64)
        me.polygons.foreach_get('material_index', mi)
        slots = [slot.material for slot in users[0].material_slots]
        for index in np.unique(mi).tolist():
            material = slots[index] if index < len(slots) else None
            found[material.name_full if material else ''] = material
    return [found[name] for name in sorted(found)]


def gather(view_layer, material):
    """[(MeshData, users, face indices)] of every face using `material` (by the mesh's first user) in the view layer,
    and the faces whose other users show another material there (object-linked slots; not resolved, counted)."""
    parts = []
    conflicts = 0
    for me, users in sorted(_meshes(view_layer).items(), key=lambda item: item[0].name):
        if not _slot_match(users[0], material).any():
            continue
        md = MeshData(me)
        mask = _face_material_mask(users[0], md, material)
        if not mask.any():
            continue
        for other in users[1:]:
            conflicts += int((_face_material_mask(other, md, material) != mask).sum())
        parts.append((md, users, np.flatnonzero(mask)))
    return parts, conflicts


def _shown(obj, mi):
    """Per face: the material the object shows there (object-linked slots count), None for an empty slot or none."""
    slots = [slot.material for slot in obj.material_slots] + [None]
    return [slots[i] for i in np.minimum(mi, len(slots) - 1).tolist()]


def shared_differences(view_layer, material):
    """The shared meshes whose users do not all show `material` on the same faces (object-linked slots). A mesh is
    packed once, with its first user's materials (gather), so where the first user shows another material the mesh is
    left out of this set. Per mesh: {'mesh', 'first_user', 'in_set' (packed with this set), 'faces' (faces the users
    disagree on), 'first_shows' (what the first user shows where others show this set), 'users' [(user, names shown on
    those faces)] of the users that differ from the first}; names are None for no material. Left out first, by name."""
    found = []
    for me, users in _meshes(view_layer).items():
        if len(users) < 2:
            continue
        matches = [_slot_match(u, material) for u in users]
        if not any(m.any() for m in matches):
            continue
        mi = np.zeros(len(me.polygons), np.int64)
        me.polygons.foreach_get('material_index', mi)
        masks = [m[np.minimum(mi, len(m) - 1)] for m in matches]
        first = masks[0]
        differ = np.zeros(len(mi), bool)
        for mask in masks[1:]:
            differ |= mask != first
        if not differ.any():
            continue
        others = np.zeros(len(mi), bool)
        for mask in masks[1:]:
            others |= mask
        faces = np.flatnonzero(differ)
        shown_first = _shown(users[0], mi)

        def names(shown, where):
            return sorted({shown[f].name if shown[f] else None for f in where.tolist()}, key=lambda n: (n is not None, n or ''))

        anyone = first | others
        differing, empty = [], []
        for u, mask in zip(users, masks):
            shown = shown_first if u is users[0] else _shown(u, mi)
            if any(shown[f] is None for f in np.flatnonzero(anyone).tolist()):
                empty.append(u.name)
            where = np.flatnonzero(mask != first)
            if u is not users[0] and len(where):
                differing.append((u.name, names(shown, where)))
        found.append({'mesh': me.name, 'first_user': users[0].name, 'in_set': bool(first.any()), 'faces': len(faces),
                      'first_shows': names(shown_first, np.flatnonzero(others & ~first)), 'users': differing,
                      'no_material': empty})
    return sorted(found, key=lambda d: (d['in_set'], d['mesh']))


def no_material_users(differences):
    """The users with no material on faces where another user of their shared mesh shows the set (they export
    without one there), by name."""
    return sorted({name for d in differences for name in d['no_material']})


def part_islands(md, faces):
    """Islands of a face subset: faces connected through an edge whose two corners have the same UVs on both sides.
    Returns (face -> local island id, boundary loop indices, island of each boundary loop)."""
    fmask = np.zeros(md.nf, bool)
    fmask[faces] = True
    loops = np.flatnonzero(fmask[md.loop_face])
    lf = md.loop_face[loops]
    v0, v1 = md.LV[loops], md.LV[md.next[loops]]
    # exact float32 equality, as Blender's island detection (BM_loop_uv_share_edge_check)
    q0 = md.UV[loops].astype(np.float32).view(np.int32).astype(np.int64)
    q1 = md.UV[md.next[loops]].astype(np.float32).view(np.int32).astype(np.int64)
    sw = v0 > v1
    va, vb = np.where(sw, v1, v0), np.where(sw, v0, v1)
    qa = np.where(sw[:, None], q1, q0)
    qb = np.where(sw[:, None], q0, q1)
    keys = np.column_stack([va, vb, qa, qb])
    _, inv, cnt = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    order = np.argsort(inv, kind='stable')
    si = inv[order]
    same = si[1:] == si[:-1]
    fa = lf[order[:-1][same]]
    fb = lf[order[1:][same]]
    local = np.full(md.nf, -1, np.int64)
    local[faces] = np.arange(len(faces))
    roots = components(len(faces), local[fa], local[fb])
    _, isl = np.unique(roots, return_inverse=True)
    bmask = cnt[inv] == 1
    bl = loops[bmask]
    return isl.ravel(), bl, isl.ravel()[local[md.loop_face[bl]]]


def uv_zero_faces(md, users, faces, size, cm2_per_bu2):
    """(the faces of `faces` with a triangle without UV area inside an island that has UV area, number of such
    islands): the needles that push islands out of the layout (decision 118). Islands as the packer forms them; an
    island with no UV area at all is not packed (it keeps its UVs), so its triangles do not count."""
    isl, _bl, _bl_isl = part_islands(md, faces)
    a_uv, p_uv = md.island_uv_extent(faces, isl, size)
    hit = md.uv_zero_faces(users[0].matrix_world, size, cm2_per_bu2)[faces] & ~without_uv_area(a_uv, p_uv)[isl]
    return faces[hit], len(np.unique(isl[hit]))


# the turn set of each direction mark (uv_fill): Free islands are straightened first and then turn as Quarter ones
TURN_SETS = {'UPRIGHT': uv_fill.UPRIGHT, 'FLIP': uv_fill.FLIP, 'QUARTER': uv_fill.QUARTER, 'EIGHTH': uv_fill.EIGHTH,
             'FREE': uv_fill.QUARTER}


class TextureSet:
    """One material's islands with their density ranges and the arrays the packer works on."""

    def __init__(self, material, parts, scene, vis_cache):
        self.name = material.name if material is not None else '(no material)'
        self.material = material
        self.size = uv_marks.texture_size(material)
        self.margin_px = int(uv_marks.margin(material))
        target = uv_marks.target_density(scene)
        self.target = target
        self.scale_fill = uv_marks.scale_to_fill(material)  # native UV packer decisions 9 and 19
        self.scale = None  # with Scale to Fill: the factor of the pack being made
        self.priority = uv_marks.priority(material)  # native UV packer decisions 18 and 21
        self.groups = 0  # objects whose islands the last pack kept together
        material_factor = uv_marks.material_density(material)  # the same on every island of the set (decision 146)
        bu_cm = _cm_per_unit(scene)
        cm2 = bu_cm * bu_cm
        self.parts = parts
        rows = []  # per island: part index, A_uv (px^2), A3 (cm^2), lo, hi, direction, UV bbox diag, 3D bbox diag
        self.face_isl = []  # per part: global island id per part face
        self.bl = []  # per part: boundary loops
        self.bl_isl = []
        self.stale_meshes = []
        self.no_facing_meshes = []  # visibility data written before facing existed: facing 1.0
        self.linked_range_differs = 0
        self.no_area_objects = []  # objects with faces of the set without 3D area (decision 117)
        uv_zero = []  # per part and island: it has a triangle without UV area (decision 118)
        factors = []  # per part and island: the visibility factor
        facings = []  # per part and island: how directly it faces the cameras, 0 to 1
        overrides = []  # per part and island: the multiplier set by hand, 0 for none
        pinned = []  # per part and island: a UV of it is pinned
        override_mixed = []  # per part and island: its faces do not all have that value
        thins = []  # per part and island: its thinnest face in px as the UVs sit now (decision 160)
        raised_parts = []  # per part and island: the visibility factor the thinnest face raised it to, 0 for none
        self.tri_counted_parts = []  # per part, per triangle of its mesh: has 3D area and is no needle
        n_isl = 0
        for pi, (md, users, faces) in enumerate(parts):
            isl, bl, bl_isl = part_islands(md, faces)
            ni = int(isl.max()) + 1 if len(isl) else 0
            # UV area and bounding-box diagonal in pixels; 3D bounding-box diagonal in cm (first user)
            uv_a, p_uv = md.island_uv_extent(faces, isl, self.size)
            fl = np.zeros(md.nf, bool)
            fl[faces] = True
            lsel = np.flatnonzero(fl[md.loop_face])
            loc = np.full(md.nf, -1, np.int64)
            loc[faces] = np.arange(len(faces))
            Mw = np.array(users[0].matrix_world, dtype=np.float64)
            Wc = (md.CO @ Mw[:3, :3].T + Mw[:3, 3])[md.LV[lsel]] * bu_cm
            p_3d = _bbox_diag(Wc, isl[loc[md.loop_face[lsel]]], ni)
            flags = md.tri_flags(Mw, self.size, cm2)
            uv_zero.append(np.bincount(isl, weights=md.uv_zero_faces(Mw, self.size, cm2, flags)[faces], minlength=ni) > 0)
            self.tri_counted_parts.append(flags[0] & ~flags[1])  # per triangle of the mesh: counts for texel centres
            # the thinnest face of each island as the UVs sit now, in px (decision 160); inf: no face counts
            face_thick = md.face_thickness(flags)[faces]
            thin = np.full(ni, np.inf)
            counted = np.isfinite(face_thick)
            np.minimum.at(thin, isl[counted], face_thick[counted])
            thins.append(thin)
            # islands the floor does not apply to: no UV area, no 3D area, collapsed (as set below for the whole set)
            no_floor = without_uv_area(uv_a, p_uv) | ~np.isfinite(thin) | (thin <= 0.0)
            pins = np.zeros(md.nl, bool)
            if len(md.uv_layer.pin):  # the pin layer exists only once something was pinned
                md.uv_layer.pin.foreach_get('value', pins)
            face_pinned = np.bincount(md.loop_face, weights=pins, minlength=md.nf) > 0
            pinned.append(np.bincount(isl, weights=face_pinned[faces], minlength=ni) > 0)
            # visibility per island (decision 82 via score_face_set, floor of decision 111); 1.0 when missing or stale
            vis_data = vis_cache.get(md.me.name)
            if vis_data is None:
                vis_data = visibility_core.get_object_visibility(users[0]) if bpy.data.filepath else {'stale': True}
                vis_cache[md.me.name] = vis_data
            if vis_data.get('stale', True):
                self.stale_meshes.append(md.me.name)
                vis = np.ones(ni)
                facing = np.ones(ni)
            elif (not uv_marks.material_uses_visibility(material)  # switched off for the whole material
                  or not any(uv_marks.uses_visibility(u) for u in users)):  # the artist unticked it (decision 139)
                vis = np.ones(ni)
                facing = np.ones(ni)
            else:
                order = np.argsort(isl, kind='stable')
                st = np.searchsorted(isl[order], np.arange(ni + 1))
                partly = uv_marks.partly_seen(scene)
                floor = float(vis_data.get('ambient', 0.0))
                vis = np.array([uv_marks.island_visibility(
                    visibility_core.score_face_set(users[0], faces[order[st[k]:st[k + 1]]], vis_data=vis_data),
                    visibility_core.seen_share_face_set(vis_data, faces[order[st[k]:st[k + 1]]]), partly, floor)
                    for k in range(ni)])
                facing = np.array([visibility_core.facing_face_set(vis_data, faces[order[st[k]:st[k + 1]]])
                                   for k in range(ni)])
                if vis_data.get('face_facing') is None:
                    self.no_facing_meshes.append(md.me.name)
            factors.append(vis)
            facings.append(facing)
            # set by hand, on the island's faces: the highest value of the island, final (no marks, visibility or t)
            set_on_faces = uv_marks.face_overrides(md.me)
            override = np.zeros(ni)
            mixed = np.zeros(ni, bool)
            if set_on_faces is not None:
                values = set_on_faces[faces].astype(np.float64)
                np.maximum.at(override, isl, values)
                mixed = np.bincount(isl, weights=np.abs(values - override[isl]) > 1e-6, minlength=ni) > 0
            overrides.append(override)
            override_mixed.append(mixed)
            # per user: 3D area and range; the island follows the user that needs the most texture
            best = first = None
            for u in users:
                areas = md.face_areas_world(u.matrix_world, cm2)[faces]
                if first is None and (areas <= FACE_AREA_MIN_CM2).any():
                    self.no_area_objects += [o.name for o in users]
                a3 = np.bincount(isl, weights=areas, minlength=ni)
                (flo, fhi), _source = uv_marks.density(u, scene)
                use = uv_marks.uses_visibility(u)  # users of one mesh can differ
                u_vis, u_facing = (vis, facing) if use else (np.ones(ni), np.ones(ni))
                cur_u = np.sqrt(uv_a / np.maximum(a3, 1e-30))
                # decision 160: the visibility factor at which the bottom of the range makes the thinnest face
                # MIN_FACE_TEXELS thick (thickness grows with the density), never above 1.0 and never below the
                # visibility itself; an island set by hand keeps its value (below)
                used = u_vis
                if MIN_FACE_TEXELS > 0.0:
                    bottom = target * flo * material_factor  # the bottom of the range at visibility 1.0
                    diag_q = p_uv / np.maximum(p_3d, 1e-30) / np.maximum(cur_u, 1e-30)
                    skip = no_floor | (a3 <= 1e-12) | (diag_q > COLLAPSE_Q) | (bottom <= 0.0)
                    need_f = MIN_FACE_TEXELS * cur_u / np.where(skip, 1.0, thin) / max(bottom, 1e-30)
                    used = np.where(skip, u_vis, np.maximum(u_vis, np.minimum(1.0, need_f)))
                lo = target * flo * material_factor * used
                hi = lo + u_facing * target * (fhi - flo) * material_factor * used
                lo = np.where(override > 0.0, target * override, lo)
                hi = np.where(override > 0.0, target * override, hi)
                raised = (used > u_vis * (1.0 + 1e-9)) & (override <= 0.0)
                need = lo / np.maximum(cur_u, 1e-30)
                row = (need, a3, lo, hi, np.where(raised, used, 0.0))
                if best is None:
                    best = first = row
                else:
                    take = need > best[0]
                    best = tuple(np.where(take, r1, r0) for r0, r1 in zip(best, row))
                    self.linked_range_differs += int((np.abs(need - first[0]) > 1e-6 * first[0]).sum())
            _need, a3, lo, hi, raised_to = best
            raised_parts.append(raised_to)
            direction = uv_marks.direction(users[0])[0]
            for k in range(ni):
                rows.append((pi, uv_a[k], a3[k], lo[k], hi[k], direction, p_uv[k], p_3d[k]))
            self.face_isl.append(isl + n_isl)
            self.bl.append(bl)
            self.bl_isl.append(bl_isl + n_isl)
            n_isl += ni
        self.n = n_isl
        self.part_of = np.array([r[0] for r in rows], np.int64)
        self.a_uv = np.array([r[1] for r in rows])
        self.a3 = np.array([r[2] for r in rows])
        self.lo = np.array([r[3] for r in rows])
        self.hi = np.array([r[4] for r in rows])
        # Scale to Fill (native UV packer decision 19): every mark at its Min (the scene's Min left out), the material
        # factor, the visibility and a multiplier set by hand; facing and the Max are not used
        scene_low = uv_marks.scene_freedom(scene)[0]
        self.vis = np.concatenate(factors) if factors else np.zeros(0)
        self.facing = np.concatenate(facings) if facings else np.zeros(0)
        self.override = np.concatenate(overrides) if overrides else np.zeros(0)
        self.override_mixed = np.concatenate(override_mixed) if override_mixed else np.zeros(0, bool)
        self.thin_px = np.concatenate(thins) if thins else np.zeros(0)  # thinnest face now, px; inf: none counts
        self.raised_to = np.concatenate(raised_parts) if raised_parts else np.zeros(0)  # decision 160, 0: not raised
        self.raised = self.raised_to > 0.0
        self.fill_density = np.where(self.override > 0.0, self.lo, self.lo / max(scene_low, 1e-12))
        self.dirs = np.array([r[5] for r in rows])
        self.cur = np.sqrt(self.a_uv / np.maximum(self.a3, 1e-30))  # px/cm as the UVs sit on the texture
        self.p_uv = np.array([r[6] for r in rows])
        self.p_3d = np.array([r[7] for r in rows])
        # degenerate: no 3D area (scale 1, kept out of the density check)
        self.degenerate = (self.a3 <= 1e-12) | ((self.a_uv <= 1e-12) & (self.p_uv <= 1e-9))
        # collapsed UVs (a line, a sliver or a point in UV, normal in 3D): scaling by area would blow them up
        # (factors up to 21,294 on the cockpit, one sliver 129,000 px long). Test: the UV bounding-box diagonal at
        # the area-based scale against the 3D bounding-box diagonal x density (an unrolled cylinder gives ~2.2).
        # Above COLLAPSE_Q the island is scaled so that the two diagonals match and is kept out of the density check.
        self.cur_len = self.p_uv / np.maximum(self.p_3d, 1e-30)
        diag_q = self.cur_len / np.maximum(self.cur, 1e-30)
        self.collapsed = ~self.degenerate & (diag_q > COLLAPSE_Q)
        # zero UV area (a line or a point): Blender's packer ignores or rescales such islands and drops them anywhere
        # (measured: gap 0 to packed islands, a 1 px line made 8.6 px long), and no scale gives them a density. They
        # are left out: UVs unchanged, no metrics.
        self.zero_area = without_uv_area(self.a_uv, self.p_uv)
        # triangles without UV area inside islands that have UV area (decision 118): packed, and reported
        self.uv_zero = (np.concatenate(uv_zero) if uv_zero else np.zeros(0, bool)) & ~self.zero_area
        self.upright = self.dirs == 'UPRIGHT'
        self.quarter = bool((self.dirs == 'QUARTER').any())
        self.turn_set = np.array([TURN_SETS.get(d, uv_fill.QUARTER) for d in self.dirs.tolist()], np.uint8)
        self.base = np.zeros(self.n)  # the angle that straightens a Free island (set in build_layout)
        self.fallbacks = 0  # packs the raster could not hold: the islands left on shelves
        self.member = np.full(self.n, -1, np.int64)  # per island the group of the last pack, -1: free
        self.group_turn = np.zeros(0, np.uint8)  # per group the turn set of its rectangle
        self.use_repair = True  # move islands outside the texture into its free space (uv_fill.repair, decision 156)
        self.pinned = (np.concatenate(pinned) if pinned else np.zeros(0, bool)) & ~self.zero_area
        # Keep Pinned Islands (decision 157): they keep their UVs, the others are packed around them
        self.fixed = self.pinned & uv_marks.keep_pinned(material)
        self.aside = np.zeros(self.n, bool)  # kept pinned islands outside the target area: left out of the layout
        self.off = self.zero_area.copy()  # islands that take no part in the layout (set again in build_layout)
        # the target area (decision 158): the layout is made in its frame, (0, 0) at its lower left corner, and moved
        # there when written; the area stands for the texture in every fit test
        self.area = uv_marks.target_area(material, self.size)
        self.origin = np.array(self.area[:2], np.float64)
        self.area_px = np.array(self.area[2:], np.float64) * self.size
        at = uv_marks.overflow_at(material)
        self.overflow_at = None if at is None else np.array(at, np.float64)
        self.no_area_objects = sorted(set(self.no_area_objects))

    def objects(self):
        return sorted({o.name for _md, users, _faces in self.parts for o in users})

    def objects_of(self, mask):
        return sorted({o.name for p in np.unique(self.part_of[mask]).tolist() for o in self.parts[p][1]})

    def objects_by_layout_size(self, mask):
        """Objects of the masked islands, the one whose island spans the most layout pixels first: an island's UV
        bounding-box diagonal at the bottom of its density range, so the long needles that push the layout out lead
        the report, not the screws."""
        span = self.p_uv * self.lo / np.maximum(self.cur, 1e-30)
        best = {}
        for i in np.flatnonzero(mask).tolist():
            for o in self.parts[self.part_of[i]][1]:
                best[o.name] = max(best.get(o.name, 0.0), float(span[i]))
        return [name for name, _span in sorted(best.items(), key=lambda item: (-item[1], item[0]))]

    # ---- the arrays of the layout ----------------------------------------------------------------------------------
    def build_layout(self):
        """The set's loops, triangles and boundary segments in one order (the parts one after the other), the islands
        set aside, and the angle that straightens each Free island."""
        loop_uv, face_start, face_isl = [], [], []
        self.loop_src = []  # per part: original loop indices in the layout's loop order
        loff = 0
        for pi, (md, users, faces) in enumerate(self.parts):
            fmask = np.zeros(md.nf, bool)
            fmask[faces] = True
            lsel = np.flatnonzero(fmask[md.loop_face])
            loop_uv.append(md.UV[lsel])
            # faces of the part in loop order (loop_start ascending)
            fo = faces[np.argsort(md.PS[faces])]
            face_start.append(np.cumsum(np.concatenate([[0], md.PT[fo][:-1]])) + loff)
            fi = np.full(md.nf, -1, np.int64)
            fi[faces] = self.face_isl[pi]
            face_isl.append(fi[fo])
            self.loop_src.append(lsel)
            loff += len(lsel)
        nl = loff
        self.n_loops = nl
        self.face_island = np.concatenate(face_isl)
        nf = len(self.face_island)
        FS = np.concatenate(face_start)
        self.uv0 = np.concatenate(loop_uv)  # original UVs of the set, in the layout's loop order
        self.loop_face_t = np.repeat(np.arange(nf), np.diff(np.concatenate([FS, [nl]])))
        self.loop_isl = self.face_island[self.loop_face_t]
        # triangles: the source meshes' own triangulation (a concave or folded UV n-gon has a different area under
        # another triangulation), mapped to the layout's loops
        tl_all, ti_all, bl_t, bl_i = [], [], [], []
        self.fmask_tri = []  # per part: the mesh's triangles that belong to the set
        off = 0
        for pi, lsel in enumerate(self.loop_src):
            md, _users, faces = self.parts[pi]
            fm = np.zeros(md.nf, bool)
            fm[faces] = True
            tm = fm[md.TP]
            self.fmask_tri.append(tm)
            tl_all.append(np.searchsorted(lsel, md.TL[tm]) + off)
            fi = np.full(md.nf, -1, np.int64)
            fi[faces] = self.face_isl[pi]
            ti_all.append(fi[md.TP[tm]])
            # boundary loops (segment from the loop to the next one) in temp order
            pos = np.searchsorted(lsel, self.bl[pi])
            nxt_pos = np.searchsorted(lsel, md.next[self.bl[pi]])
            bl_t.append(np.stack([pos + off, nxt_pos + off], 1))
            bl_i.append(self.bl_isl[pi])
            off += len(lsel)
        self.TLt = np.concatenate(tl_all)
        self.tri_isl = np.concatenate(ti_all)
        self.tri_face = self.loop_face_t[self.TLt[:, 0]]  # the layout's face of each triangle
        # per triangle: has 3D area and is no needle, so its face counts for texel centres (decision 161)
        self.tri_counted = np.concatenate([counted[self.fmask_tri[pi]] for pi, counted in
                                           enumerate(self.tri_counted_parts)]) if self.parts else np.zeros(0, bool)
        self.seg_loops = np.concatenate(bl_t) if bl_t else np.zeros((0, 2), np.int64)
        self.seg_isl = np.concatenate(bl_i) if bl_i else np.zeros(0, np.int64)
        if self.fixed.any() and self.overflow_at is not None:
            # with a target area the area is packed as if empty (decision 159): every kept pinned island keeps its UVs
            # and is left out of the layout, as an island without UV area is
            self.aside = self.fixed.copy()
            self.fixed = np.zeros(self.n, bool)
            self.off = self.zero_area | self.aside
        elif self.fixed.any():
            # (without a target area the area is the whole texture) a kept pinned island not wholly inside it is no
            # obstacle: it keeps its UVs and is left out of the layout
            lo = np.full((self.n, 2), np.inf)
            hi = np.full((self.n, 2), -np.inf)
            np.minimum.at(lo, self.loop_isl, self.uv0)
            np.maximum.at(hi, self.loop_isl, self.uv0)
            x, y, w, h = self.area
            eps = 1e-6
            inside = (lo >= np.array([x, y]) - eps).all(1) & (hi <= np.array([x + w, y + h]) + eps).all(1)
            self.aside = self.fixed & ~inside
            self.fixed = self.fixed & inside
            self.off = self.zero_area | self.aside
        # Free islands straightened by their tightest box (native UV packer decision 20); the scale of a pack does not
        # change the angle
        free = (self.dirs == 'FREE') & ~self.off & ~self.fixed
        if free.any():
            self.base = uv_fill.straighten(self.px(self.uv0)[self.TLt], self.tri_isl, self.n, free)
        self._align()

    def _align(self):
        """UV Align marks (native UV packer decisions 7 and 12): the marked segments of the set (loop to next loop in the
        layout's order), and per island with any the turn that fits them best (its base angle, in place of a Free
        island's straightening); from there it turns only as keeps them on their axes, never more than its direction
        allows. Kept pinned islands and islands left out are not turned."""
        seg_a, seg_b, kinds = [], [], []
        off = 0
        for pi, lsel in enumerate(self.loop_src):
            md = self.parts[pi][0]
            marks = uv_align.edge_marks(md.me)
            if marks is not None:
                edge = np.zeros(md.nl, np.int64)
                md.me.loops.foreach_get('edge_index', edge)
                kind = marks[edge[lsel]]
                hit = np.flatnonzero(kind)
                seg_a.append(hit + off)
                seg_b.append(np.searchsorted(lsel, md.next[lsel[hit]]) + off)
                kinds.append(kind[hit])
            off += len(lsel)
        self.align_seg = (np.stack([np.concatenate(seg_a), np.concatenate(seg_b)], 1) if seg_a
                          else np.zeros((0, 2), np.int64))
        self.align_kind = np.concatenate(kinds) if kinds else np.zeros(0, np.int32)
        self.align_isl = self.loop_isl[self.align_seg[:, 0]]
        self.aligned = np.zeros(self.n, bool)
        if not len(self.align_kind):
            return
        P = self.px(self.uv0)
        d = P[self.align_seg[:, 1]] - P[self.align_seg[:, 0]]
        length = np.linalg.norm(d, axis=1)
        angle = np.arctan2(d[:, 1], d[:, 0])
        movable = ~self.off & ~self.fixed
        for i in np.unique(self.align_isl).tolist():
            sel = (self.align_isl == i) & (length > 1e-9)
            if not movable[i] or not sel.any():
                continue
            self.base[i], _off = uv_align.best_fit(angle[sel], length[sel], self.align_kind[sel])
            self.aligned[i] = True
            axis = uv_fill.FLIP if np.isin(self.align_kind[sel], [uv_align.HORIZONTAL, uv_align.VERTICAL]).any() \
                else uv_fill.QUARTER
            self.turn_set[i] = min(int(self.turn_set[i]), axis)

    def px(self, uv):
        """UV -> pixels of the set's texture."""
        return uv * self.size

    def densities(self, t):
        if self.scale is not None:  # Scale to Fill: one factor on the ratios, t not used
            return self.fill_density * self.scale
        return self.lo + t * (self.hi - self.lo)

    def ranges(self):
        """(low, high) density per island that the layout must keep: the range, or with Scale to Fill the scaled
        density."""
        if self.scale is not None:
            d = self.fill_density * self.scale
            return d, d
        return self.lo, self.hi

    def island_scale(self, t):
        """Linear UV scale per island for density t, 1.0 for degenerate islands."""
        d = self.densities(t)
        f = np.where(self.collapsed, d / np.maximum(self.cur_len, 1e-30), d / np.maximum(self.cur, 1e-30))
        return np.where(self.degenerate, 1.0, f)

    # ---- one pack --------------------------------------------------------------------------------------------------
    def _prepared_uv(self, t):
        """UVs of every loop, each island scaled about its own centre to density t and spread on shelves so that no
        two islands overlap (merge_overlap must not merge islands that only touch after scaling). Returns (UVs, side
        of the square region)."""
        P = self.uv0.copy()
        li = self.loop_isl
        lo = np.full((self.n, 2), np.inf)
        hi = np.full((self.n, 2), -np.inf)
        np.minimum.at(lo, li, P)
        np.maximum.at(hi, li, P)
        c = 0.5 * (lo + hi)
        f = self.island_scale(t)
        P = c[li] + (P - c[li]) * f[li][:, None]
        lo = c + (lo - c) * f[:, None]
        hi = c + (hi - c) * f[:, None]
        size = hi - lo
        g = 4.0 * (self.margin_px + 2) / self.size
        order = np.argsort(-size[:, 1], kind='stable')
        row_w = math.sqrt(float(((size[:, 0] + g) * (size[:, 1] + g)).sum()))
        row_w = max(row_w, float(size[:, 0].max()) + g)
        off = np.zeros((self.n, 2))
        x = y = g
        row_h = 0.0
        for u in order.tolist():
            if x + size[u, 0] > row_w + g and x > g:
                x = g
                y += row_h + g
                row_h = 0.0
            off[u] = (x, y)
            x += size[u, 0] + g
            row_h = max(row_h, size[u, 1])
        P = P - lo[li] + off[li]
        return P, max(float(P[:, 0].max()), float(P[:, 1].max())) + g

    def pack(self, t):
        """Pack at density t with the FSS packer (uv_fill.place): every island that is not kept, at its density, turned as
        its direction allows, around the kept pinned islands. Returns (final UVs, k, extent px (x, y), prepared UVs: the
        islands scaled, as they were before the placement turned them). Should the raster hold no layout, the islands
        stay on the shelves of the preparation, apart but loose (counted in fallbacks)."""
        if not (~self.off & ~self.fixed).any():  # every island kept: nothing to pack
            Q = self._kept(self.uv0.copy())
            return (Q, *self._extent(Q), Q)
        P = self._kept(self._prepared_uv(t)[0])
        laid = ~self.off
        keep = laid & ~self.fixed
        px = self.px(P)
        groups = self._groups(keep, px)
        self.groups = len(groups)
        self.member = np.full(self.n, -1, np.int64)
        self.group_turn = np.zeros(0, np.uint8)
        if groups:
            F = self._place_grouped(px, laid, keep, groups)
        else:
            kt = laid[self.tri_isl]
            placed = uv_fill.place(px[self.TLt][kt], self.tri_isl[kt], self.n, keep, self.turn_set,
                                   self.margin_px + MARGIN_EXTRA, fixed=self.fixed, base=self.base)
            F = None if placed is None else uv_fill.apply(px, self.loop_isl, keep, *placed, base=self.base)
        if F is None:
            self.fallbacks += 1
            Q = P.copy()
        else:
            if not self.fixed.any():
                # the raster starts the layout at a whole cell beyond half the gap: slid back as one block to half the
                # gap exactly (the gaps between islands do not change)
                moving = keep[self.loop_isl]
                F[moving] -= np.maximum(F[moving].min(0) - 0.5 * (self.margin_px + MARGIN_EXTRA), 0.0)
            Q = self._kept(F / self.size)
        k, ext = self._extent(Q)
        return Q, k, ext, P

    def _groups(self, keep, px):
        """Object priority (native UV packer decisions 18 and 21): per object (a mesh, packed once for all its users)
        the islands that stay together, its largest first until they hold the priority's share of its island area; 1:
        every island, 0: none. A group of fewer than two islands is none. px: the scaled layout (pixels)."""
        p = self.priority
        if p <= 0.0:
            return []
        area = np.bincount(self.tri_isl, weights=tri_area(px[self.TLt]), minlength=self.n)
        groups = []
        for part in np.unique(self.part_of[keep]).tolist():
            ids = np.flatnonzero(keep & (self.part_of == part))
            ids = ids[np.lexsort((ids, -area[ids]))]
            if p < 1.0:
                a = area[ids]
                before = np.cumsum(a) - a
                ids = ids[before < p * a.sum()]
            if len(ids) >= 2:
                groups.append(ids)
        return groups

    def _place_grouped(self, px, laid, keep, groups):
        """The layout (pixels, every loop) with each group packed on its own into its tightest layout, and then the
        groups' rectangles placed as boxes with the islands that are free, around the kept pinned islands. A group's
        rectangle turns only as all its islands may: Upright when one is, else Flip when one is, else Quarter. None when
        a raster could not hold a layout."""
        n = self.n
        gap = self.margin_px + MARGIN_EXTRA
        member = np.full(n, -1, np.int64)
        F = px.copy()
        rects, rect_turn = [], []
        for g, ids in enumerate(groups):
            member[ids] = g
            inside = np.zeros(n, bool)
            inside[ids] = True
            kt = inside[self.tri_isl]
            placed = uv_fill.place(px[self.TLt][kt], self.tri_isl[kt], n, inside, self.turn_set, gap, base=self.base)
            if placed is None:
                return None
            lp = inside[self.loop_isl]
            F[lp] = uv_fill.apply(px[lp], self.loop_isl[lp], inside, *placed, base=self.base)
            lo, hi = F[lp].min(0), F[lp].max(0)
            rects += [[lo, (hi[0], lo[1]), hi], [lo, hi, (lo[0], hi[1])]]
            sets = self.turn_set[ids]
            rect_turn.append(uv_fill.UPRIGHT if (sets == uv_fill.UPRIGHT).any()
                             else uv_fill.FLIP if (sets == uv_fill.FLIP).any() else uv_fill.QUARTER)
        G = len(groups)
        self.member = member
        self.group_turn = np.array(rect_turn, np.uint8)
        free = keep & (member < 0)
        kt = (laid & (member < 0))[self.tri_isl]  # the free islands and the kept pinned ones
        tri = np.concatenate([px[self.TLt][kt], np.array(rects, np.float64)])
        tri_isl = np.concatenate([self.tri_isl[kt], n + np.repeat(np.arange(G), 2)])
        active = np.concatenate([free, np.ones(G, bool)])
        base = np.concatenate([self.base, np.zeros(G)])
        placed = uv_fill.place(tri, tri_isl, n + G, active, np.concatenate([self.turn_set, rect_turn]).astype(np.uint8),
                               gap, fixed=np.concatenate([self.fixed, np.zeros(G, bool)]), base=base)
        if placed is None:
            return None
        out = px.copy()
        lf = free[self.loop_isl]
        out[lf] = uv_fill.apply(px[lf], self.loop_isl[lf], active, *placed, base=base)
        lg = (member >= 0)[self.loop_isl]
        out[lg] = uv_fill.apply(F[lg], n + member[self.loop_isl[lg]], active, *placed, base=base)
        return out

    def _kept(self, Q):
        """Q with the islands that are not packed at their own UVs: those without UV area and those set aside as they
        are, the kept pinned islands in the target area's frame."""
        zl = self.off[self.loop_isl]
        Q[zl] = self.uv0[zl]
        fl = self.fixed[self.loop_isl]
        Q[fl] = self.uv0[fl] - self.origin
        return Q

    def _extent(self, Q):
        """(k, extent px (x, y)) of a layout: how far the packed islands reach from the area's corner; k against the
        target area (the whole texture without one, decision 158)."""
        Qp = Q[~self.off[self.loop_isl]]
        ext = Qp.max(0) * self.size
        if Qp.min() < -1e-7:
            ext = ext + np.maximum(0, -Qp.min(0) * self.size)
        return float((ext / self.area_px).max()), ext

    def repair(self, Q):
        """The islands of layout Q outside the texture moved into its free space (uv_fill.repair, decision 156); the islands
        of a group of the last pack (Object Priority) move as one piece, turned as its rectangle may. Returns (UVs,
        islands placed inside, islands left outside (a mask), their area in px^2), or None when none was outside."""
        n = self.n
        G = len(self.group_turn)
        unit = np.where(self.member >= 0, n + self.member, np.arange(n))  # per island: itself or its group
        keep = np.concatenate([~self.off & (self.member < 0), np.ones(G, bool)])
        px = self.px(Q)
        kt = (~self.off)[self.tri_isl]
        aside = None if self.overflow_at is None else (self.overflow_at - self.origin) * self.size  # in the area's frame
        moved, turns, origin, offset, outside, outside_px2 = uv_fill.repair(
            px[self.TLt][kt], unit[self.tri_isl[kt]], n + G, keep, np.concatenate([self.turn_set, self.group_turn]),
            self.margin_px + MARGIN_EXTRA, self.area_px, fixed=np.concatenate([self.fixed, np.zeros(G, bool)]),
            aside=aside)
        if not moved.any():
            return None
        F = uv_fill.apply(px, unit[self.loop_isl], moved, turns, origin, offset) / self.size
        moved_isl, outside_isl = moved[unit], outside[unit]
        return F, int((moved_isl & ~outside_isl).sum()), outside_isl, outside_px2


def search(ts, progress=None):
    """Decision 156 (replacing the search of decision 113): pack at t = 1, the top of every island's range; islands outside
    the texture go into its free space (repair). Still some outside: pack once more at t = 0, every island at the bottom
    of its range, and repair again; still some outside: overflow. Never a density between them. Returns (the chosen pack,
    packs, mode)."""
    packs = []
    most = SCALE_PACKS if ts.scale_fill else 2

    def share(done):
        # of the bar: between reading the islands and measuring; a set that fits at once jumps ahead, as it should
        return PROGRESS_READ + (PROGRESS_MEASURE - PROGRESS_READ) * done / most

    def run(t):
        if progress is not None:
            where = (f'scale x{ts.scale:.3f}' if ts.scale is not None else f'at {t * 100:.0f} % of the density range')
            progress(f'Trying layout {len(packs) + 1} of at most {most}, {where}', share(len(packs)))
        Q, k, ext, P = ts.pack(t)
        packs.append(t)
        r = {'t': t, 'Q': Q, 'k': k, 'ext': ext, 'pre': P}
        r.update(repaired=False, placed=0, outside=0, outside_px2=0.0, outside_isl=None)
        if (r['k'] > 1.0 or ts.fixed.any()) and ts.use_repair:  # kept pinned islands: also clear them
            if progress is not None:
                progress(f'Moving islands outside the texture into free space, layout {len(packs)}', share(len(packs) - 0.25))
            fixed = ts.repair(r['Q'])
            if fixed is not None:
                F, placed, outside, outside_px2 = fixed
                r.update(Q=F, repaired=True, placed=placed)
                if outside.any():
                    # k and the extent stay those of the whole layout: the size that would hold it
                    r.update(outside=int(outside.sum()), outside_px2=outside_px2, outside_isl=outside)
                else:
                    k2, ext2 = ts._extent(F)
                    r.update(k=k2, ext=ext2)
        return r

    def fits(r):
        return r['outside'] == 0 and r['k'] <= 1.0 + 1e-9

    if ts.scale_fill:
        return _search_scale(ts, run, fits, packs)
    r1 = run(1.0)
    if fits(r1):
        return r1, len(packs), 'underflow'
    if np.allclose(ts.lo, ts.hi):  # no range: t = 0 is the same layout
        return r1, len(packs), 'overflow'
    r0 = run(0.0)
    return r0, len(packs), 'fit' if fits(r0) else 'overflow'


def _search_scale(ts, run, fits, packs):
    """Scale to Fill (native UV packer decision 9): the largest scale of the density ratios at which every island that
    is not kept fits the texture (or the target area). The layout grows about as the scale does: each pack aims just
    inside from the last k, within the bracket of the largest scale that fitted and the smallest that did not, halved
    when the aim leaves it. At most SCALE_PACKS packs; ends when the bracket is within SCALE_TOL. Returns (the chosen
    pack, packs, 'scaled'), or the last pack and 'overflow' when no scale fitted."""
    good = bad = None
    scale = 1.0
    r = None
    for _ in range(SCALE_PACKS):
        ts.scale = scale
        r = run(1.0)
        r['scale'] = scale
        if fits(r):
            if good is None or scale > good['scale']:
                good = r
        elif bad is None or scale < bad:
            bad = scale
        low = good['scale'] if good is not None else 0.0
        if good is not None and bad is not None and bad <= low * (1.0 + SCALE_TOL):
            break
        aim = scale / max(r['k'], 1e-9) * (1.0 - 0.5 * SCALE_TOL)
        if bad is not None and not low < aim < bad:
            aim = math.sqrt(low * bad) if low > 0.0 else 0.5 * bad
        elif bad is None and aim <= low * (1.0 + SCALE_TOL):
            aim = low * 1.1  # the layout did not grow with the scale (kept pinned islands set its side): step up
        scale = aim
    if good is None:
        ts.scale = r['scale']
        return r, len(packs), 'overflow'
    ts.scale = good['scale']
    return good, len(packs), 'scaled'


def _face_hits(ts, T, tri):
    """Per face of the layout: a texel centre lies in one of the triangles `tri` (indices) of layout triangles T."""
    hit = np.zeros(len(ts.face_island), bool)
    hit[ts.tri_face[tri[texel_centres_hit(T[tri])]]] = True
    return hit


def _gap_offenders(ts, Q, moved):
    """Per island: named in a gap below the margin + ALIGN_HEADROOM or an overlap, among the islands of `moved` and
    their neighbours (layout_metrics on those only)."""
    px = ts.px(Q)
    laid = ~ts.off
    lo = np.full((ts.n, 2), np.inf)
    hi = np.full((ts.n, 2), -np.inf)
    np.minimum.at(lo, ts.loop_isl, px)
    np.maximum.at(hi, ts.loop_isl, px)
    ids = np.flatnonzero(laid)
    a, b = box_pairs(lo[ids], hi[ids], pad=0.5 * ts.margin_px + 1.0)
    a, b = ids[a], ids[b]
    near = moved[a] | moved[b]
    subset = moved.copy()
    subset[a[near]] = True
    subset[b[near]] = True
    kt = subset[ts.tri_isl]
    ks = subset[ts.seg_isl]
    _m, offenders = layout_metrics(px[ts.TLt][kt], ts.tri_isl[kt], px[ts.seg_loops][ks], ts.seg_isl[ks], ts.n,
                                   ts.margin_px + ALIGN_HEADROOM + GAP_TOL)
    found = np.zeros(ts.n, bool)
    found[list(offenders)] = True
    return found


def align_to_texels(ts, res):
    """Decision 161: each island of the chosen layout with a face that holds no texel centre moves by less than a texel
    (steps of 1 / ALIGN_STEPS texel, -1/2 to just under +1/2 in x and y) to where the most of its faces hold one; ties:
    the smallest move. Its density does not change. Not moved: kept pinned islands, islands left out or left outside,
    a move that would take an island inside the area out of it, and an island that would then come closer than the
    margin + ALIGN_HEADROOM to another or overlap it (layout_metrics): its next best move that does not go the same
    way, at most ALIGN_TRIES moves, else it stays where it was. Faces count when a triangle has 3D area and is no
    needle (tri_flags). Returns res with the UVs moved and the counts."""
    px = ts.px(res['Q'])
    T = px[ts.TLt]
    laid = ~ts.off
    counted = ts.tri_counted & laid[ts.tri_isl]
    nf = len(ts.face_island)
    face_counted = np.bincount(ts.tri_face[counted], minlength=nf) > 0
    # a triangle holding a disk SURE_CENTRE wide holds a centre wherever it lies: its face needs no search
    perimeter = sum(np.linalg.norm(T[:, (i + 1) % 3] - T[:, i], axis=1) for i in range(3))
    sure = counted & (4.0 * tri_area(T) >= SURE_CENTRE * perimeter + 1e-9)
    face_sure = np.bincount(ts.tri_face[sure], minlength=nf) > 0
    open_tri = np.flatnonzero(counted & ~face_sure[ts.tri_face])
    hit0 = face_sure | _face_hits(ts, T, open_tri)
    missing0 = face_counted & ~hit0
    stats = {'texel_faces': int(face_counted.sum()), 'texel_faces_before': int(missing0.sum()),
             'texel_faces_after': int(missing0.sum()), 'texel_shifted': 0, 'texel_kept_for_margin': 0}
    steps = int(ALIGN_STEPS)
    outside = res.get('outside_isl')
    movable = laid & ~ts.fixed & (np.ones(ts.n, bool) if outside is None else ~outside)
    cand = np.zeros(ts.n, bool)
    cand[ts.face_island[missing0]] = True
    cand &= movable
    if steps <= 0 or not cand.any():
        return dict(res, **stats)
    ids = np.flatnonzero(cand)
    local = np.full(ts.n, -1, np.int64)
    local[ids] = np.arange(len(ids))
    tri = open_tri[cand[ts.tri_isl[open_tri]]]
    grid = (np.arange(steps) - steps // 2) / steps
    shifts = np.array([(dx, dy) for dy in grid for dx in grid])
    # a move must keep an island that lies inside the area inside it
    lo = np.full((ts.n, 2), np.inf)
    hi = np.full((ts.n, 2), -np.inf)
    np.minimum.at(lo, ts.loop_isl, px)
    np.maximum.at(hi, ts.loop_isl, px)
    eps = 1e-6
    inside = ((lo >= -eps) & (hi <= ts.area_px + eps)).all(1)[ids]
    score = np.zeros((len(ids), len(shifts)))
    tri_face = ts.tri_face[tri]
    for gy, dy in enumerate(grid):  # the rows once per step in y, the steps in x on their spans
        ti, xl, xr = centre_rows(T[tri] + np.array([0.0, dy]))
        for gx, dx in enumerate(grid):
            s = gy * steps + gx
            face_hit = np.zeros(nf, bool)
            face_hit[tri_face[ti[np.ceil(xl + dx - 0.5) <= np.floor(xr + dx - 0.5)]]] = True
            score[:, s] = np.bincount(local[ts.face_island[np.flatnonzero(face_hit)]], minlength=len(ids))
            d = shifts[s]
            stays = ((lo[ids] + d >= -eps) & (hi[ids] + d <= ts.area_px + eps)).all(1)
            score[~stays & inside, s] = -1.0
    zero = int(np.flatnonzero((shifts == 0.0).all(1))[0])
    # per island its moves best first: the most faces; between equal counts the smallest move (a move is under 0.71 px,
    # so it never outweighs a face). Every move ranked above no move gains a face
    order = np.argsort(-(score - 0.5 * np.hypot(shifts[:, 0], shifts[:, 1])[None]), axis=1, kind='stable')
    rank = np.argsort(order, axis=1)  # per island and move: its place in the island's order
    alive = rank < rank[:, zero][:, None]  # the moves that gain a face
    tried = np.zeros(len(ids), np.int64)
    choice = np.full(len(ids), zero)
    changed = order[:, 0] != zero
    choice[changed] = order[changed, 0]
    Q = res['Q'].copy()
    for _round in range(ALIGN_TRIES):
        if not changed.any():
            break
        lc = np.zeros(ts.n, bool)
        lc[ids[changed]] = True
        loops = lc[ts.loop_isl]
        Q[loops] = res['Q'][loops] + shifts[choice[local[ts.loop_isl[loops]]]] / ts.size
        # an island that came closer than the margin to another, or overlaps one: its next best move, or none
        bad = np.flatnonzero(changed & _gap_offenders(ts, Q, lc)[ids])
        changed[:] = False
        tried[bad] += 1
        for i in bad.tolist():  # the next best move that does not go the failed move's way (dot product above 0)
            alive[i] &= shifts @ shifts[choice[i]] <= 0.0
            left = order[i][alive[i][order[i]]]
            choice[i] = left[0] if len(left) and tried[i] < ALIGN_TRIES else zero
        lc[:] = False
        lc[ids[bad]] = True
        loops = lc[ts.loop_isl]
        Q[loops] = res['Q'][loops] + shifts[choice[local[ts.loop_isl[loops]]]] / ts.size
        changed[bad[choice[bad] != zero]] = True
    else:
        if changed.any():  # still too close after the last try: back where it was
            choice[changed] = zero
    gone = choice == zero
    back = np.zeros(ts.n, bool)
    back[ids[gone]] = True
    Q[back[ts.loop_isl]] = res['Q'][back[ts.loop_isl]]
    moved = np.zeros(ts.n, bool)
    moved[ids[~gone]] = True
    while moved.any():  # an island put back can be too close to a neighbour's move: measured once over all moves
        bad = moved & _gap_offenders(ts, Q, moved)
        if not bad.any():
            break
        Q[bad[ts.loop_isl]] = res['Q'][bad[ts.loop_isl]]
        moved &= ~bad
    kept = int(((order[:, 0] != zero) & ~moved[ids]).sum())
    hit = face_sure | _face_hits(ts, ts.px(Q)[ts.TLt], open_tri)
    stats.update(texel_faces_after=int((face_counted & ~hit).sum()), texel_shifted=int(moved.sum()),
                 texel_kept_for_margin=kept)
    out = dict(res, Q=Q, **stats)
    if not res.get('outside'):  # as search does: with islands left outside, k stays the whole layout's
        out['k'], out['ext'] = ts._extent(Q)
    return out


def pack_set(ts, progress=None):
    """The search of decision 156, then the measure of the chosen layout. The raster keeps the gap by construction, so
    there is one round (Blender's Pack Islands needed proxy islands and an AABB fallback). Returns (chosen pack, mode,
    metrics)."""
    # pinned islands kept as the artist left them (decision 157): their own gaps and overlaps are not the packer's
    pinned_violations = pinned_overlaps = 0
    if ts.fixed.any():
        px0 = ts.px(ts.uv0)
        kt = ts.fixed[ts.tri_isl]
        ks = ts.fixed[ts.seg_isl]
        base, _offenders = layout_metrics(px0[ts.TLt][kt], ts.tri_isl[kt], px0[ts.seg_loops][ks], ts.seg_isl[ks], ts.n,
                                          ts.margin_px)
        pinned_violations, pinned_overlaps = base['margin_violations'], base['overlap_tri_pairs']
    res, packs, mode = search(ts, progress)
    if progress is not None:
        progress('Moving small islands onto texel centres', PROGRESS_MEASURE)
    res = align_to_texels(ts, res)
    if progress is not None:
        progress('Measuring the layout', PROGRESS_MEASURE)
    row, _offenders = evaluate(ts, res)
    row.update(mode=mode, packs=packs, scale_fill=ts.scale_fill, scale=ts.scale,
               target_reached=None if ts.scale is None else ts.target * ts.scale, repaired=res['repaired'], placed_islands=res['placed'],
               outside_islands=res['outside'], outside_area_pct=100.0 * res['outside_px2'] / float(ts.area_px.prod()),
               pinned_islands=int(ts.pinned.sum()), kept_pinned=bool((ts.fixed | ts.aside).any()),
               pinned_aside=int(ts.aside.sum()), area=list(ts.area),
               overflow_at=None if ts.overflow_at is None else ts.overflow_at.tolist(),
               pinned_conflicts=int(pinned_violations + pinned_overlaps), fallbacks=ts.fallbacks,
               straightened_islands=int(((ts.base != 0.0) & ~ts.aligned).sum()), priority=ts.priority, priority_groups=ts.groups,
               texel_faces=res['texel_faces'], texel_faces_before=res['texel_faces_before'],
               texel_faces_after=res['texel_faces_after'], texel_shifted=res['texel_shifted'],
               texel_kept_for_margin=res['texel_kept_for_margin'])
    return res, mode, row


def evaluate(ts, res):
    """Metrics of a pack, from the coordinates written back (pixel space of the texture): gaps and overlaps, the
    density of every island against its range, size and fill. Returns (metrics, islands named in a violation or an
    overlap)."""
    px = ts.px(res['Q'])
    tri = px[ts.TLt]
    seg = px[ts.seg_loops]
    kt = ~ts.off[ts.tri_isl]
    ks = ~ts.off[ts.seg_isl]
    m, offenders = layout_metrics(tri[kt], ts.tri_isl[kt], seg[ks], ts.seg_isl[ks], ts.n, ts.margin_px)
    # density per island against its range (degenerate, collapsed and zero-area islands have none)
    a_uv = np.bincount(ts.tri_isl, weights=tri_area(tri), minlength=ts.n)
    d = np.sqrt(a_uv / np.maximum(ts.a3, 1e-30))
    ok = ~ts.degenerate & ~ts.collapsed & ~ts.off & ~ts.fixed  # a kept pinned island keeps its density
    low, high = ts.ranges()
    dev = np.maximum(np.where(d < low, (low - d) / low, 0.0), np.where(d > high, (d - high) / high, 0.0))[ok]
    big = a_uv[ok] >= 100.0
    up_err = 0.0
    if ts.upright.any():
        e_new = seg[:, 1] - seg[:, 0]
        pre_seg = ts.px(res['pre'])[ts.seg_loops]
        e_old = pre_seg[:, 1] - pre_seg[:, 0]
        # an Upright island turned by its UV Align edges is measured by them instead (below)
        sel = (ts.upright & ~ts.aligned)[ts.seg_isl] & (np.linalg.norm(e_old, axis=1) > 1e-3)
        if sel.any():
            ang = np.arctan2(e_old[sel, 0] * e_new[sel, 1] - e_old[sel, 1] * e_new[sel, 0],
                             (e_old[sel] * e_new[sel]).sum(1))
            up_err = float(np.abs(ang).max())
    # UV Align: how far each marked segment of a packed island lies from its axis (decision 12)
    align_off = np.zeros(0)
    on = ts.aligned[ts.align_isl]
    if on.any():
        d = px[ts.align_seg[on, 1]] - px[ts.align_seg[on, 0]]
        good = np.linalg.norm(d, axis=1) > 1e-9
        align_off = np.degrees(np.abs(uv_align.residual(np.arctan2(d[good, 1], d[good, 0]), ts.align_kind[on][good])))
    off_isl = np.unique(ts.align_isl[on][np.flatnonzero(good)[align_off > uv_align.MAX_OFF_DEG]]) if on.any() else []
    k = res['k']
    need, fits = needed_size(k, ts.size)
    area_px = float(a_uv[~ts.off].sum())
    m.update({
        't': res['t'], 'k': k, 'extent_px': [float(res['ext'][0]), float(res['ext'][1])],
        'needed_size': need, 'fits_8192': fits,
        # fill of the needed size; beyond 8192 of the layout's k square (never above 100 % unless islands overlap)
        'fill_pct': 100.0 * area_px / ((need if need else k * ts.size) ** 2),
        'fill_current_pct': 100.0 * area_px / float(ts.area_px.prod()),  # of the target area
        'density_out_of_range_max': float(dev.max()) if len(dev) else 0.0,
        'density_out_of_range_max_ge100px': float(dev[big].max()) if big.any() else 0.0,
        'density_out_of_range_mean': float((dev * ts.a3[ok]).sum() / max(ts.a3[ok].sum(), 1e-30)) if len(dev) else 0.0,
        'upright_rotation_err_rad': up_err,
        'aligned_islands': int(ts.aligned.sum()), 'align_edges': int(len(align_off)),
        'align_off_edges': int((align_off > uv_align.MAX_OFF_DEG).sum()),
        'align_off_max_deg': float(align_off.max()) if len(align_off) else 0.0,
        'align_off_objects': ts.objects_of(np.isin(np.arange(ts.n), off_isl)),
    })
    return m, offenders


def aligned_to_corner(ts, Q, corner, outside=None):
    """The layout Q (in the target area's frame) moved as one block to a corner of the area, by whole pixels, as far
    from that corner's edges as the layout was from the origin's, and then into the area (decision 158). Islands
    without UV area and kept pinned islands keep their UVs. BOTTOM_LEFT, the layout's own corner, moves nothing.
    outside: the islands left beyond the edge (decision 156), which move along but do not count for the block's bounds;
    with an overflow position they stay where the repair put them."""
    keep = ~ts.off[ts.loop_isl]
    bounds = keep if outside is None else keep & ~outside[ts.loop_isl]
    if not bounds.any():  # every island beyond the edge
        bounds = keep
    lo, hi = Q[bounds].min(0), Q[bounds].max(0)
    width, height = ts.area[2:]
    shift = np.zeros(2)
    if corner.endswith('RIGHT'):
        shift[0] = np.floor((width - lo[0] - hi[0]) * ts.size) / ts.size
    if corner.startswith('TOP'):
        shift[1] = np.floor((height - lo[1] - hi[1]) * ts.size) / ts.size
    moved = Q.copy()
    block = keep if outside is None or ts.overflow_at is None else keep & ~outside[ts.loop_isl]
    moved[block] += shift
    moved[keep] += ts.origin
    fl = ts.fixed[ts.loop_isl]
    moved[fl] = ts.uv0[fl]  # exactly as they were
    return moved


def write_back(ts, res):
    """Write the chosen layout into the source meshes' active UV maps (only the set's loops)."""
    uv = res['Q']
    off = 0
    for pi, (md, _users, _faces) in enumerate(ts.parts):
        lsel = ts.loop_src[pi]
        md.UV[lsel] = uv[off:off + len(lsel)]
        off += len(lsel)
        md.uv_layer.data.foreach_set('uv', md.UV.astype(np.float32).ravel())
        md.me.update()


# ------------------------------------------------------------------------------------------------------------------
# Pack and measure
# ------------------------------------------------------------------------------------------------------------------

def _mesh_materials(md, users):
    """The materials (None for faces without one) that the faces of a mesh use, by its first user."""
    slots = [slot.material for slot in users[0].material_slots]
    materials = []
    for index in np.unique(md.MI).tolist():
        material = slots[index] if index < len(slots) else None
        if material not in materials:
            materials.append(material)
    return materials


def face_densities(objects, scene, view_layer):
    """The density in px/cm Pack gives each face of the objects' meshes, read from TextureSet without packing: of the
    set's last Pack or Check All when there is one, else the top of the island's range (as the island list shows it).

    Keep UVs sets get their value too: Keep UVs only leaves a set out of one packing run, it is packed another time.
    Returns {mesh name: (per face px/cm, NaN where there is none, set names without a result, failed)}. NaN: an island
    without UV or 3D area, a face of a mesh the packer does not take."""
    meshes = _meshes(view_layer)
    vis_cache = {}
    found = {}
    for obj in objects:
        me = obj.data
        users = meshes.get(me)
        if users is None or me.name in found:
            continue
        values = np.full(len(me.polygons), np.nan)
        unmeasured = set()
        failed = False
        try:
            md = MeshData(me)
            for material in _mesh_materials(md, users):
                faces = np.flatnonzero(_face_material_mask(users[0], md, material))
                ts = TextureSet(material, [(md, users, faces)], scene, vis_cache)
                result = uv_marks._results.get(ts.name)
                t = result.get('t') if result else None
                if t is None:
                    unmeasured.add(ts.name)
                island = ts.hi if t is None else ts.lo + t * (ts.hi - ts.lo)
                values[faces] = np.where(ts.zero_area | ts.degenerate, np.nan, island)[ts.face_isl[0]]
        except Exception:  # one odd mesh must not stop the view; the legend counts it
            values[:] = np.nan
            failed = True
        found[me.name] = (values, unmeasured, failed)
    return found


def object_islands(obj, scene, view_layer):
    """The islands of obj's mesh as the packer forms them, one row per island and material: what Pack would use, read
    from TextureSet, without packing. The mesh alone is read, so a set's other objects cost nothing; the values of an
    island do not depend on them. Returns (rows, the mesh's users, stale), or None for a mesh the packer does not take
    (no faces, no active UV map, linked from a library)."""
    users = _meshes(view_layer).get(obj.data)
    if users is None:
        return None
    md = MeshData(obj.data)
    vis_cache = {}
    rows = []
    stale = False
    for material in _mesh_materials(md, users):
        faces = np.flatnonzero(_face_material_mask(users[0], md, material))
        ts = TextureSet(material, [(md, users, faces)], scene, vis_cache)
        stale = stale or bool(ts.stale_meshes)
        no_facing = bool(ts.stale_meshes or ts.no_facing_meshes)
        isl = ts.face_isl[0]
        order, starts = _grouped(isl, ts.n)
        vis_data = vis_cache.get(md.me.name) or {}
        seen = None
        if not vis_data.get('stale', True) and vis_data.get('face_scores') is not None:
            # the share of the island's surface that any view sees, in the area of the visibility analysis
            areas = np.asarray(vis_data['orig_areas'], np.float64)
            shown = np.asarray(vis_data['face_scores']) > 0
            seen = np.bincount(isl, weights=(areas * shown)[faces], minlength=ts.n) / np.maximum(
                np.bincount(isl, weights=areas[faces], minlength=ts.n), 1e-30)
        for k in range(ts.n):
            status = ('no UV area' if ts.zero_area[k] else 'no 3D area' if ts.degenerate[k]
                      else 'line in UV' if ts.collapsed[k] else '')
            rows.append({'material': material, 'faces': faces[order[starts[k]:starts[k + 1]]], 'area': float(ts.a3[k]),
                         'factor': float(ts.vis[k]), 'low': float(ts.lo[k]), 'high': float(ts.hi[k]),
                         'now': float(ts.cur[k]), 'seen': None if seen is None else float(seen[k]), 'status': status,
                         'facing': None if no_facing else float(ts.facing[k]),
                         'override': float(ts.override[k]), 'override_mixed': bool(ts.override_mixed[k]),
                         'raised': float(ts.raised_to[k])})
    return rows, users, stale


def is_kept(material):
    """Keep UVs (decision 116): the texture set is left out of packing and Check All."""
    return bool(material is not None and getattr(material, 'fss_uv_keep_uvs', False))


def set_name(material):
    return material.name if material is not None else '(no material)'


def _save_state(context):
    view_layer = context.view_layer
    return {'active': view_layer.objects.active, 'selected': [o for o in view_layer.objects if o.select_get()],
            'mode': context.mode, 'sync': context.scene.tool_settings.use_uv_select_sync}


def _restore_state(context, state):
    view_layer = context.view_layer
    view_layer.update()
    for o in view_layer.objects:
        if o is not None and o.select_get():
            o.select_set(False)
    for o in state['selected']:
        o.select_set(True)
    view_layer.objects.active = state['active']
    context.scene.tool_settings.use_uv_select_sync = state['sync']
    if state['mode'] == 'EDIT_MESH' and state['active'] is not None:
        bpy.ops.object.mode_set(mode='EDIT')


def _run(material, write, progress=None, vis_cache=None):
    context = bpy.context
    t0 = time.perf_counter()
    result = {'set': set_name(material), 'material': material.name if material is not None else None,
              'size': uv_marks.texture_size(material), 'margin_px': int(uv_marks.margin(material)), 'written': False}
    if is_kept(material):
        result.update(mode='kept', time_s=0.0)
        return result
    state = _save_state(context)
    # In Edit Mode the mesh's own data is not current (Blender keeps an editing copy), as uv_autoseam._in_object_mode
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    ts = None
    try:
        if progress is not None:
            progress('Reading the islands', 0.0)
        parts, conflicts = gather(context.view_layer, material)
        ts = TextureSet(material, parts, context.scene, {} if vis_cache is None else vis_cache) if parts else None
        result.update({'islands': ts.n if ts else 0, 'objects': ts.objects() if ts else [],
                       'linked_material_conflict_faces': conflicts,
                       'shared_differences': shared_differences(context.view_layer, material)})
        if ts is None or ts.zero_area.all():
            result['mode'] = 'empty'
            result['zero_area_islands'] = int(ts.zero_area.sum()) if ts else 0
            return result
        ts.build_layout()
        res, mode, row = pack_set(ts, progress)
        result.update(row)
        result.update({
            'zero_area_islands': int(ts.zero_area.sum()), 'zero_area_objects': ts.objects_of(ts.zero_area),
            'collapsed_islands': int(ts.collapsed.sum()), 'degenerate_islands': int(ts.degenerate.sum()),
            'no_area_objects': ts.no_area_objects, 'uv_zero_islands': int(ts.uv_zero.sum()),
            'uv_zero_objects': ts.objects_by_layout_size(ts.uv_zero), 'stale_visibility_meshes': len(ts.stale_meshes),
            'no_facing_meshes': len(set(ts.no_facing_meshes)),
            'linked_users_range_differs': ts.linked_range_differs, 'quarter': ts.quarter,
            'upright_islands': int(ts.upright.sum()),
            'raised_islands': int((ts.raised & ~ts.off & ~ts.fixed).sum()),
            'raised_objects': ts.objects_of(ts.raised & ~ts.off & ~ts.fixed),
        })
        if write:
            if progress is not None:
                progress('Writing the UVs', PROGRESS_WRITE)
            # kept pinned islands stay where they are, so the layout does not move to another corner (decision 157)
            corner = 'BOTTOM_LEFT' if ts.fixed.any() else uv_marks.pack_corner(context.scene)
            write_back(ts, dict(res, Q=aligned_to_corner(ts, res['Q'], corner, res.get('outside_isl'))))
            result.update(written=True, corner=corner)
    finally:
        _restore_state(context, state)
        result['time_s'] = time.perf_counter() - t0
    return result


def measure(material, progress=None, vis_cache=None):
    """Pack the texture set of `material` and return the result, without writing UVs (decision 115). progress: optional function(stage text, fraction of the set done), called before each Blender pack; vis_cache: {mesh name:
    visibility data} kept over several sets."""
    return _run(material, False, progress, vis_cache)


def pack(material, progress=None, vis_cache=None):
    """Pack the texture set of `material` (every face using it in the view layer, decision 114) and write the UVs.
    Returns the result as measure() does, with 'written' True."""
    return _run(material, True, progress, vis_cache)


# ------------------------------------------------------------------------------------------------------------------
# Results as text
# ------------------------------------------------------------------------------------------------------------------

def result_text(result):
    """The short result of a texture set, as the Packing rows show it."""
    mode = result.get('mode')
    if mode == 'kept':
        return 'kept'
    if mode == 'empty':
        return 'nothing to pack'
    if not result['fits_8192']:
        return f"does not fit even at {MAX_SIZE} (x{result['k']:.2f})"
    need = result['needed_size']
    if mode == 'overflow':
        outside = result.get('outside_islands', 0)
        return f"needs x{result['k']:.2f}: {need} x {need}" + (f", {outside} island(s) outside" if outside else '')
    fill = result['fill_current_pct']
    text = f"fits {fill:.0f} %" if fill >= 9.5 else f"fits {fill:.1f} %"
    if mode == 'scaled':
        text = f"scaled x{result['scale']:.2f}, " + text
    return text + (f', {need} x {need} would do' if need != result['size'] else '')


def _mode_text(result):
    mode = result['mode']
    if mode in ('kept', 'empty'):
        return mode
    if mode == 'overflow':
        return 'overflow' if result['fits_8192'] else f'overflow, does not fit even at {MAX_SIZE}'
    if mode == 'scaled':
        return (f"scaled to fill: x{result['scale']:.3f} the density ratios, target density "
                f"{result['target_reached']:.2f} px/cm")
    return {'underflow': 'underflow (at the top of the ranges)', 'fit': 'fit'}[mode]


def _names(names, limit=8):
    return ', '.join(names[:limit]) + (f' ... {len(names) - limit} more' if len(names) > limit else '')


def _material_text(names):
    return ', '.join(name if name else 'no material' for name in names)


SHARED_LINES = 8  # shared meshes named in a set's block


def _shared_lines(r):
    """The report lines on shared meshes whose users show different materials (shared_differences): the ones left out
    of the set, the ones packed although some users show another material, and the users without a material."""
    lines = []
    diffs = r.get('shared_differences', [])
    for d in diffs[:SHARED_LINES]:
        users = '; '.join(f"{user} {_material_text(shown)}" for user, shown in d['users'][:4])
        users += f" ... {len(d['users']) - 4} more" if len(d['users']) > 4 else ''
        if d['in_set']:
            lines.append(f"  Shared mesh {d['mesh']}: packed with the material of its first user {d['first_user']}; "
                         f"on {d['faces']} face(s) other users show: {users}")
        else:
            lines.append(f"  WARNING shared mesh {d['mesh']} left out, its UVs unchanged: the materials of its first "
                         f"user by name count, and {d['first_user']} shows {_material_text(d['first_shows'])} where "
                         f"{len(d['users'])} other user(s) show this set: {_names([user for user, _ in d['users']], 4)}")
    if len(diffs) > SHARED_LINES:
        lines.append(f"  ... {len(diffs) - SHARED_LINES} more shared mesh(es) whose users show different materials")
    empty = no_material_users(diffs)
    if empty:
        lines.append(f"  WARNING no material on {len(empty)} user(s) of shared meshes, where other users show this "
                     f"set (they export without a material there): {_names(empty)}. Give them the material")
    return lines


def has_area(r):
    """A result packed into a target area smaller than the texture (decision 158)."""
    return tuple(r.get('area', (0.0, 0.0, 1.0, 1.0))) != (0.0, 0.0, 1.0, 1.0)


def area_text(r):
    """The texture, or the target area in pixels: 'x 0 y 512, 1024 x 512 of 2048'."""
    size = r['size']
    if not has_area(r):
        return f'{size} x {size}'
    x, y, w, h = (round(v * size) for v in r['area'])
    return f'x {x} y {y}, {w} x {h} of {size}'


def _set_block(r, selected=None):
    lines = [f"## {r['set']}: {result_text(r)}"]
    if r['mode'] == 'kept':
        lines.append('  Keep UVs: left out, UVs unchanged')
        return lines
    size = r['size']
    if r['mode'] == 'empty':
        lines.append(f"  Size {size} x {size}; {r.get('islands', 0)} island(s), "
                     f"{r.get('zero_area_islands', 0)} without UV area (kept unchanged)")
        return lines + _shared_lines(r)
    need = r['needed_size']
    need_text = f'{need} x {need}' if need else f'more than {MAX_SIZE}'
    gap = r['min_gap_px']
    lines += [
        f"  Mode {_mode_text(r)}; size {size} x {size}, margin {r['margin_px']} px",
        f"  t {r['t']:.3f}, k {r['k']:.3f} (layout {r['extent_px'][0]:.0f} x {r['extent_px'][1]:.0f} px), "
        f"needed {need_text}",
        f"  Fill {r['fill_pct']:.1f} % of {'the needed size' if need else 'the layout'} "
        f"({r['fill_current_pct']:.1f} % of {area_text(r)})",
        f"  Smallest gap {'more than 2 x margin' if gap is None else f'{gap:.2f} px'}; "
        f"margin violations {r['margin_violations']}, overlapping triangle pairs {r['overlap_tri_pairs']}",
        f"  Density outside its range: max {100 * r['density_out_of_range_max']:.2f} % "
        f"({100 * r['density_out_of_range_max_ge100px']:.3f} % for islands of 100 px^2 or more)",
        f"  Islands {r['islands']}; "
        + 'placed by the FSS packer'
        + (f", {r['upright_islands']} upright" if r['upright_islands'] else '')
        + (f", {r['straightened_islands']} free ones straightened" if r.get('straightened_islands') else '')
        + (f", {r['fallbacks']} layout(s) the raster could not hold, left on shelves" if r.get('fallbacks') else '')
        + (', quarter turns only' if r['quarter'] else ''),
    ]
    if r.get('aligned_islands'):
        lines.append(f"  UV Align: {r['aligned_islands']} island(s) turned by {r['align_edges']} marked edge(s); "
                     + (f"{r['align_off_edges']} edge(s) more than {uv_align.MAX_OFF_DEG} degrees off their axis "
                        f"(up to {r['align_off_max_deg']:.2f}): {_names(r['align_off_objects'])}"
                        if r['align_off_edges'] else f"every one within {uv_align.MAX_OFF_DEG} degrees of its axis"))
    if r.get('priority'):
        lines.append(f"  Object priority {r['priority']:.2f}: the islands of {r['priority_groups']} object(s) packed "
                     f"together ({100 * r['priority']:.0f} % of each object's island area, its largest islands)")
    if has_area(r):
        lines.append(f"  Target area {area_text(r)}; k and the needed size against it"
                     + (f"; islands that do not fit start at u {r['overflow_at'][0]:.3f}, v {r['overflow_at'][1]:.3f}"
                        if r.get('overflow_at') else ''))
    if r.get('pinned_aside'):
        lines.append(f"  {r['pinned_aside']} kept pinned island(s) left as they are, not in the layout"
                     + (': the target area is packed as if empty' if has_area(r) else ': outside the texture'))
    if r.get('pinned_islands'):
        if r.get('kept_pinned'):
            lines.append(f"  Pinned islands kept as they are: {r['pinned_islands']}; the others packed around them"
                         + (f"; {r['pinned_conflicts']} pinned pair(s) closer than the margin or overlapping, as pinned"
                            if r.get('pinned_conflicts') else ''))
        else:
            lines.append(f"  {r['pinned_islands']} pinned island(s) packed like the others (Keep Pinned Islands is off)")
    if r.get('repaired'):
        lines.append(f"  Islands outside the texture moved into its free space: {r['placed_islands']}"
                     + (f"; {r['outside_islands']} fit nowhere and lie "
                        f"{'at the overflow position' if r.get('overflow_at') else 'beyond the right edge'} "
                        f"({r['outside_area_pct']:.1f} % of the {'target area' if has_area(r) else 'texture'}'s area)"
                        if r['outside_islands'] else ''))
    if r.get('raised_islands'):
        lines.append(f"  Raised above their visibility so that the thinnest face is {MIN_FACE_TEXELS:g} px thick (at most "
                     f"to x1.00): {r['raised_islands']} island(s) of {_names(r['raised_objects'])}")
    if r.get('texel_faces_before'):
        lines.append(f"  Faces without a texel centre: {r['texel_faces_before']} of {r['texel_faces']} as placed, "
                     f"{r['texel_faces_after']} after {r['texel_shifted']} island(s) moved by less than a texel"
                     + (f"; {r['texel_kept_for_margin']} left in place for the margin" if r.get('texel_kept_for_margin')
                        else ''))
    if r.get('corner', 'BOTTOM_LEFT') != 'BOTTOM_LEFT':
        lines.append(f"  Layout moved to the corner {uv_marks.corner_label(r['corner'])}")
    if r['zero_area_islands']:
        lines.append(f"  Kept unchanged: {r['zero_area_islands']} island(s) without UV area (lines or points) in "
                     f"{_names(r['zero_area_objects'])}")
    if r['collapsed_islands'] or r['degenerate_islands']:
        lines.append(f"  Not checked for density: {r['collapsed_islands']} collapsed island(s) (a sliver in UV), "
                     f"{r['degenerate_islands']} without 3D area")
    if r['no_area_objects']:
        lines.append(f"  WARNING faces without area in {len(r['no_area_objects'])} object(s): "
                     f"{_names(r['no_area_objects'])}. They can push islands far out; fix the geometry "
                     "(FSS Tools > Checks > Find Faces Without Area)")
    if r['uv_zero_islands']:
        lines.append(f"  WARNING triangles without UV area in {r['uv_zero_islands']} island(s) of "
                     f"{len(r['uv_zero_objects'])} object(s), largest in the layout first: "
                     f"{_names(r['uv_zero_objects'])}. They push islands out "
                     "of the layout (k and the needed size grow); re-unwrap those parts, for example with Accept + "
                     "Unwrap (FSS Tools > Checks > Find Faces Without UV Area selects them)")
    if r['stale_visibility_meshes']:
        lines.append(f"  Visibility x1.00 for {r['stale_visibility_meshes']} mesh(es) without current visibility data")
    if r.get('no_facing_meshes'):
        lines.append(f"  Facing not applied to {r['no_facing_meshes']} mesh(es): run Update Visibility once to add it")
    if selected is not None:
        extra = [name for name in r['objects'] if name not in selected]
        if extra:
            lines.append(f"  Included, not selected: {len(extra)} object(s): {_names(extra)}")
    lines += _shared_lines(r)
    packs = f"{r['packs']} pack{'' if r['packs'] == 1 else 's'}"
    lines.append(f"  Time {r['time_s']:.1f} s ({packs}){'' if r['written'] else ', nothing written'}")
    return lines


def write_report(results, kind, seconds, selected=None, cancelled=False):
    """Write the text 'FSS Packing Report': a summary, then one block per texture set (kind: 'Pack' or 'Check All';
    selected: the object names selected at Pack, to list the objects included that were not)."""
    txt = bpy.data.texts.get(REPORT_TEXT_NAME) or bpy.data.texts.new(REPORT_TEXT_NAME)
    txt.clear()
    scene = bpy.context.scene
    low, high = uv_marks.scene_freedom(scene)
    counts = {}
    for r in results:
        key = 'overflow beyond 8192' if r['mode'] == 'overflow' and not r['fits_8192'] else r['mode']
        counts[key] = counts.get(key, 0) + 1
    lines = [f"# FSS Packing Report - {time.strftime('%Y-%m-%d %H:%M:%S')}",
             f"# {kind}: {len(results)} texture set(s) in {seconds:.1f} s"
             + (', cancelled' if cancelled else '') + ('' if kind == 'Pack' else ', no UVs written'),
             f"# Target density {uv_marks.target_density(scene):.2f} px/cm, density freedom x{low:.2f} - x{high:.2f}",
             '# ' + ', '.join(f'{n} {mode}' for mode, n in sorted(counts.items())), '']
    for r in results:
        lines += _set_block(r, selected) + ['']
    txt.write('\n'.join(lines))
    return txt
