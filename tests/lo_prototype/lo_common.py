"""Shared helpers of the LO/GI prototype (journal 20261128.light-occlusion-gi-bake.md). Stand-alone: reads the FSS
tags and marks the way fss_blender_tools stores them, without importing the add-on (the file is opened with
--factory-startup, so the add-on's properties are read through bl_system_properties_get())."""

import re
import time

try:
    import bpy
except ImportError:  # analyze.py: plain Python with numpy
    bpy = None
import numpy as np

TAGS_KEY = 'fss_tags'
MARK_PROPS = ('fss_ao_no_occluder_tags', 'fss_ao_skip_bake_tags', 'fss_invisible_tags', 'fss_animated_tags',
              'fss_whole_tags', 'fss_no_texture_tags', 'fss_no_export_tags')
SKIP_CLASSES = ('DECAL', 'DECAL_EM', 'DECAL_FROST', 'DECAL_BLEND', 'GLASS', 'WNDSHIELD', 'INVIS', 'OCCLUDER')
MSFS_TYPES = {'msfs_decal': 'DECAL', 'msfs_geo_decal': 'DECAL', 'msfs_geo_decal_frosted': 'DECAL_FROST',
              'msfs_geo_decal_blendmasked': 'DECAL_BLEND', 'msfs_glass': 'GLASS', 'msfs_windshield': 'WNDSHIELD',
              'msfs_invisible': 'INVIS', 'msfs_environment_occluder': 'OCCLUDER'}
MSFS_TYPE_ORDER = ('NONE', 'msfs_standard', 'msfs_decal', 'msfs_geo_decal_frosted', 'msfs_windshield', 'msfs_porthole',
                   'msfs_glass', 'msfs_clearcoat', 'msfs_parallax_window', 'msfs_anisotropic', 'msfs_hair', 'msfs_sss',
                   'msfs_invisible', 'msfs_fake_terrain', 'msfs_fresnel_fade', 'msfs_environment_occluder',
                   'msfs_ghost', 'msfs_geo_decal_blendmasked', 'msfs_sail', 'msfs_propeller', 'msfs_tree',
                   'msfs_vegetation', 'msfs_tire')
APPLY_AO_GROUP = '.Apply AO Group'
LUM = np.array([0.2126, 0.7152, 0.0722], dtype=np.float64)


def log(msg):
    print(f'[lo] {time.strftime("%H:%M:%S")} {msg}', flush=True)


def get_tags(obj):
    v = obj.get(TAGS_KEY)
    if not isinstance(v, str):
        return []
    return [t for t in (p.strip() for p in v.split(';')) if t]


def sys_props(idb):
    try:
        return idb.bl_system_properties_get()
    except Exception:  # noqa: BLE001
        return None


def scene_marks(scene, prop):
    sp = sys_props(scene)
    v = sp.get(prop) if sp is not None else None
    if not isinstance(v, str):
        v = scene.get(prop, '')
    if not isinstance(v, str):
        return []
    return [t for t in (p.strip() for p in v.replace(',', ';').split(';')) if t]


def lod_mark(obj):
    v = obj.get('fss_lod_show_from', 0)
    return max(0, min(6, int(v))) if isinstance(v, (int, float)) else 0


def in_lod0(obj):
    while obj is not None:
        if lod_mark(obj) > 0:
            return False
        obj = obj.parent
    return True


def has_animation(idb):
    ad = getattr(idb, 'animation_data', None)
    if ad is None:
        return False
    return bool(ad.action) or any(len(t.strips) for t in ad.nla_tracks) or bool(len(ad.drivers))


def material_class(mat):
    """The skip class of a material (GLASS, WNDSHIELD, DECAL, INVIS, OCCLUDER ...) or '' (decision 23 names, then
    the exporter's MSFS material type)."""
    if mat is None:
        return ''
    base = re.sub(r'\.\d+$', '', mat.name.upper())
    for c in sorted(SKIP_CLASSES, key=len, reverse=True):
        if base == c or base.endswith('_' + c):
            return c
    sp = sys_props(mat)
    mtype = None
    if sp is not None and 'msfs_material_type' in sp:
        mtype = sp['msfs_material_type']
    elif 'msfs_material_type' in mat:
        mtype = mat['msfs_material_type']
    if isinstance(mtype, int):  # the enum's index (asobo_material_common.py: the order of the items is fixed)
        mtype = MSFS_TYPE_ORDER[mtype] if 0 <= mtype < len(MSFS_TYPE_ORDER) else ''
    if isinstance(mtype, str) and mtype not in ('', 'NONE'):
        return MSFS_TYPES.get(mtype, mtype)
    return ''


def lum(rgb):
    return np.tensordot(np.asarray(rgb, dtype=np.float64)[..., :3], LUM, axes=([-1], [0]))


# ---------------------------------------------------------------------------------------------------------------------
# PNG writing (16-bit grey or RGB, 8-bit RGB); rows given bottom-up as in Blender images
# ---------------------------------------------------------------------------------------------------------------------

def _png_chunk(tag, data):
    import struct
    import zlib
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)


