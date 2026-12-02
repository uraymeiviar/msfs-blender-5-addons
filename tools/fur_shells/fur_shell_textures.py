"""Fur shell textures: generate strands on the cushion's surface and slice them into the 10 shell tiles: albedo (grey,
for the material's colour to multiply) with alpha, COMP (occlusion, roughness, metallic), normal (DirectX, as MSFS
expects) and anisotropic direction (direction RG, roughness across B). Fur shells journal.

python tools/fur_shells/fur_shell_textures.py --layout <dir with layout.json and uv_layers.npz> --out <dir> [options]

How:
- Strands live in the layer-0 UV space, in millimetres (`mm_per_uv` of the islands). Each strand has a root, a
  length (a share of the pile), a lean direction (world down on the mesh's face under its root, carried into the UVs,
  toward forward on faces near horizontal, plus a smooth random field), a lean amount,
  a pull toward its clump centre and a slight curl; it tapers toward the tip.
- Layer L covers the slab between its neighbours' mid-heights; a strand crossing that slab is drawn as the segment
  between its positions at the slab's bottom and top (a round-capped line of its radius there), supersampled.
- Each pixel then takes the values of the strand drawn last (longer strands drawn over shorter ones): grey from root
  to tip, occlusion by height, a normal facing out and leaning across the strand toward its edges (`--normal-tilt`,
  a round tuft; the strand's direction is the anisotropic texture's job), the strand's direction. Downsampled with the
  coverage as weight; gaps are filled from the neighbours so mipmaps do not pull in other values.
- Outer layers are larger than layer 0 over convex parts (up to 3 times at the cushion's rounded edges): each
  strand is drawn thinner and its lean shorter by that layer's stretch around its root, so it keeps its real width.
- Every layer tile is filled through the mesh's own triangles: a pixel of layer L's tile looks up its point in the
  layer-0 UV space, so strands stay aligned across layers whatever each layer's UV placement.
- Every layer, the inner one too, is transparent between strands: the cushion's own fur texture shows there.
"""
import argparse
import json
import math
import time
from pathlib import Path

import cv2
import numpy as np
from scipy import ndimage

LAYERS = 10


