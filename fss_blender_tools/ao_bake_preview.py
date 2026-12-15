"""Bake Preview (light-occlusion journal, decisions 14 and 15): a baked layer shown flat on the model, without changing
the file, the textures or the export.

- Preview Selected (light-occlusion journal decision 56): the selected objects only; the other objects of their
  texture sets show their material as it is (the preview image's alpha 0 at their pixels: the preview's nodes mix in
  the material's own shader there, and with Full Material its own occlusion). Only the selected objects' masters are
  copied. Preview All: every texture set with masters of the layer, all its objects. Either whether or not the set is
  ticked for Apply. Nothing is written into the file, so the tick and the targets' write checks do not apply.
- The copies stored (decision 55, ao_bake_preview_files): each copy is kept in the bake folder's preview folder with a
  record of what each object's pixels were copied from (stem_sig: its master's files, its mesh, its object; and the
  settings the copy uses, settings_sig). A preview reads the stored copy and copies again only the objects whose
  record differs or that are not in it yet, into the stored pixels (Apply's per-object copy, P47: their old pixels,
  found by the owner map, cleared first); the result is stored again. A set whose every object changed, or with no
  usable stored copy, is copied whole. Update copies the shown sets whole again. The layer (AO, Curvature, Albedo, Roughness, Metal, Emissive; LO, the two LO and AO combinations,
  GI Tint and Albedo + GI (decision 16, P19, Session 14, decision 38); only those whose masters exist) and the
  resolution (512 to 4096) are scene settings
  (fss_ao_bake.preview_layer, preview_resolution).
- LO and GI (light-occlusion journal decision 16, P19): LO as stored (grey, no exposure); GI Tint as stored (the tint
  divided by its largest channel); Albedo + GI the albedo x (1 +
  strength x (tint - 1)) in linear, the tint = the stored GI / its luminance, strength the preview-only GI Strength
  (fss_ao_bake.preview_gi_strength). A composite's faces without a master of either layer are magenta.
- The LO and AO combinations (Session 14, clipped to 0..1; decision 38: these two; decision 39: Apply AO's
  Occlusion writes the same): B x AO + (1 - B) x LO*M (a weighted mix, B the AO's share) and AO x (B + (1 - B) x
  LO*M) (decision 33: B the floor the light lifts from), with M the mapping
  min(1, Level x (LO / Pivot) ^ Contrast) (decision 32; Level equal to the Pivot and Contrast 1: LO as baked) and B the
  Base (fss_ao_bake.preview_lo_level, preview_lo_contrast, preview_lo_pivot, preview_lo_base).
- Live layers (Session 15): the LO and AO combinations and Albedo + GI are computed by the material's nodes from their
  inputs, so the sliders change the view at once (each writes its Value node), and a switch between two LO and AO
  combinations or a change of the two checkboxes rebuilds the nodes from the kept copies (no copy). Their images hold
  the inputs: LO in red and AO in green; the albedo, and the stored GI in a second image (FSS_PREVIEW_<set> GI). Red
  is -1 (LO, GI) where either layer has no master: those faces are magenta. The nodes read the textures between
  texels and then combine, where Session 14 combined per texel.
- The checkboxes of the LO and AO combinations (Session 15), and of AO and LO (Session 16; LO shown as M(LO), AO as
  it is): x Albedo shows the result times the material's albedo (what
  feeds input 0 of its .Apply AO Group, the colour before the MSFS AO multiply; else what feeds the Principled BSDF's
  Base Color) in linear, flat; Full Material renders the material itself with the result as its occlusion: linked
  into input 1 (AO) of every .Apply AO Group node, input 2 (AO UV2) unlinked, the material's outputs untouched. The
  links replaced are recorded on the node tree (LINKS) and restored on removal. A material without that group shows
  the flat result. Faces without a master take the occlusion 1 there.
- The copy is Apply's: ao_bake_apply.apply_set_steps with a PreviewTarget, which keeps the rows a new separate file of
  the preview's size would get (the AO and the curvature greyscale, albedo and emissive in colour, roughness and metal
  grey) in memory. So AO Strength, Soften, the padding and the blended edge texels are applied as Apply applies them,
  and no texture file is opened. Faces without a master of the layer are magenta.
- The image FSS_PREVIEW_<set>: a generated float image (never saved to a file) holding those values (16-bit steps /
  65535), bottom row first as Blender keeps pixels (a live layer's: its inputs).
- The display, on the set's material: a UV Map node on the UV map Apply writes into (the active one of the set's
  objects), an Image Texture of the preview image, the sRGB decode (so the emission shows the file's values as the
  texture shows them under the Standard view transform) and an Emission shader, on two new Material Outputs (EEVEE and
  CYCLES). They are made the engines' outputs: the preview's EEVEE output is the active one, and another output of
  target EEVEE or CYCLES (the coat or anisotropy preview's) is set to target All while the preview is on, since an
  engine takes an output of its own target before an All one. The All output is not touched. What was active, and
  those targets, are recorded on the node tree (RESTORE) and restored on removal.
- Every added node carries the custom property TAG and a name starting NODE_PREFIX; the image carries TAG (the set's
  name) and the name PREFIX + set.
- No Update button (Session 16): while a preview is shown, a change of the layer (other than between two LO and AO
  combinations), of Preview Resolution, of an Apply setting the copy uses (AO Strength, Soften Sharp Edges and its
  Width, the paddings, Edge Filter, Curvature Width) and a finished bake copy the shown sets again by themselves
  (request_update: a timer 0.3 s after the last change, so a dragged slider copies once; at once in a background
  Blender, which runs no timers). While a copy cannot run (a bake or an Apply running, not Object Mode) it waits.
  The operator fss.ao_preview_update stays for scripts.
- Removal (hide_all): Preview Off; save_pre, shown again on save_post (data added in save_post is not saved); before
  every glTF export (merge.glTF2ExportUserExtension.pre_export_hook: the plain exporter and every export the MSFS
  multi-exporter runs, its material copies included), shown again by a timer once the export has finished (not in a
  background Blender, which runs no timers: there Update shows it again); load_post, for a file saved with
  leftovers. The copies stay referenced by _state['sets'], so showing again copies nothing (decision 67: the pictures
  are made again from them).
- The copies kept (decision 37): each layer's copy of a set (_copies, per set, Apply's kind and resolution) stays in
  memory while the preview is shown, so a layer that reuses one of the two copies of a combination only shows it.
  Never in the file. Only the copies the shown preview uses are kept; decision 67: Preview Off, Cancel and the bake's
  last step without a preview drop them (the next preview reads the copies stored in the bake folder). They are
  dropped by what makes the copy different: a setting the copy uses (on_copy_setting), a finished bake, a Refresh
  (its time is part of the key), a change of a mesh's own data (Session 37: its vertices, faces or UV maps against a
  fingerprint taken with the copy, checked on the depsgraph's update of that mesh; a modifier added, changed or
  evaluated again changes nothing, as a geometry-nodes modifier is when the preview changes its material's nodes),
  undo and redo, opening a file; Update copies again.
- While a copy runs, the panel shows "Preview is updating ..." in place of Preview Selected and Preview Off
  (Session 37), with its progress and Cancel (Session 40).
- The copy in steps (Session 40, decision 43): from a button (Preview Selected, Update) and for the automatic update
  in a window, the copy runs on a timer while Blender stays usable (start, _tick): the preview shown is removed at
  once, Blender's data is read between events, the masters are copied on worker threads (ao_bake_apply's
  COPY_WORKERS), the sets are shown once every copy is made. While it runs: Cancel and Preview Off stop it (no preview,
  no copy of its own kept); another Preview Selected starts anew; a change of the layer or of a setting the copy uses,
  a change of a mesh of its sets, Edit Mode, a Refresh, undo and redo cancel it and the automatic update makes it
  again (once in Object Mode); a bake or an Apply started, a file opened cancel it; a selection change, a save and an
  export leave it running (nothing of it is in the file). From a script and in a background Blender the copy runs at
  once, as before.
- The bake's last step (Session 41, decision 42): after an LO or GI bake, only the kept copies of the kinds it baked
  of the baked texture sets are dropped (drop_baked; the bake's own Refresh keeps a set it does not change), and the
  baked sets' copies of the kinds the Preview Layer needs (LO when it uses neither LO nor GI) are made at Preview
  Resolution (bake_copies: in steps in a window, its progress and Cancel in the bake's box); the bake reports done
  after it, then Run's Apply starts; with the preview on, its sets are shown again from the copies.
- Memory (decision 67): a set's pictures are made from its copies each time it is shown and only Blender's image
  holds them; a grey kind's copy is one channel. Preview Resolution Auto: each set at its Texture Size. Preview
  Depth (fss_ao_bake.preview_depth): 8-bit (a byte image), 16-bit (float, half float on the GPU and in Cycles), Float;
  Auto 8-bit when the layer's texture (DEPTH_SLOTS) is an 8-bit PNG, else 16-bit. The marks are values from 0 to 1
  (_values), so every depth holds them. A set without a master of the layer is a TINY px magenta picture, not copied.
The panel only reads; the operators change data.
"""

import hashlib
import json
import os
import threading
import time

import bpy
import numpy as np
from bpy.app.handlers import persistent

from . import ao_bake_apply as apply_mod
from . import ao_bake_preview_files as pfiles
from . import ao_bake_store as store

PREFIX = 'FSS_PREVIEW_'
NODE_PREFIX = 'FSS Preview '
TAG = 'fss_ao_preview'
RESTORE = 'fss_ao_preview_restore'
LINKS = 'fss_ao_preview_links'  # Session 15: the .Apply AO Group links Full Material replaced
APPLY_AO_GROUP = '.Apply AO Group'  # the MSFS material multiplies the base colour by the occlusion there
MAGENTA = (65535, 0, 65535)  # faces without a master of the layer
OUTPUT = 'ShaderNodeOutputMaterial'
# (key, name, Apply's kind, number): the numbers keep a stored choice's meaning when the offered layers change; LO and
# GI follow (decision 14)
LAYERS = (('AO', 'AO', 'ao', 0), ('CURV', 'Curvature', 'curv', 1), ('ALBEDO', 'Albedo', 'albedo', 2),
          ('ROUGH', 'Roughness', 'rough', 3), ('METAL', 'Metal', 'metal', 4), ('EMIS', 'Emissive', 'emis', 5),
          ('LO', 'LO', 'lo', 6), ('AO_LO_MIX', 'B × AO + (1-B) × LO*M', 'ao_lo_mix', 13),  # decision 38
          ('AO_BASE_LOM', 'AO × (B + (1-B) × LO*M)', 'ao_base_lom', 11),  # decision 33
          ('GI', 'GI Tint', 'gi', 7), ('ALBEDO_GI', 'Albedo + GI', 'albedo_gi', 9),
          ('NORMAL', 'Normal', 'normal', 14))  # bake panel hand-off 6: the object-space normal as 0.5 + 0.5 n
# the LO and AO combinations (P19, Session 14; decision 38: these two, 8 LO*M x AO, 10 LO*M + AO and 12 LO*M + (B x AO)
# gone, their numbers not used again): M the LO mapping, B the Base
LO_AO_LAYERS = ('AO_LO_MIX', 'AO_BASE_LOM')
LO_BASE_LAYERS = ('AO_LO_MIX', 'AO_BASE_LOM')
# P19: the layers made of two copies, per texel
COMPOSITES = dict({key: ('LO', 'AO') for key in LO_AO_LAYERS}, ALBEDO_GI=('ALBEDO', 'GI'))
INPUT_LAYERS = LO_AO_LAYERS + ('ALBEDO_GI',)  # Session 15: images of inputs, computed by the nodes
# Session 16: the layers with the x Albedo and Full Material checkboxes (AO and LO keep their images: their value in
# red, green and blue, magenta on faces without a master); LO and the combinations take M
OCCLUSION_LAYERS = ('AO', 'LO') + LO_AO_LAYERS
M_LAYERS = ('LO',) + LO_AO_LAYERS
LIVE = OCCLUSION_LAYERS + ('ALBEDO_GI',)  # Session 15 and 16: the Value nodes the sliders write
# Session 15: the Value nodes of the live layers and the settings they show
VALUES = (('Level', 'preview_lo_level'), ('Contrast', 'preview_lo_contrast'), ('Pivot', 'preview_lo_pivot'),
          ('Base', 'preview_lo_base'),
          ('GI Strength', 'preview_gi_strength'))