def write_png(path, arr, bits=16):
    """arr: (H, W) or (H, W, 3) floats in 0..1 (clipped), row 0 = bottom (Blender's convention)."""
    import struct
    import zlib
    a = np.clip(np.nan_to_num(np.asarray(arr, dtype=np.float64)), 0.0, 1.0)[::-1]
    h, w = a.shape[:2]
    ch = 1 if a.ndim == 2 else a.shape[2]
    color_type = {1: 0, 3: 2}[ch]
    q = np.round(a * 65535.0).astype('>u2') if bits == 16 else np.round(a * 255.0).astype(np.uint8)
    q = q.reshape(h, w * ch)
    raw = b''.join(b'\x00' + q[i].tobytes() for i in range(h))
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n')
        f.write(_png_chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, bits, color_type, 0, 0, 0)))
        f.write(_png_chunk(b'IDAT', zlib.compress(raw, 6)))
        f.write(_png_chunk(b'IEND', b''))


# ---------------------------------------------------------------------------------------------------------------------
# Cycles
# ---------------------------------------------------------------------------------------------------------------------

def setup_cycles(scene, samples=64, seed=1, diffuse_bounces=4):
    """Cycles for the bakes: GPU (OptiX, else CUDA) when offered, else the CPU with 12 threads. Returns the device."""
    scene.render.engine = 'CYCLES'
    cy = scene.cycles
    cy.use_denoising = False
    cy.use_adaptive_sampling = False
    cy.use_animated_seed = False
    cy.samples = samples
    cy.seed = seed
    cy.sample_clamp_direct = 0.0
    cy.sample_clamp_indirect = 0.0
    cy.max_bounces = 64
    cy.diffuse_bounces = diffuse_bounces
    cy.glossy_bounces = 0
    cy.transmission_bounces = 0
    cy.volume_bounces = 0
    cy.transparent_max_bounces = 16
    cy.caustics_reflective = False
    cy.caustics_refractive = False
    scene.render.threads_mode = 'FIXED'
    scene.render.threads = 12
    cy.device = 'CPU'
    device = 'CPU (12 threads)'
    prefs = bpy.context.preferences.addons['cycles'].preferences
    for kind in ('OPTIX', 'CUDA'):
        try:
            prefs.compute_device_type = kind
        except TypeError:
            continue
        prefs.get_devices()
        gpus = [d for d in prefs.devices if d.type == kind]
        if gpus:
            for d in prefs.devices:
                d.use = d.type == kind
            cy.device = 'GPU'
            device = f'GPU {kind} ({", ".join(d.name for d in gpus)})'
            break
    else:
        prefs.compute_device_type = 'NONE'
    log(f'device {device}')
    return device


def set_world(scene, value):
    """The world a uniform colour `value` of strength 1 (0: black)."""
    w = scene.world or bpy.data.worlds.new('LO_WORLD')
    scene.world = w
    w.use_nodes = True
    nt = w.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new('ShaderNodeOutputWorld')
    bg = nt.nodes.new('ShaderNodeBackground')
    bg.inputs['Color'].default_value = (value, value, value, 1.0)
    bg.inputs['Strength'].default_value = 1.0
    nt.links.new(bg.outputs[0], out.inputs['Surface'])
    return w


def portal_material():
    """Decision 2, P1: white emission of strength 1 on the front side, black on the back side (Backfacing); only the
    front is sampled as a light."""
    mat = bpy.data.materials.get('LO_PORTAL')
    if mat is not None:
        return mat
    mat = bpy.data.materials.new('LO_PORTAL')
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    white = nt.nodes.new('ShaderNodeEmission')
    white.inputs['Color'].default_value = (1, 1, 1, 1)
    white.inputs['Strength'].default_value = 1.0
    black = nt.nodes.new('ShaderNodeEmission')
    black.inputs['Color'].default_value = (0, 0, 0, 1)
    black.inputs['Strength'].default_value = 0.0
    mix = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(geo.outputs['Backfacing'], mix.inputs[0])
    nt.links.new(white.outputs[0], mix.inputs[1])
    nt.links.new(black.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs['Surface'])
    try:
        mat.cycles.emission_sampling = 'FRONT'
    except (AttributeError, TypeError):
        pass
    return mat


def make_portal(name, me, coll):
    obj = bpy.data.objects.new(name, me)
    coll.objects.link(obj)
    me.materials.clear()
    me.materials.append(portal_material())
    obj.visible_camera = False
    return obj


def new_float_image(name, px):
    img = bpy.data.images.new(name, px, px, alpha=False, float_buffer=True, is_data=True)
    img.colorspace_settings.name = 'Non-Color'
    return img


def fill(img, value):
    w, h = img.size
    a = np.full(w * h * 4, value, dtype=np.float32)
    a[3::4] = 1.0
    img.pixels.foreach_set(a)


def read_rgb(img):
    w, h = img.size
    a = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(a)
    return a.reshape(h, w, 4)[:, :, :3].copy()


def bake(scene, objs, kind, passes=(), margin=0):
    """One Cycles bake of the objects (each into the active Image Texture node of its materials); kind: DIFFUSE or AO,
    passes: DIRECT and/or INDIRECT (colour off). Returns the seconds."""
    vl = scene.view_layers[0]
    for o in vl.objects:
        o.select_set(False, view_layer=vl)
    for o in objs:
        o.select_set(True, view_layer=vl)
    vl.objects.active = objs[0]
    kw = dict(type=kind, margin=margin, use_clear=False, use_selected_to_active=False, target='IMAGE_TEXTURES')
    if kind == 'DIFFUSE':
        kw['pass_filter'] = set(passes)
    t = time.time()
    with bpy.context.temp_override(scene=scene, view_layer=vl, active_object=objs[0], object=objs[0],
                                   selected_objects=list(objs), selected_editable_objects=list(objs)):
        bpy.ops.object.bake(**kw)
    return time.time() - t
