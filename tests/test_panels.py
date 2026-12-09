"""The FSS sidebar layout of material-management decision 16: the tab FSS MSFS Tools with the top-level panels in
pipeline order (Zones & Merge Tree, Materials with By Texture Need, Tags, Object LOD, Viewport LOD, LOD Settings with its
subpanels (decision 22), UV Auto Seam, UV Auto Packing (decision 26), AO Bake (auto-bake journal, decision 29)), the tab FSS Tools with General, Empty Bounds, Heatmap, Checks (top-level, closed by default), Packing in the
UV editor's FSS MSFS Tools tab too, no other tab, and every panel drawing without errors. Object LOD draws the
selection, the active object's mark, "mixed" and the number row only for Hidden from / Visible from, without writing.

To run:
"<blender>" -b --factory-startup --python tests/test_panels.py
"""

import math
import sys
from pathlib import Path
from types import SimpleNamespace

import bpy

# If an addons_core copy was loaded during Blender startup, unregister and purge it
if 'fss_blender_tools' in sys.modules:
    try:
        sys.modules['fss_blender_tools'].unregister()
    except Exception:
        pass
    for mod in list(sys.modules.keys()):
        if mod == 'fss_blender_tools' or mod.startswith('fss_blender_tools.'):
            del sys.modules[mod]

REPO_ROOT = str(Path(__file__).resolve().parents[1])
while REPO_ROOT in sys.path:
    sys.path.remove(REPO_ROOT)
sys.path.insert(0, REPO_ROOT)

import fss_blender_tools  # noqa: E402

fss_blender_tools.register()

# idname: (label, parent idname or '', bl_order, category)
MSFS = 'FSS MSFS Tools'
TOOLS = 'FSS Tools'
EXPECTED = {
    'FSS_PT_merge': ("Zones & Merge Tree", '', 0, MSFS),
    'FSS_PT_materials': ("Materials", '', 1, MSFS),
    'FSS_PT_materials_by_need': ("By Texture Need", 'FSS_PT_materials', 0, MSFS),
    'FSS_PT_texture_sets': ("Texture Sets", 'FSS_PT_materials', 1, MSFS),
    'FSS_PT_tags': ("Tags", '', 2, MSFS),
    'FSS_PT_lod': ("Object LOD", '', 3, MSFS),
    'FSS_PT_lod_viewport': ("Viewport LOD", '', 4, MSFS),
    'FSS_PT_lod_settings': ("LOD Settings", '', 5, MSFS),
    'FSS_PT_lod_quota_hints': ("Hints", 'FSS_PT_lod_settings', 0, MSFS),
    'FSS_PT_lod_export': ("Export Settings", 'FSS_PT_lod_settings', 0, MSFS),
    'FSS_PT_lod_export_advanced': ("Advanced", 'FSS_PT_lod_export', 0, MSFS),
    'FSS_PT_uv_autoseam': ("UV Auto Seam", '', 6, MSFS),
    'FSS_PT_uv_marks': ("UV Auto Packing", '', 7, MSFS),
    'FSS_PT_visibility': ("Visibility Scoring", 'FSS_PT_uv_marks', 0, MSFS),
    'FSS_PT_uv_marks_results': ("Check Results", 'FSS_PT_uv_marks', 0, MSFS),
    'FSS_PT_uv_marks_advanced': ("Advanced", 'FSS_PT_uv_marks', 1, MSFS),
    'FSS_PT_ao_bake': ("Bake", '', 8, MSFS),
    'FSS_PT_ao_run': ("Run", 'FSS_PT_ao_bake', 0, MSFS),  # AO bake journal decisions 75, 76
    'FSS_PT_ao_queue': ("Jobs Queue", 'FSS_PT_ao_bake', 0, MSFS),  # bake-panel journal hand-off 2 (decision 29)
    'FSS_PT_tools': ("General", '', 0, TOOLS),
    'FSS_PT_empty_bounds': ("Empty Bounds", '', 1, TOOLS),
    'FSS_PT_uv_heatmap': ("Heatmap", '', 2, TOOLS),
    'FSS_PT_checks': ("Checks", '', 3, TOOLS),
}
# The panels of the tab FSS Tools are closed by default
DEFAULT_CLOSED = ('FSS_PT_tools', 'FSS_PT_empty_bounds', 'FSS_PT_uv_heatmap', 'FSS_PT_checks')
# The UV editor's sidebar: Packing again (UV journal decision 119), drawn by the same code
EXPECTED_IMAGE_EDITOR = {
    'FSS_PT_uv_marks_image': ("UV Auto Packing", '', 0, MSFS),
    'FSS_PT_uv_marks_image_results': ("Check Results", 'FSS_PT_uv_marks_image', 0, MSFS),
    'FSS_PT_uv_marks_image_advanced': ("Advanced", 'FSS_PT_uv_marks_image', 1, MSFS),
}


def fss_panels():
    """Every registered panel class of the add-on, whatever its tab, so a panel left in another tab is found. Classes of
    the purged deployed copy stay in __subclasses__ but are not registered."""
    return {cls.bl_idname: cls for cls in bpy.types.Panel.__subclasses__()
            if cls.__module__.startswith('fss_blender_tools') and cls.is_registered}


def test_layout():
    panels = fss_panels()
    for idname, (label, parent, order, category) in {**EXPECTED, **EXPECTED_IMAGE_EDITOR}.items():
        cls = panels.get(idname)
        space = 'IMAGE_EDITOR' if idname in EXPECTED_IMAGE_EDITOR else 'VIEW_3D'
        assert cls is not None, f"{idname} not registered"
        assert cls.bl_label == label, (idname, cls.bl_label, label)
        assert getattr(cls, 'bl_parent_id', '') == parent, (idname, getattr(cls, 'bl_parent_id', ''), parent)
        assert getattr(cls, 'bl_order', 0) == order, (idname, getattr(cls, 'bl_order', 0), order)
        assert cls.bl_category == category, (idname, cls.bl_category, category)
        assert getattr(bpy.types, idname, None) is not None, f"{idname} not in bpy.types"
        assert (cls.bl_space_type, cls.bl_region_type) == (space, 'UI'), (idname, cls.bl_space_type)
    assert bpy.types.FSS_PT_uv_marks.draw is bpy.types.FSS_PT_uv_marks_image.draw
    for idname in DEFAULT_CLOSED:
        assert 'DEFAULT_CLOSED' in getattr(panels[idname], 'bl_options', set()), idname
    # The group panel Utilities stays gone (decisions 15 and 16)
    assert not [cls for cls in panels.values() if cls.bl_label == 'Utilities']
    # Two tabs: no panel of the add-on elsewhere, and top-level orders without gaps or doubles in each tab
    # (FSS MSFS Tools 0..8, FSS Tools 0..3)
    other_tabs = sorted((idname, cls.bl_category) for idname, cls in panels.items()
                        if cls.bl_category not in (MSFS, TOOLS))
    assert not other_tabs, other_tabs
    for category, count in ((MSFS, 9), (TOOLS, 4)):
        orders = sorted(getattr(cls, 'bl_order', 0) for idname, cls in panels.items()
                        if cls.bl_space_type == 'VIEW_3D' and not getattr(cls, 'bl_parent_id', '')
                        and cls.bl_category == category)
        assert orders == list(range(count)), (category, orders)
    tools_tab = sorted(idname for idname, cls in panels.items() if cls.bl_category == TOOLS)
    assert tools_tab == sorted(DEFAULT_CLOSED), tools_tab
    # Every FSS panel is expected, and a subpanel sits in its parent's tab
    unexpected = sorted(set(panels) - set(EXPECTED) - set(EXPECTED_IMAGE_EDITOR))
    assert not unexpected, unexpected
    for idname, cls in panels.items():
        parent = getattr(cls, 'bl_parent_id', '')
        if parent:
            assert panels[parent].bl_category == cls.bl_category, (idname, cls.bl_category, panels[parent].bl_category)
    def top(category):
        return ', '.join(label for _o, label in sorted(
            (getattr(cls, 'bl_order', 0), cls.bl_label) for cls in panels.values()
            if cls.bl_space_type == 'VIEW_3D' and not getattr(cls, 'bl_parent_id', '') and cls.bl_category == category))
    print(f"PASS: test_layout ({len(panels)} panels; {MSFS}: {top(MSFS)}; {TOOLS}: {top(TOOLS)}, closed by default; "
          f"no Utilities; UV editor: {MSFS} > Packing)")


class _Layout:
    """Records what a panel draws (background Blender has no UI to draw into)."""

    def __init__(self, calls, alert=False):
        self.calls = calls
        self.alert = alert  # inherited by sub-layouts, as in Blender; recorded with each progress bar

    def __getattr__(self, name):
        def call(*args, **kwargs):
            if name in ('progress', 'prop'):
                kwargs['_alert'] = self.alert
            self.calls.append((name, args, kwargs))
            if name == 'operator':
                kwargs['_op'] = SimpleNamespace()  # panels set operator properties on it; kept for the checks
                return kwargs['_op']
            if name == 'panel':  # Blender's layout panel: header and body, drawn open
                return _Layout(self.calls, self.alert), _Layout(self.calls, self.alert)
            if name in ('row', 'column', 'box', 'split', 'grid_flow', 'column_flow'):
                return _Layout(self.calls, self.alert)
            return None
        return call


def test_draw_all():
    me = bpy.data.meshes.new('PANEL_TEST_MESH')
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    obj = bpy.data.objects.new('PANEL_TEST', me)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    drawn = []
    for idname, cls in sorted(fss_panels().items()):
        if hasattr(cls, 'poll') and not cls.poll(bpy.context):
            continue
        calls = []
        cls.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        drawn.append(idname)
    seams = []
    bpy.types.FSS_PT_uv_autoseam.draw(SimpleNamespace(layout=_Layout(seams)), bpy.context)
    texts = [kwargs.get('text') for name, _args, kwargs in seams if name == 'operator']
    assert 'Skip Auto Seam' in texts, texts
    packing = []
    bpy.types.FSS_PT_uv_marks.draw(SimpleNamespace(layout=_Layout(packing)), bpy.context)
    texts = [kwargs.get('text') for name, _args, kwargs in packing if name == 'operator']
    assert 'Skip Auto Seam' not in texts, texts
    # Density marks are live fields: no Apply, no Select Marked (decision 109), no presets (decision 134)
    assert 'Apply' not in texts and 'Select Marked' not in texts and not {'Lower', 'Higher'} & set(texts), texts
    assert 'Check' in texts, texts  # the packer (decision 115); Pack needs a material
    uv_editor = []
    bpy.types.FSS_PT_uv_marks_image.draw(SimpleNamespace(layout=_Layout(uv_editor)), bpy.context)
    assert [(name, kwargs.get('text')) for name, _args, kwargs in uv_editor] == [
        (name, kwargs.get('text')) for name, _args, kwargs in packing]
    checks_calls = []
    bpy.types.FSS_PT_checks.draw(SimpleNamespace(layout=_Layout(checks_calls)), bpy.context)
    ops = [args[0] for name, args, _kwargs in checks_calls if name == 'operator']
    assert 'fss.find_faces_without_area' in ops and 'fss.find_faces_without_uv_area' in ops, ops
    assert 'fss.find_bent_ngons' in ops, ops  # auto-bake decision 104
    assert 'fss.find_animations_off_range' in ops, ops
    materials_calls = []
    bpy.types.FSS_PT_materials.draw(SimpleNamespace(layout=_Layout(materials_calls)), bpy.context)
    ops = [args[0] for name, args, _kwargs in materials_calls if name == 'operator']
    assert ops == ['fss.materials_refresh'], ops  # before the first Refresh: the button and a hint only
    steps = bpy.context.scene.fss_visibility.bl_rna.properties['states']
    assert steps.name == 'Animation Steps', steps.name
    print(f"PASS: test_draw_all ({len(drawn)} panels drawn; Skip Auto Seam in UV Auto Seam only; Packing without Apply and "
          "Select Marked, with Check All, the same in the UV editor; Find Faces Without Area and Find Faces Without UV "
          "Area in Checks; Refresh in Materials; 'Animation Steps')")


def _draw_object_lod():
    """Draw Object LOD; return (label texts, mark buttons as (text, depress), number buttons as (LOD shown, mode,
    level set, depress)), and check that drawing wrote nothing."""
    def snapshot():
        return (bpy.context.window_manager.fss_lod_pending,
                {obj.name: {key: obj[key] for key in obj.keys()} for obj in bpy.data.objects})
    before = snapshot()
    calls = []
    bpy.types.FSS_PT_lod.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
    assert snapshot() == before, (before, snapshot())
    labels = [kwargs.get('text') for name, _args, kwargs in calls if name == 'label']
    ops = [(args[0], kwargs) for name, args, kwargs in calls if name == 'operator']
    marks = [(kwargs['text'], kwargs.get('depress', False)) for _idname, kwargs in ops
             if not kwargs['text'].isdigit()]
    numbers = [(int(kwargs['text']), kwargs['_op'].mode, kwargs['_op'].level, kwargs.get('depress', False))
               for idname, kwargs in ops if kwargs['text'].isdigit()]
    assert all(idname == 'fss.set_object_lod' for idname, kwargs in ops if kwargs['text'].isdigit()), ops
    assert [text for text, _d in marks] == ['Auto', 'Keep', 'Hidden from', 'Visible from'], marks
    return labels, marks, numbers


def _select(objects, active):
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj in objects)
    bpy.context.view_layer.objects.active = active


def _mixed(labels):
    return any('mixed' in (text or '') for text in labels)


