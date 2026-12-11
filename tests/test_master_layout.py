"""The master layout (bake panel redesign journal 20261209.bake-panel-redesign.md, hand-off 1, decisions 33 to 38).

A synthetic scene (tests/_work/master_layout_suite/ml.blend) baked through the panel's operator in a hidden second
Blender, as tests/test_ao_bake.py does (this suite imports it: the deployed add-ons purged, this repository's enabled),
with the new layout rule (core.LAYOUT_RULE on; test_ao_bake.py runs its recorded values under the rule before it).
Checked:
- finish line 3 (test_seams): on a flat grid with a marked seam across it and a seam that ends inside it, no island of
  the master crosses a marked seam (the two triangles of every seam edge in two islands, or in one island with a cut);
  the grid without seams is one island; Split at Marked Seams off gives the grid without seams' islands;
- finish line 4 (test_density): every new master at the default density measures 81.92 px/cm within 0.5 %
  (surface-weighted: the master area of its triangles against their surface in square metres), an object scaled
  (2, 0.75, 1) too, and with the scene's unit scale 0.5; x Texture gives 4 x the texture's median texel density;
- finish line 5 (test_layout_changed): each layout setting changed (the method, the fold angle, the shape cut, the
  seam option, the density mode and value, the unit scale, a seam marked on the mesh) grades the masters it touches
  Layout Changed after a Refresh, not stale (their AO grade up to date), every file of the bake folder byte for byte,
  Apply writing the same texture as before; a bake of one of them builds the new layout with the new settings recorded,
  says so in its log and clears its Layout Changed; the setting back and baked again gives the first layout back;
- step 7 and hand-off B (test_packing): masters laid out on shelves (the layout settings with packing SHELF, as
  before step 7) and with their island rectangles placed by the FSS packer (packing RECTS, step 7 before hand-off B):
  the rectangles inside the image and disjoint, each island inside its rectangle with the gutter and on a row of pixel
  centres; not Layout Changed after a Refresh and their layouts kept by a bake. The same scene laid out anew (the
  islands themselves placed, hand-off B): no pixel touched by two islands, every two islands 2 x GUTTER px apart at
  least, each island's box on pixel centres, every pixel its triangles touch in its own territory, the territories
  stored; in fewer pixels than the rectangles.

To run (the second Blender inherits the CPU cap):
C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b --factory-startup
    --python tests/test_master_layout.py [-- only=test_seams,test_density]
"""

import hashlib
import math
import shutil
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / 'tests'))
import test_ao_bake as tb  # noqa: E402  (the deployed add-ons purged, this repository's enabled)
from test_ao_bake import bpy, np, core, store  # noqa: E402
from fss_blender_tools import ao_bake  # noqa: E402

core.LAYOUT_RULE = True  # test_ao_bake turns it off for its recorded values: here the new rule

WORK = REPO_ROOT / 'tests' / '_work' / 'master_layout_suite'
BLEND = WORK / 'ml.blend'
FOLDER = WORK / 'ml.bake'
OUT = WORK / 'out'
SIZE = 256
TOL = 0.005  # finish line 4: within 0.5 %


# ---------------------------------------------------------------------------------------------------------------------
# Scene
# ---------------------------------------------------------------------------------------------------------------------

def mark_seams(obj, pick):
    """Marks the edges whose two vertices (object space x, y) pick(a, b) accepts."""
    me = obj.data
    for e in me.edges:
        a, b = (me.vertices[v].co for v in e.vertices)
        e.use_seam = bool(pick(a, b))


def build_scene():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    scene = bpy.context.scene
    scene.frame_set(1)
    scene.unit_settings.scale_length = 1.0
    s = scene.fss_ao_bake
    for p in ('master_layout', 'fold_angle', 'shape_cut', 'split_seams', 'density_mode', 'density_px_cm',
              'density_factor'):
        s.property_unset(f'ao_{p}')  # bake panel decision 62 (hand-off 7): the AO's own layout settings
    s.distance, s.samples, s.threads, s.padding, s.curv_padding = 0.05, 4, 12, 8, 8
    tb.set_baker(s)
    s.output_folder = str(OUT)
    mat = tb.material('ML_SET', SIZE)
    # SEAMED: a flat grid 0.1 m of 8 x 8 quads; a seam across it at x = 0, and one from the left edge that ends at
    # x = -0.0125 (inside the left half) at y = 0.025
    seamed = tb.plane('SEAMED', (0, 0, 0), mat, 0, size=0.1, n=8)
    mark_seams(seamed, seam_pick)
    tb.plane('SCALED', (1, 0, 0), mat, 1, size=0.1, n=4).scale = (2.0, 0.75, 1.0)
    tb.plane('PLAIN', (2, 0, 0), mat, 2, size=0.1, n=4)
    tb.cube('OCC', (2, 0, 0.01), tb.material('ML_OCC', SIZE), 3, size=0.03)
    WORK.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND))


