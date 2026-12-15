"""The Bake panel of the redesign (bake-panel redesign journal 20261209.bake-panel-redesign.md, hand-off 3a): per-object
values with Default, the panels, Enqueue per layer tab.

A synthetic scene of its own in tests/_work/bake_panel/ (planes A, B, C with a cube each, a shared mesh S with two
copies), baked through the panel's operators in hidden second Blenders. Checked (the hand-off's finish lines):
- values: every value at Default reads Default Settings', "Default (...)" names it; Manual starts at it (FL 1, 5);
- per-object values (FL 3): A and B baked in one job with their own Max Distance, Samples, Denoise and Frames, each
  master byte for byte the master `main`'s runner bakes for that object alone with those values as the scene's;
- a shared mesh (FL 4): a mesh value set on one copy shows on every copy; two copies with different Occluders give
  the combined master `main`'s runner gives with those per-object choices;
- Defaults (FL 6): a Default Settings value changed grades the objects at Default as before (stale), not an object
  with its own value;
- mixed values (FL 7): three selected, one value different on one: marked; set for all: equal; the same for a mesh
  value; Blender's Copy to Selected on a mesh value checked and reported;
- the panels draw (FL 8) without an error and without writing for: nothing selected, one object, a shared mesh's copy,
  43 objects selected, Edit Mode with faces selected, a running queue, a paused queue, a failed job.
Hand-off 8 (Session 33's finish lines 1 to 6): a Skip-AO-Bake object's curvature (Bake Master, To Master, From
Master); Set for All Selected on Occluders with the Custom list; the LO row before a Refresh; Undo Blend on a job's
entry; From Master's targets, the Normal's own Resolution, the shared rows and the Write row's Default; Frame Blending
Darkest on a mover of two frames.
Decisions 69 to 80 (Session 42): the folds kept in the workspace, the two default Frames, the new defaults and a file
with masters keeping the old ones. The other tests run with the defaults before decision 80 (tb.old_defaults).

    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b
        --factory-startup --python tests\\test_bake_panel.py [-- only=test_draw]
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_ao_bake as tb  # noqa: E402  (the deployed add-ons purged, this repository's enabled)
from test_ao_bake import bpy, store  # noqa: E402
import test_ao_bake_queue as tq  # noqa: E402  (main's runner for the comparisons: tq.old_runner)

import numpy as np  # noqa: E402

queue = sys.modules['fss_blender_tools.ao_bake_queue']
panel = sys.modules['fss_blender_tools.ao_bake_panel']
values = sys.modules['fss_blender_tools.ao_bake_values']
ao_bake = sys.modules['fss_blender_tools.ao_bake']
apply_mod = sys.modules['fss_blender_tools.ao_bake_apply']
core = sys.modules['fss_blender_tools.ao_bake_core']
tags = sys.modules['fss_blender_tools.tags']
WORK = tb.REPO_ROOT / 'tests' / '_work' / 'bake_panel'
BLEND = WORK / 'panel.blend'
FOLDER = WORK / 'panel.bake'
OUT = WORK / 'out'
SUFFIXES = ('.ao.jxl', '.ao.raw.jxl', '.ao.map', '.curv.jxl', '.ao.npz')
RESULTS = {}


class _Layout:
    """Records what a panel draws (a background Blender has no UI)."""

    def __init__(self, calls):
        self.calls = calls

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            if name == 'operator':
                return SimpleNamespace()
            if name == 'panel':
                return _Layout(self.calls), _Layout(self.calls)
            if name in ('row', 'column', 'box', 'split', 'grid_flow', 'column_flow'):
                return _Layout(self.calls)
            return None
        return call


def build():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    for me in list(bpy.data.meshes):  # the same mesh names (and master keys) in every scene
        bpy.data.meshes.remove(me)
    store._state.update(items={}, by_object={}, excluded={}, sets={}, refreshed=None, folder=None)  # no Refresh yet
    scene = bpy.context.scene
    scene.frame_set(1)
    s = scene.fss_ao_bake
    s.distance, s.samples, s.threads, s.padding, s.curv_padding = 0.1, 16, 12, tb.PAD, tb.PAD
    tb.set_baker(s)
    s.output_folder = str(OUT)
    s.bake_ao, s.curvature, s.denoise = True, False, False
    m1, m2, m3 = tb.material('SET_P1'), tb.material('SET_P2'), tb.material('SET_P3')
    tb.plane('A', (0, 0, 0), m1, 0)
    tb.cube('OA', (0, 0, 0), m2, 0)
    tb.plane('B', (1, 0, 0), m1, 1)
    tb.cube('OB', (1, 0, 0), m2, 1)
    tb.plane('C', (2, 0, 0), m3, 2)
    tb.cube('OC', (2, 0, 0), m2, 2)
    s1 = tb.plane('S1', (3, 0, 0), m3, 3)
    tb.cube('OS1', (3, 0, 0), m2, 3)
    s2 = tb.link(bpy.data.objects.new('S2', s1.data))
    s2.location = (4, 0, 0)
    tb.cube('OS2', (4.05, 0, 0), m2, 4)
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND))


def master_files(name):
    st = store._state['by_object'][name]
    return {suf: (FOLDER / (st + suf)).read_bytes() for suf in SUFFIXES if (FOLDER / (st + suf)).is_file()}


def run_queue():
    queue.run(wait=True)
    for job in queue.Q['jobs']:
        assert job['state'] == queue.DONE, (queue.label(job), job['state'], job['lines'])


def enqueue(names, layer, tab):
    tb.select(names)
    got = bpy.ops.fss.bake_enqueue(layer=layer, tab=tab, hidden=True)
    assert got == {'FINISHED'}, (layer, tab, got)
    return queue.Q['jobs'][-1]


def rows_of(calls):
    return [(name, args, kw) for name, args, kw in calls]


# ---------------------------------------------------------------------------------------------------------------------

def test_defaults():
    """Every value at Default reads Default Settings' (a new object stores nothing); Manual starts at it; the
    "Default (...)" item names the value (decision 17)."""
    build()
    scene = bpy.context.scene
    a = bpy.data.objects['A']
    for key in values.SPEC:
        assert values.is_default(key, a), key
        assert values.resolve(scene, key, a) == getattr(scene.fss_ao_bake, key), key
    g = a.data.fss_ao_shared
    items = values._mode_items('distance')(g, bpy.context)
    assert items[0][1] == 'Default (100 mm)', items[0]
    assert values._bool_items('denoise')(g, bpy.context)[0][1] == 'Default (Off)'
    assert values._enum_items('dn_method')(g, bpy.context)[0][1] == 'Default (OIDN)'
    g.v_samples_mode = 'MANUAL'
    assert g.v_samples == scene.fss_ao_bake.samples == 16, g.v_samples
    g.v_samples = 4
    assert values.resolve(scene, 'samples', a) == 4
    g.v_samples_mode = 'DEFAULT'
    assert values.resolve(scene, 'samples', a) == 16
    assert a.fss_ao_bake.lo_flatten == 'DEFAULT' and store.lo_flatten(a, scene) is None
    scene.fss_ao_bake.lo_flatten = 'WHITE'
    assert store.lo_flatten(a, scene) == 'WHITE'
    scene.fss_ao_bake.lo_flatten = 'OFF'
    print(f'PASS: test_defaults ({len(values.SPEC)} values at Default read Default Settings; Manual starts at its '
          f'value; "Default (100 mm)", "Default (Off)", "Default (OIDN)"; Flatten LO Default follows its default)')


class _Self:
    """A panel's self in a draw: its layout, then the class's attributes (layer, group)."""

    def __init__(self, cls, layout):
        self.layout = layout
        self._cls = cls

    def __getattr__(self, name):
        return getattr(self._cls, name)


def draw_all(context=None):
    """The Bake panel (decision 73: one panel) drawn through its class ('panel'), and each of its parts once more on its
    own ('masters', 'selected', 'defaults', 'queue', 'preview'; each layer's box 'sel_<layer>', 'defaults_<layer>'):
    {part: calls}; nothing written."""
    context = context or bpy.context
    out = {'panel': []}
    cls = bpy.types.FSS_PT_ao_bake
    cls.draw(_Self(cls, _Layout(out['panel'])), context)
    for part, fn in (('masters', panel.draw_masters), ('selected', panel.draw_selected),
                     ('defaults', panel.draw_default_settings), ('queue', queue.draw_queue),
                     ('preview', panel.draw_preview)):
        fn(_Layout(out.setdefault(part, [])), context)
    for key in ('GENERAL', *panel.LAYER):
        if key != 'GENERAL' and panel.shown_object(context) is not None:
            panel.draw_layer_box(_Layout(out.setdefault(f'sel_{key.lower()}', [])), context, key)
        panel.draw_default_box(_Layout(out.setdefault(f'defaults_{key.lower()}', [])), context, key)
    return out


def _stored():
    """Every bake value stored in the file (what a draw must not change)."""
    out = {}
    for idb in list(bpy.data.objects) + list(bpy.data.meshes) + list(bpy.data.scenes):
        sp = idb.bl_system_properties_get()
        if sp is None:
            continue
        for k in ('fss_ao_bake', 'fss_ao_shared'):
            g = sp.get(k)
            if g is not None and g.to_dict():  # an empty group is Blender's pointer, not a value
                out[(idb.name, k)] = json.dumps(g.to_dict(), sort_keys=True, default=str)
    return out


def test_draw():
    """FL 8: the panels draw without an error and without writing in each case."""
    build()
    for i in range(40):  # 43 objects selected
        tb.plane(f'P{i:02d}', (i * 0.3, 2, 0), bpy.data.materials['SET_P1'], i % 16)
    cases, sizes = [], []

    def case(name):
        before = _stored()
        got = draw_all()
        after = _stored()
        diff = {k: (before.get(k), after.get(k)) for k in set(before) | set(after) if before.get(k) != after.get(k)}
        assert not diff, f'{name}: a draw wrote a value: {diff}'
        cases.append((name, sum(len(c) for c in got.values()), len(got)))
        return got
    tb.select([])
    bpy.context.view_layer.objects.active = None
    got = case('nothing selected')
    assert 'sel_ao' not in got
    tb.select(['A'])
    case('one object, before a Refresh')
    tb.refresh()
    item = store._state['items'][store._state['by_object']['A']]
    text, ratio = panel.master_size(item)  # decision 38: the size and its ratio to the texture's density
    assert item['tex_density'] > 0 and text == 'Not baked' and ratio is not None and ratio > 0, (item['tex_density'],
                                                                                                text, ratio)
    sizes.append(f"A: texture {item['tex_density']:.0f} px/m, master {ratio:.2f} x texture")
    for layer, _t, _g, tabs in panel.LAYERS:  # every tab of every layer
        for tab in tabs:
            setattr(bpy.context.window_manager.fss_bake_panel, f'tab_{layer}', tab)
    got = case('one object')
    texts = [kw.get('text') for _n, _a, kw in got['selected'] if 'text' in kw]
    assert 'A' in texts and '1/1' in texts, texts
    tb.select(['S2'])
    got = case("a shared mesh's copy")
    texts = [kw.get('text') for _n, _a, kw in got['selected'] if 'text' in kw]
    assert '2 Copies' in texts, texts
    names = ['A', 'B', 'C', 'S1', 'S2'] + [f'P{i:02d}' for i in range(38)]
    tb.select(names)
    assert len(bpy.context.selected_objects) == 43
    case('43 objects selected')
    for tab_set in (('AO', 'BAKE'), ('AO', 'TO'), ('AO', 'FROM'), ('ALBEDO', 'TO'), ('ALBEDO', 'FROM'),
                    ('CURV', 'FROM'), ('ROUGH', 'FROM'), ('METAL', 'FROM'), ('EMIS', 'FROM'), ('LO', 'FROM'),
                    ('NORMAL', 'FROM')):
        setattr(bpy.context.window_manager.fss_bake_panel, f'tab_{tab_set[0]}', tab_set[1])
        case(f'43 objects, {tab_set[0]} {tab_set[1]}')
    # Edit Mode with faces selected
    tb.select(['A'])
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.context.window_manager.fss_bake_panel.tab_AO = 'TO'
    got = case('Edit Mode, faces selected')
    texts = [kw.get('text') for n, _a, kw in got['sel_ao'] if n == 'operator']
    assert any(t and t.startswith('Paint Ambient Occlusion on') for t in texts), texts
    bpy.ops.object.mode_set(mode='OBJECT')
    # the queue running, paused, a failed job (states set by hand: the draw only)
    tb.select(['A', 'B'])
    job = queue.enqueue(bpy.context, queue.BAKE, dict(hidden=True), overrides=dict(bake_ao=True),
                        title='AO Bake Master')
    queue.Q['state'], job['state'], job['progress'] = 'RUNNING', queue.RUNNING, 0.4
    got = case('a running queue')
    assert any(n == 'progress' for n, _a, _k in got['queue'])
    queue.Q['state'], job['state'], job['where'] = 'PAUSED', queue.PAUSED, 'A: paused after tile 2 of 4'
    case('a paused queue')
    queue.Q['state'], job['state'] = 'IDLE', queue.FAILED
    job['objects'][0].update(result='failed', reason=queue.MESH_CHANGED)
    job['lines'].append(f'A: {queue.MESH_CHANGED}')
    job['open'] = True
    got = case('a failed job')
    labels = [kw.get('text') for n, _a, kw in got['queue'] if n == 'label']
    assert any(queue.MESH_CHANGED in (t or '') for t in labels), labels
    queue.reset()
    for name, n_calls, n_panels in cases:
        print(f'  {name}: {n_panels} parts, {n_calls} layout calls')
    print(f'PASS: test_draw ({len(cases)} cases drawn without an error and without writing; {sizes[0]})')


def test_mixed():
    """FL 7: three selected, one value different on one: marked; set for all: equal; a mesh value too; Blender's
    Copy to Selected on a mesh value."""
    build()
    a, b, c = (bpy.data.objects[n] for n in 'ABC')
    tb.select(['A', 'B', 'C'])
    sel = [a, b, c]
    assert not values.differs('albedo_source', sel) and not values.differs('distance', sel)
    c.fss_ao_bake.v_albedo_source = 'CUSTOM'  # an object value
    c.data.fss_ao_shared.v_distance_mode = 'MANUAL'  # a mesh value
    c.data.fss_ao_shared.v_distance = 0.05
    c.fss_ao_bake.occluders = 'SELF'  # a value that existed per object before
    for key in ('albedo_source', 'distance', 'occluders'):
        assert values.differs(key, sel), key
    bpy.context.view_layer.objects.active = c
    bpy.context.window_manager.fss_bake_panel.tab_ALBEDO = 'TO'
    got = draw_all()
    labels = [kw.get('text') for n, _a, kw in got['sel_albedo'] if n == 'label']
    assert 'Source (mixed)' in labels, labels
    marks = [(a_[0], getattr(kw.get('_op', None), 'key', None)) for n, a_, kw in got['sel_albedo']
             if n == 'operator' and a_[0] == 'fss.bake_value_to_selected']
    assert marks, 'no set-for-all button'
    for key in ('albedo_source', 'distance', 'occluders'):
        assert bpy.ops.fss.bake_value_to_selected(key=key, source='C') == {'FINISHED'}
        assert not values.differs(key, sel), key
    assert values.resolve(bpy.context.scene, 'distance', a) == values.resolve(bpy.context.scene, 'distance', c)
    assert a.fss_ao_bake.v_albedo_source == 'CUSTOM'
    # Blender's Copy to Selected on the mesh's value (decision 52): checked, reported either way
    c.data.fss_ao_shared.v_samples_mode = 'MANUAL'
    c.data.fss_ao_shared.v_samples = 7
    reached = None
    try:
        with bpy.context.temp_override(button_pointer=c.data.fss_ao_shared,
                                       button_prop=c.data.fss_ao_shared.bl_rna.properties['v_samples']):
            got = bpy.ops.ui.copy_to_selected_button(all=True)
        reached = (a.data.fss_ao_shared.v_samples == 7, got)
    except Exception as exc:  # noqa: BLE001
        reached = ('not run in a background Blender', f'{type(exc).__name__}: {exc}')
    RESULTS['copy_to_selected'] = reached
    print(f'PASS: test_mixed (an object value, a mesh value and Occluders marked when one of three differs, equal '
          f'after Set for All Selected; Copy to Selected on a mesh value: {reached})')


def test_shared_value():
    """FL 4, first part: a mesh value set on one copy shows on every copy."""
    build()
    scene = bpy.context.scene
    s1, s2 = bpy.data.objects['S1'], bpy.data.objects['S2']
    g = values.group_of('distance', s2)
    g.v_distance_mode = 'MANUAL'
    g.v_distance = 0.03
    assert values.resolve(scene, 'distance', s1) == values.resolve(scene, 'distance', s2) == g.v_distance
    s2.fss_ao_bake.occluders = 'SELF'  # an object value stays the copy's own
    assert store.occluder_mode(s1, scene) == 'SCENE' and store.occluder_mode(s2, scene) == 'SELF'
    print('PASS: test_shared_value (Max Distance set on S2 reads on S1, Occluders stay each copy\'s)')


def _bake_alone(name, scene_values, old=True):
    """The master `main`'s runner bakes for one object alone with these values as the scene's (Default
    Settings), every object at Default."""
    build()
    s = bpy.context.scene.fss_ao_bake
    for k, v in scene_values.items():
        setattr(s, k, v)
    tb.select([name])
    s.curvature = False  # AO alone, as the layer's Bake Master
    with tq.old_runner() if old else _null():
        assert bpy.ops.fss.ao_run(hidden=True, wait=True) == {'FINISHED'}
    tb.refresh()
    return master_files(name)


class _null:
    def __enter__(self):
        return None

    def __exit__(self, *a):
        return False


def _set_own(obj, **kw):
    for key, v in kw.items():
        g = values.group_of(key, obj)
        if values.SPEC[key]['kind'] == 'NUM':
            setattr(g, f'v_{key}_mode', 'MANUAL')
            setattr(g, f'v_{key}', v)
        elif values.SPEC[key]['kind'] == 'BOOL':
            setattr(g, f'v_{key}', 'ON' if v else 'OFF')
        else:
            setattr(g, f'v_{key}', v)


def _animate(name):
    """The cube near the plane moves (frames 1 to 20): the plane gets Frames."""
    cube = bpy.data.objects[name]
    cube.location.z = 0.0
    cube.keyframe_insert('location', frame=1)
    cube.location.z = 0.05
    cube.keyframe_insert('location', frame=20)


def test_per_object():
    """FL 3: A and B in one job with their own Max Distance, Samples, Denoise and Frames: each master byte for byte
    the master `main`'s runner bakes for that object alone with those values as the scene's (Cycles)."""
    own = {'A': dict(distance=0.06, samples=8, denoise=True, dn_method='FILTER', poses=3),
           'B': dict(distance=0.09, samples=12, denoise=False, poses=2)}
    want = {}
    for name, v in own.items():
        build()
        _animate('O' + name)
        bpy.ops.wm.save_mainfile()
        s = bpy.context.scene.fss_ao_bake
        for k, x in v.items():
            setattr(s, k, x)
        s.poses_static = v['poses']  # A and B stand still (decision 79)
        s.curvature = False  # AO alone, as the layer's Bake Master
        tb.select([name])
        with tq.old_runner() as rev:
            assert bpy.ops.fss.ao_run(hidden=True, wait=True) == {'FINISHED'}
        tb.refresh()
        want[name] = master_files(name)
    build()
    _animate('OA')
    _animate('OB')
    bpy.ops.wm.save_mainfile()
    for name, v in own.items():
        obj = bpy.data.objects[name]
        poses = v.pop('poses')
        obj.fss_ao_bake.poses = poses
        _set_own(obj, **v)
        v['poses'] = poses
    enqueue(['A', 'B'], 'AO', 'BAKE')
    run_queue()
    tb.refresh()
    for name in own:
        got = master_files(name)
        assert set(got) == set(want[name]), (name, sorted(got), sorted(want[name]))
        for suf in got:
            assert got[suf] == want[name][suf], f'{name}{suf} differs from main\'s alone with its values'
        item = store._state['items'][store._state['by_object'][name]]
        assert item['grade'] == 'UP_TO_DATE', (name, item['grade'])
    print(f"PASS: test_per_object (A {own['A']} and B {own['B']} in one job: their masters "
          f"({', '.join(sorted(want['A']))}) byte for byte as {rev}'s runner baking each alone with those values as "
          f"the scene's; both up to date after)")


def test_shared_occluders():
    """FL 4, second part: two copies of S with different Occluders: the combined master `main`'s runner gives with
    those per-object choices."""
    def scene_():
        build()
        bpy.data.objects['S2'].fss_ao_bake.occluders = 'SELF'
        bpy.ops.wm.save_mainfile()
    scene_()
    tb.select(['S1', 'S2'])
    bpy.context.scene.fss_ao_bake.curvature = False  # AO alone, as the layer's Bake Master
    with tq.old_runner() as rev:
        assert bpy.ops.fss.ao_run(hidden=True, wait=True) == {'FINISHED'}
    tb.refresh()
    want = master_files('S1')
    scene_()
    enqueue(['S1', 'S2'], 'AO', 'BAKE')
    run_queue()
    tb.refresh()
    got = master_files('S1')
    assert got == want, sorted(k for k in got if got[k] != want.get(k))
    print(f'PASS: test_shared_occluders (S1 Scene Rule, S2 Self Only: the combined master byte for byte as {rev}\'s '
          f'runner gives)')


def test_default_grading():
    """FL 6: a Default Settings value changed grades the objects at Default as before (Surroundings Changed for the
    AO distance), not an object with its own value."""
    build()
    _set_own(bpy.data.objects['B'], distance=0.1)
    enqueue(['A', 'B'], 'AO', 'BAKE')
    run_queue()
    tb.refresh()
    grades = {n: store._state['items'][store._state['by_object'][n]]['grade'] for n in 'AB'}
    assert grades == {'A': 'UP_TO_DATE', 'B': 'UP_TO_DATE'}, grades
    bpy.context.scene.fss_ao_bake.distance = 0.08
    tb.refresh()
    grades = {n: store._state['items'][store._state['by_object'][n]]['grade'] for n in 'AB'}
    assert grades == {'A': 'SURROUNDINGS', 'B': 'UP_TO_DATE'}, grades
    bpy.context.scene.fss_ao_bake.curv_width = 0.001  # a value its grade reads per master too
    tb.refresh()
    want = {n: store._state['items'][store._state['by_object'][n]]['want']['curv_width'] for n in 'AB'}
    assert want == {'A': 0.001, 'B': 0.001}, want
    print(f'PASS: test_default_grading (Max Distance of Default Settings 0.1 to 0.08 m: A at Default '
          f'{grades["A"]}, B with its own 0.1 m {grades["B"]})')


def tab_draw(layer, tab, names, active=None):
    """One layer panel drawn in one tab with these objects selected: (prop names, labels, operator texts)."""
    tb.select(names)
    bpy.context.view_layer.objects.active = bpy.data.objects[active or names[0]]
    if len(panel.LAYER[layer]['tabs']) > 1:
        setattr(bpy.context.window_manager.fss_bake_panel, f'tab_{layer}', tab)
    calls = []
    panel.draw_layer_box(_Layout(calls), bpy.context, layer)
    props = [a[1] for n, a, _k in calls if n == 'prop' and len(a) > 1]
    labels = [k.get('text') for n, _a, k in calls if n == 'label']
    ops = [k.get('text') for n, _a, k in calls if n == 'operator']
    return props, labels, ops


def test_layer_tabs():
    """The Run grid's, the Object box's and the Texture Target's draw tests (test_panels, retired with them in
    hand-off 3a) over the layer tabs: AO bake decisions 77, 87, 88, 91, 93, 96, 99; light-occlusion journal decisions
    16 and 35. Each tab's rows, its job's values (item_settings, job_spec) and the occluder rows' operator."""
    build()
    scene = bpy.context.scene
    a, b = bpy.data.objects['A'], bpy.data.objects['B']
    seen = {}
    # Roughness To Master: the Source row; Vertex Color: Read; Custom: the object's value, a line when they differ
    props, labels, _o = tab_draw('ROUGH', 'TO', ['A'])
    assert 'v_rough_source' in props and 'v_vc_attribute' not in props and 'rough_value' not in props, props
    assert 'v_channel_samples_mode' in props, props  # Advanced: Samples (Default, Manual)
    a.fss_ao_bake.v_rough_source = 'VERTEX_COLOR'
    props, labels, _o = tab_draw('ROUGH', 'TO', ['A'])
    assert 'v_vc_attribute' in props, props
    st = store.item_settings(scene, a)
    assert set(st['vertex_color']) == {'rough'} and st['custom_value'] == {} and st['vc_attribute'] == 'SECOND', st
    a.fss_ao_bake.v_vc_attribute = 'ACTIVE'
    assert store.item_settings(scene, a)['vc_attribute'] == 'ACTIVE'
    assert store.item_settings(scene, b)['vc_attribute'] == 'SECOND'  # B at Default
    a.fss_ao_bake.v_rough_source = 'CUSTOM'
    a.fss_ao_bake.rough_value = 0.3
    props, labels, _o = tab_draw('ROUGH', 'TO', ['A'])
    assert 'rough_value' in props and not any('differ' in (t or '') for t in labels), (props, labels)
    st = store.item_settings(scene, a)
    assert set(st['custom_value']) == {'rough'} and st['vertex_color'] == {}, st
    b.fss_ao_bake.v_rough_source = 'CUSTOM'
    b.fss_ao_bake.rough_value = 0.7
    props, labels, _o = tab_draw('ROUGH', 'TO', ['A', 'B'])
    assert any('values differ' in (t or '') for t in labels), labels
    seen['rough'] = 'Source, Read with Vertex Color, the value and the differ line with Custom'
    # the job of To Master: the channel baked, its source's Overwrite (Replace)
    tb.select(['A'])
    kind, over, title, _w = panel.job_spec(bpy.context, 'ROUGH', 'TO')
    assert kind == queue.BAKE and over['bake_rough'] and over['vc_rough_mode'] == 'OVERWRITE' and \
        over['cv_rough_mode'] == 'OVERWRITE' and not over['bake_ao'], over
    # a shared mesh with both copies selected: Bake Copy for Albedo, Shared Mesh Blending for Emissive (decision 87)
    props, _l, _o = tab_draw('ALBEDO', 'TO', ['S1', 'S2'])
    assert 'bake_copy' in props and 'combine' not in props, props
    props, _l, _o = tab_draw('EMIS', 'TO', ['S1', 'S2'])
    assert 'combine' in props and 'bake_copy' not in props, props
    props, _l, _o = tab_draw('AO', 'BAKE', ['S1', 'S2'])
    assert 'bake_copy' in props and 'combine' in props, props  # decision 18's table
    # From Master into the vertex colour (Fetch, decision 93): before a Refresh greyed with its reason
    bpy.context.window_manager.fss_bake_panel.into_AO = 'VERTEX'
    props, labels, ops = tab_draw('AO', 'FROM', ['A'])
    assert 'Refresh first' in labels and 'Read' in labels, labels
    kind, _over, _t, what = panel.job_spec(bpy.context, 'AO', 'FROM')
    assert kind == queue.FETCH and what == 'ORM', (kind, what)
    bpy.context.window_manager.fss_bake_panel.into_AO = 'TEXTURE'
    # From Master into the texture set (decisions 96, 97): the set chosen, its target, the Enqueue
    props, labels, ops = tab_draw('ALBEDO', 'FROM', ['A'])
    assert 'Refresh to see the texture sets' in labels, labels
    tb.refresh()
    props, labels, ops = tab_draw('ALBEDO', 'FROM', ['A'])
    assert 'from_set' in props and any('write it' in (t or '') for t in labels), (props, labels)
    assert any((t or '').startswith('Enqueue: Albedo From Master on 1 Object') for t in ops), ops
    kind, over, _t, _w = panel.job_spec(bpy.context, 'ALBEDO', 'FROM')
    assert kind == queue.APPLY and over['apply_albedo'] and not over['apply_ao'], over
    seen['from'] = 'Fetch and Apply jobs, the set and its target'
    # LO and GI (light-occlusion decision 16): the ticks, Frames, Flatten LO, the list, Advanced's values
    props, labels, ops = tab_draw('LO', 'BAKE', ['A'])
    want = {'bake_lo', 'bake_gi', 'lo_pose_mode', 'lo_flatten', 'v_lo_bounce', 'v_lo_grey_mode',
            'v_lo_bounces_mode', 'v_lo_samples_mode', 'v_lo_master_layout', 'v_lo_passthrough'}  # hand-off 7: LO's
    # own Master Layout box (decision 62) for LO Density
    assert want <= set(props), sorted(want - set(props))
    assert 'Tick LO, GI or both' in labels, labels
    assert store.item_settings(scene, a)['lo'] == store.settings_dict(scene)['lo']
    _set_own(a, lo_bounces=3)  # a mesh value (decision 52)
    assert store.item_settings(scene, a)['lo']['bounces'] == 3 != store.settings_dict(scene)['lo']['bounces']
    # the occluder rows (decisions 23, 35): Light Occluders edited alone, the AO's list untouched
    a.fss_ao_bake.custom.add().object = bpy.data.objects['OC']
    a.fss_ao_bake.lo_custom.add().object = bpy.data.objects['OB']
    props, labels, ops = tab_draw('LO', 'BAKE', ['A'])
    assert 'Light Occluders: Scene + 1 listed' in ops, ops  # a part's title is its fold button (decision 70)
    for action, check in (('EXCLUDE', lambda r: r.ignore), ('INCLUDE', lambda r: not r.ignore),
                          ('CHILDREN', lambda r: r.children != children)):
        children = a.fss_ao_bake.lo_custom[0].children
        assert bpy.ops.fss.bake_occluder_row(object='A', which='LO', index=0, action=action) == {'FINISHED'}
        assert check(a.fss_ao_bake.lo_custom[0]), action
        assert not a.fss_ao_bake.custom[0].ignore and len(a.fss_ao_bake.custom) == 1
    assert bpy.ops.fss.bake_occluder_row(object='A', which='LO', action='CLEAR') == {'FINISHED'}
    assert len(a.fss_ao_bake.lo_custom) == 0 and len(a.fss_ao_bake.custom) == 1
    assert bpy.ops.fss.bake_occluder_row(object='A', which='AO', index=0, action='REMOVE') == {'FINISHED'}
    assert len(a.fss_ao_bake.custom) == 0
    seen['lo'] = 'the ticks, Frames, Flatten LO, Advanced; the rows Exclude, Include, Children, Clear, Remove'
    print(f"PASS: test_layer_tabs (To Master: {seen['rough']}; Bake Copy and Shared Mesh Blending; From Master: "
          f"{seen['from']}; LO: {seen['lo']})")