REC709 = np.array([0.2126, 0.7152, 0.0722])
KINDS = {key: kind for key, _n, kind, _i in LAYERS}
NAMES = {key: name for key, name, _k, _i in LAYERS}
LAYER_OF_GROUP = {kind: key for key, _n, kind, _i in LAYERS}
# decision 67: Auto, each set at its own Texture Size (numbers keep the stored choices' meaning)
RESOLUTION_ITEMS = ([('AUTO', 'Auto', "Each texture set's preview at its own Texture Size (the UV packing's), so it "
                      "shows every texel the texture has and no more", 4)]
                    + [(str(r), f'{r} px', f'The preview images are {r} x {r} px, whatever the textures\' size. Memory '
                        f'per texture set: about {r * r * 4 // 2 ** 20} MB at 8-bit, {r * r * 16 // 2 ** 20} MB at '
                        f'16-bit or Float', i) for i, r in enumerate((512, 1024, 2048, 4096))])
# decision 67: the preview image's depth in memory (Blender keeps an image as 8-bit or 32-bit float only)
DEPTH_ITEMS = [
    ('AUTO', 'Auto', "Each texture set at its layer's texture's depth: 8-bit when that file (the ORM's for AO, LO, "
     "roughness and metal; the base colour's for albedo and GI; the emissive's) is an 8-bit PNG, else 16-bit", 0),
    ('8', '8-bit', 'The preview as an 8-bit texture shows it: a quarter of the memory of 16-bit or Float, dark '
     'gradients in visible steps', 1),
    ('16', '16-bit', 'Float in memory (Blender has no 16-bit image), half float on the GPU and in Cycles: half the '
     'video memory of Float', 2),
    ('FLOAT', 'Float', '32-bit float in memory and on the GPU: the 16-bit values exactly; the most memory', 3)]
# decision 67: the flags in a picture's blue channel (LO and AO combinations) and the white LO's colour (LO layer):
# values from 0 to 1, so an 8-bit image holds them too
FLAG_WHITE, FLAG_MISSING = 0.5, 1.0
WHITE_RGB = (1.0, 1.0, 0.0)
TINY = 4  # decision 67: the side of a set's picture without a master of the layer (magenta on every face)

# need (decision 56): {set: [stems]} the objects Preview Selected shows, None for Preview All
_state = dict(on=False, layer='', size=0, sets={}, notes=[], suspended='', need=None)
# Decision 37: (set, Apply's kind, size) -> dict(rows, missing, rep, stamp), kept across Preview Off; _used: the keys
# of the run in progress
_copies = {}
_used = set()
_prints = {}  # Session 37: mesh name -> fingerprint of its own data when a kept copy of its set was made
_layer_items = []  # Blender keeps no reference to a dynamic enum's strings: kept here
# Session 40 (decision 43): the copy running while Blender stays usable: its steps (run_steps), the sets, layer and
# size it makes, its progress (0..1) and what it does, the Refresh it started from, the fingerprints of its sets'
# meshes when it started, and why it has to start again (a mesh changed)
_job = dict(gen=None, names=[], mats=[], layer='', size=0, done=0.0, what='', t0=0.0, stamp=None, prints={}, restart='',
            drawn=0.0, origin='', then=None, need=None)
_want = dict(names=None, need=None)  # Session 40: the sets a cancelled copy is made again for (the automatic update)
_print_cache = {}  # decision 55: mesh name -> _mesh_print, dropped when the depsgraph updates the mesh's geometry
COPY_SLICE_S = 0.03  # Session 40: the copy's work per timer step before Blender handles events again
COPY_TICK_S = 0.01  # Session 40: the time between two steps of the copy


# ---------------------------------------------------------------------------------------------------------------------
# Layers
# ---------------------------------------------------------------------------------------------------------------------

def _item_layers(it, have=None):
    """The layers an item of the last Refresh has a master of (AO, Curvature, the channels, LO, GI), into have."""
    have = set() if have is None else have
    if it.get('grade', 'MISSING') != 'MISSING' and not it.get('channels_only'):
        have.add('AO')
    if it.get('cm_grade') in ('UP_TO_DATE', 'WIDTH'):
        have.add('CURV')
    for g, grade in (it.get('ch_grades') or {}).items():
        if grade != 'MISSING' and g in LAYER_OF_GROUP:
            have.add(LAYER_OF_GROUP[g])
    if it.get('nm_grade', 'MISSING') != 'MISSING':  # bake panel hand-off 6
        have.add('NORMAL')
    # light-occlusion journal decision 16; decision 54: the baked LO's own grades (MISSING: no master)
    for g, grade in (it.get('lo_base') or it.get('lo_grades') or {}).items():
        if grade not in ('MISSING', 'WHITE') and g in LAYER_OF_GROUP:
            have.add(LAYER_OF_GROUP[g])
    return have


def available_layers():
    """The layers some master of the last Refresh has (AO, Curvature, the channels), in LAYERS order."""
    have = set()
    for it in (store._state.get('items') or {}).values():
        _item_layers(it, have)
        if len(have) == len(LAYERS) - len(COMPOSITES):
            break
    have |= {key for key, parts in COMPOSITES.items() if all(p in have for p in parts)}  # P19
    return [key for key, *_r in LAYERS if key in have]


def no_ao_kinds():
    """The layers a set of the material channels alone has none of (auto-bake decision 110): AO, LO and GI; its
    curvature it has (bake panel decision 25), except under the rule before decision 62 (the AO's layout)."""
    return ('ao', 'lo', 'gi') if store.core.LAYER_LAYOUTS else ('ao', 'curv', 'lo', 'gi')


def sets_with_layer(layer):
    """Decision 56 (Preview All): the texture sets of the last Refresh with a master of the layer (of a combination:
    of its LO or GI), sorted."""
    parts = COMPOSITES.get(layer, (layer,))
    key = next((q for q in parts if q in ('LO', 'GI')), parts[0])
    items = store._state.get('items') or {}
    out = []
    for name, row in (store._state.get('sets') or {}).items():
        if row.get('channels_only') and KINDS[key] in no_ao_kinds():
            continue
        if any(key in _item_layers(items.get(s) or {}) for s in row.get('items', ())):
            out.append(name)
    return sorted(out)


def sets_for_all(layer):
    """Preview All (light-occlusion journal decision 58): every texture set of the last Refresh (the Texture Target
    list) the layer applies to, with or without masters of it: a set without one shows magenta on all its faces. A set
    whose objects skip the AO bake (auto-bake decision 110) has no AO, LO or GI: left out of those (its curvature it
    has, bake panel decision 25)."""
    parts = COMPOSITES.get(layer, (layer,))
    no_ao = any(KINDS[p] in no_ao_kinds() for p in parts)
    return sorted(name for name, row in (store._state.get('sets') or {}).items()
                  if not (no_ao and row.get('channels_only')))


def selected_need(context):
    """Decision 56 (Preview Selected): {set: [stems]} of the selected objects' items, or None without a selection."""
    objs = list(getattr(context, 'selected_objects', None) or [])
    if not objs:
        return None
    stems = set(store.items_for_objects(objs))
    need = {}
    for name, row in (store._state.get('sets') or {}).items():
        mine = [s for s in row.get('items', ()) if s in stems]
        if mine:
            need[name] = mine
    return need


def layer_items(self, context):
    """Preview Layer's choices: only the layers whose masters exist."""
    keys = available_layers()
    _layer_items[:] = [(key, NAMES[key], f'Show the {NAMES[key]} as Apply would write it', num)
                       for key, _n, _k, num in LAYERS if key in keys]
    if not _layer_items:
        _layer_items.append(('NONE', 'No Masters', 'No master of any layer in the last Refresh', 99))
    return _layer_items


def stored_layer(settings):
    """The chosen layer's key as stored: read as a property, a choice not offered (its masters gone) prints a warning
    at every redraw."""
    group = settings.id_data.bl_system_properties_get()
    group = group.get('fss_ao_bake') if group is not None else None
    number = group.get('preview_layer', 0) if group is not None else 0
    return next((key for key, _n, _k, num in LAYERS if num == number), '')


def current_layer(settings):
    """The chosen layer, or the first one offered when the choice is not offered (None without masters)."""
    keys = available_layers()
    value = stored_layer(settings)
    return value if value in keys else (keys[0] if keys else None)


def size_setting(settings):
    """Preview Resolution: its pixels (int), or 'AUTO' (decision 67)."""
    value = settings.preview_resolution
    return value if value == 'AUTO' else int(value)


def set_size(material, size):
    """Decision 67: a set's preview size: Auto its Texture Size, else the setting's."""
    return int(store.texture_size(material)) if size == 'AUTO' else int(size)


def size_text(size):
    return 'Auto size' if size == 'AUTO' else f'{int(size)} px'


# decision 67: the texture slot whose file's depth Auto follows, per Apply's kind (the curvature has none: 16-bit)
DEPTH_SLOTS = {'ao': apply_mod.P_ORM, 'lo': apply_mod.P_ORM, 'rough': apply_mod.P_ORM, 'metal': apply_mod.P_ORM,
               'albedo': apply_mod.P_BASE, 'gi': apply_mod.P_BASE, 'emis': apply_mod.P_EMIS,
               'normal': 'msfs_normal_texture'}


def set_depth(material, layer, depth):
    """Decision 67: a set's picture depth ('8', '16' or 'FLOAT'); Auto: '8' when the layer's texture (its first part's,
    DEPTH_SLOTS) is an 8-bit PNG, else '16'. Reads only the file's header."""
    if depth != 'AUTO':
        return depth
    prop = DEPTH_SLOTS.get(layer_kinds(layer)[0]) if layer in KINDS else None
    image = getattr(material, prop, None) if prop else None
    info = apply_mod.texture_info(image)
    return '8' if info is not None and info[2] <= 8 else '16'


# ---------------------------------------------------------------------------------------------------------------------
# The copy
# ---------------------------------------------------------------------------------------------------------------------

def set_uv(material):
    """(UV map found, note). Light-occlusion journal decision 72: the Preview's images are read through each object's
    render UV map (the UV Map node left empty), as the material's own texture nodes and the export read them, so an
    object whose UV map has another name shows too. The note names the objects whose active UV map (the one Apply
    writes the texture through, each item's first user) is not their render UV map: there the texture is written in
    one layout and read in the other."""
    found = ''
    differ = []
    row = store._state['sets'].get(material.name) or {}
    for stem in row.get('items', ()):
        item = store._state['items'].get(stem) or {}
        for name in [item.get('object')] + list(item.get('users') or ()):
            obj = bpy.data.objects.get(name) if name else None
            if obj is None or obj.type != 'MESH' or obj.data is None:
                continue
            layers = obj.data.uv_layers
            active = layers.active.name if layers.active else ''
            render = next((u.name for u in layers if u.active_render), active)
            found = found or render or item.get('uv') or ''
            if active and render and active != render:
                differ.append(f'{obj.name} ({active}, render {render})')
            break
    note = ''
    if differ:
        more = f' and {len(differ) - 3} more' if len(differ) > 3 else ''
        note = (f"{material.name}: active UV map not the render one on {', '.join(sorted(differ)[:3])}{more}: Apply "
                f"writes through the active one, the preview and the export read the render one")
    return found, note


def _stamp():
    """What a kept copy was made from beyond its key: the Refresh (its time) and the bake folder."""
    return (store._state['refreshed'], store._state.get('folder'))


def copying():
    """Session 40: a copy runs in steps (Preview Selected, Update or the automatic update in a window)."""
    return _job['gen'] is not None


def updating():
    """Session 37: "Preview is updating ..." is shown; Session 40: while a copy runs."""
    return copying()


def _set_prints(names):
    """Session 40: the fingerprints of the meshes that hold these sets (a copy running checks them)."""
    out = {}
    for obj in bpy.data.objects:
        mesh = obj.data
        if (obj.type == 'MESH' and mesh is not None and mesh.name not in out
                and any(slot.material is not None and slot.material.name in names for slot in obj.material_slots)):
            out[mesh.name] = _mesh_print(mesh)
    return out


def _window_context():
    """A timer has no window: the first window's (None in a background Blender)."""
    wm = bpy.context.window_manager
    window = wm.windows[0] if wm is not None and len(getattr(wm, 'windows', ())) else None
    return bpy.context.temp_override(window=window) if window is not None else None