def seam_pick(a, b):
    eps = 1e-6
    if abs(a.x) < eps and abs(b.x) < eps:
        return True
    return abs(a.y - 0.025) < eps and abs(b.y - 0.025) < eps and max(a.x, b.x) <= -0.0125 + eps


def fresh():
    if FOLDER.exists():
        shutil.rmtree(FOLDER)
    if OUT.exists():
        shutil.rmtree(OUT)
    build_scene()


# ---------------------------------------------------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------------------------------------------------

def refresh():
    bpy.ops.fss.ao_bake_refresh()
    return store._state


def item(name):
    return store._state['items'][store._state['by_object'][name]]


def bake(names=None, scope='SELECTED'):
    tb.select(names or [])
    res = bpy.ops.fss.ao_bake_start(scope=scope, hidden=True, wait=True)
    assert res == {'FINISHED'}, res
    status = store.read_status(str(FOLDER))
    assert status['state'] == 'done', status
    assert all(r['status'] == 'baked' for r in status['results']), status['results']
    return status


def layout(name):
    with np.load(core.master_paths(str(FOLDER), item(name)['key'])[2]) as z:
        return core._layout(z)


def entry(name):
    return store.read_index(str(FOLDER), use_cache=False)['masters'][item(name)['key']]


def files_hashes():
    return {p.name: hashlib.md5(p.read_bytes()).hexdigest() for p in sorted(FOLDER.iterdir())
            if p.is_file() and p.name not in ('status.json', 'bake.log') and not p.name.startswith('job')
            and not p.name.endswith('.blend')}


def world_tris(name, tri_src):
    obj = bpy.data.objects[name]
    ev = core.evaluated_triangles(obj, bpy.context.evaluated_depsgraph_get(), [])
    pos, _ = core.to_world(ev)
    return ev, pos, ev['tris'][tri_src]


def px_cm(name):
    """Finish line 4: the master's pixels per cm of surface, surface-weighted (its triangles' master area against
    their surface in m^2, the scene's unit scale applied)."""
    lay = layout(name)
    tri_src = np.asarray(lay['tri_src'], np.int64)
    _ev, pos, tris = world_tris(name, tri_src)
    ok = np.asarray(lay['island']) >= 0
    us = bpy.context.scene.unit_settings.scale_length
    a3 = core.tri_areas_3d(pos, tris)[ok].sum() * us * us
    a2 = np.abs(core.tri_areas_2d(np.asarray(lay['muv'])[ok])).sum()
    return math.sqrt(a2 / a3) / 100.0


def seam_check(name, lay=None):
    """Finish line 3: (seam edges, crossed, cut inside one island, in two islands) of the master's layout."""
    lay = lay or layout(name)
    tri_src = np.asarray(lay['tri_src'], np.int64)
    ev, pos, tris = world_tris(name, tri_src)
    seam = core.tri_seams(ev, tri_src)
    island, muv = np.asarray(lay['island']), np.asarray(lay['muv'])
    wt = core.weld_ids(pos)[tris]
    tri_e, ci, cj, start, count = core.edge_groups(wt)
    n = crossed = slit = apart = 0
    for g in np.nonzero(count == 2)[0]:
        a, b = start[g], start[g] + 1
        t, u = tri_e[a], tri_e[b]
        if not (seam[t, ci[a]] or seam[u, ci[b]]):
            continue
        n += 1
        if island[t] != island[u]:
            apart += 1
            continue
        ru = list(wt[u])
        same = all(np.allclose(muv[t, c], muv[u, ru.index(wt[t, c])], atol=1e-6, rtol=0) for c in (ci[a], cj[a]))
        crossed += int(same)
        slit += int(not same)
    return n, crossed, slit, apart