# ---------------------------------------------------------------------------------------------------------------------
# Hand-off 8 (bake panel journal Session 33): the code brought to the decisions
# ---------------------------------------------------------------------------------------------------------------------

def _entry(name):
    stem = store._state['by_object'][name]
    return store.read_index(str(FOLDER), use_cache=False).get('masters', {}).get(stem), stem


def test_skip_curvature():
    """Hand-off 8, FL 1 (decision 25): C tagged Skip AO Bake gets a curvature master from Bake Master and from To
    Master, no AO master, its Curvature Up to Date after each; From Master writes it into C's texture set (a set of
    Skip-AO-Bake objects alone)."""
    t0 = time.time()
    build()
    scene = bpy.context.scene
    scene.fss_ao_skip_bake_tags = 'skip'
    c = bpy.data.objects['C']
    skip_mat = tb.material('SET_SKIP')
    c.data.materials[0] = skip_mat  # C alone in its texture set
    tags.set_tags(c, ['skip'])
    bpy.ops.wm.save_mainfile()
    tb.refresh()
    item = store._state['items'][store._state['by_object']['C']]
    assert item['channels_only'], item.get('channels_only')
    assert panel.layer_state(item, 'AO') is None and panel.layer_state(item, 'CURV') == 'MISSING', \
        (panel.layer_state(item, 'AO'), panel.layer_state(item, 'CURV'))
    seen = {}
    c.fss_ao_bake.v_curv_source = 'CUSTOM'
    c.fss_ao_bake.curv_value = 0.3
    for tab, baker in (('BAKE', 'curvature'), ('TO', 'source')):
        enqueue(['C'], 'CURV', tab)
        run_queue()
        tb.refresh()
        entry, stem = _entry('C')
        item = store._state['items'][stem]
        rec = (entry or {}).get('curvature') or {}
        ao_file = Path(core.image_paths(str(FOLDER), stem)[0])
        curv_file = Path(core.image_paths(str(FOLDER), stem, 'curv')[0])
        assert rec and curv_file.is_file(), (tab, entry)
        assert (rec.get('baker') == 'source') == (baker == 'source'), (tab, rec.get('baker'))
        assert not ao_file.is_file() and panel.layer_state(item, 'AO') is None, (tab, ao_file)
        assert item['cm_grade'] == 'UP_TO_DATE' and panel.layer_state(item, 'CURV') == 'UP_TO_DATE', \
            (tab, item['cm_grade'])
        text = panel.state_line(c, item, 'CURV')[0]
        assert text == 'Up to Date', (tab, text)
        seen[tab] = f"{rec.get('baker')}, {curv_file.stat().st_size} bytes, no AO, {text}"
    assert store._state['sets']['SET_SKIP']['channels_only']
    path = Path(apply_mod.output_folder(scene, 'curv')) / apply_mod.curvature_name(skip_mat)
    if path.exists():
        path.unlink()
    enqueue(['C'], 'CURV', 'FROM')
    run_queue()
    vals, _bits, _ct = apply_mod.read_texture(str(path))
    n_val = int((vals[:, :, 0] == vals[0, 0, 0]).sum())
    assert path.is_file() and n_val < vals.shape[0] * vals.shape[1], (path, n_val)
    seen['FROM'] = f'{path.name} {vals.shape[1]} x {vals.shape[0]}'
    scene.fss_ao_skip_bake_tags = ''
    RESULTS['fl1_skip_curvature'] = seen
    print(f'PASS: test_skip_curvature ({time.time() - t0:.1f} s; Bake Master: {seen["BAKE"]}; To Master: '
          f'{seen["TO"]}; From Master: {seen["FROM"]})')


