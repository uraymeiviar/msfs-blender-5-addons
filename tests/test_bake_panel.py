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

    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b
        --factory-startup --python tests\\test_bake_panel.py [-- only=test_draw]
"""
import json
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

queue = sys.modules['fss_blender_tools.ao_bake_queue']
panel = sys.modules['fss_blender_tools.ao_bake_panel']
values = sys.modules['fss_blender_tools.ao_bake_values']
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
    """Every panel of the Bake drawn through its class (poll first); {idname: calls}; nothing written."""
    context = context or bpy.context
    out = {}
    for cls in [bpy.types.FSS_PT_ao_bake, bpy.types.FSS_PT_bake_masters, bpy.types.FSS_PT_bake_selected,
                *panel.LAYER_PANELS, bpy.types.FSS_PT_bake_defaults, bpy.types.FSS_PT_bake_defaults_general,
                *panel.DEFAULT_PANELS, bpy.types.FSS_PT_ao_queue]:
        if hasattr(cls, 'poll') and not cls.poll(context):
            continue
        calls = []
        lay = _Self(cls, _Layout(calls))
        for fn in ('draw_header', 'draw_header_preset', 'draw'):
            if hasattr(cls, fn):
                getattr(cls, fn)(lay, context)
        out[cls.bl_idname] = calls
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
    assert 'FSS_PT_bake_sel_ao' not in got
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
    texts = [kw.get('text') for _n, _a, kw in got['FSS_PT_bake_selected'] if 'text' in kw]
    assert 'A' in texts and '1/1' in texts, texts
    tb.select(['S2'])
    got = case("a shared mesh's copy")
    texts = [kw.get('text') for _n, _a, kw in got['FSS_PT_bake_selected'] if 'text' in kw]
    assert '2 Copies' in texts, texts
    names = ['A', 'B', 'C', 'S1', 'S2'] + [f'P{i:02d}' for i in range(38)]
    tb.select(names)
    assert len(bpy.context.selected_objects) == 43
    case('43 objects selected')
    for tab_set in (('AO', 'BAKE'), ('AO', 'TO'), ('AO', 'FROM'), ('ALBEDO', 'TO'), ('ALBEDO', 'FROM'),
                    ('CURV', 'FROM'), ('ROUGH', 'FROM')):
        setattr(bpy.context.window_manager.fss_bake_panel, f'tab_{tab_set[0]}', tab_set[1])
        case(f'43 objects, {tab_set[0]} {tab_set[1]}')
    # Edit Mode with faces selected
    tb.select(['A'])
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.context.window_manager.fss_bake_panel.tab_AO = 'TO'
    got = case('Edit Mode, faces selected')
    texts = [kw.get('text') for n, _a, kw in got['FSS_PT_bake_sel_ao'] if n == 'operator']
    assert any(t and t.startswith('Paint Ambient Occlusion on') for t in texts), texts
    bpy.ops.object.mode_set(mode='OBJECT')
    # the queue running, paused, a failed job (states set by hand: the draw only)
    tb.select(['A', 'B'])
    job = queue.enqueue(bpy.context, queue.BAKE, dict(hidden=True), overrides=dict(bake_ao=True),
                        title='AO Bake Master')
    queue.Q['state'], job['state'], job['progress'] = 'RUNNING', queue.RUNNING, 0.4
    got = case('a running queue')
    assert any(n == 'progress' for n, _a, _k in got['FSS_PT_ao_queue'])
    queue.Q['state'], job['state'], job['where'] = 'PAUSED', queue.PAUSED, 'A: paused after tile 2 of 4'
    case('a paused queue')
    queue.Q['state'], job['state'] = 'IDLE', queue.FAILED
    job['objects'][0].update(result='failed', reason=queue.MESH_CHANGED)
    job['lines'].append(f'A: {queue.MESH_CHANGED}')
    job['open'] = True
    got = case('a failed job')
    labels = [kw.get('text') for n, _a, kw in got['FSS_PT_ao_queue'] if n == 'label']
    assert any(queue.MESH_CHANGED in (t or '') for t in labels), labels
    queue.reset()
    for name, n_calls, n_panels in cases:
        print(f'  {name}: {n_panels} panels, {n_calls} layout calls')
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
    labels = [kw.get('text') for n, _a, kw in got['FSS_PT_bake_sel_albedo'] if n == 'label']
    assert 'Source (mixed)' in labels, labels
    marks = [(a_[0], getattr(kw.get('_op', None), 'key', None)) for n, a_, kw in got['FSS_PT_bake_sel_albedo']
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
    cls = getattr(bpy.types, f'FSS_PT_bake_sel_{layer.lower()}')
    calls = []
    cls.draw(_Self(cls, _Layout(calls)), bpy.context)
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
    assert 'Light Occluders: Scene + 1 listed' in labels, labels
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


TESTS = [test_defaults, test_draw, test_mixed, test_shared_value, test_layer_tabs, test_default_grading,
         test_per_object, test_shared_occluders]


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
