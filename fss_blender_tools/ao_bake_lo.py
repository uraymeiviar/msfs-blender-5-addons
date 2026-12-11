"""LO and GI bakes in the second Blender (light-occlusion journal, decision 16; Session 10's P15 to P19).

Loaded by ao_bake_runner.py by file path (like ao_bake_core.py) and given the runner's globals (init). A job's LO items
(layer 'LO', after every other item) are baked here, each a generator like the runner's bake_item.

The scene (decision 16): one scene for the job's LO items, built at the first of them: every object an LO item needs
(its objects, the LO blockers at any distance without the moving ones (decision 34), the Light Portals, the decals) as
a temporary object of its evaluated mesh, in object space, placed at its world matrix moved by -shift (the centre of
their boxes); a black world and no lights. Each surface a Diffuse BSDF of its surface colour (the Principled BSDF's Base Color before the MSFS
.Apply AO Group, as the albedo channel reads it) mixed with a Transparent BSDF by its alpha; a decal's back fully
transparent; a Light Portal a white emission of strength 1 on both sides (P15). At the bake point itself (Is Camera
Ray: the bake's own shading point) every surface is a white Diffuse BSDF, so the DIFFUSE bake without colour gives
the light E arriving there, whatever the surface's own colour (a black surface included).

The bake (P16): Cycles DIFFUSE, direct and indirect, colour off, selected to active from the object's temporary
object onto the core and skirt pieces of the LO layout, per tile and view as the AO bake. The LO layout is LO's own
(bake panel decision 62, lo_layout_of): built from the geometry by LO's own Master UV Layout method (Object UV laid out
by Fold Unwrap) at LO's own Master Density, kept while the mesh and those settings stay; it needs no AO master (the
rule before decision 62, kept for the tests' recorded values: the AO master's islands at the AO's density divided by
LO Density). LO = lum(E) (Rec. 709); with Bounce Surfaces Grey, LO from a second bake with every surface the grey.
GI tint = E / its largest channel, neutral where lum(E) < LIT. The LO Poses (decisions 47 and 68: any object, at
each pose's frame every object where it stands then): Most Lit (the highest LO, its colour taken along); a shared mesh's copies combined as its AO's setting says. The raw E is written sRGB-encoded (.lo_raw_*.jxl),
denoised by OIDN (as a colour, hdr), then split into the LO and GI images (ao_bake_core.LO_KINDS) and removed.

FSS OptiX (LO baker journal 20261202.optix-lo-baker.md, decisions 5 to 7): when the runner's FSS OptiX baker runs
(R.NATIVE['baker']), the job's LO scene goes to it once (ao_bake_lo_native.scene_args: the same objects, materials,
portals and decals as the Cycles scene) and each master as a target (its pieces and views); each tile is one request
that returns E red, green, blue and E grey of the core and the skirt with the views combined as view_values combines
Cycles' (copies as the item's combine, poses Most Lit by LO with the colour taken along). The values go into the same
raw files, so the denoise, the split, the index and staleness are the Cycles path's; the index records the baker. When
the baker fails on a master, that master and the rest of the job bake with Cycles (R.NativeFailed, decision 22 of the
OptiX baker journal), and the log says why."""

import math
import os
import time

import bpy
import numpy as np

R = None  # the runner's globals (init)
core = None
LIT = 1e-9  # P16: the luminance under which a texel's tint is neutral
REC709 = np.array([0.2126, 0.7152, 0.0722], np.float64)
GREY_NODE = 'FSS_LO_GREY'  # the Value node that switches a surface to the grey (Bounce Surfaces Grey)
NO_DENOISE = bool(os.environ.get('FSS_LO_BAKE_NO_DENOISE'))  # tests: the raw light split without the denoise
KEEP_RAW = bool(os.environ.get('FSS_LO_BAKE_KEEP_RAW'))  # tests: the raw light kept beside the images
DUMP = os.environ.get('FSS_LO_BAKE_DUMP') or ''  # tests: each view's tile values and inputs saved here (dump_inputs)
KILL_BAKER = bool(os.environ.get('FSS_LO_BAKE_TEST_KILL_BAKER'))  # tests: FSS OptiX ends once a master's target is in
# measurements: a portal emits on its front only, black behind (the prototype's portal, not P15)
PORTAL_FRONT = bool(os.environ.get('FSS_LO_BAKE_PORTAL_FRONT'))
S = {}  # the job's LO scene, built at its first LO item
_NATIVE = {}  # ao_bake_lo_native, loaded at the first master FSS OptiX bakes


class _Globals:
    """Attribute access to the runner's globals (live: the runner's dicts and functions as they are)."""

    def __init__(self, d):
        self.__dict__ = d


def init(runner_globals, core_module):
    global R, core
    R = _Globals(runner_globals)
    core = core_module


def lo_set():
    """The job's LO settings (ao_bake_store.lo_settings)."""
    s = dict(R.SET.get('lo') or {})
    s.setdefault('bounce', 'SURFACE')
    s.setdefault('grey', 0.21)
    s.setdefault('bounces', 8)
    s.setdefault('samples', 1024)
    s.setdefault('density', 4)
    return s


# ---------------------------------------------------------------------------------------------------------------------
# Materials
# ---------------------------------------------------------------------------------------------------------------------

def _outputs_to(nt, shader):
    for o in R._cycles_outputs(nt):
        for name in ('Surface', 'Volume'):
            for link in list(o.inputs[name].links):
                nt.links.remove(link)
        nt.links.new(shader, o.inputs['Surface'])


LUMA = (0.2126, 0.7152, 0.0722)  # Rec. 709, as LO = lum(E)
MAX_REFLECT = 0.999  # decision 26's highest grey


def loss_scaled_value(colour, scale):
    """Light-occlusion journal decision 36: a colour (r, g, b[, a]) with its loss scaled, its hue kept: its luminance
    L becomes 1 - scale x (1 - L) (0 to MAX_REFLECT), the channels scaled by the same factor and each at most
    MAX_REFLECT; a black colour (no hue) becomes that grey. The alpha unchanged."""
    c = [float(x) for x in tuple(colour)[:3]]
    lum_ = sum(w * x for w, x in zip(LUMA, c))
    lp = min(max(1.0 - scale * (1.0 - lum_), 0.0), MAX_REFLECT)
    out = [min(x * lp / lum_, MAX_REFLECT) for x in c] if lum_ > 1e-6 else [lp] * 3
    return tuple(out) + (tuple(colour)[3] if len(tuple(colour)) > 3 else 1.0,)


def loss_scaled_socket(nt, colour, scale):
    """loss_scaled_value in nodes, for a colour fed by a socket: the luminance (a dot product with LUMA), its new value
    (multiply-add, clamped, at most MAX_REFLECT), the colour scaled by new / old; a black colour gets the grey."""
    nodes, links = nt.nodes, nt.links

    def vmath(op):
        n = nodes.new('ShaderNodeVectorMath')
        n.operation = op
        return n

    def smath(op, clamp=False):
        n = nodes.new('ShaderNodeMath')
        n.operation = op
        n.use_clamp = clamp
        return n
    dot = vmath('DOT_PRODUCT')
    links.new(colour, dot.inputs[0])
    dot.inputs[1].default_value = LUMA
    lum_ = dot.outputs['Value']
    new = smath('MULTIPLY_ADD', clamp=True)  # L x scale + (1 - scale)
    links.new(lum_, new.inputs[0])
    new.inputs[1].default_value = scale
    new.inputs[2].default_value = 1.0 - scale
    cap = smath('MINIMUM')
    links.new(new.outputs[0], cap.inputs[0])
    cap.inputs[1].default_value = MAX_REFLECT
    floor_ = smath('MAXIMUM')
    links.new(lum_, floor_.inputs[0])
    floor_.inputs[1].default_value = 1e-6
    ratio = smath('DIVIDE')
    links.new(cap.outputs[0], ratio.inputs[0])
    links.new(floor_.outputs[0], ratio.inputs[1])
    scaled = vmath('SCALE')
    links.new(colour, scaled.inputs[0])
    links.new(ratio.outputs[0], scaled.inputs['Scale'])
    black = smath('LESS_THAN')  # 1 for a black colour: it takes the grey
    links.new(lum_, black.inputs[0])
    black.inputs[1].default_value = 1e-6
    grey_ = smath('MULTIPLY')
    links.new(cap.outputs[0], grey_.inputs[0])
    links.new(black.outputs[0], grey_.inputs[1])
    add = vmath('ADD')
    links.new(scaled.outputs['Vector'], add.inputs[0])
    links.new(grey_.outputs[0], add.inputs[1])
    top = vmath('MINIMUM')
    links.new(add.outputs['Vector'], top.inputs[0])
    top.inputs[1].default_value = (MAX_REFLECT,) * 3
    return top.outputs['Vector']