def parse():
    p = argparse.ArgumentParser()
    p.add_argument('--layout', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--seed', type=int, default=7)
    p.add_argument('--density', type=float, default=0.45, help='strands per mm2')
    p.add_argument('--radius', type=float, default=1.2, help='mm, strand radius at the root')
    p.add_argument('--taper', type=float, default=0.65, help='share of the radius lost at the tip')
    p.add_argument('--length-mean', type=float, default=0.78, help='strand length as a share of the pile')
    p.add_argument('--length-std', type=float, default=0.15)
    p.add_argument('--lean-min', type=float, default=0.6, help='tip displacement as a share of the strand length')
    p.add_argument('--lean-max', type=float, default=1.1)
    p.add_argument('--direction-std', type=float, default=35.0, help='degrees of random direction around the mean')
    p.add_argument('--direction-scale', type=float, default=30.0, help='mm over which the direction stays similar')
    p.add_argument('--direction-smooth', type=float, default=8.0,
                   help='mm over which the gravity direction map is smoothed between faces')
    p.add_argument('--island-direction', action='store_true',
                   help='one direction per UV island (its mean) instead of gravity per face')
    p.add_argument('--ao-points', help='write the layer-0 point under each pixel of a coarse strand frame to this .npz '
                   'for fur_shell_ao.py, then stop')
    p.add_argument('--ao', help='.npz of fur_shell_ao.py: occlusion of the cushions under the fur, multiplied into COMP R')
    p.add_argument('--ao-combine', choices=('max', 'average'), default='max',
                   help='the shared mesh: the lighter of both seats (no shadow that one seat does not have) or the mean')
    p.add_argument('--ao-px-per-mm', type=float, default=1.0, help='resolution of the --ao-points frame')
    p.add_argument('--ao-tip', type=float, default=0.5, help='share of the cushion occlusion left at the outermost layer')
    p.add_argument('--min-empty', type=float, default=0.15,
                   help='share of each layer left at alpha 0 at least: the faintest strand edges are cut until it is')
    p.add_argument('--clump-size', type=float, default=14.0, help='mm between clump centres')
    p.add_argument('--clump-pull', type=float, default=0.3, help='how far tips move toward the clump centre')
    p.add_argument('--curl', type=float, default=1.0, help='mm of sideways wave')
    p.add_argument('--grey-root', type=float, default=0.62)
    p.add_argument('--grey-tip', type=float, default=0.78)
    p.add_argument('--grey-jitter', type=float, default=0.03, help='per strand')
    p.add_argument('--grey-patches', type=float, default=0.02, help='slow variation over the surface')
    p.add_argument('--occlusion-deep', type=float, default=0.35, help='occlusion at the cushion')
    p.add_argument('--roughness-root', type=float, default=0.55)
    p.add_argument('--roughness-tip', type=float, default=0.45)
    p.add_argument('--roughness-across', type=float, default=0.84, help='anisotropic texture blue')
    p.add_argument('--normal-tilt', type=float, default=25.0,
                   help='degrees the normal leans across a strand at its edge (0 at its centre)')
    p.add_argument('--px-per-mm', type=float, default=2.4, help='strand frame resolution (the large tiles need 2.2)')
    p.add_argument('--supersample', type=int, default=3)
    p.add_argument('--no-stretch', action='store_true', help='ignore how much larger each layer is than layer 0')
    p.add_argument('--size', type=int, default=4096)
    return p.parse_args()


def smooth_field(shape, scale_px, rng):
    """Gaussian random field, unit standard deviation, correlated over about `scale_px`."""
    f = ndimage.gaussian_filter(rng.standard_normal(shape), scale_px / 2.0, mode='wrap')
    return f / (f.std() or 1)


class Strands:
    def __init__(self, a, frame_mm, islands_mm, direction, pile, rng):
        """`direction`: (map, px per mm), the strand direction map of `direction_map`; None: each island's mean."""
        area = sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1, _ in islands_mm)
        roots, angles0 = [], []
        for x0, y0, x1, y1, ang in islands_mm:
            n = int((x1 - x0) * (y1 - y0) * a.density)
            # jittered grid: even coverage without clusters
            g = int(math.ceil(math.sqrt(n)))
            gx, gy = np.meshgrid((np.arange(g) + 0.5) / g, (np.arange(g) + 0.5) / g)
            pts = np.c_[gx.ravel(), gy.ravel()] + (rng.random((g * g, 2)) - 0.5) / g
            pts = pts[rng.permutation(len(pts))[:n]]
            roots.append(np.c_[x0 + pts[:, 0] * (x1 - x0), y0 + pts[:, 1] * (y1 - y0)])
            angles0.append(np.full(n, ang))
        self.root = np.concatenate(roots)
        n = len(self.root)
        self.n = n
        print(f'strands {n} over {area / 1e6:.3f} m2')
        # direction field
        w, h = frame_mm
        cell = 2.0  # mm per field cell
        field = smooth_field((int(h / cell) + 2, int(w / cell) + 2), a.direction_scale / cell, rng)
        ij = (self.root / cell).astype(int)
        dev = field[ij[:, 1], ij[:, 0]] * math.radians(a.direction_std)
        if direction is not None:
            dmap, dppm = direction
            dh, dw = dmap.shape[:2]
            px = np.clip((np.c_[self.root[:, 0], dh / dppm - self.root[:, 1]] * dppm).astype(int), 0, [dw - 1, dh - 1])
            d = dmap[px[:, 1], px[:, 0]]
            base = np.arctan2(d[:, 1], d[:, 0])
        else:
            base = np.concatenate(angles0)
        ang = base + dev
        self.dir = np.c_[np.cos(ang), np.sin(ang)]
        self.perp = np.c_[-self.dir[:, 1], self.dir[:, 0]]
        # clumps: jittered grid of centres; each strand pulls toward its nearest
        cg = a.clump_size
        cx = np.arange(0, w + cg, cg)
        cy = np.arange(0, h + cg, cg)
        centres = np.array([(x, y) for y in cy for x in cx]) + (rng.random((len(cx) * len(cy), 2)) - 0.5) * cg * 0.8
        from scipy.spatial import cKDTree
        _, ci = cKDTree(centres).query(self.root)
        self.pull = (centres[ci] - self.root) * a.clump_pull
        clump_len = rng.standard_normal(len(centres)) * 0.08
        clump_grey = rng.standard_normal(len(centres)) * 0.5
        self.length = np.clip(rng.normal(a.length_mean, a.length_std, n) + clump_len[ci], 0.3, 1.0) * pile
        self.lean = rng.uniform(a.lean_min, a.lean_max, n) * self.length
        self.curl_phase = rng.uniform(0, 2 * math.pi, n)
        self.curl_wave = rng.uniform(8, 16, n)  # mm of height per wave
        patches = smooth_field((int(h / cell) + 2, int(w / cell) + 2), 60 / cell, rng)
        self.grey_offset = (rng.standard_normal(n) * a.grey_jitter + patches[ij[:, 1], ij[:, 0]] * a.grey_patches
                            + clump_grey[ci] * a.grey_patches)
        self.a = a

    def at(self, z):
        """Positions (mm) of all strands at height z (mm, per strand array or scalar), and their horizontal slope."""
        t = np.clip(z / self.length, 0, 1)
        off = (self.dir * (self.lean * t ** 1.6)[:, None] + self.pull * (t ** 2)[:, None]
               + self.perp * (self.a.curl * t * np.sin(2 * math.pi * z / self.curl_wave + self.curl_phase))[:, None])
        return self.root + off

    def radius(self, z):
        return self.a.radius * (1 - self.a.taper * np.clip(z / self.length, 0, 1))


