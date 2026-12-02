"""LO/GI prototype, steps 1 (holes), 2, 4 and 5 (journal 20261128.light-occlusion-gi-bake.md, Session 1 hand-off).

    cpucap.exe 50 blender.exe -b --factory-startup tests/_work/ia/COCKPIT.blend --python tests/lo_prototype/lo_bake.py
        -- out=<folder> mode=holes|bake|check
           [passes=D,Bgrey,Breal,AO,D_s2,Breal_s2,white,Bgrey8,Bgrey16,Breal4,Breal16]
           [targets=a,b,c,d,e] [px=256] [samples=256] [rays=4000] [save=<file.blend>] [grey=0.21] [enclosure=tight|loose] [fill=<v>]

The file is never saved over; `save` writes the prepared scene as a new file (tests/_work/lo_gi/ only). The copy's
images point at the texture folder relative to the production file; they are read (never written) from `textures`
(default: TEXTURES below).

The scene (step 4, P1):
- occluders: the visible, render-enabled LOD0 meshes, minus the objects the AO's scene rule leaves out (the scene's
  no-occluder, invisible and no-export tags) and the helpers (every slot a decal, invisible or occluder material:
  click spots, collision meshes, decals); glass (the GLASS tag, or every slot a glass or windshield material) is hidden
  from render (ray-invisible); lights are hidden;
- every material is rewritten in place (the file is not saved): a Mix Shader `LO_SWITCH` between a Diffuse BSDF of the
  grey (0.21) and a Diffuse BSDF fed by the albedo source of its Principled BSDF (before the MSFS AO multiply), with
  the alpha kept through a mix with a Transparent BSDF; glass materials become Transparent;
- the portals: world-space copies of the visible windshield meshes, each face turned towards the cockpit's inside,
  white emission 1 on the front, black on the back, invisible to the camera; the world black;
- the targets (step 2): the five meshes themselves, in memory, with their modifiers applied (a Mirror modifier would
  bake both halves into one texel); each gets LO_UV by Smart UV Project, baked into it, and its own copies of its
  materials with the bake image; the render UV map stays the artist's.
P11 (Session 4 hand-off), one of these per run:
- enclosure=tight|loose: one closed box mesh around the scene, a Diffuse BSDF of the grey (0.21) in both material modes,
  an occluder (never a target). tight: the world bounding box of every occluder (after the removals above), grown by
  2 cm on each side; loose: that bounding box grown on each side by half its own size on that axis. Both boxes are
  checked (every occluder and portal vertex inside, no triangle of the scene overlapping a box face) into
  enclosure.json; mode=check only builds and checks them, without baking.
- fill=<v>: the world a uniform grey <v> instead of black in the passes whose world is black (0: Session 2).
Each pass is one DIFFUSE (colour off) or AO bake of every target; each target's image is pre-filled with -1 (margin 0)
so unbaked texels stay negative. Writes <target>_<pass>.npy (H, W, 3 float32, row 0 = bottom), a 16-bit PNG of each
and times.json; holes.json for mode=holes.
"""

import json
import math
import os
import sys
import time

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lo_common as lc  # noqa: E402