def log_count(text):
    p = FOLDER / 'bake.log'
    return p.read_text(encoding='utf-8').count(text) if p.is_file() else 0


def islands_of(lay):
    return int(np.asarray(lay['island']).max()) + 1


# ---------------------------------------------------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------------------------------------------------

def test_seams():
    """Finish line 3: no island crosses a marked seam (synthetic)."""
    t0 = time.time()
    fresh()
    refresh()
    it = item('SEAMED')
    assert it['layout']['seams'] and it['layout'].get('seam_hash'), it['layout']
    bake(['SEAMED'])
    lay = layout('SEAMED')
    n, crossed, slit, apart = seam_check('SEAMED', lay)
    assert n == 8 + 3 and crossed == 0 and apart >= 8, (n, crossed, slit, apart)
    n_with = islands_of(lay)
    assert n_with >= 2, n_with
    # the grid without seams: one island; the option off: the same
    tri_src = np.asarray(lay['tri_src'], np.int64)
    ev, pos, tris = world_tris('SEAMED', tri_src)
    cn = core.to_world(ev)[1][tri_src]
    s_off = dict(it['layout'], seams=False)
    m_none = core.build_layout(pos, tris, cn, 8192.0, s_off, seam=np.zeros((len(tris), 3), bool))
    m_off = core.build_layout(pos, tris, cn, 8192.0, s_off, seam=core.tri_seams(ev, tri_src))
    assert m_none['n_islands'] == 1 and np.array_equal(m_none['island'], m_off['island']), (
        m_none['n_islands'], m_off['n_islands'])
    print(f"PASS: test_seams ({time.time() - t0:.1f} s; SEAMED: {n} seam edges, {crossed} crossed, {slit} cut inside "
          f"an island, {apart} between two islands; {n_with} islands with its seams, 1 without them or with the "
          f"option off)")


def test_density():
    """Finish line 4: 81.92 px/cm within 0.5 %, a scaled object and the unit scale too; x Texture as before."""
    t0 = time.time()
    fresh()
    refresh()
    bake(['SEAMED', 'SCALED', 'PLAIN'])
    got = {n: px_cm(n) for n in ('SEAMED', 'SCALED', 'PLAIN')}
    for n, v in got.items():
        assert abs(v / 81.92 - 1) <= TOL, (n, v)
        assert entry(n)['layout']['density'] == 81.92 and entry(n)['layout']['density_mode'] == 'PX_CM', entry(n)
    # the scene's unit scale: a unit is 0.5 m now, the master still 81.92 px per cm of surface
    sc = bpy.context.scene
    sc.unit_settings.scale_length = 0.5
    try:
        refresh()
        assert item('SCALED')['layout_changed'], item('SCALED')
        bake(['SCALED'])
        got['SCALED at unit scale 0.5'] = v = px_cm('SCALED')
        assert abs(v / 81.92 - 1) <= TOL, v
    finally:
        sc.unit_settings.scale_length = 1.0
    # x Texture: 4 x the median texel density (core.master_density), as before decision 38
    s = sc.fss_ao_bake
    s.ao_density_mode = 'TEXTURE'
    try:
        refresh()
        bake(['PLAIN'])
        lay = layout('PLAIN')
        tri_src = np.asarray(lay['tri_src'], np.int64)
        ev, pos, tris = world_tris('PLAIN', tri_src)
        uvpx = core.evaluated_triangles(bpy.data.objects['PLAIN'], bpy.context.evaluated_depsgraph_get(),
                                        ['UVMap'])['uv']['UVMap'][tri_src] * SIZE
        pos_c = pos - (pos[np.unique(tris)].min(0) + pos[np.unique(tris)].max(0)) / 2
        want = core.master_density(pos_c, tris, uvpx)
        assert abs(float(lay['density']) / want - 1) < 1e-9, (float(lay['density']), want)
        got['PLAIN x Texture (px/m)'] = float(lay['density'])
    finally:
        s.property_unset('ao_density_mode')
    print(f"PASS: test_density ({time.time() - t0:.1f} s; px/cm " + ', '.join(f'{k} {v:.4f}' for k, v in got.items())
          + ')')


