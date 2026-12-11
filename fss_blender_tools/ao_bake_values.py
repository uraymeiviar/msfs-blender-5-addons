"""Bake: every value of a layer panel per object (or per mesh), with Default as its first item (bake-panel redesign
journal 20261209.bake-panel-redesign.md, hand-off 3a: decisions 6, 7, 16, 17, 48 and 52).

Default reads Default Settings: the scene's Bake settings (`scene.fss_ao_bake`), the values the panel had before
the redesign, unchanged. A value that shapes the master itself lives on the mesh (`mesh.fss_ao_shared`, decision 52:
every copy of a shared mesh shows and edits the same value, as its layout settings do, decision 48); a value about an
object's own surroundings or source lives on the object (`obj.fss_ao_bake`).

Each value is stored as Blender keeps an enum or a number: a number as a mode (`v_<key>_mode`: Default or Manual) and
its own value (`v_<key>`); an on/off value or a choice as one enum (`v_<key>`: Default, then On and Off or the
choices). Nothing is stored while a value is at Default, so a file saved before (0.189.0) reads Default everywhere.

`view(scene, obj, mesh)` gives the resolved values under the scene settings' names, so the code that read
`scene.fss_ao_bake.<key>` reads an object's values the same way; the keys that are not per-object fall through to the
scene's.

The values that existed per object before (AO Occluders and their list, AO Poses and Pose Combine, LO Poses, Flatten
LO, the Light Occluders, a shared mesh's Shared Meshes and Bake Copy) keep their own properties (`ao_bake.py`).
"""

import math

import bpy