TARGETS = {  # step 2: unique, static meshes
    'a': 'COCKPIT_SHELL_FLOOR_FWD',  # the floor of the pedal area
    'b': 'MAINPANEL_GLARESHIELD_SHELL_TOP',  # the glareshield top
    'c': 'MAINPANEL_SHELL',  # the main panel's face
    'd': '@MERGE_SIDE_CONSOLE_PILOT',  # the pilot's side console
    'e': 'SIDE_WALL_R',  # the footwell side walls under the main panel (deep spot)
}
INSIDE = Vector((0.0, -13.3, 1.3))  # a point inside the cockpit (eye height between the seats): the portals face it
GREY = 0.21
TEXTURES = r'G:\e-jets-e2\assets\visual\texture'  # read only: the images the copy's relative paths miss
GLASS_CLASSES = ('GLASS', 'WNDSHIELD')
HELPER_CLASSES = ('DECAL', 'DECAL_EM', 'DECAL_FROST', 'DECAL_BLEND', 'INVIS', 'OCCLUDER')
# pass: (bake type, light passes, materials (0 grey, 1 real, 2 full: Session 6, each surface's own Principled BSDF),
# diffuse bounces (also the glossy ones for 2), seed, world (0 black, 1 white), portals)
PASSES = {
    'D': ('DIFFUSE', ('DIRECT',), 0, 4, 1, 0.0, True),
    'D_s2': ('DIFFUSE', ('DIRECT',), 0, 4, 2, 0.0, True),
    'Bgrey': ('DIFFUSE', ('INDIRECT',), 0, 4, 1, 0.0, True),
    'Bgrey8': ('DIFFUSE', ('INDIRECT',), 0, 8, 1, 0.0, True),
    'Bgrey16': ('DIFFUSE', ('INDIRECT',), 0, 16, 1, 0.0, True),
    'Breal': ('DIFFUSE', ('INDIRECT',), 1, 8, 1, 0.0, True),
    'Breal_s2': ('DIFFUSE', ('INDIRECT',), 1, 8, 2, 0.0, True),
    'Breal4': ('DIFFUSE', ('INDIRECT',), 1, 4, 1, 0.0, True),
    'Breal16': ('DIFFUSE', ('INDIRECT',), 1, 16, 1, 0.0, True),
    'Bfull': ('DIFFUSE', ('INDIRECT',), 2, 8, 1, 0.0, True),
    'Bfull_s2': ('DIFFUSE', ('INDIRECT',), 2, 8, 2, 0.0, True),
    'AO': ('AO', (), 0, 4, 1, 0.0, False),
    'white': ('DIFFUSE', ('DIRECT', 'INDIRECT'), 0, 4, 1, 1.0, False),
}


def parse_args():
    args = dict(mode='bake', passes='D', targets='a,b,c,d,e', px='256', samples='256', rays='4000', save='',
                textures=TEXTURES, enclosure='', fill='0', grey=str(GREY))
    for a in sys.argv[sys.argv.index('--') + 1:]:
        k, v = a.split('=', 1)
        args[k] = v
    return args


# ---------------------------------------------------------------------------------------------------------------------
# Scene
# ---------------------------------------------------------------------------------------------------------------------

def _no_export(obj, marks):
    while obj is not None:
        if marks.intersection(lc.get_tags(obj)):
            return True
        obj = obj.parent
    return False


def classify(scene):
    """{object name: 'occluder' | 'glass' | 'removed' | 'hidden'} and the counts."""
    no_occ = set(lc.scene_marks(scene, 'fss_ao_no_occluder_tags')) - {'GLASS'}
    invisible = set(lc.scene_marks(scene, 'fss_invisible_tags'))
    no_export = set(lc.scene_marks(scene, 'fss_no_export_tags'))
    cats = {}
    for o in scene.objects:
        if o.type != 'MESH' or o.data is None or not len(o.data.polygons) or o.hide_render or not o.visible_get() \
                or not lc.in_lod0(o):
            cats[o.name] = 'hidden'
            continue
        tags = set(lc.get_tags(o))
        classes = [lc.material_class(s.material) for s in o.material_slots]
        if 'GLASS' in tags or (classes and all(c in GLASS_CLASSES for c in classes)):
            cats[o.name] = 'glass'
        elif tags & (no_occ | invisible) or _no_export(o, no_export):
            cats[o.name] = 'removed'
        elif classes and all(c in HELPER_CLASSES for c in classes):
            cats[o.name] = 'removed'
        else:
            cats[o.name] = 'occluder'
    return cats


def _through(sock):
    while sock is not None and sock.is_linked:
        link = sock.links[0]
        if link.from_node.type == 'REROUTE':
            sock = link.from_node.inputs[0]
            continue
        return link.from_socket
    return None