def test_occluder_list():
    """Hand-off 8, FL 2 (Session 15 item 5): Set for All Selected on Occluders copies the Custom list (and Scene as
    Occluders) to two objects; a differing list is marked before and not after."""
    build()
    a, b, c = (bpy.data.objects[n] for n in 'ABC')
    sel = [a, b, c]
    for o in sel:
        o.fss_ao_bake.occluders = 'CUSTOM'
    for name, ignore in (('OA', False), ('OB', True)):
        r = c.fss_ao_bake.custom.add()
        r.object, r.ignore = bpy.data.objects[name], ignore
    c.fss_ao_bake.custom_scene = True

    def marked():
        _p, labels, _o = tab_draw('AO', 'BAKE', ['A', 'B', 'C'], active='C')
        return [t for t in labels if (t or '').startswith('Occluders')]
    assert values.differs('occluders', sel), 'the lists differ'
    before = marked()
    assert before == ['Occluders (mixed)'], before
    assert bpy.ops.fss.bake_value_to_selected(key='occluders', source='C') == {'FINISHED'}
    want = values.stored('custom', c)
    got = {o.name: values.stored('custom', o) for o in (a, b)}
    assert all(v == want for v in got.values()) and len(want) == 2, (want, got)
    assert a.fss_ao_bake.custom_scene and b.fss_ao_bake.custom_scene
    assert not values.differs('occluders', sel)
    after = marked()
    assert after == ['Occluders'], after
    RESULTS['fl2_occluders'] = dict(list=want, before=before, after=after)
    print(f'PASS: test_occluder_list (C\'s list {want} and Scene as Occluders copied to A and B; the row {before} '
          f'before, {after} after)')