# (key: the Default Settings property of scene.fss_ao_bake, where: 'MESH' or 'OBJECT', layer, kind: NUM, BOOL, ENUM)
SPECS = (
    # Ambient Occlusion, Advanced (decision 18); on the mesh (decision 52)
    ('distance', 'MESH', 'AO', 'NUM'),
    ('auto_distance', 'MESH', 'AO', 'BOOL'),
    ('auto_distance_factor', 'MESH', 'AO', 'NUM'),
    ('falloff', 'MESH', 'AO', 'BOOL'),
    ('falloff_steps', 'MESH', 'AO', 'NUM'),
    ('falloff_curve', 'MESH', 'AO', 'ENUM'),
    ('sample_quality', 'MESH', 'AO', 'ENUM'),
    ('samples', 'MESH', 'AO', 'NUM'),
    ('optix_samples', 'MESH', 'AO', 'NUM'),
    ('denoise', 'MESH', 'AO', 'BOOL'),
    ('dn_method', 'MESH', 'AO', 'ENUM'),
    ('dn_strength', 'MESH', 'AO', 'NUM'),
    ('dn_radius', 'MESH', 'AO', 'NUM'),
    ('dn_levels', 'MESH', 'AO', 'NUM'),
    ('dn_detail', 'MESH', 'AO', 'NUM'),
    ('dn_normal', 'MESH', 'AO', 'NUM'),
    ('dn_curv_mode', 'MESH', 'AO', 'ENUM'),
    ('dn_curv_threshold', 'MESH', 'AO', 'NUM'),
    ('dn_noise', 'MESH', 'AO', 'ENUM'),
    # Curvature (decision 27)
    ('curv_width', 'MESH', 'CURV', 'NUM'),
    # Lights Occlusion and GI, Advanced (decision 24)
    ('lo_bounce', 'MESH', 'LO', 'ENUM'),
    ('lo_grey', 'MESH', 'LO', 'NUM'),
    ('lo_loss_scale', 'MESH', 'LO', 'NUM'),
    ('lo_passthrough', 'MESH', 'LO', 'BOOL'),
    ('lo_passthrough_amount', 'MESH', 'LO', 'NUM'),
    ('lo_bounces', 'MESH', 'LO', 'NUM'),
    ('lo_samples', 'MESH', 'LO', 'NUM'),
    ('lo_density', 'MESH', 'LO', 'ENUM'),
    # the master's layout (decisions 30, 33 to 38, 48)
    ('master_layout', 'MESH', 'LAYOUT', 'ENUM'),
    ('fold_angle', 'MESH', 'LAYOUT', 'NUM'),
    ('shape_cut', 'MESH', 'LAYOUT', 'NUM'),
    ('split_seams', 'MESH', 'LAYOUT', 'BOOL'),
    ('density_mode', 'MESH', 'LAYOUT', 'ENUM'),
    ('density_px_cm', 'MESH', 'LAYOUT', 'NUM'),
    ('density_factor', 'MESH', 'LAYOUT', 'NUM'),
    # the material channels' To Master (decision 27): the samples on the mesh, the source the object's (decision 15)
    ('channel_samples', 'MESH', 'CH', 'NUM'),
    ('albedo_source', 'OBJECT', 'ALBEDO', 'ENUM'),
    ('rough_source', 'OBJECT', 'ROUGH', 'ENUM'),
    ('metal_source', 'OBJECT', 'METAL', 'ENUM'),
    ('emis_source', 'OBJECT', 'EMIS', 'ENUM'),
    ('vc_attribute', 'OBJECT', 'CH', 'ENUM'),
    # hand-off 3b (decisions 10, 24, 27): To Master's sources of AO, Curvature, LO and GI, the object's; the component
    # of a vertex colour or a texture file a grey layer reads
    ('ao_source', 'OBJECT', 'AO', 'ENUM'),
    ('curv_source', 'OBJECT', 'CURV', 'ENUM'),
    ('lo_source', 'OBJECT', 'LO', 'ENUM'),
    ('gi_source', 'OBJECT', 'LO', 'ENUM'),
    ('ao_comp', 'OBJECT', 'AO', 'ENUM'),
    ('rough_comp', 'OBJECT', 'ROUGH', 'ENUM'),
    ('metal_comp', 'OBJECT', 'METAL', 'ENUM'),
    ('curv_comp', 'OBJECT', 'CURV', 'ENUM'),
    ('lo_comp', 'OBJECT', 'LO', 'ENUM'),
    # bake panel hand-off 6: the Normal layer's To Master source and the space its normal map is read in
    ('normal_source', 'OBJECT', 'NORMAL', 'ENUM'),
    ('normal_map_space', 'OBJECT', 'NORMAL', 'ENUM'),
    # decision 62: the Normal master's own layout (on the mesh, decision 48)
    ('normal_master_layout', 'MESH', 'NORMAL', 'ENUM'),
    ('normal_fold_angle', 'MESH', 'NORMAL', 'NUM'),
    ('normal_shape_cut', 'MESH', 'NORMAL', 'NUM'),
    ('normal_split_seams', 'MESH', 'NORMAL', 'BOOL'),
    ('normal_density_mode', 'MESH', 'NORMAL', 'ENUM'),
    ('normal_density_px_cm', 'MESH', 'NORMAL', 'NUM'),
    ('normal_density_factor', 'MESH', 'NORMAL', 'NUM'),
) + tuple(  # decision 62 (hand-off 7): every layer's own layout, the Normal's scheme (on the mesh, decision 48)
    (f'{p}_{k}', 'MESH', layer, kind) for p, layer in (('ao', 'AO'), ('curv', 'CURV'), ('lo', 'LO'), ('albedo', 'ALBEDO'),
                                                       ('rough', 'ROUGH'), ('metal', 'METAL'), ('emis', 'EMIS'))
    for k, kind in (('master_layout', 'ENUM'), ('fold_angle', 'NUM'), ('shape_cut', 'NUM'), ('split_seams', 'BOOL'),
                    ('density_mode', 'ENUM'), ('density_px_cm', 'NUM'), ('density_factor', 'NUM')))
LAYOUT_PREFIXES = ('ao', 'curv', 'lo', 'albedo', 'rough', 'metal', 'emis', 'normal')  # decision 62: <prefix>_<key>
LAYOUT_KEYS = ('master_layout', 'fold_angle', 'shape_cut', 'split_seams', 'density_mode', 'density_px_cm',
               'density_factor')


class LayoutView:
    """Decision 62: a values.View (or the scene's settings) read under the master layout's names from one layer's own
    settings (<prefix>_<name>), as layout_settings reads them."""

    def __init__(self, v, prefix):
        self._v, self._p = v, prefix

    def __getattr__(self, name):
        return getattr(self._v, f'{self._p}_{name}')
SPEC = {k: dict(where=w, layer=layer, kind=kind) for k, w, layer, kind in SPECS}
MESH_KEYS = tuple(k for k, w, _l, _k in SPECS if w == 'MESH')
OBJECT_KEYS = tuple(k for k, w, _l, _k in SPECS if w == 'OBJECT')
SOURCE_GROUPS = ('albedo', 'rough', 'metal', 'emis')  # the channels whose source is the object's (vc_<g>, cv_<g>)