def _outputs(nt):
    return [n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL' and n.target in ('ALL', 'CYCLES')]


def principled_of(mat):
    """The Principled BSDF on a Material Output's Surface (the active output first), as the bake runner finds it."""
    nt = mat.node_tree
    for out in sorted(_outputs(nt), key=lambda n: (not n.is_active_output, n.target != 'ALL')):
        src = _through(out.inputs['Surface'])
        if src is not None and src.node.type == 'BSDF_PRINCIPLED':
            return src.node
    return None


def rewrite_material(mat):
    """In place: the LO materials (see the module's doc). Returns 'glass', 'principled' or 'fallback' (no Principled
    BSDF: the real albedo is the grey too)."""
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    outs = _outputs(nt)
    if not outs:
        outs = [nt.nodes.new('ShaderNodeOutputMaterial')]
    if lc.material_class(mat) in GLASS_CLASSES:
        shader = nt.nodes.new('ShaderNodeBsdfTransparent')
        kind = 'glass'
    else:
        p = principled_of(mat)
        grey = nt.nodes.new('ShaderNodeBsdfDiffuse')
        grey.inputs['Color'].default_value = (GREY, GREY, GREY, 1.0)
        real = nt.nodes.new('ShaderNodeBsdfDiffuse')
        real.inputs['Color'].default_value = (GREY, GREY, GREY, 1.0)
        alpha_src, alpha_val = None, 1.0
        kind = 'fallback'
        if p is not None:
            kind = 'principled'
            sock = p.inputs['Base Color']
            src = _through(sock)
            tree = getattr(src.node, 'node_tree', None) if src is not None and src.node.type == 'GROUP' else None
            if tree is not None and (tree.name == lc.APPLY_AO_GROUP or tree.name.startswith(lc.APPLY_AO_GROUP + '.')):
                sock = src.node.inputs[0]  # the colour before the MSFS AO multiply
                src = _through(sock)
            if src is not None:
                nt.links.new(src, real.inputs['Color'])
            else:
                v = sock.default_value
                real.inputs['Color'].default_value = tuple(v)[:3] + (1.0,) if hasattr(v, '__len__') else (v, v, v, 1)
            a = p.inputs['Alpha']
            alpha_src, alpha_val = _through(a), float(a.default_value)
        full = None
        if p is not None:  # Session 6: the surface's own BSDF (roughness, metal, normal map ...), emission off
            full = nt.nodes.new('ShaderNodeBsdfPrincipled')
            for attr in ('distribution', 'subsurface_method'):
                setattr(full, attr, getattr(p, attr))
            for i, inp in enumerate(p.inputs):
                if inp.name == 'Alpha' or i >= len(full.inputs) or not hasattr(full.inputs[i], 'default_value'):
                    continue
                src_i = _through(inp)
                if src_i is not None:
                    nt.links.new(src_i, full.inputs[i])
                elif hasattr(inp, 'default_value'):
                    full.inputs[i].default_value = inp.default_value
            for link in list(full.inputs['Base Color'].links):
                nt.links.remove(link)
            if real.inputs['Color'].is_linked:
                nt.links.new(real.inputs['Color'].links[0].from_socket, full.inputs['Base Color'])
            else:
                full.inputs['Base Color'].default_value = real.inputs['Color'].default_value
            for link in list(full.inputs['Emission Strength'].links):
                nt.links.remove(link)
            full.inputs['Emission Strength'].default_value = 0.0
            full.inputs['Alpha'].default_value = 1.0
        sw = nt.nodes.new('ShaderNodeMixShader')
        sw.name = 'LO_SWITCH'
        sw.inputs[0].default_value = 0.0
        nt.links.new(grey.outputs[0], sw.inputs[1])
        nt.links.new(real.outputs[0], sw.inputs[2])
        shader = sw
        fm = nt.nodes.new('ShaderNodeMixShader')  # LO_FULL: 0 the switch's diffuse, 1 the full material
        fm.name = 'LO_FULL'
        fm.inputs[0].default_value = 0.0
        nt.links.new(sw.outputs[0], fm.inputs[1])
        nt.links.new((full or real).outputs[0], fm.inputs[2])
        shader = fm
        if alpha_src is not None or alpha_val < 1.0:
            tr = nt.nodes.new('ShaderNodeBsdfTransparent')
            am = nt.nodes.new('ShaderNodeMixShader')
            if alpha_src is not None:
                nt.links.new(alpha_src, am.inputs[0])
            else:
                am.inputs[0].default_value = alpha_val
            nt.links.new(tr.outputs[0], am.inputs[1])
            nt.links.new(fm.outputs[0], am.inputs[2])
            shader = am
            kind += '+alpha'
    for o in outs:
        for name in ('Surface', 'Volume', 'Displacement'):
            for link in list(o.inputs[name].links):
                nt.links.remove(link)
        nt.links.new(shader.outputs[0], o.inputs['Surface'])
    return kind


def set_switch(value):
    """0 grey, 1 the real albedo (diffuse), 2 the full material (Session 6)."""
    for m in bpy.data.materials:
        if m.node_tree is not None:
            n = m.node_tree.nodes.get('LO_SWITCH')
            if n is not None:
                n.inputs[0].default_value = min(value, 1.0)
            f = m.node_tree.nodes.get('LO_FULL')
            if f is not None:
                f.inputs[0].default_value = 1.0 if value >= 2 else 0.0


def world_mesh(obj, dg, name):
    me = bpy.data.meshes.new_from_object(obj.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    me.name = name
    return me


def build_portals(scene, glass, dg):
    """The portals: one mesh of the visible windshield objects' faces in world space, each face's front towards
    INSIDE."""
    coll = scene.collection
    bm = bmesh.new()
    names = []
    for name in glass:
        o = scene.objects[name]
        if not any(lc.material_class(s.material) == 'WNDSHIELD' for s in o.material_slots):
            continue
        me = world_mesh(o, dg, 'LO_TMP')
        me.transform(o.matrix_world)
        bm.from_mesh(me)
        bpy.data.meshes.remove(me)
        names.append(name)
    bm.faces.ensure_lookup_table()
    bm.normal_update()
    flip = [f for f in bm.faces if f.normal.dot(INSIDE - f.calc_center_median()) < 0]
    bmesh.ops.reverse_faces(bm, faces=flip)
    me = bpy.data.meshes.new('LO_PORTALS')
    bm.to_mesh(me)
    bm.free()
    if 'custom_normal' in me.attributes:
        me.attributes.remove(me.attributes['custom_normal'])
    me.shade_flat()
    obj = lc.make_portal('LO_PORTALS', me, coll)
    return obj, names, len(flip), len(me.polygons)


def smart_uv(scene, obj):
    vl = scene.view_layers[0]
    me = obj.data
    layer = me.uv_layers.new(name='LO_UV')
    render = [u.name for u in me.uv_layers if u.active_render and u.name != 'LO_UV']  # names: edit mode reallocates
    me.uv_layers.active = layer
    for o in vl.objects:
        o.select_set(False, view_layer=vl)
    obj.select_set(True, view_layer=vl)
    vl.objects.active = obj
    with bpy.context.temp_override(scene=scene, view_layer=vl, active_object=obj, object=obj,
                                   selected_objects=[obj], selected_editable_objects=[obj]):
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.005, scale_to_bounds=False)
        bpy.ops.object.mode_set(mode='OBJECT')
    me.uv_layers.active = me.uv_layers['LO_UV']
    if render:
        me.uv_layers[render[0]].active_render = True


def build_targets(scene, keys, px):
    """The targets themselves (in memory; the file is never saved): their modifiers applied (a Mirror modifier would
    bake both halves into the same LO_UV texels), LO_UV, their own copies of their materials with the bake image."""
    vl = scene.view_layers[0]
    out = {}
    for k in keys:
        obj = scene.objects[TARGETS[k]]
        if obj.data.users > 1:
            raise RuntimeError(f'target {k} {obj.name} shares its mesh')
        vl.objects.active = obj
        mods = [md.type for md in obj.modifiers]
        with bpy.context.temp_override(scene=scene, view_layer=vl, active_object=obj, object=obj,
                                       selected_objects=[obj], selected_editable_objects=[obj]):
            for md in list(obj.modifiers):
                bpy.ops.object.modifier_apply(modifier=md.name)
        smart_uv(scene, obj)
        img = lc.new_float_image(f'LO_IMG_{k}', px)
        for i, slot in enumerate(obj.material_slots):
            mc = (slot.material or bpy.data.materials['LO_FALLBACK']).copy()
            mc.name = f'LO_T_{k}_{i}'
            tex = mc.node_tree.nodes.new('ShaderNodeTexImage')
            tex.image = img
            mc.node_tree.nodes.active = tex
            slot.material = mc
        if not len(obj.material_slots):
            raise RuntimeError(f'target {k} {obj.name} has no material')
        me = obj.data
        out[k] = (obj, img)
        uvs = [(u.name, u.active, u.active_render) for u in me.uv_layers]
        lc.log(f'target {k} {obj.name}: modifiers applied {mods}, {len(me.polygons)} faces, '
               f'{len(obj.material_slots)} materials, UV maps {uvs}')
    return out


def relink_textures(tex_dir):
    """The copy's images point at the texture folder relative to the production file, which the copy does not have:
    read them from tex_dir instead (in memory; nothing is written there). Returns (relinked, still missing)."""
    done, missing = 0, []
    for im in bpy.data.images:
        if im.source != 'FILE' or im.packed_file or not im.filepath:
            continue
        if os.path.exists(bpy.path.abspath(im.filepath)):
            continue
        alt = os.path.join(tex_dir, os.path.basename(im.filepath.replace('\\', '/')))
        if tex_dir and os.path.exists(alt):
            im.filepath = alt
            im.reload()
            done += 1
        else:
            missing.append(im.name)
    return done, missing


def prepare(scene, keys, px, tex_dir):
    t0 = time.time()
    relinked, missing = relink_textures(tex_dir)
    lc.log(f'textures: {relinked} read from {tex_dir}, missing {missing}')
    cats = classify(scene)
    counts = {}
    for c in cats.values():
        counts[c] = counts.get(c, 0) + 1
    for o in scene.objects:
        if o.type == 'LIGHT':
            o.hide_render = True
    kinds = {}
    for m in list(bpy.data.materials):
        k = rewrite_material(m)
        kinds[k] = kinds.get(k, 0) + 1
    fb = bpy.data.materials.new('LO_FALLBACK')  # an empty slot: the grey
    fb.use_nodes = True
    rewrite_material(fb)
    for o in scene.objects:
        if o.type == 'MESH':
            for s in o.material_slots:
                if s.material is None and cats.get(o.name) == 'occluder':
                    s.material = fb
    dg = bpy.context.evaluated_depsgraph_get()
    glass = [n for n, c in cats.items() if c == 'glass']
    portal, portal_src, flipped, pfaces = build_portals(scene, glass, dg)
    for o in scene.objects:
        if cats.get(o.name) in ('glass', 'removed', 'hidden') and o.type == 'MESH':
            o.hide_render = True
    targets = build_targets(scene, keys, px)
    for k in keys:
        if cats.get(TARGETS[k]) != 'occluder':
            raise RuntimeError(f'target {k} {TARGETS[k]} is {cats.get(TARGETS[k])}')
    info = dict(textures_relinked=relinked, textures_missing=missing, categories=counts, materials=kinds,
                portal_sources=portal_src, portal_faces=pfaces,
                portal_faces_flipped=flipped, glass=glass, removed=[n for n, c in cats.items() if c == 'removed'],
                prepare_seconds=round(time.time() - t0, 1))
    lc.log(f'prepared: {counts}, materials {kinds}, portals from {portal_src} ({pfaces} faces, {flipped} turned)')
    return cats, portal, targets, info


# ---------------------------------------------------------------------------------------------------------------------
# Step 1: holes
# ---------------------------------------------------------------------------------------------------------------------

def _cosine_dir(n, rng):
    u1, u2 = rng.random(), rng.random()
    r, phi = math.sqrt(u1), 2 * math.pi * u2
    t = Vector((1, 0, 0)) if abs(n.x) < 0.9 else Vector((0, 1, 0))
    b1 = n.cross(t).normalized()
    b2 = n.cross(b1)
    return (b1 * (r * math.cos(phi)) + b2 * (r * math.sin(phi)) + n * math.sqrt(max(0.0, 1 - u1))).normalized()


def scene_geometry(cats, portal):
    """World-space vertices (float64) and triangles of the occluders and the portal mesh, evaluated, instances
    included, and each triangle's owner (the original object's name)."""
    dg = bpy.context.evaluated_depsgraph_get()
    verts, tris, owner = [], [], []
    n_v = 0
    occ = {n for n, c in cats.items() if c == 'occluder'}
    for inst in dg.object_instances:
        ob = inst.object
        orig = (inst.parent.original if inst.is_instance and inst.parent else ob.original)
        if ob.type != 'MESH' or orig.name not in occ and orig.name != portal.name:
            continue
        me = ob.data
        me.calc_loop_triangles()
        nv, nt = len(me.vertices), len(me.loop_triangles)
        if not nt:
            continue
        co = np.empty(nv * 3, dtype=np.float64)
        me.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3)
        m = np.array(inst.matrix_world, dtype=np.float64)
        co = co @ m[:3, :3].T + m[:3, 3]
        t = np.empty(nt * 3, dtype=np.int64)
        me.loop_triangles.foreach_get('vertices', t)
        verts.append(co)
        tris.append(t.reshape(-1, 3) + n_v)
        owner.extend([orig.name] * nt)
        n_v += nv
    return np.concatenate(verts), np.concatenate(tris), np.array(owner)


