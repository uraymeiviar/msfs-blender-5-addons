"""Emissive Preview: viewport brightness of the emissive materials, one slider for all and one per material.

What it changes: the value of each MSFS material's "Emissive Scale" node, the one the exporter add-on fills from
msfs_emissive_scale (a Value node feeding the Principled BSDF's Emission Strength): its real value x the Brightness
slider x the material's own slider. It never writes an MSFS material property, and the MSFS export reads the
properties (asobo_material_common: emissive_factor = msfs_emissive_factor x msfs_emissive_scale); a plain glTF export
reads the node's Emission Strength, which the export guard below covers.

- Preview (WindowManager.fss_emissive_preview_on, the checkbox in the section header): off, every node holds its real
  value. Not saved: a file always opens with it off, so it opens looking as it exports.
- Brightness (WindowManager.fss_emissive_preview): for every emissive material; not saved, 1.0 when a file opens.
- The material's own slider (Material.fss_emissive_preview, 1.0 by default): saved with the file, so the displays keep
  their balance for the next session; it shows only while Preview is on. Its fss_ name keeps it out of the glTF extras
  (merge._strip_fss_extras).

The real values come back:
- before every glTF export (pre_export_hook calls before_export); the preview returns after it (a timer; not in a
  background Blender, where nothing is shown);
- before every save, the bake's snapshot included (save_pre), so a .blend never holds preview values; they return after
  it (save_post);
- when a file opens (load_post).

Emissive: an MSFS emissive texture is assigned, or the emissive colour is not black. A material whose emissive the
artist edits while the preview is on gets its real value from the exporter add-on; moving a slider applies it again.

Bloom: Blender 4.2 and later have no EEVEE bloom; the compositor's Glare node (type Bloom) replaces it, and a 3D view
shows the compositor with its shading option Compositor set to Always (Material Preview and Rendered). The toggle makes
the scene's compositor a node group of its own (Render Layers > Glare > Group Output, named BLOOM_GROUP), keeping the
group the scene had before in Scene["fss_bloom_previous"] (with a fake user until off, so a save keeps it), and sets every 3D view's compositor option; off puts the
previous group back and the 3D views it set back to Disabled. It is Blender's own scene and view data, so it is saved
with the file; the compositor never reaches a glTF (the scene's fss_ property is stripped from the extras). Renders
(F12) get the bloom too while it is on.
"""

import math

import bpy

SCALE_NODE = 'Emissive Scale'  # MSFS2024_ShaderNodes.EMISSIVESCALE of the exporter add-on

_state = {'materials': 0, 'suspended': False}


def node_value(scale):
    """The node value the exporter add-on writes for msfs_emissive_scale (msfs_material.set_emissive_scale):
    log(scale x 0.005 + 1), kept low so a large cd/m2 value does not wash out the viewport."""
    return math.log(scale * 0.005 + 1) if scale > 0 else scale


def is_emissive(material):
    if getattr(material, 'msfs_emissive_texture', None) is not None:
        return True
    color = getattr(material, 'msfs_emissive_factor', None)
    return color is not None and any(c > 0 for c in color[:3])


def _scale_node(material):
    if not material.use_nodes or material.node_tree is None or not hasattr(material, 'msfs_emissive_scale'):
        return None
    node = material.node_tree.nodes.get(SCALE_NODE)
    return node if node is not None and node.type == 'VALUE' else None


def is_previewable(material):
    """An emissive MSFS material of this file: the ones the list shows and the preview changes."""
    return material.library is None and _scale_node(material) is not None and is_emissive(material)


def _set_all(preview):
    """Every emissive material's node to its real value, x the sliders when preview; returns how many materials differ
    from their real brightness. Writes only a node whose value differs, so the real values cost nothing when they are
    already there."""
    overall = factor()
    count = 0
    for material in bpy.data.materials:
        if not is_previewable(material):
            continue
        multiplier = overall * material.fss_emissive_preview if preview else 1.0
        value = node_value(material.msfs_emissive_scale) * multiplier
        socket = _scale_node(material).outputs[0]
        if abs(socket.default_value - value) > 1e-7:
            socket.default_value = value
        count += abs(multiplier - 1.0) > 1e-6
    return count


def _wm():
    return bpy.context.window_manager


def factor():
    wm = _wm()
    return getattr(wm, 'fss_emissive_preview', 1.0) if wm is not None else 1.0


def active():
    wm = _wm()
    return bool(getattr(wm, 'fss_emissive_preview_on', False)) if wm is not None else False


def apply():
    _state['materials'] = _set_all(active())


def restore():
    """The real values on every emissive material."""
    _set_all(False)


def _on_change(_owner, _context):
    if not _state['suspended']:
        apply()


# --- keeping the preview out of exports and files ------------------------------------------------------------------