def test_lo_before_refresh():
    """Hand-off 8, FL 3: before any Refresh every layer panel's header reads "Refresh to see the state"; decision 64:
    the states are in the headers alone, no list of them above."""
    build()
    tb.select(['A'])
    assert store._state['refreshed'] is None
    queue.reset()
    got = draw_all()
    assert [n for n, _a, _k in got['queue'] if n == 'operator'] == [], 'decision 67: no buttons, no job'
    steps = [a[0] for n, a, _k in got['selected'] if n == 'operator'][:3]
    assert steps == ['fss.ao_object_step', 'fss.ao_object_step', 'fss.bake_select_object'], steps  # decision 66
    texts = [kw.get('text') for n, _a, kw in got['selected'] if n in ('label', 'operator')]
    top = texts[:texts.index(panel.LAYERS[0][1])]
    assert not {'Refresh to see the state', *(t for _k, t, _g, _tabs in panel.LAYERS)} & set(top), top
    heads = {}
    for k, t, _g, _tabs in panel.LAYERS:  # decision 69: the header in the layer's box, its title and its state
        head = [kw.get('text') for n, _a, kw in got[f'sel_{k.lower()}'] if n in ('label', 'operator')
                and kw.get('text')]
        assert head[0] == t, head
        heads[k] = head[1]
    assert set(heads.values()) == {'Refresh to see the state'}, heads
    RESULTS['fl3_lo_row'] = heads['LO']
    ws = bpy.context.workspace  # decision 70: the fold of a part, kept in the workspace
    assert ws.fss_bake_folds == ''
    bpy.ops.fss.bake_fold(idname='fss_bake_layer_AO')
    assert ws.fss_bake_folds == 'fss_bake_layer_AO'
    bpy.ops.fss.bake_fold(idname='fss_bake_layer_AO')
    assert ws.fss_bake_folds == ''
    print(f'PASS: test_lo_before_refresh (the {len(heads)} layer headers "{heads["LO"]}", no list of them above)')