def _lo_shader(nt, colour, colour_value, alpha, alpha_value, grey, decal):
    """The LO surface in node tree nt: (Transparent, Diffuse of the colour or the grey) by the alpha, a decal's back
    transparent, the bake point white. colour, alpha: the sockets feeding them or None (their values then). Decision
    36: with Bounce Surfaces Surface Colour and a Loss Scale, the colour's loss scaled (loss_scaled_*)."""
    nodes, links = nt.nodes, nt.links
    scale = float(lo_set().get('loss_scale', 1.0))
    if lo_set()['bounce'] == 'SURFACE' and scale != 1.0:
        if colour is not None:
            colour = loss_scaled_socket(nt, colour, scale)
        else:
            colour_value = loss_scaled_value(colour_value, scale)
    sw = nodes.new('ShaderNodeValue')
    sw.name = GREY_NODE
    sw.outputs[0].default_value = 0.0
    mix = nodes.new('ShaderNodeMix')
    mix.data_type = 'RGBA'
    links.new(sw.outputs[0], mix.inputs[0])
    if colour is not None:
        links.new(colour, mix.inputs[6])
    else:
        mix.inputs[6].default_value = colour_value
    mix.inputs[7].default_value = (grey, grey, grey, 1.0)
    dif = nodes.new('ShaderNodeBsdfDiffuse')
    links.new(mix.outputs[2], dif.inputs['Color'])
    tr = nodes.new('ShaderNodeBsdfTransparent')
    fac_src = alpha
    if decal:  # decision 16: a decal's back fully transparent
        geo = nodes.new('ShaderNodeNewGeometry')
        inv = nodes.new('ShaderNodeMath')
        inv.operation = 'SUBTRACT'
        inv.inputs[0].default_value = 1.0
        links.new(geo.outputs['Backfacing'], inv.inputs[1])
        mul = nodes.new('ShaderNodeMath')
        mul.operation = 'MULTIPLY'
        if alpha is not None:
            links.new(alpha, mul.inputs[0])
        else:
            mul.inputs[0].default_value = alpha_value
        links.new(inv.outputs[0], mul.inputs[1])
        fac_src = mul.outputs[0]
    share = float(lo_set().get('passthrough', 0.0))  # decision 60: the alpha times 1 - the share
    if share > 0.0:
        if fac_src is not None:
            pt = nodes.new('ShaderNodeMath')
            pt.operation = 'MULTIPLY'
            links.new(fac_src, pt.inputs[0])
            pt.inputs[1].default_value = 1.0 - share
            fac_src = pt.outputs[0]
        else:
            alpha_value = alpha_value * (1.0 - share)
    ms = nodes.new('ShaderNodeMixShader')
    if fac_src is not None:
        links.new(fac_src, ms.inputs[0])
    else:
        ms.inputs[0].default_value = alpha_value
    links.new(tr.outputs[0], ms.inputs[1])
    links.new(dif.outputs[0], ms.inputs[2])
    white = nodes.new('ShaderNodeBsdfDiffuse')
    white.inputs['Color'].default_value = (1.0, 1.0, 1.0, 1.0)
    lp = nodes.new('ShaderNodeLightPath')
    top = nodes.new('ShaderNodeMixShader')
    links.new(lp.outputs['Is Camera Ray'], top.inputs[0])
    links.new(ms.outputs[0], top.inputs[1])
    links.new(white.outputs[0], top.inputs[2])
    return top.outputs[0]


def lo_material(material, decal):
    """A temporary copy of the material as an LO surface (see the module's text); a grey surface for a slot without a
    material or without a Principled BSDF on its Material Output. Cached per (material, decal)."""
    key = (material.name if material is not None else '', bool(decal))
    if key in S['mat_cache']:
        return S['mat_cache'][key]
    grey = float(lo_set()['grey'])
    p = None
    if material is not None:
        p, _out = R.principled_of(material)
    if p is None:
        S['grey_used'] = True  # decision 25: the bake depends on the grey
        mat = bpy.data.materials.new('FSS_LO_GREY_SURFACE')
        mat.use_nodes = True
        nt = mat.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        out = nt.nodes.new('ShaderNodeOutputMaterial')
        sh = _lo_shader(nt, None, (grey, grey, grey, 1.0), None, 1.0, grey, decal)
        nt.links.new(sh, out.inputs['Surface'])
        if material is not None:
            S['fallback'].append(material.name)
    else:
        mat = material.copy()
        mat.name = f"FSS_LO_{'DECAL_' if decal else ''}{material.name}"
        nt = mat.node_tree
        p, _out = R.principled_of(mat)
        sock = p.inputs['Base Color']
        src = R._through_reroutes(sock)
        if src is not None and R._is_apply_ao(src.node):
            sock = src.node.inputs[0]  # the colour before the MSFS material multiplies it by the occlusion
            src = R._through_reroutes(sock)
        v = sock.default_value
        cval = (tuple(v)[:3] + (1.0,)) if hasattr(v, '__len__') else (v, v, v, 1.0)
        asock = p.inputs['Alpha']
        asrc = R._through_reroutes(asock)
        sh = _lo_shader(nt, src, cval, asrc, float(asock.default_value), grey, decal)
        _outputs_to(nt, sh)
    S['mats'].append(mat)
    S['mat_cache'][key] = mat
    return mat


def portal_material():
    """P15: a Light Portal emits white light of strength 1 on both sides."""
    if 'portal' not in S:
        mat = bpy.data.materials.new('FSS_LO_PORTAL')
        mat.use_nodes = True
        nt = mat.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        out = nt.nodes.new('ShaderNodeOutputMaterial')
        em = nt.nodes.new('ShaderNodeEmission')
        em.inputs['Color'].default_value = (1.0, 1.0, 1.0, 1.0)
        em.inputs['Strength'].default_value = 1.0
        if PORTAL_FRONT:  # FSS_LO_BAKE_PORTAL_FRONT: black behind its front
            geo = nt.nodes.new('ShaderNodeNewGeometry')
            black = nt.nodes.new('ShaderNodeEmission')
            black.inputs['Strength'].default_value = 0.0
            mix = nt.nodes.new('ShaderNodeMixShader')
            nt.links.new(geo.outputs['Backfacing'], mix.inputs[0])
            nt.links.new(em.outputs[0], mix.inputs[1])
            nt.links.new(black.outputs[0], mix.inputs[2])
            nt.links.new(mix.outputs[0], out.inputs['Surface'])
        else:
            nt.links.new(em.outputs[0], out.inputs['Surface'])
        try:
            mat.cycles.emission_sampling = 'FRONT' if PORTAL_FRONT else 'BOTH'
        except (AttributeError, TypeError):
            pass
        S['portal'] = mat
    return S['portal']