def render_layer(strands, z_lo, z_mid, z_hi, frame_px, ppm, ss, a, pile, first, stretch=None):
    """Slab of one layer in the strand frame: alpha and premultiplied grey, occlusion, roughness, normal (x, y, z,
    +U +V up) and direction (x, y)."""
    h_px, w_px = frame_px
    H, W = h_px * ss, w_px * ss  # exact multiples, so bands map to whole rows
    sel = np.nonzero(strands.length > z_lo)[0]
    sel = sel[np.argsort(strands.length[sel])]  # longer strands drawn last, on top
    zb = np.full(len(sel), z_lo)
    zt = np.minimum(strands.length[sel], z_hi)
    p0 = strands.at(np.full(strands.n, z_lo))[sel]
    p1 = strands.at(np.where(strands.length > z_hi, z_hi, strands.length))[sel]
    r = strands.radius(np.full(strands.n, z_mid))[sel]
    if stretch is not None:
        # this layer's surface is `st` times larger than layer 0's around the root (convex: > 1): a strand keeps its
        # real width and lean, so in layer 0's frame both shrink by `st`
        root = strands.root[sel]
        ij = np.clip((np.c_[root[:, 0], h_px / ppm - root[:, 1]] * ppm).astype(int), 0, [w_px - 1, h_px - 1])
        st = stretch[ij[:, 1], ij[:, 0]]
        p0 = root + (p0 - root) / st[:, None]
        p1 = root + (p1 - root) / st[:, None]
        r = r / st
    scale = ppm * ss
    h_mm = h_px / ppm
    # image coordinates: x = X, y = H - Y (V up in UV, rows down in the image)
    q0 = np.c_[p0[:, 0] * scale, (h_mm - p0[:, 1]) * scale]
    q1 = np.c_[p1[:, 0] * scale, (h_mm - p1[:, 1]) * scale]
    ids = np.full((H, W), -1, np.float32)
    shift = 3
    f = 1 << shift
    a0 = np.round(q0 * f).astype(np.int64)
    a1 = np.round(q1 * f).astype(np.int64)
    th = np.maximum(1, np.round(2 * r * scale)).astype(int)
    for k in range(len(sel)):
        cv2.line(ids, (int(a0[k, 0]), int(a0[k, 1])), (int(a1[k, 0]), int(a1[k, 1])), float(k), int(th[k]),
                 cv2.LINE_8, shift)
    # per-strand values
    dz = np.maximum(zt - zb, 1e-3)
    horiz = (p1 - p0) / dz[:, None]
    hlen = np.linalg.norm(horiz, axis=1)
    hdir = np.where(hlen[:, None] > 1e-4, horiz / np.maximum(hlen, 1e-9)[:, None], strands.dir[sel])
    across_h = np.c_[-hdir[:, 1], hdir[:, 0]]  # in the surface, across the strand (+U, +V)
    tilt = math.tan(math.radians(a.normal_tilt))
    frac = np.clip(z_mid / strands.length[sel], 0, 1)
    grey_s = (a.grey_root + (a.grey_tip - a.grey_root) * frac + strands.grey_offset[sel]).astype(np.float32)
    rough_s = (a.roughness_root + (a.roughness_tip - a.roughness_root) * frac).astype(np.float32)
    occ_v = a.occlusion_deep + (1 - a.occlusion_deep) * (z_mid / pile) ** 0.6
    seg = q1 - q0
    seg_len2 = (seg ** 2).sum(1)
    seg_dir = np.where(seg_len2[:, None] > 1e-6, seg / np.sqrt(np.maximum(seg_len2, 1e-9))[:, None],
                       np.c_[strands.dir[sel][:, 0], -strands.dir[sel][:, 1]])
    names = ('grey', 'occ', 'rough', 'nx', 'ny', 'nz', 'dx', 'dy')
    small = {n: np.zeros((h_px, w_px), np.float32) for n in names}
    cover_small = np.zeros((h_px, w_px), np.float32)
    band = ss * 64  # rows of the supersampled image per band (a multiple of ss)
    for r0 in range(0, H, band):
        r1 = min(H, r0 + band)
        blk = ids[r0:r1]
        yy, xx = np.nonzero(blk >= 0)
        k = blk[yy, xx].astype(np.int64)
        pxx = (xx + 0.5).astype(np.float32)
        pyy = (yy + r0 + 0.5).astype(np.float32)
        t = np.clip(((pxx - q0[k, 0]) * seg[k, 0] + (pyy - q0[k, 1]) * seg[k, 1]) / np.maximum(seg_len2[k], 1e-9), 0, 1)
        dxp = pxx - (q0[k, 0] + seg[k, 0] * t)
        dyp = pyy - (q0[k, 1] + seg[k, 1] * t)
        across = dxp * -seg_dir[k, 1] + dyp * seg_dir[k, 0]
        sv = np.clip(across / (r[k] * scale), -1, 1).astype(np.float32)
        # outward, leaning across the strand toward its edges (a round tuft); `across` is measured in image rows
        # (down = -V), so its sign is flipped into V for the lean
        lean = -sv * tilt
        nx, ny = across_h[k, 0] * lean, across_h[k, 1] * lean
        nl = np.sqrt(nx * nx + ny * ny + 1)
        vals = {'grey': grey_s[k], 'occ': np.full(len(k), occ_v, np.float32), 'rough': rough_s[k],
                'nx': nx / nl, 'ny': ny / nl, 'nz': 1 / nl, 'dx': hdir[k, 0], 'dy': hdir[k, 1]}
        hb = (r1 - r0) // ss
        rs = r0 // ss
        cov = (blk >= 0).astype(np.float32)
        cover_small[rs:rs + hb] = cv2.resize(cov, (w_px, hb), interpolation=cv2.INTER_AREA)
        img = np.zeros((r1 - r0, W), np.float32)
        for name in names:
            img[:] = 0
            img[yy, xx] = vals[name]
            small[name][rs:rs + hb] = cv2.resize(img, (w_px, hb), interpolation=cv2.INTER_AREA)
    out = {'alpha': cover_small}
    out.update(small)  # premultiplied by coverage
    return out, len(sel)