def test_undo_job():
    """Hand-off 8, FL 4: Undo Blend on a finished Blend job's entry restores that job's objects' masters byte for
    byte with another object selected (which has a blend of its own to undo), and leaves the selected one's files
    byte for byte."""
    t0 = time.time()
    build()
    s = bpy.context.scene.fss_ao_bake
    s.run_kind = 'REPLACE'
    enqueue(['A', 'B'], 'AO', 'BAKE')
    run_queue()
    tb.refresh()
    before_a, entry_a = master_files('A'), _entry('A')[0]
    for name in ('OA', 'OB'):  # the surroundings changed, so a blend changes the masters
        bpy.data.objects[name].location.z += 0.02
    s.run_kind, s.blend_mode, s.blend_weight = 'BLEND', 'AVERAGE', 0.5
    try:
        job_a = enqueue(['A'], 'AO', 'BAKE')
        run_queue()
        enqueue(['B'], 'AO', 'BAKE')
        run_queue()
    finally:
        s.run_kind = 'REPLACE'
    assert job_a['blend'], job_a
    tb.refresh()
    blended_a, blended_b = master_files('A'), master_files('B')
    assert blended_a != before_a, 'the blend left A as it was'
    tb.select(['B'])
    stem_b = store._state['by_object']['B']
    assert ao_bake.blend_undo_stems(bpy.context) == [stem_b], 'B has no blend to undo (the case needs one)'
    got = draw_all()
    ops = [a_[0] for n, a_, _kw in got['queue'] if n == 'operator']
    assert ops.count('fss.ao_blend_undo') == 2, ops
    assert bpy.ops.fss.ao_blend_undo(job=job_a['id']) == {'FINISHED'}
    tb.refresh()
    now_a, now_b = master_files('A'), master_files('B')
    same_a = now_a == before_a
    same_entry = json.dumps(_entry('A')[0], sort_keys=True) == json.dumps(entry_a, sort_keys=True)
    same_b = now_b == blended_b
    RESULTS['fl4_undo'] = dict(a_files=sorted(now_a), a_restored=same_a, a_record=same_entry, b_kept=same_b)
    assert same_a and same_b, RESULTS['fl4_undo']
    assert [o.name for o in bpy.context.selected_objects] == ['B']
    print(f'PASS: test_undo_job ({time.time() - t0:.1f} s; with B selected, job {job_a["id"]}\'s Undo Blend gave A\'s '
          f'{len(now_a)} files byte for byte (its record {"the same" if same_entry else "differs"}); B\'s files byte '
          f'for byte)')


