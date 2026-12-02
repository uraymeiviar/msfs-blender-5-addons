"""The cushions' occlusion under the fur: for each point of `fur_shell_textures.py --ao-points`, the occlusion (R of the
cushion material's COMP texture) on the nearest point of the cushion under it, once for the pilot's fur and cushion and
once for the copilot's (the fur mesh is shared, so the same point sits on each seat's own cushion). Fur shells journal.

blender -b COCKPIT.blend --python tools/fur_shells/fur_shell_ao.py -- <points.npz> <out ao.npz>
The .blend is only read.
"""
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

SEATS = (('pilot', 'SEAT_CUSHION_FUR_PILOT', 'SEAT_CUSHION_PILOT'),
         ('copilot', 'SEAT_CUSHION_FUR_COPILOT', 'SEAT_CUSHION_COPILOT'))


def comp_image(obj):
    for slot in obj.material_slots:
        m = slot.material
        im = m and getattr(m, 'msfs_occlusion_metallic_roughness_texture', None)
        if im is not None:
            return im
    raise SystemExit(f'{obj.name}: no COMP texture')


def occlusion_sampler(im):
    w, h = im.size
    if not w * h:
        raise SystemExit(f'{im.name}: no pixels (file not found: {bpy.path.abspath(im.filepath)}); run on the .blend in '
                         'its own folder')
    px = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(px)
    r = px.reshape(h, w, 4)[..., 0]  # rows from the bottom, as UV v

    def sample(uv):
        x = np.clip(uv[:, 0] % 1.0 * w - 0.5, 0, w - 1.001)
        y = np.clip(uv[:, 1] % 1.0 * h - 0.5, 0, h - 1.001)
        x0, y0 = x.astype(int), y.astype(int)
        fx, fy = x - x0, y - y0
        return ((r[y0, x0] * (1 - fx) + r[y0, x0 + 1] * fx) * (1 - fy)
                + (r[y0 + 1, x0] * (1 - fx) + r[y0 + 1, x0 + 1] * fx) * fy)
    return sample


def main():
    src, dst = sys.argv[sys.argv.index('--') + 1:][:2]
    d = np.load(src)
    pts, on = d['points'], d['on']
    flat = pts.reshape(-1, 3)
    out = {'on': on}
    for label, fur_name, cushion_name in SEATS:
        fur, cushion = bpy.data.objects[fur_name], bpy.data.objects[cushion_name]
        me = cushion.data
        me.calc_loop_triangles()
        tris = list(me.loop_triangles)
        verts = [v.co for v in me.vertices]
        bvh = BVHTree.FromPolygons(verts, [t.vertices for t in tris])
        uv_data = me.uv_layers.active.data
        tri_uv = np.array([[uv_data[i].uv[:] for i in t.loops] for t in tris])  # (n, 3, 2)
        tri_co = np.array([[verts[i][:] for i in t.vertices] for t in tris])  # (n, 3, 3)
        to_cushion = cushion.matrix_world.inverted() @ fur.matrix_world
        hit_tri = np.zeros(len(flat), int)
        hit_co = np.zeros((len(flat), 3))
        dist = np.zeros(len(flat))
        for i, p in enumerate(flat):
            co, _n, ti, dd = bvh.find_nearest(to_cushion @ Vector(p))
            hit_tri[i], hit_co[i], dist[i] = ti, co, dd
        a, b, c = tri_co[hit_tri, 0], tri_co[hit_tri, 1], tri_co[hit_tri, 2]
        v0, v1, v2 = b - a, c - a, hit_co - a
        d00, d01, d11 = (v0 * v0).sum(1), (v0 * v1).sum(1), (v1 * v1).sum(1)
        d20, d21 = (v2 * v0).sum(1), (v2 * v1).sum(1)
        den = np.maximum(d00 * d11 - d01 * d01, 1e-20)
        l1 = (d11 * d20 - d01 * d21) / den
        l2 = (d00 * d21 - d01 * d20) / den
        l0 = 1 - l1 - l2
        uv = (l0[:, None] * tri_uv[hit_tri, 0] + l1[:, None] * tri_uv[hit_tri, 1] + l2[:, None] * tri_uv[hit_tri, 2])
        im = comp_image(cushion)
        ao = occlusion_sampler(im)(uv)
        out['ao_' + label] = ao.reshape(on.shape)
        on_d = dist.reshape(on.shape)[on] * 1000
        print(f'AO {label}: {im.name} {tuple(im.size)} {im.colorspace_settings.name}; distance to the cushion mm p50 {np.median(on_d):.2f} '
              f'p99 {np.percentile(on_d, 99):.2f}; occlusion on the fur p5 {np.percentile(ao.reshape(on.shape)[on], 5):.3f} '
              f'median {np.median(ao.reshape(on.shape)[on]):.3f}')
    np.savez(dst, **out)
    both = np.abs(out['ao_pilot'] - out['ao_copilot'])[on]
    print(f'AO pilot against copilot: mean difference {both.mean():.3f}, p95 {np.percentile(both, 95):.3f}')


main()