# The per-object values that existed before hand-off 3a (their own properties): (key, where, stored default)
OLD = {'occluders': ('OBJECT', 0), 'poses': ('OBJECT', 0), 'pose_combine': ('OBJECT', 0),
       'lo_poses': ('OBJECT', 0), 'lo_flatten': ('OBJECT', None), 'custom_scene': ('OBJECT', 0),
       'custom': ('OBJECT', None), 'lo_custom': ('OBJECT', None), 'combine': ('MESH', 0)}

_keep = {}  # Blender keeps no reference to a dynamic enum's strings: kept here, per property


def _scene_rna(key):
    return _SCENE_CLS[0].bl_rna.properties[key]


def scene_items(key):
    """The Default Settings choices of an ENUM value: [(identifier, name, description)], from the scene property's
    definition (its items, static)."""
    ann = _SCENE_ANN[key]
    return [tuple(i[:3]) for i in ann.keywords['items']]


def fmt(key, value):
    """A value in words for 'Default (...)': its unit, its angle in degrees, its percentage."""
    rna = _scene_rna(key)
    if rna.type == 'BOOLEAN':
        return 'On' if value else 'Off'
    if rna.type == 'ENUM':
        return next((n for k, n, _d in scene_items(key) if k == value), str(value))
    if rna.type == 'INT':
        return str(int(value))
    v = float(value)
    if getattr(rna, 'unit', 'NONE') == 'LENGTH':
        return f'{v * 1000:.4g} mm' if abs(v) < 1.0 else f'{v:.4g} m'
    if rna.subtype == 'ANGLE':
        return f'{math.degrees(v):.4g}°'
    if rna.subtype == 'PERCENTAGE':
        return f'{v:.4g}%'
    return f'{v:.4g}'


def _scene_value(scene, key):
    return getattr(scene.fss_ao_bake, key)


def _default_name(context, key):
    scene = getattr(context, 'scene', None) if context is not None else None
    scene = scene if scene is not None else bpy.context.scene
    try:
        return f'Default ({fmt(key, _scene_value(scene, key))})'
    except (AttributeError, KeyError, TypeError):
        return 'Default'


def _mode_items(key):
    def items(self, context):
        out = [('DEFAULT', _default_name(context, key), 'Default Settings\' value', 0),
               ('MANUAL', 'Manual', "This object's own value, beside", 1)]
        _keep[f'{key}_mode'] = out
        return out
    return items


def _bool_items(key):
    def items(self, context):
        out = [('DEFAULT', _default_name(context, key), 'Default Settings\' value', 0),
               ('ON', 'On', '', 1), ('OFF', 'Off', '', 2)]
        _keep[key] = out
        return out
    return items


def _enum_items(key):
    def items(self, context):
        out = [('DEFAULT', _default_name(context, key), 'Default Settings\' value', 0)]
        out += [(k, n, d, i + 1) for i, (k, n, d) in enumerate(scene_items(key))]
        _keep[key] = out
        return out
    return items


def _on_mode(key):
    def update(self, context):
        """Manual starts at Default Settings' value (as AO Poses' Manual did), when it has no value of its own."""
        if getattr(self, f'v_{key}_mode') == 'MANUAL' and f'v_{key}' not in self.keys():
            scene = getattr(context, 'scene', None) or bpy.context.scene
            setattr(self, f'v_{key}', _scene_value(scene, key))
    return update


def _on_value(self, context):
    """A value changed: the grades follow at the next Refresh, as after a change of a scene setting."""
    return None


_SCENE_ANN = {}
_SCENE_CLS = []  # the Default Settings' property group class (ao_bake.FSS_AOBakeSettings)