def _material_values():
    out = {}
    for m in bpy.data.materials:
        sp = m.bl_system_properties_get()
        g = sp.get('fss_ao_apply') if sp is not None else None
        if g is not None and g.to_dict():
            out[m.name] = json.dumps(g.to_dict(), sort_keys=True, default=str)
    return out


def test_from_targets():
    """Hand-off 8, FL 5 (P-8a to P-8c, decisions 17 and 60): every From Master Target offers Separate File and
    Texture Set; the Normal's own Resolution (its file's size: tests/test_normal_layer.py test_from_master) starts at
    the AO's and stays its own; a shared row says what it is shared with; the Write row's Default names its value; the
    panels draw without writing."""
    build()
    tb.refresh()
    scene = bpy.context.scene
    st = bpy.context.window_manager.fss_bake_panel
    for layer in ('AO', 'ROUGH', 'METAL', 'ALBEDO', 'EMIS', 'LO'):  # Write Into the texture set
        setattr(st, f'into_{layer}', 'TEXTURE')
    mat = bpy.data.materials['SET_P1']
    a = mat.fss_ao_apply
    names = {p: [i.name for i in a.bl_rna.properties[p].enum_items]
             for p in ('target', 'albedo_target', 'emis_target', 'normal_target')}
    assert all(v == ['Separate File', 'Texture Set'] for v in names.values()), names
    tips = {p: [i.description for i in a.bl_rna.properties[p].enum_items][1] for p in names}
    for p, slot in (('target', 'ORM'), ('albedo_target', 'Base Color'), ('emis_target', 'Emissive'),
                    ('normal_target', 'Normal')):
        assert slot in tips[p], (p, tips[p])
    # P-8b: the Normal's Resolution starts at the AO's (a file's stored value copied once), then is its own
    a.resolution = '512'
    sp = mat.bl_system_properties_get()['fss_ao_apply']
    if 'normal_resolution' in sp.keys():
        del sp['normal_resolution']
    moved = ao_bake.migrate_normal_resolution()
    assert 'SET_P1' in moved and a.normal_resolution == '512', (moved, a.normal_resolution)
    a.resolution = '1024'
    assert a.normal_resolution == '512' and not ao_bake.migrate_normal_resolution()
    # decision 17's Default of the Write row
    assert ao_bake.write_items(a, bpy.context)[0][1] == 'Default (Selected Objects Only)'
    scene.fss_ao_bake.apply_write = 'ALL'
    assert ao_bake.write_items(a, bpy.context)[0][1] == 'Default (All Objects Sharing the Material)'
    scene.fss_ao_bake.apply_write = 'SELECTED'
    want = {'AO': ['Shared with Roughness and Metal', 'Shared with Roughness, Metal, LO, GI and Normal',
                   'Shared with Roughness, Metal, LO and GI'],
            'ROUGH': ['Shared with AO and Metal', 'Shared with AO, Metal, LO, GI and Normal',
                      'Shared with AO, Metal, LO and GI'],
            'METAL': ['Shared with AO and Roughness', 'Shared with AO, Roughness, LO, GI and Normal',
                      'Shared with AO, Roughness, LO and GI'],
            'LO': ['Shared with AO, Roughness, Metal and Normal', 'Shared with AO, Roughness and Metal'],
            'NORMAL': ['Shared with AO, Roughness, Metal, LO and GI'],
            'ALBEDO': [], 'EMIS': []}
    target_prop = dict(AO='target', ROUGH='target', METAL='target', ALBEDO='albedo_target', EMIS='emis_target',
                       NORMAL='normal_target')
    before = (_stored(), _material_values())
    seen = {}
    for layer, lines in want.items():
        props, labels, _ops = tab_draw(layer, 'FROM', ['A'])
        shared = [t for t in labels if (t or '').startswith('Shared with')]
        assert shared == lines, (layer, shared)
        if layer in target_prop:
            assert target_prop[layer] in props, (layer, props)
        assert 'write' in props and 'Selected Objects Only' not in labels, (layer, labels)
        seen[layer] = len(shared)
    assert (_stored(), _material_values()) == before, 'a From Master draw wrote a value'
    RESULTS['fl5_targets'] = dict(items=names, shared=want)
    print(f'PASS: test_from_targets (Separate File and Texture Set for {sorted(names)}; the Normal\'s Resolution 512 '
          f'from the AO\'s, kept when the AO\'s became 1024; "Default (Selected Objects Only)"; shared lines {seen}; '
          f'no value written by the draws)')


