"""Bake: the panel of the redesign (bake-panel redesign journal 20261209.bake-panel-redesign.md, hand-off 3a: decisions
2 to 7, 14 to 30, 38, 39, 52), in place of the five boxes and the Run subpanel (decision 2):

- One panel, its parts drawn by draw_panel (decision 73); each part's arrow is ours (FSS_OT_BakeFold, the folds kept
  in the workspace), its rows one step further in than its title (decisions 69 to 72, Body).
- Masters (closed): Refresh in its header, the Layer filter, one row per state with its count as a button that
  selects those objects, the line asking to save an unsaved file (decisions 3, 28).
- The selected objects: `[<] 2/43 [>] [name]`, the shared mesh's copies, the motion (decisions 4, 28, 66, 71); one box
  per layer (closed, decisions 5, 69), its state in its header (decision 64), with its tabs Bake Master, To Master,
  From Master as the layer has them (decisions 10, 14, 24, 27), its rows, Advanced (closed), its Master Layout
  (decision 62) and Add Job. A value that differs across the selected objects has a red label and a button that sets
  the shown object's value on all of them (decision 7).
- Default Settings (closed): General, then the same layer boxes without the Default item, each with Reset
  (decisions 16, 39); the two Frames (decision 79).
- Jobs Queue: ao_bake_queue.draw_queue (decisions 29, 75 to 78).
- The preview: one line for every layer (decisions 22, 74, 81).

The panels draw without writing (AGENTS.md): the values are stored by Blender's own property buttons and the
operators.
"""

import os

import bpy

from . import ao_bake_apply as apply_mod
from . import ao_bake_blend as blend_mod
from . import ao_bake_native as native
from . import ao_bake_paint as paint_mod
from . import ao_bake_preview as preview
from . import ao_bake_queue as queue
from . import ao_bake_store as store
from . import ao_bake_values as values


# (key, title, its group in the store, its tabs) in the order of decision 5's drawing
LAYERS = (('ALBEDO', 'Albedo', 'albedo', ('TO', 'FROM')),
          ('AO', 'Ambient Occlusion', 'ao', ('BAKE', 'TO', 'FROM')),
          ('LO', 'Lights Occlusion and GI', 'lo', ('BAKE', 'TO', 'FROM')),  # hand-off 3b: To and From Master
          ('CURV', 'Curvature', 'curv', ('BAKE', 'TO', 'FROM')),
          ('ROUGH', 'Roughness', 'rough', ('TO', 'FROM')),
          ('METAL', 'Metal', 'metal', ('TO', 'FROM')),
          ('EMIS', 'Emissive', 'emis', ('TO', 'FROM')),
          ('NORMAL', 'Normal', 'normal', ('TO', 'FROM')))  # hand-off 6 (decision 11)
LAYER = {k: dict(title=t, group=g, tabs=tabs) for k, t, g, tabs in LAYERS}
TAB_NAMES = {'BAKE': 'Bake Master', 'TO': 'To Master', 'FROM': 'From Master'}
TAB_TIPS = {'BAKE': 'The master made from the geometry',
            'TO': "Into the master from the object's source",
            'FROM': "From the master into the texture set or the object's vertex colour"}
TO_GROUPS = {'AO': ('ao',), 'CURV': ('curv',), 'ALBEDO': ('albedo',), 'ROUGH': ('rough',), 'METAL': ('metal',),
             'EMIS': ('emis',), 'NORMAL': ('normal',)}  # hand-off 3b: To Master's layers of a panel (LO and GI: as ticked)
CHANNELS = ('ALBEDO', 'ROUGH', 'METAL', 'EMIS')
FETCH_OF = {'AO': 'ORM', 'ROUGH': 'ORM', 'METAL': 'ORM', 'ALBEDO': 'ALBEDO', 'EMIS': 'EMIS'}  # decision 93's Fetch

# the masters' states (decision 28): their names, and their rank for a Layer filter of All (the worst counts)
# (hand-off 8: no Needs an AO Master: under decision 62 no layer needs another's master; the store's NEEDS_AO grade
# is the rule before it, kept for the tests' recorded values)
STATE_NAMES = dict(UP_TO_DATE='Up to Date', SURROUNDINGS='Surroundings Changed', SETTINGS='Settings Changed',
                   SHAPE='Shape Changed', MESH='Mesh Changed', MISSING='Missing',
                   WIDTH='Curvature Other Width', DENOISE='AO Denoise to Re-run', LAYOUT='Layout Changed',
                   FLATTEN='Flatten LO Changed', WHITE='Flatten LO White', EXCLUDED='Excluded')
STATE_ORDER = ('UP_TO_DATE', 'SURROUNDINGS', 'SETTINGS', 'SHAPE', 'MESH', 'MISSING', 'WIDTH', 'DENOISE',
               'LAYOUT', 'FLATTEN', 'WHITE')
RANK = dict(MISSING=9, MESH=8, SHAPE=6, SURROUNDINGS=5, SETTINGS=5, WIDTH=4, FLATTEN=3, LAYOUT=2,
            DENOISE=2, WHITE=0, UP_TO_DATE=0)
FILTERS = (('ALL', 'All', 'Every layer: an object counts under its worst layer (of the layers its master has)'),
           ('AO', 'Ambient Occlusion', ''), ('CURV', 'Curvature', ''), ('LO', 'Lights Occlusion', ''),
           ('GI', 'GI Lights', ''), ('ALBEDO', 'Albedo', ''), ('ROUGH', 'Roughness', ''), ('METAL', 'Metal', ''),
           ('EMIS', 'Emissive', ''), ('NORMAL', 'Normal', ''))


# ---------------------------------------------------------------------------------------------------------------------
# What the panel shows of the last Refresh
# ---------------------------------------------------------------------------------------------------------------------

def item_of(obj):
    if obj is None:
        return None
    return store._state['items'].get(store._state['by_object'].get(obj.name))


def layer_state(item, layer):
    """A master's state in one layer (STATE_NAMES), None when the layer is not the master's (an AO of the material
    channels alone)."""
    if item is None:
        return None
    if layer == 'AO':
        if item.get('channels_only'):
            return None
        g = item.get('grade', 'MISSING')
        if g != 'UP_TO_DATE':
            return g
        if item.get('dn_grade') == 'STALE':
            return 'DENOISE'
        return 'LAYOUT' if item.get('layout_changed') else 'UP_TO_DATE'
    lay = item.get('lay_changed') or {}  # decision 62 (hand-off 7): a layer's own layout settings changed

    def own(g, grade):
        return 'LAYOUT' if grade == 'UP_TO_DATE' and lay.get(g) else grade
    if layer == 'CURV':  # decision 25: a master of the material channels alone has its curvature too
        if item.get('channels_only') and not store.core.LAYER_LAYOUTS:
            return None
        return own('curv', item.get('cm_grade', 'MISSING'))
    if layer in ('LO', 'GI'):
        if item.get('channels_only'):
            return None
        return own('lo', (item.get('lo_grades') or {}).get(layer.lower(), 'MISSING'))
    if layer == 'NORMAL':  # hand-off 6; decision 62: Layout Changed of its own layout
        g = item.get('nm_grade', 'MISSING')
        return 'LAYOUT' if g == 'UP_TO_DATE' and item.get('nm_layout_changed') else g
    g = LAYER[layer]['group']
    return own(g, (item.get('ch_grades') or {}).get(g, 'MISSING'))


def has_layer(item, layer):
    """The master has this layer (baked once): the layers a Layer filter of All counts (decision 28)."""
    st = layer_state(item, layer)
    if st is None:
        return False
    if layer == 'AO':
        return True
    return st not in ('MISSING', 'NEEDS_AO')


def state_counts(layer):
    """{state: [stems]} of the last Refresh for the Layer filter (decision 28); All: each master under its worst."""
    out = {}
    for stem, item in store._state['items'].items():
        if layer == 'ALL':
            got = [layer_state(item, k) for k in ('AO', 'CURV', 'LO', 'GI') + CHANNELS + ('NORMAL',)
                   if has_layer(item, k)]
            if not got:
                got = ['MISSING']
            st = max(got, key=lambda g: RANK.get(g, 0))
        else:
            st = layer_state(item, layer)
        if st is not None:
            out.setdefault(st, []).append(stem)
    return out


def copies_of(context, obj):
    """The objects of the view layer that share the object's mesh (itself alone for a mesh of one user)."""
    if getattr(obj.data, 'users', 1) < 2:
        return [obj]
    return [u for u in context.view_layer.objects if u.data is obj.data]


def selected_meshes(context):
    return sorted((o for o in getattr(context, 'selected_objects', None) or () if o.type == 'MESH'),
                  key=lambda o: o.name)


def shown_object(context, sel=None):
    """Decision 4: the object the Selected Objects panel shows: the active object when it is a selected mesh, else the
    first selected mesh by name."""
    sel = selected_meshes(context) if sel is None else sel
    active = getattr(context, 'active_object', None)
    if active is not None and active in sel:
        return active
    return sel[0] if sel else None


def motion_text(obj, item):
    """Decision 28: Static, Move Alongside Parent or Moving Object, and a second line when others move near it."""
    if item is None:
        return 'Refresh to see the motion', ''
    src = next((c for c in item.get('copies') or () if c['object'] == obj.name), None) or item
    mover = bool(src.get('mover'))
    if not mover:
        what = 'Static'
    elif store._has_animation(obj) or store.deformers(obj):
        what = 'Moving Object'
    else:
        what = 'Move Alongside Parent'
    against = src.get('against') or []
    second = ''
    if against:
        rng = src.get('pose_range')
        span = f', frames {rng[0]:g} to {rng[1]:g}' if rng else ''
        n = len(against)
        second = f"{'Moves against' if mover else 'Moving nearby:'} {n} object{'s' if n != 1 else ''}{span}"
    elif src.get('pose_note'):
        second = src['pose_note']
    return what, second


LAYOUT_PREFIX = dict(AO='ao', CURV='curv', LO='lo', ALBEDO='albedo', ROUGH='rough', METAL='metal', EMIS='emis',
                     NORMAL='normal')  # bake panel decision 62 (hand-off 7): each layer's own layout settings
LAYOUT_SUFFIXES = ('master_layout', 'fold_angle', 'shape_cut', 'split_seams', 'density_mode', 'density_px_cm',
                   'density_factor')


def layout_prefix(layer):
    """The prefix of a layer's own layout settings (<prefix>_<key>), None under the rule before decision 62 (General's,
    the Normal its own)."""
    from . import ao_bake_core as core
    if layer == 'NORMAL' or core.LAYER_LAYOUTS:
        return LAYOUT_PREFIX.get(layer)
    return None