CHANGES = (  # finish line 5: (what, set, the objects it touches)
    ('method Per Face', lambda s, sc: setattr(s, 'ao_master_layout', 'PER_FACE'), ('SEAMED', 'SCALED', 'PLAIN', 'OCC')),
    ('fold angle 15', lambda s, sc: setattr(s, 'ao_fold_angle', math.radians(15.0)), ('SEAMED', 'SCALED', 'PLAIN', 'OCC')),
    ('shape cut 0.3', lambda s, sc: setattr(s, 'ao_shape_cut', 0.3), ('SEAMED', 'SCALED', 'PLAIN', 'OCC')),
    ('seams off', lambda s, sc: setattr(s, 'ao_split_seams', False), ('SEAMED', 'SCALED', 'PLAIN', 'OCC')),
    ('density x Texture', lambda s, sc: setattr(s, 'ao_density_mode', 'TEXTURE'), ('SEAMED', 'SCALED', 'PLAIN', 'OCC')),
    ('density 60 px/cm', lambda s, sc: setattr(s, 'ao_density_px_cm', 60.0), ('SEAMED', 'SCALED', 'PLAIN', 'OCC')),
    ('unit scale 0.5', lambda s, sc: setattr(sc.unit_settings, 'scale_length', 0.5),
     ('SEAMED', 'SCALED', 'PLAIN', 'OCC')),
    ('a seam marked', lambda s, sc: mark_seams(bpy.data.objects['SEAMED'],
                                               lambda a, b: seam_pick(a, b) or (abs(a.y + 0.025) < 1e-6
                                                                                and abs(b.y + 0.025) < 1e-6)),
     ('SEAMED',)),
)


def undo_change(what, s, sc):
    for p in ('master_layout', 'fold_angle', 'shape_cut', 'split_seams', 'density_mode', 'density_px_cm'):
        s.property_unset(f'ao_{p}')
    sc.unit_settings.scale_length = 1.0
    if what == 'a seam marked':
        mark_seams(bpy.data.objects['SEAMED'], seam_pick)


def test_layout_changed():
    """Finish line 5: each setting grades Layout Changed (not stale), the files and Apply as before; a bake lays the
    master out anew."""
    t0 = time.time()
    fresh()
    refresh()
    bake(['SEAMED', 'SCALED', 'PLAIN', 'OCC'])
    refresh()
    names = ('SEAMED', 'SCALED', 'PLAIN', 'OCC')
    assert all(item(n)['grade'] == 'UP_TO_DATE' and not item(n)['layout_changed'] for n in names)
    base_files = files_hashes()
    base_lay = {n: layout(n) for n in names}
    base_apply = tb.read(tb.apply_set('ML_SET', file_name='before.png')['path'])[0]
    sc = bpy.context.scene
    s = sc.fss_ao_bake
    report = []
    for what, change, touched in CHANGES:
        change(s, sc)
        refresh()
        flags = {n: item(n)['layout_changed'] for n in names}
        assert flags == {n: n in touched for n in names}, (what, flags)
        assert all(item(n)['grade'] == 'UP_TO_DATE' for n in names), (what, {n: item(n)['grade'] for n in names})
        ao_bake.sync_state(bpy.context)
        assert bpy.context.window_manager.fss_ao_bake_state.layout_changed == len(touched), what
        assert files_hashes() == base_files, what
        now = tb.read(tb.apply_set('ML_SET', file_name='after.png')['path'])[0]
        assert np.array_equal(now, base_apply), (what, int(np.abs(now.astype(np.int64) - base_apply).max()))
        # a bake of SEAMED lays it out anew, with the settings recorded
        said = log_count('SEAMED: the layout settings changed (')
        bake(['SEAMED'])
        refresh()
        e = entry('SEAMED')
        assert core.layout_key(e['layout']) == core.layout_key(item('SEAMED')['layout']), (what, e['layout'])
        assert not item('SEAMED')['layout_changed'], what
        assert all(item(n)['layout_changed'] for n in touched if n != 'SEAMED'), what
        assert log_count('SEAMED: the layout settings changed (') == said + 1, what
        new = layout('SEAMED')
        differs = core.same_layout(new, base_lay['SEAMED']) if len(new['island']) == len(base_lay['SEAMED'][
            'island']) else 'other triangles'
        report.append(f"{what}: {sum(flags.values())} Layout Changed, SEAMED {base_lay['SEAMED']['W']} x "
                      f"{base_lay['SEAMED']['H']} px {islands_of(base_lay['SEAMED'])} islands to {new['W']} x "
                      f"{new['H']} px {islands_of(new)} islands ({differs or 'the same layout'})")
        # back: the setting undone and SEAMED baked again gives the first layout back
        undo_change(what, s, sc)
        refresh()
        assert item('SEAMED')['layout_changed'] and not any(item(n)['layout_changed'] for n in names
                                                            if n != 'SEAMED'), what
        bake(['SEAMED'])
        refresh()
        back = layout('SEAMED')
        assert not core.same_layout(back, base_lay['SEAMED']), (what, core.same_layout(back, base_lay['SEAMED']))
        assert not item('SEAMED')['layout_changed'], what
        base_files = files_hashes()  # SEAMED's AO baked again (other noise): the new reference
    print(f"PASS: test_layout_changed ({time.time() - t0:.1f} s; each change: the masters it touches Layout Changed, "
          f"up to date, files byte for byte, Apply's texture byte for byte; " + '; '.join(report) + ')')