def test_object_lod():
    """Object LOD (decision 22): the selection line, the active object's mark, "mixed", the number row only for
    Hidden from / Visible from, the pending choice set by fss.lod_pending and cleared by applying a mark. The row
    (decision 23) shows LOD0 to LOD6 lit where the object is visible; a click sets the last (Hidden from n + 1) or
    first (Visible from n) visible LOD."""
    from fss_blender_tools import lod_model
    wm = bpy.context.window_manager
    scene = bpy.context.scene
    objs = []
    for name in ('LOD_A', 'LOD_B'):
        obj = bpy.data.objects.new(name, None)
        scene.collection.objects.link(obj)
        objs.append(obj)
    a, b = objs
    wm.fss_lod_pending = 'NONE'

    # No selection, no active object
    _select([], None)
    labels, marks, numbers = _draw_object_lod()
    assert 'Select objects to mark them' in labels, labels
    assert not numbers and not any(d for _t, d in marks), (marks, numbers)

    # One object without a mark: Auto pressed, no number row
    _select([a], a)
    labels, marks, numbers = _draw_object_lod()
    assert 'Selected: 1 object (active: LOD_A)' in labels and 'Active object: Auto' in labels, labels
    assert [t for t, d in marks if d] == ['Auto'] and not numbers and not _mixed(labels), (labels, marks, numbers)

    # One object Hidden from 3: Hidden from pressed, the number row with 3 pressed
    a[lod_model.HIDE_KEY] = 3
    labels, marks, numbers = _draw_object_lod()
    assert 'Active object: Hidden from LOD3' in labels, labels
    assert [t for t, d in marks if d] == ['Hidden from'], marks
    assert numbers == [(lod, 'HIDE', min(lod + 1, 6), lod < 3) for lod in range(7)], numbers
    assert 'Visible in:' in labels, labels

    # Mixed selection: Hidden from 3 and Keep; the pressed buttons follow the active object
    b[lod_model.KEEP_KEY] = 1
    _select([a, b], b)
    labels, marks, numbers = _draw_object_lod()
    assert 'Selected: 2 objects (active: LOD_B)' in labels and 'Active object: Keep' in labels, labels
    assert _mixed(labels), labels
    assert [t for t, d in marks if d] == ['Keep'] and not numbers, (marks, numbers)
    # Hidden from 3 and Hidden from 4 are different marks too; two Hidden from 3 are not mixed
    del b[lod_model.KEEP_KEY]
    b[lod_model.HIDE_KEY] = 4
    assert _mixed(_draw_object_lod()[0])
    b[lod_model.HIDE_KEY] = 3
    assert not _mixed(_draw_object_lod()[0])

    # Pending Hidden from on an Auto object: Hidden from pressed, the number row with no number pressed
    del a[lod_model.HIDE_KEY]
    _select([a], a)
    assert bpy.ops.fss.lod_pending(mode='HIDE') == {'FINISHED'}
    assert wm.fss_lod_pending == 'HIDE'
    assert not any(key in a for key in (lod_model.HIDE_KEY, lod_model.SHOW_KEY, lod_model.KEEP_KEY)), dict(a)
    labels, marks, numbers = _draw_object_lod()
    assert [t for t, d in marks if d] == ['Hidden from'], marks
    assert numbers == [(lod, 'HIDE', min(lod + 1, 6), False) for lod in range(7)], numbers
    # Pending Visible from on a Hidden from 2 object: the row switches to Visible from
    a[lod_model.HIDE_KEY] = 2
    bpy.ops.fss.lod_pending(mode='SHOW')
    labels, marks, numbers = _draw_object_lod()
    assert [t for t, d in marks if d] == ['Visible from'], marks
    assert numbers == [(lod, 'SHOW', max(lod, 1), False) for lod in range(7)], numbers
    # A number applies the mark and clears the pending choice
    assert bpy.ops.fss.set_object_lod(mode='SHOW', level=2) == {'FINISHED'}
    assert wm.fss_lod_pending == 'NONE'
    assert lod_model.mark(a, lod_model.SHOW_KEY) == 2 and lod_model.HIDE_KEY not in a, dict(a)
    labels, marks, numbers = _draw_object_lod()
    assert [t for t, d in marks if d] == ['Visible from'], marks
    assert numbers == [(lod, 'SHOW', max(lod, 1), lod >= 2) for lod in range(7)], numbers
    # Auto applies at once and clears a pending choice too
    bpy.ops.fss.lod_pending(mode='HIDE')
    assert bpy.ops.fss.set_object_lod(mode='AUTO') == {'FINISHED'}
    assert wm.fss_lod_pending == 'NONE' and lod_model.SHOW_KEY not in a, dict(a)
    # Without a selection the pending choice cannot be made
    _select([], None)
    assert not bpy.ops.fss.lod_pending.poll()
    for obj in objs:
        bpy.data.objects.remove(obj)
    print("PASS: test_object_lod (no selection, one object, Hidden from 3, mixed selection, pending Hidden from / "
          "Visible from, a number applies and clears the pending choice, Auto clears it; drawing writes nothing)")



def test_export_settings_one_table():
    """Export Settings: no Model Type, no Exterior Diameter, and the same table fields for every model."""
    settings = bpy.context.scene.fss_lod_settings
    assert 'model_type' not in settings.bl_rna.properties and 'exterior_diameter' not in settings.bl_rna.properties
    assert not hasattr(bpy.types, 'FSS_OT_LodEditTable') and 'lod_edit_table' not in dir(bpy.ops.fss)
    calls = []
    bpy.types.FSS_PT_lod_export.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
    texts = [kwargs.get('text') or '' for name, _args, kwargs in calls if name == 'label']
    props = [args[1] for name, args, _kwargs in calls if name == 'prop']
    assert not any('exterior' in text.lower() for text in texts), texts
    assert not {'model_type', 'exterior_diameter'}.intersection(props), props
    # Pad LOD Sphere: a multiplier, 1 to 10; the line under it says what MSFS sees (or asks for a Refresh)
    assert any(text.startswith('MSFS sees:') or text.startswith('Press Refresh') for text in texts), texts
    prop = settings.bl_rna.properties['pad_factor']
    assert prop.name == 'Pad LOD Sphere Multiplier' and prop.hard_min == 1.0 and prop.hard_max == 10.0, prop
    calls = []
    bpy.types.FSS_PT_lod_export_advanced.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
    props = [args[1] for name, args, _kwargs in calls if name == 'prop']
    assert props == ['msfs_vertex_factor'], props
    assert not {'min_sizes_fs24', 'min_sizes_fs20', 'preview_target', 'quotas', 'lowest_cutoff'} & \
        set(settings.bl_rna.properties.keys())
    # No sphere box list, even with the sphere shown; the toggle stays
    bpy.context.scene.fss_lod_show_sphere = True
    calls = []
    bpy.types.FSS_PT_lod_export.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
    bpy.context.scene.fss_lod_show_sphere = False
    assert not any('box faces' in (kwargs.get('text') or '') for _name, _args, kwargs in calls), calls
    assert 'fss_lod_show_sphere' in [args[1] for name, args, _kwargs in calls if name == 'prop'], calls
    print("PASS: test_export_settings_one_table (no Model Type, Exterior Diameter or Preview Target; one table)")


def test_viewport_lod_excluded():
    """Viewport LOD: the Excluded row only while a preview is on (Off excludes nothing)."""
    scene = bpy.context.scene

    def excluded_shown():
        calls = []
        bpy.types.FSS_PT_lod_viewport.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        return any(name == 'prop' and 'fss_lod_preview_display' in args for name, args, _kwargs in calls)
    scene.fss_viewport_lod_auto = False
    scene.fss_viewport_lod = -1
    assert not excluded_shown()
    for level in (0, 3):
        scene.fss_viewport_lod = level
        assert excluded_shown(), level
    scene.fss_viewport_lod = -1
    scene.fss_viewport_lod_auto = True
    assert excluded_shown()
    scene.fss_viewport_lod_auto = False
    print("PASS: test_viewport_lod_excluded (hidden while Off; shown for LOD0, LOD3 and Auto)")


def test_viewport_lod_view_quota():
    """LOD Settings, whatever the viewport preview: per written LOD its vertices, the quota at the view's screen size
    and a Used bar, no table values; the quota moves with the camera; the LOD MSFS shows is marked; drawing writes
    nothing."""
    from mathutils import Matrix, Vector
    from fss_blender_tools import lod, lod_rules
    scene = bpy.context.scene
    settings = scene.fss_lod_settings
    objs = [_cube('VIEWQ_BIG', 2.0, (0, 0, 0)), _cube('VIEWQ_MID', 0.5, (1.5, 0, 0))]
    scene.fss_viewport_lod_auto = False
    scene.fss_viewport_lod = -1
    assert bpy.ops.fss.lod_refresh() == {'FINISHED'}
    count = settings.write_count
    assert count >= 2, count
    saved_ratio = lod._auto_state['last_ratio']
    reduced = []

    def draw(ratio=None):
        if ratio is not None:
            lod._auto_state['last_ratio'] = ratio
        before = _lod_snapshot()
        calls = []
        bpy.types.FSS_PT_lod_settings.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        assert _lod_snapshot() == before
        reduced[:] = [(kwargs['factor'], kwargs['text']) for name, _args, kwargs in calls
                      if name == 'progress' and not kwargs['text'].endswith(' %')]
        return ([kwargs.get('text') or '' for name, _args, kwargs in calls if name == 'label'],
                [(kwargs['factor'], kwargs['text'], kwargs['_alert']) for name, _args, kwargs in calls
                 if name == 'progress' and kwargs['text'].endswith(' %')],
                [kwargs['text'].split()[0] for name, args, kwargs in calls
                 if name == 'operator' and args[0] == 'fss.lod_view_shown' and kwargs.get('depress')])

    # The same table for Off, a fixed LOD and Auto; the mark is what MSFS shows at this view, not the preview
    near = lod_rules.vertex_quota_at(1.33, settings.msfs_vertex_factor)
    effective = lod_rules.effective_min_sizes(settings.resolved_table, list(settings.vertex_estimates),
                                              settings.msfs_vertex_factor, count)
    expected = f'{lod_rules.lod_from_screen_ratio(1.33, effective, count):02}'
    results = []
    for level, auto in ((-1, False), (1, False), (1, True)):
        scene.fss_viewport_lod_auto = False
        scene.fss_viewport_lod = level
        scene.fss_viewport_lod_auto = auto
        labels, bars, marked = draw(1.33)
        assert all(text in labels for text in ('LOD', 'Vert/Obj', 'Used', 'ToReduce', 'Reduced')), (level, auto, labels)
        assert 'Quota' not in ' '.join(labels), labels
        assert f'This view: LOD{expected} (screen ratio 133.0%)' in labels, labels
        assert len(bars) == count, (labels, bars)
        assert marked == [expected], (marked, expected)
        results.append(bars)
    assert results[0] == results[1] == results[2], results
    scene.fss_viewport_lod_auto = False
    scene.fss_viewport_lod = -1
    for level, (factor, text, red) in enumerate(results[0]):
        pct = 100.0 * settings.vertex_estimates[level] / near
        assert abs(factor - min(pct / 100, 1)) < 1e-6 and text.endswith(' %') and red == (pct > 100), (level, bars)

    # Moved away: the quota falls; no row names a table value
    far = lod_rules.vertex_quota_at(0.05, settings.msfs_vertex_factor)
    labels, bars, _marked = draw(0.05)
    assert far < near and bars[0][1] == lod.format_percent(100.0 * settings.vertex_estimates[0] / far), (far, bars)
    assert not any(text.startswith('table ') for text in labels) and len(bars) == count, (labels, bars)

    # Reduce: what a more detailed LOD must lose; a dash on the LOD shown and below it
    saved = list(settings.vertex_estimates)
    settings.vertex_estimates[0] = near + 18648
    settings.vertex_estimates[1] = near - 60100
    labels, _bars, marked = draw(1.33)
    assert marked == ['01'], marked
    assert '18.65K' in labels, labels
    # A dash on the LOD shown and below it
    assert labels.count('-') == count - 1, labels
    # Vert./Obj and Reduced, per step and not cumulative; the cut-off beside the LOD number
    assert lod.format_count(1113993) == '1.11M' and lod.format_count(3481) == '3.48K', lod.format_count(3481)
    assert lod.format_count(532) == '532' and lod.format_count(999_999) == '1.00M'
    assert lod.format_step(3481, 2192) == '-1.29K' and lod.format_step(5, 5) == '0' and lod.format_step(5, 7) == '+2'
    verts, objects = settings.vertex_estimates, settings.counts
    assert f'{lod.format_count(verts[2])}/{lod.format_count(objects[2])}' in labels, labels
    # Reduced: the share of the previous LOD's vertices this step removed, the step as its text; LOD00 empty, a dash
    assert len(reduced) == count and reduced[0] == (0.0, '-'), reduced
    assert reduced[2][1] == f'{lod.format_step(verts[1], verts[2])}/{lod.format_step(objects[1], objects[2])}', reduced
    assert abs(reduced[2][0] - max(0, verts[1] - verts[2]) / verts[1]) < 1e-6, reduced
    assert f'02 <{lod.format_length(settings.cutoffs[2]).replace(" ", "")}' in labels, labels
    settings.vertex_estimates = saved

    # Viewport LOD holds only the viewport's settings
    calls = []
    bpy.types.FSS_PT_lod_viewport.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
    texts = [kwargs.get('text') or '' for name, _args, kwargs in calls if name == 'label']
    assert 'Vert/Obj' not in texts and not any(name == 'progress' for name, _args, _kwargs in calls), texts
    assert 'msfs_quality' not in [args[1] for name, args, _kwargs in calls if name == 'prop'], calls

    # MSFS Quality: High by default; another setting moves the limit and what shows, and the counts stand
    assert settings.msfs_quality == 'HIGH'
    settings.vertex_estimates[0] = 300000
    settings.vertex_estimates[1] = 1000
    _labels, _bars, marked = draw(1.0)
    assert marked == ['01'], marked
    settings.msfs_quality = 'ULTRA'
    assert settings.scanned
    quota = lod_rules.vertex_quota_at(1.0, settings.msfs_vertex_factor, lod_rules.QUALITY_FACTORS['ULTRA'])
    labels, bars, marked = draw(1.0)
    assert marked == ['00'] and bars[0][1] == lod.format_percent(100.0 * 300000 / quota), (marked, bars)
    settings.msfs_quality = 'HIGH'
    settings.vertex_estimates = saved

    # The last LOD over the quota is still shown: the panel says so
    saved = settings.vertex_estimates[count - 1]
    settings.vertex_estimates[count - 1] = 5_000_000
    labels, _bars, marked = draw(0.0001)
    assert 'Over the limit, shown as the last LOD' in labels and marked == [f'{count - 1:02}'], (labels, marked)
    settings.vertex_estimates[count - 1] = saved

    # The camera drives it without Auto: the ratio comes from the view and the sphere of the last Refresh
    def view(distance):
        window = Matrix.Identity(4)
        window[1][1] = 2.0
        return SimpleNamespace(scene=scene, window_manager=None, region_data=SimpleNamespace(
            view_matrix=Matrix.Translation((0, 0, -distance)), window_matrix=window, is_perspective=True))
    center = (Vector(settings.sphere_box[:3]) + Vector(settings.sphere_box[3:])) / 2
    ratios = []
    for distance in (3.0, 30.0):
        assert lod.update_view_ratio(view(distance))
        camera = Vector((0, 0, distance)) * scene.unit_settings.scale_length
        wanted = lod_rules.screen_ratio(settings.lod_diameter, (camera - center).length, 2 * math.atan(1 / 2.0))
        assert abs(lod._auto_state['last_ratio'] - wanted) < 1e-5, (lod._auto_state['last_ratio'], wanted)
        ratios.append(lod._auto_state['last_ratio'])
    assert ratios[0] > ratios[1], ratios
    assert not lod.update_view_ratio(view(30.0))  # the view did not move
    _labels, bars, _marked = draw()
    quota = lod_rules.vertex_quota_at(ratios[1], settings.msfs_vertex_factor)
    assert bars[0][1] == lod.format_percent(100.0 * settings.vertex_estimates[0] / quota), bars
    # The timer follows the view only while LOD Settings draws its table, and only once the view stopped moving
    lod._auto_state.update(ratio_shown=False, ratio_seen=None)
    still = view(5.0)
    assert not lod.watch_view_ratio(still) and not lod.watch_view_ratio(still), 'LOD Settings closed: nothing measured'
    lod._auto_state['ratio_shown'] = True
    assert not lod.watch_view_ratio(view(6.0)), 'the first look waits'
    assert not lod.watch_view_ratio(still), 'the view moved: it waits'
    assert lod.watch_view_ratio(still), 'the view stopped: measured'
    assert not lod._auto_state['ratio_shown'], 'measured once until the table is drawn again'
    assert not lod.watch_view_ratio(still)
    lod._auto_state['ratio_shown'] = True
    assert not lod.watch_view_ratio(still), 'nothing moved since'
    draw()
    assert lod._auto_state['ratio_shown'], 'the table drawn: the timer follows the view again'
    assert lod.update_view_ratio(view(30.0))
    scene.fss_viewport_lod = 1
    scene.fss_viewport_lod_auto = True
    assert not lod.update_view_ratio(view(9.0)), 'Auto keeps the ratio itself'
    scene.fss_viewport_lod_auto = False
    scene.fss_viewport_lod = -1

    settings.scanned = False
    labels, bars, _marked = draw(0.05)
    assert 'Click Refresh LOD Counts for the quota at this view' in labels and not bars, (labels, bars)
    settings.scanned = True

    lod._auto_state['last_ratio'] = saved_ratio
    lod._auto_state['ratio_view_matrix'] = None
    settings.hide_sizes = (0.0,) * 7
    for obj in objs:
        me = obj.data
        bpy.data.objects.remove(obj)
        bpy.data.meshes.remove(me)
    print(f"PASS: test_viewport_lod_view_quota ({count} LODs; Off, a fixed LOD and Auto alike; quota {near:,} at 133 %, "
          f"{far:,} at 5 %; the camera moves it)")