def layer_size(item, layer):
    """Decision 38 per layer (decision 62): (text, ratio to the texture's density or None) of the layer's master: its
    layout's size as recorded (index.json), or the density its own layout settings give."""
    from . import ao_bake_core as core
    p = LAYOUT_PREFIX.get(layer)
    if item is None or not store._state.get('folder') or p is None:
        return '', None
    entry = store.read_index(store._state['folder']).get('masters', {}).get(item['key'])
    tex = item.get('tex_density') or 0.0
    rec = core.layout_record(entry, p) if entry else {}
    has = entry is not None and (p == 'ao' or (p == 'curv' and entry.get('curvature'))
                                 or (p in core.CHANNEL_GROUPS and (entry.get('channels') or {}).get(p))
                                 or (p == 'lo' and (entry.get('lo') or {}).get('layers')) or (p == 'normal' and rec))
    if has and rec.get('W'):
        d = float(rec.get('density') or 0.0)
        text = f"Master {rec['W']} x {rec['H']} px"
    else:
        lay = (item.get('layouts') or {}).get(p) or (item.get('nm_layout') if p == 'normal' else None) or {}
        d = (float(lay['density']) * 100.0 * float(lay.get('unit_scale') or 1.0)
             if lay.get('density_mode') == 'PX_CM' and lay.get('density') else
             float(lay.get('density') or 0.0) * tex if lay.get('density_mode') == 'TEXTURE' else 0.0)
        text = 'Not baked'
    ratio = d / tex if tex > 0 and d > 0 else None
    return text, ratio


def draw_layer_layout(layout, context, obj, sel, item, layer):
    """Decision 62, P-7b: the layer's Master Layout box (its Master UV Layout, Fold Angle, Shape Cut, Split at Marked
    Seams and Master Density; the mesh's values with Default) and its master's size."""
    p = layout_prefix(layer)
    if p is None:
        return
    body = section(layout, f'fss_bake_{p}_layout', 'Master Layout')
    if body is None:
        return
    value_row(body, f'{p}_master_layout', obj, sel, 'Master UV Layout')
    draw_layout_values(body, context, obj, sel, f'{p}_')
    text, ratio = layer_size(item, layer)
    if text:
        row = body.row(align=True)
        row.label(text=text, icon='BLANK1')
        if ratio is not None:  # decision 38: red below 1 x the texture's density
            sub = row.row(align=True)
            sub.alert = ratio < 1.0
            sub.label(text=f'{ratio:.2f} x texture')


def draw_default_layout(layout, s, layer):
    """Decision 62, P-7b: Default Settings' Master Layout box of a layer."""
    p = layout_prefix(layer)
    if p is None:
        return
    body = section(layout, f'fss_bake_defaults_{p}_layout', 'Master Layout')
    if body is None:
        return
    method = getattr(s, f'{p}_master_layout')
    body.prop(s, f'{p}_master_layout', text='Master UV Layout')
    if method != 'OBJECT_UV':
        body.prop(s, f'{p}_fold_angle')
        if method == 'AUTO':
            body.prop(s, f'{p}_shape_cut')
            body.prop(s, f'{p}_split_seams')
        row = body.row(align=True)
        row.prop(s, f'{p}_density_mode', text='Master Density')
        row.prop(s, f'{p}_density_px_cm' if getattr(s, f'{p}_density_mode') == 'PX_CM' else f'{p}_density_factor',
                 text='')


def master_size(item):
    """Decision 38: (text, ratio to the texture's density or None) of the master: its size as baked (index.json), or
    the density its layout settings give."""
    if item is None or not store._state.get('folder'):
        return '', None
    entry = store.read_index(store._state['folder']).get('masters', {}).get(item['key'])
    tex = item.get('tex_density') or 0.0
    if entry and entry.get('W'):
        d = float(entry.get('density') or 0.0)
        text = f"Master {entry['W']} x {entry['H']} px"
    else:
        lay = item.get('layout') or {}
        d = (float(lay['density']) * 100.0 * float(lay.get('unit_scale') or 1.0)
             if lay.get('density_mode') == 'PX_CM' and lay.get('density') else
             float(lay.get('density') or 0.0) * tex if lay.get('density_mode') == 'TEXTURE' else 0.0)
        text = 'Not baked'
    ratio = d / tex if tex > 0 and d > 0 else None
    return text, ratio


def assigned(obj, layer):
    """Decision 28: the object's material has a texture for a layer without a master."""
    from . import ao_bake
    for sl in getattr(obj, 'material_slots', ()):
        m = sl.material
        if m is None:
            continue
        if layer in ('AO', 'ROUGH', 'METAL') and apply_mod.orm_image(m) is not None:
            return True
        if layer == 'NORMAL' and isinstance(getattr(m, 'msfs_normal_texture', None), bpy.types.Image):
            return True
        if layer in ('ALBEDO', 'EMIS'):
            prop = ao_bake.CH_TARGETS[LAYER[layer]['group']][1]
            if isinstance(getattr(m, prop, None), bpy.types.Image):
                return True
    return False


def state_line(obj, item, layer):
    if item is None:  # before a Refresh, every layer (the LO's too, hand-off 8)
        return 'Refresh to see the state', 'BLANK1'
    st = layer_state(item, layer)
    if layer == 'LO':
        a, b = layer_state(item, 'LO'), layer_state(item, 'GI')
        if a is None:
            return 'No LO (material channels only)', 'BLANK1'
        if a == b:
            return STATE_NAMES.get(a, a), 'CHECKMARK' if a in ('UP_TO_DATE', 'WHITE') else 'ERROR'
        return f'LO {STATE_NAMES.get(a, a)}, GI {STATE_NAMES.get(b, b)}', 'ERROR'
    if st is None:
        return 'Not baked (material channels only)', 'BLANK1'
    if st == 'MISSING' and layer != 'CURV':
        return ('Assigned (No Master)' if assigned(obj, layer) else 'Not Assigned (No Master)'), 'BLANK1'
    return STATE_NAMES.get(st, st), 'CHECKMARK' if st == 'UP_TO_DATE' else 'ERROR'


# ---------------------------------------------------------------------------------------------------------------------
# Rows of values (decisions 6, 7, 17)
# ---------------------------------------------------------------------------------------------------------------------

def _mixed_button(row, key, shown):
    op = row.operator('fss.bake_value_to_selected', text='', icon='PASTEDOWN')
    op.key, op.source = key, shown.name


def value_row(layout, key, shown, sel, text=None):
    """One per-object (or per-mesh) value: Default first (decision 17); a number's own value beside Manual; a red
    label and the set-for-all button when it differs across the selected objects (decision 7)."""
    group = values.group_of(key, shown)
    if group is None:
        return None
    mixed = len(sel) > 1 and values.differs(key, sel)
    row = layout.row(align=True)
    label = text if text is not None else values._SCENE_ANN[key].keywords.get('name', key)
    split = row.split(factor=0.4, align=True)
    lab = split.row(align=True)
    lab.alert = mixed
    lab.label(text=label + (' (mixed)' if mixed else ''))
    right = split.row(align=True)
    if values.SPEC[key]['kind'] == 'NUM':
        right.prop(group, f'v_{key}_mode', text='')
        if getattr(group, f'v_{key}_mode') == 'MANUAL':
            right.prop(group, 'v_lo_loss' if key == 'lo_grey' and text == 'Lost per Bounce' else f'v_{key}',
                       text='')
    else:
        right.prop(group, f'v_{key}', text='')
    if mixed:
        _mixed_button(right, key, shown)
    return row


def old_row(layout, key, shown, sel, text, prop=None, extra=None):
    """A per-object value that existed before (AO Occluders, Frames, Frame Blending, Flatten LO, Shared Mesh
    Blending), drawn as value_row draws the new ones."""
    group = values.group_of(key, shown)
    if group is None:
        return None
    mixed = len(sel) > 1 and values.differs(key, sel)
    row = layout.row(align=True)
    split = row.split(factor=0.4, align=True)
    lab = split.row(align=True)
    lab.alert = mixed
    lab.label(text=text + (' (mixed)' if mixed else ''))
    right = split.row(align=True)
    right.prop(group, prop or key, text='')
    if extra is not None:
        extra(right, group)
    if mixed:
        _mixed_button(right, key, shown)
    return row


def resolved(context, key, shown):
    return values.resolve(context.scene, key, shown)


# decision 70, in UI units: a part's arrow starts where the rows around it start, its title where its own rows start
ARROW_WIDTH = 0.8  # the arrow's button (Blender fades the icon of a narrower one)
ARROW_EDGE = 0.15  # the empty edge left of the arrow in that button
INDENT_ROWS = ARROW_WIDTH + 0.45  # a part's rows: the arrow's button and the edge before a button's text


class Body:
    """The layout of an open part: rows drawn into it go at the part's title; the headers of the parts in it a little
    further left (`part`), so their arrows line up with the rows."""

    def __init__(self, col):
        self._col, self._rows = col, None

    def __getattr__(self, name):
        if self._rows is None:
            self._rows = indent(self._col, INDENT_ROWS)
        return getattr(self._rows, name)

    def part(self):
        self._rows = None  # rows after it start a new group below it
        return indent(self._col, INDENT_ROWS - ARROW_EDGE)


def indent(layout, units):
    """Decision 65: a header's content right of the header (Blender draws the headers of every nesting level, and
    their content, at the same left edge)."""
    row = layout.row(align=True)
    gap = row.row()
    gap.alignment = 'LEFT'  # a fixed width: Blender widens any other gap when the row beside it is short
    gap.ui_units_x = units
    gap.label(text='')
    return row.column()


def section(layout, idname, title, default_closed=True, line=False):
    """A collapsible part: its body, one level further in (decision 65), or None while closed (nothing in it is
    drawn); line: a horizontal line above it."""
    col = layout.part() if isinstance(layout, Body) else layout.column()
    if line:
        col.separator(type='LINE')
    header, body = _foldable(col, idname, title, default_closed)
    header.alignment = 'EXPAND'
    header.label(text='')  # fills the row: Blender would widen the gap left of a header that does not
    return body


def layer_box(layout, idname, title, default_closed=True):
    """Decision 69: a layer (or General) in one box, its header and what it holds: the header's right end (the state,
    Reset) and the body as section's. The parts in it have no box."""
    return _foldable(layout.box().column(), idname, title, default_closed)


def fold_open(idname, default_closed):
    """Whether a foldable part is open: closed or open by default, the other way round while its name is in the
    workspace's list (decision 70)."""
    ws = bpy.context.workspace
    return (ws is not None and idname in ws.fss_bake_folds.split()) == default_closed


def root_part(layout, idname, title, default_closed=True):
    """Decision 72: Masters and Default Settings: their headers at the Bake panel's left edge (Blender
    moves a sub-panel's own header in), what they hold one step in."""
    return _foldable(layout.column(), idname, title, default_closed)


def _foldable(col, idname, title, default_closed):
    """A header (its arrow and title fold the part) and the body under it. Decision 70: drawn here, since Blender's
    layout panel leaves an empty strip before its arrow, and colours only the body (decision 68)."""
    opened = fold_open(idname, default_closed)
    header = col.row(align=True)
    left = header.row(align=True)
    left.alignment = 'LEFT'
    arrow = left.row(align=True)
    arrow.alignment = 'LEFT'
    arrow.scale_x = ARROW_WIDTH
    arrow.operator('fss.bake_fold', text='', icon='DOWNARROW_HLT' if opened else 'RIGHTARROW',
                   emboss=False).idname = idname
    left.operator('fss.bake_fold', text=title, emboss=False).idname = idname
    right = header.row(align=True)
    right.alignment = 'RIGHT'
    return right, Body(col) if opened else None