def set_grey(on):
    """Every LO surface its colour (off) or the grey (on): Bounce Surfaces Grey's second bake."""
    v = 1.0 if on else 0.0
    for mat in S['mats']:
        node = mat.node_tree.nodes.get(GREY_NODE)
        if node is not None:
            node.outputs[0].default_value = v


# ---------------------------------------------------------------------------------------------------------------------
# The scene
# ---------------------------------------------------------------------------------------------------------------------

def _translate(v):
    from mathutils import Matrix, Vector
    return Matrix.Translation(Vector(tuple(float(x) for x in v)))


def lo_scene():
    """The job's LO scene (see the module's text), built once."""
    if S:
        return S
    from mathutils import Vector
    t0 = time.time()
    items = [it for it in R.ITEMS if it.get('layer') == 'LO']
    names, portals, decals = set(), set(), set()
    for it in items:
        names.add(it['object'])
        names.update(it['occluders'])
        portals.update(it.get('portals') or ())
        decals.update(it.get('decals') or ())
        for c in it.get('copies') or ():
            names.add(c['object'])
            names.update(c['occluders'])
    names |= portals | decals
    objs = [bpy.data.objects.get(n) for n in sorted(names)]
    objs = [o for o in objs if o is not None and o.type == 'MESH']
    dg = bpy.context.evaluated_depsgraph_get()
    lo_b, hi_b = np.full(3, np.inf), np.full(3, -np.inf)
    for o in objs:
        oe = o.evaluated_get(dg)
        pts = np.array([tuple(o.matrix_world @ Vector(c)) for c in oe.bound_box])
        lo_b, hi_b = np.minimum(lo_b, pts.min(axis=0)), np.maximum(hi_b, pts.max(axis=0))
    shift = (lo_b + hi_b) / 2 if objs else np.zeros(3)
    st = lo_set()
    scene = bpy.data.scenes.new('FSS_LO_BAKE_SCENE')
    coll = bpy.data.collections.new('FSS_LO_BAKE_TMP')
    scene.collection.children.link(coll)
    scene.render.engine = 'CYCLES'
    cy = scene.cycles
    cy.use_denoising = False
    cy.use_adaptive_sampling = False
    cy.use_animated_seed = False
    bounces = int(st['bounces'])
    cy.max_bounces = bounces
    cy.diffuse_bounces = bounces
    cy.glossy_bounces = 0
    cy.transmission_bounces = 0
    cy.volume_bounces = 0
    cy.transparent_max_bounces = 64  # decals and alpha: light passes their transparent parts
    cy.sample_clamp_direct = 0.0
    cy.sample_clamp_indirect = 0.0
    scene.render.threads_mode = 'FIXED'
    scene.render.threads = int(R.SET['threads'])
    world = bpy.data.worlds.new('FSS_LO_BAKE_WORLD')  # black: the light comes in through the portals only
    try:
        world.use_nodes = True
    except (AttributeError, TypeError):
        pass
    if world.node_tree is not None:
        for n in world.node_tree.nodes:
            if n.type == 'BACKGROUND':
                n.inputs['Color'].default_value = (0.0, 0.0, 0.0, 1.0)
                n.inputs['Strength'].default_value = 0.0
    world.color = (0.0, 0.0, 0.0)
    scene.world = world
    R.setup_device(scene)
    S.update(scene=scene, coll=coll, shift=shift, mats=[], mat_cache={}, fallback=[], grey_used=False, static={},
             base={},
             portals=portals, decals=decals, frames={}, pieces=[])
    to_bake = _translate(-shift)
    tris = 0
    for o in objs:
        oe = o.evaluated_get(dg)
        me = bpy.data.meshes.new_from_object(oe, preserve_all_data_layers=True, depsgraph=dg)
        me.materials.clear()
        if o.name in portals:
            for _s in range(max(1, len(o.material_slots))):
                me.materials.append(portal_material())
        else:
            slots = [s.material for s in o.material_slots] or [None]
            for mat in slots:
                me.materials.append(lo_material(mat, o.name in decals))
        t = bpy.data.objects.new('FSS_LO_' + o.name, me)
        coll.objects.link(t)
        t.matrix_world = to_bake @ o.matrix_world
        S['static'][o.name] = t
        S['base'][o.name] = t.matrix_world.copy()
        tris += len(me.loop_triangles) if me.loop_triangles else sum(len(p.vertices) - 2 for p in me.polygons)
    piece = bpy.data.materials.new('FSS_LO_PIECE')
    piece.use_nodes = True
    nt = piece.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    dif = nt.nodes.new('ShaderNodeBsdfDiffuse')
    nt.links.new(dif.outputs[0], out.inputs['Surface'])
    tex = nt.nodes.new('ShaderNodeTexImage')
    nt.nodes.active = tex
    S['piece_mat'] = piece
    S['seconds'] = time.time() - t0
    movers = max((int(it.get('lo_movers') or 0) for it in items), default=0)  # decision 63
    R.log(f"  LO scene: {len(objs)} objects ({len(portals)} Light Portals, {len(decals)} decals), {tris} triangles, "
          f"{len(S['mats'])} surfaces, shift {', '.join(f'{x:.3f}' for x in shift)} m, in {S['seconds']:.1f} s; "
          f"{movers} moving objects block where they stand"
          + (f"; grey surfaces for {', '.join(sorted(set(S['fallback'])))} (no Principled BSDF)" if S['fallback']
             else ''))
    return S


def placements(frame):
    """{name: matrix} of the scene's objects at a pose frame (None: the current frame), each moved by -shift; the
    file's scene back at its frame afterwards. Cached per frame."""
    if frame is None:
        return S['base']
    if frame in S['frames']:
        return S['frames'][frame]
    scene = bpy.context.scene
    f0, s0 = scene.frame_current, scene.frame_subframe
    to_bake = _translate(-S['shift'])
    got = {}
    try:
        fi = int(math.floor(frame))
        scene.frame_set(fi, subframe=float(frame - fi))
        for name in S['static']:
            o = bpy.data.objects.get(name)
            if o is not None:
                got[name] = to_bake @ o.matrix_world
    finally:
        scene.frame_set(f0, subframe=s0)
    S['frames'][frame] = got
    return got


def deforms(obj, frames):
    """Decision 34 as the AO's: the object's evaluated mesh differs between its poses (shape keys, an armature)."""
    scene = bpy.context.scene
    f0, s0 = scene.frame_current, scene.frame_subframe
    ref = core.evaluated_triangles(obj, bpy.context.evaluated_depsgraph_get())['co']
    try:
        for f in frames:
            fi = int(math.floor(f))
            scene.frame_set(fi, subframe=float(f - fi))
            co = core.evaluated_triangles(obj, bpy.context.evaluated_depsgraph_get())['co']
            if co.shape != ref.shape or not np.allclose(co, ref, rtol=0.0, atol=1e-6):
                return True
    finally:
        scene.frame_set(f0, subframe=s0)
    return False