def start(materials, layer, size, gen=None, origin='preview', then=None, need=None):
    """Session 40 (decision 43): the preview of these sets made in steps on a timer while Blender stays usable:
    the preview shown is removed at once, the copies run (the masters' work on worker threads, Blender's data read
    here between events), the sets are shown when every copy is made. The Preview box shows "Preview is updating
    ..." with the progress and Cancel meanwhile. gen, origin 'bake' and then (Session 41, decision 42): the bake's
    last step (bake_steps) instead, then(lines) called when it ends, is cancelled or fails."""
    from . import ao_bake
    cancel_copy()
    names = [m.name for m in materials]
    _want.update(names=None, need=None)
    _job.update(gen=gen if gen is not None else run_steps(bpy.context, materials, layer, size, poll=0.0, need=need),
                names=names, mats=list(materials), layer=layer, size=size, done=0.0, what='Starting', t0=time.monotonic(),
                stamp=store._state['refreshed'], prints=_set_prints(set(names)), restart='', drawn=0.0,
                origin=origin, then=then, need=need)
    print(f"Bake Preview: copying {len(names)} texture set(s), {NAMES.get(layer, layer)}, {size_text(size)}"
          + (' (the bake\'s last step)' if origin == 'bake' else ''))
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    bpy.app.timers.register(_tick, first_interval=0.0)
    ao_bake._redraw(sidebar_only=True)


def cancel_copy(why=''):
    """Session 40: the copy running stopped (its workers finish the band they copy, its masters are closed); it
    leaves no preview and no copy of its own kept (copies it finished before stay kept). Returns the names of its
    sets ([] when none ran)."""
    from . import ao_bake
    gen = _job['gen']
    if gen is None:
        return []
    names, then = list(_job['names']), _job['then']
    _want['need'] = _job['need']
    _job.update(gen=None, mats=[], done=0.0, what='', prints={}, restart='', then=None, origin='', need=None)
    try:
        gen.close()
    finally:
        hide_all()  # nothing of it shown (run_steps shows only at its end)
        _state.update(on=False, sets={}, notes=[], suspended='', need=None)
        if why:
            print(f'Bake Preview: the copy cancelled ({why})')
        ao_bake._redraw(sidebar_only=True)
        if then is not None:  # Session 41: the bake's step cancelled; the masters stay baked
            then([f"the preview's copy cancelled ({why or 'Cancel'}); the masters are baked"])
    return names


def restart(why):
    """Session 40: the copy running cancelled and made again by the automatic update (0.3 s later, once it can
    run): a setting or the layer changed, a mesh of its sets changed, Edit Mode, undo, a Refresh. The bake's step
    (Session 41) is cancelled only: Preview Selected copies afterwards."""
    bake = _job['origin'] == 'bake'
    names = cancel_copy(why)
    if not names or bake:
        return
    _want['names'] = names  # _want['need'] set by cancel_copy
    if bpy.app.timers.is_registered(_auto_update):
        bpy.app.timers.unregister(_auto_update)
    bpy.app.timers.register(_auto_update, first_interval=0.3)


def _job_stop():
    """Session 40: why the copy running cannot go on now: ('restart', why) or ('cancel', why), else None."""
    from . import ao_bake
    if _job['restart']:
        return 'restart', _job['restart']
    if store.running() or ao_bake._apply_run['gen'] is not None:
        return 'cancel', 'a bake or an Apply started'
    if getattr(bpy.context, 'mode', 'OBJECT') != 'OBJECT':
        return 'restart', 'not in Object Mode'
    if store._state['refreshed'] != _job['stamp']:
        return 'restart', 'a Refresh'
    for m in _job['mats']:  # Session 42: a material replaced between two steps (an MSFS 2020 export swaps them)
        try:
            m.name
        except ReferenceError:
            return 'restart', "a texture set's material was replaced"
    return None


def _tick():
    """Session 40: a step of the copy running (COPY_SLICE_S of work), then Blender handles its events again."""
    from . import ao_bake
    gen = _job['gen']
    if gen is None:
        return None
    ctx = _window_context()
    try:
        if ctx is not None:
            ctx.__enter__()
        try:
            stop = _job_stop()
            if stop is not None:
                (restart if stop[0] == 'restart' else cancel_copy)(stop[1])
                return None
            t = time.monotonic()
            while True:  # until the slice is spent or the copy waits for its workers
                _job['done'], _job['what'], waiting = next(gen)
                if waiting or time.monotonic() - t > COPY_SLICE_S:
                    break
        finally:
            if ctx is not None:
                ctx.__exit__(None, None, None)
    except StopIteration as stop:
        lines = stop.value or []
        spent = time.monotonic() - _job['t0']
        then = _job['then']
        _job.update(gen=None, mats=[], done=0.0, what='', prints={}, restart='', then=None, origin='', need=None)
        print(f"Bake Preview: {NAMES.get(_state['layer'], _state['layer'])} on {len(_state['sets'])} texture set(s) "
              f"in {spent:.1f} s" if then is None else f"Bake Preview: the bake's copies made in {spent:.1f} s")
        for line in lines:
            print('Bake Preview:', line)
        if then is not None:
            then(lines)
        ao_bake._redraw()
        return None
    except ReferenceError as exc:  # Blender's data replaced under the copy (an export's hooks, undo): made again
        print(f'Bake Preview: the copy is made again ({exc})')
        restart("Blender's data was replaced")
        return None
    except Exception as exc:  # a timer's error stops it silently: say so
        import traceback
        traceback.print_exc()
        cancel_copy(f'{type(exc).__name__}: {exc}')
        _state['notes'] = [f'The copy failed ({type(exc).__name__}: {exc})']
        print(f'Bake Preview: the copy failed: {exc!r}')
        ao_bake._redraw()
        return None
    now = time.monotonic()
    if now - _job['drawn'] > 0.1:  # the progress drawn ten times a second
        _job['drawn'] = now
        ao_bake._redraw(sidebar_only=True)
    return COPY_TICK_S


def invalidate(*_args):
    """Decision 37: every kept copy dropped (the next preview copies again)."""
    _copies.clear()
    _prints.clear()


def _mesh_print(mesh):
    """Session 37: the mesh's own data (vertices, faces, UV maps), not what its modifiers make of it."""
    nv, nl = len(mesh.vertices), len(mesh.loops)
    h = hashlib.blake2b(f'{nv} {nl} {len(mesh.polygons)}'.encode(), digest_size=16)
    co = np.empty(nv * 3, np.float32)
    mesh.vertices.foreach_get('co', co)
    h.update(co.tobytes())
    lv = np.empty(nl, np.int32)
    mesh.loops.foreach_get('vertex_index', lv)
    h.update(lv.tobytes())
    uv = np.empty(nl * 2, np.float32)
    for layer in mesh.uv_layers:
        h.update(layer.name.encode())
        layer.data.foreach_get('uv', uv)
        h.update(uv.tobytes())
    return h.hexdigest()


def _cached_print(mesh):
    """Decision 55: _mesh_print, kept until the depsgraph updates the mesh's geometry (or undo, a file opened)."""
    got = _print_cache.get(mesh.name_full)
    if got is None:
        got = _print_cache[mesh.name_full] = _mesh_print(mesh)
    return got


def settings_sig(scene, kind):
    """Decision 55: the settings a copy of Apply's kind depends on (a stored copy made with others is copied again)."""
    s = scene.fss_ao_bake
    d = dict(code=pfiles.SCHEMA, edge_filter=s.edge_filter)
    if kind == 'curv':
        d.update(pad=int(s.curv_padding), width=round(float(s.curv_width), 9))
    elif kind == 'normal':  # bake panel hand-off 6: its padding; decision 81: its space (object: no key, as before)
        d.update(pad=int(s.normal_padding))
        if s.preview_normal_space == 'TANGENT':
            d.update(space='TANGENT')
    elif kind in apply_mod.core.CHANNEL_KINDS or kind in apply_mod.core.LO_KINDS:
        d.update(pad=apply_mod.channel_padding(scene, kind))
    else:  # the AO: its Padding, Strength and Soften Sharp Edges
        d.update(pad=int(s.padding), strength=round(float(s.ao_strength), 6), soften=bool(s.soften_edges),
                 soften_width=round(float(s.soften_width), 9) if s.soften_edges else None)
    return d


def _master_files(folder, stem, kind):
    """The files a copy of this kind reads of a master (its images, its layout's map and npz)."""
    core = apply_mod.core
    if kind in core.CHANNEL_KINDS:
        return core.channel_paths(folder, stem, kind, True) + list(  # bake panel decision 62: its own layout
            core.master_paths(folder, stem, core.CHANNEL_KINDS[kind][0])[1:])
    if kind == 'normal':  # bake panel hand-off 6, decision 62: its own layout
        return list(core.master_paths(folder, stem, 'normal'))
    if kind in core.LO_KINDS:
        return core.lo_paths(folder, stem, kind) + list(core.master_paths(folder, stem, 'lo')[1:])
    return list(core.master_paths(folder, stem, kind))


def _source_stem(stem, kind, folder):
    """Light-occlusion journal decision 57: the stem of the layout the copy reads this item's layer from."""
    core = apply_mod.core
    if kind in core.LO_KINDS or kind == 'normal':  # decision 62: the Normal has no older layouts
        return stem
    entry = store.read_index(folder).get('masters', {}).get(stem)
    aid, _rec = core.layer_source(folder, stem, entry, kind)
    return core.layout_stem(stem, aid)


def _shape_print(obj):
    """Light-occlusion journal decision 61: the object's scale and shape in the world, not where it stands or how it is
    turned. Apply's copy measures only distances on the object (the soften width in metres), so a moved or posed part
    gives the same copy and keeps its stored one. The Gram matrix of the world matrix's 3x3 part (it holds every length
    and angle) relative to its largest diagonal, that diagonal, and the determinant's sign (a mirror)."""
    m = np.array(obj.matrix_world, np.float64)[:3, :3]
    g = m.T @ m
    s = float(g.diagonal().max())
    rel = [round(float(v) / s, 4) + 0.0 for v in g.ravel()] if s > 0.0 else []  # + 0.0: no -0.0
    return [float(f'{s:.5g}'), rel, 1 if np.linalg.det(m) >= 0.0 else -1]


def stem_sig(stem, kind, folder):
    """Decision 55: what a copy of this item's pixels is made from, as a short hash: its master's files (name, size,
    time), the item's object, users, UV map, mesh hash and Flatten LO of the last Refresh, its object's own mesh
    (_mesh_print), scale and shape (_shape_print: not where it stands or how it is turned), material slots and active UV
    map. A stored copy of an item with another hash is copied again."""
    item = (store._state.get('items') or {}).get(stem) or {}
    parts = {k: item.get(k) for k in ('object', 'users', 'uv', 'mesh_hash', 'mover', 'channels_only')}
    if kind in apply_mod.core.LO_KINDS:
        parts['lo_flat'] = item.get('lo_flat')
    if kind in apply_mod.core.CHANNEL_KINDS:
        parts['grade'] = (item.get('ch_grades') or {}).get(kind)
    files = []
    for path in (_master_files(folder, _source_stem(stem, kind, folder), kind) if folder else ()):
        try:
            st = os.stat(path)
        except OSError:
            continue
        files.append((os.path.basename(path), st.st_size, st.st_mtime_ns))
    parts['files'] = files
    for name in [item.get('object')] + list(item.get('users') or ()):
        obj = bpy.data.objects.get(name) if name else None
        if obj is not None and obj.type == 'MESH' and obj.data is not None:
            # decision 62: every user's slots (a shared mesh's users may hold other materials)
            users = [bpy.data.objects.get(n) for n in [item.get('object')] + list(item.get('users') or ()) if n]
            parts.update(mesh=_cached_print(obj.data), shape=_shape_print(obj),
                         slots=[sl.material.name if sl.material else '' for sl in obj.material_slots],
                         user_slots=[[sl.material.name if sl.material else '' for sl in o.material_slots]
                                     for o in users if o is not None],
                         active_uv=obj.data.uv_layers.active.name if obj.data.uv_layers.active else '')
            break
    return hashlib.blake2b(json.dumps(parts, sort_keys=True, default=str).encode(), digest_size=12).hexdigest()


def _remember_meshes(material):
    """Session 37: the fingerprints of the meshes that hold this set, taken with its copy."""
    for obj in bpy.data.objects:
        mesh = obj.data
        if (obj.type == 'MESH' and mesh is not None and mesh.name not in _prints
                and any(slot.material == material for slot in obj.material_slots)):
            _prints[mesh.name] = _mesh_print(mesh)


def _threaded_as(what, fn, *args, poll=None):
    """_threaded with the steps ('stored_wait', 1, 1, what)."""
    sub = _threaded(fn, *args, poll=poll)
    while True:
        try:
            next(sub)
        except StopIteration as stop:
            return stop.value
        yield 'stored_wait', 1, 1, what