class FSS_OT_BakeFold(bpy.types.Operator):
    """Open or close this part of the panel"""
    bl_idname = 'fss.bake_fold'
    bl_label = 'Open or Close'
    bl_options = {'INTERNAL'}
    idname: bpy.props.StringProperty()

    def execute(self, context):
        ws = context.workspace
        ws.fss_bake_folds = ' '.join(sorted(set(ws.fss_bake_folds.split()) ^ {self.idname}))
        return {'FINISHED'}


def lines(layout, text, icon='INFO'):
    for i, line in enumerate(text.splitlines()):
        layout.label(text=line, icon=icon if i == 0 else 'BLANK1')


# ---------------------------------------------------------------------------------------------------------------------
# The panel's own state (in the window manager: nothing of it is saved)
# ---------------------------------------------------------------------------------------------------------------------

_set_items = []  # Blender keeps no reference to a dynamic enum's strings: kept here


def from_set_items(self, context):
    """The shown object's texture sets (decision 15: From Master writes the texture set the object is in)."""
    context = context or bpy.context
    obj = shown_object(context)
    names = (item_of(obj) or {}).get('sets') or sorted({sl.material.name for sl in getattr(obj, 'material_slots', ())
                                                         if sl.material is not None}) if obj is not None else []
    _set_items[:] = [(n, n, f'The texture set {n}', i) for i, n in enumerate(names)] or [
        ('NONE', 'No Texture Set', 'The object has no texture set (material)', 0)]
    return _set_items


def _tab_prop(tabs):
    return bpy.props.EnumProperty(name='Tab', items=[(t, TAB_NAMES[t], TAB_TIPS[t]) for t in tabs])


class FSS_BakePanelState(bpy.types.PropertyGroup):
    __annotations__ = {f'tab_{k}': _tab_prop(tabs) for k, _t, _g, tabs in LAYERS}
    __annotations__.update({
        f'into_{k}': bpy.props.EnumProperty(name='Write Into', items=[
            ('TEXTURE', 'Texture Set', "Apply: the master into the texture set's texture (the object's texture "
             "set, every object of it)"),
            ('VERTEX', 'Vertex Color', "Fetch: the master into the object's colour attribute (Read), at every face "
             "corner, to paint over and bake back")]) for k in ('AO', 'ALBEDO', 'ROUGH', 'METAL', 'EMIS', 'LO')})
    __annotations__.update(
        masters_layer=bpy.props.EnumProperty(name='Layer', items=FILTERS, description="The layer the counts are for"),
        from_set=bpy.props.EnumProperty(name='Texture Set', items=from_set_items,
                                        description="The texture set From Master writes"))


# ---------------------------------------------------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------------------------------------------------

class FSS_OT_BakeSelectState(bpy.types.Operator):
    bl_idname = 'fss.bake_select_state'
    bl_label = 'Select'
    bl_description = 'Select the objects whose masters are in this state (from the last Refresh)'
    bl_options = {'REGISTER', 'UNDO'}

    layer: bpy.props.StringProperty(options={'SKIP_SAVE'})
    state: bpy.props.StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and store._state['refreshed'] is not None

    def execute(self, context):
        if self.state == 'EXCLUDED':
            names = set(store._state.get('excluded') or {})
        else:
            stems = state_counts(self.layer).get(self.state, [])
            items = store._state['items']
            names = {n for st in stems for n in items[st]['users']}
        n = 0
        for obj in context.view_layer.objects:
            want = obj.name in names
            obj.select_set(want)
            n += want and obj.select_get()
        first = next((o for o in context.view_layer.objects if o.name in names and o.select_get()), None)
        if first is not None:
            context.view_layer.objects.active = first
        self.report({'INFO'}, f'{n} objects selected')
        return {'FINISHED'}


class FSS_OT_BakeSelectObject(bpy.types.Operator):
    bl_idname = 'fss.bake_select_object'
    bl_label = 'Select'
    bl_description = 'Select this object alone (Copies: every copy of its shared mesh) and make it active'
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    name: bpy.props.StringProperty(options={'SKIP_SAVE'})
    copies: bpy.props.BoolProperty(default=False, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        obj = bpy.data.objects.get(self.name)
        if obj is None:
            return {'CANCELLED'}
        want = ({o for o in context.view_layer.objects if o.data is obj.data} if self.copies else {obj})
        for o in context.view_layer.objects:
            o.select_set(o in want)
        context.view_layer.objects.active = obj
        return {'FINISHED'}


class FSS_OT_BakeDefaultsReset(bpy.types.Operator):
    bl_idname = 'fss.bake_defaults_reset'
    bl_label = 'Reset'
    bl_description = "Set this layer's Default Settings back to the add-on's (All: every layer and General)"
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    layer: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        s = context.scene.fss_ao_bake
        keys = DEFAULT_KEYS['GENERAL'] + sum((v for k, v in DEFAULT_KEYS.items() if k != 'GENERAL'), []) \
            if self.layer == 'ALL' else DEFAULT_KEYS.get(self.layer, [])
        for k in keys:
            s.property_unset(k)
        return {'FINISHED'}


class FSS_OT_BakeOccluderRow(bpy.types.Operator):
    bl_idname = 'fss.bake_occluder_row'
    bl_label = 'Occluder'
    bl_description = 'Edit this row of the list'
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    object: bpy.props.StringProperty(options={'SKIP_SAVE'})
    which: bpy.props.EnumProperty(items=[('AO', 'AO Occluders', ''), ('LO', 'Light Occluders', '')],
                                  options={'SKIP_SAVE'})
    index: bpy.props.IntProperty(default=-1, options={'SKIP_SAVE'})
    action: bpy.props.EnumProperty(items=[
        ('REMOVE', 'Remove', 'Remove this object from the list'),
        ('INCLUDE', 'Include', 'It darkens (AO) or blocks the light of (LO) this object'),
        ('EXCLUDE', 'Exclude', 'It never darkens (AO) or blocks the light of (LO) this object'),
        ('CHILDREN', 'With Its Children', "The row also covers the object's children at every depth (a row on a "
         "child wins)"),
        ('CLEAR', 'Clear', 'Empty the list')], options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        return cls.bl_rna.properties['action'].enum_items[properties.action].description

    def execute(self, context):
        obj = bpy.data.objects.get(self.object)
        if obj is None:
            return {'CANCELLED'}
        s = obj.fss_ao_bake
        refs = s.lo_custom if self.which == 'LO' else s.custom
        if self.action == 'CLEAR':
            refs.clear()
            return {'FINISHED'}
        if not 0 <= self.index < len(refs):
            return {'CANCELLED'}
        if self.action == 'REMOVE':
            refs.remove(self.index)
        elif self.action == 'CHILDREN':
            refs[self.index].children = not refs[self.index].children
        else:
            refs[self.index].ignore = self.action == 'EXCLUDE'
        return {'FINISHED'}


class FSS_UL_BakeOccluders(bpy.types.UIList):
    """Decision 23: each row `[X] [+ | -] [C] name`: X removes it, + or - includes or excludes the object, C switches
    its children with it."""

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        which = 'LO' if active_propname == 'lo_custom_index' else 'AO'
        obj = data.id_data
        row = layout.row(align=True)

        def op(action, icon_, depress=False):
            o = row.operator('fss.bake_occluder_row', text='', icon=icon_, depress=depress)
            o.object, o.which, o.index, o.action = obj.name, which, index, action
        op('REMOVE', 'X')
        if item.object is None:
            row.label(text='(deleted)', icon='ERROR')
            return
        op('INCLUDE', 'ADD', not item.ignore)
        op('EXCLUDE', 'REMOVE', item.ignore)
        op('CHILDREN', 'CON_CHILDOF', item.children)
        sub = row.row(align=True)
        sub.alert = item.ignore
        sub.label(text=item.object.name)


def _blend_methods(layer, tab):
    """Decision 22: the Blend methods a job of this layer and tab can run (hand-off 3b: every method in To Master,
    decision 19)."""
    if tab == 'BAKE' and layer in ('AO', 'LO'):
        return [k for k, _n, _d in blend_mod.MODES]  # light-occlusion journal decision 70: the Blend Run
    if tab == 'TO' and layer != 'NORMAL':  # hand-off 6 (P-6c): the normal Replace only
        return [k for k, _n, _d in blend_mod.MODES]
    return []


GROUP_WORDS = dict(ao='AO', curv='Curvature', lo='LO', gi='GI', albedo='Albedo', rough='Roughness', metal='Metal',
                   emis='Emissive', normal='Normal')


def store_words(g):
    return GROUP_WORDS.get(g, g)


def st_into(context, layer):
    """The From Master tab's Write Into of a layer panel (TEXTURE or VERTEX)."""
    return getattr(context.window_manager.fss_bake_panel, f'into_{layer}')


def to_groups(context, layer):
    """Hand-off 3b: the layers a To Master or From Master of this panel writes (LO and GI: as ticked)."""
    if layer == 'LO':
        s = context.scene.fss_ao_bake
        return [g for g, on in (('lo', s.bake_lo), ('gi', s.bake_gi)) if on]
    return list(TO_GROUPS[layer])


def job_spec(context, layer, tab):
    """What an Enqueue of this layer's tab adds: (kind, overrides, title, fetch what), and why it cannot (''
    when it can)."""
    s = context.scene.fss_ao_bake
    st = context.window_manager.fss_bake_panel
    off = dict(bake_ao=False, curvature=False, vc_ao=False, bake_lo=False, bake_gi=False,
               **{f'bake_{g}': False for g in store.core.CHANNEL_GROUPS},
               apply_ao=False, apply_cm=False, **{f'apply_{g}': False for g in store.core.CHANNEL_GROUPS},
               apply_lo=False, apply_gi=False, to_master=False, to_blend=False, bake_normal=False,
               apply_normal=False)
    title = f"{LAYER[layer]['title'] if layer != 'AO' else 'AO'} {TAB_NAMES[tab]}"
    blend = s.run_kind == 'BLEND' and s.blend_mode in _blend_methods(layer, tab)
    if tab == 'TO':  # hand-off 3b: each layer from its source, Replace or Blend with Master by any method
        to = dict(to_master=True, to_blend=blend, run_kind='REPLACE')
        mode = 'MULTIPLY' if blend and s.blend_mode == 'MULTIPLY' else 'OVERWRITE'  # decision 89's Multiply as before
        if layer == 'AO':
            return queue.BAKE, dict(off, bake_ao=True, vc_ao=True, vc_ao_mode=mode, **to), title, None
        if layer == 'CURV':
            return queue.BAKE, dict(off, curvature=True, **to), title, None
        if layer == 'LO':
            return queue.BAKE, dict(off, bake_lo=bool(s.bake_lo), bake_gi=bool(s.bake_gi), **to), title, None
        if layer == 'NORMAL':  # hand-off 6: Replace only (P-6c)
            return queue.BAKE, dict(off, bake_normal=True, **dict(to, to_blend=False)), title, None
        g = LAYER[layer]['group']
        return queue.BAKE, dict(off, **{f'bake_{g}': True, f'vc_{g}_mode': mode, f'cv_{g}_mode': mode}, **to), \
            title, None
    if tab == 'FROM' and layer == 'LO':  # hand-off 3b: into the texture set's file or the vertex colour
        if st.into_LO == 'VERTEX':
            return queue.FETCH, dict(off), f"{title} (Vertex Color)", 'LO' if s.bake_lo else 'GI'
        return queue.APPLY, dict(off, apply_lo=bool(s.bake_lo), apply_gi=bool(s.bake_gi)), title, None
    if tab == 'FROM':
        g = LAYER[layer]['group']
        if layer not in ('CURV', 'NORMAL') and getattr(st, f'into_{layer}') == 'VERTEX':
            return queue.FETCH, dict(off), f"{title} (Vertex Color)", FETCH_OF[layer]
        key = 'apply_cm' if layer == 'CURV' else f'apply_{g}'
        return queue.APPLY, dict(off, **{key: True}), title, None
    if layer == 'AO' and tab == 'BAKE':
        return queue.BAKE, dict(off, bake_ao=True, run_kind='BLEND' if blend else 'REPLACE'), title, None
    if layer == 'CURV':
        return queue.BAKE, dict(off, curvature=True, run_kind='REPLACE'), title, None
    if layer == 'LO':
        return queue.BAKE, dict(off, bake_lo=bool(s.bake_lo), bake_gi=bool(s.bake_gi),
                                run_kind='BLEND' if blend else 'REPLACE'), title, None
    return queue.BAKE, dict(off), title, None


def enqueue_problem(context, layer, tab):
    """Why Enqueue of this layer's tab cannot add a job ('' when it can), on one line (decision 22: greyed with its
    reason)."""
    from . import ao_bake
    why = ao_bake.ao_unavailable()
    if why:
        return f'Not available: {why}'
    if not bpy.data.filepath:
        return 'Save the file once: the masters are kept beside it'
    if context.mode == 'EDIT_MESH':
        if tab != 'TO' or layer in ('LO', 'CURV', 'NORMAL'):
            return 'Object Mode: in Edit Mode only To Master paints the selected faces'
        return '' if paint_mod.has_selection(context) else 'Select the faces to paint'
    if context.mode != 'OBJECT':
        return 'Object Mode'
    sel = selected_meshes(context)
    if not sel:
        return 'Select the objects'
    s = context.scene.fss_ao_bake
    if tab == 'FROM' and store._state['refreshed'] is None:
        return 'Refresh first'
    if layer == 'LO' and not (s.bake_lo or s.bake_gi):
        return 'Tick LO, GI or both'
    if layer == 'LO' and tab == 'FROM' and st_into(context, 'LO') == 'VERTEX' and s.bake_lo and s.bake_gi:
        return 'Tick LO or GI: they go into the same colour attribute'
    if tab == 'TO':  # hand-off 3b: a source none of the selected objects has (each one without it is skipped)
        for g in to_groups(context, layer):
            whys = [store.source_problem(context.scene, o, g) for o in sel]
            if whys and all(whys):
                return f"{store_words(g)}: {whys[0]}" + (f' ({len(sel)} objects)' if len(sel) > 1 else '')
    if tab == 'FROM':
        kind, over, _t, what = job_spec(context, layer, tab)
        if kind == queue.FETCH:
            from . import ao_bake as ab
            return ab.fetch_problems(context).get(what, '')
        gs = set(to_groups(context, layer)) if layer == 'LO' else {'curv' if layer == 'CURV' else LAYER[layer]['group']}
        for name in sorted(ao_bake.selected_sets(context) or ()):
            mat = bpy.data.materials.get(name)
            if mat is not None:
                probs = ao_bake.target_problems(context, mat, gs)
                if probs:
                    return f'{name}: {probs[0]}'
    return ''


def enqueue_text(context, layer, tab):
    s = context.scene.fss_ao_bake
    if context.mode == 'EDIT_MESH' and tab == 'TO' and layer not in ('LO', 'CURV', 'NORMAL'):  # they do not paint
        objs = paint_mod.edit_objects(context)
        n_f = sum(o.data.total_face_sel for o in objs)
        how = 'Multiply' if s.run_kind == 'BLEND' and s.blend_mode == 'MULTIPLY' else 'Replace'
        return f"Paint {LAYER[layer]['title']} on {n_f} Face{'s' if n_f != 1 else ''} of {len(objs)} " \
               f"Object{'s' if len(objs) != 1 else ''} ({how})"
    n = len(selected_meshes(context))
    _kind, over, title, _w = job_spec(context, layer, tab)
    blend = over.get('run_kind') == 'BLEND' or bool(over.get('to_blend'))
    how = ''
    if tab != 'FROM':
        how = f" (Blend {blend_mod.MODE_NAMES.get(s.blend_mode, '')})" if blend else ' (Replace)'
    return f"Enqueue: {title} on {n} Object{'s' if n != 1 else ''}{how}"


class FSS_OT_BakeEnqueue(bpy.types.Operator):
    bl_idname = 'fss.bake_enqueue'
    bl_label = 'Enqueue'
    bl_description = ("Add a job of this layer's tab for the selected objects to the Jobs Queue, with their values "
                      "as they are now; Run in the Jobs Queue runs it. In Edit Mode, To Master paints the selected "
                      "faces at once")
    bl_options = {'REGISTER'}

    layer: bpy.props.StringProperty(options={'SKIP_SAVE'})
    tab: bpy.props.StringProperty(options={'SKIP_SAVE'})
    hidden: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})  # tests: hidden

    @classmethod
    def description(cls, context, properties):
        why = enqueue_problem(context, properties.layer, properties.tab) if properties.layer else ''
        return f"{cls.bl_description}. Cannot now: {why}" if why else cls.bl_description

    def execute(self, context):
        why = enqueue_problem(context, self.layer, self.tab)
        if why:
            self.report({'WARNING'}, f'Enqueue: {why}')
            return {'CANCELLED'}
        if context.mode == 'EDIT_MESH':
            return self._paint(context)
        kind, over, title, what = job_spec(context, self.layer, self.tab)
        job = queue.enqueue(context, kind, dict(hidden=self.hidden), overrides=over, title=title, what=what)
        self.report({'INFO'}, f'Jobs queue: {queue.label(job)} added')
        return {'FINISHED'}

    def _paint(self, context):
        """Light-occlusion journal decision 64, as Run painted: the object's Custom value on the selected faces,
        Overwrite (Replace) or Multiply (Blend Multiply), in this Blender (the queue does not hold a paint)."""
        from . import ao_bake
        s = context.scene.fss_ao_bake
        g = LAYER[self.layer]['group']
        groups = [g] if g in paint_mod.GROUPS else []
        if g == 'albedo':  # decision 111: the albedo's alpha with it
            groups.append('alpha')
        if not groups:
            self.report({'WARNING'}, f"{LAYER[self.layer]['title']} is not painted")
            return {'CANCELLED'}
        mode = 'MULTIPLY' if s.run_kind == 'BLEND' and s.blend_mode == 'MULTIPLY' else 'OVERWRITE'
        objs = paint_mod.edit_objects(context)
        if store._state['refreshed'] is None or any(o.name not in store._state['by_object'] for o in objs):
            store.refresh(context)
            ao_bake.sync_state(context)
        preview.cancel_copy('the masters painted')
        rep = paint_mod.paint(context, groups, {k: mode for k in groups}, store.bake_folder())
        if rep['painted']:
            preview.drop_baked({stem: set(gs) for stem, gs in rep['painted'].items()})
            preview.request_update()
        head = f"Paint: {len(rep['painted'])} master(s) painted"
        ao_bake._state(context).report = '\n'.join([head] + rep['lines'])
        self.report({'INFO'} if not (rep['refused'] or rep['failed']) else {'WARNING'},
                    head + ('; ' + '; '.join(rep['lines']) if rep['lines'] else ''))
        return {'FINISHED'} if rep['painted'] else {'CANCELLED'}