def before_export():
    """Called first in fss_blender_tools' pre_export_hook: the real values for the export, the preview after it."""
    if not active():
        return
    restore()
    _state['suspended'] = True
    if not bpy.app.background and not bpy.app.timers.is_registered(_after_export):
        bpy.app.timers.register(_after_export, first_interval=0.0)


def _after_export():
    _state['suspended'] = False
    apply()
    return None


@bpy.app.handlers.persistent
def _save_pre(*_args):
    if active():
        restore()


@bpy.app.handlers.persistent
def _save_post(*_args):
    if active() and not _state['suspended']:
        apply()


@bpy.app.handlers.persistent
def _load_post(*_args):
    # Preview and Brightness are not saved: a file always opens with the real values (also one saved by an older
    # version); the materials' own sliders are kept for the next time Preview is on
    wm = _wm()
    if wm is not None:
        _state['suspended'] = True
        wm.fss_emissive_preview_on = False
        wm.fss_emissive_preview = 1.0
        _state['suspended'] = False
    _state['materials'] = 0
    restore()


# --- Bloom ---------------------------------------------------------------------------------------------------------

BLOOM_GROUP = 'FSS Bloom'
PREVIOUS_KEY = 'fss_bloom_previous'


def bloom_group(scene):
    """The scene's bloom group while Bloom is on, else None."""
    group = getattr(scene, 'compositing_node_group', None)
    return group if group is not None and group.get('fss_bloom') else None


def glare_node(scene):
    group = bloom_group(scene)
    return group.nodes.get('Glare') if group is not None else None