def _copy_steps(context, material, kind, size, ctx_cache, poll=None, need=None):
    """One layer's copy into a PreviewTarget, in steps (apply_set_steps': (phase, done, total, name); 'stored' and
    'stored_wait' while the stored copy is checked, read or written): returns (rows uint16 (H, W, 3) the bottom row
    first, missing mask, report) or (None, None, report with its error); the report's 'owner' (1 + the item's index in
    the set, per pixel), 'stems' (the set's items) and 'white_mask'. need (decision 56): the stems it must hold, None
    for every item of the set. Decision 37: a kept copy of the same set, kind, size and stamp that holds them is
    returned as it is (callers do not change it). Decision 55: else the kept or stored copy, the items whose stem_sig
    differs copied again into it, the result kept and stored. Session 40: a copy closed before its end keeps
    nothing. size: pixels or 'AUTO' (decision 67, the set's Texture Size). Decision 67: the rows of a grey kind
    (pfiles.GREY) are kept as one channel."""
    size = set_size(material, size)
    key = (material.name, kind, size)
    _used.add(key)
    row = store._state['sets'].get(material.name) or {}
    stems = list(row.get('items', ()))
    need = stems if need is None else [s for s in stems if s in set(need)]
    kept = _copies.get(key)
    if (kept is not None and kept['stamp'] == _stamp() and kept['stems'] == stems
            and all(s in kept['sigs'] for s in need)):
        return kept['rows'], kept['missing'], kept['rep']
    scene = context.scene
    threads = int(scene.fss_ao_bake.threads)
    folder = store.bake_folder()
    settings = settings_sig(scene, kind)
    sigs_now = {}
    for i, s in enumerate(need):  # Blender's data: this thread
        sigs_now[s] = stem_sig(s, kind, folder)
        if i % 32 == 31:
            yield 'stored', i + 1, len(need), 'checking the stored copy'
    file_kind = kind if settings.get('space') is None else f'{kind}_tangent'  # decision 81: a stored copy per space
    base_p = (pfiles.base_path(folder, material.name, file_kind, size)
              if folder and bpy.data.filepath and len(stems) <= pfiles.OWNER_MAX else None)
    have = None  # the copy to update: dict(rows, owner, missing, white, stems, sigs, source)
    if kept is not None and kept.get('settings') == settings:
        have = dict(rows=kept['rows'], owner=kept['rep']['owner'], missing=kept['missing'], white=kept['white'],
                    stems=kept['stems'], sigs=kept['sigs'], source='kept')
    elif base_p is not None:
        rec = pfiles.read_record(base_p)
        if (rec is not None and rec.get('settings') == settings and rec.get('size') == [int(size)] * 2
                and rec.get('kind') == kind):
            got = yield from _threaded_as('reading the stored copy', pfiles.read, base_p, rec, threads, poll=poll)
            if got is not None:
                have = dict(rows=got[0], owner=got[1], missing=got[2], white=got[3], stems=list(rec['stems']),
                            sigs=dict(rec.get('sigs') or {}), source='stored')
    stale = [s for s in need if have is None or have['sigs'].get(s) != sigs_now[s]]
    moved = have is not None and have['stems'] != stems
    if have is not None and set(stale) >= set(stems):  # every object changed: the whole set copied anew (exact)
        have = None
    owner0 = missing0 = white0 = None
    sigs = {}
    if have is not None:  # its owner indices to the set's items now; the stale and removed items' pixels cleared
        index = {s: i for i, s in enumerate(stems)}
        lut = np.zeros(len(have['stems']) + 1, np.uint16)
        drop = []
        for i, s in enumerate(have['stems']):
            if s in index and s not in stale:
                lut[i + 1] = index[s] + 1
            else:
                drop.append(i + 1)
        owner0 = lut[have['owner']]
        sigs = {s: v for s, v in have['sigs'].items() if s in index and s not in stale}
    if have is not None and not stale:  # nothing to copy: the kept or stored copy as it is
        rows, missing, white = have['rows'], have['missing'], have['white']
        rep = dict(kept['rep']) if have['source'] == 'kept' else dict(material=material.name, png='stored')
        rep.update(owner=owner0, stems=stems, white_mask=white if white is not None and white.any() else None,
                   stored=dict(source=have['source'], copied=0, of=len(need)))
        copied = []
    else:
        if have is not None:
            target = apply_mod.PreviewTarget(material, kind, size)
            blank = target.blank()
            held = have['rows']  # decision 67: a grey kind's one channel, the target's R = G = B
            base = (np.repeat(held[:, :, :1], blank.shape[2], axis=2) if held.shape[2] < blank.shape[2]
                    else held[:, :, :blank.shape[2]].copy())
            clear = np.isin(have['owner'], drop) if drop else None
            if clear is not None:
                base[clear] = blank[clear]
                missing0 = have['missing'] & ~clear
                white0 = have['white'] & ~clear
            else:
                missing0, white0 = have['missing'], have['white']
            del blank
            target = apply_mod.PreviewTarget(material, kind, size, base=base)
            copied = stale
            only = stale
        else:
            target = apply_mod.PreviewTarget(material, kind, size)
            copied = need
            only = None if len(need) == len(stems) else need
        gen = apply_mod.apply_set_steps(context, material, kind=kind, ctx_cache=ctx_cache, target=target, poll=poll,
                                        only=only)
        try:
            rep = yield from gen
        finally:
            gen.close()  # closed early (Cancel): its workers stopped, its masters closed
        if rep.get('error'):
            _copies.pop(key, None)
            return None, None, rep
        rows = target.rows[::-1]  # Blender's pixels: the bottom row first
        if kind in pfiles.GREY:  # decision 67: one channel kept (the AO's and the curvature's R = G = B)
            rows = rows[:, :, :1]
        rows = np.ascontiguousarray(rows)
        target.rows = None
        owner = target.owner
        missing = target.missing
        white = target.white if target.white is not None else np.zeros(missing.shape, bool)
        if owner0 is not None:
            owner = np.where(owner > 0, owner, owner0).astype(np.uint16)
            missing = (missing0 & ~target.written) | missing
            white = (white0 & ~target.written) | white
        sigs.update({s: sigs_now[s] for s in copied})
        rep.update(owner=owner, stems=stems, white_mask=white if white.any() else None,
                   stored=dict(source=have['source'] if have is not None else 'new', copied=len(copied), of=len(need)))
    _remember_meshes(material)  # Session 42: before the copy is kept (a material removed raises here: nothing kept)
    _copies[key] = dict(rows=rows, missing=missing, white=white, rep=rep, stamp=_stamp(), stems=stems, sigs=sigs,
                        settings=settings)
    if base_p is not None and rep.get('owner') is not None and (copied or moved):  # decision 55: stored
        record = dict(set=material.name, settings=settings, stems=stems, sigs=sigs)
        yield from _threaded_as('storing the copy', pfiles.write, base_p, kind, rows, rep['owner'], missing, white,
                                record, threads, poll=poll)
    return rows, missing, rep


def layer_kinds(layer):
    """Apply's kinds a layer is made of (two for a composite)."""
    return [KINDS[p] for p in COMPOSITES.get(layer, (layer,))]


def bake_kinds(layer):
    """Session 41 (decision 42): the kinds the bake's last step copies after an LO or GI bake: the Preview Layer's
    when it uses LO or GI (an LO and AO combination: LO and AO; Albedo + GI: the albedo and GI), else LO."""
    kinds = layer_kinds(layer) if layer else []
    return kinds if any(k in core_lo_kinds() for k in kinds) else ['lo']


def core_lo_kinds():
    return tuple(apply_mod.core.LO_KINDS)


def bake_steps(context, materials, kinds, size, poll=None):
    """Session 41 (decision 42): the bake's last step: the copies of these sets and kinds made at this size and kept
    (a kept copy is not made again), yielding (fraction done, what, waiting) as run_steps; then, with the preview on,
    its shown sets shown again from the copies (run_steps, copying what it still needs). Returns the report lines."""
    lines, ctx_cache, made = [], {}, set()
    n = max(len(materials) * len(kinds), 1)
    for i, material in enumerate(materials):
        for j, kind in enumerate(kinds):
            sub = _copy_steps(context, material, kind, size, ctx_cache, poll)
            p = i * len(kinds) + j
            try:
                while True:
                    try:
                        step = next(sub)
                    except StopIteration as stop:
                        rows, _miss, rep = stop.value
                        break
                    frac, text, waiting = _step_text(step, f'{material.name}, {kind.upper()}')
                    yield min(1.0, (p + frac) / n), text, waiting
            finally:
                sub.close()
            if rows is None:
                lines.append(f"{material.name}, {kind.upper()}: {rep['error']}")
            else:
                made.add((material.name, kind, set_size(material, size)))
    lines.append(f"the preview's copies made for {len(materials)} texture set(s) ({', '.join(k.upper() for k in kinds)}"
                 f", {size_text(size)})")
    shown = []
    if _state['on'] and not _state['suspended']:  # shown again from the copies
        shown = [bpy.data.materials[nm] for nm in sorted(_state['sets']) if nm in bpy.data.materials]
        layer, size_on = _state['layer'], _state['size']
        if shown and layer:
            lines += yield from run_steps(context, shown, layer, size_on, poll)
    if not (shown and _state['on']):  # decision 67: copies kept in memory only while a preview is shown
        invalidate()
    mb = sum(sum(a.nbytes for a in (c['rows'], c['missing']) if a is not None) for c in _copies.values()) / 2 ** 20
    lines.append(f"kept copies {len(_copies)}, {mb:.0f} MB")
    return lines


def bake_copies(materials, layer, size, then):
    """Session 41 (decision 42): the bake's last step after an LO or GI bake (bake_steps): in a window as a copy in
    steps (start, origin 'bake'; its progress and Cancel in the bake's box), in a background Blender at once.
    then(lines) when it has ended (also when cancelled or failed)."""
    kinds = bake_kinds(layer)
    if bpy.app.background or not len(getattr(bpy.context.window_manager, 'windows', ())):
        try:
            lines = apply_mod._finish(bake_steps(bpy.context, materials, kinds, size))
        except Exception as exc:  # the bake's report says it; the masters are baked
            lines = [f"the preview's copy failed ({type(exc).__name__}: {exc})"]
        then(lines)
        return
    start(materials, '+'.join(kinds), size, gen=bake_steps(bpy.context, materials, kinds, size, poll=0.0),
          origin='bake', then=then)


def drop_baked(baked):
    """Session 41 (decision 42): after a bake, only the kept copies of the kinds it baked ({stem: kinds}) of the
    texture sets that hold those stems are dropped; None (the bake's items not known): every kept copy."""
    if baked is None:
        invalidate()
        return
    by_set = {}
    for name, row in store._state['sets'].items():
        for stem in row.get('items', ()):
            if stem in baked:
                by_set.setdefault(name, set()).update(baked[stem])
    for key in [k for k in _copies if k[1] in by_set.get(k[0], ())]:
        del _copies[key]


_SIG_KEYS = ('name', 'object', 'users', 'uv', 'kind', 'surround_hash', 'mesh_hash', 'mover', 'channels_only')


def _set_sig(name):
    """Session 41: what a set's copy reads from the last Refresh (its items and theirs), as text; None without it."""
    row = store._state['sets'].get(name)
    if row is None:
        return None
    items = store._state['items']
    return json.dumps([[stem, {k: (items.get(stem) or {}).get(k) for k in _SIG_KEYS}] for stem in row.get('items', ())]
                      + [bool(row.get('channels_only'))], sort_keys=True, default=str)


def before_refresh():
    """Session 41: before the bake's Refresh: the kept copies' stamp and their sets' signatures."""
    return _stamp(), {key[0]: _set_sig(key[0]) for key in _copies}


def after_refresh(before):
    """Session 41 (decision 42: an LO bake keeps the AO copies): after the bake's Refresh, the kept copies of a set
    the Refresh did not change (the same items, objects, UV maps and hashes) take the new Refresh's stamp."""
    old, sigs = before
    new = _stamp()
    for key, kept in _copies.items():
        if kept['stamp'] == old and sigs.get(key[0]) is not None and sigs.get(key[0]) == _set_sig(key[0]):
            kept['stamp'] = new