def _lod_snapshot():
    """What the LOD Settings panels read, to check that drawing writes nothing."""
    settings = bpy.context.scene.fss_lod_settings
    keys = ('scanned', 'write_count', 'counts', 'cutoffs', 'resolved_table', 'vertex_estimates', 'min_sizes',
            'inspect_lod')
    values = {key: getattr(settings, key) for key in keys}
    values = {key: tuple(value) if hasattr(value, '__len__') and not isinstance(value, str) else value
              for key, value in values.items()}
    values['hints'] = [(h.lod_level, h.kind, h.object_name, h.vertices) for h in settings.hints]
    values['viewport_lod'] = bpy.context.scene.fss_viewport_lod
    return values


def _draw_lod_panel(idname):
    """Draw a LOD Settings panel; return (label texts, progress bars as (factor, text, red)); drawing writes
    nothing."""
    before = _lod_snapshot()
    calls = []
    getattr(bpy.types, idname).draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
    assert _lod_snapshot() == before, (before, _lod_snapshot())
    labels = [kwargs.get('text') or '' for name, _args, kwargs in calls if name == 'label']
    bars = [(kwargs['factor'], kwargs['text'], kwargs['_alert']) for name, _args, kwargs in calls
            if name == 'progress']
    return labels, bars


def _cube(name, size, location):
    h = size / 2
    me = bpy.data.meshes.new(name)
    me.from_pydata([(x, y, z) for x in (-h, h) for y in (-h, h) for z in (-h, h)], [],
                   [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    obj = bpy.data.objects.new(name, me)
    obj.location = location
    bpy.context.scene.collection.objects.link(obj)
    return obj


def test_lod_settings_bars():
    """LOD Settings without source counts; Hides Under per LOD in Export Settings; Hints without a quota table or
    Dropped box, with contributor bars as shares of the LOD's vertices; drawing writes nothing."""
    from fss_blender_tools import lod, lod_model, lod_rules
    scene = bpy.context.scene
    settings = scene.fss_lod_settings
    settings.hide_sizes = (0.0,) * 7
    objs = [_cube('BARS_BIG', 2.0, (0, 0, 0)), _cube('BARS_MID', 0.5, (1.5, 0, 0))]
    objs += [_cube(f'BARS_TINY_{i}', 0.001, (-1 + 0.2 * i, 1, 0)) for i in range(10)]
    scene.fss_viewport_lod_auto = False
    scene.fss_viewport_lod = -1
    assert bpy.ops.fss.lod_refresh() == {'FINISHED'}
    assert settings.scanned and settings.write_count >= 2, (settings.scanned, settings.write_count)
    counts = list(settings.counts)[:settings.write_count]

    # A: no source counts in LOD Settings; the table comes from test_viewport_lod_view_quota
    labels, bars = _draw_lod_panel('FSS_PT_lod_settings')
    assert not any(text.endswith(' obj') or ' obj (' in text for _factor, text, _red in bars), bars
    assert 'Vert/Obj' in labels and 'Cached counts: Refresh after editing' in labels, labels
    assert not any(text.startswith('LOD0') and 'hides' in text for text in labels), labels
    assert counts[1] < counts[0], counts  # the tiny cubes are below LOD01's cut-off

    # B: Hides Under per LOD in Export Settings; the first Refresh writes the defaults in, and the XML table is low
    labels, bars = _draw_lod_panel('FSS_PT_lod_export')
    start = labels.index('LOD')
    assert labels[start:start + 4] == ['LOD', 'Hides Under', 'minSize %', 'Shows From'], labels
    assert not bars, bars
    for level in range(1, 7):
        assert abs(settings.hide_sizes[level] - settings.cutoffs[level]) < 1e-5, (level, settings.hide_sizes[:])
    assert settings.hide_sizes[0] == 0.0
    assert all(abs(a - b) < 1e-6 for a, b in zip(settings.resolved_table, lod_rules.MSFS_MIN_SIZES)), \
        list(settings.resolved_table)
    calls = []
    bpy.types.FSS_PT_lod_export.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
    props = [args[1] for name, args, _kwargs in calls if name == 'prop']
    assert props.count('hide_sizes') == 6 and props.count('min_sizes') == 7, calls

    # Padding: the multiplier scales the geometry's sphere; 1 pads nothing; a saved diameter converts once at Refresh
    mesh = settings.mesh_diameter
    plan = lod_model.build_plan(bpy.context)
    labels, _bars = _draw_lod_panel('FSS_PT_lod_export')
    assert any('origins outside the geometry' in text for text in labels), labels
    far_names = [name for name, _outside in plan['far_nodes']]
    assert far_names, plan['far_nodes']
    assert plan['padding'] is None and settings.pad_factor == 1.0, plan['padding']
    def pad_diameter():
        half = lod_model.build_plan(bpy.context)['padding'][1]
        return 2.0 * sum(value * value for value in half) ** .5

    settings.pad_factor = 2.0
    assert abs(pad_diameter() - 2.0 * mesh) < 1e-3, (pad_diameter(), mesh)
    assert bpy.ops.fss.lod_refresh() == {'FINISHED'}
    # this scene has a far origin: at 2x it stays outside the padding and the panel says so
    assert settings.lod_diameter > 2.0 * mesh + .01, settings.lod_diameter
    labels, _bars = _draw_lod_panel('FSS_PT_lod_export')
    assert any('origins outside the padding' in text for text in labels), labels
    assert not any('origins outside the geometry' in text for text in labels), labels
    assert lod_model.build_plan(bpy.context)['far_nodes'], 'the far origin is still outside at 2x'
    # the padding changed, not yet refreshed: the list was measured with the old padding and is not shown
    settings.pad_factor = 3.0
    labels, _bars = _draw_lod_panel('FSS_PT_lod_export')
    assert not any('origins outside' in text for text in labels), labels
    assert 'Press Refresh LOD Counts to apply' in labels, labels
    # at 10x the padding encloses it: MSFS sees exactly ten times the geometry's sphere
    settings.pad_factor = 10.0
    assert bpy.ops.fss.lod_refresh() == {'FINISHED'}
    assert abs(settings.lod_diameter - 10.0 * mesh) < 1e-3, (settings.lod_diameter, mesh)
    labels, _bars = _draw_lod_panel('FSS_PT_lod_export')
    assert any(text.startswith('MSFS sees:') and 'geometry' in text for text in labels), labels
    # ... and no warning is left: the origin no longer matters
    assert not lod_model.build_plan(bpy.context)['far_nodes'], 'the padding encloses the far origin at 10x'
    assert not any('origins outside' in text for text in labels), labels
    assert 'Above 5x has not been tested in the simulator' in labels, labels
    settings.pad_factor = 1.0
    settings.reference_size = 2.5 * mesh
    assert abs(pad_diameter() - 2.5 * mesh) < 1e-3, pad_diameter()
    assert bpy.ops.fss.lod_refresh() == {'FINISHED'}
    assert settings.reference_size == 0.0 and abs(settings.pad_factor - 2.5) < 1e-3, settings.pad_factor
    assert settings.scanned
    settings.pad_factor = 1.0
    assert bpy.ops.fss.lod_refresh() == {'FINISHED'}

    # A typed minSize holds a LOD back: Shows From, the plan's XML table and the view follow at once, counts stay valid
    settings.vertex_estimates[0] = 1000
    settings.min_sizes[0] = 150.0
    assert settings.scanned
    labels, _bars = _draw_lod_panel('FSS_PT_lod_export')
    assert '150 %' in labels, labels
    assert abs(lod_model.build_plan(bpy.context)['table'][0] - 1.5) < 1e-6
    lod.apply_viewport_lod(bpy.context)
    settings.min_sizes = tuple(value * 100.0 for value in lod_rules.MSFS_MIN_SIZES)
    assert bpy.ops.fss.lod_refresh() == {'FINISHED'}
    # Hints has no quota table and no Dropped box
    labels, bars = _draw_lod_panel('FSS_PT_lod_quota_hints')
    assert not {'Quota', 'Quota Here', 'Used', 'Shows From'} & set(labels), labels
    assert not any(text.startswith('Dropped at export') for text in labels), labels
    assert 'Per LOD Vertex Contributors' in labels and 'Hints for LOD:' not in labels, labels
    assert not any(text.startswith('Largest contributors') for text in labels), labels

    # C: contributor bars, factor = vertices / the LOD's vertices
    total = settings.vertex_estimates[0]
    contributors = [h for h in settings.hints if h.lod_level == 0 and h.kind == 'CONTRIBUTOR'][:5]
    shares = [bar for bar in bars if bar[1].startswith('~')]
    assert contributors and len(shares) == len(contributors), (shares, len(contributors))
    for h, (factor, text, _red) in zip(contributors, shares):
        assert abs(factor - h.vertices / total) < 1e-6 and text.startswith(f'~{h.vertices:,} ('), (factor, text)

    # A heavy LOD: the size it needs, which a near camera can reach; the last LOD is the fallback
    vertex_factor = settings.msfs_vertex_factor
    settings.vertex_estimates[0] = 5_000_000
    effective = lod_rules.effective_min_sizes(settings.resolved_table, list(settings.vertex_estimates),
                                              vertex_factor, settings.write_count)
    assert effective[0] > 1.0, effective
    labels, bars = _draw_lod_panel('FSS_PT_lod_export')
    needs = f'{effective[0] * 100:.0f} %'
    assert needs in labels and 'fallback' in labels and not any(t.startswith('never') for t in labels), labels

    # A typed Hides Under: the counts wait for a Refresh, which then uses it and keeps it
    written = settings.write_count
    settings.hide_sizes[1] = 1.0
    assert not settings.scanned
    labels, bars = _draw_lod_panel('FSS_PT_lod_export')
    assert labels.count('-') == 8 and 'Press Refresh LOD Counts for Shows From' in labels, labels
    assert bpy.ops.fss.lod_refresh() == {'FINISHED'}
    assert abs(settings.cutoffs[1] - 1.0) < 1e-6 and abs(settings.hide_sizes[1] - 1.0) < 1e-6, list(settings.cutoffs)
    assert settings.counts[1] < counts[1], (list(settings.counts), counts)
    assert written >= 2
    settings.hide_sizes = (0.0,) * 7

    for obj in objs:
        bpy.data.objects.remove(obj)
    print(f"PASS: test_lod_settings_bars (objects {counts}, bars count / LOD00; Hides Under per LOD, written at the first "
          f"Refresh and kept, Shows From '{needs}'; {len(shares)} contributor bars as shares; drawing writes "
          f"nothing)")


def test_add_parent():
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    collection = bpy.data.collections.new("PARTS")
    scene.collection.children.link(collection)

    def new(name, parent=None, location=(0.0, 0.0, 0.0)):
        obj = bpy.data.objects.new(name, None)
        collection.objects.link(obj)
        obj.parent = parent
        obj.location = location
        return obj

    def select(*objects, active=None):
        bpy.context.view_layer.update()  # new objects reach the view layer here
        for obj in bpy.context.view_layer.objects:
            obj.select_set(obj in objects)
        bpy.context.view_layer.objects.active = active
        assert set(bpy.context.selected_objects) == set(objects)

    root = new("ROOT", location=(1.0, 0.0, 0.0))
    root.rotation_euler = (0.0, 0.0, 0.5)
    a, b = new("A", root, (1.0, 2.0, 3.0)), new("B", root, (-1.0, 0.0, 0.0))
    b.rotation_euler = (0.3, 0.0, 0.0)
    a.rotation_euler = (0.0, 0.7, 0.0)
    other = new("OTHER")
    child = new("CHILD", a)

    def note(calls):
        return [kwargs for name, _args, kwargs in calls if name == 'label' and 'different parents' in kwargs.get('text', '')]

    def draw():
        calls = []
        bpy.types.FSS_PT_tools.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        return calls

    # Not siblings: refused, with a note in the panel; also a selected object with its own child
    for objects in ((a, other), (a, child)):
        select(*objects, active=a)
        assert not bpy.ops.fss.add_empty_parent.poll()
        assert note(draw())

    # Siblings: one empty, at the active object, under their parent; nothing moves
    select(a, b, active=a)
    assert bpy.ops.fss.add_empty_parent.poll() and not note(draw())
    before = {a: a.matrix_world.copy(), b: b.matrix_world.copy()}
    scene.fss_empty_parent_mode = 'MERGE'
    scene.fss_empty_parent_marker_name = "PANEL"
    assert bpy.ops.fss.add_empty_parent() == {'FINISHED'}
    bpy.context.view_layer.update()
    empty = bpy.data.objects["@MERGE_PANEL"]
    assert a.parent is empty and b.parent is empty and empty.parent is root
    assert [o.name for o in empty.users_collection] == ["PARTS"]
    for obj, world in before.items():
        assert all(abs(x - y) < 1e-5 for ra, rb in zip(obj.matrix_world, world) for x, y in zip(ra, rb)), obj.name
    loc, rot, scale = empty.matrix_world.decompose()
    want_loc, want_rot, _ = before[a].decompose()
    assert (loc - want_loc).length < 1e-5 and abs(rot.dot(want_rot)) > 1 - 1e-5 and abs(scale.x - 1) < 1e-5

    # An inactive selection follows the first selected object; the name rules
    assert build_names(scene, other) == {
        'MANUAL': "OTHER_PARENT", 'SUFFIX': "OTHER_PARENT", 'PREFIX': "PARENT_OTHER", 'MERGE': "@MERGE_OTHER",
        'NOMERGE': "@NOMERGE_OTHER", 'ZONE': "@ZONE_OTHER"}, build_names(scene, other)
    # A marker is not doubled, and a typed name stays with its object
    marked = new("@MERGE_DOOR")
    select(marked, active=marked)
    scene.fss_empty_parent_mode = 'ZONE'
    assert scene.fss_empty_parent_marker_name == "DOOR"
    assert bpy.ops.fss.add_empty_parent() == {'FINISHED'}
    assert marked.parent.name == "@ZONE_DOOR"

    # Bones of one armature are different parents
    armature = bpy.data.objects.new("ARM", bpy.data.armatures.new("ARM"))
    collection.objects.link(armature)
    c, d = new("C", armature), new("D", armature)
    c.parent_type = d.parent_type = 'BONE'
    c.parent_bone, d.parent_bone = "ONE", "TWO"
    select(c, d, active=c)
    assert not bpy.ops.fss.add_empty_parent.poll()
    print("PASS: test_add_parent (siblings get one empty at the active object; others refused with a note)")


def test_rename_meshes():
    bpy.ops.wm.read_homefile(use_empty=True)
    collection = bpy.context.scene.collection

    def new(name, mesh_name=None, parent=None):
        data = None
        if mesh_name is not None:
            data = bpy.data.meshes.get(mesh_name) or bpy.data.meshes.new(mesh_name)
        obj = bpy.data.objects.new(name, data)
        collection.objects.link(obj)
        obj.parent = parent
        return obj

    root = new("ROOT")
    plain = new("PLAIN", "Cube.001", root)
    marked = new("@NOMERGE_PANEL", "Cube.002", root)
    deep = new("DEEP", "Cube.003", new("GROUP", None, root))
    hidden = new("HIDDEN", "Cube.004", root)
    # Shared with a user outside the selection, which sorts first
    in_shared = new("SCREW_B", "Screw", root)
    out_shared = new("SCREW_A", "Screw")
    # Two meshes holding each other's names, a name taken outside, one already right, one not touched
    swap_a = new("SWAP_A", "MESH_SWAP_B", root)
    swap_b = new("SWAP_B", "MESH_SWAP_A", root)
    taken = new("TAKEN", "Cube.005", root)
    outside_taken = new("ELSEWHERE", "MESH_TAKEN")
    done = new("DONE", "MESH_DONE", root)
    untouched = new("UNTOUCHED", "Cube.006")

    bpy.context.view_layer.update()
    hidden.hide_set(True)
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj is root)
    assert bpy.ops.fss.add_empty_parent.poll() and bpy.ops.fss.rename_meshes.poll()
    assert bpy.ops.fss.rename_meshes() == {'FINISHED'}

    expected = {plain: "MESH_PLAIN", marked: "MESH_PANEL", deep: "MESH_DEEP", hidden: "MESH_HIDDEN",
                in_shared: "MESH_SHARED_SCREW_A", out_shared: "MESH_SHARED_SCREW_A", swap_a: "MESH_SWAP_A",
                swap_b: "MESH_SWAP_B", taken: "MESH_TAKEN.001", outside_taken: "MESH_TAKEN", done: "MESH_DONE",
                untouched: "Cube.006"}
    got = {obj: obj.data.name for obj in expected}
    assert got == expected, {obj.name: name for obj, name in got.items()}
    assert not [mesh.name for mesh in bpy.data.meshes if mesh.name.startswith("FSS_RENAME_")]
    assert root.name == "ROOT" and marked.name == "@NOMERGE_PANEL", "object names stay"

    # Several roots, and nothing to rename
    empty = new("EMPTY")
    other = new("OTHER", "Cube.007")
    bpy.context.view_layer.update()
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj in (empty, other, untouched))
    assert bpy.ops.fss.rename_meshes() == {'FINISHED'}
    assert (other.data.name, untouched.data.name) == ("MESH_OTHER", "MESH_UNTOUCHED")
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj is empty)
    try:
        result = bpy.ops.fss.rename_meshes()
    except RuntimeError:  # the warning of a cancelled operator is raised in background Blender
        result = {'CANCELLED'}
    assert result == {'CANCELLED'}
    print("PASS: test_rename_meshes (subtree with hidden objects, shared, markers, swaps, a taken name, linked not run)")