def _new_bloom_group():
    group = bpy.data.node_groups.new(BLOOM_GROUP, 'CompositorNodeTree')
    group['fss_bloom'] = True
    group.interface.new_socket('Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    layers = group.nodes.new('CompositorNodeRLayers')
    layers.location = (-300, 0)
    glare = group.nodes.new('CompositorNodeGlare')
    glare.name = glare.label = 'Glare'
    glare.inputs['Type'].default_value = 'Bloom'
    glare.inputs['Quality'].default_value = 'High'
    glare.inputs['Threshold'].default_value = 1.0
    glare.inputs['Size'].default_value = 0.5
    output = group.nodes.new('NodeGroupOutput')
    output.location = (300, 0)
    group.links.new(layers.outputs['Image'], glare.inputs['Image'])
    group.links.new(glare.outputs['Image'], output.inputs[0])
    return group


def _view3d_shadings():
    for screen in bpy.data.screens:
        for area in screen.areas:
            for space in area.spaces:
                if space.type == 'VIEW_3D':
                    yield space.shading


def bloom_on(scene):
    if bloom_group(scene) is not None:
        return
    previous = getattr(scene, 'compositing_node_group', None)
    scene[PREVIOUS_KEY] = previous.name if previous is not None else ''
    if previous is not None and not previous.use_fake_user:
        # Without the scene as its user, a save would drop the artist's compositor: kept by a fake user until off
        previous.use_fake_user = True
        previous['fss_bloom_fake_user'] = True
    group = next((g for g in bpy.data.node_groups if g.get('fss_bloom') and g.bl_idname == 'CompositorNodeTree'), None)
    scene.compositing_node_group = group or _new_bloom_group()
    for shading in _view3d_shadings():
        shading.use_compositor = 'ALWAYS'


def bloom_off(scene):
    if bloom_group(scene) is None:
        return
    previous = bpy.data.node_groups.get(scene.get(PREVIOUS_KEY, '') or '')
    scene.compositing_node_group = previous
    if previous is not None and previous.get('fss_bloom_fake_user'):
        previous.use_fake_user = False
        del previous['fss_bloom_fake_user']
    if PREVIOUS_KEY in scene:
        del scene[PREVIOUS_KEY]
    for shading in _view3d_shadings():
        if shading.use_compositor == 'ALWAYS':
            shading.use_compositor = 'DISABLED'


class FSS_OT_Bloom(bpy.types.Operator):
    bl_idname = 'fss.bloom'
    bl_label = 'Bloom'
    bl_description = ('Bright emissive glows in the viewport, close to the simulator: the compositor Glare node (Bloom) '
                      'shown in every 3D view (Material Preview and Rendered). Saved with the file, renders get it too; '
                      'never exported. Off puts the previous compositor back. Costs some viewport speed')
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        if bloom_group(scene) is None:
            bloom_on(scene)
        else:
            bloom_off(scene)
        return {'FINISHED'}


# --- UI ------------------------------------------------------------------------------------------------------------

class FSS_OT_EmissivePreviewReset(bpy.types.Operator):
    bl_idname = 'fss.emissive_preview_reset'
    bl_label = 'Reset'
    bl_description = 'Set the Brightness and every material\'s own slider back to 1'
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    def execute(self, context):
        _state['suspended'] = True
        try:
            context.window_manager.fss_emissive_preview = 1.0
            for material in bpy.data.materials:
                if material.library is None and material.fss_emissive_preview != 1.0:
                    material.fss_emissive_preview = 1.0
        finally:
            _state['suspended'] = False
        apply()
        return {'FINISHED'}


class FSS_UL_EmissivePreview(bpy.types.UIList):
    """The emissive materials of the file, each with its own brightness slider."""
    bl_idname = 'FSS_UL_emissive_preview'

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        row = layout.split(factor=0.55)
        row.label(text=item.name, icon='LIGHT_SUN' if item.fss_emissive_preview != 1.0 else 'MATERIAL')
        row.prop(item, 'fss_emissive_preview', text='', slider=True)

    def filter_items(self, context, data, propname):
        materials = getattr(data, propname)
        helper = bpy.types.UI_UL_list
        if self.filter_name:
            flags = helper.filter_items_by_name(self.filter_name, self.bitflag_filter_item, materials, 'name',
                                                reverse=self.use_filter_invert)
        else:
            flags = [self.bitflag_filter_item] * len(materials)
        flags = [flag if flag and is_previewable(m) else 0 for flag, m in zip(flags, materials)]
        order = helper.sort_items_by_name(materials, 'name') if self.use_filter_sort_alpha else []
        return flags, order


def draw(layout, context):
    """A collapsible section of the Materials panel: Preview in its header, Brightness, Reset, the material list."""
    wm = context.window_manager
    header, body = layout.panel('fss_emissive_preview', default_closed=True)
    header.prop(wm, 'fss_emissive_preview_on', text='')
    header.label(text='Emissive Preview', icon='LIGHT_SUN')
    if active() and _state['materials']:
        header.label(text=f'{_state["materials"]} changed')
    if body is None:
        return
    column = body.column()
    column.active = active()
    row = column.row(align=True)
    row.prop(wm, 'fss_emissive_preview', slider=True)
    row.operator(FSS_OT_EmissivePreviewReset.bl_idname, text='', icon='LOOP_BACK')
    column.template_list(FSS_UL_EmissivePreview.bl_idname, '', bpy.data, 'materials', wm,
                         'fss_emissive_preview_index', rows=6)
    body.label(text='Viewport only: export and save use the real values', icon='INFO')
    glare = glare_node(context.scene)
    body.operator(FSS_OT_Bloom.bl_idname, text='Bloom', icon='LIGHT_SUN', depress=glare is not None)
    if glare is not None:
        column = body.column(align=True)
        for name in ('Threshold', 'Strength', 'Size'):
            column.prop(glare.inputs[name], 'default_value', text=name, slider=name == 'Size')
        body.label(text='Shown in Material Preview and Rendered', icon='INFO')


CLASSES = (FSS_OT_EmissivePreviewReset, FSS_UL_EmissivePreview, FSS_OT_Bloom)
HANDLERS = (('save_pre', _save_pre), ('save_post', _save_post), ('load_post', _load_post))


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.fss_emissive_preview_on = bpy.props.BoolProperty(
        name='Preview',
        description=('Show the emissive materials at the brightness of the sliders below, in the viewport only. '
                     'Export and save use the real values; off when a file opens'),
        default=False, update=_on_change, options=set())
    bpy.types.WindowManager.fss_emissive_preview = bpy.props.FloatProperty(
        name='Brightness',
        description=('Multiplies the viewport brightness of every emissive material (emissive texture or colour), '
                     'on top of each material\'s own slider. Not saved, 1 when a file opens'),
        default=1.0, min=0.0, soft_max=10.0, max=1000.0, update=_on_change, options=set())
    bpy.types.WindowManager.fss_emissive_preview_index = bpy.props.IntProperty(options=set())
    bpy.types.Material.fss_emissive_preview = bpy.props.FloatProperty(
        name='Preview Brightness',
        description=('This material\'s viewport brightness while Emissive Preview is on, times Brightness. '
                     'Saved with the file; never exported, the material keeps its emissive values'),
        default=1.0, min=0.0, soft_max=10.0, max=1000.0, update=_on_change, options=set())
    for kind, fn in HANDLERS:
        handlers = getattr(bpy.app.handlers, kind)
        if fn not in handlers:
            handlers.append(fn)


def unregister():
    for kind, fn in HANDLERS:
        handlers = getattr(bpy.app.handlers, kind)
        if fn in handlers:
            handlers.remove(fn)
    try:
        restore()
    except (AttributeError, RuntimeError):
        pass  # restricted context while Blender quits
    del bpy.types.Material.fss_emissive_preview
    del bpy.types.WindowManager.fss_emissive_preview_index
    del bpy.types.WindowManager.fss_emissive_preview
    del bpy.types.WindowManager.fss_emissive_preview_on
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
