"""The new data paths of the Bake panel (bake-panel redesign journal 20261209.bake-panel-redesign.md, hand-off 3b):
To Master from Texture Slot, Texture File, Vertex Color and Custom for every layer, Blend with Master by every method,
Undo Blend, From Master of LO and GI into the texture set's file or the vertex colour.

A synthetic scene of its own in tests/_work/bake_paths/ (planes A to E of the texture set SET_A, A with one face of
SET_B; two 16-bit RGBA textures of 64 x 64 texels: T1 red a ramp in U, green a ramp in V, blue flat squares of 8
texels, alpha a ramp; T2 others), each job run through the panel's Enqueue and the queue in hidden second Blenders.
Checked (the hand-off's finish lines):
- sources (FL 1): every filled master texel against the source read here independently (the texture as Blender
  loads it, bilinear at the texel centre's UV through the object's UV map; the vertex colour interpolated; Custom),
  within one 16-bit step; the slot's master byte for byte the master of the same file through Texture File;
- blend (FL 2): each layer, method and source: the texel the formula on the master before and the source's master
  (each source's Replace) within one 16-bit step; Undo Blend gives every file and the layer's record back;
- From Master (FL 3): LO and GI into the texture set's file and the vertex colour, against today's Apply and Fetch of
  the same values (Roughness, Metal and AO masters of the same texture), and every object of the set in the file;
- the panels draw (FL 5) with each new source and target chosen, without an error and without writing.

The masters use the layout rule test_ao_bake.py sets (LAYOUT_RULE and MASTER_PACKER off); the sources do not depend on
it.

Hand-off 3c (the texel work of the sources in C++): after every To Master job each written master image of its
objects is compared with the values 0.192.0's Python gave (tests/data/bake_paths_reference.json: per job, per object
and image, its size and the SHA-256 of its 16-bit texels, row 0 the bottom); `record=1` writes that file instead (and
keeps the images in tests/_work/bake_paths_reference/ to say how far a later run is off).

    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b
        --factory-startup --python tests\\test_bake_paths.py [-- only=test_sources] [-- keep_going=1] [-- record=1]
"""
import hashlib
import json
import shutil
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_ao_bake as tb  # noqa: E402  (the deployed add-ons purged, this repository's enabled)
from test_ao_bake import bpy, np, core, store  # noqa: E402
import test_bake_panel as tp  # noqa: E402  (draw_all, _stored)

queue = sys.modules['fss_blender_tools.ao_bake_queue']
panel = sys.modules['fss_blender_tools.ao_bake_panel']
WORK = tb.REPO_ROOT / 'tests' / '_work' / 'bake_paths'
BLEND = WORK / 'paths.blend'
FOLDER = WORK / 'paths.bake'
OUT = WORK / 'out'
N = 64  # texels of the source textures
KINDS = dict(core.CHANNEL_KINDS, ao=('ao',), curv=('curv',), lo=('lo',), gi=('gi_r', 'gi_g', 'gi_b'))
GREY = ('ao', 'rough', 'metal', 'curv', 'lo')
SRGB = ('albedo', 'emis')
SLOT_COMP = {'ao': 0, 'rough': 1, 'metal': 2}
TAB_GROUPS = {'AO': ('ao',), 'CURV': ('curv',), 'LO': ('lo', 'gi'), 'ALBEDO': ('albedo',), 'ROUGH': ('rough',),
              'METAL': ('metal',), 'EMIS': ('emis',)}
TEX = {}  # name: (H, W, 4) float64 as Blender loads the file (row 0 the bottom, v = 0)
PATHS = {}
RESULTS = {}
REFERENCE = HERE / 'data' / 'bake_paths_reference.json'
REF_ARRAYS = tb.REPO_ROOT / 'tests' / '_work' / 'bake_paths_reference'
# hand-off 3c: the masters of every To Master job against 0.192.0's (mode 'record' or 'compare'; test: the test
# running; seq: its jobs counted; cases: {job: {object.image: [W, H, sha256]}}; got: this run's)
REF = dict(mode=None, test='', seq={}, cases={}, got={}, bad=[])


def snapshot(names, layer):
    """Hand-off 3c: the images of the layer's masters of these objects after a To Master job, recorded or compared
    with the reference (every texel: the SHA-256 of the 16-bit values)."""
    if REF['mode'] is None:
        return
    test = REF['test']
    REF['seq'][test] = REF['seq'].get(test, 0) + 1
    job = f"{test}/{REF['seq'][test]:03d} {layer} {''.join(names)}"
    rec = {}
    for name in names:
        st = stem_of(name)
        for g in TAB_GROUPS[layer]:
            for k in KINDS[g]:
                p = core.image_paths(str(FOLDER), st, k)[0]
                if not Path(p).is_file():
                    continue
                img = np.ascontiguousarray(core.read_image(p), np.uint16)
                key = f'{name}.{k}'
                rec[key] = [int(img.shape[1]), int(img.shape[0]), hashlib.sha256(img.tobytes()).hexdigest()]
                arr = REF_ARRAYS / job.replace('/', '_').replace(' ', '_') / f'{key}.npy'
                if REF['mode'] == 'record':
                    arr.parent.mkdir(parents=True, exist_ok=True)
                    np.save(arr, img)
                else:
                    want = (REF['cases'].get(job) or {}).get(key)
                    if want != rec[key]:
                        off = None
                        if want is not None and arr.is_file():
                            old = np.load(arr)
                            if old.shape == img.shape:
                                d = np.abs(old.astype(np.int64) - img)
                                off = dict(texels=int((d > 0).sum()), max_step=int(d.max()))
                        REF['bad'].append((job, key, want, rec[key], off))
    REF['got'][job] = rec


def reference_summary():
    """Hand-off 3c, finish line 1: the jobs, images and texels compared with the reference, and those that differ."""
    jobs = [j for j in REF['got'] if j in REF['cases']]
    missing = [j for j in REF['got'] if j not in REF['cases']]
    images = sum(len(REF['got'][j]) for j in jobs)
    texels = sum(v[0] * v[1] for j in jobs for v in REF['got'][j].values())
    extra = [(j, k) for j in jobs for k in REF['cases'][j] if k not in REF['got'][j]]
    return dict(jobs=len(jobs), images=images, texels=texels, jobs_not_recorded=missing,
                images_not_written=extra, differ=REF['bad'])


# ---------------------------------------------------------------------------------------------------------------------
# Scene
# ---------------------------------------------------------------------------------------------------------------------