def build_names(scene, obj):
    from fss_blender_tools import tools
    for candidate in bpy.context.view_layer.objects:
        candidate.select_set(candidate is obj)
    bpy.context.view_layer.objects.active = None
    bpy.context.view_layer.update()
    names = {}
    for mode in ('MANUAL', 'SUFFIX', 'PREFIX', 'MERGE', 'NOMERGE', 'ZONE'):
        scene.fss_empty_parent_mode = mode
        names[mode] = tools.build_empty_parent_name(scene, tools._anchor_object(bpy.context))
    return names


AO_OPERATORS = {'ao_bake_refresh', 'ao_run', 'ao_object_step', 'ao_bake_start', 'ao_bake_select', 'ao_bake_tree_set',
                'ao_bake_detect', 'ao_bake_tree_fold', 'ao_bake_tree_select', 'ao_bake_tree_highlight',
                'ao_bake_tree_select_all', 'ao_bake_tree_highlight_all', 'ao_bake_tree_toggle',
                'ao_bake_custom_occluders', 'ao_apply', 'ao_fetch_vertex_color',
                'ao_preview', 'ao_preview_update'}  # all but the two Cancels and Preview Off


def _drawn():
    """Every FSS panel's drawn calls (None when its poll hides it)."""
    out = {}
    for idname, cls in sorted(fss_panels().items()):
        if hasattr(cls, 'poll') and not cls.poll(bpy.context):
            out[idname] = None
            continue
        calls = []
        cls.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        out[idname] = [(n, a, {k: v for k, v in kw.items() if k != '_op'}) for n, a, kw in calls]
    return out


def _polls():
    """The poll of every fss operator."""
    out = {}
    for name in dir(bpy.ops.fss):
        try:
            out[name] = getattr(bpy.ops.fss, name).poll()
        except Exception as exc:  # noqa: BLE001
            out[name] = type(exc).__name__
    return out


def _md5(path):
    import hashlib
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


def test_ao_bake_unavailable():
    """Apply-native-copy decision 6: with fss_ao_copy.dll moved away, and with libjxl's jxl.dll moved away (each put
    back and its md5 checked): AO Bake's first line is the reason (icon ERROR), the rest of it is drawn as before, its
    operators' polls refuse; every other panel draws as before and every other operator's poll is unchanged."""
    from fss_blender_tools import ao_bake_core as core
    nat, lib = core.native_copy(), core.jxl()
    assert nat.unavailable() is None, nat.unavailable()
    before_draw, before_polls = _drawn(), _polls()
    assert AO_OPERATORS <= set(before_polls), AO_OPERATORS - set(before_polls)
    whys = []
    for path in (Path(nat.LIB_DIR) / nat.DLL, Path(lib.LIB_DIR) / 'jxl.dll'):
        md5 = _md5(path)
        away = path.with_name(path.name + '.away')
        path.rename(away)
        try:
            nat.reset()
            lib.reset()
            why = nat.unavailable()
            draw, polls = _drawn(), _polls()
        finally:
            away.rename(path)
            nat.reset()
            lib.reset()
        assert _md5(path) == md5, path
        assert why and path.name in why and 'missing' in why, why
        ao = draw['FSS_PT_ao_bake']
        assert ao[0] == ('label', (), {'text': f'Not available: {why}', 'icon': 'ERROR'}), ao[:2]
        assert ao[1:] == before_draw['FSS_PT_ao_bake'], 'the rest of AO Bake changed'
        other = [k for k in draw if k != 'FSS_PT_ao_bake' and draw[k] != before_draw[k]]
        assert not other, other
        assert not any(polls[n] for n in AO_OPERATORS), {n: polls[n] for n in AO_OPERATORS}
        changed = {n for n in polls if polls[n] != before_polls[n]}
        assert changed <= AO_OPERATORS, changed - AO_OPERATORS
        whys.append(why)
    assert nat.unavailable() is None and _drawn() == before_draw and _polls() == before_polls
    print(f'PASS: test_ao_bake_unavailable ({len(before_draw)} panels, {len(before_polls)} operators; the DLL away: '
          f'"{whys[0]}"; jxl.dll away: "{whys[1]}"; each: the reason first in AO Bake, its {len(AO_OPERATORS)} '
          f'operators refused, every other panel and poll unchanged; moved back, md5s unchanged)')


def test_ao_one_instance_box():
    """AO bake decision 77: the Object box of a One Instance mesh's copy draws no Copy picker (`instance`); the
    drop-down (`bake_copy`) only with two or more of the mesh's copies selected, its items those copies by name, its
    value the active one until the artist picks another; from the last Refresh, "One Instance: baked from <copy>" for
    a master with an index entry, "One Instance: <copy> (first by name)" without one, and "Bake Selected bakes <copy>"
    when the selection would bake another copy."""
    from fss_blender_tools import ao_bake, ao_bake_store as store
    mat = bpy.data.materials.new('PANEL_ONE_MAT')
    me = bpy.data.meshes.new('PANEL_ONE_MESH')
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    me.uv_layers.new(name='UVMap')
    me.materials.append(mat)
    objs = {}
    for i, name in enumerate(('ONE_C', 'ONE_A', 'ONE_B')):
        objs[name] = bpy.data.objects.new(name, me)
        objs[name].location = (3.0 * i, 10.0, 0.0)
        bpy.context.scene.collection.objects.link(objs[name])
    bpy.context.view_layer.update()
    a, b, c = objs['ONE_A'], objs['ONE_B'], objs['ONE_C']
    me.fss_ao_shared.combine = 'ONE'

    def box(selected, active):
        _select(selected, active)
        calls = []
        ao_bake._draw_object(_Layout(calls), bpy.context)
        props = [args[1] for name, args, _kwargs in calls if name == 'prop']
        labels = [kwargs.get('text') for name, _args, kwargs in calls if name == 'label']
        return props, labels

    saved = dict(store._state)
    seen = {}
    try:
        # before a Refresh: no line; one copy selected: no drop-down
        props, labels = box([a], a)
        assert 'instance' not in props and 'bake_copy' not in props, props
        assert not any('One Instance' in (t or '') for t in labels), labels
        seen['one selected'] = props
        # two selected, ONE_C active: the drop-down, its items the two, its value the active one
        props, labels = box([a, c], c)
        assert 'instance' not in props and props.count('bake_copy') == 1, props
        items = [i[0] for i in ao_bake.bake_copy_items(me.fss_ao_shared, bpy.context)]
        assert items == ['ONE_A', 'ONE_C'] and me.fss_ao_shared.bake_copy == 'ONE_C', (items, me.fss_ao_shared.bake_copy)
        me.fss_ao_shared.bake_copy = 'ONE_A'
        assert me.fss_ao_shared.bake_copy_name == 'ONE_A' and me.fss_ao_shared.bake_copy == 'ONE_A'
        seen['two selected'] = items
        # the last Refresh: the master baked from ONE_B; the selection (A and C, the drop-down A) bakes ONE_A
        store._state.update(items={'k': dict(combine='ONE', users=['ONE_A', 'ONE_B', 'ONE_C'], baked_from='ONE_B',
                                             copies=[dict(object='ONE_B')])},
                            by_object={n: 'k' for n in objs})
        props, labels = box([a, c], c)
        assert 'One Instance: baked from ONE_B' in labels and 'Bake Selected bakes ONE_A' in labels, labels
        seen['baked from'] = [t for t in labels if 'One Instance' in (t or '') or 'Bake Selected' in (t or '')]
        # ONE_B alone selected: the copy it was baked from, no second line
        props, labels = box([b], b)
        assert 'One Instance: baked from ONE_B' in labels and not any('Bake Selected' in (t or '') for t in labels)
        assert 'bake_copy' not in props, props
        # no index entry: the first by name; ONE_A selected bakes it, the same copy: no second line
        store._state['items']['k']['baked_from'] = None
        props, labels = box([a], a)
        assert 'One Instance: ONE_A (first by name)' in labels, labels
        assert not any('Bake Selected' in (t or '') for t in labels), labels
        props, labels = box([b], b)
        assert 'Bake Selected bakes ONE_B' in labels, labels
        seen['first by name'] = [t for t in labels if 'One Instance' in (t or '') or 'Bake Selected' in (t or '')]
        # no motion from a Refresh (before one, or a copy not baked): the Poses row only when it or a parent moves
        store._state.update(items={}, by_object={})
        props, labels = box([a], a)
        assert 'pose_mode' not in props and 'pose_combine' not in props, props
        parent = bpy.data.objects.new('ONE_PARENT', None)
        bpy.context.scene.collection.objects.link(parent)
        try:
            a.parent = parent
            parent.keyframe_insert('location', frame=0)
            props, labels = box([a], a)
            assert 'pose_mode' in props and 'poses' not in props and 'pose_combine' in props, props  # decision 116
            a.fss_ao_bake.pose_mode = 'MANUAL'
            props, labels = box([a], a)
            assert 'pose_mode' in props and 'poses' in props and 'pose_combine' in props, props
            seen['poses before a Refresh'] = props
        finally:
            a.parent = None
            bpy.data.objects.remove(parent)
    finally:
        store._state.clear()
        store._state.update(saved)
        for o in objs.values():
            bpy.data.objects.remove(o)
        bpy.data.meshes.remove(me)
        bpy.data.materials.remove(mat)
    print(f'PASS: test_ao_one_instance_box (no Copy picker; one copy selected: {seen["one selected"]}; the drop-down '
          f'with two: {seen["two selected"]}; {seen["baked from"]}; {seen["first by name"]}; Poses before a Refresh: '
          f'{seen["poses before a Refresh"]})')