# ---------------------------------------------------------------------------------------------------------------------
# P11: the enclosure
# ---------------------------------------------------------------------------------------------------------------------

BOX_FACES = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))


def box_corners(lo, hi):
    return [(float(x), float(y), float(z)) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]


def box_material():
    """The enclosure's material: a Diffuse BSDF of the grey in both material modes (no LO_SWITCH)."""
    mat = bpy.data.materials.new('LO_ENCLOSURE')
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    d = nt.nodes.new('ShaderNodeBsdfDiffuse')
    d.inputs['Color'].default_value = (GREY, GREY, GREY, 1.0)
    nt.links.new(d.outputs[0], out.inputs['Surface'])
    return mat


def check_box(V, vert_portal, bvh, lo, hi):
    """Every vertex strictly inside the box (the smallest clearance to its faces, occluders and portals apart) and the
    scene's triangles overlapping one of the box's faces (BVH overlap)."""
    clear = np.minimum(V - lo, hi - V).min(axis=1)
    tris = []
    for f in BOX_FACES:
        tris += [(f[0], f[1], f[2]), (f[0], f[2], f[3])]
    box = BVHTree.FromPolygons(box_corners(lo, hi), tris, all_triangles=True)
    pairs = bvh.overlap(box)
    return dict(min=[float(x) for x in lo], max=[float(x) for x in hi], size=[float(x) for x in hi - lo],
                vertices_outside=int((clear <= 0).sum()),
                min_clearance_occluders=float(clear[~vert_portal].min()),
                min_clearance_portals=float(clear[vert_portal].min()) if vert_portal.any() else None,
                overlapping_triangles=len({p[0] for p in pairs}))