def annotations(scene_cls, where):
    """The properties of the per-object (where 'OBJECT') or per-mesh ('MESH') values, made from the Default Settings
    properties' own definitions (their type, unit, limits and tooltip)."""
    _SCENE_ANN.update({k: v for k, v in scene_cls.__annotations__.items()})
    _SCENE_CLS[:] = [scene_cls]
    out = {}
    for key, w, _layer, kind in SPECS:
        if w != where:
            continue
        ann = _SCENE_ANN[key]
        desc = ann.keywords.get('description', '')
        name = ann.keywords.get('name', key)
        if kind == 'NUM':
            kw = {k: v for k, v in ann.keywords.items() if k not in ('update', 'get', 'set', 'options')}
            kw['update'] = _on_value
            out[f'v_{key}'] = ann.function(**kw)
            out[f'v_{key}_mode'] = bpy.props.EnumProperty(name=name, items=_mode_items(key), default=0,
                                                          update=_on_mode(key), description=desc)
        elif kind == 'BOOL':
            out[f'v_{key}'] = bpy.props.EnumProperty(name=name, items=_bool_items(key), default=0, update=_on_value,
                                                     description=desc)
        else:
            out[f'v_{key}'] = bpy.props.EnumProperty(name=name, items=_enum_items(key), default=0, update=_on_value,
                                                     description=desc)
    if where == 'MESH':  # light-occlusion journal decision 30: the grey shown as Lost per Bounce
        out['v_lo_loss'] = bpy.props.FloatProperty(
            name='Lost per Bounce', get=_get_lo_loss, set=_set_lo_loss, min=0.1, max=100.0, precision=2,
            subtype='PERCENTAGE', description=_SCENE_ANN['lo_loss'].keywords.get('description', ''))
    return out


def _get_lo_loss(self):
    return (1.0 - float(self.v_lo_grey)) * 100.0


def _set_lo_loss(self, value):
    self.v_lo_grey = min(max(1.0 - float(value) / 100.0, 0.0), 0.999)


# ---------------------------------------------------------------------------------------------------------------------
# Resolution: an object's values, Default read from Default Settings
# ---------------------------------------------------------------------------------------------------------------------

def _raw(group, name, default=0):
    """A stored value as Blender keeps it (an enum's number, unset: its default), without the enum's items callback."""
    if group is None:
        return default
    try:
        v = group.get(name)
    except (AttributeError, TypeError):
        return default
    return default if v is None else v


def group_of(key, obj=None, mesh=None):
    """The property group a value lives in: the mesh's (decision 52) or the object's."""
    where = SPEC[key]['where'] if key in SPEC else OLD[key][0]
    if where == 'MESH':
        if mesh is None and obj is not None and isinstance(getattr(obj, 'data', None), bpy.types.Mesh):
            mesh = obj.data
        return getattr(mesh, 'fss_ao_shared', None) if mesh is not None else None
    return getattr(obj, 'fss_ao_bake', None) if obj is not None else None


def own(key, group):
    """The value's own setting in its group (None: Default)."""
    kind = SPEC[key]['kind']
    if group is None:
        return None
    if kind == 'NUM':
        if not _raw(group, f'v_{key}_mode'):
            return None
        return getattr(group, f'v_{key}')
    n = int(_raw(group, f'v_{key}'))
    if not n:
        return None
    if kind == 'BOOL':
        return n == 1
    items = scene_items(key)
    return items[n - 1][0] if 0 < n <= len(items) else None


def resolve(scene, key, obj=None, mesh=None):
    """The value an object (or mesh) is baked with: its own, else Default Settings'."""
    v = own(key, group_of(key, obj, mesh))
    return _scene_value(scene, key) if v is None else v


def is_default(key, obj=None, mesh=None):
    return own(key, group_of(key, obj, mesh)) is None


class View:
    """The resolved values of an object (or a mesh) under Default Settings' names; the rest is the scene's."""

    def __init__(self, scene, obj=None, mesh=None):
        if mesh is None and obj is not None and isinstance(getattr(obj, 'data', None), bpy.types.Mesh):
            mesh = obj.data
        self.__dict__.update(_scene=scene, _s=scene.fss_ao_bake, _obj=obj, _mesh=mesh, _cache={})

    def __getattr__(self, name):
        c = self._cache
        if name in c:
            return c[name]
        if name in SPEC:
            v = resolve(self._scene, name, self._obj, self._mesh)
        elif name == 'lo_loss':
            v = (1.0 - float(self.lo_grey)) * 100.0
        elif name[:3] in ('vc_', 'cv_') and name[3:] in SOURCE_GROUPS:  # the source as its two ticks (decision 99)
            src = getattr(self, f'{name[3:]}_source')
            v = src == ('VERTEX_COLOR' if name[:3] == 'vc_' else 'CUSTOM')
        else:
            v = getattr(self._s, name)
        c[name] = v
        return v


def view(scene, obj=None, mesh=None):
    return View(scene, obj, mesh)