def test_ao_channel_toggles():
    """AO bake decisions 79, 82, 84, 85 and 87: the Run panel draws one grid of ticks (checkboxes, not toggles), a row
    each for AO, CM, Albedo, Roughness, Metal and Emissive, Bake Selected left and Apply right (the channels off by
    default); an Apply tick is alert when a selected master's grade of it is mesh changed, and the warning line counts
    them; the Object box lists the material channels its master has (from the last Refresh), one line each with its
    grade, and none it does not have; a shared mesh with two copies selected shows Bake Copy (the copy its albedo,
    roughness and metal are baked from) only while one of those is ticked to bake (not for Emissive alone, decision
    87; One Instance shows it anyway, decision 77)."""
    from fss_blender_tools import ao_bake, ao_bake_store as store
    groups = store.core.CHANNEL_GROUPS
    s = bpy.context.scene.fss_ao_bake
    assert not any(getattr(s, f'{w}_{g}') for w in ('bake', 'apply') for g in groups)
    assert s.bake_ao and s.apply_ao and not s.curvature and not s.apply_cm
    grid_props = ['bake_ao', 'apply_ao', 'curvature', 'apply_cm'] + [f'{w}_{g}' for g in groups
                                                                      for w in ('bake', 'apply')]

    def run_grid():
        calls = []
        bpy.types.FSS_PT_ao_run.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        ticks = [(args[1], kwargs) for name, args, kwargs in calls if name == 'prop' and args[1] in grid_props]
        labels = [kwargs.get('text') for name, _args, kwargs in calls if name == 'label']
        return calls, ticks, labels
    calls, ticks, _labels = run_grid()
    toggles = [p for p, _kw in ticks]
    assert toggles == grid_props, toggles  # decision 84: AO to Emissive, Bake left, Apply right
    assert not any(kw.get('toggle') for name, _a, kw in calls if name == 'prop'), 'a toggle button is drawn'
    assert sum(1 for name, _a, _kw in calls if name == 'grid_flow') == 1
    n_sel = len(bpy.context.selected_objects)
    texts = [kw.get('text') for _p, kw in ticks]
    assert texts[4] == f'Albedo Bake Selected ({n_sel})', texts
    assert texts[11].startswith(f'Apply Emissive to Texture ({n_sel} objs, '), texts
    names = [s.bl_rna.properties[f'bake_{g}'].name for g in groups]
    assert names == ['Albedo', 'Roughness', 'Metal', 'Emissive'], names
    # Channel Samples (Session 64): 64 by default, drawn with the baker's settings, in the job's settings
    assert s.channel_samples == 64, s.channel_samples
    bake_calls = []
    ao_bake._draw_bake(_Layout(bake_calls), bpy.context, s)
    assert 'channel_samples' in [args[1] for name, args, _kw in bake_calls if name == 'prop'], bake_calls
    assert store.settings_dict(bpy.context.scene)['channel_samples'] == 64
    mat = bpy.data.materials.new('PANEL_CH_MAT')
    me = bpy.data.meshes.new('PANEL_CH_MESH')
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    me.uv_layers.new(name='UVMap')
    me.materials.append(mat)
    a = bpy.data.objects.new('CH_A', me)
    b = bpy.data.objects.new('CH_B', me)
    for i, o in enumerate((a, b)):
        o.location = (3.0 * i, 20.0, 0.0)
        bpy.context.scene.collection.objects.link(o)
    bpy.context.view_layer.update()

    def box(selected, active):
        _select(selected, active)
        calls = []
        ao_bake._draw_object(_Layout(calls), bpy.context)
        return ([args[1] for name, args, _kwargs in calls if name == 'prop'],
                [kwargs.get('text') for name, _args, kwargs in calls if name == 'label'])

    def lines(labels):
        return [t for t in labels if t and t.split(':')[0] in ('Albedo', 'Roughness', 'Metal', 'Emissive')]
    saved = dict(store._state)
    seen = {}
    try:
        _props, labels = box([a], a)
        assert lines(labels) == [], labels  # before a Refresh
        store._state.update(items={'k': dict(users=['CH_A', 'CH_B'],
                                             ch_grades={'albedo': 'UP_TO_DATE', 'rough': 'MESH'})},
                            by_object={'CH_A': 'k', 'CH_B': 'k'})
        _props, labels = box([a], a)
        assert lines(labels) == ['Albedo: up to date', 'Roughness: mesh changed'], labels
        seen['two channels'] = lines(labels)
        # decision 85: an Apply tick alert where a selected master's grade of it is mesh changed, and the warning
        _select([a], a)
        s.apply_rough = s.apply_albedo = True
        _calls, ticks, labels = run_grid()
        alert = {p: kw['_alert'] for p, kw in ticks}
        assert alert['apply_rough'] and not alert['apply_albedo'] and not alert['apply_ao'], alert
        assert not alert['bake_rough'], alert
        warn = [t for t in labels if t and 'applied anyway' in t]
        assert warn == ['1 mesh changed since its bake: applied anyway'], labels
        s.apply_rough = False
        _calls, ticks, labels = run_grid()
        assert not any(kw['_alert'] for _p, kw in ticks), ticks
        assert not [t for t in labels if t and 'applied anyway' in t], labels
        s.apply_albedo = False
        seen['alert'] = f"Apply Roughness alert, '{warn[0]}'"
        store._state['items']['k']['ch_grades'] = {}
        _props, labels = box([a], a)
        assert lines(labels) == [], labels
        # Bake Copy for a shared mesh's channels (Average): only while a channel is ticked to bake
        props, _labels = box([a, b], a)
        assert 'bake_copy' not in props, props
        s.bake_emis = True  # decision 87: the emissive is combined over the copies, no copy to choose
        props, _labels = box([a, b], a)
        assert 'bake_copy' not in props, props
        s.bake_emis = False
        s.bake_albedo = True
        props, _labels = box([a, b], a)
        assert props.count('bake_copy') == 1, props
        props, _labels = box([a], a)
        assert 'bake_copy' not in props, props  # one copy selected
        seen['Bake Copy'] = 'with Albedo ticked and two copies selected'
    finally:
        s.bake_albedo = s.bake_emis = s.apply_rough = s.apply_albedo = False
        store._state.clear()
        store._state.update(saved)
        for o in (a, b):
            bpy.data.objects.remove(o)
        bpy.data.meshes.remove(me)
        bpy.data.materials.remove(mat)
    print(f"PASS: test_ao_channel_toggles (Run grid: {len(toggles)} checkboxes {toggles}, none a toggle; "
          f"{seen['alert']}; the Object box: {seen['two channels']}, none without; Bake Copy {seen['Bake Copy']}, "
          f"not with Emissive alone)")


def test_ao_vertex_color_rows():
    """AO bake decisions 88, 89 and 95: under the Run grid, one row per ticked Bake of AO, Albedo, Roughness, Metal and
    Emissive (in that order) with its vertex colour source checkbox, and Overwrite / Multiply expanded only while the
    source is ticked; none for a channel whose Bake is not ticked; off and Multiply by default; the job's
    settings carry the ticked sources. Decision 91: Read (Second Color Attribute by default, or Active Attribute)
    drawn once, after the rows, only while a drawn source is ticked, and carried in the job's settings."""
    from fss_blender_tools import ao_bake_store as store
    s = bpy.context.scene.fss_ao_bake
    vc = ('ao', 'albedo', 'rough', 'metal', 'emis')
    assert not any(getattr(s, f'vc_{g}') for g in vc)
    assert all(getattr(s, f'vc_{g}_mode') == 'MULTIPLY' for g in vc)
    names = [s.bl_rna.properties[f'vc_{g}'].name for g in vc]
    assert names == ['AO from Vertex Color Red', 'Albedo from Vertex Color', 'Roughness from Vertex Color Green',
                     'Metal from Vertex Color Blue', 'Emissive from Vertex Color'], names
    keep = {p_: getattr(s, p_) for p_ in ('bake_ao', 'bake_albedo', 'bake_rough', 'bake_metal', 'bake_emis')}

    def rows():
        calls = []
        bpy.types.FSS_PT_ao_run.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        return [(args[1], bool(kw.get('expand'))) for name, args, kw in calls
                if name == 'prop' and (args[1].startswith(('vc_', 'cv_')) or args[1].endswith('_source'))]
    seen = {}
    try:
        for p_ in keep:
            setattr(s, p_, False)
        assert rows() == [], rows()
        s.bake_emis = True
        assert rows() == [('emis_source', False)], rows()  # decisions 95, 100: the Emissive source
        s.bake_ao = s.bake_rough = True
        assert rows() == [('vc_ao', False), ('rough_source', False), ('emis_source', False)], rows()  # decision 99
        enum = s.bl_rna.properties['vc_attribute'].enum_items
        assert s.vc_attribute == 'SECOND' and enum['SECOND'].name == 'Second Color Attribute' and \
            enum['ACTIVE'].name == 'Active Attribute'
        s.vc_rough = True
        assert s.rough_source == 'VERTEX_COLOR'  # decision 99: a ticked vertex colour source carries over
        assert rows() == [('vc_ao', False), ('rough_source', False), ('vc_rough_mode', True),
                          ('emis_source', False), ('vc_attribute', True)], rows()
        s.bake_albedo = s.bake_metal = True
        got = rows()
        assert got == [('vc_ao', False), ('albedo_source', False), ('rough_source', False), ('vc_rough_mode', True),
                       ('metal_source', False), ('emis_source', False), ('vc_attribute', True)], got
        seen['all ticked'] = [n for n, _e in got]
        s.bake_rough = False  # its source stays ticked but its row goes with its Bake tick, and Read with it
        assert rows() == [('vc_ao', False), ('albedo_source', False), ('metal_source', False),
                          ('emis_source', False)], rows()
        s.vc_emis = True
        assert s.emis_source == 'VERTEX_COLOR'  # decision 100: carried over
        assert ('vc_emis_mode', True) in rows() and ('vc_attribute', True) in rows(), rows()
        assert store.settings_dict(bpy.context.scene)['vertex_color'] == {'rough': 'MULTIPLY', 'emis': 'MULTIPLY'}
        s.vc_emis = False
        assert store.settings_dict(bpy.context.scene)['vertex_color'] == {'rough': 'MULTIPLY'}
        s.vc_ao, s.vc_ao_mode = True, 'OVERWRITE'
        assert store.settings_dict(bpy.context.scene)['vertex_color'] == {'ao': 'OVERWRITE', 'rough': 'MULTIPLY'}
        assert ('vc_attribute', True) in rows()  # the AO's source ticked
        s.vc_attribute = 'ACTIVE'
        assert store.settings_dict(bpy.context.scene)['vc_attribute'] == 'ACTIVE'
    finally:
        for p_, v in keep.items():
            setattr(s, p_, v)
        for g in vc:
            setattr(s, f'vc_{g}', False)
            setattr(s, f'vc_{g}_mode', 'MULTIPLY')
        s.vc_attribute = 'SECOND'
    print(f"PASS: test_ao_vertex_color_rows (rows {seen['all ticked']}; the mode expanded only with its source "
          f"ticked, Read once while a drawn source is ticked; the Emissive row while Bake Emissive is ticked; the "
          f"job's settings carry the ticked sources and Read)")


def test_ao_custom_value_rows():
    """AO bake decision 99: Roughness and Metal take Material, Vertex Color or Custom as one choice (kept in vc_<g> and
    cv_<g>); Custom draws its Overwrite / Multiply (Overwrite by default) and the active object's own value, with a
    line when the selected meshes' values differ; the job's settings carry the Custom sources apart from the vertex
    colour ones, and each job item the values of the object its channels come from."""
    from fss_blender_tools import ao_bake_store as store
    s = bpy.context.scene.fss_ao_bake
    keep = {p_: getattr(s, p_) for p_ in ('bake_ao', 'bake_albedo', 'bake_rough', 'bake_metal', 'bake_emis')}
    objs = []
    for i, v in enumerate((0.25, 0.25)):
        me = bpy.data.meshes.new(f'CV_TEST_MESH{i}')
        me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
        o = bpy.data.objects.new(f'CV_TEST{i}', me)
        bpy.context.scene.collection.objects.link(o)
        objs.append(o)
    a, b = objs
    a.fss_ao_bake.rough_value = b.fss_ao_bake.rough_value = 0.25

    def draw():
        calls = []
        bpy.types.FSS_PT_ao_run.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        props = [(args[1], bool(kw.get('expand'))) for name, args, kw in calls if name == 'prop'
                 and (args[1].startswith(('vc_', 'cv_')) or args[1].endswith(('_source', '_value', '_alpha')))]
        labels = [kw.get('text', '') for name, _a, kw in calls if name == 'label']
        return props, labels
    found = {}
    try:
        for p_ in keep:
            setattr(s, p_, False)
        o_rna = a.fss_ao_bake.bl_rna.properties
        assert (a.fss_ao_bake.rough_value, b.fss_ao_bake.metal_value) == (0.25, 0.0)
        assert o_rna['rough_value'].default == 1.0 and o_rna['metal_value'].default == 0.0
        assert s.rough_source == 'MATERIAL' and s.metal_source == 'MATERIAL'
        assert s.cv_rough_mode == 'OVERWRITE' and s.cv_metal_mode == 'OVERWRITE'
        enum = [e.name for e in s.bl_rna.properties['rough_source'].enum_items]
        assert enum == ['Material', 'Vertex Color Green', 'Custom'], enum
        assert [e.name for e in s.bl_rna.properties['metal_source'].enum_items] == ['Material', 'Vertex Color Blue',
                                                                                     'Custom']
        s.bake_rough = s.bake_metal = True
        s.rough_source = 'CUSTOM'
        assert s.cv_rough and not s.vc_rough
        bpy.context.view_layer.objects.active = a
        for o in bpy.context.view_layer.objects:
            o.select_set(o in objs)
        props, labels = draw()
        assert props == [('rough_source', False), ('cv_rough_mode', True), ('metal_source', False),
                         ('rough_value', False)], props
        assert 'Custom values of CV_TEST0' in labels and not any('differ' in t for t in labels), labels
        found['Custom'] = [n for n, _e in props]
        b.fss_ao_bake.rough_value = 0.5
        props, labels = draw()
        assert any(t.startswith('Roughness: the selected objects') for t in labels), labels
        found['differ'] = [t for t in labels if 'differ' in t]
        s.metal_source = 'VERTEX_COLOR'
        sd = store.settings_dict(bpy.context.scene)
        assert sd['custom_value'] == {'rough': 'OVERWRITE'} and sd['vertex_color'] == {'metal': 'MULTIPLY'}, sd
        s.metal_source, s.cv_metal_mode = 'CUSTOM', 'MULTIPLY'
        props, _l = draw()
        assert ('vc_attribute', True) not in props and ('metal_value', False) in props, props
        sd = store.settings_dict(bpy.context.scene)
        assert sd['custom_value'] == {'rough': 'OVERWRITE', 'metal': 'MULTIPLY'} and sd['vertex_color'] == {}, sd
        s.vc_rough, s.cv_rough = True, True  # both stored: Custom wins, the vertex colour source not sent
        assert s.rough_source == 'CUSTOM' and 'rough' not in store.vertex_color_sources(s)
        s.rough_source = 'MATERIAL'
        assert not s.vc_rough and not s.cv_rough
        assert store.custom_values(b) == {'albedo': [1.0, 1.0, 1.0, 1.0], 'rough': 0.5, 'metal': 0.0,
                                          'emis': [0.0, 0.0, 0.0]}, store.custom_values(b)
        # decision 100: Albedo and Emissive, a colour each (white and black by default), in the same rows
        o_rna = a.fss_ao_bake.bl_rna.properties
        assert tuple(o_rna['albedo_value'].default_array) == (1.0, 1.0, 1.0) and \
            tuple(o_rna['emis_value'].default_array) == (0.0, 0.0, 0.0) and o_rna['albedo_value'].subtype == 'COLOR'
        assert s.cv_albedo_mode == 'OVERWRITE' and s.cv_emis_mode == 'OVERWRITE'
        assert [e.name for e in s.bl_rna.properties['albedo_source'].enum_items] == ['Material', 'Vertex Color',
                                                                                      'Custom']
        s.bake_rough = s.bake_metal = False
        s.bake_albedo = s.bake_emis = True
        s.albedo_source = s.emis_source = 'CUSTOM'
        assert s.cv_albedo and s.cv_emis and not s.vc_albedo and not s.vc_emis
        bpy.context.view_layer.objects.active = a
        props, labels = draw()
        assert props == [('albedo_source', False), ('cv_albedo_mode', True), ('emis_source', False),
                         ('cv_emis_mode', True), ('albedo_value', False), ('albedo_alpha', False),
                         ('emis_value', False)], props
        assert not any('differ' in t for t in labels), labels
        b.fss_ao_bake.albedo_value = (0.5, 0.2, 0.1)
        _p, labels = draw()
        assert any(t.startswith('Albedo: the selected objects') for t in labels), labels
        found['colours'] = [n for n, _e in props]
        sd = store.settings_dict(bpy.context.scene)
        assert sd['custom_value'] == {'albedo': 'OVERWRITE', 'metal': 'MULTIPLY', 'emis': 'OVERWRITE'}, sd
        assert store.custom_values(b)['albedo'] == [0.5, 0.2, 0.1, 1.0]  # decision 111: the alpha last
        bpy.context.view_layer.objects.active = None
        _p, labels = draw()
        assert 'Custom: make a mesh active to set its value' in labels, labels
    finally:
        for p_, v in keep.items():
            setattr(s, p_, v)
        s.rough_source = s.metal_source = s.albedo_source = s.emis_source = 'MATERIAL'
        s.cv_rough_mode = s.cv_metal_mode = s.cv_albedo_mode = s.cv_emis_mode = 'OVERWRITE'
        for o in objs:
            me = o.data
            bpy.data.objects.remove(o)
            bpy.data.meshes.remove(me)
    print(f"PASS: test_ao_custom_value_rows (rows {found['Custom']}, with colours {found['colours']}; "
          f"{found['differ']}; Custom Overwrite by default, "
          f"the vertex colour carried over, one choice; the job's settings and values)")