def packing_check(lay):
    """Step 7: the island rectangles of a layout inside the image and disjoint, every island inside its rectangle with
    the gutter, the bottom of each island's box on a row of pixel centres (the corner rule). Returns W x H."""
    r = np.asarray(lay['rects'], np.int64).reshape(-1, 4)
    c, e = r[:, :2], r[:, :2] + r[:, 2:]
    W, H = int(lay['W']), int(lay['H'])
    assert (c >= 0).all() and (e[:, 0] <= W).all() and (e[:, 1] <= H).all(), (r, W, H)
    hit = ((c[:, None, 0] < e[None, :, 0]) & (c[None, :, 0] < e[:, None, 0])
           & (c[:, None, 1] < e[None, :, 1]) & (c[None, :, 1] < e[:, None, 1]))
    np.fill_diagonal(hit, False)
    assert not hit.any(), np.argwhere(hit)[:5]
    island, muv = np.asarray(lay['island']), np.asarray(lay['muv'])
    ok = island >= 0
    n = len(r)
    lo, hi = np.full((n, 2), np.inf), np.full((n, 2), -np.inf)
    np.minimum.at(lo, np.repeat(island[ok], 3), muv[ok].reshape(-1, 2))
    np.maximum.at(hi, np.repeat(island[ok], 3), muv[ok].reshape(-1, 2))
    g = core.GUTTER
    assert ((lo >= c + g - 1e-9) & (hi <= e - g + 1e-9)).all()
    assert np.abs(lo[:, 1] - np.floor(lo[:, 1]) - 0.5).max() < 1e-9
    return W * H


def islands_check(lay):
    """Hand-off B: a layout of interlocked islands: no pixel touched by two islands (uv_fill.solid_mask_of, the
    packer's conservative footprint), every two islands 2 x GUTTER px apart at least (their border edges), the low
    corner of each island's box on a pixel centre, every footprint pixel in its own island's territory (the stored
    runs), the islands inside the image. Returns (W x H, the smallest gap)."""
    uv_fill = core.uv_packer()
    runs = lay['runs']
    assert runs is not None and len(runs), 'no territories stored'
    W, H = int(lay['W']), int(lay['H'])
    island, muv = np.asarray(lay['island']), np.asarray(lay['muv'])
    ok = island >= 0
    n = int(island.max()) + 1
    assert (muv[ok] >= 0).all() and (muv[ok][..., 0] <= W).all() and (muv[ok][..., 1] <= H).all()
    cnt = np.zeros((H + 2, W + 2), np.uint8)
    edges, owner = [], []
    for i in range(n):
        T = muv[island == i]
        lo = T.reshape(-1, 2).min(axis=0)
        assert np.abs(lo - np.floor(lo) - 0.5).max() < 1e-9, (i, lo)
        c0 = np.floor(lo).astype(np.int64)
        fp = uv_fill.solid_mask_of(T - c0)
        cnt[c0[1] + 1:c0[1] + 1 + fp.shape[0], c0[0] + 1:c0[0] + 1 + fp.shape[1]][fp] += 1
        assert (core.runs_window(runs, int(c0[0]), int(c0[1]), fp.shape[1], fp.shape[0])[fp] == i).all(), i
        e = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
        edges.append(e)
        owner.append(np.full(len(e), i))
    assert not (cnt > 1).any(), int((cnt > 1).sum())
    E, I = np.concatenate(edges), np.concatenate(owner)
    gap = np.inf
    for i in range(n):
        A, B = E[I == i], E[I > i]
        if not len(B):
            continue
        for P, (Q0, Q1) in ((A, (B[:, 0], B[:, 1])), (B, (A[:, 0], A[:, 1]))):
            ab = Q1 - Q0
            for p in (P[:, 0], P[:, 1]):
                t = np.clip(((p[:, None] - Q0[None]) * ab[None]).sum(-1) / np.maximum((ab * ab).sum(-1), 1e-30), 0, 1)
                d = np.linalg.norm(Q0[None] + t[..., None] * ab[None] - p[:, None], axis=-1)
                gap = min(gap, float(d.min()))
    assert gap >= 2 * core.GUTTER - 1e-6, gap
    return W * H, gap