# ---------------------------------------------------------------------------------------------------------------------
# Decision 7: a value that differs across the selected objects, and set for all of them
# ---------------------------------------------------------------------------------------------------------------------

def stored(key, obj):
    """What an object holds for a value, as compared across the selection (a Default value's number does not count)."""
    group = group_of(key, obj)
    if group is None:
        return None
    if key in SPEC:
        if SPEC[key]['kind'] == 'NUM':
            m = int(_raw(group, f'v_{key}_mode'))
            return (m, round(float(getattr(group, f'v_{key}')), 6)) if m else (0,)
        return int(_raw(group, f'v_{key}'))
    if key in ('custom', 'lo_custom'):
        return tuple((r.object.name if r.object else '', bool(r.ignore), bool(r.children)) for r in getattr(group, key))
    if key == 'lo_flatten':
        return group.lo_flatten
    if key == 'occluders' and getattr(group, 'occluders', None) == 'CUSTOM':
        # bake panel Session 15 item 5 (hand-off 8): Custom with its Scene as Occluders and its list, as drawn
        return (_raw(group, key, OLD[key][1]), int(_raw(group, 'custom_scene', 0)), stored('custom', obj))
    return _raw(group, key, OLD[key][1])


def differs(key, objs):
    """The value differs across these objects (decision 7)."""
    first = None
    for i, o in enumerate(objs):
        v = stored(key, o)
        if i == 0:
            first = v
        elif v != first:
            return True
    return False


def copy_raw(group, key, to_key):
    """Decision 62's migration: a value of one key copied, as stored, to another key of the same kind in the group."""
    names = [('v_' + key, 'v_' + to_key)] + ([(f'v_{key}_mode', f'v_{to_key}_mode')] if SPEC[key]['kind'] == 'NUM'
                                             else [])
    for a, b in names:
        if a in group.keys():
            group[b] = group[a]
        elif b in group.keys():
            del group[b]


def copy_value(key, src, dst):
    """The shown object's value set on another object (on its mesh for a mesh value, decision 52)."""
    g_src, g_dst = group_of(key, src), group_of(key, dst)
    if g_src is None or g_dst is None or g_src == g_dst:
        return False
    if key in SPEC:
        names = [f'v_{key}'] + ([f'v_{key}_mode'] if SPEC[key]['kind'] == 'NUM' else [])
        for n in names:
            if n in g_src.keys():
                g_dst[n] = g_src[n]
            elif n in g_dst.keys():
                del g_dst[n]
        return True
    if key in ('custom', 'lo_custom'):
        coll = getattr(g_dst, key)
        coll.clear()
        for r in getattr(g_src, key):
            n = coll.add()
            n.object, n.ignore, n.children = r.object, r.ignore, r.children
        return True
    if key == 'lo_flatten':
        g_dst.lo_flatten = g_src.lo_flatten
        return True
    if key in g_src.keys():
        g_dst[key] = g_src[key]
    elif key in g_dst.keys():
        del g_dst[key]
    return True


LINKED = {'occluders': ('custom_scene', 'custom')}  # the values a row's Set for All Selected copies with it


class FSS_OT_BakeValueToSelected(bpy.types.Operator):
    bl_idname = 'fss.bake_value_to_selected'
    bl_label = 'Set for All Selected'
    bl_description = ("Set the shown object's value on every selected object (a value of the mesh on each selected "
                      "object's mesh, so on every copy of a shared mesh). Occluders: with Scene as Occluders and the "
                      "Custom list")
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    key: bpy.props.StringProperty(options={'SKIP_SAVE'})
    source: bpy.props.StringProperty(options={'SKIP_SAVE'})  # the shown object (its name)

    def execute(self, context):
        src = bpy.data.objects.get(self.source)
        if src is None or (self.key not in SPEC and self.key not in OLD):
            return {'CANCELLED'}
        # Session 15 item 5: Occluders with its Scene as Occluders and its Custom list (hand-off 8)
        keys = [self.key] + (list(LINKED[self.key]) if self.key in LINKED else [])
        n = 0
        for o in context.selected_objects:
            if o is src or o.type != 'MESH':
                continue
            for k in keys:
                n += bool(copy_value(k, src, o))
        self.report({'INFO'}, f'{self.key}: set on {n} object(s)')
        return {'FINISHED'}


CLASSES = (FSS_OT_BakeValueToSelected,)