def make_textures():
    x = (np.arange(N) + 0.5) / N
    U, V = np.meshgrid(x, x)
    squares = np.where(((np.arange(N)[None, :] // 8) + (np.arange(N)[:, None] // 8)) % 2 == 0, 0.2, 0.7)
    t1 = np.stack([U, V, squares, 0.25 + 0.5 * U], -1)
    t2 = np.stack([1.0 - U, 0.3 + 0.4 * V, 1.0 - 0.5 * squares, 0.9 - 0.5 * V], -1)
    for name, t in (('T1', t1), ('T2', t2)):
        PATHS[name] = tb.write_png(WORK / f'{name}.png', np.round(t * 65535).astype(np.int64))
        img = bpy.data.images.load(PATHS[name], check_existing=False)
        img.colorspace_settings.name = 'Non-Color'
        w, h = img.size
        px = np.empty(w * h * 4, np.float32)
        img.pixels.foreach_get(px)
        bpy.data.images.remove(img)
        TEX[name] = px.reshape(h, w, 4).astype(np.float64)
    # the files as Blender reads them: row 0 v = 0; the green ramp rises with v either way the writer stores the rows
    g = TEX['T1'][:, 0, 1]
    RESULTS['texture_rows'] = 'v up' if g[-1] > g[0] else 'v down'


def set_material(name, tex):
    mat = tb.material(name)
    img = bpy.data.images.load(PATHS[tex], check_existing=True)
    mat.msfs_base_color_texture = img
    mat.msfs_occlusion_metallic_roughness_texture = img
    mat.msfs_emissive_texture = img
    return mat


def add_colors(obj):
    """Two corner float colour attributes: Col (white, active) and Src (the second, read by Vertex Color)."""
    me = obj.data
    col = me.color_attributes.new('Col', 'FLOAT_COLOR', 'CORNER')
    col.data.foreach_set('color', np.ones(len(me.loops) * 4, np.float32))
    src = me.color_attributes.new('Src', 'FLOAT_COLOR', 'CORNER')
    vals = []
    for lp in me.loops:
        x, y, _z = me.vertices[lp.vertex_index].co
        u, v = x / 0.2 + 0.5, y / 0.2 + 0.5
        vals += [0.1 + 0.8 * u, 0.1 + 0.8 * v, 0.2 + 0.6 * u * v, 0.4 + 0.4 * u]
    src.data.foreach_set('color', np.array(vals, np.float32))
    me.color_attributes.active_color = me.color_attributes['Col']


def build():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    for coll in (bpy.data.meshes, bpy.data.materials, bpy.data.images):
        for x in list(coll):
            coll.remove(x)
    store._state.update(items={}, by_object={}, excluded={}, sets={}, refreshed=None, folder=None)
    queue.reset()
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    make_textures()
    scene = bpy.context.scene
    scene.frame_set(1)
    s = scene.fss_ao_bake
    s.distance, s.samples, s.threads, s.padding, s.curv_padding = 0.1, 16, 12, tb.PAD, tb.PAD
    tb.set_baker(s)
    s.output_folder = str(OUT)
    s.bake_ao, s.curvature, s.denoise = True, False, False
    s.bake_lo = s.bake_gi = True
    s.lo_density = '1'  # the LO master in the AO master's layout: From Master of LO compared with today's paths
    s.channel_samples = 16
    s.run_kind = 'REPLACE'
    set_a, set_b = set_material('SET_A', 'T1'), set_material('SET_B', 'T2')
    tb.plane('A', (0, 0, 0), set_a, 0, extra_mats={5: (set_b, 12)})
    for i, name in enumerate('BCDE'):
        tb.plane(name, (i + 1, 0, 0), set_a, i + 1)
    for name in 'ABCDE':
        add_colors(bpy.data.objects[name])
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND))


def set_source(name, g, kind, comp=None, tex=None, value=None):
    o = bpy.data.objects[name].fss_ao_bake
    setattr(o, f'v_{g}_source', kind)
    if comp is not None:
        setattr(o, f'v_{g}_comp', comp)
    if tex is not None:
        setattr(o, f'tex_file_{g}', PATHS[tex])
    if value is not None:
        setattr(o, f'{g}_value', value)


def run_tab(names, layer, tab='TO'):
    """Enqueue of the layer's tab with these objects selected, the queue run; the job's lines."""
    tb.select(names)
    why = panel.enqueue_problem(bpy.context, layer, tab)
    assert not why, (layer, tab, why)
    got = bpy.ops.fss.bake_enqueue(layer=layer, tab=tab, hidden=True)
    assert got == {'FINISHED'}, (layer, tab, got)
    job = queue.Q['jobs'][-1]
    queue.run(wait=True)
    assert job['state'] == queue.DONE, (queue.label(job), job['state'], job['lines'])
    tb.refresh()
    if tab == 'TO':
        snapshot(names, layer)
    return job


def stem_of(name):
    return store._state['by_object'][name]


def files_of(stems):
    """Every file of these masters in the bake folder (its undo folder and logs aside): {name: bytes}."""
    out = {}
    for p in FOLDER.iterdir():
        if p.is_file() and any(p.name.startswith(st + '.') for st in stems):
            out[p.name] = p.read_bytes()
    return out


def json_diff(a, b, path=''):
    """The paths at which two JSON values differ."""
    if isinstance(a, dict) and isinstance(b, dict):
        return [p for k in sorted(set(a) | set(b)) for p in (json_diff(a.get(k, '<none>'), b.get(k, '<none>'),
                                                                        f'{path}/{k}') if k in a and k in b else
                                                              [f'{path}/{k}'])]
    return [] if a == b else [path or '/']


def entries(stems):
    masters = store.read_index(str(FOLDER), use_cache=False).get('masters') or {}
    return {st: json.loads(json.dumps(masters.get(st))) for st in stems}


# ---------------------------------------------------------------------------------------------------------------------
# The sources read here (independently of the add-on)
# ---------------------------------------------------------------------------------------------------------------------

def bary(p, a, b, c):
    v0, v1, v2 = b - a, c - a, p - a
    den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    l1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
    l2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
    return np.stack([1 - l1 - l2, l1, l2], 1)


def bilinear(tex, uv):
    h, w = tex.shape[:2]
    x, y = uv[:, 0] * w - 0.5, uv[:, 1] * h - 0.5
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    xa, xb, ya, yb = x0 % w, (x0 + 1) % w, y0 % h, (y0 + 1) % h
    return (tex[ya, xa] * (1 - fx) * (1 - fy) + tex[ya, xb] * fx * (1 - fy) + tex[yb, xa] * (1 - fx) * fy
            + tex[yb, xb] * fx * fy)


def ev_of(name):
    obj = bpy.data.objects[name]
    ev = core.evaluated_triangles(obj, bpy.context.evaluated_depsgraph_get(), ['UVMap'])
    me = obj.data
    cols = np.empty(len(me.loops) * 4, np.float32)
    me.color_attributes['Src'].data.foreach_get('color', cols)
    return ev, cols.reshape(-1, 4).astype(np.float64)


def expect_fn(name, g, kind, comp=0, tex='T1', value=None):
    """fn(evaluated triangles (n,), weights (n, 3)) -> (n, C) the layer's values as stored (0..1)."""
    ev, cols = ev_of(name)
    C = len(KINDS[g])
    slots = [s.material.name for s in bpy.data.objects[name].material_slots]

    def fn(tri, w):
        if kind == 'CUSTOM':
            return np.full((len(tri), C), float(value))
        if kind == 'VERTEX_COLOR':
            c = np.einsum('nk,nkd->nd', w, cols[ev['loops'][tri]])
            if g in GREY:
                return np.clip(c[:, comp:comp + 1], 0, 1)
            c = np.clip(c[:, :3], 0, 1)
            return core.srgb_encode(c) if g in SRGB else c
        uv = np.einsum('nk,nkd->nd', w, ev['uv']['UVMap'][tri])
        out = np.zeros((len(tri), C))
        for t in set(ev['mat'][tri].tolist()):
            sel = ev['mat'][tri] == t
            name_t = tex if kind == 'TEXTURE_FILE' else ('T1' if slots[t] == 'SET_A' else 'T2')
            v = bilinear(TEX[name_t], uv[sel])
            if g in GREY:
                k = SLOT_COMP[g] if kind == 'TEXTURE_SLOT' else comp
                out[sel] = v[:, k:k + 1]
            else:
                out[sel] = v[:, :3]
        return np.clip(out, 0, 1)
    return fn


def master_vals(name, g):
    """A layer's master: (texels (n,) y, x, face, the images' values (n, C) uint16, map) on its filled texels."""
    kinds = KINDS[g]
    st = stem_of(name)
    m = core.load_master(str(FOLDER), st, kind=kinds[0])
    assert m is not None, (name, g)
    imgs = [m['image']] + [core.read_image(core.master_paths(str(FOLDER), st, k)[0]) for k in kinds[1:]]
    ys, xs = np.nonzero(m['filled'])
    return m, ys, xs, np.stack([img[ys, xs] for img in imgs], -1).astype(np.int64)


def check_master(name, g, fn):
    """Every filled texel of the layer's master against fn: (texels inside their triangle, their max step, texels
    outside (the skirt), their max step, skirt texels no skirt triangle covers). A skirt texel is what the bake sees
    there: the surface at the skirt's 3D point (its triangles from core.rebuild_layout of the stored layout, as a bake
    into a kept layout builds them; an open border edge's skirt is the face mirrored across it, build_master's P15);
    the source is read here at the texel centre's barycentric weights of the 3D point in its source triangle (of the
    skirt triangles covering the centre, the closest value)."""
    m, ys, xs, got = master_vals(name, g)
    t = m['face_map'][ys, xs]
    muv = np.asarray(m['muv'], np.float64)
    p = np.stack([xs + 0.5, ys + 0.5], -1)
    w = bary(p, muv[t, 0], muv[t, 1], muv[t, 2])
    inside = (w >= -1e-6).all(1)
    tri_src = np.asarray(m['tri_src'], np.int64)
    exp = np.round(np.clip(fn(tri_src[t], w), 0, 1) * 65535).astype(np.int64)
    d = np.abs(got - exp).max(axis=1)
    out = np.nonzero(~inside)[0]
    uncovered = 0
    if len(out):
        sk = skirt_of(name, g, m)
        best = np.full(len(out), np.iinfo(np.int64).max)
        su = sk['skirt_uv']
        for s in range(len(su)):
            ws = bary(p[out], su[s, 0][None], su[s, 1][None], su[s, 2][None])
            hit = np.nonzero((ws >= -1e-9).all(1))[0]
            if not len(hit):
                continue
            x3 = ws[hit] @ sk['skirt_pos'][s]  # the 3D point
            u = int(sk['skirt_src'][s])
            P = sk['pos'][sk['tris'][u]]
            e1, e2, q = P[1] - P[0], P[2] - P[0], x3 - P[0]
            G = np.array([[e1 @ e1, e1 @ e2], [e1 @ e2, e2 @ e2]])
            l12 = np.linalg.solve(G, np.stack([q @ e1, q @ e2]))
            wsrc = np.stack([1 - l12[0] - l12[1], l12[0], l12[1]], 1)
            er = np.round(np.clip(fn(np.full(len(hit), tri_src[u]), wsrc), 0, 1) * 65535).astype(np.int64)
            best[hit] = np.minimum(best[hit], np.abs(got[out[hit]] - er).max(axis=1))
        none = best == np.iinfo(np.int64).max
        uncovered = int(none.sum())
        d[out] = np.where(none, 0, best)
        # the composition's fill (compose_band): a texel no triangle's or skirt's centre covers takes its baked
        # neighbours' values (the image's outer rows and columns beyond the skirt); each such texel lies within the
        # range of the covered texels within 3 px (one step of slack)
        cov = np.zeros(m['filled'].shape, bool)
        cov[ys, xs] = True
        cov[ys[out[none]], xs[out[none]]] = False
        img = np.zeros(m['filled'].shape + (got.shape[1],), np.int64)
        img[ys, xs] = got
        H_, W_ = cov.shape
        for i in out[none]:
            y, x = ys[i], xs[i]
            ya, yb, xa, xb = max(0, y - 3), min(H_, y + 4), max(0, x - 3), min(W_, x + 4)
            nb = img[ya:yb, xa:xb][cov[ya:yb, xa:xb]]
            if not len(nb) or not ((got[i] >= nb.min(0) - 1) & (got[i] <= nb.max(0) + 1)).all():
                d[i] = 10 ** 6  # not a fill of its neighbours
    return (int(inside.sum()), int(d[inside].max(initial=0)), int((~inside).sum()), int(d[~inside].max(initial=0)),
            uncovered)  # uncovered: filled by the composition from their neighbours, within their range


def skirt_of(name, g, m):
    """The master's skirt as a bake into its kept layout builds it: core.rebuild_layout of the stored layout (its
    islands checked against the stored ones), with the triangles' positions as the runner shifts them."""
    obj = bpy.data.objects[name]
    ev = core.evaluated_triangles(obj, bpy.context.evaluated_depsgraph_get(), ['UVMap'])
    tri_src = np.asarray(m['tri_src'], np.int64)
    pos_w, _ = core.to_world(ev)
    used = np.unique(ev['tris'][tri_src])
    shift = (pos_w[used].min(axis=0) + pos_w[used].max(axis=0)) / 2
    pos, cn = core.to_world(ev, shift)
    tris = ev['tris'][tri_src]
    entry = store.read_index(str(FOLDER), use_cache=False)['masters'][stem_of(name)]
    lay = dict(m, density=float(m['density']))
    m2 = core.rebuild_layout(pos, tris, cn[tri_src], lay, core.recorded_layout(entry), seam=core.tri_seams(ev, tri_src))
    assert np.allclose(m2['muv'], m['muv'], atol=1e-6), (name, g, 'the rebuilt layout differs')
    return dict(skirt_uv=np.asarray(m2['skirt_uv'], np.float64), skirt_pos=np.asarray(m2['skirt_pos'], np.float64),
                skirt_src=np.asarray(m2['skirt_src'], np.int64), pos=pos, tris=tris)


# ---------------------------------------------------------------------------------------------------------------------
# FL 1: the sources
# ---------------------------------------------------------------------------------------------------------------------

FL1_CASES = {  # tab: [(object, layer, source, component, texture, value)]
    'AO': [('A', 'ao', 'TEXTURE_SLOT', None, None, None), ('B', 'ao', 'TEXTURE_FILE', 'R', 'T1', None),
           ('C', 'ao', 'VERTEX_COLOR', 'G', None, None), ('D', 'ao', 'CUSTOM', None, None, 0.3),
           ('E', 'ao', 'TEXTURE_FILE', 'B', 'T1', None)],
    'CURV': [('A', 'curv', 'TEXTURE_FILE', 'G', 'T1', None), ('B', 'curv', 'VERTEX_COLOR', 'B', None, None),
             ('C', 'curv', 'CUSTOM', None, None, 0.7), ('E', 'curv', 'TEXTURE_FILE', 'A', 'T1', None)],
    'LO': [('A', 'lo', 'TEXTURE_FILE', 'B', 'T1', None), ('A', 'gi', 'TEXTURE_FILE', None, 'T1', None),
           ('B', 'lo', 'VERTEX_COLOR', 'A', None, None), ('B', 'gi', 'VERTEX_COLOR', None, None, None)],
    'ALBEDO': [('A', 'albedo', 'TEXTURE_SLOT', None, None, None), ('B', 'albedo', 'TEXTURE_FILE', None, 'T1', None)],
    'ROUGH': [('A', 'rough', 'TEXTURE_SLOT', None, None, None), ('B', 'rough', 'TEXTURE_FILE', 'G', 'T1', None)],
    'METAL': [('A', 'metal', 'TEXTURE_SLOT', None, None, None), ('B', 'metal', 'TEXTURE_FILE', 'B', 'T1', None)],
    'EMIS': [('A', 'emis', 'TEXTURE_SLOT', None, None, None), ('B', 'emis', 'TEXTURE_FILE', None, 'T1', None)],
}
LEGACY = {('ao', 'VERTEX_COLOR')}  # Cycles bakes it (the runner's channel_item, as before): its own numbers


def test_sources():
    """FL 1: each source of each layer read right; the slot's master the same file's through Texture File."""
    build()
    out, worst = [], 0
    for tab, cases in FL1_CASES.items():
        for name, g, kind, comp, tex, value in cases:
            set_source(name, g, kind, comp, tex, value)
        names = sorted({c[0] for c in cases})
        t0 = time.time()
        run_tab(names, tab)
        for name, g, kind, comp, tex, value in cases:
            ci = 'RGBA'.index(comp) if comp else 0
            got = check_master(name, g, expect_fn(name, g, kind, ci, tex or 'T1', value))
            out.append((tab, name, g, kind, comp) + got)
            if (g, kind) not in LEGACY:
                worst = max(worst, got[1], got[3])
        print(f'  {tab}: {", ".join(f"{c[0]} {c[2]}" for c in cases)} in {time.time() - t0:.1f} s')
    for row in out:
        print('  {} {} {} {} {}: {} texels in triangles max {} step(s), {} outside max {} ({} of them filled by the '
              'composition from their neighbours)'.format(*row))
    RESULTS['fl1_sources'] = out
    bad = [r for r in out if (r[2], r[3]) not in LEGACY and max(r[6], r[8]) > 1]
    assert not bad, bad
    # the slot against the same file through Texture File (object B: T1 in every slot of SET_A)
    same = []
    for tab, g, comp in (('AO', 'ao', 'R'), ('ALBEDO', 'albedo', None), ('ROUGH', 'rough', 'G'),
                         ('METAL', 'metal', 'B'), ('EMIS', 'emis', None)):
        st = stem_of('B')
        set_source('B', g, 'TEXTURE_FILE', comp, 'T1')
        run_tab(['B'], tab)
        by_file = {k: Path(core.image_paths(str(FOLDER), st, k)[0]).read_bytes() for k in KINDS[g]}
        set_source('B', g, 'TEXTURE_SLOT')
        run_tab(['B'], tab)
        by_slot = {k: Path(core.image_paths(str(FOLDER), st, k)[0]).read_bytes() for k in KINDS[g]}
        same.append((g, by_file == by_slot, sum(len(v) for v in by_slot.values())))
    RESULTS['fl1_slot_vs_file'] = same
    assert all(s[1] for s in same), same
    legacy = [r for r in out if (r[2], r[3]) in LEGACY]
    fills = sum(r[9] for r in out if (r[2], r[3]) not in LEGACY)
    print(f'PASS: test_sources ({len(out)} layer sources, every texel a triangle or the skirt covers within {worst} '
          f'16-bit step(s) of the source read here, {fills} texels the composition fills from their neighbours within '
          f'their range (the AO from the vertex colour, baked by Cycles as before: '
          f'{", ".join(f"max {r[6]}/{r[8]}" for r in legacy)}); the slot byte for byte the file through Texture File '
          f'for {", ".join(s[0] for s in same)}; texture rows {RESULTS["texture_rows"]})')


# ---------------------------------------------------------------------------------------------------------------------
# FL 2: Blend with Master and Undo Blend
# ---------------------------------------------------------------------------------------------------------------------

BLEND_CASES = {  # tab: [(object, layer, source, component, texture, value)] the blended source; the master before: T2
    'AO': [('A', 'ao', 'TEXTURE_SLOT', None, None, None), ('B', 'ao', 'TEXTURE_FILE', 'R', 'T1', None),
           ('C', 'ao', 'VERTEX_COLOR', 'R', None, None), ('D', 'ao', 'CUSTOM', None, None, 0.3)],
    'CURV': [('A', 'curv', 'TEXTURE_FILE', 'G', 'T1', None), ('B', 'curv', 'VERTEX_COLOR', 'G', None, None),
             ('C', 'curv', 'CUSTOM', None, None, 0.6)],
    'LO': [('A', 'lo', 'TEXTURE_FILE', 'R', 'T1', None), ('A', 'gi', 'TEXTURE_FILE', None, 'T1', None),
           ('B', 'lo', 'VERTEX_COLOR', 'G', None, None), ('B', 'gi', 'VERTEX_COLOR', None, None, None)],
}
for _tab, _g, _v in (('ALBEDO', 'albedo', (0.5, 0.25, 0.75)), ('ROUGH', 'rough', 0.35), ('METAL', 'metal', 0.8),
                     ('EMIS', 'emis', (0.2, 0.6, 0.1))):
    BLEND_CASES[_tab] = [('A', _g, 'TEXTURE_SLOT', None, None, None), ('B', _g, 'TEXTURE_FILE', None, 'T1', None),
                         ('C', _g, 'VERTEX_COLOR', None, None, None), ('D', _g, 'CUSTOM', None, None, _v),
                         ('E', _g, 'MATERIAL', None, None, None)]
METHODS = ('LIGHTEST', 'DARKEST', 'MULTIPLY', 'AVERAGE')
WEIGHT = 0.3


def formula(mode, a, b, srgb):
    a, b = a / 65535.0, b / 65535.0
    if mode == 'LIGHTEST':
        r = np.maximum(a, b)
    elif mode == 'DARKEST':
        r = np.minimum(a, b)
    else:
        if srgb:
            a, b = core.srgb_decode(a), core.srgb_decode(b)
        r = a * b if mode == 'MULTIPLY' else a * (1 - WEIGHT) + b * WEIGHT
        if srgb:
            r = core.srgb_encode(r)
    return np.round(np.clip(r, 0, 1) * 65535).astype(np.int64)


def _set_all(cases, base):
    for name, g, kind, comp, tex, value in cases:
        if base:
            set_source(name, g, 'TEXTURE_FILE', None, 'T2')
        else:
            set_source(name, g, kind, comp, tex, value)


def _images(names, groups):
    out = {}
    for name in names:
        for g in groups:
            try:
                m, ys, xs, vals = master_vals(name, g)
            except AssertionError:
                continue
            out[(name, g)] = (m, ys, xs, vals)
    return out


def test_blend():
    """FL 2: each layer, method and source: the formula on the master before and the source; Undo Blend restores
    every file and the layer's records byte for byte."""
    build()
    scene = bpy.context.scene
    s = scene.fss_ao_bake
    rows, undo_rows = [], []
    for tab, cases in BLEND_CASES.items():
        names = sorted({c[0] for c in cases})
        groups = TAB_GROUPS[tab]
        s.run_kind = 'REPLACE'
        _set_all(cases, base=False)  # each source alone (Replace): what the blend mixes in
        run_tab(names, tab)
        src = _images(names, groups)
        _set_all(cases, base=True)  # the master before: T2 through Texture File
        run_tab(names, tab)
        before = _images(names, groups)
        stems = [stem_of(n) for n in names]
        files_before, entries_before = files_of(stems), entries(stems)
        _set_all(cases, base=False)
        for mode in METHODS:
            s.run_kind, s.blend_mode, s.blend_weight = 'BLEND', mode, WEIGHT
            job = run_tab(names, tab)
            assert job.get('to_blend'), job
            after = _images(names, groups)
            for name, g, kind, *_r in cases:
                m0, ys, xs, a = before[(name, g)]
                m1, ys1, xs1, n_ = after[(name, g)]
                b = src[(name, g)][3]
                assert np.array_equal(ys, ys1) and np.array_equal(xs, xs1), (tab, name, g, 'the map changed')
                assert np.array_equal(src[(name, g)][1], ys), (tab, name, g, "the source's map differs")
                exp = formula(mode, a, b, g in SRGB)
                d = int(np.abs(n_ - exp).max())
                rows.append((tab, mode, name, g, kind, len(ys), d))
            s.run_kind = 'REPLACE'
            tb.select(names)
            got = bpy.ops.fss.ao_blend_undo()
            assert got == {'FINISHED'}, (tab, mode, got)
            files_now, entries_now = files_of(stems), entries(stems)
            same_files = files_now == files_before
            diff = sorted(set(files_now) ^ set(files_before)) + sorted(
                k for k in set(files_now) & set(files_before) if files_now[k] != files_before[k])
            same_entries = entries_now == entries_before
            entry_diff = json_diff(entries_before, entries_now)
            undo_rows.append((tab, mode, len(files_now), same_files, diff[:4], same_entries, entry_diff[:6]))
            print(f'  {tab} {mode}: blend max {max(r[6] for r in rows if r[0] == tab and r[1] == mode)} step(s); '
                  f'Undo: {len(files_now)} files {"the same" if same_files else diff[:4]}, records '
                  f'{"the same" if same_entries else entry_diff[:6]}')
    RESULTS['fl2_blend'] = rows
    RESULTS['fl2_undo'] = undo_rows
    bad = [r for r in rows if r[6] > 1]
    assert not bad, bad
    bad = [r for r in undo_rows if not (r[3] and r[5])]
    assert not bad, bad
    print(f'PASS: test_blend ({len(rows)} layer, method and source cases, every filled texel within '
          f'{max(r[6] for r in rows)} 16-bit step(s) of the formula; {len(undo_rows)} Undo Blends gave every file '
          f'byte for byte and the records back)')


# ---------------------------------------------------------------------------------------------------------------------
# FL 3: From Master of LO and GI
# ---------------------------------------------------------------------------------------------------------------------

def _png(path):
    vals, _bits, _ct = core.read_png(str(path))
    return vals if vals.ndim == 3 else vals[:, :, None]


def _attr(name):
    me = bpy.data.objects[name].data
    a = me.color_attributes['Src']
    c = np.empty(len(me.loops) * 4, np.float32)
    a.data.foreach_get('color', c)
    return c.reshape(-1, 4)


def _reset_attr(name):
    me = bpy.data.objects[name].data
    me.color_attributes['Src'].data.foreach_set('color', np.full(len(me.loops) * 4, 0.5, np.float32))


def test_from_master():
    """FL 3: LO and GI into the texture set's file and into the vertex colour, as today's Apply and Fetch write the
    same values (AO, Roughness and Metal masters of the same texture components)."""
    build()
    scene = bpy.context.scene
    s = scene.fss_ao_bake
    st = bpy.context.window_manager.fss_bake_panel
    names = ['B', 'D']  # two objects of SET_A
    for n in names:
        set_source(n, 'ao', 'TEXTURE_FILE', 'R', 'T1')
        set_source(n, 'rough', 'TEXTURE_FILE', 'G', 'T1')
        set_source(n, 'metal', 'TEXTURE_FILE', 'B', 'T1')
        set_source(n, 'lo', 'TEXTURE_FILE', 'G', 'T1')
        set_source(n, 'gi', 'TEXTURE_FILE', None, 'T1')
    for tab in ('AO', 'ROUGH', 'METAL', 'LO'):
        run_tab(names, tab)
    # the LO layout at LO Density 1/1 is the master's: the LO master holds the Roughness master's values
    same_layout = []
    for n in names:
        m_ao = core.load_master(str(FOLDER), stem_of(n), kind='rough')
        m_lo = core.load_master(str(FOLDER), stem_of(n), kind='lo')
        same_layout.append(bool(np.array_equal(m_ao['muv'], m_lo['muv']) and np.array_equal(m_ao['filled'],
                                                                                              m_lo['filled'])))
        lo_vs_rough = int(np.abs(m_ao['image'].astype(np.int64) - m_lo['image']).max())
        same_layout.append(lo_vs_rough)
    RESULTS['fl3_layout'] = same_layout
    # into the files: Roughness, Metal (today's Apply, the separate files) and LO, GI (new)
    for layer in ('ROUGH', 'METAL', 'LO'):
        setattr(st, f'into_{layer}', 'TEXTURE')
        run_tab(names, layer, 'FROM')
    files = sorted(p.name for p in OUT.rglob('*.png'))
    RESULTS['fl3_files'] = files
    rough, metal = _png(OUT / 'SET_A.roughness.png'), _png(OUT / 'SET_A.metal.png')
    lo, gi = _png(OUT / 'SET_A.lo.png'), _png(OUT / 'SET_A.gi.png')
    assert lo.shape[2] == 1 and gi.shape[2] == 3, (lo.shape, gi.shape)
    written = (rough[:, :, 0] != 0) | (metal[:, :, 0] != 0)  # the new separate files of roughness and metal are 0
    d_lo = int(np.abs(lo[:, :, 0].astype(np.int64) - rough[:, :, 0])[written].max())
    d_gi_g = int(np.abs(gi[:, :, 1].astype(np.int64) - rough[:, :, 0])[written].max())
    d_gi_b = int(np.abs(gi[:, :, 2].astype(np.int64) - metal[:, :, 0])[written].max())
    white = int(((lo[:, :, 0] == 65535) & ~written).sum())
    # every object of the set in the file: its faces' texels written
    W, H = lo.shape[1], lo.shape[0]
    cover = {}
    for n in names:
        mask = tb.faces_mask(n, W, H)
        cover[n] = (int(mask.sum()), int((lo[:, :, 0][mask] != 65535).sum()), int((gi[:, :, 0][mask] != 65535).sum()))
    RESULTS['fl3_file'] = dict(lo_vs_rough=d_lo, gi_g_vs_rough=d_gi_g, gi_b_vs_metal=d_gi_b, written=int(written.sum()),
                               white_elsewhere=white, cover=cover)
    print(f'  files {files}; LO against Roughness max {d_lo}, GI green {d_gi_g}, GI blue {d_gi_b} '
          f'(of {int(written.sum())} written texels); cover {cover}')
    # into the vertex colour: today's Fetch of the ORM (AO red, Roughness green, Metal blue) against LO and GI
    fetched = {}
    st.into_AO = 'VERTEX'
    st.into_LO = 'VERTEX'
    for n in names:
        _reset_attr(n)
    run_tab(names, 'AO', 'FROM')  # ORM
    orm = {n: _attr(n).copy() for n in names}
    s.bake_gi = False
    for n in names:
        _reset_attr(n)
    run_tab(names, 'LO', 'FROM')  # LO into its component (G)
    lo_v = {n: _attr(n).copy() for n in names}
    s.bake_lo, s.bake_gi = False, True
    for n in names:
        _reset_attr(n)
    run_tab(names, 'LO', 'FROM')  # GI into RGB
    gi_v = {n: _attr(n).copy() for n in names}
    s.bake_lo = True
    for n in names:
        fetched[n] = dict(lo_g_vs_rough=bool(np.array_equal(lo_v[n][:, 1], orm[n][:, 1])),
                          lo_others_kept=bool(np.all(lo_v[n][:, [0, 2]] == 0.5)),
                          gi_vs_orm=bool(np.array_equal(gi_v[n][:, :3], orm[n][:, :3])),
                          max_lo=float(np.abs(lo_v[n][:, 1] - orm[n][:, 1]).max()),
                          max_gi=float(np.abs(gi_v[n][:, :3] - orm[n][:, :3]).max()))
    RESULTS['fl3_vertex'] = fetched
    print(f'  vertex colour: {fetched}')
    assert all(x is True for x in same_layout[0::2]) and max(same_layout[1::2]) == 0, same_layout
    assert d_lo == 0 and d_gi_g == 0 and d_gi_b == 0, RESULTS['fl3_file']
    assert all(c[1] == c[0] and c[2] == c[0] for c in cover.values()), cover
    assert all(f['lo_g_vs_rough'] and f['gi_vs_orm'] and f['lo_others_kept'] for f in fetched.values()), fetched
    print(f'PASS: test_from_master (LO and GI files byte for byte the Roughness and Metal files on the '
          f'{int(written.sum())} written texels, white elsewhere ({white}); every face texel of B and D in them; the '
          f'vertex colour: LO green and GI RGB equal to the ORM Fetch, float for float)')


# ---------------------------------------------------------------------------------------------------------------------
# FL 5: the panels draw
# ---------------------------------------------------------------------------------------------------------------------

def test_draw():
    """FL 5: each new source and target chosen, the panels drawn through their classes without an error and without
    writing."""
    build()
    tb.refresh()
    st = bpy.context.window_manager.fss_bake_panel
    cases = []

    def case(label):
        before = tp._stored()
        got = tp.draw_all()
        after = tp._stored()
        assert before == after, (label, 'a draw wrote')
        cases.append((label, sum(len(c) for c in got.values())))

    a = bpy.data.objects['A']
    sources = dict(ao=('TEXTURE_SLOT', 'TEXTURE_FILE', 'VERTEX_COLOR', 'CUSTOM'),
                   curv=('TEXTURE_FILE', 'VERTEX_COLOR', 'CUSTOM'), lo=('TEXTURE_FILE', 'VERTEX_COLOR'),
                   gi=('TEXTURE_FILE', 'VERTEX_COLOR'), albedo=('TEXTURE_SLOT', 'TEXTURE_FILE'),
                   rough=('TEXTURE_SLOT', 'TEXTURE_FILE'), metal=('TEXTURE_SLOT', 'TEXTURE_FILE'),
                   emis=('TEXTURE_SLOT', 'TEXTURE_FILE'))
    layer_of = dict(ao='AO', curv='CURV', lo='LO', gi='LO', albedo='ALBEDO', rough='ROUGH', metal='METAL', emis='EMIS')
    for g, kinds in sources.items():
        setattr(st, f'tab_{layer_of[g]}', 'TO')
        for kind in kinds:
            for path in (None, PATHS['T1']):  # without a file chosen (greyed, its reason) and with one
                tb.select(['A', 'B'])
                set_source('A', g, kind)
                setattr(a.fss_ao_bake, f'tex_file_{g}', path or '')
                case(f'{g} {kind}' + (' with its file' if path else ''))
                if kind not in ('TEXTURE_FILE',):
                    break
    for into in ('TEXTURE', 'VERTEX'):
        st.tab_LO, st.into_LO = 'FROM', into
        for lo, gi in ((True, False), (False, True), (True, True)):
            bpy.context.scene.fss_ao_bake.bake_lo, bpy.context.scene.fss_ao_bake.bake_gi = lo, gi
            case(f'LO From Master into {into}, LO {lo} GI {gi}')
    # Default Settings with each new source
    s = bpy.context.scene.fss_ao_bake
    for key, kinds in (('ao_source', sources['ao']), ('curv_source', sources['curv']), ('lo_source', sources['lo'])):
        for kind in kinds:
            setattr(s, key, kind)
            case(f'Default Settings {key} {kind}')
    RESULTS['fl5_draw'] = len(cases)
    print(f'PASS: test_draw ({len(cases)} cases drawn without an error and without writing)')


def test_source_grades():
    """Bake panel journal decision 59: a layer To Master writes from a source was made by another tool, so no bake
    setting makes it stale. C's curvature and LO and GI from T1 (no AO master), D's AO from T1: up to date after
    Curvature Width, the LO settings (but LO Density, its layout), Flatten LO, Max Distance and Denoise change; E's
    curvature baked from its AO (the control) goes Width Changed. A face deleted from C: its layers stale."""
    keep = REF['mode']
    REF['mode'] = None  # jobs added after the 0.192.0 reference was recorded
    try:
        _test_source_grades()
    finally:
        REF['mode'] = keep


def _test_source_grades():
    import bmesh
    build()
    s = bpy.context.scene.fss_ao_bake

    def item(name):
        return store._state['items'][stem_of(name)]

    def grades():
        tb.refresh()
        c, d, e = item('C'), item('D'), item('E')
        return dict(C_curv=c['cm_grade'], C_lo=dict(c.get('lo_grades') or {}), D_ao=d['grade'], D_dn=d['dn_grade'],
                    E_curv=e['cm_grade'])
    set_source('C', 'curv', 'TEXTURE_FILE', 'G', 'T1')
    run_tab(['C'], 'CURV')
    set_source('C', 'lo', 'TEXTURE_FILE', 'R', 'T1')
    set_source('C', 'gi', 'TEXTURE_FILE', None, 'T1')
    run_tab(['C'], 'LO')
    set_source('D', 'ao', 'TEXTURE_FILE', 'R', 'T1')
    run_tab(['D'], 'AO')
    run_tab(['E'], 'AO', 'BAKE')
    run_tab(['E'], 'CURV', 'BAKE')
    up = dict(C_curv='UP_TO_DATE', C_lo=dict(lo='UP_TO_DATE', gi='UP_TO_DATE'), D_ao='UP_TO_DATE',
              D_dn='UP_TO_DATE', E_curv='UP_TO_DATE')
    before = grades()
    assert before == up, before
    keep = dict(curv_width=s.curv_width, lo_samples=s.lo_samples, lo_bounces=s.lo_bounces, distance=s.distance,
                denoise=s.denoise)
    s.curv_width, s.lo_samples, s.lo_bounces = s.curv_width * 2, s.lo_samples * 2, s.lo_bounces + 1
    s.distance, s.denoise = s.distance * 2, True
    bpy.data.objects['C'].fss_ao_bake.lo_flatten = 'ON'
    changed = grades()
    assert changed == dict(up, E_curv='WIDTH'), changed
    for k, v in keep.items():
        setattr(s, k, v)
    bpy.data.objects['C'].fss_ao_bake.lo_flatten = 'DEFAULT'
    # the LO master's layout: a new LO layout is wanted; bake panel decision 62 (hand-off 7): LO's own layout settings
    # changed make it Layout Changed (not stale), as the AO's do
    s.lo_density = '2'
    lo_g = grades()['C_lo']
    panel = sys.modules['fss_blender_tools.ao_bake_panel']
    density = {k: panel.layer_state(item('C'), k) for k in ('LO', 'GI')}
    assert lo_g == dict(lo='UP_TO_DATE', gi='UP_TO_DATE') and density == dict(LO='LAYOUT', GI='LAYOUT'), (lo_g,
                                                                                                         density)
    s.lo_density = '1'
    me = bpy.data.objects['C'].data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.faces[0]], context='FACES')
    bm.to_mesh(me)
    bm.free()
    mesh = grades()
    # decision 62: the curvature in its own layout, graded by its own mesh (no AO master needed)
    assert mesh['C_curv'] == 'MESH' and set(mesh['C_lo'].values()) == {'MESH'}, mesh
    RESULTS['source_grades'] = dict(before=before, changed=changed, density=density, mesh=mesh)
    print(f'PASS: test_source_grades (from a texture: curvature, LO, GI and AO up to date after Curvature Width, LO '
          f'Samples, Bounces, Flatten LO, Max Distance and Denoise changed; the baked curvature {changed["E_curv"]}; '
          f'LO Density: {density["LO"]}; a face deleted: curvature {mesh["C_curv"]}, LO {mesh["C_lo"]["lo"]})')