def _step_text(step, name):
    """(fraction of the copy, text, waiting) of a copy's step (phase, done, total, what)."""
    phase, done, total, what = step
    if phase in ('stored', 'stored_wait'):  # decision 55: the stored copy checked, read or written
        return (0.95 if what == 'storing the copy' else 0.0), f'{name}: {what}', phase == 'stored_wait'
    if phase in ('master', 'wait'):
        return 0.9 * done / max(total, 1), f'{name}: master {min(int(done) + 1, total)} of {total}', phase == 'wait'
    return 0.9 + 0.1 * done / max(total, 1), f'{name}: rows', False


def build(context, material, layer, size, ctx_cache=None):
    """build_steps run to its end."""
    return apply_mod._finish(build_steps(context, material, layer, size, ctx_cache))


def _threaded(fn, *args, poll=None):
    """Session 40: fn(*args) on a thread while 'wait' steps are yielded (poll 0: a copy in steps), else here."""
    if poll != 0:
        return fn(*args)
    box = {}

    def run():
        try:
            box['value'] = fn(*args)
        except BaseException as exc:  # raised here
            box['error'] = exc
    th = threading.Thread(target=run, name='fss_preview', daemon=True)
    th.start()
    while th.is_alive():
        yield 'wait', 1, 1, 'images'
    if 'error' in box:
        raise box['error']
    return box['value']


def _native():
    """The C++ DLL for the images' passes over every texel (performance-pass journal), or None: numpy's."""
    nat = apply_mod.core.native_copy()
    return None if nat.unavailable() else nat


def _scaled(rows, scale, threads=0):
    """rows * scale (float32), on the Threads setting's threads in C++ when the DLL is loaded (the same floats)."""
    nat = _native()
    if nat is None or rows.dtype != np.uint16:
        return rows * scale
    return nat.preview_scale(rows, scale, threads)


def _grey3(rows, threads=0):
    """Decision 67: a grey kind's one channel as R = G = B (uint16 (H, W, 3)); three channels as they are."""
    if rows.shape[2] == 3:
        return rows
    nat = _native()
    return nat.preview_grey3(rows, threads) if nat is not None else np.repeat(rows[:, :, :1], 3, axis=2)


def _tiny_values(layer):
    """Decision 67: the pictures of a set without a master of the layer: TINY x TINY px, magenta on every face."""
    shape = (TINY, TINY, 3)
    if layer in LO_AO_LAYERS:
        px = np.zeros(shape, np.float32)
        px[..., 2] = FLAG_MISSING
        return [(px, None)]
    if layer == 'ALBEDO_GI':  # the GI's alpha 0: missing
        return [(np.ones(shape, np.float32), None), (np.zeros(shape, np.float32), np.zeros(shape[:2], bool))]
    return [(np.broadcast_to(np.array(MAGENTA, np.float32) / 65535.0, shape).copy(), None)]


def _values(entry, threads=0):
    """The pictures' values from the set's copies (decision 67: made each time the set is shown, never kept): a list of
    (float32 (H, W, 3) the bottom row first, alpha bool (H, W) or None for 1) (numpy and the C++ DLL only: a thread may
    run it). All values from 0 to 1, so an 8-bit picture holds them too:
    - a layer's own picture: its values, magenta on faces without a master; the LO layer's Flatten LO White texels
      (decision 49) WHITE_RGB (the nodes show 1);
    - the LO and AO combinations (Session 15): LO in red, AO in green, the flags in blue (FLAG_WHITE: the AO alone;
      FLAG_MISSING: magenta);
    - Albedo + GI: the albedo, and the stored GI whose alpha is 0 on faces without a master.
    The first picture's alpha: the shown objects' pixels (decision 56), None for all."""
    layer = entry['layer']
    if entry.get('tiny'):
        return _tiny_values(layer)
    got, missing, sel = entry['got'], entry['miss'], entry.get('alpha')
    any_miss = missing is not None and bool(missing.any())
    scale = np.float32(1.0 / 65535.0)
    white = (got[0][2] or {}).get('white_mask') if layer in M_LAYERS else None
    if layer in LO_AO_LAYERS:
        rows = got[0][0]
        px = np.zeros(rows.shape[:2] + (3,), np.float32)
        px[..., 0] = rows[..., 0] * scale
        px[..., 1] = got[1][0][..., 0] * scale
        if white is not None:
            px[white, 2] = FLAG_WHITE
        if any_miss:
            px[missing, 2] = FLAG_MISSING
        return [(px, sel)]
    if layer == 'ALBEDO_GI':
        return [(_scaled(_grey3(got[0][0], threads), scale, threads), sel),
                (_scaled(_grey3(got[1][0], threads), scale, threads), ~missing if any_miss else None)]
    rows = _grey3(got[0][0], threads)
    if any_miss:
        if rows is got[0][0]:
            rows = rows.copy()  # the kept copy unchanged
        rows[missing] = MAGENTA
    px = _scaled(rows, scale, threads)
    del rows
    if white is not None:  # decision 49: the LO layer
        px[white] = WHITE_RGB
    return [(px, sel)]


def _pixels(entry, threads=0):
    """The pictures' pixels (float32 (H, W, 4)), one picture at a time (a thread may run it)."""
    out = []
    for values, alpha in _values(entry, threads):
        out.append(_rgba(values, alpha, threads))
        del values
    return out


def build_steps(context, material, layer, size, ctx_cache=None, on_step=None, poll=None, need=None):
    """The preview of one texture set, in steps (Session 40; on_step(part, parts, step) turns each copy's step into
    what is yielded, else the step itself; poll as apply_set_steps'): dict(got=[(rows, missing, report)] its copies
    per part, miss (the faces without a master of any part, bool (H, W) or None), layer, missing (their pixel count),
    report, uv, note, alpha), or dict(error=...). Decision 67: the pictures are made from got when shown (_values),
    never kept; got holds the kept copies themselves (no memory of its own). A set without a master of the layer on
    any of its objects (Preview All, or every object shown): no copy, dict(tiny=True, ...) shown as a TINY picture.
    need (decision 56): the item stems shown, None for all; entry['alpha'] then marks their pixels (bool (H, W), None:
    every pixel)."""
    parts = COMPOSITES.get(layer, (layer,))
    row = store._state['sets'].get(material.name)
    if row is None:
        return dict(error='not in the last Refresh (press Refresh)')
    if any(KINDS[p] in no_ao_kinds() for p in parts) and row.get('channels_only'):
        return dict(error='its objects skip the AO bake: no AO')  # auto-bake decision 110: no AO
    stems = list(row.get('items', ()))
    if (need is None or set(need) >= set(stems)) and not _any_master(stems, parts):  # decision 67
        uv, note = set_uv(material)
        return dict(tiny=True, got=None, miss=None, layer=layer, missing=0, report={}, uv=uv, note=note, alpha=None)
    got = []
    for j, p in enumerate(parts):
        sub = _copy_steps(context, material, KINDS[p], size, ctx_cache, poll, need)
        try:
            while True:
                try:
                    step = next(sub)
                except StopIteration as stop:
                    rows, miss, rep = stop.value
                    break
                yield on_step(j, len(parts), step) if on_step is not None else step
        finally:
            sub.close()
        if rows is None:
            return dict(error=rep['error'])
        got.append((rows, miss, rep))
    rows, missing, rep = got[0]
    for _r, miss, _rep in got[1:]:  # P19: a composite; its faces without a master of either layer
        missing = miss if missing is None else (missing if miss is None else missing | miss)
    alpha = None
    stems = list(rep.get('stems') or ())
    if need is not None and stems and set(need) != set(stems):  # decision 56: the pixels of these objects
        idx = [i + 1 for i, s in enumerate(stems) if s in set(need)]
        alpha = np.zeros(rows.shape[:2], bool)
        for _r, _m, rp in got:
            if rp.get('owner') is not None:
                alpha |= np.isin(rp['owner'], idx)
    n_missing = int((missing & alpha).sum() if alpha is not None else missing.sum()) if missing is not None else 0
    uv, note = set_uv(material)
    return dict(got=got, miss=missing, layer=layer, missing=n_missing, report=rep, uv=uv, note=note, alpha=alpha)


def _lacks(item, part):
    """Decision 67: whether an item of the last Refresh has no master of the layer part (its faces magenta). LO and
    GI: their grade MISSING (WHITE is a master: Flatten LO White)."""
    kind = KINDS[part]
    if kind in ('lo', 'gi'):
        grades = item.get('lo_base') or item.get('lo_grades') or {}
        return grades.get(kind, 'MISSING') == 'MISSING'
    return part not in _item_layers(item)


def _any_master(stems, parts):
    """Decision 67: whether some item has a master of every part (a texel not magenta)."""
    items = store._state.get('items') or {}
    return any(not any(_lacks(items.get(s) or {}, p) for p in parts) for s in stems)


# ---------------------------------------------------------------------------------------------------------------------
# The display
# ---------------------------------------------------------------------------------------------------------------------

def _tagged(id_or_node):
    return id_or_node.get(TAG) is not None


def tagged_images():
    return [i for i in bpy.data.images if _tagged(i) or (i.name.startswith(PREFIX) and i.source == 'GENERATED')]


def _rgba(values, alpha=None, threads=0):
    """An image's pixels (float32 (H, W, 4)) from its values (numpy and the C++ DLL only: a thread may run it); alpha
    1, or (decision 56) 1 at the shown objects' pixels and 0 elsewhere."""
    nat = _native()
    if nat is not None and values.dtype == np.float32 and values.ndim == 3 and values.shape[2] == 3:
        return nat.preview_rgba(values, alpha, threads)
    H, W = values.shape[:2]
    px = np.empty((H, W, 4), np.float32)
    px[..., :3] = values
    px[..., 3] = 1.0 if alpha is None else alpha
    return px


def _image(material, px, suffix='', depth='FLOAT'):
    """The preview image of a picture's pixels (float32 (H, W, 4)). Decision 67: depth '8' a byte image, '16' a float
    one Blender gives the GPU and Cycles as half float, 'FLOAT' 32-bit everywhere."""
    H, W = px.shape[:2]
    image = bpy.data.images.new(PREFIX + material.name + suffix, W, H, alpha=True, float_buffer=depth != '8')
    image[TAG] = material.name
    image.colorspace_settings.name = 'Non-Color'  # the values as they are; the nodes decode the sRGB
    image.alpha_mode = 'CHANNEL_PACKED'  # decision 56: the alpha a mask, the colour not touched by it
    if depth != '8':
        image.use_half_precision = depth == '16'
    image.pixels.foreach_set(px.ravel())
    image.update()
    return image


def _socket(sockets, identifier):
    return next(s for s in sockets if s.identifier == identifier)


def _through_reroutes(sock):
    """The socket feeding `sock` past reroute nodes, or None when unlinked."""
    while sock is not None and sock.is_linked:
        link = sock.links[0]
        if link.from_node.type == 'REROUTE':
            sock = link.from_node.inputs[0]
            continue
        return link.from_socket
    return None


def _apply_ao_nodes(nt):
    """Session 15: the material's .Apply AO Group nodes (not the preview's)."""
    return [n for n in nt.nodes if n.type == 'GROUP' and not _tagged(n) and n.node_tree is not None
            and (n.node_tree.name == APPLY_AO_GROUP or n.node_tree.name.startswith(APPLY_AO_GROUP + '.'))]


def _albedo_source(nt):
    """Session 15: (socket, None) feeding the albedo before the MSFS AO multiply (input 0 of an .Apply AO Group),
    else what feeds the Principled BSDF's Base Color; (None, colour) when that input is unlinked; (None, None)
    without either."""
    groups = _apply_ao_nodes(nt)
    if groups:
        sock = groups[0].inputs[0]
    else:
        p = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED' and not _tagged(n)), None)
        if p is None:
            return None, None
        sock = p.inputs['Base Color']
    src = _through_reroutes(sock)
    return (src, None) if src is not None else (None, tuple(sock.default_value))