def views_of(item, first):
    """The views of an LO item: per copy (a shared mesh) or the object, per pose frame (None: the current frame):
    dict(src: the object baked from, frame, copy, vis: the names shown, mat: the pieces' placement, most_lit).
    Returns (views, notes)."""
    shift = S['shift']
    inv_first = np.linalg.inv(np.array(first.matrix_world, dtype=np.float64))
    from_bake = np.eye(4)
    from_bake[:3, 3] = shift
    portals, decals = S['portals'], S['decals']
    sources = ([dict(object=c['object'], occluder_mode=c['occluder_mode'], occluders=c['occluders'],
                     poses=c.get('poses')) for c in item['copies']] if item.get('copies')
               else [dict(object=item['object'], occluder_mode=item['occluder_mode'], occluders=item['occluders'],
                          poses=item.get('poses'))])
    views, notes = [], []
    for ci, c in enumerate(sources):
        o = bpy.data.objects.get(c['object'])
        if o is None or o.type != 'MESH' or c['object'] not in S['static']:
            notes.append(f"{c['object']}: not in the baked file, left out")
            continue
        frames = list(c.get('poses') or ())
        if frames and deforms(o, frames):
            notes.append(f'{o.name}: its mesh deforms between poses: baked in the current frame')
            frames = []
        vis = {o.name} | set(portals)
        if c['occluder_mode'] != 'SELF':
            vis |= set(c['occluders']) | set(decals)
        for k, f in enumerate(frames or [None]):
            from mathutils import Matrix
            pl = placements(f)
            W_src = np.array(pl.get(o.name, S['base'][o.name]), dtype=np.float64)  # its world, moved by -shift
            # the pieces are in the first object's world space at the current frame, moved by -shift: back by +shift,
            # into the first's object space, then to the source's place at the frame (moved by -shift)
            M = W_src @ inv_first @ from_bake
            views.append(dict(src=o.name, frame=f, copy=ci, vis=vis, mat=Matrix(M.tolist()),
                              most_lit=len(frames) > 1, pose=k + 1, poses=max(1, len(frames))))
    return views, notes


def show_view(view):
    """The scene as the view sees it: the shown objects at the view's frame, the others hidden."""
    pl = placements(view['frame'])
    for name, t in S['static'].items():
        on = name in view['vis']
        t.hide_render = not on
        if on:
            t.matrix_world = pl.get(name, S['base'][name])


def reset_scene():
    for name, t in S['static'].items():
        t.hide_render = False
        t.matrix_world = S['base'][name]
    set_grey(False)


# ---------------------------------------------------------------------------------------------------------------------
# One bake call
# ---------------------------------------------------------------------------------------------------------------------

def bake_rgb(piece, img, px, seed, source, samples):
    """One Cycles DIFFUSE bake (direct and indirect, colour off), selected to active from `source` onto `piece` (its
    image pre-filled with -1, margin 0), in the LO scene. Returns the RGB (h, w, 3) float32, -1 where not baked."""
    scene = S['scene']
    view_layer = scene.view_layers[0]
    scene.cycles.samples = int(samples)
    scene.cycles.seed = int(seed)
    R.clear_image(img, px)
    S['piece_mat'].node_tree.nodes.active.image = img
    piece.data.materials.clear()
    piece.data.materials.append(S['piece_mat'])
    uv = piece.data.uv_layers['BAKE_UV']
    piece.data.uv_layers.active = uv
    uv.active_render = True
    for o in view_layer.objects:
        if o is not None:
            o.select_set(False, view_layer=view_layer)
    source.select_set(True, view_layer=view_layer)
    piece.select_set(True, view_layer=view_layer)
    view_layer.objects.active = piece
    rb = scene.render.bake
    rb.margin = 0
    rb.use_clear = False
    rb.use_selected_to_active = True
    rb.target = 'IMAGE_TEXTURES'
    sel = [source, piece]
    with bpy.context.temp_override(scene=scene, view_layer=view_layer, active_object=piece, object=piece,
                                   selected_objects=sel, selected_editable_objects=sel):
        bpy.ops.object.bake(type='DIFFUSE', pass_filter={'DIRECT', 'INDIRECT'}, margin=0,
                            margin_type='ADJACENT_FACES', use_clear=False, use_selected_to_active=True,
                            target='IMAGE_TEXTURES', cage_extrusion=core.EXTRUSION,
                            max_ray_distance=core.RAY_DISTANCE, use_cage=False)
    w, h = img.size
    img.pixels.foreach_get(px)
    return px.reshape(h, w, 4)[:, :, :3].copy()


def dump_inputs(name, pcs, view):
    """FSS_LO_BAKE_DUMP (tests, review of hand-off 7): what a view's Cycles calls are given, saved beside its values:
    each piece's arrays and placement (<name>.pc<part>.npz) and every object of the LO scene (<name>.scene.json: its
    name, whether it renders, its matrix and a hash of its vertices), so two bakes' inputs compare bit for bit."""
    import hashlib
    import json
    for part, pc in enumerate(pcs):
        if pc is not None:
            np.savez(os.path.join(DUMP, f"{name}.pc{part}.npz"), *[np.asarray(a) for a in pc],
                     mat=np.array(view['mat']))
    objs = []
    for o in S['scene'].objects:
        co = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get('co', co)
        objs.append(dict(name=o.name, render=not o.hide_render, matrix=[list(r) for r in o.matrix_world],
                         vertices=hashlib.sha256(co.tobytes()).hexdigest()))
    with open(os.path.join(DUMP, f"{name}.scene.json"), 'w', encoding='utf-8') as f:
        json.dump(objs, f)


def make_piece(name, positions, normals, uv, matrix):
    n = len(positions)
    me = R.build_mesh(name, positions.reshape(-1, 3), np.arange(n * 3).reshape(-1, 3), normals, uv)
    obj = bpy.data.objects.new(name, me)
    S['coll'].objects.link(obj)
    obj.hide_render = False
    obj.matrix_world = matrix
    R.set_ray_invisible(obj)
    return obj


def remove_objects(objs):
    for o in objs:
        if o is None or o.name not in bpy.data.objects:
            continue
        me = o.data
        bpy.data.objects.remove(o)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)
    S['scene'].view_layers[0].update()


def lum(rgb):
    return rgb @ REC709


# ---------------------------------------------------------------------------------------------------------------------
# FSS OptiX
# ---------------------------------------------------------------------------------------------------------------------