def test_frames_darkest():
    """Hand-off 8, FL 6 (decision 18): Frame Blending Darkest on A (a static plane with the cube OA moving against
    it) in two frames gives each texel the darkest of the frames: within one 16-bit step of the minimum of A baked
    alone at each frame (Frames 1, the scene at that frame), each with the seeds of its pose in the two-frame bake
    (FSS_AO_BAKE_SEED_OFFSET: pose p adds core.POSE_SEED x p). With FSS OptiX (FSS_AO_BAKE_TEST_BAKER=OPTIX) the
    views' noise is the baker's own, so the differences are measured against Most Lit's, not one step."""
    t0 = time.time()
    build()
    _animate('OA')
    bpy.ops.wm.save_mainfile()
    scene = bpy.context.scene
    s = scene.fss_ao_bake
    s.curvature, s.run_kind = False, 'REPLACE'
    a = bpy.data.objects['A']
    a.fss_ao_bake.poses = 2
    a.fss_ao_bake.pose_combine = 'DARKEST'
    assert [n for _k, n, _d, _i in ao_bake.object_pose_combine_items(a.fss_ao_bake, bpy.context)] == \
        ['Default (Most Lit)', 'Most Lit', 'Average', 'Darkest']
    tb.refresh()
    item = store._state['items'][store._state['by_object']['A']]
    frames = item['poses']
    assert frames and len(frames) == 2 and item['pose_combine'] == 'DARKEST', (frames, item.get('pose_combine'))

    def image():
        m = core.load_master(str(FOLDER), store._state['by_object']['A'])
        return m['image'].astype(np.int64), m['filled']
    enqueue(['A'], 'AO', 'BAKE')
    run_queue()
    tb.refresh()
    entry = _entry('A')[0]
    assert entry['pose_combine'] == 'DARKEST' and entry['n_poses'] == 2, (entry.get('pose_combine'), entry['n_poses'])
    dark, filled = image()
    native_ = s.baker != 'CYCLES'
    alone = []
    keep = os.environ.get('FSS_AO_BAKE_SEED_OFFSET')
    a.fss_ao_bake.poses = 1
    try:
        for p, f in enumerate(frames):
            os.environ['FSS_AO_BAKE_SEED_OFFSET'] = str(core.POSE_SEED * p)
            scene.frame_set(int(f))
            enqueue(['A'], 'AO', 'BAKE')
            run_queue()
            tb.refresh()
            img, fl = image()
            assert np.array_equal(fl, filled), 'another layout'
            alone.append(img)
    finally:
        if keep is None:
            os.environ.pop('FSS_AO_BAKE_SEED_OFFSET', None)
        else:
            os.environ['FSS_AO_BAKE_SEED_OFFSET'] = keep
        scene.frame_set(1)
        a.fss_ao_bake.poses = 0
    lo, hi = np.minimum(*alone), np.maximum(*alone)
    m = filled
    d = np.abs(dark - lo)[m]
    apart = (hi - lo)[m]
    clear = apart > 16384  # the frames a quarter apart: far beyond the noise of 16 samples
    nearer_min = (d < np.abs(dark - hi)[m])[clear]
    res = dict(baker=s.baker, frames=frames, texels=int(m.sum()), max_step=int(d.max()), over_1=int((d > 1).sum()),
               frames_apart=int((apart > 0).sum()), frames_apart_max=int(apart.max()),
               clear_apart=int(clear.sum()), clear_nearer_min=int(nearer_min.sum()))
    RESULTS['fl6_darkest'] = res
    print(f'  {res}')
    if not native_:
        assert res['over_1'] == 0 and res['frames_apart'] > 0, res
    else:  # FSS OptiX: each view's own noise; where the frames are clearly apart the darkest is taken
        assert res['clear_apart'] > 0 and res['clear_nearer_min'] >= 0.99 * res['clear_apart'], res
    print(f'PASS: test_frames_darkest ({time.time() - t0:.1f} s; {res["baker"]}: frames {frames}, {res["texels"]} '
          f'texels, the Darkest master within {res["max_step"]} 16-bit step(s) of the minimum of the frames baked '
          f'alone; the frames apart on {res["frames_apart"]} texels, by up to {res["frames_apart_max"]} steps)')