def fill_gaps(layer, deep):
    """Un-premultiply where there is coverage; fill the rest from the neighbours (normalized blur, growing)."""
    alpha = layer['alpha']
    res = {'alpha': alpha}
    w = alpha.copy()
    for name in ('grey', 'occ', 'rough', 'nx', 'ny', 'nz', 'dx', 'dy'):
        num = layer[name]
        val = np.where(w > 1e-4, num / np.maximum(w, 1e-4), 0)
        filled = val.copy()
        have = w > 0.02
        for sigma in (2, 6, 18, 54):
            if have.all():
                break
            nb = cv2.GaussianBlur(num, (0, 0), sigma)
            wb = cv2.GaussianBlur(w, (0, 0), sigma)
            ok = (~have) & (wb > 1e-3)
            filled[ok] = nb[ok] / wb[ok]
            have = have | ok
        if name in deep:  # layer 0's gaps show the deep pile
            filled = filled * alpha + deep[name] * (1 - alpha)
        res[name] = filled
    return res


def rasterize_remap(uv_l, uv_0, tris, rect_px, size, frame_info):
    """For each pixel of a layer tile (rect in pixels of the full texture): its strand-frame pixel coordinates, by
    barycentric interpolation of the layer-0 UVs over the mesh triangles; pixels outside every triangle take the
    nearest inside value."""
    x0, y0, w, h = rect_px
    fu0, fv1, mpu, ppm = frame_info
    map_x = np.full((h, w), np.nan, np.float32)
    map_y = np.full((h, w), np.nan, np.float32)
    P = np.c_[uv_l[:, 0] * size - x0, (1 - uv_l[:, 1]) * size - y0]
    F = np.c_[(uv_0[:, 0] - fu0) * mpu * ppm, (fv1 - uv_0[:, 1]) * mpu * ppm]
    for t in tris:
        a, b, c = P[t]
        lo = np.floor(np.minimum(np.minimum(a, b), c)).astype(int)
        hi = np.ceil(np.maximum(np.maximum(a, b), c)).astype(int)
        lo = np.maximum(lo, 0)
        hi = np.minimum(hi, [w - 1, h - 1])
        if (hi < lo).any():
            continue
        xs, ys = np.meshgrid(np.arange(lo[0], hi[0] + 1) + 0.5, np.arange(lo[1], hi[1] + 1) + 0.5)
        v0, v1 = b - a, c - a
        den = v0[0] * v1[1] - v1[0] * v0[1]
        if abs(den) < 1e-12:
            continue
        px, py = xs - a[0], ys - a[1]
        l1 = (px * v1[1] - v1[0] * py) / den
        l2 = (v0[0] * py - px * v0[1]) / den
        l0 = 1 - l1 - l2
        inside = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
        if not inside.any():
            continue
        fa, fb, fc = F[t]
        mx = l0 * fa[0] + l1 * fb[0] + l2 * fc[0]
        my = l0 * fa[1] + l1 * fb[1] + l2 * fc[1]
        iy, ix = (ys[inside] - 0.5).astype(int), (xs[inside] - 0.5).astype(int)
        map_x[iy, ix] = mx[inside]
        map_y[iy, ix] = my[inside]
    covered = ~np.isnan(map_x)
    _, (iy, ix) = ndimage.distance_transform_edt(~covered, return_indices=True)
    return map_x[iy, ix], map_y[iy, ix], covered