WRITE_REFERENCE = HERE / 'data' / 'write_row_reference.json'  # 0.195.0's files (recorded from tests/_work/old_195)
WRITE = {}  # hand-off 6: write_ref=<json> (record the Write row's files) or write_cmp=<json> (compare with them)


def _apply_whole_set(mat, layer):
    """0.195.0's Apply of the whole texture set (no Write row then): apply_steps with no objects, the layer alone."""
    s = bpy.context.scene.fss_ao_bake
    keep = {k: getattr(s, k) for k in dir(s) if k.startswith('apply_') and isinstance(getattr(s, k), bool)}
    try:
        for k in keep:
            setattr(s, k, False)
        s.apply_ao, s.apply_albedo = layer == 'AO', layer == 'ALBEDO'
        gen = sys.modules['fss_blender_tools.ao_bake_apply'].apply_steps(bpy.context, [mat], None)
        while True:
            try:
                next(gen)
            except StopIteration as stop:
                reps = stop.value
                break
        assert not any(r.get('error') for r in reps), reps
    finally:
        for k, v in keep.items():
            setattr(s, k, v)


def test_write_row():
    """Hand-off 6, finish line 5 (decision 60) for AO into the ORM texture and Albedo into the Base Color texture (T1,
    in place), object B selected: Write Selected Objects Only and All Objects Sharing the Material. Each file's SHA-256
    is recorded (write_ref=) or compared (write_cmp=) with 0.195.0's (run from tests/_work/old_195, an archive of
    7ef721c, by this test): there Selected is the queued From Master, All the Apply of the whole set."""
    build()
    mode, REF['mode'] = REF['mode'], None  # its To Master jobs only make the masters (not 0.192.0's cases)
    try:
        for n in 'ABCDE':
            set_source(n, 'ao', 'TEXTURE_FILE', 'R', 'T2')
            set_source(n, 'albedo', 'TEXTURE_FILE', None, 'T2')
        run_tab(list('ABCDE'), 'AO')
        run_tab(list('ABCDE'), 'ALBEDO')
    finally:
        REF['mode'] = mode
    mat = bpy.data.materials['SET_A']
    a = mat.fss_ao_apply
    a.target, a.albedo_target = 'ORM', 'SLOT'
    st = bpy.context.window_manager.fss_bake_panel  # into the texture set (an earlier test may leave Vertex Color)
    st.into_AO = st.into_ALBEDO = 'TEXTURE'
    pristine = WORK / 'T1.pristine.png'
    shutil.copy2(PATHS['T1'], pristine)
    before = core.read_png(str(pristine))[0]
    has_write = hasattr(a, 'write')
    out = {}
    for layer in ('AO', 'ALBEDO'):
        for how in ('SELECTED', 'ALL'):
            shutil.copy2(pristine, PATHS['T1'])
            if has_write:
                a.write = how
                run_tab(['B'], layer, 'FROM')
            elif how == 'SELECTED':
                run_tab(['B'], layer, 'FROM')
            else:
                _apply_whole_set(mat, layer)
            data = Path(PATHS['T1']).read_bytes()
            vals = core.read_png(PATHS['T1'])[0]
            out[f'{layer} {how}'] = dict(sha256=hashlib.sha256(data).hexdigest(),
                                         changed_px=int((vals != before).any(axis=2).sum()))
    shutil.copy2(pristine, PATHS['T1'])
    RESULTS['write_row'] = out
    if WRITE.get('ref'):
        Path(WRITE['ref']).write_text(json.dumps(out, indent=1, sort_keys=True) + '\n', encoding='utf-8')
        print(f"RECORDED: the Write row's files into {WRITE['ref']}")
    if WRITE.get('cmp'):
        old = json.loads(Path(WRITE['cmp']).read_text(encoding='utf-8'))
        old = old.get('files', old)
        bad = {k: (old.get(k), v) for k, v in out.items() if (old.get(k) or {}).get('sha256') != v['sha256']}
        RESULTS['write_row_vs_0_195_0'] = dict(compared=len(out), differ=bad)
        assert not bad, bad
    sel, whole = out['AO SELECTED']['changed_px'], out['AO ALL']['changed_px']
    assert 0 < sel < whole, out
    print(f'PASS: test_write_row ({json.dumps(out)}; '
          + ('equal to 0.195.0' if WRITE.get('cmp') else 'not compared') + ')')