def test_ao_fetch_buttons():
    """AO bake decision 93: Fetch Albedo, Fetch ORM and Fetch Emis drawn in the Run panel as one row, always (no Bake
    ticked too), greyed with the reason before a Refresh and without a master in the selection."""
    from fss_blender_tools import ao_bake, ao_bake_store as store
    s = bpy.context.scene.fss_ao_bake
    props = ('bake_ao', 'curvature') + tuple(f'bake_{g}' for g in store.core.CHANNEL_GROUPS)
    keep = {p_: getattr(s, p_) for p_ in props}

    def draw():
        calls = []
        bpy.types.FSS_PT_ao_run.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        fetch = [(kw.get('text'), kw['_op']) for name, args, kw in calls
                 if name == 'operator' and args[0] == 'fss.ao_fetch_vertex_color']
        labels = [kw.get('text') for name, _a, kw in calls if name == 'label']
        return [t for t, _o in fetch], [o.what for _t, o in fetch], labels
    saved = dict(store._state)
    seen = {}
    try:
        for p_ in keep:
            setattr(s, p_, False)
        store._state['refreshed'] = None
        ops, whats, labels = draw()
        assert ops == ['Fetch Albedo', 'Fetch ORM', 'Fetch Emis'] and whats == ['ALBEDO', 'ORM', 'EMIS'], (ops, whats)
        assert 'Fetch: press Refresh first' in labels, labels
        seen['before a Refresh'] = 'Fetch: press Refresh first'
        assert ao_bake.fetch_problems(bpy.context) == {w: 'press Refresh first' for w in ('ALBEDO', 'ORM', 'EMIS')}
        me = bpy.data.meshes.new('PANEL_FETCH_MESH')
        me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
        o = bpy.data.objects.new('FETCH_A', me)
        bpy.context.scene.collection.objects.link(o)
        try:
            _select([o], o)
            store._state.update(refreshed=1.0, items={'k': dict(grade='UP_TO_DATE', ch_grades={'rough': 'MESH'},
                                                                 sets=[])}, by_object={'FETCH_A': 'k'})
            fp = ao_bake.fetch_problems(bpy.context)
            assert fp == {'ALBEDO': 'no Albedo master in the selection', 'ORM': '',
                          'EMIS': 'no Emis master in the selection'}, fp
            _ops, _w, labels = draw()
            line = [t for t in labels if t and t.startswith('Fetch: ')]
            assert line == ['Fetch: no Albedo master in the selection; no Emis master in the selection'], labels
            seen['ORM only'] = line[0]
        finally:
            bpy.data.objects.remove(o)
            bpy.data.meshes.remove(me)
    finally:
        for p_, v in keep.items():
            setattr(s, p_, v)
        store._state.clear()
        store._state.update(saved)
    print(f"PASS: test_ao_fetch_buttons (three buttons {ops}, drawn with no Bake ticked; {seen['before a Refresh']}; "
          f"an AO master alone: '{seen['ORM only']}')")


def test_ao_preview_rows():
    """Light-occlusion journal decision 15: the Run panel's Preview box after Run: Preview Selected and Preview Off in
    one row, the layer and the resolution in the next, Update; while the preview is on, the layer, the size and the
    sets listed. The layer drop-down offers only the layers whose masters exist (the last Refresh). Drawing writes
    nothing (the preview's state, the file's datablock counts and is_dirty unchanged)."""
    from fss_blender_tools import ao_bake_preview as preview, ao_bake_store as store
    s = bpy.context.scene.fss_ao_bake

    def draw():
        calls = []
        bpy.types.FSS_PT_ao_run.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        start = next(i for i, (n, a, _k) in enumerate(calls) if n == 'operator' and a[0] == 'fss.ao_run')
        after = calls[start + 1:]
        ops = [a[0] for n, a, _k in after if n == 'operator' and a[0].startswith('fss.ao_preview')]
        props = [a[1] for n, a, _k in after if n == 'prop' and a[0] == s]
        labels = [kw.get('text') for n, _a, kw in after if n == 'label']
        return ops, props, labels

    saved, saved_pv = dict(store._state), dict(preview._state)
    counts = {a: len(getattr(bpy.data, a)) for a in ('materials', 'images', 'node_groups', 'objects')}
    dirty = bpy.data.is_dirty
    seen = {}
    try:
        store._state.update(refreshed=None, items={})
        assert preview.available_layers() == [] and [i[0] for i in preview.layer_items(s, bpy.context)] == ['NONE']
        ops, props, labels = draw()
        assert ops == ['fss.ao_preview', 'fss.ao_preview_all', 'fss.ao_preview_off'], ops  # no Update; decision 56
        assert props[:2] == ['preview_layer', 'preview_resolution'], props
        assert not any(t and t.startswith('AO, ') for t in labels), labels
        seen['off'] = ops + props[:2]
        store._state.update(refreshed=1.0, items={
            'a': dict(grade='UP_TO_DATE', cm_grade='MISSING', ch_grades={'albedo': 'MESH', 'rough': 'MISSING'}),
            'b': dict(grade='MISSING', cm_grade='NEEDS_AO', ch_grades={'emis': 'UP_TO_DATE'})})
        offered = [i[0] for i in preview.layer_items(s, bpy.context)]
        assert offered == ['AO', 'ALBEDO', 'EMIS'], offered
        seen['offered'] = offered
        preview._state.update(on=True, layer='AO', size=1024, sets={'SET_X': {}, 'SET_Y': {}},
                              notes=['SET_X: 12 px of faces without a AO master (magenta)'], suspended='',
                              need=None)  # decision 56: Preview All
        before = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                  for k, v in preview._state.items()}
        ops, props, labels = draw()
        assert ops == ['fss.ao_preview', 'fss.ao_preview_all', 'fss.ao_preview_off'], ops  # no Update; decision 56
        assert 'AO, 1024 px, all objects: SET_X, SET_Y' in labels, labels
        assert 'SET_X: 12 px of faces without a AO master (magenta)' in labels, labels
        assert {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                for k, v in preview._state.items()} == before, 'drawing changed the preview state'
        seen['on'] = 'AO, 1024 px, all objects: SET_X, SET_Y'
        # Sessions 37 and 40: a copy running (in steps): its progress and Cancel in place of the two buttons
        preview._job.update(gen=object(), done=0.4, what='SET_X: master 3 of 9')
        ops, props, labels = draw()
        assert ops == ['fss.ao_preview_cancel'] and 'Preview is updating ...' in labels, (ops, labels)
        assert 'SET_X: master 3 of 9' in labels, labels
        assert props[:2] == ['preview_layer', 'preview_resolution'], props
        seen['updating'] = 'Preview is updating ...'
    finally:
        store._state.clear()
        store._state.update(saved)
        preview._state.clear()
        preview._state.update(saved_pv)
        preview._job.update(gen=None, done=0.0, what='')
    assert {a: len(getattr(bpy.data, a)) for a in counts} == counts and bpy.data.is_dirty == dirty
    print(f"PASS: test_ao_preview_rows (after Run: {seen['off']}; layers offered from the masters {seen['offered']}; "
          f"while on: '{seen['on']}' and the notes; while a copy runs: '{seen['updating']}', its progress and Cancel in "
          f"place of the two buttons; drawing wrote nothing)")


def test_ao_lo_gi_rows():
    """Light-occlusion journal decision 16: the Run grid's LO and GI rows after the channels' (Bake Selected with the
    count; no Apply tick, a greyed line saying so); the LO and GI settings under the grid only while LO or GI is ticked
    (Bounce Surfaces and LO Density expanded, Grey, Bounces, LO Samples; the Cycles note with another Baker); the
    Object box's LO and GI grades once baked; the defaults of P17 and decision 16. Drawing writes nothing."""
    from fss_blender_tools import ao_bake, ao_bake_store as store
    s = bpy.context.scene.fss_ao_bake
    assert (s.bake_lo, s.bake_gi, s.lo_bounce, round(s.lo_grey, 4), s.lo_bounces, s.lo_samples, s.lo_density) == (
        False, False, 'SURFACE', 0.21, 8, 1024, '4')
    # light-occlusion journal decision 26: Bounces up to Cycles' limit, Grey up to 0.999
    assert s.bl_rna.properties['lo_bounces'].soft_min == 1 and s.bl_rna.properties['lo_bounces'].hard_max == 1024
    assert abs(s.bl_rna.properties['lo_grey'].hard_max - 0.999) < 1e-6
    items = s.bl_rna.properties['lo_density'].enum_items  # decision 27: 1/1 first, the saved values kept
    assert [(i.identifier, i.value) for i in items] == [('1', 3), ('2', 0), ('4', 1), ('8', 2)], list(items)
    cp = s.bl_rna.properties['preview_lo_contrast']  # decisions 31 and 32: dragged 0.1 to 10, no cap above
    assert cp.hard_min == 0.0 and abs(cp.soft_min - 0.1) < 1e-6 and abs(cp.soft_max - 10.0) < 1e-6, cp
    assert cp.hard_max > 1e6, cp.hard_max
    s.preview_lo_contrast = 25.0
    assert abs(s.preview_lo_contrast - 25.0) < 1e-6
    s.preview_lo_contrast = 1.0
    lo_props = ['lo_bounce', 'lo_grey', 'lo_bounces', 'lo_samples', 'lo_density']

    def draw():
        calls = []
        bpy.types.FSS_PT_ao_run.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        props = [(a[1], kw) for n, a, kw in calls if n == 'prop' and a[0] == s]
        labels = [kw.get('text') for n, _a, kw in calls if n == 'label']
        return calls, props, labels
    keep = (s.baker,)
    saved = dict(store._state)
    counts = {a: len(getattr(bpy.data, a)) for a in ('materials', 'images', 'objects', 'meshes')}
    seen = {}
    try:
        n = len(bpy.context.selected_objects)
        s.baker = 'CYCLES'
        _calls, props, labels = draw()
        names = [p_ for p_, _kw in props]
        i = names.index('bake_emis')
        assert names[i + 1:i + 4] == ['apply_emis', 'bake_lo', 'bake_gi'], names[i:i + 4]
        assert dict(props)['bake_lo']['text'] == f'LO Bake Selected ({n})', dict(props)['bake_lo']
        assert dict(props)['bake_gi']['text'] == f'GI Bake Selected ({n})'
        # light-occlusion journal decision 39: the LO applied through Apply AO's Occlusion; GI not applied
        assert "LO: with Apply AO's Occlusion" in labels and 'Apply GI: not yet (Preview only)' in labels, labels
        assert not any(p_.startswith('apply_lo') or p_.startswith('apply_gi') for p_ in names)
        assert not set(lo_props) & set(names), names
        assert 'apply_occlusion' not in names, names  # no selected object with an LO master
        seen['rows'] = [dict(props)['bake_lo']['text'], "LO: with Apply AO's Occlusion"]
        for tick in ('bake_lo', 'bake_gi'):
            setattr(s, tick, True)
            _calls, props, labels = draw()
            names = [p_ for p_, _kw in props]
            assert [p_ for p_ in names if p_ in lo_props] == lo_props, names
            kw = dict(props)
            assert kw['lo_bounce'].get('expand') and kw['lo_density'].get('expand'), kw
            assert 'LO and GI bake with Cycles' not in labels
            # decision 36: Loss Scale in Surface Colour, before the Fallback Grey
            assert names.index('lo_loss_scale') == names.index('lo_grey') - 1, names
            setattr(s, tick, False)
        s.bake_lo, s.lo_bounce = True, 'GREY'  # decisions 28 and 30: Lost per Bounce for the grey, its meaning below
        _calls, props, labels = draw()
        names = [p_ for p_, _kw in props]
        assert 'lo_loss' in names and 'lo_grey' not in names and 'lo_loss_scale' not in names, names
        lp = s.bl_rna.properties['lo_loss']
        assert abs(lp.hard_min - 0.1) < 1e-6 and abs(lp.hard_max - 100.0) < 1e-6, (lp.hard_min, lp.hard_max)
        for loss, grey in ((10.0, 0.9), (1.0, 0.99), (0.1, 0.999), (100.0, 0.0), (50.0, 0.5)):
            s.lo_loss = loss
            assert abs(s.lo_grey - grey) < 1e-6 and abs(s.lo_loss - loss) < 1e-4, (loss, s.lo_grey, s.lo_loss)
        s.lo_loss, s.lo_bounces = 1.0, 32
        _calls, _props, labels = draw()
        assert 'Grey 0.990: halves every 69 bounces; 72% cut off at 32' in labels, labels
        s.lo_bounce, s.lo_grey, s.lo_bounces = 'SURFACE', 0.21, 8
        s.bake_lo, s.baker = True, 'AUTO'
        _calls, _props, labels = draw()
        assert 'LO and GI bake with Cycles' in labels, labels
        s.bake_lo, s.baker = False, 'CYCLES'
        seen['settings'] = lo_props
        assert store.settings_dict(bpy.context.scene)['lo'] == dict(bounce='SURFACE', grey=0.21, bounces=8,
                                                                    samples=1024, density=4)
        ls = s.bl_rna.properties['lo_loss_scale']  # decision 36: 100 % adds nothing, so older masters stay current
        assert abs(s.lo_loss_scale - 100.0) < 1e-6 and ls.hard_min == 0.0 and abs(ls.soft_max - 200.0) < 1e-6, ls
        s.lo_loss_scale = 50.0
        assert store.settings_dict(bpy.context.scene)['lo'].get('loss_scale') == 0.5
        s.lo_bounce = 'GREY'
        assert 'loss_scale' not in store.settings_dict(bpy.context.scene)['lo']
        s.lo_bounce, s.lo_loss_scale = 'SURFACE', 100.0
        # the Object box: the grades of the LO and GI once baked
        me = bpy.data.meshes.new('PANEL_LO_MESH')
        me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
        obj = bpy.data.objects.new('PANEL_LO', me)
        bpy.context.scene.collection.objects.link(obj)
        try:
            _select([obj], obj)

            def box_lines():
                calls = []
                ao_bake._draw_object(_Layout(calls), bpy.context)
                return [kw.get('text') for n_, _a, kw in calls if n_ == 'label' and (kw.get('text') or '').split(':')[0]
                        in ('LO', 'GI')]
            store._state.update(items={'k': dict(users=['PANEL_LO'], lo_grades={'lo': 'MISSING', 'gi': 'MISSING'})},
                                by_object={'PANEL_LO': 'k'})
            assert box_lines() == [], box_lines()
            store._state['items']['k']['lo_grades'] = {'lo': 'UP_TO_DATE', 'gi': 'SETTINGS'}
            got = box_lines()
            assert got == ['LO: up to date', 'GI: settings changed'], got
            seen['box'] = got
            # light-occlusion journal decision 39: Apply AO's Occlusion under Apply AO, offered with an LO master
            # selected, the Preview's M and B under a combination; its items numbered (saved files keep the choice)
            items = s.bl_rna.properties['apply_occlusion'].enum_items
            assert [(i.identifier, i.value) for i in items] == [('AO', 0), ('AO_LO_MIX', 1), ('AO_BASE_LOM', 2)]
            assert s.apply_occlusion == 'AO'
            m_b = ['preview_lo_level', 'preview_lo_contrast', 'preview_lo_pivot', 'preview_lo_base']
            keep_occ = (s.apply_ao, s.apply_occlusion)
            try:
                s.apply_ao = True
                names = [p_ for p_, _kw in draw()[1]]
                i = names.index('apply_ao')
                assert names[i + 1:i + 3] == ['apply_occlusion', 'curvature'], names  # M and B not drawn there
                for formula in ('AO_LO_MIX', 'AO_BASE_LOM'):
                    s.apply_occlusion = formula
                    names = [p_ for p_, _kw in draw()[1]]
                    assert names[i + 1:i + 7] == ['apply_occlusion'] + m_b + ['curvature'], names
                s.apply_ao = False
                names = [p_ for p_, _kw in draw()[1]]
                assert 'apply_occlusion' not in names and names[names.index('apply_ao') + 1] == 'curvature', names
                s.apply_ao = True
                store._state['items']['k']['lo_grades'] = {'lo': 'MISSING', 'gi': 'MISSING'}
                names = [p_ for p_, _kw in draw()[1]]
                assert 'apply_occlusion' not in names, names
            finally:
                s.apply_ao, s.apply_occlusion = keep_occ
            seen['occlusion'] = 'offered under Apply AO with an LO master selected, M and B under a combination'
        finally:
            bpy.data.objects.remove(obj)
            bpy.data.meshes.remove(me)
    finally:
        (s.baker,) = keep
        s.bake_lo = s.bake_gi = False
        store._state.clear()
        store._state.update(saved)
    assert {a: len(getattr(bpy.data, a)) for a in counts} == counts
    print(f"PASS: test_ao_lo_gi_rows (rows {seen['rows']}; settings {seen['settings']} while LO or GI is ticked, the "
          f"Cycles note with Baker Auto; the Object box {seen['box']}; Occlusion {seen['occlusion']}; no datablock "
          f"added)")