def test_default_frames():
    """Decision 79: Default Settings' Frames, Static (1) and Moving (5), one pair for the AO and the LO: a static
    object with a mover near it bakes in 1 frame, the mover in 5 (its child too, its AO in 1: nothing moves against it,
    decision 59); an object's own Frames of a layer wins over them; Reset All restores them. Refresh only, nothing
    baked."""
    build()
    _animate('OA')
    kid = tb.plane('KID', (0, 0, 0.3), bpy.data.materials['SET_P3'], 3)
    kid.parent = bpy.data.objects['OA']
    bpy.ops.wm.save_mainfile()
    s = bpy.context.scene.fss_ao_bake
    for k in ('poses_static', 'poses'):  # the suite's scene holds the defaults before (tb.old_defaults)
        s.property_unset(k)
    assert (s.poses_static, s.poses) == (1, 5) and not hasattr(s, 'lo_poses')

    def frames(name):
        it = store._state['items'][store._state['by_object'][name]]
        return [len(it.get(k) or [0]) for k in ('poses', 'lo_poses')]

    def shown(name):
        o = bpy.data.objects[name].fss_ao_bake
        return [f(o, bpy.context)[0][1] for f in (ao_bake.pose_mode_items, ao_bake.lo_pose_mode_items)]
    before = {n: shown(n) for n in ('A', 'OA', 'KID')}  # before a Refresh: by the animation
    tb.refresh()
    a, oa = bpy.data.objects['A'], bpy.data.objects['OA']
    assert store._state['items'][store._state['by_object']['A']]['against']  # the mover is near the static object
    got = {n: frames(n) for n in ('A', 'OA', 'KID')}
    assert got == {'A': [1, 1], 'OA': [5, 5], 'KID': [1, 5]}, got
    after = {n: shown(n) for n in ('A', 'OA', 'KID')}
    assert before == after == {'A': ['Default (1)'] * 2, 'OA': ['Default (5)'] * 2, 'KID': ['Default (5)'] * 2}, (
        before, after)
    a.fss_ao_bake.poses, oa.fss_ao_bake.lo_poses = 3, 1  # their own, per layer
    s.poses = 4
    tb.refresh()
    got = {n: frames(n) for n in ('A', 'OA', 'KID')}
    assert got == {'A': [3, 1], 'OA': [4, 1], 'KID': [1, 4]}, got
    a.fss_ao_bake.poses = oa.fss_ao_bake.lo_poses = 0
    s.poses_static = 2  # the static object too: its AO and LO with the mover in 2 places
    tb.refresh()
    got = {n: frames(n) for n in ('A', 'OA')}
    assert got == {'A': [2, 2], 'OA': [4, 4]}, got
    assert bpy.ops.fss.bake_defaults_reset(layer='ALL') == {'FINISHED'} and (s.poses_static, s.poses) == (1, 5)
    print('PASS: test_default_frames (static 1, moving 5, for the AO and the LO; own frames win; '
          'Static 2; Reset All)')


def test_new_defaults():
    """Decision 80: the maintainer's settings are the defaults and what Reset All goes back to; a file that already
    has masters keeps the old defaults for what it does not store, one without masters gets the new ones; a vertex or
    custom colour chosen before hand-off 3b stays chosen."""
    new = dict(baker='OPTIX', device='GPU', preview_resolution='2048', preview_depth='16', auto_distance=True,
               falloff=True, falloff_curve='SHARP', shared_combine='LIGHTEST', sample_quality='FULL',
               vc_attribute='ACTIVE', lo_loss_scale=25.0, lo_passthrough=True, lo_bounces=32, curv_width=0.001,
               poses_static=1, poses=5, lo_density_px_cm=20.48,
               **{f'{g}_source': 'TEXTURE_SLOT' for g in ('albedo', 'rough', 'metal', 'emis')},
               **{f'{p}_density_px_cm': 40.96 for p in ('ao', 'curv', 'albedo', 'rough', 'metal', 'emis', 'normal')})

    def off(s, want):
        return {k: getattr(s, k) for k, v in want.items()
                if (abs(getattr(s, k) - v) > 1e-5 if isinstance(v, float) else getattr(s, k) != v)}
    build()
    s = bpy.context.scene.fss_ao_bake
    for layer in ('GENERAL', *panel.LAYER):
        for k in panel.DEFAULT_KEYS[layer]:
            s.property_unset(k)
    assert not off(s, new), off(s, new)
    s.baker, s.falloff, s.albedo_source, s.ao_density_px_cm, s.lo_bounces = 'CYCLES', False, 'MATERIAL', 12.0, 3
    assert s.albedo_source == 'MATERIAL'
    bpy.ops.fss.bake_defaults_reset(layer='ALL')
    assert not off(s, new), off(s, new)
    for k in ('cv_rough', 'vc_metal'):  # as a file of before hand-off 3b stores them
        setattr(s, k, True)
    assert (s.rough_source, s.metal_source, s.albedo_source) == ('CUSTOM', 'VERTEX_COLOR', 'TEXTURE_SLOT')
    bpy.ops.fss.bake_defaults_reset(layer='ALL')

    def reopen(masters):
        s = bpy.context.scene.fss_ao_bake
        for k in (*ao_bake.OLD_DEFAULTS, 'defaults_rev'):
            s.property_unset(k)
        s.lo_bounces = 7  # stored by the artist: kept
        FOLDER.mkdir(exist_ok=True)
        (FOLDER / 'index.json').write_text(json.dumps(dict(schema=3, masters=masters)), encoding='utf-8')
        bpy.ops.wm.save_mainfile()
        bpy.ops.wm.open_mainfile(filepath=str(BLEND))
        s = bpy.context.scene.fss_ao_bake
        assert s.defaults_rev == 1 and s.lo_bounces == 7, (s.defaults_rev, s.lo_bounces)
        return s
    s = reopen({})
    assert off(s, new) == {'lo_bounces': 7}, off(s, new)
    s = reopen({'A_x': {'key': 'A_x'}})
    old = dict(ao_bake.OLD_DEFAULTS, lo_bounces=7)
    assert not off(s, old), off(s, old)
    assert s.albedo_source == 'MATERIAL'
    bpy.ops.fss.bake_defaults_reset(layer='ALL')  # Reset gives the new ones there too
    assert not off(s, new), off(s, new)
    print('PASS: test_new_defaults (the defaults, Reset All; a file with masters keeps the old ones it does not store, '
          'one without gets the new; older source choices kept)')


TESTS = [test_defaults, test_draw, test_mixed, test_shared_value, test_layer_tabs, test_default_grading,
         test_per_object, test_shared_occluders, test_skip_curvature, test_occluder_list, test_lo_before_refresh,
         test_undo_job, test_from_targets, test_frames_darkest, test_default_frames, test_new_defaults]


if __name__ == '__main__':
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    only = next((a.split('=', 1)[1].split(',') for a in argv if a.startswith('only=')), None)
    t0 = time.time()
    for test in TESTS:
        if only and test.__name__ not in only:
            continue
        test()
    print(f'RESULTS: {json.dumps(RESULTS, default=str)}')
    print(f'ALL BAKE PANEL TESTS PASSED ({time.time() - t0:.1f} s)')