def _show(material, entry, pixels, depth='FLOAT'):
    """The preview's nodes on the material, its outputs made the engines'; its images made from the pictures' pixels
    (_pixels of the entry) at the depth (decision 67)."""
    nt = material.node_tree
    if nt is None or material.library:
        return False
    nodes, links = nt.nodes, nt.links
    outputs = [n for n in nodes if n.bl_idname == OUTPUT and not _tagged(n)]
    partial = entry.get('alpha') is not None  # decision 56: the other objects show the material as it is
    own_surface = {t: _engine_surface(outputs, t) for t in ('EEVEE', 'CYCLES')} if partial else {}
    nt[RESTORE] = json.dumps(dict(active=[n.name for n in outputs if n.is_active_output],
                                  targets={n.name: n.target for n in outputs if n.target in ('EEVEE', 'CYCLES')}))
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

    def math(name, op, a, b, dx, dy, clamp=False):
        node = add(name, 'ShaderNodeMath', dx, dy, op)
        node.use_clamp = clamp
        for sock, v in zip(node.inputs, (a, b)):
            if isinstance(v, (int, float)):
                sock.default_value = v
            else:
                links.new(v, sock)
        return node.outputs[0]

    def decode(colour, dx, dy, tag=''):
        """The sRGB decode: c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ^ 2.4, per component."""
        lift = add(f'Decode Lift{tag}', 'ShaderNodeVectorMath', dx, dy + 100.0, 'MULTIPLY_ADD')
        links.new(colour, lift.inputs[0])
        lift.inputs[1].default_value = (1.0 / 1.055,) * 3
        lift.inputs[2].default_value = (0.055 / 1.055,) * 3
        power = add(f'Decode Power{tag}', 'ShaderNodeVectorMath', dx + 200.0, dy + 100.0, 'POWER')
        links.new(lift.outputs[0], power.inputs[0])
        power.inputs[1].default_value = (2.4,) * 3
        low = add(f'Decode Low{tag}', 'ShaderNodeVectorMath', dx + 200.0, dy - 100.0, 'SCALE')
        links.new(colour, low.inputs[0])
        low.inputs['Scale'].default_value = 1.0 / 12.92
        above = add(f'Decode Above{tag}', 'ShaderNodeVectorMath', dx, dy - 300.0, 'MULTIPLY_ADD')
        links.new(colour, above.inputs[0])
        above.inputs[1].default_value = (1.0,) * 3
        above.inputs[2].default_value = (-0.04045,) * 3
        sign = add(f'Decode Sign{tag}', 'ShaderNodeVectorMath', dx + 200.0, dy - 300.0, 'SIGN')
        links.new(above.outputs[0], sign.inputs[0])
        step = add(f'Decode Step{tag}', 'ShaderNodeVectorMath', dx + 400.0, dy - 300.0, 'MULTIPLY_ADD')
        links.new(sign.outputs[0], step.inputs[0])
        step.inputs[1].default_value = (0.5,) * 3
        step.inputs[2].default_value = (0.5,) * 3
        mix = add(f'Decode{tag}', 'ShaderNodeMix', dx + 600.0, dy)
        mix.data_type = 'VECTOR'
        mix.factor_mode = 'NON_UNIFORM'
        links.new(step.outputs[0], _socket(mix.inputs, 'Factor_Vector'))
        links.new(low.outputs[0], _socket(mix.inputs, 'A_Vector'))
        links.new(power.outputs[0], _socket(mix.inputs, 'B_Vector'))
        return _socket(mix.outputs, 'Result_Vector')

    def magenta(colour, miss, dx, dy):
        """Magenta by the factor miss (1 on faces without a master)."""
        mix = add('Magenta', 'ShaderNodeMix', dx + 200.0, dy)
        mix.data_type = 'RGBA'
        links.new(miss, _socket(mix.inputs, 'Factor_Float'))
        links.new(colour, _socket(mix.inputs, 'A_Color'))
        _socket(mix.inputs, 'B_Color').default_value = (1.0, 0.0, 1.0, 1.0)
        return _socket(mix.outputs, 'Result_Color')

    layer = entry.get('layer')
    settings = bpy.context.scene.fss_ao_bake
    uv = add('UV', 'ShaderNodeUVMap', 0.0, 0.0)
    uv.uv_map = ''  # decision 72: each object's render UV map
    texs = []
    for k, px in enumerate(pixels):
        tex = add('Image' + (' GI' if k else ''), 'ShaderNodeTexImage', 200.0, -300.0 * k)
        tex.image = _image(material, px, ' GI' if k else '', depth)
        tex.interpolation = 'Linear'
        tex.extension = 'EXTEND'
        links.new(uv.outputs[0], tex.inputs[0])
        texs.append(tex)
    val = {}
    if layer in LIVE:  # Session 15: the Value nodes the sliders write
        for k, (name, prop) in enumerate(VALUES):
            node = add(name, 'ShaderNodeValue', 200.0, 400.0 + 120.0 * k)
            node.outputs[0].default_value = float(getattr(settings, prop))
            val[name] = node.outputs[0]
    full = False
    if layer in OCCLUSION_LAYERS:
        sep = add('Separate', 'ShaderNodeSeparateColor', 500.0, 0.0)
        links.new(texs[0].outputs['Color'], sep.inputs[0])
        lo, ao, flags = sep.outputs[0], sep.outputs[1], sep.outputs[2]
        if layer in ('AO', 'LO'):  # Session 16: the value in red, magenta (red 1, green 0) on faces without a master
            miss = math('Missing', 'SUBTRACT', lo, ao, 700.0, -200.0, clamp=True)
            # decision 67: Flatten LO White's texels yellow (red 1, blue 0): clamp(red - blue)
            white = math('White', 'SUBTRACT', lo, flags, 700.0, -400.0, clamp=True) if layer == 'LO' else None
        else:  # decision 67: blue FLAG_MISSING (1) magenta, FLAG_WHITE (0.5) the AO alone, 0 neither
            miss = math('Missing', 'MULTIPLY', math('Missing Offset', 'SUBTRACT', flags, 0.75, 500.0, -200.0), 4.0,
                        700.0, -200.0, clamp=True)
            white = math('White', 'ADD', math('White Scale', 'MULTIPLY', math(
                'White Abs', 'ABSOLUTE', math('White Offset', 'SUBTRACT', flags, FLAG_WHITE, 500.0, -400.0), 0.0,
                700.0, -400.0), -4.0, 900.0, -400.0), 1.5, 1100.0, -400.0, clamp=True)
        if layer in M_LAYERS:
            # decision 32: M = min(1, Level x (LO / Pivot) ^ Contrast)
            lom = math('M Level', 'MULTIPLY',
                       math('M Power', 'POWER', math('M Ratio', 'DIVIDE', lo, val['Pivot'], 700.0, 200.0),
                            val['Contrast'], 900.0, 200.0), val['Level'], 1100.0, 200.0, clamp=True)
        if layer == 'AO':
            v = lo
        elif layer == 'LO':
            v = lom
        elif layer == 'AO_BASE_LOM':  # decision 33: AO x (B + (1 - B) x M), the lit value from B to 1, never clipped
            rest = math('One Minus B', 'SUBTRACT', 1.0, val['Base'], 1300.0, 400.0)
            lift = math('B Plus Rest M', 'ADD', val['Base'], math('Rest Times M', 'MULTIPLY', rest, lom, 1500.0,
                                                                   300.0), 1700.0, 200.0)
            v = math('Result', 'MULTIPLY', ao, lift, 1900.0, 0.0, clamp=True)
        else:  # AO_LO_MIX, decision 38: B x AO + (1 - B) x M, a weighted mix (B the AO's share), at most 1
            rest = math('One Minus B', 'SUBTRACT', 1.0, val['Base'], 1300.0, 400.0)
            v = math('Result', 'ADD', math('B Times AO', 'MULTIPLY', val['Base'], ao, 1100.0, 200.0),
                     math('Rest Times M', 'MULTIPLY', rest, lom, 1500.0, 300.0), 1700.0, 0.0, clamp=True)
        if layer in M_LAYERS:  # decision 49: Flatten LO White: LO shows 1, the combinations the AO alone
            wmix = add('White Mix', 'ShaderNodeMix', 2100.0, -200.0)
            wmix.data_type = 'FLOAT'
            links.new(white, _socket(wmix.inputs, 'Factor_Float'))
            links.new(v, _socket(wmix.inputs, 'A_Float'))
            if layer == 'LO':
                _socket(wmix.inputs, 'B_Float').default_value = 1.0
            else:
                links.new(ao, _socket(wmix.inputs, 'B_Float'))
            v = _socket(wmix.outputs, 'Result_Float')
        groups = _apply_ao_nodes(nt) if settings.preview_lo_full else []
        if groups:  # Full Material: the result as the occlusion, 1 on faces without a master
            occ = add('Occlusion', 'ShaderNodeMix', 1500.0, 0.0)
            occ.data_type = 'FLOAT'
            links.new(miss, _socket(occ.inputs, 'Factor_Float'))
            links.new(v, _socket(occ.inputs, 'A_Float'))
            _socket(occ.inputs, 'B_Float').default_value = 1.0
            replaced = []
            shown_a = texs[0].outputs['Alpha'] if partial else None
            for gi, g in enumerate(groups):
                was = {}
                for i in (1, 2):
                    for ln in list(g.inputs[i].links):
                        replaced.append([g.name, i, ln.from_node.name, ln.from_socket.identifier])
                        was[i] = ln.from_socket
                        links.remove(ln)
                if shown_a is None:
                    links.new(_socket(occ.outputs, 'Result_Float'), g.inputs[1])
                    continue
                # decision 56: the material's own occlusion on the objects not shown
                for i, b in ((1, _socket(occ.outputs, 'Result_Float')), (2, 1.0)):
                    if i == 2 and i not in was:
                        continue
                    m = add(f'Not Shown {gi} {i}', 'ShaderNodeMix', 1700.0, -200.0 * (2 * gi + i))
                    m.data_type = 'FLOAT'
                    links.new(shown_a, _socket(m.inputs, 'Factor_Float'))
                    if i in was:
                        links.new(was[i], _socket(m.inputs, 'A_Float'))
                    else:
                        dv = g.inputs[i].default_value
                        _socket(m.inputs, 'A_Float').default_value = float(dv if isinstance(dv, float) else dv[0])
                    if isinstance(b, float):
                        _socket(m.inputs, 'B_Float').default_value = b
                    else:
                        links.new(b, _socket(m.inputs, 'B_Float'))
                    links.new(_socket(m.outputs, 'Result_Float'), g.inputs[i])
            nt[LINKS] = json.dumps(replaced)
            full = True
        elif settings.preview_lo_albedo:  # x Albedo: the result times the albedo, in linear
            src, colour = _albedo_source(nt)
            mul = add('Times Albedo', 'ShaderNodeVectorMath', 1500.0, 0.0, 'MULTIPLY')
            links.new(v, mul.inputs[0])
            if src is not None:
                links.new(src, mul.inputs[1])
            else:
                mul.inputs[1].default_value = tuple((colour or (1.0, 1.0, 1.0))[:3])
            shown = magenta(mul.outputs[0], miss, 1700.0, 0.0)  # magenta is the same decoded
        elif layer == 'AO':  # as before Session 16: the image as it is
            shown = decode(texs[0].outputs['Color'], 1500.0, 0.0)
        else:
            shown = decode(magenta(v, miss, 1500.0, 0.0), 1900.0, 0.0)
    elif layer == 'ALBEDO_GI':  # albedo x (1 + k x (tint - 1)) in linear, tint = GI / its luminance, clipped
        alb = decode(texs[0].outputs['Color'], 500.0, 600.0, ' Albedo')
        g = texs[1].outputs['Color']
        dot = add('Luminance', 'ShaderNodeVectorMath', 500.0, -300.0, 'DOT_PRODUCT')
        links.new(g, dot.inputs[0])
        dot.inputs[1].default_value = tuple(float(c) for c in REC709)
        y = _socket(dot.outputs, 'Value')
        div = add('Tint', 'ShaderNodeVectorMath', 900.0, -300.0, 'DIVIDE')
        links.new(g, div.inputs[0])
        links.new(math('Luminance Floor', 'MAXIMUM', y, 1e-30, 700.0, -500.0), div.inputs[1])
        neutral = add('Neutral', 'ShaderNodeMix', 1100.0, -300.0)  # unlit (luminance 0): neutral
        neutral.data_type = 'VECTOR'
        links.new(math('Lit', 'GREATER_THAN', y, 0.0, 900.0, -500.0), _socket(neutral.inputs, 'Factor_Float'))
        _socket(neutral.inputs, 'A_Vector').default_value = (1.0, 1.0, 1.0)
        links.new(div.outputs[0], _socket(neutral.inputs, 'B_Vector'))
        fac = add('Strength', 'ShaderNodeVectorMath', 1300.0, -300.0, 'MULTIPLY_ADD')
        links.new(_socket(neutral.outputs, 'Result_Vector'), fac.inputs[0])
        links.new(val['GI Strength'], fac.inputs[1])
        links.new(math('One Minus Strength', 'SUBTRACT', 1.0, val['GI Strength'], 1100.0, -500.0), fac.inputs[2])
        out = add('Albedo GI', 'ShaderNodeVectorMath', 1500.0, 0.0, 'MULTIPLY')
        links.new(alb, out.inputs[0])
        links.new(fac.outputs[0], out.inputs[1])
        lo_c = add('Clip Low', 'ShaderNodeVectorMath', 1700.0, 0.0, 'MAXIMUM')
        links.new(out.outputs[0], lo_c.inputs[0])
        lo_c.inputs[1].default_value = (0.0, 0.0, 0.0)
        hi_c = add('Clip High', 'ShaderNodeVectorMath', 1900.0, 0.0, 'MINIMUM')
        links.new(lo_c.outputs[0], hi_c.inputs[0])
        hi_c.inputs[1].default_value = (1.0, 1.0, 1.0)
        # decision 67: the GI's alpha 0 on faces without a master
        miss = math('Missing', 'SUBTRACT', 1.0, texs[1].outputs['Alpha'], 2100.0, -200.0, clamp=True)
        shown = magenta(hi_c.outputs[0], miss, 2100.0, 0.0)
    else:
        shown = decode(texs[0].outputs['Color'], 500.0, 0.0)
    if full:  # the material's own outputs render it
        return True
    emission = add('Emission', 'ShaderNodeEmission', 2700.0, 0.0)
    emission.inputs['Strength'].default_value = 1.0
    links.new(shown, emission.inputs['Color'])
    made = {}
    for k, target in enumerate(('EEVEE', 'CYCLES')):
        out = add(f'{target.title()} Output', OUTPUT, 3100.0, -150.0 * k)
        out.target = target
        if partial:  # decision 56: the material's own shader where the image's alpha is 0
            mix = add(f'Not Shown {target.title()}', 'ShaderNodeMixShader', 2900.0, -150.0 * k)
            links.new(texs[0].outputs['Alpha'], mix.inputs[0])
            if own_surface.get(target) is not None:
                links.new(own_surface[target], mix.inputs[1])
            links.new(emission.outputs[0], mix.inputs[2])
            links.new(mix.outputs[0], out.inputs['Surface'])
        else:
            links.new(emission.outputs[0], out.inputs['Surface'])
        made[target] = out
    for n in outputs:  # an engine takes an output of its own target first: the others stand aside meanwhile
        if n.target in ('EEVEE', 'CYCLES'):
            n.target = 'ALL'
    made['EEVEE'].is_active_output = True
    return True