TESTS = [test_sources, test_blend, test_from_master, test_draw, test_source_grades, test_write_row]


def main():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    only = next((a[5:].split(',') for a in args if a.startswith('only=')), None)
    keep_going = any(a == 'keep_going=1' for a in args)
    WRITE.update(ref=next((a[10:] for a in args if a.startswith('write_ref=')), None),
                 cmp=next((a[10:] for a in args if a.startswith('write_cmp=')), None))
    if WRITE['ref'] is None and WRITE['cmp'] is None and WRITE_REFERENCE.is_file():
        WRITE['cmp'] = str(WRITE_REFERENCE)
    if any(a == 'record=1' for a in args):
        REF['mode'] = 'record'
        if REF_ARRAYS.exists():
            shutil.rmtree(REF_ARRAYS)
    elif REFERENCE.is_file():
        REF['mode'] = 'compare'
        REF['cases'] = json.loads(REFERENCE.read_text(encoding='utf-8'))['jobs']
    t0 = time.time()
    failed = []
    for fn in TESTS:
        if only and fn.__name__ not in only:
            continue
        REF['test'] = fn.__name__
        try:
            fn()
        except Exception:
            traceback.print_exc()
            print(f'FAIL: {fn.__name__}')
            failed.append(fn.__name__)
            if not keep_going:
                break
    if REF['mode'] == 'record':
        REFERENCE.write_text(json.dumps(dict(
            about='Hand-off 3c of the bake panel journal: the masters of every To Master job of test_bake_paths.py as '
                  "0.192.0's Python wrote them (job: object.image: [W, H, SHA-256 of the 16-bit texels, row 0 the "
                  'bottom])', jobs=REF['got']), indent=1, sort_keys=True) + '\n', encoding='utf-8')
        print(f"RECORDED: {len(REF['got'])} jobs, {sum(len(v) for v in REF['got'].values())} images into {REFERENCE}")
    elif REF['mode'] == 'compare':
        summ = reference_summary()
        RESULTS['reference'] = summ
        print(f"REFERENCE: {summ['jobs']} jobs, {summ['images']} images, {summ['texels']} texels compared; "
              f"{len(summ['differ'])} images differ; jobs not recorded {summ['jobs_not_recorded']}; recorded images "
              f"not written {summ['images_not_written']}")
        for row in summ['differ'][:40]:
            print('  DIFFERS:', row)
        if summ['differ'] or summ['jobs_not_recorded'] or summ['images_not_written']:
            failed.append('reference')
    print('RESULTS: ' + json.dumps(RESULTS, default=str))
    if failed:
        print(f'FAILED: {failed}')
        sys.exit(1)
    print(f'ALL BAKE PATH TESTS PASSED ({time.time() - t0:.1f} s)')


if __name__ == '__main__':
    main()