def test_ao_texture_target_sections():
    """AO bake decisions 96 and 97: Texture Target draws an Albedo and an Emissive section, after AO and before
    Curvature Map, each only while its Apply tick is on: Target expanded; Separate File (the default) with Output
    Folder, File and Resolution; in place the slot's texture named (and the 8-bit note); Padding. The problem line
    names a missing slot texture of a ticked channel."""
    from fss_blender_tools import ao_bake, ao_bake_apply as apply_mod
    s = bpy.context.scene.fss_ao_bake
    keep = {p_: getattr(s, p_) for p_ in ('apply_ao', 'apply_cm', 'apply_albedo', 'apply_rough', 'apply_metal',
                                          'apply_emis')}
    added = [p_ for p_ in (apply_mod.P_BASE, apply_mod.P_EMIS) if not hasattr(bpy.types.Material, p_)]
    for p_ in added:  # the exporter's slots, when it is not enabled here
        setattr(bpy.types.Material, p_, bpy.props.PointerProperty(type=bpy.types.Image))
    mat = bpy.data.materials.new('PANEL_TT_MAT')
    st = SimpleNamespace(refreshed=True, sets=[SimpleNamespace(material=mat.name)], active_set=0)
    image = bpy.data.images.new('PANEL_TT_BASE', 8, 8)  # 8-bit RGBA

    def draw():
        calls = []
        ao_bake._draw_target(_Layout(calls), bpy.context, s, st)
        props = [args[1] for name, args, kw in calls if name == 'prop']
        labels = [kw.get('text') for name, _a, kw in calls if name == 'label']
        expanded = [args[1] for name, args, kw in calls if name == 'prop' and kw.get('expand')]
        return props, labels, expanded
    seen = {}
    try:
        _select([], None)
        a = mat.fss_ao_apply
        assert (a.albedo_target, a.emis_target) == ('FILE', 'FILE'), (a.albedo_target, a.emis_target)
        enum = a.bl_rna.properties['albedo_target'].enum_items
        assert enum['SLOT'].name == 'Base Color Texture' and enum['FILE'].name == 'Separate File'
        assert a.bl_rna.properties['emis_target'].enum_items['SLOT'].name == 'Emissive Texture'
        tip = a.bl_rna.properties['target'].description
        assert 'AO' in tip and 'roughness' in tip and 'metal' in tip, tip
        for p_ in keep:
            setattr(s, p_, False)
        props, labels, _e = draw()
        assert 'Albedo' not in labels and 'Emissive' not in labels and 'Curvature Map' in labels, labels
        assert not [p_ for p_ in props if p_.startswith(('albedo_', 'emis_'))], props
        s.apply_albedo = True
        props, labels, expanded = draw()
        assert labels.index('AO') < labels.index('Albedo') < labels.index('Curvature Map'), labels
        assert 'Emissive' not in labels, labels
        rows = [p_ for p_ in props if p_.startswith('albedo_')]
        # decision 115: Target, folder and file outside; Alpha, resolution and padding under Advanced (closed)
        assert rows == ['albedo_target', 'albedo_output_folder', 'albedo_file_name', 'albedo_alpha',
                        'albedo_resolution', 'albedo_padding'], rows
        calls = []
        ao_bake._draw_target(_Layout(calls), bpy.context, s, st)
        cut = next(i for i, (name, args, _kw) in enumerate(calls) if name == 'panel'
                   and args[0] == 'fss_ao_target_advanced')
        outside = [args[1] for name, args, _kw in calls[:cut] if name == 'prop']
        assert [p_ for p_ in outside if p_.startswith('albedo_')] == ['albedo_target', 'albedo_output_folder',
                                                                     'albedo_file_name'], outside
        assert not {'padding', 'soften_edges', 'ao_strength', 'edge_filter', 'curv_padding'} & set(outside), outside
        assert 'albedo_target' in expanded, expanded
        seen['Separate File'] = rows
        s.apply_emis = True
        props, labels, _e = draw()
        assert labels.index('Albedo') < labels.index('Emissive') < labels.index('Curvature Map'), labels
        assert [p_ for p_ in props if p_.startswith('emis_')] == ['emis_target', 'emis_output_folder',
                                                                 'emis_file_name', 'emis_resolution', 'emis_padding']
        a.albedo_target = 'SLOT'
        props, labels, _e = draw()
        assert [p_ for p_ in props if p_.startswith('albedo_')] == ['albedo_target', 'albedo_alpha',
                                                                    'albedo_padding'], props
        assert 'No texture in the base colour slot' in labels, labels
        setattr(mat, apply_mod.P_BASE, image)
        props, labels, _e = draw()
        assert 'Base colour texture: PANEL_TT_BASE' in labels and '8-bit file: written as 16-bit' in labels, labels
        assert 'No texture in the base colour slot' not in labels, labels
        seen['in place'] = ['albedo_target', 'albedo_alpha', 'albedo_padding', 'Base colour texture: PANEL_TT_BASE',
                            '8-bit file: written as 16-bit']
        a.emis_target = 'SLOT'
        _p, labels, _e = draw()
        assert 'No texture in the emissive slot' in labels, labels
        seen['problem'] = 'No texture in the emissive slot'
        s.apply_albedo = s.apply_emis = False
        _p, labels, _e = draw()
        assert 'Albedo' not in labels and 'Emissive' not in labels, labels
        assert 'No texture in the emissive slot' not in labels, labels
    finally:
        for p_, v in keep.items():
            setattr(s, p_, v)
        bpy.data.materials.remove(mat)
        bpy.data.images.remove(image)
        for p_ in added:
            delattr(bpy.types.Material, p_)
    print(f"PASS: test_ao_texture_target_sections (none while their Apply ticks are off; Separate File rows "
          f"{seen['Separate File']}; in place {seen['in place']}; Emissive after Albedo, both before Curvature Map; "
          f"'{seen['problem']}' with Apply Emissive ticked, none unticked)")