class FSS_OT_BakePreviewLayer(bpy.types.Operator):
    bl_idname = 'fss.bake_preview_layer'
    bl_label = 'Preview'
    bl_description = 'Show this layer in the viewport as Apply would write it (Selected or All objects), or Off'
    bl_options = {'REGISTER', 'INTERNAL'}

    layer: bpy.props.StringProperty(options={'SKIP_SAVE'})
    mode: bpy.props.EnumProperty(items=[('SELECTED', 'Selected', ''), ('ALL', 'All', ''), ('OFF', 'Off', '')],
                                 options={'SKIP_SAVE'})

    def execute(self, context):
        if self.mode == 'OFF':
            return bpy.ops.fss.ao_preview_off()
        key = self.layer
        if key not in preview.available_layers():
            self.report({'WARNING'}, f'No {preview.NAMES.get(key, key)} master to show (Refresh)')
            return {'CANCELLED'}
        context.scene.fss_ao_bake.preview_layer = key
        op = bpy.ops.fss.ao_preview if self.mode == 'SELECTED' else bpy.ops.fss.ao_preview_all
        return op('INVOKE_DEFAULT') if context.window is not None else op()


# ---------------------------------------------------------------------------------------------------------------------
# Masters (decisions 3, 28)
# ---------------------------------------------------------------------------------------------------------------------

def draw_masters(layout, context):
    header, layout = root_part(layout, 'fss_bake_masters', 'Masters')
    header.operator('fss.ao_bake_refresh', text='Refresh', icon='FILE_REFRESH')
    if layout is None:
        return
    st = context.window_manager.fss_bake_panel
    if not bpy.data.filepath:
        layout.label(text='Save the file once: the masters are kept beside it', icon='ERROR')
    problem = store.index_problems.get(store.bake_folder()) if bpy.data.filepath else None
    if problem:
        layout.label(text=problem, icon='ERROR')
    if store._state['refreshed'] is None:
        layout.label(text='Refresh to see the masters', icon='INFO')
        return
    layout.prop(st, 'masters_layer')
    counts = state_counts(st.masters_layer)
    col = layout.column(align=True)
    for state in STATE_ORDER:
        stems = counts.get(state)
        if not stems and state not in ('UP_TO_DATE', 'MISSING'):
            continue
        row = col.row(align=True)
        row.label(text=STATE_NAMES[state])
        op = row.operator('fss.bake_select_state', text=str(len(stems or ())))
        op.layer, op.state = st.masters_layer, state
    n_ex = len(store._state.get('excluded') or {})
    row = col.row(align=True)
    row.label(text=STATE_NAMES['EXCLUDED'])
    op = row.operator('fss.bake_select_state', text=str(n_ex))
    op.layer, op.state = st.masters_layer, 'EXCLUDED'


# ---------------------------------------------------------------------------------------------------------------------
# Selected Objects (decisions 4, 28, 30, 38)
# ---------------------------------------------------------------------------------------------------------------------

