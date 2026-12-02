"""Checks that the FSS OptiX LO prototype's input reads the surfaces' colour as Cycles does (journal
20261202.optix-lo-baker.md, Session 4): Cycles EMIT bakes of what lo_optix_colour.py reads, at texel centres.

    cpucap.exe 50 blender.exe -b --factory-startup tests/_work/lo_optix/p2/COCKPIT.blend
        --python tests/lo_optix/lo_optix_texcheck.py -- images=MAT_DECAL_COCKPIT_ALBD_RGBA16.png.001,...

In a scratch scene of the open file (not saved): a plane whose UVs cover a 128 x 128 texel block of an image exactly,
its material an Emission of the image's Color (then of its Alpha), baked by Cycles (EMIT, 1 sample, pixel filter
0.01 px) into a 128 x 128 float image: each baked pixel is the image sampled at a texel centre, which
lo_optix_colour.image_texels must give. The block: the one with the most partly transparent texels (else the image's
centre). Also a mesh without a colour attribute (and one with), its Emission a Color Attribute node without a name: the
value Cycles gives where the attribute is missing (lo_optix_input.MISSING_ATTR). Into tests/_work/lo_optix/p2/texcheck.json
(work=p3: into tests/_work/lo_optix/p3/).
"""

import json
import sys
import time
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lo_optix_colour as lc  # noqa: E402

WORK = HERE.parents[1] / 'tests' / '_work' / 'lo_optix' / 'p2'
N = 128


def args():
    a = dict(images='', work='p2')
    for x in sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []:
        k, v = x.split('=', 1)
        a[k] = v
    return a


def scratch_scene():
    sc = bpy.data.scenes.new('LO_TEXCHECK')
    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    sc.cycles.samples = 1
    sc.cycles.filter_width = 0.01
    sc.render.bake.margin = 0
    sc.render.bake.use_clear = True
    return sc


def plane(sc, name, uv_rect, colour_attr=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
    # the image is sampled through the render UV map (the block), the bake writes through the active one (0 .. 1)
    uv = me.uv_layers.new(name='Sample')
    u0, v0, u1, v1 = uv_rect
    for li, (u, v) in enumerate([(u0, v0), (u1, v0), (u1, v1), (u0, v1)]):
        uv.data[li].uv = (u, v)
    bake_uv = me.uv_layers.new(name='Bake')
    for li, (u, v) in enumerate([(0, 0), (1, 0), (1, 1), (0, 1)]):
        bake_uv.data[li].uv = (u, v)
    uv.active_render = True
    me.uv_layers.active = bake_uv
    if colour_attr is not None:
        ca = me.color_attributes.new('Col', 'FLOAT_COLOR', 'CORNER')
        for i in range(4):
            ca.data[i].color = colour_attr
        me.color_attributes.render_color_index = 0
    ob = bpy.data.objects.new(name, me)
    sc.collection.objects.link(ob)
    return ob


def bake_emission(sc, ob, feed, n):
    """Bakes an Emission fed by feed(nodes, links) -> socket into an n x n float image; (n, n, 4) bottom row first."""
    mat = bpy.data.materials.new('LO_TEXCHECK_MAT')
    mat.use_nodes = True
    nt = mat.node_tree
    for x in list(nt.nodes):
        nt.nodes.remove(x)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    nt.links.new(feed(nt.nodes, nt.links), em.inputs['Color'])
    nt.links.new(em.outputs[0], out.inputs['Surface'])
    img = bpy.data.images.new('LO_TEXCHECK_BAKE', n, n, alpha=False, float_buffer=True)
    img.colorspace_settings.name = 'Non-Color'
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = img
    nt.nodes.active = tex
    ob.data.materials.clear()
    ob.data.materials.append(mat)
    vl = sc.view_layers[0]
    for o in sc.objects:
        o.select_set(o is ob, view_layer=vl)
    vl.objects.active = ob
    with bpy.context.temp_override(scene=sc, view_layer=vl, active_object=ob, object=ob, selected_objects=[ob],
                                   selected_editable_objects=[ob]):
        bpy.ops.object.bake(type='EMIT', margin=0, use_clear=True, target='IMAGE_TEXTURES')
    px = np.empty(n * n * 4, np.float32)
    img.pixels.foreach_get(px)
    return px.reshape(n, n, 4)


def check_image(sc, im):
    w, h, px, info = lc.image_texels(im)
    a = px[..., 3]
    part = (a > 0.02) & (a < 0.98)
    best, at = -1, ((h - N) // 2, (w - N) // 2)
    for y0 in range(0, h - N + 1, N):
        for x0 in range(0, w - N + 1, N):
            c = int(part[y0:y0 + N, x0:x0 + N].sum())
            if c > best:
                best, at = c, (y0, x0)
    y0, x0 = at
    ob = plane(sc, 'LO_TEXCHECK_PLANE', (x0 / w, y0 / h, (x0 + N) / w, (y0 + N) / h))
    res = {}
    for output in ('Color', 'Alpha'):
        def feed(nodes, links):
            t = nodes.new('ShaderNodeTexImage')
            t.image = im
            t.interpolation = 'Linear'
            return t.outputs[output]
        got = bake_emission(sc, ob, feed, N)
        ref = px[y0:y0 + N, x0:x0 + N]
        if output == 'Color':
            d = got[..., :3] - ref[..., :3]
            opaque = ref[..., 3] >= 0.98
            res['colour'] = dict(max_abs=float(np.abs(d).max()), mean_abs=float(np.abs(d).mean()),
                                 max_abs_opaque=float(np.abs(d[opaque]).max()) if opaque.any() else None,
                                 max_abs_alpha_over_0_05=float(np.abs(d[ref[..., 3] > 0.05]).max())
                                 if (ref[..., 3] > 0.05).any() else None)
        else:
            d = got[..., 0] - ref[..., 3]
            res['alpha'] = dict(max_abs=float(np.abs(d).max()), mean_abs=float(np.abs(d).mean()))
    bpy.data.objects.remove(ob)
    info.update(block=[int(x0), int(y0), N], partly_transparent_texels=int(best), cycles_minus_input=res)
    return info


def check_missing_attr(sc):
    out = {}
    for name, ca in (('without', None), ('with', (0.25, 0.5, 0.75, 0.6))):
        ob = plane(sc, f'LO_TEXCHECK_{name}', (0, 0, 1, 1), ca)
        for output in ('Color', 'Alpha'):
            def feed(nodes, links):
                return nodes.new('ShaderNodeVertexColor').outputs[output]
            got = bake_emission(sc, ob, feed, 4)
            out[f'{name}_attribute_{output.lower()}'] = [round(float(x), 6) for x in got[1, 1, :3]]
        bpy.data.objects.remove(ob)
    return out


def main():
    global WORK
    a = args()
    WORK = WORK.parent / a['work']
    t0 = time.time()
    sc = scratch_scene()
    res = dict(missing_attribute=check_missing_attr(sc), images=[])
    for name in [x for x in a['images'].split(',') if x]:
        res['images'].append(check_image(sc, bpy.data.images[name]))
    res['seconds'] = round(time.time() - t0, 1)
    (WORK / 'texcheck.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    print('[lo_optix_texcheck] ' + json.dumps(res), flush=True)


main()
