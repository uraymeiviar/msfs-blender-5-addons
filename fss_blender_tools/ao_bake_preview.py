"""Bake Preview (light-occlusion journal, decisions 14 and 15): a baked layer shown flat on the model, without changing
the file, the textures or the export.

- Preview Selected: every texture set that holds a selected object, the whole set (all its objects' faces with
  masters), whether or not the set is ticked for Apply. Nothing is written, so the tick and the targets' write checks
  do not apply. The layer (AO, Curvature, Albedo, Roughness, Metal, Emissive; LO, GI Tint, LO x AO and Albedo + GI
  (decision 16, P19); only those whose masters exist) and the resolution (512 to 4096) are scene settings
  (fss_ao_bake.preview_layer, preview_resolution).
- LO and GI (light-occlusion journal decision 16, P19): LO as stored (grey, no exposure); GI Tint as stored (the tint
  divided by its largest channel); LO x AO the product per texel of the two copies; Albedo + GI the albedo x (1 +
  strength x (tint - 1)) in linear, the tint = the stored GI / its luminance, strength the preview-only GI Strength
  (fss_ao_bake.preview_gi_strength). A composite's faces without a master of either layer are magenta.
- The copy is Apply's: ao_bake_apply.apply_set_steps with a PreviewTarget, which keeps the rows a new separate file of
  the preview's size would get (the AO and the curvature greyscale, albedo and emissive in colour, roughness and metal
  grey) in memory. So AO Strength, Soften, the padding and the blended edge texels are applied as Apply applies them,
  and no texture file is opened. Faces without a master of the layer are magenta.
- The image FSS_PREVIEW_<set>: a generated float image (never saved to a file) holding those values (16-bit steps /
  65535), bottom row first as Blender keeps pixels.
- The display, on the set's material: a UV Map node on the UV map Apply writes into (the active one of the set's
  objects), an Image Texture of the preview image, the sRGB decode (so the emission shows the file's values as the
  texture shows them under the Standard view transform) and an Emission shader, on two new Material Outputs (EEVEE and
  CYCLES). They are made the engines' outputs: the preview's EEVEE output is the active one, and another output of
  target EEVEE or CYCLES (the coat or anisotropy preview's) is set to target All while the preview is on, since an
  engine takes an output of its own target before an All one. The All output is not touched. What was active, and
  those targets, are recorded on the node tree (RESTORE) and restored on removal.
- Every added node carries the custom property TAG and a name starting NODE_PREFIX; the image carries TAG (the set's
  name) and the name PREFIX + set.
- Removal (hide_all): Preview Off; save_pre, shown again on save_post (data added in save_post is not saved); before
  every glTF export (merge.glTF2ExportUserExtension.pre_export_hook: the plain exporter and every export the MSFS
  multi-exporter runs, its material copies included), shown again by a timer once the export has finished (not in a
  background Blender, which runs no timers: there Update shows it again); load_post, for a file saved with
  leftovers. The pixels are kept in memory (_state['sets']), so showing again copies nothing.
The panel only reads; the operators change data.
"""

import json

import bpy
import numpy as np
from bpy.app.handlers import persistent

from . import ao_bake_apply as apply_mod
from . import ao_bake_store as store

PREFIX = 'FSS_PREVIEW_'
NODE_PREFIX = 'FSS Preview '
TAG = 'fss_ao_preview'
RESTORE = 'fss_ao_preview_restore'
MAGENTA = (65535, 0, 65535)  # faces without a master of the layer
OUTPUT = 'ShaderNodeOutputMaterial'
# (key, name, Apply's kind, number): the numbers keep a stored choice's meaning when the offered layers change; LO and
# GI follow (decision 14)
LAYERS = (('AO', 'AO', 'ao', 0), ('CURV', 'Curvature', 'curv', 1), ('ALBEDO', 'Albedo', 'albedo', 2),
          ('ROUGH', 'Roughness', 'rough', 3), ('METAL', 'Metal', 'metal', 4), ('EMIS', 'Emissive', 'emis', 5),
          ('LO', 'LO', 'lo', 6), ('GI', 'GI Tint', 'gi', 7), ('LO_AO', 'LO × AO', 'lo_ao', 8),
          ('ALBEDO_GI', 'Albedo + GI', 'albedo_gi', 9))