def draw_selected(layout, context):
    """Decision 71: always shown, its rows at the Bake panel's own level."""
    sel = selected_meshes(context)
    obj = shown_object(context, sel)
    if obj is None:
        layout.label(text='Select the objects to bake', icon='INFO')
        return
    names = [o.name for o in sel]
    row = layout.row(align=True)  # decisions 28, 66: [<] 2/43 [>] [name]
    step = row.row(align=True)
    step.alignment = 'LEFT'
    step.operator('fss.ao_object_step', text='', icon='TRIA_LEFT').step = -1
    step.label(text=f'{names.index(obj.name) + 1}/{len(sel)}')
    step.operator('fss.ao_object_step', text='', icon='TRIA_RIGHT').step = 1
    op = row.operator('fss.bake_select_object', text=obj.name, icon='OBJECT_DATA')
    op.name, op.copies = obj.name, False
    item = item_of(obj)
    copies = copies_of(context, obj)
    row = layout.row(align=True)
    if len(copies) > 1:
        op = row.operator('fss.bake_select_object', text=f'{len(copies)} Copies', icon='LINKED')
        op.name, op.copies = obj.name, True
    what, second = motion_text(obj, item)
    row.label(text=what, icon='ANIM' if what not in ('Static', 'Refresh to see the motion') else 'NONE')
    if second:
        layout.label(text=second, icon='BLANK1')
    if layout_prefix('AO') is None:  # decision 62: each layer's own, in its panel
        value_row(layout, 'master_layout', obj, sel, 'Master UV Layout')  # decisions 30, 48: the mesh's
    text, ratio = master_size(item) if layout_prefix('AO') is None else ('', None)
    if text:
        row = layout.row(align=True)
        row.label(text=text, icon='BLANK1')
        if ratio is not None:  # decision 38: red below 1 x the texture's density
            sub = row.row(align=True)
            sub.alert = ratio < 1.0
            sub.label(text=f'{ratio:.2f} x texture')
    body = section(layout, 'fss_bake_sel_layout', 'Master Layout') if layout_prefix('AO') is None else None
    if body is not None:
        draw_layout_values(body, context, obj, sel)
    for key, _title, _g, _t in LAYERS:
        draw_layer_box(layout, context, key)


def draw_layout_values(layout, context, obj, sel, prefix=''):
    """Decision 48: the master's layout values, the mesh's (Fold Unwrap's angle, shape cut and seams, the density);
    prefix 'normal_': the Normal master's own (decision 62)."""
    method = resolved(context, f'{prefix}master_layout', obj)
    if method == 'OBJECT_UV':
        layout.label(text="Object UV: the object's own UV map", icon='INFO')
        return
    value_row(layout, f'{prefix}fold_angle', obj, sel, 'Fold Angle')
    if method == 'AUTO':
        value_row(layout, f'{prefix}shape_cut', obj, sel, 'Shape Cut')
        value_row(layout, f'{prefix}split_seams', obj, sel, 'Split at Marked Seams')
    value_row(layout, f'{prefix}density_mode', obj, sel, 'Master Density')
    if resolved(context, f'{prefix}density_mode', obj) == 'PX_CM':
        value_row(layout, f'{prefix}density_px_cm', obj, sel, 'px/cm')
    else:
        value_row(layout, f'{prefix}density_factor', obj, sel, 'x Texture')


def draw_layer_box(layout, context, layer):
    """Decision 69: a layer of the shown object: its box, closed at first, the state in its header."""
    obj = shown_object(context)
    if obj is None:
        return
    header, body = layer_box(layout, f'fss_bake_layer_{layer}', LAYER[layer]['title'])
    text, icon = state_line(obj, item_of(obj), layer)
    header.label(text=text, icon=icon)
    if body is not None:
        draw_layer(body, context, layer)


def draw_layer(layout, context, layer):
    """One layer panel of the shown object (decision 5): the tabs, the tab's rows, Add Job, Preview."""
    sel = selected_meshes(context)
    obj = shown_object(context, sel)
    if obj is None:
        return
    st = context.window_manager.fss_bake_panel
    tabs = LAYER[layer]['tabs']
    if len(tabs) > 1:
        layout.row(align=True).prop(st, f'tab_{layer}', expand=True)
    tab = getattr(st, f'tab_{layer}')
    item = item_of(obj)
    if layer == 'AO':
        if tab == 'BAKE':
            draw_ao_bake(layout, context, obj, sel, item)
        elif tab == 'TO':
            draw_ao_to(layout, context, obj, sel)
        else:
            draw_from(layout, context, obj, layer)
    elif layer == 'LO':
        if tab == 'BAKE':
            draw_lo_bake(layout, context, obj, sel, item)
        elif tab == 'TO':
            draw_lo_to(layout, context, obj, sel)
        else:
            draw_lo_from(layout, context, obj, sel)
    elif layer == 'CURV':
        if tab == 'BAKE':
            value_row(layout, 'curv_width', obj, sel)
        elif tab == 'TO' and context.mode != 'EDIT_MESH':  # Edit Mode paints; the curvature is not painted
            draw_source(layout, context, obj, sel, 'curv')
        else:
            draw_from(layout, context, obj, layer)
    elif layer == 'NORMAL':  # hand-off 6
        if tab == 'TO':
            draw_normal_to(layout, context, obj, sel)
        else:
            draw_from(layout, context, obj, layer)
    elif tab == 'TO':
        draw_channel_to(layout, context, obj, sel, item, layer)
    else:
        draw_from(layout, context, obj, layer)
    if tab != 'FROM' and layer != 'NORMAL' and context.mode != 'EDIT_MESH':  # decision 62: the layer's own layout
        draw_layer_layout(layout, context, obj, sel, item, layer)
    draw_add_job(layout, context, layer, tab)


def frames_baked(obj, scene):
    """The frames the object's AO bakes in: its Frames when it moves or something moves against it (the last
    Refresh; before one, when it or a parent moves), else 1 (decision 34)."""
    from . import ao_bake
    info = ao_bake._motion_info(obj)
    moves = store.is_mover(obj, scene) if info is None else bool(info['mover'] or info['against'])
    return store.pose_count(obj, scene) if moves else 1


def draw_ao_bake(layout, context, obj, sel, item):
    """Decision 18: Ambient Occlusion's Bake Master."""
    from . import ao_bake
    scene = context.scene
    o = obj.fss_ao_bake
    old_row(layout, 'poses', obj, sel, 'Frames', 'pose_mode',
            extra=lambda r, g: r.prop(g, 'poses', text='') if g.pose_mode == 'MANUAL' else None)
    if frames_baked(obj, scene) > 1:  # decision 18: with 2 or more frames
        old_row(layout, 'pose_combine', obj, sel, 'Frame Blending')
    copies = copies_of(context, obj)
    if len(copies) > 1:  # decision 47: one master for the copies
        old_row(layout, 'combine', obj, sel, 'Shared Mesh Blending')
        names = ao_bake.selected_copies(context, obj.data)
        if len(names) > 1:  # decision 18: with several copies selected
            layout.prop(obj.data.fss_ao_shared, 'bake_copy', text='Bake Copy')
        if store.shared_combine(obj.data, scene) == 'ONE':  # decision 77: the copy One Instance bakes
            if item is not None and item.get('combine') == 'ONE':  # from the last Refresh
                shown = item.get('baked_from')
                if shown:
                    layout.label(text=f'One Instance: baked from {shown}', icon='INFO')
                else:
                    shown = min(item['users'])
                    layout.label(text=f'One Instance: {shown} (first by name)', icon='INFO')
                choice = ao_bake.bake_copy_choice(context, obj.data, names)
                if choice and choice != shown:
                    layout.label(text=f'Enqueue bakes {choice}', icon='BLANK1')
    old_row(layout, 'occluders', obj, sel, 'Occluders')
    if o.occluders == 'CUSTOM':  # decisions 23, 60
        layout.prop(o, 'custom_scene', text='Scene as Occluders')
        layout.template_list('FSS_UL_BakeOccluders', 'ao', o, 'custom', o, 'custom_index', rows=3)
        row = layout.row(align=True)
        row.prop(o, 'pick', text='Pick', icon='EYEDROPPER')
        op = row.operator('fss.bake_occluder_row', text='Clear', icon='TRASH')
        op.object, op.which, op.action = obj.name, 'AO', 'CLEAR'
    info = ao_bake._motion_info(obj)
    if info is not None and info['against']:
        rng = info['pose_range']
        n = len(info['against'])
        span = f', frames {rng[0]:g} to {rng[1]:g}' if rng else ''
        layout.label(text=f"{'Moves against' if info['mover'] else 'Moving nearby:'} {n} object"
                          f"{'s' if n != 1 else ''}{span}", icon='INFO')
    ao_bake._draw_blends(layout, item, 0)
    body = section(layout, 'fss_bake_ao_detected', 'Detected Occluders')
    if body is not None:
        ao_bake.draw_detected(body, context, obj, o)
    adv = section(layout, 'fss_bake_ao_advanced', 'Advanced')
    if adv is not None:
        draw_ao_advanced(adv, context, obj, sel, copies)


def draw_ao_advanced(col, context, obj, sel, copies):
    scene = context.scene
    value_row(col, 'distance', obj, sel, 'Max Distance')
    value_row(col, 'auto_distance', obj, sel)
    if resolved(context, 'auto_distance', obj):
        value_row(col, 'auto_distance_factor', obj, sel)
        first = sorted(copies, key=lambda u: u.name)[0] if len(copies) > 1 else obj
        col.label(text=f'Distance used: {store.item_distance(first, scene) * 1000:.4g} mm', icon='DRIVER_DISTANCE')
    value_row(col, 'falloff', obj, sel, 'Distance Falloff')
    if resolved(context, 'falloff', obj):
        value_row(col, 'falloff_steps', obj, sel)
        value_row(col, 'falloff_curve', obj, sel, 'Falloff Curve')
    if frames_baked(obj, scene) > 1 or len(copies) > 1:
        value_row(col, 'sample_quality', obj, sel, 'Blending Quality')
    baker = scene.fss_ao_bake.baker  # decision 18: the samples of the baker set in General; Auto: one row each
    if baker != 'CYCLES':
        value_row(col, 'optix_samples', obj, sel, 'FSS OptiX Samples')
    if baker != 'OPTIX':
        value_row(col, 'samples', obj, sel, 'Cycles Samples')
    value_row(col, 'denoise', obj, sel)
    if resolved(context, 'denoise', obj):
        value_row(col, 'dn_strength', obj, sel)
        value_row(col, 'dn_method', obj, sel)
        if resolved(context, 'dn_method', obj) == 'FILTER':
            body = section(col, 'fss_bake_ao_filter', 'Filter')
            if body is not None:
                for key, text in (('dn_radius', None), ('dn_levels', None), ('dn_detail', None),
                                  ('dn_normal', None), ('dn_curv_mode', 'Curvature'), ('dn_curv_threshold', None),
                                  ('dn_noise', None)):
                    if key == 'dn_curv_threshold' and resolved(context, 'dn_curv_mode', obj) == 'OFF':
                        continue
                    value_row(body, key, obj, sel, text)
            if resolved(context, 'dn_curv_mode', obj) != 'OFF':
                value_row(col, 'curv_width', obj, sel, 'Curvature Width')


def draw_ao_to(layout, context, obj, sel):
    """AO's To Master (hand-off 3b, decisions 10, 27): its source (the ORM's red, a texture file, a vertex colour's
    component, the object's value), or in Edit Mode the object's AO value painted on the selected faces
    (light-occlusion journal decision 64)."""
    if context.mode == 'EDIT_MESH':
        layout.prop(obj.fss_ao_bake, 'ao_value', slider=True)
        return
    draw_source(layout, context, obj, sel, 'ao')