def build_enclosure(scene, cats, portal, kind, out):
    """P11 (a): the tight or loose box (see the module's doc), both checked; returns the box object (None for '')."""
    t0 = time.time()
    V, T, owner = scene_geometry(cats, portal)
    tri_portal = owner == portal.name
    vert_portal = np.zeros(len(V), dtype=bool)
    vert_portal[T[tri_portal].ravel()] = True
    used = np.zeros(len(V), dtype=bool)
    used[T.ravel()] = True
    occ_v = V[used & ~vert_portal]
    lo, hi = occ_v.min(0), occ_v.max(0)
    size = hi - lo
    boxes = {'tight': (lo - 0.02, hi + 0.02), 'loose': (lo - size / 2, hi + size / 2)}
    bvh = BVHTree.FromPolygons(V.tolist(), T.tolist(), all_triangles=True)
    res = dict(occluder_bounds=dict(min=lo.tolist(), max=hi.tolist(), size=size.tolist()),
               triangles=int(len(T)), portal_triangles=int(tri_portal.sum()),
               vertices_checked=int(used.sum()), portal_vertices=int((used & vert_portal).sum()))
    for name, (blo, bhi) in boxes.items():
        res[name] = check_box(V[used], vert_portal[used], bvh, blo, bhi)
        lc.log(f'enclosure {name}: {res[name]}')
    # a control of the check itself: a box 5 cm inside the occluders' bounds must fail it
    res['control_shrunk_5cm'] = check_box(V[used], vert_portal[used], bvh, lo + 0.05, hi - 0.05)
    lc.log(f"enclosure control: {res['control_shrunk_5cm']}")
    obj = None
    if kind:
        blo, bhi = boxes[kind]
        me = bpy.data.meshes.new('LO_ENCLOSURE')
        me.from_pydata(box_corners(blo, bhi), [], BOX_FACES)
        me.update()
        c = Vector(((blo + bhi) / 2).tolist())
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.normal_update()
        bmesh.ops.reverse_faces(bm, faces=[f for f in bm.faces if f.normal.dot(c - f.calc_center_median()) < 0])
        bm.to_mesh(me)
        bm.free()
        me.materials.append(box_material())
        obj = bpy.data.objects.new('LO_ENCLOSURE', me)
        scene.collection.objects.link(obj)
        res['used'] = kind
        res['faces_inward'] = all(p.normal.dot(c - p.center) > 0 for p in me.polygons)
    res['seconds'] = round(time.time() - t0, 1)
    with open(os.path.join(out, 'enclosure.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, indent=1)
    return obj


def holes(scene, cats, portal, targets, rays, out):
    """Rays from the targets (cosine-weighted), through the occluders and the portals: the first segment, and a
    walk of up to 8 diffuse bounces (geometry only, no absorption). A ray that hits nothing has left the scene
    without passing a window."""
    V, T, owner = scene_geometry(cats, portal)
    lc.log(f'holes: BVH of {len(T)} triangles')
    t0 = time.time()
    bvh = BVHTree.FromPolygons(V.tolist(), T.tolist(), all_triangles=True)
    lc.log(f'BVH built in {time.time() - t0:.1f} s')
    is_portal = owner == portal.name
    lo = V.min(0)
    hi = V.max(0)
    rng = np.random.default_rng(7)
    res = dict(triangles=int(len(T)), bounds=[lo.tolist(), hi.tolist()], targets={})
    for k, (obj, _img) in targets.items():
        me = obj.data
        me.calc_loop_triangles()
        mw = np.array(obj.matrix_world)
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
        t = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
        me.loop_triangles.foreach_get('vertices', t)
        t = t.reshape(-1, 3)
        a, b, c = co[t[:, 0]], co[t[:, 1]], co[t[:, 2]]
        cr = np.cross(b - a, c - a)
        area = np.linalg.norm(cr, axis=1)
        ok = area > 1e-12
        nrm = cr[ok] / area[ok, None]
        a, b, c, area = a[ok], b[ok], c[ok], area[ok]
        pick = rng.choice(len(area), size=rays, p=area / area.sum())
        first = dict(window=0, blocked=0, escaped=0)
        walk = dict(window=0, escaped=0, absorbed_after_8=0)
        walk_bounce = {}
        esc_where = {}
        first_where = {}
        first_owner = {}
        for i in pick:
            r1, r2 = rng.random(), rng.random()
            s = math.sqrt(r1)
            p = Vector(a[i] * (1 - s) + b[i] * (s * (1 - r2)) + c[i] * (s * r2))
            n = Vector(nrm[i])
            o = p + n * 1e-4
            d = _cosine_dir(n, rng)
            last = k  # the object the ray last left (the target's key on the first segment)
            for bounce in range(9):
                hit, hn, idx, _dist = bvh.ray_cast(o, d, 100.0)
                if hit is None:
                    cell = tuple(round(x, 1) for x in o)
                    if bounce == 0:
                        first['escaped'] += 1
                        first_where[cell] = first_where.get(cell, 0) + 1
                    walk['escaped'] += 1
                    walk_bounce[bounce] = walk_bounce.get(bounce, 0) + 1
                    esc_where[(cell, last)] = esc_where.get((cell, last), 0) + 1
                    break
                if is_portal[idx]:
                    if bounce == 0:
                        first['window'] += 1
                    walk['window'] += 1
                    break
                if bounce == 0:
                    first['blocked'] += 1
                    first_owner[str(owner[idx])] = first_owner.get(str(owner[idx]), 0) + 1
                if bounce == 8:
                    walk['absorbed_after_8'] += 1
                    break
                last = str(owner[idx])
                if hn.dot(d) > 0:
                    hn = -hn
                o = hit + hn * 1e-4
                d = _cosine_dir(hn, rng)
        top = sorted(esc_where.items(), key=lambda kv: -kv[1])[:12]
        res['targets'][k] = dict(name=TARGETS[k], rays=rays, first=first, walk=walk,
                                 walk_escape_bounce={str(x): y for x, y in sorted(walk_bounce.items())},
                                 first_escape_cells=sorted(([list(c), v] for c, v in first_where.items()),
                                                           key=lambda x: -x[1])[:8],
                                 first_hit_owners=sorted(first_owner.items(), key=lambda x: -x[1])[:10],
                                 walk_escape_from=[[list(c), who, v] for (c, who), v in top])
        lc.log(f'holes {k}: first {first}, walk {walk}')
    with open(os.path.join(out, 'holes.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, indent=1)


# ---------------------------------------------------------------------------------------------------------------------
# Step 5: bakes
# ---------------------------------------------------------------------------------------------------------------------

def run_passes(scene, portal, targets, passes, samples, out, ao_distance, fill=0.0):
    times_path = os.path.join(out, 'times.json')
    times = {}
    if os.path.exists(times_path):
        with open(times_path, encoding='utf-8') as f:
            times = json.load(f)
    objs = [o for o, _img in targets.values()]
    for name in passes:
        kind, lights, real, bounces, seed, world, portals = PASSES[name]
        lc.set_world(scene, fill if world == 0.0 else world)  # P11 (b): the fill instead of the black world
        scene.world.light_settings.distance = ao_distance
        portal.hide_render = not portals
        set_switch(float(real))
        cy = scene.cycles
        cy.samples, cy.seed, cy.diffuse_bounces = samples, seed, bounces
        full_mat = real == 2  # Session 6: glossy bounces and reflective caustics for the full material only
        cy.glossy_bounces = bounces if full_mat else 0
        cy.caustics_reflective = full_mat
        cy.blur_glossy = 0.0
        for _o, img in targets.values():
            lc.fill(img, -1.0)
        dt = lc.bake(scene, objs, kind, lights)
        for k, (_o, img) in targets.items():
            a = lc.read_rgb(img)
            np.save(os.path.join(out, f'{k}_{name}.npy'), a)
            grey = np.allclose(a[:, :, 0], a[:, :, 1]) and np.allclose(a[:, :, 0], a[:, :, 2])
            lc.write_png(os.path.join(out, f'{k}_{name}.png'), a[:, :, 0] if grey else a, bits=16)
        times[name] = dict(seconds=round(dt, 2), targets=sorted(targets), samples=samples, bounces=bounces,
                           seed=seed, fill=fill if world == 0.0 else None, px=int(targets[sorted(targets)[0]][1].size[0]))
        lc.log(f'pass {name}: {dt:.1f} s')
        with open(times_path, 'w', encoding='utf-8') as f:
            json.dump(times, f, indent=1)


def main():
    args = parse_args()
    global GREY
    GREY = float(args['grey'])  # Session 6: the grey of every surface and of the box (decision 9)
    out = args['out']
    os.makedirs(out, exist_ok=True)
    scene = bpy.context.scene
    keys = [k for k in args['targets'].split(',') if k]
    px = int(args['px'])
    sp = lc.sys_props(scene)
    ao_distance = 0.25
    if sp is not None and 'fss_ao_bake' in sp and 'distance' in sp['fss_ao_bake']:
        ao_distance = round(float(sp['fss_ao_bake']['distance']), 4)
    device = lc.setup_cycles(scene, samples=int(args['samples']))
    cats, portal, targets, info = prepare(scene, keys, px, args['textures'])
    fill = float(args['fill'])
    if args['enclosure'] not in ('', 'tight', 'loose'):
        raise RuntimeError(f"enclosure={args['enclosure']}: tight or loose")
    if args['enclosure'] and fill != 0.0:
        raise RuntimeError('enclosure and fill: only one of them per run')
    box = None
    if args['enclosure'] or args['mode'] == 'check':
        box = build_enclosure(scene, cats, portal, args['enclosure'], out)
    info.update(device=device, ao_distance=ao_distance, targets={k: TARGETS[k] for k in keys},
                enclosure=args['enclosure'] or None, enclosure_object=box.name if box else None, fill=fill)
    with open(os.path.join(out, 'prepare.json'), 'w', encoding='utf-8') as f:
        json.dump(info, f, indent=1)
    if args['save']:
        save = os.path.abspath(args['save'])
        if os.sep + os.path.join('tests', '_work', 'lo_gi') + os.sep not in save:
            raise RuntimeError('save only into tests/_work/lo_gi/')
        bpy.ops.wm.save_as_mainfile(filepath=save, copy=True, compress=False)
        lc.log(f'saved {save}')
    if args['mode'] == 'holes':
        if box is not None or fill != 0.0:
            raise RuntimeError('mode=holes: without enclosure and fill')
        holes(scene, cats, portal, targets, int(args['rays']), out)
    elif args['mode'] == 'bake':
        run_passes(scene, portal, targets, [p for p in args['passes'].split(',') if p], int(args['samples']), out,
                   ao_distance, fill)
    lc.log('done')


main()