def test_packing():
    """Hand-off 1 step 7 and hand-off B: masters laid out on shelves (as before step 7) and with their rectangles
    packed (step 7, before hand-off B) are not Layout Changed and keep their layouts when baked again; new masters
    place the islands themselves with the FSS packer (interlocked, each with its territory)."""
    t0 = time.time()
    names = ('SEAMED', 'SCALED', 'PLAIN', 'OCC')
    real = store.layout_settings
    stored, px_old, kept = {}, {}, {}
    for packing in ('SHELF', 'RECTS'):
        fresh()
        store.layout_settings = lambda scene, method='AUTO', s=None, p=packing: dict(real(scene, method, s=s),
                                                                                     packing=p)
        try:
            refresh()
            bake(list(names))
        finally:
            store.layout_settings = real
        stored[packing] = {n: layout(n) for n in names}
        assert all(entry(n)['layout'].get('packing') == packing for n in names)
        assert all(stored[packing][n]['runs'] is None for n in names)
        px_old[packing] = {n: packing_check(stored[packing][n]) for n in names}
        refresh()
        assert not any(item(n)['layout_changed'] for n in names), f'packing {packing} made a master Layout Changed'
        assert all(item(n)['grade'] == 'UP_TO_DATE' for n in names)
        k = log_count('its stored layout kept')
        bake(list(names))
        for n in names:
            lay, old = layout(n), stored[packing][n]
            assert int(lay['W']) == int(old['W']) and int(lay['H']) == int(old['H']), (packing, n)
            assert np.array_equal(lay['rects'], old['rects']) and np.array_equal(lay['muv'], old['muv']), (packing, n)
            assert lay['runs'] is None, (packing, n)
        kept[packing] = log_count('its stored layout kept') - k
    # the same scene laid out anew: the islands themselves (hand-off B)
    fresh()
    refresh()
    bake(list(names))
    got = {n: islands_check(layout(n)) for n in names}
    px_new = {n: got[n][0] for n in names}
    assert all(entry(n)['layout'].get('packing') is None for n in names)
    assert sum(px_new.values()) <= sum(px_old['RECTS'].values()), (px_new, px_old['RECTS'])
    assert sum(px_old['RECTS'].values()) <= sum(px_old['SHELF'].values()), px_old
    print(f"PASS: test_packing ({time.time() - t0:.1f} s; rectangles disjoint, islands inside with the gutter, the "
          f"corner rule; px shelf, rectangles, islands: "
          + ', '.join(f"{n} {px_old['SHELF'][n]}, {px_old['RECTS'][n]}, {px_new[n]}" for n in names)
          + f"; smallest gap {min(g for _p, g in got.values()):.3f} px; the shelf and rectangle layouts not Layout "
          f"Changed and kept by a bake ({kept['SHELF']} and {kept['RECTS']} stored layouts kept))")


TESTS = (test_seams, test_density, test_layout_changed, test_packing)

if __name__ == '__main__':
    only = next((a[5:].split(',') for a in sys.argv if a.startswith('only=')), None)
    t_all = time.time()
    for fn in TESTS:
        if only is None or fn.__name__ in only:
            fn()
    print(f'ALL PASSED ({time.time() - t_all:.1f} s)')