def draw_source(layout, context, obj, sel, g):
    """Hand-off 3b (decisions 10, 27): a layer's To Master source and its rows: Texture File (the file and the UV
    map), Texture Slot (the slot's textures), Vertex Color (Read), the component a grey layer reads, Custom (the
    object's value); a source the object does not have says why (its Enqueue is greyed when no selected object has
    it)."""
    o = obj.fss_ao_bake
    value_row(layout, f'{g}_source', obj, sel, 'Source' if g not in ('lo', 'gi') else f'{store_words(g)} Source')
    src = resolved(context, f'{g}_source', obj)
    if src == 'TEXTURE_FILE':
        layout.prop(o, f'tex_file_{g}', text='File')
        mesh = obj.data
        if getattr(mesh, 'uv_layers', None) is not None:
            layout.prop_search(o, f'tex_uv_{g}', mesh, 'uv_layers', text='UV Map')
    elif src == 'TEXTURE_SLOT' and g in store.SLOT_PROPS:
        packed = store.slot_packed(obj, g)
        files = sorted({os.path.basename(p) + (' (packed)' if i in packed else '')
                        for i, p in store.slot_files(obj, g).items() if p})
        row = layout.row(align=True)
        row.label(text=store.SLOT_WORDS[g] + ('' if g in ('albedo', 'emis', 'normal') else
                                               f" {dict(ao='Red', rough='Green', metal='Blue')[g]}"))
        row.label(text=', '.join(files[:2]) + (' ...' if len(files) > 2 else '') if files else '-')
    elif src == 'VERTEX_COLOR':
        value_row(layout, 'vc_attribute', obj, sel, 'Read')
    if src in ('VERTEX_COLOR', 'TEXTURE_FILE') and f'{g}_comp' in values.SPEC:
        value_row(layout, f'{g}_comp', obj, sel, 'Component')
    if src == 'CUSTOM' and g in ('ao', 'curv'):
        layout.prop(o, f'{g}_value', slider=True)
    why = store.source_problem(context.scene, obj, g, src)
    if why:
        row = layout.row()
        row.alert = True
        row.label(text=f'{obj.name}: {why}', icon='ERROR')


def draw_lo_to(layout, context, obj, sel):
    """Hand-off 3b (decision 24): LO and GI's To Master, per master (as ticked) from a texture file or a vertex
    colour."""
    s = context.scene.fss_ao_bake
    row = layout.row(align=True)
    row.label(text='Write')
    row.prop(s, 'bake_lo', text='LO', toggle=True)
    row.prop(s, 'bake_gi', text='GI', toggle=True)
    if context.mode == 'EDIT_MESH':  # Edit Mode paints; LO and GI are not painted (Enqueue says Object Mode)
        return
    for g in to_groups(context, 'LO'):
        draw_source(layout.column(align=True), context, obj, sel, g)


def draw_lo_from(layout, context, obj, sel):
    """Hand-off 3b (decisions 14, 15, 24): LO and GI (as ticked) into the texture set's file (<material>.lo.png grey,
    .gi.png RGB in the AO's Output Folder) or into the object's colour attribute (Read: LO into its component, GI
    into the colour, one at a time). In the texture, the LO also goes through AO's Occlusion (AO with LO)."""
    from . import ao_bake
    s = context.scene.fss_ao_bake
    st = context.window_manager.fss_bake_panel
    row = layout.row(align=True)
    row.label(text='Write')
    row.prop(s, 'bake_lo', text='LO', toggle=True)
    row.prop(s, 'bake_gi', text='GI', toggle=True)
    layout.row(align=True).prop(st, 'into_LO', expand=True)
    if st.into_LO == 'VERTEX':
        attr = resolved(context, 'vc_attribute', obj)
        row = layout.row(align=True)
        row.label(text='Read')
        row.label(text={'SECOND': 'Second Color Attribute', 'ACTIVE': 'Active Attribute'}.get(attr, attr))
        if s.bake_lo:
            value_row(layout, 'lo_comp', obj, sel, 'LO Component')
        if s.bake_gi:
            layout.label(text='GI into the colour (red, green, blue)', icon='INFO')
        return
    if store._state['refreshed'] is None:
        layout.label(text='Refresh to see the texture sets', icon='INFO')
        return
    layout.prop(st, 'from_set')
    material = bpy.data.materials.get(st.from_set)
    if material is None:
        return
    a = material.fss_ao_apply
    row = layout.row(align=True)
    row.prop(a, 'use', text='')
    row.label(text=material.name, icon='MATERIAL')
    draw_write(layout, context, a)
    col = layout.column(align=True)
    col.prop(s, 'output_folder')
    shared_line(col, 'output_folder', 'LO')
    for g in to_groups(context, 'LO'):
        col.label(text=f'{apply_mod.channel_name(material, g)}', icon='FILE')
    for problem in ao_bake.target_problems(context, material, set(to_groups(context, 'LO'))):
        layout.label(text=problem, icon='ERROR')
    adv = section(layout, 'fss_bake_lo_from_advanced', 'Advanced')
    if adv is not None:
        adv.prop(s, 'padding')
        shared_line(adv, 'padding', 'LO')


def draw_lo_bake(layout, context, obj, sel, item):
    """Decision 24: Lights Occlusion and GI's Bake Master."""
    from . import ao_bake
    s = context.scene.fss_ao_bake
    o = obj.fss_ao_bake
    row = layout.row(align=True)
    row.label(text='Bake')
    row.prop(s, 'bake_lo', text='LO', toggle=True)
    row.prop(s, 'bake_gi', text='GI', toggle=True)
    old_row(layout, 'lo_poses', obj, sel, 'Frames', 'lo_pose_mode',
            extra=lambda r, g: r.prop(g, 'lo_poses', text='') if g.lo_pose_mode == 'MANUAL' else None)
    own, shared_n = store.lo_pose_count(obj, context.scene), store.lo_pose_count_shared(obj, context.scene)
    if shared_n > own:  # decision 74
        layout.label(text=f'Baked in {shared_n} frames: another copy of its mesh has {shared_n}', icon='INFO')
    old_row(layout, 'lo_flatten', obj, sel, 'Flatten LO')
    flat = store.lo_flatten(obj, context.scene, item)
    if item is not None and flat != item.get('lo_flat'):  # decision 54
        words = {'WHITE': 'white', 'MEAN': 'mean'}
        layout.label(text=f"Used: {words.get(item.get('lo_flat'), 'as baked')} until a bake", icon='INFO')
    n_lo = sum(1 for r in o.lo_custom if r.object is not None)
    body = section(layout, 'fss_bake_lo_occluders', f'Light Occluders: Scene + {n_lo} listed' if n_lo
                   else 'Light Occluders: Scene', default_closed=False)
    if body is not None:
        body.template_list('FSS_UL_BakeOccluders', 'lo', o, 'lo_custom', o, 'lo_custom_index', rows=3)
        row = body.row(align=True)
        row.prop(o, 'lo_pick', text='Pick', icon='EYEDROPPER')
        op = row.operator('fss.bake_occluder_row', text='Clear', icon='TRASH')
        op.object, op.which, op.action = obj.name, 'LO', 'CLEAR'
    movers = (store._state.get('lo_scene') or {}).get('movers')
    if item is not None and store.lo_pose_count(obj, context.scene) > 1 and not movers and not item.get('mover'):
        layout.label(text='Nothing that blocks light moves: one LO view', icon='INFO')
    ao_bake._draw_blends(layout, item, 1)
    adv = section(layout, 'fss_bake_lo_advanced', 'Advanced')
    if adv is not None:
        value_row(adv, 'lo_bounce', obj, sel, 'Bounce Surfaces')
        if resolved(context, 'lo_bounce', obj) == 'SURFACE':
            value_row(adv, 'lo_loss_scale', obj, sel)
            value_row(adv, 'lo_grey', obj, sel, 'Fallback Grey')
        else:
            value_row(adv, 'lo_grey', obj, sel, 'Lost per Bounce')
        value_row(adv, 'lo_passthrough', obj, sel)
        if resolved(context, 'lo_passthrough', obj):
            value_row(adv, 'lo_passthrough_amount', obj, sel)
        value_row(adv, 'lo_bounces', obj, sel)
        value_row(adv, 'lo_samples', obj, sel)
        if layout_prefix('LO') is None:  # decision 62: LO's own density in its Master Layout box
            value_row(adv, 'lo_density', obj, sel)
        if s.baker != 'CYCLES' and not native.available()[0]:
            adv.label(text='LO and GI bake with Cycles here', icon='INFO')


def draw_normal_to(layout, context, obj, sel):
    """Hand-off 6: the normal's To Master source (Texture Slot, Texture File, Material, Mesh) and the space its
    normal map is in; Replace only, nothing painted in Edit Mode."""
    if context.mode == 'EDIT_MESH':
        layout.label(text='The normal is not painted: Object Mode', icon='INFO')
        return
    draw_source(layout, context, obj, sel, 'normal')
    if resolved(context, 'normal_source', obj) in ('TEXTURE_SLOT', 'TEXTURE_FILE'):
        value_row(layout, 'normal_map_space', obj, sel, 'Space')
    adv = section(layout, 'fss_bake_normal_layout', 'Master Layout')  # decision 62: its own layout, the mesh's
    if adv is not None:
        value_row(adv, 'normal_master_layout', obj, sel, 'Master UV Layout')
        draw_layout_values(adv, context, obj, sel, 'normal_')


def draw_channel_to(layout, context, obj, sel, item, layer):
    """Decision 27 over what the bake does today: the source (Material, Vertex Color, Custom), the object's Custom
    value, the colour attribute; a shared mesh's Bake Copy, the Emissive's Shared Mesh Blending; Advanced: Samples."""
    from . import ao_bake
    g = LAYER[layer]['group']
    o = obj.fss_ao_bake
    if context.mode == 'EDIT_MESH':  # light-occlusion journal decision 64: the value painted on the selected faces
        layout.prop(o, f'{g}_value', slider=True)
        if g == 'albedo':
            layout.prop(o, 'albedo_alpha', slider=True)
        return
    draw_source(layout, context, obj, sel, g)  # hand-off 3b: Texture Slot and Texture File too
    src = resolved(context, f'{g}_source', obj)
    if src == 'CUSTOM':
        layout.prop(o, f'{g}_value', slider=True)
        if g == 'albedo':
            layout.prop(o, 'albedo_alpha', slider=True)
        differ = [o2.name for o2 in sel if repr(paint_mod.custom_value(o2, g)) != repr(paint_mod.custom_value(obj, g))]
        if differ:
            row = layout.row()
            row.alert = True
            row.label(text='The selected objects\' values differ: each bakes its own', icon='ERROR')
    copies = copies_of(context, obj)
    if len(copies) > 1:
        if g == 'emis':  # decision 87: the emissive combined over the copies
            old_row(layout, 'combine', obj, sel, 'Shared Mesh Blending')
        elif len(ao_bake.selected_copies(context, obj.data)) > 1:
            layout.prop(obj.data.fss_ao_shared, 'bake_copy', text='Bake Copy')
    adv = section(layout, f'fss_bake_{g}_advanced', 'Advanced')
    if adv is not None:
        value_row(adv, 'channel_samples', obj, sel, 'Samples')


# P-8c (hand-off 8): From Master's settings that stay shared between layers, and the layers sharing them
SHARED = {'target': ('AO', 'Roughness', 'Metal'),  # one ORM texture per texture set
          'padding': ('AO', 'Roughness', 'Metal', 'LO', 'GI'),
          'output_folder': ('AO', 'Roughness', 'Metal', 'LO', 'GI', 'Normal')}
SHARED_OWN = {'AO': ('AO',), 'ROUGH': ('Roughness',), 'METAL': ('Metal',), 'LO': ('LO', 'GI'), 'NORMAL': ('Normal',)}