def stretch_map(uv0, pos_l, pos_0, loop_vert, tris, frame_info, frame_px):
    """Linear stretch of a layer against layer 0 per triangle (square root of the area ratio), drawn into the strand
    frame through the layer-0 UVs; outside the triangles the nearest value."""
    fu0, fv1, mpu, ppm = frame_info
    h, w = frame_px
    img = np.full((h, w), np.nan, np.float32)
    F = np.c_[(uv0[:, 0] - fu0) * mpu * ppm, (fv1 - uv0[:, 1]) * mpu * ppm]
    v = loop_vert[tris]
    def area(pos):
        a, b, c = pos[v[:, 0]], pos[v[:, 1]], pos[v[:, 2]]
        return np.linalg.norm(np.cross(b - a, c - a), axis=1)
    st = np.sqrt(area(pos_l) / np.maximum(area(pos_0), 1e-12)).astype(np.float32)
    for t, val in zip(tris, st):
        pts = np.round(F[t] * 4).astype(np.int32)
        cv2.fillConvexPoly(img, pts, float(val), cv2.LINE_8, 2)
    have = ~np.isnan(img)
    _, (iy, ix) = ndimage.distance_transform_edt(~have, return_indices=True)
    return img[iy, ix]


def direction_map(uv0, pos_0, loop_vert, tris, down, forward, frame_info, frame_px, smooth_mm):
    """Strand direction per pixel of the strand frame, as a unit (U, V) vector: world down projected onto each layer-0
    triangle and carried into its UVs; on faces near horizontal, where down has no direction in the surface, it turns
    toward forward. Drawn through the layer-0 UVs, filled outside the triangles from the nearest, smoothed so it does
    not jump between faces."""
    fu0, fv1, mpu, ppm = frame_info
    h, w = frame_px
    v = loop_vert[tris]
    p0, p1, p2 = pos_0[v[:, 0]], pos_0[v[:, 1]], pos_0[v[:, 2]]
    t0, t1, t2 = uv0[tris[:, 0]], uv0[tris[:, 1]], uv0[tris[:, 2]]
    e1, e2 = p1 - p0, p2 - p0
    d1, d2 = t1 - t0, t2 - t0
    n = np.cross(e1, e2)
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    down, forward = np.asarray(down), np.asarray(forward)
    g = down - n * (n @ down)[:, None]
    f = forward - n * (n @ forward)[:, None]
    s = np.linalg.norm(g, axis=1)  # sine of the face's tilt from horizontal
    target = g + f * (0.7 * np.clip(1 - s / 0.5, 0, 1))[:, None]
    # 3D direction -> UV: solve target = a * dP/du + b * dP/dv in the triangle's plane through the UV Jacobian
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    ok = np.abs(det) > 1e-14
    det = np.where(ok, det, 1)
    dpdu = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / det[:, None]
    dpdv = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) / det[:, None]
    J = np.stack([dpdu, dpdv], axis=2)  # (n, 3, 2)
    JtJ = np.einsum('nki,nkj->nij', J, J)
    Jt_t = np.einsum('nki,nk->ni', J, target)
    uvdir = np.linalg.solve(JtJ + np.eye(2) * 1e-12, Jt_t[..., None])[..., 0]
    uvdir /= np.maximum(np.linalg.norm(uvdir, axis=1), 1e-12)[:, None]
    F = np.c_[(uv0[:, 0] - fu0) * mpu * ppm, (fv1 - uv0[:, 1]) * mpu * ppm]
    img = np.full((h, w, 2), np.nan, np.float32)
    for t, d, good in zip(tris, uvdir, ok):
        if good:
            cv2.fillConvexPoly(img, np.round(F[t] * 4).astype(np.int32), (float(d[0]), float(d[1])), cv2.LINE_8, 2)
    have = ~np.isnan(img[..., 0])
    _, (iy, ix) = ndimage.distance_transform_edt(~have, return_indices=True)
    img = img[iy, ix]
    sigma = smooth_mm * ppm
    img = np.dstack([ndimage.gaussian_filter(img[..., i], sigma) for i in range(2)])
    img /= np.maximum(np.linalg.norm(img, axis=2), 1e-6)[..., None]
    return img