def native_module():
    """ao_bake_lo_native, loaded by file path like this module."""
    if 'mod' not in _NATIVE:
        import importlib.util
        import sys
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ao_bake_lo_native.py')
        spec = importlib.util.spec_from_file_location('_fss_ao_bake_lo_native', path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules['_fss_ao_bake_lo_native'] = mod
        spec.loader.exec_module(mod)
        _NATIVE['mod'] = mod
    return _NATIVE['mod']


def native_scene(bk):
    """The job's LO scene in the baker bk, sent once (again for another baker). Returns the object index."""
    import sys
    if S.get('native_baker') is bk:
        return S['native_index']
    nm = native_module()
    t0 = time.time()
    args, index, info = nm.scene_args(R, sys.modules[__name__], core)
    ready = bk.load_lo(**args)
    del args
    S.update(native_baker=bk, native_index=index, native_s=time.time() - t0)
    R.log(f"  LO scene for {R.native.NAME}: {info['objects']} objects, {info['triangles']} triangles "
          f"({ready['passable']} a ray may pass), {info['materials']} materials ({ready['direct']} direct, "
          f"{info['program']} program floats, {info['uv_maps']} UV maps, {info['attributes']} colour attributes), "
          f"{info['images']} images ({info['image_bytes'] / 2 ** 20:.0f} MB), {ready['bytes'] / 2 ** 20:.0f} MB sent; "
          f"exported in {info['seconds']:.1f} s, built in the baker in {ready['seconds']:.2f} s "
          f"({ready['gpu_bytes'] / 2 ** 20:.0f} MB on the GPU)")
    if info['defaults']:
        R.log('  LO scene: the Principled BSDF\'s own colour and alpha for '
              + '; '.join(f'{k} ({v})' for k, v in sorted(info['defaults'].items())))
    for note in info['notes']:
        R.log(f'  LO scene: {note}')
    return index


# ---------------------------------------------------------------------------------------------------------------------
# One master's LO and GI
# ---------------------------------------------------------------------------------------------------------------------

def lo_layout_of(item, key, mh, tri_src, pos, tris, cnm, uvpx, seam=None, poly=None):
    """The LO layout of an item: (m, kept, D, D_ao, frac). Bake panel decision 62 (hand-off 7): LO's own layout
    settings (item['layouts']['lo']; its density its own, px/cm or x Texture, not a fraction of the AO's), kept while
    the mesh and those settings are the stored layout's (a layout of 0.197.0 read by core.lo_recorded_layout); D_ao
    and frac None. The rule before it (core.LAYER_LAYOUTS off): the AO master's islands at its density / LO Density.
    m None: no face with UV area."""
    if core.LAYER_LAYOUTS:
        lay_s = R.item_layout(item, 'lo')
        if lay_s.get('method') == 'OBJECT_UV':
            lay_s = dict(core.LAYOUT_LEGACY, **{k: v for k, v in lay_s.items() if k != 'method'}, method='AUTO')
        D = core.layout_density(pos, tris, uvpx, lay_s)
        if D <= 0:
            return None, False, D, None, None
        m, kept = lo_layout(key, mh, tri_src, pos, tris, cnm, D, lay_s, seam=seam, poly=poly, own=True)
        return m, kept, D, None, None
    st = lo_set()
    old = R._index_entry(key)
    if old and old.get('mesh_hash') == mh and float(old.get('density') or 0) > 0:
        D_ao, lay_s = float(old['density']), core.recorded_layout(old)  # hand-off 1: the AO master's islands
    else:
        lay_s = R.item_layout(item)  # hand-off 1: the layout settings of a new AO master (decision 38's density)
        D_ao = core.layout_density(pos, tris, uvpx, lay_s)
    if D_ao <= 0:
        return None, False, D_ao, D_ao, None
    frac = int(st['density'])
    D = D_ao / frac
    m, kept = lo_layout(key, mh, tri_src, pos, tris, cnm, D, lay_s, seam=seam, poly=poly)
    return m, kept, D, D_ao, frac


def lo_record_layout(m, kept, old_lo):
    """The layout fields of an LO record: decision 62, its own (layout_own; a kept layout's recorded settings, a
    layout of 0.197.0 translated by core.lo_recorded_layout); before it, as hand-off 1 recorded them."""
    if core.LAYER_LAYOUTS:
        lay = core.lo_recorded_layout(old_lo) if (kept and old_lo) else m.get('layout')
        return dict(layout=lay, layout_own=True)
    return dict(layout=(old_lo or {}).get('layout') if kept and old_lo else m.get('layout'))


def lo_layout(key, mh, tri_src, pos, tris, cnm, D, s=None, seam=None, poly=None, own=False):
    """The LO layout: kept while the mesh, the LO density and the layout settings (bake panel redesign hand-off 1) are
    the stored layout's (built again at its density, or the stored islands when that differs, as the AO's decisions 81
    and 114); else a new one at density D (the AO master's islands: core.build_layout with the AO master's settings s
    at the LO density; an Object UV AO master's LO is laid out by Fold Unwrap). Returns (m, kept). Decision 62
    (own): LO's own settings s, kept while the mesh and the settings are the stored layout's (decision 81: whatever
    density the settings give now)."""
    s = dict(s or core.LAYOUT_LEGACY)
    if s.get('method') == 'OBJECT_UV':
        s = dict(core.LAYOUT_LEGACY, **{k: v for k, v in s.items() if k != 'method'})
        if core.LAYOUT_RULE:  # step 7: the rectangles by the FSS packer (the shelf only for the tests' recorded values)
            s.pop('packing', None)
    old = (R._index_entry(key) or {}).get('lo') or {}
    _img, mp, npz = core.master_paths(R.FOLDER, key, 'lo')
    lay = None
    if own:
        same = core.layout_key(core.lo_recorded_layout(old)) == core.layout_key(s)
    else:
        same = (abs(float(old.get('density') or 0.0) - D) <= 1e-9 * max(D, 1.0)
                and core.layout_key(core.recorded_layout(old)) == core.layout_key(s))
    if old.get('mesh_hash') == mh and same and os.path.isfile(mp) and os.path.isfile(npz):
        try:
            with np.load(npz) as z:
                lay = core._layout(z)
        except (OSError, ValueError, KeyError):
            lay = None
        if lay is not None and not np.array_equal(np.asarray(lay['tri_src'], np.int64), np.asarray(tri_src, np.int64)):
            lay = None
    if lay is not None:
        m = core.build_layout(pos, tris, cnm, float(lay['density']), s, seam=seam, poly=poly)
        if not core.same_layout(m, lay):
            return m, True
        try:
            return core.rebuild_layout(pos, tris, cnm, lay, s, seam=seam), True
        except ValueError as exc:
            R.log(f'    the LO layout could not be used ({exc}): a new layout')
    return core.build_layout(pos, tris, cnm, D, s, seam=seam, poly=poly), False


FLATTEN_WORDS = {'WHITE': 'White', 'MEAN': 'Mean', None: 'Off (as baked)'}  # decision 54, for the log


def record_flatten(item, obj, flat):
    """Light-occlusion journal decision 54: the Flatten LO the bake was asked for recorded in the master's entry, no
    rays (White; or an LO up to date whose use alone changed). Preview and Apply use what is recorded."""
    entry = R._index_entry(item['key'])
    if entry is None:  # no master yet (a moving part never baked): an entry of the record alone
        entry = dict(key=item['key'], kind=item['kind'], name=item['name'], object=obj.name, mesh=obj.data.name,
                     uv=item['uv'], schema=core.SCHEMA, baked_at=time.strftime('%Y-%m-%d %H:%M:%S'))
    entry['lo'] = dict(entry.get('lo') or {}, flatten=flat)
    R.update_index(entry)
    R.log(f"  {item['name']}: Flatten LO {FLATTEN_WORDS.get(flat, flat)} recorded (no rays)")
    return dict(status='baked', flatten_only=True, flatten=flat, layers=[])


def lo_item(item):
    """Bakes an LO item's groups (item['lo']: 'lo', 'gi'); a generator like the runner's bake_item. Decision 54: and
    records item['flatten']; with no group to trace, only that."""
    t0 = time.time()
    st = lo_set()
    groups = [g for g in core.LO_GROUPS if g in (item.get('lo') or ())]
    obj = bpy.data.objects.get(item['object'])
    if obj is None or obj.type != 'MESH':
        return dict(status='skipped', reason='object not in the baked file')
    flat = item.get('flatten')
    if not groups:  # decision 54: White, or the use alone changed
        return record_flatten(item, obj, flat)
    key = item['key']
    dg = bpy.context.evaluated_depsgraph_get()
    uv_name = item['uv']
    ev = core.evaluated_triangles(obj, dg, [uv_name])
    if uv_name not in ev['uv']:
        return dict(status='skipped', reason=f'no UV map {uv_name} in the baked file')
    mh = core.mesh_hash(ev)
    th = core.topo_hash(ev)  # bake decision 117
    sizes = item['tex_size']
    skip = set(item['skip_slots'])
    sel = np.array([(m_ not in skip) and (str(int(m_)) in sizes) for m_ in ev['mat'].tolist()], dtype=bool)
    tri_src = np.nonzero(sel)[0]
    if not len(tri_src):
        return dict(status='skipped', reason='no face of a texture set')
    pos_w, _ = core.to_world(ev)
    used = np.unique(ev['tris'][tri_src])
    shift_i = (pos_w[used].min(axis=0) + pos_w[used].max(axis=0)) / 2  # as the AO bake moves it
    pos, cn = core.to_world(ev, shift_i)
    tris, cnm = ev['tris'][tri_src], cn[tri_src]
    size = np.array([float(sizes[str(int(m_))]) for m_ in ev['mat'][tri_src]])
    uvpx = ev['uv'][uv_name][tri_src] * size[:, None, None]
    old = R._index_entry(key)
    seam, poly = core.tri_seams(ev, tri_src), ev['poly'][tri_src]
    if core.LAYER_LAYOUTS:
        d_from = "LO's own layout settings"  # decision 62
    elif old and old.get('mesh_hash') == mh and float(old.get('density') or 0) > 0:
        d_from = 'the AO master'
    else:
        d_from = 'the layout settings (no AO master of this mesh)'
    del ev, pos_w, cn
    tb = time.time()
    m, kept, D, D_ao, frac = lo_layout_of(item, key, mh, tri_src, pos, tris, cnm, uvpx, seam=seam, poly=poly)
    if m is None:
        return dict(status='skipped', reason='no face with UV area')
    t_build = time.time() - tb
    W, H = int(m['W']), int(m['H'])
    lo_scene()
    if obj.name not in S['static']:
        return dict(status='skipped', reason='object not in the LO scene')
    delta = shift_i - S['shift']  # the item's positions into the LO scene's space
    grey_mode = st['bounce'] == 'GREY'
    want_rgb = 'gi' in groups or not grey_mode
    want_y = 'lo' in groups and grey_mode
    kinds = (['lo_raw_r', 'lo_raw_g', 'lo_raw_b'] if want_rgb else []) + (['lo_raw_y'] if want_y else [])
    views, notes = views_of(item, obj)
    if not views:
        return dict(status='skipped', reason='; '.join(notes) or 'no view')
    combine = (item.get('combine') or 'AVERAGE') if item.get('copies') else None
    samples = int(st['samples'])
    ws0, _peak0 = core.process_memory()
    forced = int(R.JOB.get('tile_px') or 0)
    tile = forced or core.choose_tile(W, H, R.BUDGET, ws0 or 0, views=len(views))[0]
    bk = R.NATIVE['baker']  # FSS OptiX (decision 5), or None: Cycles
    baker = R.native.NAME if bk is not None else 'Cycles'
    if bk is not None:  # the baker's largest tile
        tile = core.fit_tile_pixels(W, H, tile, int(bk.ready['max_tile_pixels'] or 0))
    tiles = core.tile_grid(W, H, tile)
    n = len(tiles)
    R.log(f"  {item['name']}: {' and '.join(core.LO_NAMES[g] for g in groups)} by {baker}, LO master {W} x {H} px "
          f"({'its layout kept' if kept else 'a new layout'}; "
          + (f"{float(m['density']):.6g} px/m from {d_from}" if frac is None
             else f"1/{frac} of {D_ao:.6g} px/m from {d_from}") + "), tile "
          f"{tile} px, {n} tile(s); {len(views)} view(s)" + (f', copies {combine.lower()}' if combine else '')
          + (', poses Most Lit' if any(v['most_lit'] for v in views) else '')
          + f"; {samples} samples, {int(st['bounces'])} bounces, bounce surfaces "
          + (f"grey {float(st['grey']):g}" if grey_mode else 'their colour'))
    R.state.update(tile=0, n_tiles=n, size=[W, H], tile_px=int(tile), pose=0, n_poses=len(views))
    R.write_status()
    core_tris = m['core_tris']
    cuv = m['muv'][core_tris]
    ns = len(m['skirt_pos'])
    posj = pos + delta
    skirt_pos = m['skirt_pos'] + delta if ns else m['skirt_pos']
    times = dict(bake=0.0, denoise=0.0, split=0.0, trace=0.0, scene=0.0, target=0.0)
    done = [0]
    calls = [0]
    rays = [0]
    if bk is not None:  # the job's LO scene once, this master's target
        try:
            tn = time.time()
            index = native_scene(bk)
            times['scene'] = time.time() - tn
            tn = time.time()
            ta = native_module().target_args(
                __import__('sys').modules[__name__], index, item, views, m, posj, tris, cnm, skirt_pos, tri_src,
                want_rgb, want_y, combine, samples, core.SEEDS[0] + R.SEED_OFFSET, R.native.pieces)
            R.state.update(phase='')
            bk.job_info(R._run['i'] + 1, len(R.ITEMS), item['name'])
            ready = bk.load_lo_target(**ta)
            del ta
            times['target'] = time.time() - tn
            if KILL_BAKER and bk.proc is not None:  # tests: the baker ends during the master
                bk.proc.kill()
                bk.proc.wait()
        except Exception as exc:  # noqa: BLE001
            raise R.NativeFailed('its LO scene or target') from exc
        R.log(f"    {baker}: {ready['views']} view(s), {ready['core']} core and {ready['skirt']} skirt pieces, "
              f"{ready['portal_triangles']} portal triangles, {samples} samples, "
              f"{ready['gpu_bytes'] / 2 ** 20:.0f} MB on the GPU, in {times['target']:.2f} s")

    def native_values(i, rect):
        """The tile from FSS OptiX as view_values gives Cycles' (per piece (rgb, y, ok)); FSS_LO_BAKE_DUMP: each
        view's own values saved first (only_view). None when cancelled in the tile."""
        asked = [False]
        last = [time.time()]

        def on_progress(p):
            if not asked[0] and R.stop_asked():  # bake-panel journal decision 40: Pause too
                asked[0] = True
                bk.cancel_tile()
            if (p.get('views') or 1) > 1:
                R.state['pose'] = min(int(p['view']), int(p['views']))
            if time.time() - last[0] >= R.STATUS_EVERY_S:
                last[0] = time.time()
                R.write_status()

        def split4(X):
            ok = X[..., 0] > -0.5
            rgb = X[..., :3].astype(np.float64) if want_rgb else None
            y = X[..., 3].astype(np.float64) if want_y else None
            return rgb, y, ok
        try:
            if DUMP:
                os.makedirs(DUMP, exist_ok=True)
                for v in range(len(views)):
                    got = bk.lo_bake_tile(rect, tile=done[0], tiles=n, on_progress=on_progress, only_view=v + 1)
                    if got is None:
                        return None
                    for part, X in enumerate(got[:2]):
                        rgb, y, ok = split4(X)
                        if not ok.any():
                            continue
                        d = {}
                        if rgb is not None:
                            d['rgb'] = np.where(ok[..., None], rgb, -1.0)
                        if y is not None:
                            d['y'] = np.where(ok, y, -1.0)
                        np.savez(os.path.join(DUMP, f"{key}.t{i}.v{v}.p{part}.npz"), **d)
            got = bk.lo_bake_tile(rect, tile=done[0], tiles=n, on_progress=on_progress)
        except Exception as exc:  # noqa: BLE001
            raise R.NativeFailed(f'tile {done[0]} of {n}') from exc
        if got is None:
            return None
        A, B, td = got
        times['bake'] += td['seconds']
        times['trace'] += td['trace_s']
        rays[0] += int(td['rays'])
        return [split4(A), split4(B)]

    def view_values(pcs, i, img, px):
        """Per piece (core, skirt): (rgb, y) combined over the views (None where not wanted or no piece)."""
        out = []
        for part, pc in enumerate(pcs):
            out.append(None if pc is None else dict(acc_rgb=None, acc_y=None, acc_k=None, cnt=None))
        # per copy: its poses' Most Lit; then the copies combined
        cur = [None] * len(pcs)
        for v, view in enumerate(views):
            R.state.update(pose=v + 1)
            R.write_status()
            show_view(view)
            src = S['static'][view['src']]
            got = [dict() for _ in pcs]
            objs = []
            try:
                for part, pc in enumerate(pcs):
                    if pc is not None:
                        objs.append(make_piece(('FSS_LO_CORE', 'FSS_LO_SKIRT')[part], *pc, view['mat']))
                    else:
                        objs.append(None)
                for grey_pass, wanted in ((False, want_rgb), (True, want_y)):
                    if not wanted:
                        continue
                    set_grey(grey_pass)
                    for part, pc in enumerate(pcs):
                        if pc is None:
                            continue
                        seed = core.tile_seed(core.pose_seed(core.SEEDS[part] + R.SEED_OFFSET, v), i, n)
                        tb_ = time.time()
                        rgb = bake_rgb(objs[part], img, px, seed, src, samples)
                        times['bake'] += time.time() - tb_
                        calls[0] += 1
                        if grey_pass:
                            got[part]['y'] = np.where(rgb[..., 0] >= 0, lum(rgb.astype(np.float64)), -1.0)
                        else:
                            got[part]['rgb'] = rgb.astype(np.float64)
                set_grey(False)
            finally:
                remove_objects(objs)
            if DUMP:
                os.makedirs(DUMP, exist_ok=True)
                for part, g_ in enumerate(got):
                    if g_:
                        np.savez(os.path.join(DUMP, f"{key}.t{i}.v{v}.p{part}.npz"),
                                 **{k_: v_ for k_, v_ in g_.items()})
                dump_inputs(f"{key}.t{i}.v{v}", pcs, view)
            for part, g_ in enumerate(got):
                if not g_:
                    continue
                rgb, y = g_.get('rgb'), g_.get('y')
                ok = (rgb[..., 0] >= 0) if rgb is not None else (y >= 0)
                key_v = y if y is not None else lum(rgb)
                c = cur[part]
                if c is None:  # the copy's first view
                    cur[part] = c = dict(rgb=rgb, y=y, k=np.where(ok, key_v, -1.0), ok=ok.copy())
                else:  # its next pose: Most Lit, the colour taken along
                    take = ok & (~c['ok'] | (key_v > c['k']))
                    if rgb is not None:
                        c['rgb'][take] = rgb[take]
                    if y is not None:
                        c['y'][take] = y[take]
                    c['k'][take] = key_v[take]
                    c['ok'] |= ok
            if v == len(views) - 1 or views[v + 1]['copy'] != view['copy']:  # the copy's last view: fold it in
                for part, c in enumerate(cur):
                    if c is None:
                        continue
                    a = out[part]
                    ok = c['ok']
                    if a['cnt'] is None:
                        h_, w_ = ok.shape
                        a['acc_rgb'] = np.zeros((h_, w_, 3)) if want_rgb else None
                        a['acc_y'] = np.zeros((h_, w_)) if want_y else None
                        a['acc_k'] = np.full((h_, w_), -1.0)
                        a['cnt'] = np.zeros((h_, w_), np.int32)
                    if combine in ('LIGHTEST', 'DARKEST'):
                        better = c['k'] > a['acc_k'] if combine == 'LIGHTEST' else c['k'] < a['acc_k']
                        take = ok & ((a['cnt'] == 0) | better)
                        if want_rgb:
                            a['acc_rgb'][take] = c['rgb'][take]
                        if want_y:
                            a['acc_y'][take] = c['y'][take]
                        a['acc_k'][take] = c['k'][take]
                        a['cnt'][ok] = 1
                    else:  # the mean (one copy, or Average)
                        if want_rgb:
                            a['acc_rgb'][ok] += c['rgb'][ok]
                        if want_y:
                            a['acc_y'][ok] += c['y'][ok]
                        a['cnt'][ok] += 1
                cur = [None] * len(pcs)
            if v < len(views) - 1:
                yield done[0]
        res = []
        for a in out:
            if a is None or a['cnt'] is None:
                res.append(None)
                continue
            ok = a['cnt'] > 0
            d = np.maximum(a['cnt'], 1)
            rgb = np.where(ok[..., None], a['acc_rgb'] / d[..., None], -1.0) if want_rgb else None
            y = np.where(ok, a['acc_y'] / d, -1.0) if want_y else None
            res.append((rgb, y, ok))
        return res

    def bake_tile(i, rect, vals, baked):
        x0, y0, w, h = rect
        done[0] += 1
        R.state['tile'] = done[0]
        R.write_status()
        off = np.array([x0, y0], dtype=np.float64)
        wh = np.array([w, h], dtype=np.float64)
        csel = core.tris_in_window(cuv, x0, y0, w, h)
        ssel = core.tris_in_window(m['skirt_uv'], x0, y0, w, h) if ns else np.zeros(0, dtype=np.int64)
        if bk is not None and (len(csel) or len(ssel)):
            got = native_values(i, rect)
            if got is None:  # cancelled in the tile: the job stops as after a tile (step closes this master)
                if not R.stop_asked():  # the baker window's Cancel
                    with open(R.CANCEL, 'w', encoding='utf-8') as f:
                        f.write('cancel\n')
                while True:
                    yield done[0]
        if len(csel) or len(ssel):
            if bk is None:
                ct = core_tris[csel]
                pc = (posj[tris[ct]], cnm[ct], (cuv[csel] - off) / wh) if len(csel) else None
                ps = ((skirt_pos[ssel], m['skirt_n'][ssel], (m['skirt_uv'][ssel] - off) / wh) if len(ssel)
                      else None)
                img = R.new_float_image('FSS_LO_TILE', w, h)
                px = np.empty(w * h * 4, dtype=np.float32)
                try:
                    got = yield from view_values((pc, ps), i, img, px)
                finally:
                    S['piece_mat'].node_tree.nodes.active.image = None
                    bpy.data.images.remove(img)
                    del px
            A, B = got
            cm = A[2] if A is not None else np.zeros((h, w), bool)
            sm = np.zeros((h, w), bool)
            if B is not None:
                sm = (~cm) & B[2] & core.skirt_ok(m, x0, y0, w, h)
            for X, mask in ((A, cm), (B, sm)):
                if X is None or not mask.any():
                    continue
                rgb, y, _ok = X
                j = 0
                if want_rgb:
                    for c in range(3):
                        vals[j][mask] = core.quantize16(core.srgb_encode(rgb[..., c][mask]))
                        j += 1
                if want_y:
                    vals[j][mask] = core.quantize16(core.srgb_encode(y[mask]))
            for j in range(len(kinds)):
                baked[j] |= cm | sm
        yield done[0]

    writers, finished = [], False
    try:
        for j, k in enumerate(kinds):
            writers.append(core.ChannelWriter(R.FOLDER, key, k, W, H, threads=int(R.SET['threads']),
                                              map_mode=(None if j else ('check' if kept else 'write'))))
        tp = time.time()
        yield from core.bake_paged_multi(m, tile, len(kinds), bake_tile, [w_.write_rows for w_ in writers],
                                         threads=int(R.SET['threads']))
        t_compose = time.time() - tp - times['bake']
        for w_ in writers:
            w_.encode()
        meta = dict(schema=core.SCHEMA, key=key, kind=item['kind'], name=item['name'], object=obj.name,
                    mesh_hash=mh, layer='lo', density=float(D), fraction=frac, **core.method_settings())
        if not kept:  # a new LO layout: the LO and GI of the old one no longer fit
            R._remove_files([p for g in core.LO_GROUPS for p in core.lo_paths(R.FOLDER, key, g)])
        for w_ in writers:
            w_.commit(m, tri_src, meta)
        finished = True
    finally:
        reset_scene()
        if bk is not None and R.NATIVE['baker'] is bk:
            try:
                bk.release_lo_target()
            except Exception:  # noqa: BLE001
                pass
        if not finished:
            for w_ in writers:
                w_.abort()
    differs = writers[0].map_differs if kept else 0
    R.state.update(phase='Denoising', tile=0, n_tiles=0)
    R.write_status()
    try:
        td = time.time()
        dn = split(key, kinds, groups, grey_mode, cnm, times)
        times['denoise_split'] = time.time() - td
    finally:
        R.state.update(phase='')
        if not KEEP_RAW:
            R._remove_files([core.image_paths(R.FOLDER, key, k)[0] for k in core.LO_RAW])
    _ws, peak = core.process_memory()
    stamp = time.strftime('%Y-%m-%d %H:%M:%S')
    entry = R._index_entry(key)
    if entry is None:  # LO before any AO: an entry of the LO alone (the AO's grade is then missing)
        entry = dict(key=key, kind=item['kind'], name=item['name'], object=obj.name, mesh=obj.data.name, uv=uv_name,
                     schema=core.SCHEMA, baked_at=stamp)
    old_lo = entry.get('lo') or {}
    layers = dict(old_lo.get('layers') or {}) if kept else {}
    gb = 2 ** 30
    rec = dict(st)
    if rec.get('bounce') == 'SURFACE' and not S.get('grey_used'):
        rec['grey'] = None  # light-occlusion journal decision 25: no surface used the grey, so it does not grade
    # light-occlusion journal decision 47: the LO pose frames asked for (per copy), graded against the LO Poses
    pose_key = [list(c['poses']) if c.get('poses') else None for c in (item.get('copies') or [item])]
    pose_key = pose_key if any(k is not None for k in pose_key) else None
    for g in groups:
        layers[g] = dict(mesh_hash=mh, topo_hash=th, settings=dict(rec), baked_at=stamp, views=len(views),
                         combine=combine, poses=pose_key,
                         most_lit=any(v['most_lit'] for v in views), denoise=dn, portals=len(S['portals']),
                         decals=len(S['decals']), occluders=len(item['occluders']), baker=baker,
                         baker_version=bk.version if bk is not None else bpy.app.version_string,
                         baker_why=(R.NATIVE['why'] or None) if bk is None and R.BAKER != 'CYCLES' else None,
                         map_differs_px=int(differs))
    entry['lo'] = dict(W=W, H=H, density=float(D), ao_density=None if D_ao is None else float(D_ao), fraction=frac,
                       mesh_hash=mh, tris=int(len(tri_src)), islands=int(m['n_islands']), layers=layers,
                       **lo_record_layout(m, kept, (old or {}).get('lo')),  # hand-off 1; decision 62
                       times=dict(build_s=round(t_build, 3), bake_s=round(times['bake'], 3),
                                  **(dict(trace_s=round(times['trace'], 3), native_scene_s=round(times['scene'], 3),
                                          target_s=round(times['target'], 3)) if bk is not None else {}),
                                  compose_s=round(t_compose, 3), denoise_split_s=round(times['denoise_split'], 3),
                                  scene_s=round(S.get('seconds', 0.0), 3), total_s=round(time.time() - t0, 3)),
                       calls=int(calls[0]), tile=int(tile), n_tiles=int(n),
                       peak_working_set_gb=round(peak / gb, 3) if peak else None,
                       flatten=flat)  # decision 54: the Flatten LO this bake recorded
    R.update_index(entry)
    if kept and differs:
        R.log(f"  {item['name']}: {differs} px of the stored LO map differ from this bake's coverage")
    R.log(f"  {item['name']}: LO bake {times['bake']:.1f} s "
          + (f"by {baker} (trace {times['trace']:.1f} s, {rays[0] / 1e9:.2f} G rays)" if bk is not None
             else f"in {calls[0]} Cycles calls") + ", composed in "
          f"{t_compose:.2f} s, " + (f"denoised by OIDN ({dn['device']}) and split in {times['denoise_split']:.1f} s"
                                    if dn else f"split without denoise in {times['denoise_split']:.1f} s"))
    res = dict(status='baked', W=W, H=H, tile=int(tile), n_tiles=int(n), bake_s=round(times['bake'], 3),
               total_s=round(time.time() - t0, 3), baker=baker, layers=groups, n_poses=len(views),
               layout_kept=bool(kept), peak_working_set_gb=entry['lo']['peak_working_set_gb'])
    if notes:
        res['note'] = '; '.join(notes)
        R.log(f"  {item['name']}: {res['note']}")
    return res


def split(key, kinds, groups, grey_mode, cnm, times):
    """The raw light denoised (OIDN, its islands isolated, as a colour and hdr; FSS_LO_BAKE_NO_DENOISE: not) and
    split into the LO and GI images of the groups. Returns the denoise's stats, or None without it."""
    first = core.load_master(R.FOLDER, key, kinds[0])
    if first is None:
        raise FileNotFoundError(f'{key}: the raw LO bake or its layout is missing')
    W, H = first['W'], first['H']
    raw = {kinds[0]: first['image']}
    for k in kinds[1:]:
        raw[k] = core.read_image(core.image_paths(R.FOLDER, key, k)[0])
    face = first['face_map']
    valid = face >= 0
    E = Y = None
    if 'lo_raw_r' in raw:
        E = np.stack([core.srgb_decode(raw[k].astype(np.float64) / 65535.0)
                      for k in ('lo_raw_r', 'lo_raw_g', 'lo_raw_b')], axis=-1).astype(np.float32)
    if 'lo_raw_y' in raw:
        Y = core.srgb_decode(raw['lo_raw_y'].astype(np.float64) / 65535.0).astype(np.float32)
    del raw
    dn = None
    if not NO_DENOISE:
        t0 = time.time()
        lib, dev, used = core.oidn_device(R.SET.get('device', 'GPU'))
        try:
            island = first['island']
            n_islands = int(island.max()) + 1 if len(island) else 0
            CN = np.asarray(cnm, np.float32)
            band = max(64, core.OIDN_WINDOW_PX // max(W, 1) - 2 * core.OIDN_HALO)
            nb = -(-H // band)
            outE = E.copy() if E is not None else None
            outY = Y.copy() if Y is not None else None
            groups_n = 0
            for i, top in enumerate(range(0, H, band)):
                y1 = H - top
                y0 = max(0, y1 - band)
                wa, wb = max(0, y0 - core.OIDN_HALO), min(H, y1 + core.OIDN_HALO)
                ys = np.arange(wa, wb)
                fw = face[wa:wb]
                vw = fw >= 0
                r = slice(y0 - wa, y1 - wa)
                if not vw[r].any():
                    continue
                _none, NRM = core._dn_geometry(fw, ys, first['muv'], None, CN)
                isl = np.where(vw, island[np.maximum(fw, 0)], -1)
                for src, dst in ((E, outE), (Y, outY)):
                    if src is None:
                        continue
                    res, g = core.oidn_isolated(lib, dev, src[wa:wb], NRM, isl, n_islands, hdr=True)
                    groups_n = max(groups_n, g)
                    ok = vw[r]
                    blk = dst[y0:y1]
                    blk[ok] = np.clip(res[r][ok], 0.0, 1.0)
                R.state.update(tile=i + 1, n_tiles=nb)
                R.write_status()
        finally:
            lib.oidnReleaseDevice(dev)
        dn = dict(method='OIDN', device=used, groups=groups_n, windows=nb, seconds=round(time.time() - t0, 2))
        if E is not None:
            dn['mean_change'] = round(float(np.abs(outE - E)[valid].mean()) if valid.any() else 0.0, 6)
        E, Y = outE, outY
    ts = time.time()
    out = {}
    if 'lo' in groups:
        LO = Y if (grey_mode and Y is not None) else lum(E.astype(np.float64))
        out['lo'] = np.clip(LO, 0.0, 1.0)
    if 'gi' in groups:
        Ed = E.astype(np.float64)
        L = lum(Ed)
        mx = Ed.max(axis=-1)
        lit = (L >= LIT) & (mx > 0)
        tint = np.where(lit[..., None], Ed / np.maximum(mx, 1e-30)[..., None], 1.0)
        for c, k in enumerate(core.LO_KINDS['gi']):
            out[k] = np.clip(tint[..., c], 0.0, 1.0)
    writers = []
    try:
        for k, arr in out.items():
            w_ = core.ChannelWriter(R.FOLDER, key, k, W, H, threads=int(R.SET['threads']))
            writers.append(w_)
            q = core.quantize16(arr)[::-1]  # file rows from the top
            for y in range(0, H, 256):
                w_.write_rows(np.ascontiguousarray(q[y:y + 256]), None)
            w_.encode()
        for w_ in writers:
            w_.commit()
    except BaseException:
        for w_ in writers:
            w_.abort()
        raise
    times['split'] = time.time() - ts
    return dn