def words_and(words):
    words = list(words)
    return ' and '.join(words) if len(words) < 3 else ', '.join(words[:-1]) + ' and ' + words[-1]


def shared_text(prop, layer):
    """The line under a shared row (P-8c): the other layers it is shared with."""
    others = [w for w in SHARED[prop] if w not in SHARED_OWN.get(layer, ())]
    return f'Shared with {words_and(others)}'


def shared_line(layout, prop, layer):
    layout.label(text=shared_text(prop, layer), icon='LINKED')


def draw_from(layout, context, obj, layer):
    """From Master over today's Apply and Fetch (decisions 14, 15, 93): Write Into the texture set (its targets) or
    the vertex colour; the set named with how many objects share it."""
    from . import ao_bake
    s = context.scene.fss_ao_bake
    st = context.window_manager.fss_bake_panel
    g = 'curv' if layer == 'CURV' else LAYER[layer]['group']
    if layer not in ('CURV', 'NORMAL'):  # hand-off 6: the normal has no vertex colour target
        layout.row(align=True).prop(st, f'into_{layer}', expand=True)
        if getattr(st, f'into_{layer}') == 'VERTEX':
            what = FETCH_OF[layer]
            attr = resolved(context, 'vc_attribute', obj)
            layout.label(text={'ORM': 'AO in red, roughness in green, metal in blue',
                               'ALBEDO': 'The albedo colour', 'EMIS': 'The emissive colour'}[what], icon='INFO')
            row = layout.row(align=True)
            row.label(text='Read')
            row.label(text={'SECOND': 'Second Color Attribute', 'ACTIVE': 'Active Attribute'}.get(attr, attr))
            return
    if store._state['refreshed'] is None:
        layout.label(text='Refresh to see the texture sets', icon='INFO')
        return
    layout.prop(st, 'from_set')
    material = bpy.data.materials.get(st.from_set)
    if material is None:
        return
    row = store._state['sets'].get(material.name) or {}
    n = len({u for k in row.get('items', ()) for u in store._state['items'][k]['users']})
    a = material.fss_ao_apply
    row = layout.row(align=True)
    row.prop(a, 'use', text='')  # today's texture-set list's tick: From Master writes the set only while ticked
    row.label(text=f'{material.name}: {n} object{"s" if n != 1 else ""} write it', icon='MATERIAL')
    draw_write(layout, context, a)
    col = layout.column(align=True)
    if g in ('ao', 'rough', 'metal'):
        r = col.row(align=True)
        r.label(text='Target')
        r.prop(a, 'target', expand=True)
        shared_line(col, 'target', layer)  # P-8c: one ORM texture per texture set
        if g == 'ao' and any((it.get('lo_base') or {}).get('lo', 'MISSING') not in ('MISSING', 'WHITE')
                             for it in store._state['items'].values() if material.name in it['sets']):
            col.prop(s, 'apply_occlusion', text='Occlusion')
            if s.apply_occlusion != 'AO':
                for prop in ('preview_lo_level', 'preview_lo_contrast', 'preview_lo_pivot', 'preview_lo_base'):
                    col.prop(s, prop)
        if g == 'ao':  # occlusion-dither journal decision 1
            col.prop(a, 'dither')
        if a.target == 'FILE':
            col.prop(s, 'output_folder')
            shared_line(col, 'output_folder', layer)
            if g == 'ao':
                col.prop(a, 'file_name')
            else:
                col.label(text=f'{apply_mod.channel_name(material, g)} beside it', icon='FILE')
        elif g != 'ao':
            col.label(text=f"Into the ORM texture's {'green' if g == 'rough' else 'blue'}", icon='INFO')
    elif g == 'curv':
        col.prop(s, 'curv_output_folder')
        col.prop(a, 'curv_file_name')
    elif g == 'normal':  # hand-off 6: Texture Set or Separate File, Tangent or Object space
        from . import ao_bake_normal_apply as nm_apply
        r = col.row(align=True)
        r.label(text='Target')
        r.prop(a, 'normal_target', expand=True)
        r = col.row(align=True)
        r.label(text='Space')
        r.prop(a, 'normal_space', expand=True)
        if a.normal_target == 'FILE':
            col.prop(s, 'output_folder')
            shared_line(col, 'output_folder', layer)
            col.label(text=nm_apply.normal_file_name(material), icon='FILE')
    else:
        ao_bake._draw_channel_target(col, context, s, a, material, g)
    for problem in ao_bake.target_problems(context, material, {g}):
        layout.label(text=problem, icon='ERROR')
    adv = section(layout, f'fss_bake_{g}_from_advanced', 'Advanced')
    if adv is None:
        return
    col = adv.column(align=True)
    if g == 'ao':
        ao_bake.draw_ao_target_advanced(col, context, s, a, material,
                                        shared=lambda lay, prop: shared_line(lay, prop, layer))
    elif g == 'curv':
        ao_bake._draw_size(col, a, 'curv_resolution', os.path.join(apply_mod.output_folder(context.scene, 'curv'),
                                                                   apply_mod.curvature_name(material)))
        col.prop(s, 'curv_padding')
    elif g in ('albedo', 'emis'):
        ao_bake._draw_channel_advanced(col, context, s, a, material, g)
    elif g == 'normal':
        from . import ao_bake_normal_apply as nm_apply
        if a.normal_target == 'FILE':  # P-8b: the Normal's own Resolution
            ao_bake._draw_size(col, a, 'normal_resolution', os.path.join(apply_mod.output_folder(context.scene),
                                                                         nm_apply.normal_file_name(material)))
        col.prop(s, 'normal_padding')
    else:
        col.prop(s, 'padding')
        shared_line(col, 'padding', layer)


def draw_write(layout, context, a):
    """Decision 60: the texture set's Write; its Default names Default Settings' value ("Default (Selected Objects
    Only)", decision 17)."""
    row = layout.row(align=True)
    row.label(text='Write')
    row.prop(a, 'write', text='')


def draw_add_job(layout, context, layer, tab):
    """Decision 22: Replace Master or Blend with Master and Blend's method (Bake Master and To Master), Enqueue
    naming the layer, the tab, the objects (in Edit Mode the faces) and the blend, greyed with its reason."""
    s = context.scene.fss_ao_bake
    body = section(layout, f'fss_bake_{layer}_add_job', 'Add Job', default_closed=False, line=True)
    if body is None:
        return
    methods = _blend_methods(layer, tab)
    if tab != 'FROM' and context.mode != 'EDIT_MESH' or (context.mode == 'EDIT_MESH' and tab == 'TO'):
        row = body.row(align=True)
        row.prop_enum(s, 'run_kind', 'REPLACE', text='Replace Master')
        sub = row.row(align=True)
        sub.enabled = bool(methods)
        sub.prop_enum(s, 'run_kind', 'BLEND', text='Blend with Master')
        if s.run_kind == 'BLEND' and methods:
            row = body.row(align=True)
            row.prop(s, 'blend_mode', text='Method')
            if s.blend_mode == 'AVERAGE':
                row.prop(s, 'blend_weight')
            if s.blend_mode not in methods:
                body.label(text=f"{blend_mod.MODE_NAMES[s.blend_mode]}: not for {TAB_NAMES[tab]} here: Replace",
                           icon='INFO')
            elif tab == 'BAKE':
                body.label(text=f'In frame {context.scene.frame_current}, as one frame', icon='INFO')
    why = enqueue_problem(context, layer, tab)
    row = body.row()
    row.scale_y = 1.3
    row.enabled = not why
    op = row.operator('fss.bake_enqueue', text=enqueue_text(context, layer, tab), icon='ADD')
    op.layer, op.tab = layer, tab
    if why:
        body.label(text=why, icon='INFO')


def draw_preview(layout, context):
    """Decision 74: one line for every layer, under the Jobs Queue: the layer shown, and Selected, All, Off (decision
    22, pressed as the preview is). Under it only the layer's own display values (LO, GI and the combinations) and
    the preview's notes."""
    s = context.scene.fss_ao_bake
    key = preview.current_layer(s)  # None without masters
    on = bool(preview._state['on'])
    sel = preview._state['need'] is not None
    col = layout.box().column()
    line = col.split(factor=0.55)
    pick = line.row(align=True)
    name = pick.row()
    name.alignment = 'LEFT'
    name.label(text='Layer')
    name.label(text='', icon='HIDE_OFF')  # the eye: this line is the preview
    if key is not None and preview.stored_layer(s) == key:
        pick.prop(s, 'preview_layer', text='')
    else:  # no masters, or none of the stored choice: the first layer that has one
        menu = pick.row()
        menu.enabled = key is not None
        menu.prop_menu_enum(s, 'preview_layer', text=preview.NAMES[key] if key is not None else 'No Masters')
    row = line.row(align=True)
    for mode, text, pressed in (('SELECTED', 'Selected', on and sel), ('ALL', 'All', on and not sel),
                                ('OFF', 'Off', not on)):
        sub = row.row(align=True)
        sub.enabled = key is not None or on
        op = sub.operator('fss.bake_preview_layer', text=text, depress=pressed)
        op.layer, op.mode = key or '', mode
    if key == 'ALBEDO_GI':
        col.prop(s, 'preview_gi_strength')
    if key == 'NORMAL':  # decision 81
        row = col.split(factor=0.55)
        row.label(text='Space')
        row.row(align=True).prop(s, 'preview_normal_space', expand=True)
    if key in preview.M_LAYERS:
        values_col = col.column(align=True)
        for prop in ('preview_lo_level', 'preview_lo_contrast', 'preview_lo_pivot'):
            values_col.prop(s, prop)
        if key in preview.LO_BASE_LAYERS:
            values_col.prop(s, 'preview_lo_base')
    if key in preview.OCCLUSION_LAYERS:
        row = col.row(align=True)
        row.prop(s, 'preview_lo_albedo')
        row.prop(s, 'preview_lo_full')
    if on:
        for note in preview._state['notes'][:3]:
            col.label(text=note, icon='BLANK1')


# ---------------------------------------------------------------------------------------------------------------------
# Default Settings (decisions 16, 39)
# ---------------------------------------------------------------------------------------------------------------------