def frame_points(uv0, pos_0, loop_vert, tris, frame_info, frame_px):
    """The layer-0 point (mesh space) under each pixel of a strand frame, and which pixels lie on the fur."""
    fu0, fv1, mpu, ppm = frame_info
    h, w = frame_px
    F = np.c_[(uv0[:, 0] - fu0) * mpu * ppm, (fv1 - uv0[:, 1]) * mpu * ppm]
    idx = np.full((h, w), -1, np.float32)
    for i, t in enumerate(tris):
        cv2.fillConvexPoly(idx, np.round(F[t] * 4).astype(np.int32), float(i), cv2.LINE_8, 2)
    on = idx >= 0
    _, (iy, ix) = ndimage.distance_transform_edt(~on, return_indices=True)
    tri = idx[iy, ix].astype(int)  # pixels off the fur take their nearest triangle (barycentrics extrapolate)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    a, b, c = (F[tris[tri, k]] for k in range(3))
    v0, v1 = b - a, c - a
    v2 = np.dstack([xx, yy]) - a
    den = v0[..., 0] * v1[..., 1] - v1[..., 0] * v0[..., 1]
    den = np.where(np.abs(den) < 1e-12, 1e-12, den)
    l1 = (v2[..., 0] * v1[..., 1] - v1[..., 0] * v2[..., 1]) / den
    l2 = (v0[..., 0] * v2[..., 1] - v2[..., 0] * v0[..., 1]) / den
    l0 = 1 - l1 - l2
    P = pos_0[loop_vert[tris[tri]]]  # (h, w, 3 corners, xyz)
    pts = l0[..., None] * P[..., 0, :] + l1[..., None] * P[..., 1, :] + l2[..., None] * P[..., 2, :]
    return pts, on


