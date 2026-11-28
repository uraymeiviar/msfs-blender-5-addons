"""LO/GI prototype, step 3 (journal 20261128.light-occlusion-gi-bake.md): the calibration of LO's unit.

    cpucap.exe 50 blender.exe -b --factory-startup --python tests/lo_prototype/calib.py -- <out folder> [samples] [px]

- Units: a 1 m plane under a white world of strength 1 bakes DIFFUSE light (direct and indirect, colour off): 1.0.
- Portal: the world black, a sphere of radius 20 m around the plane, its faces turned inward, with the portal material
  (white emission 1 on the front, black on the back): the plane bakes 1.0; a plane outside the sphere, facing it (it
  sees only the portal's back), bakes 0.
Writes calib.json and the 16-bit PNGs into the out folder.
"""

import json
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lo_common as lc  # noqa: E402


def plane(name, loc, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_plane_add(size=1.0, location=loc, rotation=rot)
    obj = bpy.context.active_object
    obj.name = name
    return obj


def diffuse_target(obj, px):
    img = lc.new_float_image(f'IMG_{obj.name}', px)
    mat = bpy.data.materials.new(f'MAT_{obj.name}')
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    d = nt.nodes.new('ShaderNodeBsdfDiffuse')
    d.inputs['Color'].default_value = (0.21, 0.21, 0.21, 1)
    nt.links.new(d.outputs[0], out.inputs['Surface'])
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = img
    nt.nodes.active = tex
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    return img


def stats(a):
    v = a[a >= 0]
    return dict(mean=float(v.mean()), std=float(v.std()), min=float(v.min()), max=float(v.max()), n=int(v.size))


def main():
    args = sys.argv[sys.argv.index('--') + 1:]
    out = args[0]
    samples = int(args[1]) if len(args) > 1 else 256
    px = int(args[2]) if len(args) > 2 else 64
    os.makedirs(out, exist_ok=True)
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    scene = bpy.context.scene
    device = lc.setup_cycles(scene, samples=samples, seed=1, diffuse_bounces=4)
    res = dict(device=device, samples=samples, px=px)

    target = plane('CAL_PLANE', (0, 0, 0))
    behind = plane('CAL_BEHIND', (0, 0, 25.0), rot=(np.pi, 0, 0))  # normal -Z, looking at the sphere from outside
    imgs = {o.name: diffuse_target(o, px) for o in (target, behind)}

    def run(key, objs, passes):
        for o in objs:
            lc.fill(imgs[o.name], -1.0)
        dt = lc.bake(scene, objs, 'DIFFUSE', passes)
        for o in objs:
            a = lc.read_rgb(imgs[o.name])[:, :, 0]
            res[f'{key}_{o.name}'] = dict(stats(a), seconds=round(dt, 2))
            lc.write_png(os.path.join(out, f'{key}_{o.name}.png'), a)
            lc.log(f'{key} {o.name}: {res[f"{key}_{o.name}"]}')

    # 1. units: the white world, nothing else
    lc.set_world(scene, 1.0)
    behind.hide_render = True
    run('world_all', [target], ('DIRECT', 'INDIRECT'))
    run('world_direct', [target], ('DIRECT',))
    run('world_indirect', [target], ('INDIRECT',))

    # 2. the portal: black world, the inward sphere
    lc.set_world(scene, 0.0)
    behind.hide_render = False
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=20.0, location=(0, 0, 0))
    sph = bpy.context.active_object
    sph.name = 'CAL_PORTAL'
    me = sph.data
    me.flip_normals()  # the front faces the centre
    portal = lc.make_portal('CAL_PORTAL_OBJ', me.copy(), scene.collection)
    bpy.data.objects.remove(sph)
    res['portal_inward'] = bool(np.dot(np.array(portal.data.polygons[0].normal),
                                       np.array(portal.data.polygons[0].center)) < 0)
    run('portal_all', [target, behind], ('DIRECT', 'INDIRECT'))
    run('portal_direct', [target, behind], ('DIRECT',))
    with open(os.path.join(out, 'calib.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, indent=1)
    lc.log('calibration done')


main()