# P19: the layers made of two copies, per texel
COMPOSITES = {'LO_AO': ('LO', 'AO'), 'ALBEDO_GI': ('ALBEDO', 'GI')}
REC709 = np.array([0.2126, 0.7152, 0.0722])
KINDS = {key: kind for key, _n, kind, _i in LAYERS}
NAMES = {key: name for key, name, _k, _i in LAYERS}
LAYER_OF_GROUP = {kind: key for key, _n, kind, _i in LAYERS}
RESOLUTION_ITEMS = [(str(r), f'{r} px', f'The preview images are {r} x {r} px, whatever the textures\' size')
                    for r in (512, 1024, 2048, 4096)]

_state = dict(on=False, layer='', size=0, sets={}, notes=[], suspended='')
_layer_items = []  # Blender keeps no reference to a dynamic enum's strings: kept here


# ---------------------------------------------------------------------------------------------------------------------
# Layers
# ---------------------------------------------------------------------------------------------------------------------

def available_layers():
    """The layers some master of the last Refresh has (AO, Curvature, the channels), in LAYERS order."""
    have = set()
    for it in (store._state.get('items') or {}).values():
        if it.get('grade', 'MISSING') != 'MISSING' and not it.get('channels_only'):
            have.add('AO')
        if it.get('cm_grade') in ('UP_TO_DATE', 'WIDTH'):
            have.add('CURV')
        for g, grade in (it.get('ch_grades') or {}).items():
            if grade != 'MISSING' and g in LAYER_OF_GROUP:
                have.add(LAYER_OF_GROUP[g])
        for g, grade in (it.get('lo_grades') or {}).items():  # light-occlusion journal decision 16
            if grade != 'MISSING' and g in LAYER_OF_GROUP:
                have.add(LAYER_OF_GROUP[g])
        if len(have) == len(LAYERS) - len(COMPOSITES):
            break
    have |= {key for key, parts in COMPOSITES.items() if all(p in have for p in parts)}  # P19
    return [key for key, *_r in LAYERS if key in have]


def layer_items(self, context):
    """Preview Layer's choices: only the layers whose masters exist."""
    keys = available_layers()
    _layer_items[:] = [(key, NAMES[key], f'Show the {NAMES[key]} as Apply would write it', num)
                       for key, _n, _k, num in LAYERS if key in keys]
    if not _layer_items:
        _layer_items.append(('NONE', 'No Masters', 'No master of any layer in the last Refresh', 99))
    return _layer_items


def current_layer(settings):
    """The chosen layer, or the first one offered when the choice is not offered (None without masters)."""
    keys = available_layers()
    value = settings.preview_layer
    return value if value in keys else (keys[0] if keys else None)


# ---------------------------------------------------------------------------------------------------------------------
# The copy
# ---------------------------------------------------------------------------------------------------------------------

def set_uv(material):
    """(UV map name, note): the active UV map of the set's objects (the one Apply writes into, each item's first
    user as Apply takes it); with several names the most common one and a note."""
    counts = {}
    row = store._state['sets'].get(material.name) or {}
    for stem in row.get('items', ()):
        item = store._state['items'].get(stem) or {}
        for name in [item.get('object')] + list(item.get('users') or ()):
            obj = bpy.data.objects.get(name) if name else None
            if obj is None or obj.type != 'MESH' or obj.data is None:
                continue
            uv = obj.data.uv_layers.active.name if obj.data.uv_layers.active else item.get('uv')
            if uv:
                counts[uv] = counts.get(uv, 0) + 1
            break
    if not counts:
        return '', ''
    best = max(sorted(counts), key=lambda n: counts[n])
    note = (f"{material.name}: its objects' active UV maps differ ({', '.join(sorted(counts))}); shown on {best}"
            if len(counts) > 1 else '')
    return best, note


def _copy(context, material, kind, size, ctx_cache):
    """One layer's copy into a PreviewTarget: (rows uint16 (H, W, 3) the bottom row first, missing mask, report) or
    (None, None, report with its error)."""
    target = apply_mod.PreviewTarget(material, kind, size)
    rep = apply_mod._finish(apply_mod.apply_set_steps(context, material, kind=kind, ctx_cache=ctx_cache,
                                                      target=target))
    if rep.get('error'):
        return None, None, rep
    rows = target.rows[::-1]  # Blender's pixels: the bottom row first
    if rows.shape[2] == 1:
        rows = np.repeat(rows, 3, axis=2)
    return np.ascontiguousarray(rows), target.missing, rep