def test_create_clickspot():
    import bmesh
    from mathutils import Matrix, Vector

    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    parts = bpy.data.collections.new("PARTS")
    spots = bpy.data.collections.new("CLICKSPOTS")
    scene.collection.children.link(parts)
    scene.collection.children.link(spots)
    material = bpy.data.materials.new("CLICKSPOT_MAT")

    def box_mesh(name, size):
        mesh = bpy.data.meshes.new(name)
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Diagonal((*size, 1.0)))
        bm.to_mesh(mesh)
        bm.free()
        return mesh

    def new(name, data=None, parent=None, location=(0.0, 0.0, 0.0), rotation=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0)):
        obj = bpy.data.objects.new(name, data)
        parts.objects.link(obj)
        obj.parent = parent
        obj.location, obj.rotation_euler, obj.scale = location, rotation, scale
        return obj

    def select(*objects, active=None):
        bpy.context.view_layer.update()
        for obj in bpy.context.view_layer.objects:
            obj.select_set(obj in objects)
        bpy.context.view_layer.objects.active = active

    def world_verts(obj):
        return [obj.matrix_world @ v.co for v in obj.data.vertices]

    def check_box(spot, sources, exact=None):
        """Every source vertex inside the box; the faces wound outward; optionally the box equal to a given one."""
        bpy.context.view_layer.update()
        corners = world_verts(spot)
        center = sum(corners, Vector()) / 8
        # The origin at the box centre; a parent with non-uniform scale and rotation may leave the object a scale
        assert (spot.matrix_world.translation - center).length < 1e-5
        # Corner i has x, y, z at bit 0, 1, 2: the edges from corner 0 are the box axes, at right angles in world space
        edges = [corners[1] - corners[0], corners[2] - corners[0], corners[4] - corners[0]]
        for i, j in ((0, 1), (1, 2), (0, 2)):
            assert abs(edges[i].normalized().dot(edges[j].normalized())) < 1e-4, "a box, not a parallelepiped"
        assert edges[0].cross(edges[1]).dot(edges[2]) > 0, "right-handed"
        to_box = Matrix([e.normalized() for e in edges])
        half = Vector([e.length / 2 for e in edges])
        for c in corners:
            p = to_box @ (c - center)
            assert all(abs(abs(p[k]) - half[k]) < 1e-5 for k in range(3)), (p, half)
        for obj in sources:
            for v in world_verts(obj):
                p = to_box @ (v - center)
                assert all(abs(p[k]) <= half[k] + 1e-5 for k in range(3)), (obj.name, p, half)
        for poly in spot.data.polygons:
            face = spot.matrix_world @ poly.center
            normal = spot.matrix_world.to_3x3() @ poly.normal
            assert normal.dot(face - center) > 0, "faces wound outward"
        if exact is not None:
            assert sorted(round(2 * h, 4) for h in half) == sorted(round(e, 4) for e in exact), (half, exact)

    root = new("ROOT", location=(1.0, 0.0, 0.0), rotation=(0.0, 0.0, 0.5), scale=(2.0, 1.0, 0.5))
    panel = new("@MERGE_PANEL", box_mesh("PANEL", (0.2, 0.1, 0.05)), root, (0.3, 0.2, 0.1), (0.4, 0.2, 0.9))
    knob = new("KNOB", box_mesh("KNOB", (0.05, 0.05, 0.05)), root, (0.6, 0.1, 0.1), (0.0, 0.3, 0.0))
    other = new("OTHER", box_mesh("OTHER", (0.1, 0.1, 0.1)))
    bpy.context.view_layer.update()

    # Off until a material and a collection are chosen
    select(panel, active=panel)
    assert not bpy.ops.fss.create_clickspot.poll()
    scene.fss_clickspot_material = material
    assert not bpy.ops.fss.create_clickspot.poll()
    scene.fss_clickspot_collection = spots
    assert bpy.ops.fss.create_clickspot.poll()

    # One object under a rotated, non-uniformly scaled parent: a child box on its own OBB, the world size of the mesh
    world_size = [(panel.matrix_world.to_3x3() @ Vector(axis)).length * s
                  for axis, s in (((1, 0, 0), 0.2), ((0, 1, 0), 0.1), ((0, 0, 1), 0.05))]
    assert bpy.ops.fss.create_clickspot() == {'FINISHED'}
    spot = bpy.data.objects["PANEL_CLICKSPOT"]
    assert spot.parent is panel and spot.parent_type == 'OBJECT'
    assert [c.name for c in spot.users_collection] == ["CLICKSPOTS"]
    assert [m.name for m in spot.data.materials] == ["CLICKSPOT_MAT"]
    assert bpy.context.view_layer.objects.active is spot and list(bpy.context.selected_objects) == [spot]
    assert len(spot.data.vertices) == 8 and len(spot.data.polygons) == 6
    # The parent's non-uniform scale shears the panel; the box still holds it and its faces point outward
    check_box(spot, [panel])

    # Siblings: one box around both, under their parent; the active object names it
    select(panel, knob, active=knob)
    assert bpy.ops.fss.create_clickspot.poll()
    assert bpy.ops.fss.create_clickspot() == {'FINISHED'}
    common = bpy.data.objects["KNOB_CLICKSPOT"]
    assert common.parent is root
    check_box(common, [panel, knob])

    # The box follows the object's origin axes, not the tightest box: a mesh turned 30 degrees inside a rotated object
    turned = bpy.data.meshes.new("TURNED")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Rotation(math.radians(30), 4, 'Z') @ Matrix.Diagonal((0.4, 0.1, 0.1, 1.0)))
    bm.to_mesh(turned)
    bm.free()
    tilted = new("TILTED", turned, location=(2.0, 0.0, 0.0), rotation=(0.2, 0.0, 0.7))
    select(tilted, active=tilted)
    assert bpy.ops.fss.create_clickspot() == {'FINISHED'}
    spot = bpy.data.objects["TILTED_CLICKSPOT"]
    assert spot.parent is tilted
    bpy.context.view_layer.update()
    rel = tilted.matrix_world.inverted() @ spot.matrix_world
    assert all(abs(rel[i][j] - (1.0 if i == j else 0.0)) < 1e-5 for i in range(3) for j in range(3)), rel
    size_x = 0.4 * math.cos(math.radians(30)) + 0.1 * math.sin(math.radians(30))
    size_y = 0.4 * math.sin(math.radians(30)) + 0.1 * math.cos(math.radians(30))
    check_box(spot, [tilted], exact=(size_x, size_y, 0.1))
    select(other, active=other)
    assert bpy.ops.fss.create_clickspot() == {'FINISHED'}
    check_box(bpy.data.objects["OTHER_CLICKSPOT"], [other], exact=(0.1, 0.1, 0.1))

    # Not siblings: off, with the note
    select(panel, other, active=panel)
    assert not bpy.ops.fss.create_clickspot.poll()
    calls = []
    bpy.types.FSS_PT_tools.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
    assert any('different parents' in kwargs.get('text', '') for name, _a, kwargs in calls if name == 'label')

    # The choices are kept in the file
    path = Path(REPO_ROOT) / "tests" / "_work" / "clickspot_choices.blend"
    path.parent.mkdir(exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    bpy.ops.wm.read_homefile(use_empty=True)
    assert bpy.context.scene.fss_clickspot_material is None
    bpy.ops.wm.open_mainfile(filepath=str(path))
    assert bpy.context.scene.fss_clickspot_material.name == "CLICKSPOT_MAT"
    assert bpy.context.scene.fss_clickspot_collection.name == "CLICKSPOTS"
    path.unlink()
    print(f"PASS: test_create_clickspot (child box under a sheared parent, siblings' common box under their parent, "
          f"the box on the origin axes, not the tightest one, off without choices or for non-siblings, choices kept in the file; panel world size "
          f"{[round(s, 3) for s in world_size]})")


def test_create_clickspot_edit_mode():
    import bmesh
    from mathutils import Matrix, Vector

    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    spots = bpy.data.collections.new("CLICKSPOTS")
    scene.collection.children.link(spots)
    scene.fss_clickspot_material = bpy.data.materials.new("CLICKSPOT_MAT")
    scene.fss_clickspot_collection = spots
    # A merged mesh of two parts: a cube at the origin and a cube moved along X
    mesh = bpy.data.meshes.new("MERGED")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Diagonal((0.2, 0.2, 0.2, 1.0)))
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((1.0, 0.0, 0.0)) @ Matrix.Diagonal((0.1, 0.3, 0.05, 1.0)))
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new("@MERGE_WINDOW_L", mesh)
    scene.collection.objects.link(obj)
    obj.location, obj.rotation_euler = (0.5, -1.0, 2.0), (0.3, 0.1, 1.2)
    bpy.context.view_layer.update()
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')

    def select(pick):
        bme = bmesh.from_edit_mesh(obj.data)
        for elem in (*bme.verts, *bme.edges, *bme.faces):
            elem.select = False
        for v in bme.verts:
            v.select = pick(v.co)
        bme.select_flush(True)
        bmesh.update_edit_mesh(obj.data)

    # One face of the second part: flat, off
    select(lambda co: co.x > 0.5 and co.z > 0)
    assert not bpy.ops.fss.create_clickspot.poll()
    # The whole second part: on; a box on the object's axes around it, a child of the edited object, still editing
    select(lambda co: co.x > 0.5)
    assert bpy.ops.fss.create_clickspot.poll()
    assert bpy.ops.fss.create_clickspot() == {'FINISHED'}
    assert bpy.context.mode == 'EDIT_MESH' and bpy.context.view_layer.objects.active is obj
    spot = bpy.data.objects["WINDOW_L_CLICKSPOT"]
    assert spot.parent is obj and [c.name for c in spot.users_collection] == ["CLICKSPOTS"]
    assert [m.name for m in spot.data.materials] == ["CLICKSPOT_MAT"]
    bpy.context.view_layer.update()
    in_obj = [obj.matrix_world.inverted() @ (spot.matrix_world @ v.co) for v in spot.data.vertices]
    lo = Vector([min(p[k] for p in in_obj) for k in range(3)])
    hi = Vector([max(p[k] for p in in_obj) for k in range(3)])
    assert (lo - Vector((0.95, -0.15, -0.025))).length < 1e-5 and (hi - Vector((1.05, 0.15, 0.025))).length < 1e-5, (lo, hi)
    # Nothing selected: off
    select(lambda co: False)
    assert not bpy.ops.fss.create_clickspot.poll()
    bpy.ops.object.mode_set(mode='OBJECT')
    print("PASS: test_create_clickspot_edit_mode (a flat selection off; a part of a merged mesh: its box on the object's "
          "axes, a child of the edited object, still in Edit Mode; nothing selected off)")


def test_origin_to_bounds_edit_mode():
    import bmesh
    from mathutils import Euler, Matrix, Vector

    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    tilt = Euler((0.3, -0.5, 0.8)).to_matrix().to_4x4()
    mesh = bpy.data.meshes.new("SLAB")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0.2, 0.1, 0.4)) @ tilt @ Matrix.Diagonal((0.4, 0.2, 0.1, 1.0)))
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new("SLAB", mesh)
    scene.collection.objects.link(obj)
    obj.location, obj.rotation_euler = (1.0, 2.0, 0.5), (0.0, 0.0, 0.4)
    bpy.context.view_layer.update()
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    world_before = [obj.matrix_world @ v.co for v in mesh.vertices]
    face_normal_local = tilt.to_3x3() @ Vector((0.0, 0.0, 1.0))

    def select_in_edit(pick):
        """pick(bm) selects the elements; returns their world vertices."""
        bpy.ops.object.mode_set(mode='EDIT')
        bme = bmesh.from_edit_mesh(obj.data)
        bme.verts.ensure_lookup_table()
        bme.edges.ensure_lookup_table()
        for elem in (*bme.verts, *bme.edges, *bme.faces):
            elem.select = False
        pick(bme)
        bme.select_flush_mode()
        bmesh.update_edit_mesh(obj.data)
        return [obj.matrix_world @ v.co for v in bme.verts if v.select]

    def run(target):
        assert bpy.ops.fss.origin_to_bounds.poll()
        assert bpy.ops.fss.origin_to_bounds(target=target) == {'FINISHED'}
        assert bpy.context.mode == 'EDIT_MESH', "back in Edit Mode"
        bpy.ops.object.mode_set(mode='OBJECT')
        world_after = [obj.matrix_world @ v.co for v in obj.data.vertices]
        assert all((a - b).length < 1e-5 for a, b in zip(world_before, world_after)), "the geometry stays"
        return obj.matrix_world.to_3x3().normalized(), obj.matrix_world.translation

    # A face: Z along its world normal, origin at its centre for Bottom (-Z) and Top (+Z) alike
    loop_order = []

    def pick_top(bme):
        face = max(bme.faces, key=lambda f: f.normal.dot(face_normal_local))
        face.select = True
        loop_order.extend(v.index for v in face.verts)
    select_in_edit(pick_top)
    face_pts = [world_before[i] for i in loop_order]
    rot, origin = run('FACE_NZ')
    world_normal = (Matrix.Rotation(0.4, 3, 'Z') @ face_normal_local).normalized()
    assert (rot.col[2] - world_normal).length < 1e-4, (rot.col[2], world_normal)
    assert (origin - sum(face_pts, Vector()) / 4).length < 1e-5
    # The rectangle's sides along the face's edges
    for axis in (rot.col[0], rot.col[1]):
        sides = [(face_pts[i] - face_pts[(i + 1) % 4]).normalized() for i in range(4)]
        assert max(abs(axis.dot(s)) for s in sides) > 1 - 1e-4

    # One vertex: the origin on it, the rotation kept
    rot_before = obj.matrix_world.to_3x3().normalized()
    vert_pts = select_in_edit(lambda bme: setattr(bme.verts[3], 'select', True))
    rot, origin = run('CORNER_PPP')
    assert (origin - vert_pts[0]).length < 1e-5
    assert all((rot.col[k] - rot_before.col[k]).length < 1e-5 for k in range(3))

    # One edge: an axis along it, the origin on the edge
    edge_pts = select_in_edit(lambda bme: setattr(bme.edges[0], 'select', True))
    rot, origin = run('FACE_NZ')
    direction = (edge_pts[1] - edge_pts[0]).normalized()
    assert max(abs(rot.col[k].dot(direction)) for k in range(3)) > 1 - 1e-5
    t = (origin - edge_pts[0]).dot(direction)
    assert ((edge_pts[0] + t * direction) - origin).length < 1e-5 and -1e-5 <= t <= (edge_pts[1] - edge_pts[0]).length + 1e-5

    # Nothing selected: cancelled, still in Edit Mode
    select_in_edit(lambda bme: None)
    try:
        result = bpy.ops.fss.origin_to_bounds(target='FACE_NZ')
    except RuntimeError:
        result = {'CANCELLED'}
    assert result == {'CANCELLED'} and bpy.context.mode == 'EDIT_MESH'
    bpy.ops.object.mode_set(mode='OBJECT')
    print("PASS: test_origin_to_bounds_edit_mode (a face: Z on its normal, origin at its centre, sides along its edges; "
          "a vertex: origin on it, rotation kept; an edge: an axis along it; nothing selected: cancelled; geometry "
          "unchanged, back in Edit Mode)")


def test_light_occluders_list():
    """Light-occlusion journal decision 35: the object box's AO Occluders (renamed) and its Light Occluders section
    (its title Scene + n listed, the list, the eyedropper, Add Selected / Remove / Clear); the operator and the
    eyedropper edit the Light Occluders alone, the AO's Custom list untouched."""
    objs = []
    for name in ('LOC_A', 'LOC_B', 'LOC_C'):
        me = bpy.data.meshes.new(name + '_MESH')
        me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
        o = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(o)
        objs.append(o)
    a, b, c = objs
    try:
        assert type(a.fss_ao_bake).bl_rna.properties['occluders'].name == 'AO Occluders'
        for o in list(bpy.context.selected_objects):
            o.select_set(False)
        a.select_set(True)
        b.select_set(True)
        bpy.context.view_layer.objects.active = a
        assert bpy.ops.fss.ao_bake_custom_occluders(action='ADD', which='LO') == {'FINISHED'}
        s = a.fss_ao_bake
        assert [r.object.name for r in s.lo_custom] == ['LOC_B'] and len(s.custom) == 0, list(s.lo_custom)
        assert bpy.ops.fss.ao_bake_custom_occluders(action='TOGGLE', which='LO', index=0) == {'FINISHED'}
        s.lo_pick = c  # the eyedropper adds as Add and empties itself
        assert s.lo_pick is None
        assert [(r.object.name, r.ignore) for r in s.lo_custom] == [('LOC_B', True), ('LOC_C', False)]
        calls = []
        bpy.types.FSS_PT_ao_bake.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        labels = [kw.get('text') for n, _a, kw in calls if n == 'label']
        assert 'Light Occluders: Scene + 2 listed' in labels, labels
        assert 'FSS_UL_LightOccluders' in [a_[0] for n, a_, _kw in calls if n == 'template_list']
        lo_ops = [kw.get('text') for n, _a, kw in calls if n == 'operator' and kw.get('text')
                  and getattr(kw.get('_op'), 'which', None) == 'LO']
        assert lo_ops == ['Add Selected', 'Remove', 'Clear'], lo_ops
        assert ('lo_pick' in [a_[1] for n, a_, _kw in calls if n == 'prop' and len(a_) > 1])
        assert bpy.ops.fss.ao_bake_custom_occluders(action='CLEAR', which='LO') == {'FINISHED'}
        assert len(s.lo_custom) == 0 and len(s.custom) == 0
        calls = []
        bpy.types.FSS_PT_ao_bake.draw(SimpleNamespace(layout=_Layout(calls)), bpy.context)
        assert 'Light Occluders: Scene' in [kw.get('text') for n, _a, kw in calls if n == 'label']
    finally:
        for o in objs:
            me = o.data
            bpy.data.objects.remove(o)
            bpy.data.meshes.remove(me)
    print("PASS: test_light_occluders_list (AO Occluders; Light Occluders: Add Selected, Ignore, the eyedropper, "
          "the title Scene + 2 listed, Clear; the AO's list untouched)")


def main():
    test_layout()
    test_draw_all()
    test_object_lod()
    test_viewport_lod_excluded()
    test_viewport_lod_view_quota()
    test_export_settings_one_table()
    test_lod_settings_bars()
    test_add_parent()
    test_rename_meshes()
    test_origin_to_bounds_edit_mode()
    test_create_clickspot_edit_mode()
    test_create_clickspot()
    test_ao_bake_unavailable()  # apply-native-copy decision 6
    test_ao_one_instance_box()  # AO bake decision 77
    test_ao_channel_toggles()  # AO bake decisions 79, 82, 84, 85 and 87
    test_ao_vertex_color_rows()  # AO bake decisions 88, 89, 91 and 95
    test_ao_custom_value_rows()  # AO bake decision 99
    test_ao_fetch_buttons()  # AO bake decision 93
    test_ao_texture_target_sections()  # AO bake decisions 96 and 97
    test_ao_preview_rows()  # light-occlusion journal decision 15
    test_ao_lo_gi_rows()  # light-occlusion journal decision 16
    test_light_occluders_list()  # light-occlusion journal decision 35
    print("ALL TESTS PASSED")


main()