def _engine_surface(outputs, target):
    """Decision 56: what feeds the Surface of the output an engine renders the material with (one of its own target,
    the active one first; else the active All output), or None."""
    own = [n for n in outputs if n.target == target]
    pick = next((n for n in own if n.is_active_output), own[0] if own else None)
    if pick is None:
        alls = [n for n in outputs if n.target == 'ALL']
        pick = next((n for n in alls if n.is_active_output), alls[0] if alls else None)
    return _through_reroutes(pick.inputs['Surface']) if pick is not None else None


def _hide(material):
    """The preview's nodes removed from the material, its outputs' targets and active output as recorded; True when
    there was something."""
    nt = material.node_tree
    if nt is None or material.library:
        return False
    ours = [n for n in nt.nodes if _tagged(n) or n.name.startswith(NODE_PREFIX)]
    record = nt.get(RESTORE)
    replaced = nt.get(LINKS)
    if not ours and record is None and replaced is None:
        return False
    frames = [n for n in ours if n.bl_idname == 'NodeFrame']
    for n in ours:
        if n.bl_idname != 'NodeFrame':
            nt.nodes.remove(n)
    for n in frames:  # last: a frame's removal would move its children
        nt.nodes.remove(n)
    if replaced is not None:  # Session 15: Full Material's .Apply AO Group links back
        try:
            rows = json.loads(replaced)
        except (TypeError, ValueError):
            rows = []
        for to_name, i, from_name, ident in rows:
            to, frm = nt.nodes.get(to_name), nt.nodes.get(from_name)
            if to is None or frm is None or i >= len(to.inputs):
                continue
            sock = next((o for o in frm.outputs if o.identifier == ident), None)
            if sock is not None:
                nt.links.new(sock, to.inputs[i])
        del nt[LINKS]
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


def set_values(context=None):
    """Session 15: the sliders' values into the live layers' Value nodes (a slider's update)."""
    settings = (context or bpy.context).scene.fss_ao_bake
    for name in _state['sets']:
        material = bpy.data.materials.get(name)
        nt = material.node_tree if material is not None else None
        if nt is None:
            continue
        for node_name, prop in VALUES:
            node = nt.nodes.get(NODE_PREFIX + node_name)
            if node is not None and _tagged(node):
                node.outputs[0].default_value = float(getattr(settings, prop))


def rebuild_live(layer=None):
    """Session 15: the shown LO and AO combination rebuilt from the kept copies (no copy): another of them (layer), or
    after a checkbox. False when nothing was rebuilt (another layer needs Preview Selected or Update)."""
    layer = layer or _state['layer']
    same = layer == _state['layer'] and layer in OCCLUSION_LAYERS  # Session 16: a checkbox on AO or LO
    if not (_state['on'] and not _state['suspended']
            and (same or (_state['layer'] in LO_AO_LAYERS and layer in LO_AO_LAYERS))):
        return False
    hide_all()
    for entry in _state['sets'].values():
        entry['layer'] = layer
    _state['layer'] = layer
    show_all()
    return True


def on_layer(settings, context):
    """Session 15: Preview Layer's update (an update returns None); Session 16: a layer that needs a copy is
    copied; Session 40: a copy running for another layer is made again for this one."""
    if copying():  # the bake's step (Session 41) makes the copies its layer chose: they stay valid
        if _job['origin'] != 'bake' and settings.preview_layer != _job['layer']:
            request_update()
    elif not rebuild_live(settings.preview_layer) and _state['on'] and settings.preview_layer != _state['layer']:
        request_update()


def on_copy_setting(_settings, _context):
    """Session 16: the update of a setting the copy uses (Preview Resolution, Apply's); decision 37: the kept copies
    dropped."""
    invalidate()
    request_update()


_pending = dict(waiting=False)


def request_update():
    """Session 16: the shown sets copied again, 0.3 s after the last request (at once in a background Blender).
    Session 40: a copy running is cancelled and made again with the new settings."""
    if copying():
        restart('a setting changed')
        return
    if not (_state['on'] or _want['names']) or _state['suspended']:
        return
    if bpy.app.background:
        _auto_update()
        return
    if bpy.app.timers.is_registered(_auto_update):
        bpy.app.timers.unregister(_auto_update)
    bpy.app.timers.register(_auto_update, first_interval=0.3)


def _auto_update():
    """Session 16: the copy request_update asked for; again in 0.5 s while a copy cannot run. Session 19: in the
    first window's context (a timer has none), what it waits for and an error printed to the console, an error also
    shown in the Preview box."""
    if not (_state['on'] or _want['names']) or _state['suspended'] or copying():
        _pending['waiting'] = False
        return None
    wm = bpy.context.window_manager
    window = wm.windows[0] if wm is not None and len(getattr(wm, 'windows', ())) else None
    try:
        if window is None:
            return _auto_copy(bpy.context)
        with bpy.context.temp_override(window=window):
            return _auto_copy(bpy.context)
    except Exception as exc:  # a timer's error stops it silently: say so
        import traceback
        traceback.print_exc()
        print(f'Bake Preview: the automatic update failed: {exc!r}')
        _want.update(names=None, need=None)
        _state['notes'] = [f'The automatic update failed ({type(exc).__name__}): Preview Selected shows it'] + list(
            _state['notes'])
        _pending['waiting'] = False
        return None


def _auto_copy(ctx):
    from . import ao_bake
    why = ('not in Object Mode' if getattr(ctx, 'mode', 'OBJECT') != 'OBJECT' else
           'no Refresh yet' if store._state['refreshed'] is None else
           'an Apply running' if ao_bake._apply_run['gen'] is not None else
           'a bake running' if store.running() else ao_bake.ao_unavailable())
    if why:
        if not _pending['waiting']:
            print(f'Bake Preview: the update waits ({why})')
        _pending['waiting'] = True
        return None if bpy.app.background else 0.5
    _pending['waiting'] = False
    s = ctx.scene.fss_ao_bake
    layer = current_layer(s)
    names = sorted(_state['sets']) if _state['on'] else list(_want['names'] or ())
    need = _state['need'] if _state['on'] else _want['need']
    _want.update(names=None, need=None)
    materials = [bpy.data.materials[n] for n in names if n in bpy.data.materials]
    if layer is None or not materials:
        print(f'Bake Preview: nothing to update (layer {layer}, {len(materials)} texture set(s))')
        return None
    if not bpy.app.background:  # Session 40: in steps while Blender stays usable
        start(materials, layer, size_setting(s), need=need)
        return None
    lines = run(ctx, materials, layer, size_setting(s), need=need)
    print(f'Bake Preview: updated {len(materials)} texture set(s), {NAMES.get(layer, layer)}')
    for line in lines:
        print('Bake Preview:', line)
    ao_bake._redraw()
    return None


def on_check(_settings, _context):
    """Session 15: the checkboxes' update."""
    rebuild_live()


def on_depth(_settings, _context):
    """Decision 67: Preview Depth's update: the shown sets' images made again from the copies (no copy); a copy
    running shows at the new depth when it ends."""
    if _state['on'] and not _state['suspended'] and not copying():
        hide_all()
        show_all()


def on_value(_settings, context):
    """Session 15: the sliders' update."""
    set_values(context)


def show_all():
    """The kept previews shown again (after a save or an export, a checkbox, Preview Depth): decision 67, their
    pictures made again from the copies."""
    scene = bpy.context.scene
    depth, threads = scene.fss_ao_bake.preview_depth, int(scene.fss_ao_bake.threads)
    for name, entry in _state['sets'].items():
        material = bpy.data.materials.get(name)
        if material is not None and ('got' in entry or entry.get('tiny')):
            _hide(material)
            _show(material, entry, _pixels(entry, threads), set_depth(material, entry['layer'], depth))


def present():
    """Whether preview data is in the file now (an image of it)."""
    return bool(tagged_images())


def run(context, materials, layer, size, need=None):
    """The preview of these sets at this layer and size, replacing the one shown (run_steps run to its end). Returns
    the report lines."""
    return apply_mod._finish(run_steps(context, materials, layer, size, need=need))


def run_steps(context, materials, layer, size, poll=None, keep=(), need=None):
    """run in steps (Session 40): the preview shown removed first, then the copies, yielding (fraction done, what,
    waiting: the step waits for a thread); the sets shown once every copy is made, one set per step. Closed before
    its end, it shows nothing. poll: as apply_set_steps' (0 in a copy on a timer); keep: kept copies' keys it
    keeps although it does not use them (the bake's, Session 41); need (decision 56): {set: [stems]} the objects shown
    (Preview Selected), None for all of them. Returns the report lines."""
    hide_all()
    _state.update(on=False, sets={}, notes=[], suspended='', need=None)
    lines, ctx_cache, made = [], {}, []
    _used.clear()
    n_parts = len(COMPOSITES.get(layer, (layer,)))
    n = max(len(materials) * n_parts, 1)
    for i, material in enumerate(materials):

        def progress(j, _parts, step, i=i, name=material.name):
            if step[3] == 'images':
                return min(1.0, (i * n_parts + j + 1) / n), f'{name}: the images', True
            frac, text, waiting = _step_text(step, name)
            return min(1.0, (i * n_parts + j + frac) / n), text, waiting
        gen = build_steps(context, material, layer, size, ctx_cache, progress, poll,
                          None if need is None else need.get(material.name, []))
        try:
            entry = yield from gen
        finally:
            gen.close()
        made.append((material, entry))
    for material, entry in made:
        if entry.get('error'):
            lines.append(f"{material.name}: {entry['error']}")
            continue
        if not entry.get('uv'):
            lines.append(f'{material.name}: no UV map found')
            continue
        threads = int(context.scene.fss_ao_bake.threads)
        sub = _threaded(_pixels, entry, threads, poll=poll)
        while True:
            try:
                next(sub)
            except StopIteration as stop:
                pixels = stop.value
                break
            yield 1.0, f'{material.name}: shown', True
        _show(material, entry, pixels, set_depth(material, layer, context.scene.fss_ao_bake.preview_depth))
        del pixels
        _state['sets'][material.name] = entry
        yield 1.0, f'{material.name}: shown', False
        if entry.get('tiny'):  # decision 67
            lines.append(f"{material.name}: no {NAMES[layer]} master (magenta)")
        elif entry['missing']:
            lines.append(f"{material.name}: {entry['missing']} px of faces without a {NAMES[layer]} master "
                         f"(magenta)")
        if entry['note']:
            lines.append(entry['note'])
    _state.update(on=bool(_state['sets']), layer=layer, size=size, notes=lines,
                  need=None if need is None else {k: list(v) for k, v in need.items()})
    for key in [k for k in _copies if k not in _used and k not in keep]:  # decision 37: the last preview's kept
        del _copies[key]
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