def composite(layer, parts, strength):
    """P19: LO x AO, the product per texel; Albedo + GI, albedo x (1 + strength x (tint - 1)) in linear with the
    tint = the stored GI / its luminance (neutral where it has none), sRGB-encoded again. parts: the copies' rows."""
    if layer == 'LO_AO':
        a, b = (p.astype(np.float64) / 65535.0 for p in parts)
        return np.rint(np.clip(a * b, 0.0, 1.0) * 65535.0).astype(np.uint16)
    alb = apply_mod.core.srgb_decode(parts[0].astype(np.float64) / 65535.0)
    g = parts[1].astype(np.float64) / 65535.0
    y = g @ REC709
    tint = np.where((y > 0)[..., None], g / np.maximum(y, 1e-30)[..., None], 1.0)
    out = apply_mod.core.srgb_encode(alb * (1.0 + float(strength) * (tint - 1.0)))
    return np.rint(np.clip(out, 0.0, 1.0) * 65535.0).astype(np.uint16)


def build(context, material, layer, size, ctx_cache=None):
    """The preview of one texture set: dict(rows=uint16 (H, W, 3), the bottom row first, magenta on faces without a
    master; missing (their pixel count), report, uv, note), or dict(error=...). A composite (P19) is made of its two
    layers' copies."""
    parts = COMPOSITES.get(layer, (layer,))
    row = store._state['sets'].get(material.name)
    if row is None:
        return dict(error='not in the last Refresh (press Refresh)')
    if any(KINDS[p] in ('ao', 'curv', 'lo', 'gi') for p in parts) and row.get('channels_only'):
        return dict(error='its objects skip the AO bake: no AO or curvature')  # auto-bake decision 110: no AO
    got = []
    for p in parts:
        rows, miss, rep = _copy(context, material, KINDS[p], size, ctx_cache)
        if rows is None:
            return dict(error=rep['error'])
        got.append((rows, miss, rep))
    rows, missing, rep = got[0]
    if len(got) > 1:  # P19: a composite; magenta where either layer has no master
        rows = composite(layer, [g[0] for g in got], context.scene.fss_ao_bake.preview_gi_strength)
        for _r, miss, _rep in got[1:]:
            missing = miss if missing is None else (missing if miss is None else missing | miss)
    n_missing = int(missing.sum()) if missing is not None else 0
    if n_missing:
        rows[missing] = MAGENTA
    uv, note = set_uv(material)
    return dict(rows=rows, missing=n_missing, report=rep, uv=uv, note=note)


# ---------------------------------------------------------------------------------------------------------------------
# The display
# ---------------------------------------------------------------------------------------------------------------------

def _tagged(id_or_node):
    return id_or_node.get(TAG) is not None


def tagged_images():
    return [i for i in bpy.data.images if _tagged(i) or (i.name.startswith(PREFIX) and i.source == 'GENERATED')]


def _image(material, rows):
    H, W = rows.shape[:2]
    image = bpy.data.images.new(PREFIX + material.name, W, H, alpha=True, float_buffer=True)
    image[TAG] = material.name
    image.colorspace_settings.name = 'Non-Color'  # the values as they are; the nodes decode the sRGB
    px = np.empty((H, W, 4), np.float32)
    px[..., :3] = rows / np.float32(65535.0)
    px[..., 3] = 1.0
    image.pixels.foreach_set(px.ravel())
    image.update()
    return image


def _socket(sockets, identifier):
    return next(s for s in sockets if s.identifier == identifier)