DEFAULT_KEYS = {
    'GENERAL': ['baker', 'device', 'threads', 'run_mode', 'poses_static', 'poses', 'master_layout',
                'preview_resolution', 'preview_depth', 'fold_angle', 'shape_cut', 'split_seams', 'density_mode',
                'density_px_cm', 'density_factor', 'apply_write'],
    'AO': ['pose_combine', 'shared_combine', 'occluders', 'distance', 'auto_distance',
           'auto_distance_factor', 'falloff', 'falloff_steps', 'falloff_curve', 'sample_quality', 'samples',
           'optix_samples', 'denoise', 'dn_method', 'dn_strength', 'dn_radius', 'dn_levels', 'dn_detail',
           'dn_normal', 'dn_curv_mode', 'dn_curv_threshold', 'dn_noise', 'ao_source', 'ao_comp'],
    'LO': ['lo_flatten', 'lo_bounce', 'lo_grey', 'lo_loss_scale', 'lo_passthrough',
           'lo_passthrough_amount', 'lo_bounces', 'lo_samples', 'lo_density', 'lo_source', 'gi_source', 'lo_comp'],
    'CURV': ['curv_width', 'curv_source', 'curv_comp'],
    'ALBEDO': ['vc_albedo', 'cv_albedo', 'tex_albedo', 'vc_attribute', 'channel_samples'],
    'ROUGH': ['vc_rough', 'cv_rough', 'tex_rough', 'rough_comp', 'vc_attribute', 'channel_samples'],
    'METAL': ['vc_metal', 'cv_metal', 'tex_metal', 'metal_comp', 'vc_attribute', 'channel_samples'],
    'EMIS': ['vc_emis', 'cv_emis', 'tex_emis', 'vc_attribute', 'channel_samples'],
    'NORMAL': ['normal_source', 'normal_map_space', 'normal_padding', 'normal_master_layout', 'normal_fold_angle',
               'normal_shape_cut', 'normal_split_seams', 'normal_density_mode', 'normal_density_px_cm',
               'normal_density_factor'],  # hand-off 6, decision 62
}
# bake panel decision 62 (hand-off 7): each layer's Reset resets its own layout settings; General holds none (its old
# master layout properties stay for the rule before it and the tests' recorded values)
for _layer, _p in (('AO', 'ao'), ('CURV', 'curv'), ('LO', 'lo'), ('ALBEDO', 'albedo'), ('ROUGH', 'rough'),
                   ('METAL', 'metal'), ('EMIS', 'emis')):
    DEFAULT_KEYS[_layer] += [f'{_p}_{k}' for k in LAYOUT_SUFFIXES]
DEFAULT_KEYS['GENERAL'] = [k for k in DEFAULT_KEYS['GENERAL'] if k not in LAYOUT_SUFFIXES]
DEFAULT_KEYS['LO'] = [k for k in DEFAULT_KEYS['LO'] if k != 'lo_density']


def draw_default_settings(layout, context):
    _header, layout = root_part(layout, 'fss_bake_defaults', 'Default Settings')
    if layout is None:
        return
    layout.label(text='Every object at Default uses these values', icon='INFO')
    for key in ('GENERAL', *LAYER):
        draw_default_box(layout, context, key)


def draw_default_box(layout, context, layer):
    """Decision 69: a layer's default settings in its box, Reset in the header; GENERAL first, open."""
    general = layer == 'GENERAL'
    header, body = layer_box(layout, f'fss_bake_defaults_layer_{layer}', 'General' if general
                             else LAYER[layer]['title'], default_closed=not general)
    header.operator('fss.bake_defaults_reset', text='Reset All' if general else 'Reset',
                    icon='LOOP_BACK').layer = 'ALL' if general else layer
    if body is None:
        return
    if general:
        draw_general(body, context)
    else:
        draw_defaults(body, context, layer)


def draw_general(layout, context):
    s = context.scene.fss_ao_bake
    row = layout.row(align=True)
    row.label(text='Baker')
    row.prop(s, 'baker', expand=True)
    if s.baker != 'CYCLES':
        have, why = native.available()
        if not have:
            lines(layout, f'{why}: Cycles bakes')
    if s.baker != 'OPTIX':
        row = layout.row(align=True)
        row.label(text='Device')
        row.prop(s, 'device', expand=True)
    layout.prop(s, 'threads')
    row = layout.row(align=True)
    row.label(text='Run In')
    row.prop(s, 'run_mode', expand=True)
    col = layout.column(align=True)  # decision 79
    col.prop(s, 'poses_static')
    col.prop(s, 'poses')
    if layout_prefix('AO') is None:  # decision 62: each layer's own, in its panel
        layout.prop(s, 'master_layout')
    row = layout.row(align=True)
    row.prop(s, 'preview_resolution', text='Preview')
    row.prop(s, 'preview_depth', text='')
    layout.prop(s, 'apply_write', text='Write')  # decision 60: From Master's default
    adv = section(layout, 'fss_bake_defaults_general_adv', 'Advanced') if layout_prefix('AO') is None else None
    if adv is not None:
        if s.master_layout != 'OBJECT_UV':
            adv.prop(s, 'fold_angle')
            if s.master_layout == 'AUTO':
                adv.prop(s, 'shape_cut')
                adv.prop(s, 'split_seams')
            row = adv.row(align=True)
            row.prop(s, 'density_mode', text='Master Density')
            row.prop(s, 'density_px_cm' if s.density_mode == 'PX_CM' else 'density_factor', text='')


def draw_defaults(layout, context, layer):
    """Decision 16: the layer's rows without the Default item (Default Settings' own values). Decision 62: every
    layer's Master Layout box (the Normal's in its Advanced, as hand-off 6 drew it)."""
    s = context.scene.fss_ao_bake
    if layer != 'NORMAL':
        draw_default_layout(layout, s, layer)
    if layer == 'AO':
        if max(s.poses, s.poses_static) > 1:
            layout.prop(s, 'pose_combine')
        layout.prop(s, 'shared_combine', text='Shared Mesh Blending')
        layout.prop(s, 'occluders', text='Occluders')
        draw_default_source(layout, s, 'ao')  # hand-off 3b
        layout.prop(s, 'apply_dither')  # occlusion-dither journal decision 1: From Master's Dither
        adv = section(layout, 'fss_bake_defaults_ao_adv', 'Advanced')
        if adv is None:
            return
        adv.prop(s, 'distance', text='Max Distance')
        row = adv.row(align=True)
        row.prop(s, 'auto_distance')
        sub = row.row(align=True)
        sub.active = s.auto_distance
        sub.prop(s, 'auto_distance_factor')
        row = adv.row(align=True)
        row.prop(s, 'falloff')
        sub = row.row(align=True)
        sub.active = s.falloff
        sub.prop(s, 'falloff_steps')
        r = adv.row(align=True)
        r.active = s.falloff
        r.prop(s, 'falloff_curve')
        adv.prop(s, 'sample_quality', text='Blending Quality')
        if s.baker != 'CYCLES':
            adv.prop(s, 'optix_samples', text='FSS OptiX Samples')
        if s.baker != 'OPTIX':
            adv.prop(s, 'samples', text='Cycles Samples')
        row = adv.row(align=True)
        row.prop(s, 'denoise')
        sub = row.row(align=True)
        sub.active = s.denoise
        sub.prop(s, 'dn_strength')
        if s.denoise:
            row = adv.row(align=True)
            row.label(text='Method')
            row.prop(s, 'dn_method', expand=True)
            if s.dn_method == 'FILTER':
                for prop in ('dn_radius', 'dn_levels', 'dn_detail', 'dn_normal'):
                    adv.prop(s, prop)
                row = adv.row(align=True)
                row.prop(s, 'dn_curv_mode', text='Curvature')
                cell = row.row(align=True)
                cell.active = s.dn_curv_mode != 'OFF'
                cell.prop(s, 'dn_curv_threshold')
                adv.prop(s, 'dn_noise')
    elif layer == 'LO':
        layout.prop(s, 'lo_flatten')
        draw_default_source(layout, s, 'lo')  # hand-off 3b
        draw_default_source(layout, s, 'gi')
        adv = section(layout, 'fss_bake_defaults_lo_adv', 'Advanced')
        if adv is None:
            return
        row = adv.row(align=True)
        row.label(text='Bounce Surfaces')
        row.prop(s, 'lo_bounce', expand=True)
        if s.lo_bounce == 'SURFACE':
            adv.prop(s, 'lo_loss_scale')
            adv.prop(s, 'lo_grey', text='Fallback Grey')
        else:
            adv.prop(s, 'lo_loss')
        row = adv.row(align=True)
        row.prop(s, 'lo_passthrough')
        sub = row.row(align=True)
        sub.enabled = s.lo_passthrough
        sub.prop(s, 'lo_passthrough_amount')
        adv.prop(s, 'lo_bounces')
        if s.lo_bounce == 'GREY':
            from . import ao_bake
            adv.label(text=ao_bake.lo_loss_text(s), icon='LIGHT')
        adv.prop(s, 'lo_samples')
        if layout_prefix('LO') is None:  # decision 62: LO's own density in its Master Layout box
            row = adv.row(align=True)
            row.label(text='LO Density')
            row.prop(s, 'lo_density', expand=True)
    elif layer == 'CURV':
        layout.prop(s, 'curv_width')
        draw_default_source(layout, s, 'curv')  # hand-off 3b
    elif layer == 'NORMAL':  # hand-off 6
        draw_default_source(layout, s, 'normal')
        if s.normal_source in ('TEXTURE_SLOT', 'TEXTURE_FILE'):
            layout.prop(s, 'normal_map_space')
        adv = section(layout, 'fss_bake_defaults_normal_adv', 'Advanced')
        if adv is not None:
            adv.prop(s, 'normal_padding')
            adv.prop(s, 'normal_master_layout', text='Master UV Layout')  # decision 62: its own layout
            if s.normal_master_layout != 'OBJECT_UV':
                adv.prop(s, 'normal_fold_angle')
                if s.normal_master_layout == 'AUTO':
                    adv.prop(s, 'normal_shape_cut')
                    adv.prop(s, 'normal_split_seams')
                row = adv.row(align=True)
                row.prop(s, 'normal_density_mode', text='Master Density')
                row.prop(s, 'normal_density_px_cm' if s.normal_density_mode == 'PX_CM' else 'normal_density_factor',
                         text='')
    else:
        g = LAYER[layer]['group']
        draw_default_source(layout, s, g)
        adv = section(layout, f'fss_bake_defaults_{g}_adv', 'Advanced')
        if adv is not None:
            adv.prop(s, 'channel_samples', text='Samples')


def draw_default_source(layout, s, g):
    """Hand-off 3b: Default Settings' To Master source of a layer (a Texture File is each object's own file), its
    Read and component."""
    src = getattr(s, f'{g}_source')
    layout.prop(s, f'{g}_source', text='Source' if g not in ('lo', 'gi') else f'{store_words(g)} Source')
    if src == 'VERTEX_COLOR':
        layout.prop(s, 'vc_attribute')
    if src in ('VERTEX_COLOR', 'TEXTURE_FILE') and f'{g}_comp' in values.SPEC:
        layout.prop(s, f'{g}_comp')


def draw_panel(layout, context):
    """Decision 73: every part in the Bake panel's own layout, spaced as Blender spaces rows (a sub-panel, even without
    a header, has an edge of its own above and below)."""
    draw_masters(layout, context)
    draw_selected(layout, context)
    layout.separator(type='LINE')
    draw_default_settings(layout, context)
    queue.draw_queue(layout, context)
    draw_preview(layout, context)


CLASSES = (FSS_OT_BakeFold, FSS_BakePanelState, FSS_OT_BakeSelectState, FSS_OT_BakeSelectObject,
            FSS_OT_BakeDefaultsReset, FSS_OT_BakeOccluderRow, FSS_UL_BakeOccluders, FSS_OT_BakeEnqueue,
            FSS_OT_BakePreviewLayer)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WorkSpace.fss_bake_folds = bpy.props.StringProperty(
        description='The parts of the Bake panel that are not as they start (open or closed)')
    bpy.types.WindowManager.fss_bake_panel = bpy.props.PointerProperty(type=FSS_BakePanelState)


def unregister():
    del bpy.types.WindowManager.fss_bake_panel
    del bpy.types.WorkSpace.fss_bake_folds
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