class _InSteps:
    """Session 40 (decision 43): from a button in a window, the copy runs in steps (start) while Blender stays usable;
    from a script (execute) and in a background Blender it runs at once, as before."""

    def invoke(self, context, event):
        if bpy.app.background or context.window is None:
            return self.execute(context)
        got = self._what(context)
        if got is None:
            return {'CANCELLED'}
        materials, layer, need = got
        start(materials, layer, size_setting(context.scene.fss_ao_bake), need=need)
        return {'FINISHED'}

    def execute(self, context):
        from . import ao_bake
        cancel_copy('Preview Selected or Update from a script')  # one copy at a time
        got = self._what(context)
        if got is None:
            return {'CANCELLED'}
        materials, layer, need = got
        lines = run(context, materials, layer, size_setting(context.scene.fss_ao_bake), need=need)
        _report(self, lines, f"{NAMES[layer]} on {len(_state['sets'])} texture set(s)" + self.done_text)
        ao_bake._redraw()
        return {'FINISHED'}


def _report(op, lines, done):
    for line in lines:
        print('Bake Preview:', line)
    op.report({'WARNING'} if lines else {'INFO'}, f'Bake Preview: {done}' + (f'; {lines[0]}' if lines else ''))


class FSS_OT_AOPreview(_InSteps, bpy.types.Operator):
    bl_idname = 'fss.ao_preview'
    bl_label = 'Preview Selected'
    bl_description = ("Show the chosen layer on the selected objects, as Apply would write it (faces without a master "
                      "magenta); the other objects keep their material. Copies are kept in the bake folder and reused "
                      "until a bake, a mesh or a setting changes them. Saves and exports remove the preview")
    bl_options = {'REGISTER'}

    done_text = ''

    @classmethod
    def poll(cls, context):
        return _can_copy(cls, context)

    def _what(self, context):
        """(materials, layer, need), or None (reported). Decision 56: the selected objects' items only."""
        layer = current_layer(context.scene.fss_ao_bake)
        if layer is None:
            self.report({'WARNING'}, 'Bake Preview: no master of any layer (bake, then Refresh)')
            return None
        need = selected_need(context) or {}
        materials = [bpy.data.materials[n] for n in sorted(need) if n in bpy.data.materials]
        if not materials:
            self.report({'WARNING'}, 'Bake Preview: no texture set in the selection')
            return None
        return materials, layer, need


class FSS_OT_AOPreviewAll(_InSteps, bpy.types.Operator):
    bl_idname = 'fss.ao_preview_all'
    bl_label = 'Preview All'
    bl_description = ("Show the chosen layer on every texture set, all their objects, as Apply would write it: faces "
                      "without a master of it magenta, a set without any all magenta. The first time copies every "
                      "master (minutes on a large model); after that the copies kept in the bake folder are read and "
                      "only changed objects copied again")
    bl_options = {'REGISTER'}

    done_text = ''

    @classmethod
    def poll(cls, context):
        return _can_copy(cls, context)

    def _what(self, context):
        """(materials, layer, None), or None (reported). Decision 56: every set; decision 58: with or without
        masters of the layer."""
        layer = current_layer(context.scene.fss_ao_bake)
        if layer is None:
            self.report({'WARNING'}, 'Bake Preview: no master of any layer (bake, then Refresh)')
            return None
        materials = [bpy.data.materials[n] for n in sets_for_all(layer) if n in bpy.data.materials]
        if not materials:
            self.report({'WARNING'}, f'Bake Preview: no texture set for the {NAMES[layer]}')
            return None
        return materials, layer, None


class FSS_OT_AOPreviewUpdate(_InSteps, bpy.types.Operator):
    bl_idname = 'fss.ao_preview_update'
    bl_label = 'Update'
    bl_description = ('Copy the previewed texture sets again, whole, at the chosen layer and resolution (their kept and '
                      'stored copies made anew)')
    bl_options = {'REGISTER'}

    done_text = ' updated'

    @classmethod
    def poll(cls, context):
        return (_state['on'] or copying()) and _can_copy(cls, context)

    def _what(self, context):
        """(materials, layer, need), or None (reported); decision 37: Update copies again; decision 55: the stored
        copies of these sets at this layer and size too."""
        layer = current_layer(context.scene.fss_ao_bake)
        names = sorted(_state['sets']) if _state['on'] else list(_job['names'])
        need = _state['need'] if _state['on'] else _job['need']
        materials = [bpy.data.materials[n] for n in names if n in bpy.data.materials]
        if layer is None or not materials:
            self.report({'WARNING'}, 'Bake Preview: nothing to update')
            return None
        invalidate()
        size = size_setting(context.scene.fss_ao_bake)
        folder = store.bake_folder()
        for m in materials:
            for kind in layer_kinds(layer):
                base = pfiles.base_path(folder, m.name, kind, set_size(m, size))
                if base is not None:
                    pfiles.remove(base)
        return materials, layer, need


class FSS_OT_AOPreviewOff(bpy.types.Operator):
    bl_idname = 'fss.ao_preview_off'
    bl_label = 'Preview Off'
    bl_description = ("Remove the preview: its nodes and images, the materials' outputs as they were, and the copies "
                      "held in memory (the next preview reads the copies kept in the bake folder)")
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return _state['on'] or present() or copying()

    def execute(self, context):
        from . import ao_bake
        cancel_copy('Preview Off')  # Session 40: a copy running stops
        _want.update(names=None, need=None)
        n_mat, n_img = hide_all()
        _state.update(on=False, sets={}, notes=[], suspended='', need=None)
        invalidate()  # decision 67: no copy held in memory without a preview
        self.report({'INFO'}, f'Bake Preview: off ({n_mat} material(s), {n_img} image(s))')
        ao_bake._redraw()
        return {'FINISHED'}


class FSS_OT_AOPreviewCancel(bpy.types.Operator):
    bl_idname = 'fss.ao_preview_cancel'
    bl_label = 'Cancel'
    bl_description = ('Stop the copy: no preview is shown (copies already finished stay in the bake folder for the '
                      'next preview)')
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return copying()

    def execute(self, context):
        cancel_copy('Cancel')
        _want.update(names=None, need=None)
        invalidate()  # decision 67: no copy held in memory without a preview
        self.report({'INFO'}, 'Bake Preview: cancelled')
        return {'FINISHED'}


# ---------------------------------------------------------------------------------------------------------------------
# Panel (the Run section draws it; it only reads)
# ---------------------------------------------------------------------------------------------------------------------

def draw(layout, context):
    s = context.scene.fss_ao_bake
    box = layout.box()
    box.label(text='Preview', icon='HIDE_OFF')
    if updating():  # Sessions 37 and 40: the copy's progress and Cancel; the buttons come back after it
        col = box.column(align=True)
        col.label(text='Preview is updating ...', icon='SORTTIME')
        col.progress(factor=float(_job['done']), text=f"{float(_job['done']) * 100:.0f} %")
        if _job['what']:
            col.label(text=_job['what'])
        col.operator('fss.ao_preview_cancel', icon='CANCEL')
    else:
        row = box.row(align=True)
        # light-occlusion journal decision 58: the mode shown pressed (Selected, All, or Off when none is on)
        on, sel = bool(_state['on']), _state['need'] is not None
        row.operator('fss.ao_preview', icon='SHADING_TEXTURE', depress=on and sel)
        row.operator('fss.ao_preview_all', icon='SHADING_RENDERED', depress=on and not sel)  # decision 56
        row.operator('fss.ao_preview_off', icon='HIDE_ON', depress=not on)
    row = box.row(align=True)
    row.prop(s, 'preview_layer', text='')
    row.prop(s, 'preview_resolution', text='')
    row.prop(s, 'preview_depth', text='')  # decision 67
    layer = current_layer(s)
    if layer == 'ALBEDO_GI':  # P19: preview only
        box.prop(s, 'preview_gi_strength')
    if layer in OCCLUSION_LAYERS:  # Session 14: M, and B where the layer has it; Sessions 15 and 16: the checkboxes
        if layer in M_LAYERS:
            col = box.column(align=True)
            col.prop(s, 'preview_lo_level')  # decision 32
            col.prop(s, 'preview_lo_contrast')
            col.prop(s, 'preview_lo_pivot')
            if layer in LO_BASE_LAYERS:
                col.prop(s, 'preview_lo_base')
        row = box.row(align=True)
        row.prop(s, 'preview_lo_albedo')
        row.prop(s, 'preview_lo_full')
    if not _state['on']:
        return
    names = sorted(_state['sets'])
    shown = ', '.join(names[:4]) + (f' and {len(names) - 4} more' if len(names) > 4 else '')
    col = box.column(align=True)
    which = 'selected objects' if _state['need'] is not None else 'all objects'  # decision 56
    col.label(text=f"{NAMES.get(_state['layer'], _state['layer'])}, {size_text(_state['size'])}, {which}: {shown}",
              icon='INFO')
    if _state['suspended'] == 'export':
        col.label(text='Removed for the export: shown again after it', icon='BLANK1')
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
def _load_pre(*_args):
    """Session 40: a file opened: the copy running cancelled (nothing made again)."""
    cancel_copy('a file opened')
    _want.update(names=None, need=None)


@persistent
def _load_post(*_args):
    _state.update(on=False, layer='', size=0, sets={}, notes=[], suspended='', need=None)
    invalidate()
    _print_cache.clear()
    hide_all()  # a file saved with leftovers (an older version, a crash)


@persistent
def _depsgraph_post(_scene, depsgraph=None):
    """Decision 37: a mesh's own data changed (an edit, Edit Mode left): the kept copies dropped. Session 37: only when
    the mesh's fingerprint differs; a modifier (added, changed, or evaluated again, as a geometry-nodes modifier is
    when the preview changes its material's nodes) keeps them. In Edit Mode the mesh's data is written on leaving it.
    Session 40: a mesh of the sets a copy is running for changed the same way: the copy is made again."""
    if _print_cache and depsgraph is not None:  # decision 55: a mesh's fingerprint taken again when next needed
        for update in depsgraph.updates:
            if update.is_updated_geometry and isinstance(update.id, bpy.types.Mesh):
                _print_cache.pop(update.id.original.name_full, None)
    if not (_copies or _job['prints']) or depsgraph is None:
        return
    for update in depsgraph.updates:
        if not (update.is_updated_geometry and isinstance(update.id, bpy.types.Mesh)):
            continue
        mesh = update.id.original
        if mesh.is_editmode:
            continue
        known, running = _prints.get(mesh.name), _job['prints'].get(mesh.name)
        if known is None and running is None:
            continue
        now = _mesh_print(mesh)
        if running is not None and now != running and copying():
            _job['restart'] = f'{mesh.name} changed'
        if known is not None and now != known:
            invalidate()


@persistent
def _undo_pre(*_args):
    """Session 40: undo or redo while a copy runs: it is cancelled (Blender's data is replaced) and made again after."""
    if copying():
        restart('undo or redo')


@persistent
def _undo_post(*_args):
    invalidate()  # decision 37: the meshes may be as before
    _print_cache.clear()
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


CLASSES = (FSS_OT_AOPreview, FSS_OT_AOPreviewAll, FSS_OT_AOPreviewUpdate, FSS_OT_AOPreviewOff,
           FSS_OT_AOPreviewCancel)
HANDLERS = (('save_pre', _save_pre), ('save_post', _save_post), ('load_pre', _load_pre), ('load_post', _load_post),
            ('undo_pre', _undo_pre), ('redo_pre', _undo_pre), ('undo_post', _undo_post), ('redo_post', _undo_post),
            ('depsgraph_update_post', _depsgraph_post))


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
    for timer in (after_export, _tick, _auto_update):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
    gen = _job['gen']
    _job.update(gen=None, mats=[], prints={}, restart='', need=None)
    _want.update(names=None, need=None)
    if gen is not None:
        gen.close()  # Session 40: the copy's workers stopped
    try:
        hide_all()
    except (AttributeError, RuntimeError):  # no data access in this context
        pass
    _state.update(on=False, layer='', size=0, sets={}, notes=[], suspended='', need=None)
    invalidate()
    _print_cache.clear()
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