def _show(material, entry):
    """The preview's nodes on the material, its outputs made the engines'; the image made from entry['rows']."""
    nt = material.node_tree
    if nt is None or material.library:
        return False
    nodes, links = nt.nodes, nt.links
    outputs = [n for n in nodes if n.bl_idname == OUTPUT and not _tagged(n)]
    nt[RESTORE] = json.dumps(dict(active=[n.name for n in outputs if n.is_active_output],
                                  targets={n.name: n.target for n in outputs if n.target in ('EEVEE', 'CYCLES')}))
    image = _image(material, entry['rows'])
    x0 = max((n.location.x for n in nodes), default=0.0) + 400.0
    y0 = min((n.location.y for n in nodes), default=0.0) - 400.0
    frame = nodes.new('NodeFrame')
    frame.name = frame.label = NODE_PREFIX + 'Bake Preview'
    frame[TAG] = 1

    def add(name, type_name, dx, dy, operation=None):
        node = nodes.new(type_name)
        node.name = node.label = NODE_PREFIX + name
        node[TAG] = 1
        node.location = (x0 + dx, y0 + dy)
        node.parent = frame
        if operation is not None:
            node.operation = operation
        return node

    uv = add('UV', 'ShaderNodeUVMap', 0.0, 0.0)
    uv.uv_map = entry.get('uv') or ''
    tex = add('Image', 'ShaderNodeTexImage', 200.0, 0.0)
    tex.image = image
    tex.interpolation = 'Linear'
    tex.extension = 'EXTEND'
    links.new(uv.outputs[0], tex.inputs[0])
    colour = tex.outputs['Color']
    # the sRGB decode: c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ^ 2.4, per component
    lift = add('Decode Lift', 'ShaderNodeVectorMath', 500.0, 100.0, 'MULTIPLY_ADD')
    links.new(colour, lift.inputs[0])
    lift.inputs[1].default_value = (1.0 / 1.055,) * 3
    lift.inputs[2].default_value = (0.055 / 1.055,) * 3
    power = add('Decode Power', 'ShaderNodeVectorMath', 700.0, 100.0, 'POWER')
    links.new(lift.outputs[0], power.inputs[0])
    power.inputs[1].default_value = (2.4,) * 3
    low = add('Decode Low', 'ShaderNodeVectorMath', 700.0, -100.0, 'SCALE')
    links.new(colour, low.inputs[0])
    low.inputs['Scale'].default_value = 1.0 / 12.92
    above = add('Decode Above', 'ShaderNodeVectorMath', 500.0, -300.0, 'MULTIPLY_ADD')
    links.new(colour, above.inputs[0])
    above.inputs[1].default_value = (1.0,) * 3
    above.inputs[2].default_value = (-0.04045,) * 3
    sign = add('Decode Sign', 'ShaderNodeVectorMath', 700.0, -300.0, 'SIGN')
    links.new(above.outputs[0], sign.inputs[0])
    step = add('Decode Step', 'ShaderNodeVectorMath', 900.0, -300.0, 'MULTIPLY_ADD')
    links.new(sign.outputs[0], step.inputs[0])
    step.inputs[1].default_value = (0.5,) * 3
    step.inputs[2].default_value = (0.5,) * 3
    mix = add('Decode', 'ShaderNodeMix', 1100.0, 0.0)
    mix.data_type = 'VECTOR'
    mix.factor_mode = 'NON_UNIFORM'
    links.new(step.outputs[0], _socket(mix.inputs, 'Factor_Vector'))
    links.new(low.outputs[0], _socket(mix.inputs, 'A_Vector'))
    links.new(power.outputs[0], _socket(mix.inputs, 'B_Vector'))
    emission = add('Emission', 'ShaderNodeEmission', 1300.0, 0.0)
    emission.inputs['Strength'].default_value = 1.0
    links.new(_socket(mix.outputs, 'Result_Vector'), emission.inputs['Color'])
    made = {}
    for k, target in enumerate(('EEVEE', 'CYCLES')):
        out = add(f'{target.title()} Output', OUTPUT, 1500.0, -150.0 * k)
        out.target = target
        links.new(emission.outputs[0], out.inputs['Surface'])
        made[target] = out
    for n in outputs:  # an engine takes an output of its own target first: the others stand aside meanwhile
        if n.target in ('EEVEE', 'CYCLES'):
            n.target = 'ALL'
    made['EEVEE'].is_active_output = True
    return True


def _hide(material):
    """The preview's nodes removed from the material, its outputs' targets and active output as recorded; True when
    there was something."""
    nt = material.node_tree
    if nt is None or material.library:
        return False
    ours = [n for n in nt.nodes if _tagged(n) or n.name.startswith(NODE_PREFIX)]
    record = nt.get(RESTORE)
    if not ours and record is None:
        return False
    frames = [n for n in ours if n.bl_idname == 'NodeFrame']
    for n in ours:
        if n.bl_idname != 'NodeFrame':
            nt.nodes.remove(n)
    for n in frames:  # last: a frame's removal would move its children
        nt.nodes.remove(n)
    if record is not None:
        try:
            rec = json.loads(record)
        except (TypeError, ValueError):
            rec = {}
        for name, target in (rec.get('targets') or {}).items():
            n = nt.nodes.get(name)
            if n is not None and n.bl_idname == OUTPUT:
                n.target = target
        for name in rec.get('active') or ():
            n = nt.nodes.get(name)
            if n is not None and n.bl_idname == OUTPUT:
                n.is_active_output = True
        del nt[RESTORE]
    return True