def main():
    a = parse()
    rng = np.random.default_rng(a.seed)
    src = Path(a.layout)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    layout = json.loads((src / 'layout.json').read_text())
    data = np.load(src / 'uv_layers.npz')
    uv, tris = data['uv'], data['tris']
    loop_vert = data['loop_vert'] if 'loop_vert' in data.files else None
    pos = data['pos'] if 'pos' in data.files else None
    pile = layout['pile_mm']
    heights = layout['layer_heights_mm']
    global LAYERS
    LAYERS = len(layout['tiles'])
    size = a.size
    mpu = float(np.mean([i['mm_per_uv'] for i in layout['islands']]))
    boxes = [i['uv_box_tile0'] for i in layout['islands']]
    margin = 12 / mpu
    fu0 = min(b[0] for b in boxes) - margin
    fv0 = min(b[1] for b in boxes) - margin
    fu1 = max(b[2] for b in boxes) + margin
    fv1 = max(b[3] for b in boxes) + margin
    frame_mm = ((fu1 - fu0) * mpu, (fv1 - fv0) * mpu)
    ppm = a.px_per_mm
    frame_px = (int(round(frame_mm[1] * ppm)), int(round(frame_mm[0] * ppm)))
    islands_mm = []
    for b, info in zip(boxes, layout['islands']):
        lu, lv = info['lean_uv']
        islands_mm.append(((b[0] - fu0) * mpu, (b[1] - fv0) * mpu, (b[2] - fu0) * mpu, (b[3] - fv0) * mpu,
                           math.atan2(lv, lu)))
    print('frame mm', [round(x) for x in frame_mm], 'px', frame_px, 'mm per uv', round(mpu))
    if a.ao_points:
        ao_px = (int(round(frame_mm[1] * a.ao_px_per_mm)), int(round(frame_mm[0] * a.ao_px_per_mm)))
        pts, on = frame_points(uv[0], pos[0], loop_vert, tris, (fu0, fv1, mpu, a.ao_px_per_mm), ao_px)
        np.savez(a.ao_points, points=pts.astype(np.float64), on=on)
        print('ao points', ao_px, 'on the fur', int(on.sum()))
        return
    ao_frame = None
    if a.ao:
        d = np.load(a.ao)
        if a.ao_combine == 'max':  # the shared mesh: shadowed only where both seats are
            ao = np.maximum(d['ao_pilot'], d['ao_copilot'])
        else:
            ao = (d['ao_pilot'] + d['ao_copilot']) / 2
        ao_frame = cv2.resize(ao.astype(np.float32), (frame_px[1], frame_px[0]), interpolation=cv2.INTER_LINEAR)
        print('cushion occlusion under the fur: median', round(float(np.median(ao[d['on']])), 3),
              'p5', round(float(np.percentile(ao[d['on']], 5)), 3))
    direction = None
    if pos is not None and 'down_mesh' in layout and not a.island_direction:
        direction = (direction_map(uv[0], pos[0], loop_vert, tris, layout['down_mesh'], layout['forward_mesh'],
                                   (fu0, fv1, mpu, ppm), frame_px, a.direction_smooth), ppm)
    strands = Strands(a, frame_mm, islands_mm, direction, pile, rng)

    albd = np.zeros((size, size, 4), np.float32)
    comp = np.zeros((size, size, 3), np.float32)
    norm = np.zeros((size, size, 3), np.float32)
    aniso = np.zeros((size, size, 3), np.float32)
    report = {'strands': int(strands.n), 'layers': []}
    for L in range(LAYERS):
        t0 = time.time()
        z_mid = heights[L]
        z_lo = 0.0 if L == 0 else (heights[L - 1] + heights[L]) / 2
        z_hi = pile if L == LAYERS - 1 else (heights[L] + heights[L + 1]) / 2
        stretch = None
        if pos is not None and not a.no_stretch:
            stretch = stretch_map(uv[0], pos[L], pos[0], loop_vert, tris, (fu0, fv1, mpu, ppm), frame_px)
        layer, n_active = render_layer(strands, z_lo, z_mid, z_hi, frame_px, ppm, a.supersample, a, pile, L == 0,
                                       stretch)
        coverage = float(layer['alpha'].mean())
        lay = fill_gaps(layer, {})
        if ao_frame is not None:  # the cushion's occlusion, fading toward the outermost layer
            share = 1 - (1 - a.ao_tip) * z_mid / pile
            lay['occ'] = lay['occ'] * (1 - share * (1 - ao_frame))
        # tile rect in pixels
        lo, hi = uv[L].min(0), uv[L].max(0)
        tu, tv, ts = layout['tiles'][L]
        x0, y0 = int(round(tu * size)), int(round((1 - tv - ts) * size))
        w, h = int(round((tu + ts) * size)) - x0, int(round((1 - tv) * size)) - y0
        extent0 = uv[0].max(0) - uv[0].min(0)
        tile_ppm = float(((hi - lo) / extent0).mean()) * size / mpu  # the layer's UV scale against layer 0
        src_scale = tile_ppm / ppm
        stack = np.dstack([lay[c] for c in ('alpha', 'grey', 'occ', 'rough', 'nx', 'ny', 'nz', 'dx', 'dy')])
        if src_scale < 0.75:  # small tiles: sample a frame reduced to their resolution
            small = (int(frame_px[1] * src_scale * 1.2), int(frame_px[0] * src_scale * 1.2))
            stack = np.dstack([cv2.resize(stack[..., i], small, interpolation=cv2.INTER_AREA)
                               for i in range(stack.shape[2])])
            f_ppm = ppm * small[0] / frame_px[1]
        else:
            f_ppm = ppm
        map_x, map_y, covered = rasterize_remap(uv[L], uv[0], tris, (x0, y0, w, h), size, (fu0, fv1, mpu, f_ppm))
        tile = np.dstack([cv2.remap(stack[..., i], map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
                          for i in range(stack.shape[2])])
        al, grey, occ, rough, nx, ny, nz, dx, dy = [tile[..., i] for i in range(9)]
        cut = 0.0
        if a.min_empty > 0 and (al[covered] < 0.01).mean() < a.min_empty:
            # the faintest alpha in the islands drops to 0, the rest stretches back to 0 to 1
            cut = float(np.quantile(al[covered], a.min_empty))
            al = np.clip((al - cut) / max(1 - cut, 1e-3), 0, 1)
        n = np.dstack([nx, ny, nz])
        n /= np.maximum(np.linalg.norm(n, axis=2), 1e-6)[..., None]
        d = np.dstack([dx, dy])
        d /= np.maximum(np.linalg.norm(d, axis=2), 1e-6)[..., None]
        sl = (slice(y0, y0 + h), slice(x0, x0 + w))
        albd[sl] = np.dstack([grey, grey, grey, al])
        comp[sl] = np.dstack([occ, rough, np.zeros_like(occ)])
        norm[sl] = np.dstack([n[..., 0] * 0.5 + 0.5, 0.5 - n[..., 1] * 0.5, n[..., 2] * 0.5 + 0.5])  # DirectX: G = -Y
        aniso[sl] = np.dstack([d[..., 0] * 0.5 + 0.5, d[..., 1] * 0.5 + 0.5, np.full_like(occ, a.roughness_across)])
        cov_tile = float((al[covered] > 0.5).mean())
        empty_tile = float((al[covered] < 0.01).mean())
        report['layers'].append({'layer': L, 'tile': [tu, tv, ts], 'height_mm': z_mid, 'slab_mm': [round(z_lo, 2), round(z_hi, 2)],
                                 'strands_crossing': n_active, 'coverage_frame': round(coverage, 3),
                                 'alpha_over_half_in_islands': round(cov_tile, 3),
                                 'empty_in_islands': round(empty_tile, 3), 'alpha_cut': round(cut, 3),
                                 'tile_px_per_mm': round(tile_ppm, 2), 'seconds': round(time.time() - t0, 1)})
        print(json.dumps(report['layers'][-1]))

    def save(name, img):
        bgr = img[..., [2, 1, 0, 3]] if img.shape[2] == 4 else img[..., ::-1]
        cv2.imwrite(str(out / name), np.round(np.clip(bgr, 0, 1) * 65535).astype(np.uint16))

    save('MAT_DETAIL_FURSHELL_ALBD_RGBA16.png', albd)
    save('MAT_DETAIL_FURSHELL_COMP_RGB16.png', comp)
    save('MAT_DETAIL_FURSHELL_NORM_XYZ16.png', norm)
    save('MAT_DETAIL_FURSHELL_ANISO_XYR16.png', aniso)
    report['settings'] = vars(a)
    (out / 'texture_report.json').write_text(json.dumps(report, indent=1))


main()