def hide_all():
    """Every preview node, output change and image removed from the file (the multi-exporter's material copies too);
    the pixels stay in _state for showing again. Returns (materials, images) changed."""
    n_mat = sum(1 for m in bpy.data.materials if _hide(m))
    images = tagged_images()
    for image in images:
        bpy.data.images.remove(image)
    return n_mat, len(images)


def show_all():
    """The kept previews shown again (after a save or an export)."""
    for name, entry in _state['sets'].items():
        material = bpy.data.materials.get(name)
        if material is not None and 'rows' in entry:
            _hide(material)
            _show(material, entry)


def present():
    """Whether preview data is in the file now (an image of it)."""
    return bool(tagged_images())


def run(context, materials, layer, size):
    """The preview of these sets at this layer and size, replacing the one shown. Returns the report lines."""
    hide_all()
    _state.update(on=False, sets={}, notes=[], suspended='')
    lines, ctx_cache = [], {}
    for material in materials:
        entry = build(context, material, layer, size, ctx_cache)
        if entry.get('error'):
            lines.append(f"{material.name}: {entry['error']}")
            continue
        if not entry.get('uv'):
            lines.append(f'{material.name}: no UV map found')
            continue
        _show(material, entry)
        _state['sets'][material.name] = entry
        if entry['missing']:
            lines.append(f"{material.name}: {entry['missing']} px of faces without a {NAMES[layer]} master "
                         f"(magenta)")
        if entry['note']:
            lines.append(entry['note'])
    _state.update(on=bool(_state['sets']), layer=layer, size=int(size), notes=lines)
    return lines


# ---------------------------------------------------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------------------------------------------------

def _can_copy(cls, context):
    from . import ao_bake
    if not ao_bake._available(cls):
        return False
    return (context.mode == 'OBJECT' and store._state['refreshed'] is not None and ao_bake._apply_run['gen'] is None
            and not store.running())


def _report(op, lines, done):
    for line in lines:
        print('Bake Preview:', line)
    op.report({'WARNING'} if lines else {'INFO'}, f'Bake Preview: {done}' + (f'; {lines[0]}' if lines else ''))


class FSS_OT_AOPreview(bpy.types.Operator):
    bl_idname = 'fss.ao_preview'
    bl_label = 'Preview Selected'
    bl_description = ("Show the chosen layer flat on every texture set that holds a selected object, as Apply would "
                      "write it (faces without a master magenta). Nothing is written: saves and exports remove it")
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return _can_copy(cls, context)

    def execute(self, context):
        from . import ao_bake
        s = context.scene.fss_ao_bake
        layer = current_layer(s)
        if layer is None:
            self.report({'WARNING'}, 'Bake Preview: no master of any layer (bake, then Refresh)')
            return {'CANCELLED'}
        names = sorted(ao_bake.selected_sets(context) or ())
        materials = [bpy.data.materials[n] for n in names if n in bpy.data.materials]
        if not materials:
            self.report({'WARNING'}, 'Bake Preview: no texture set in the selection')
            return {'CANCELLED'}
        lines = run(context, materials, layer, int(s.preview_resolution))
        _report(self, lines, f"{NAMES[layer]} on {len(_state['sets'])} texture set(s)")
        ao_bake._redraw()
        return {'FINISHED'}


class FSS_OT_AOPreviewUpdate(bpy.types.Operator):
    bl_idname = 'fss.ao_preview_update'
    bl_label = 'Update'
    bl_description = ('Copy the previewed texture sets again (after a new bake), at the chosen layer and resolution')
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return _state['on'] and _can_copy(cls, context)

    def execute(self, context):
        from . import ao_bake
        s = context.scene.fss_ao_bake
        layer = current_layer(s)
        materials = [bpy.data.materials[n] for n in sorted(_state['sets']) if n in bpy.data.materials]
        if layer is None or not materials:
            self.report({'WARNING'}, 'Bake Preview: nothing to update')
            return {'CANCELLED'}
        lines = run(context, materials, layer, int(s.preview_resolution))
        _report(self, lines, f"{NAMES[layer]} on {len(_state['sets'])} texture set(s) updated")
        ao_bake._redraw()
        return {'FINISHED'}


class FSS_OT_AOPreviewOff(bpy.types.Operator):
    bl_idname = 'fss.ao_preview_off'
    bl_label = 'Preview Off'
    bl_description = "Remove the preview: its nodes and images, the materials' outputs as they were"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return _state['on'] or present()

    def execute(self, context):
        from . import ao_bake
        n_mat, n_img = hide_all()
        _state.update(on=False, sets={}, notes=[], suspended='')
        self.report({'INFO'}, f'Bake Preview: off ({n_mat} material(s), {n_img} image(s))')
        ao_bake._redraw()
        return {'FINISHED'}


# ---------------------------------------------------------------------------------------------------------------------
# Panel (the Run section draws it; it only reads)
# ---------------------------------------------------------------------------------------------------------------------

def draw(layout, context):
    s = context.scene.fss_ao_bake
    box = layout.box()
    box.label(text='Preview', icon='HIDE_OFF')
    row = box.row(align=True)
    row.operator('fss.ao_preview', icon='SHADING_TEXTURE')
    row.operator('fss.ao_preview_off', icon='HIDE_ON')
    row = box.row(align=True)
    row.prop(s, 'preview_layer', text='')
    row.prop(s, 'preview_resolution', text='')
    if current_layer(s) == 'ALBEDO_GI':  # P19: preview only
        box.prop(s, 'preview_gi_strength')
    box.operator('fss.ao_preview_update', icon='FILE_REFRESH')
    if not _state['on']:
        return
    names = sorted(_state['sets'])
    shown = ', '.join(names[:4]) + (f' and {len(names) - 4} more' if len(names) > 4 else '')
    col = box.column(align=True)
    col.label(text=f"{NAMES.get(_state['layer'], _state['layer'])}, {_state['size']} px: {shown}", icon='INFO')
    if _state['suspended'] == 'export':
        col.label(text='Removed for the export: Update shows it again', icon='BLANK1')
    for line in _state['notes'][:4]:
        col.label(text=line, icon='BLANK1')
    if len(_state['notes']) > 4:
        col.label(text=f"and {len(_state['notes']) - 4} more", icon='BLANK1')


# ---------------------------------------------------------------------------------------------------------------------
# Handlers: nothing reaches a saved file or an export
# ---------------------------------------------------------------------------------------------------------------------

@persistent
def _save_pre(*_args):
    if not (_state['on'] or present()):
        return
    hide_all()
    if _state['on'] and not _state['suspended']:
        _state['suspended'] = 'save'


@persistent
def _save_post(*_args):
    if _state['suspended'] == 'save':
        _state['suspended'] = ''
        show_all()


@persistent
def _load_post(*_args):
    _state.update(on=False, layer='', size=0, sets={}, notes=[], suspended='')
    hide_all()  # a file saved with leftovers (an older version, a crash)


@persistent
def _undo_post(*_args):
    if _state['on'] and not _state['suspended'] and not present():  # undone past the preview
        _state.update(on=False, sets={}, notes=[])


def before_export():
    """Called first in fss_blender_tools' pre_export_hook (every glTF export): the preview removed, shown again once
    the export has finished (a timer; not in a background Blender)."""
    if not (_state['on'] or present()):
        return
    hide_all()
    if _state['on']:
        _state['suspended'] = 'export'
        if not bpy.app.background and not bpy.app.timers.is_registered(after_export):
            bpy.app.timers.register(after_export, first_interval=0.0)


def after_export():
    if _state['suspended'] == 'export':
        _state['suspended'] = ''
        show_all()
    return None


CLASSES = (FSS_OT_AOPreview, FSS_OT_AOPreviewUpdate, FSS_OT_AOPreviewOff)
HANDLERS = (('save_pre', _save_pre), ('save_post', _save_post), ('load_post', _load_post),
            ('undo_post', _undo_post), ('redo_post', _undo_post))


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    for kind, fn in HANDLERS:
        handlers = getattr(bpy.app.handlers, kind)
        if fn not in handlers:
            handlers.append(fn)


def unregister():
    for kind, fn in HANDLERS:
        handlers = getattr(bpy.app.handlers, kind)
        if fn in handlers:
            handlers.remove(fn)
    if bpy.app.timers.is_registered(after_export):
        bpy.app.timers.unregister(after_export)
    try:
        hide_all()
    except (AttributeError, RuntimeError):  # no data access in this context
        pass
    _state.update(on=False, layer='', size=0, sets={}, notes=[], suspended='')
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
