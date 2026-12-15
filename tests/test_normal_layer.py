"""The Normal layer (bake-panel redesign journal 20261209.bake-panel-redesign.md, hand-off 6: decisions 11, 42, 43, 59,
60, 61): To Master from Texture Slot, Texture File, Material and Mesh, the object-space float32 master, From Master
into a Separate File or the texture set's normal slot in tangent or object space, Write (Selected Objects Only, All
Objects Sharing the Material), the grades, the panels.

A synthetic scene of its own in tests/_work/normal_layer/: the texture set NM_SET (a material reading a 64 x 64 16-bit
tangent-space normal map in the DirectX convention: Image Texture, green inverted as the exporter's "Invert Y" curve,
Normal Map node on UVMap, Principled BSDF), and three objects of it: NP a flat grid, NC a grid bent into an arc
(smooth), NR two quads whose UV islands are rotated by 90 degrees and mirrored (a negative bitangent sign). Each job
runs through the panel's Enqueue and the queue in hidden second Blenders. The Cycles references are baked here, in
this Blender (one sample, margin 0): object space onto the master's layout (a copy of the object whose active UV map
is the master's), tangent space (green down) and object space onto UVMap.

Finish lines (the hand-off's):
1. To Master from Texture File against Cycles' object-space bake: every component within 1/255 on the master's texels
   whose centre lies in its face and whose bilinear footprint in the source map lies in that face (the others counted);
2. From Master, Separate File, Tangent and Object, against Cycles' tangent and object bakes onto UVMap, within 1/255
   on the target's texels whose centre and whose bilinear footprint in the master lie in one face;
3. Material within 1/255 of Texture File (the same texels); Mesh within 1e-5 of the corner normals interpolated at the
   texel centres; Texture Slot bit for bit the master of the same file through Texture File;
4. the master file read back bit for bit at 1, 12 and all threads (its size reported);
5. Write into the normal slot: Selected Objects Only changes only the texels the selected object owns (with its
   padding), All Objects Sharing the Material writes every object's;
6. the grades: up to date after the bake settings change, Mesh Changed after a face is deleted;
9. the panels draw with Normal in every tab and the Write row, without writing.

    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b
        --factory-startup --python tests\\test_normal_layer.py [-- only=test_texture_file] [-- keep_going=1]
"""
import json
import math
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
apply_mod = sys.modules['fss_blender_tools.ao_bake_apply']
WORK = tb.REPO_ROOT / 'tests' / '_work' / 'normal_layer'
BLEND = WORK / 'normal.blend'
FOLDER = WORK / 'normal.bake'
OUT = WORK / 'out'
N = 256  # texels of the source normal map (a 2 x 2 bilinear footprint fits NC's faces)
TOL = 1.0 / 255.0
OBJECTS = ('NP', 'NC', 'NR')
RESULTS = {}
MAPS = {}  # the masters kept between tests: (source, object) -> (H, W, 3) float32


# ---------------------------------------------------------------------------------------------------------------------
# Scene
# ---------------------------------------------------------------------------------------------------------------------

def gl_normal(u, v):
    """The synthetic tangent-space normal (OpenGL: y up) at UV u, v."""
    n = np.stack([0.35 * np.sin(2 * math.pi * 2 * u), 0.3 * np.cos(2 * math.pi * 1.5 * v + 0.4),
                  np.ones_like(u)], -1)
    return n / np.linalg.norm(n, axis=-1, keepdims=True)


def make_map(path, flat=False):
    """A 16-bit RGB normal map in the DirectX convention (green down: stored 0.5 - 0.5 y)."""
    x = (np.arange(N) + 0.5) / N
    U, V = np.meshgrid(x, x)
    n = np.zeros(U.shape + (3,)) + (0, 0, 1) if flat else gl_normal(U, V)
    rgb = np.stack([0.5 + 0.5 * n[..., 0], 0.5 - 0.5 * n[..., 1], 0.5 + 0.5 * n[..., 2]], -1)
    return tb.write_png(path, np.round(rgb * 65535).astype(np.int64))


def node_material(name, path):
    """NM_SET: the map through the exporter's Invert Y (green 1 - g) into a Normal Map node on UVMap."""
    mat = tb.material(name)
    img = bpy.data.images.load(path, check_existing=True)
    img.colorspace_settings.name = 'Non-Color'
    mat.msfs_normal_texture = img
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = img
    tex.interpolation = 'Linear'
    curve = nt.nodes.new('ShaderNodeRGBCurve')
    g = curve.mapping.curves[1]
    g.points[0].location = (0.0, 1.0)
    g.points[1].location = (1.0, 0.0)
    curve.mapping.update()
    nmap = nt.nodes.new('ShaderNodeNormalMap')
    nmap.space = 'TANGENT'
    nmap.uv_map = 'UVMap'
    nt.links.new(tex.outputs['Color'], curve.inputs['Color'])
    nt.links.new(curve.outputs['Color'], nmap.inputs['Color'])
    nt.links.new(nmap.outputs['Normal'], bsdf.inputs['Normal'])
    nt.links.new(bsdf.outputs[0], out.inputs[0])
    return mat


def grid(name, mat, cell, n, bend=0.0, size=0.2):
    """An n x n grid (a plane, or bent about the y axis into an arc of `bend` radians), smooth, UVs in a cell."""
    verts, faces = [], []
    for j in range(n + 1):
        for i in range(n + 1):
            x = (i / n - 0.5) * size
            if bend:
                r = size / bend
                a = x / r
                verts.append((r * math.sin(a), (j / n - 0.5) * size, r * (1 - math.cos(a))))
            else:
                verts.append((x, (j / n - 0.5) * size, 0.0))
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            faces.append((a, a + 1, a + n + 2, a + n + 1))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.materials.append(mat)
    uv = me.uv_layers.new(name='UVMap')
    for poly in me.polygons:
        for li in poly.loop_indices:
            vi = me.loops[li].vertex_index
            uv.data[li].uv = tb.cell_uv(cell, (vi % (n + 1)) / n, (vi // (n + 1)) / n)
    me.shade_smooth()
    return tb.link(bpy.data.objects.new(name, me))


def turned(name, mat):
    """Two quads side by side (one mesh, a fold of 30 degrees between them); the first's UV island turned by 90
    degrees in cell 2, the second's mirrored in u in cell 3 (its bitangent sign negative)."""
    s = 0.1
    c, z = s * math.cos(math.radians(30)), s * math.sin(math.radians(30))
    verts = [(-s, -s, 0), (0, -s, 0), (0, s, 0), (-s, s, 0), (c, -s, z), (c, s, z)]
    faces = [(0, 1, 2, 3), (1, 4, 5, 2)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.materials.append(mat)
    uv = me.uv_layers.new(name='UVMap')
    corners = [(0, 0), (1, 0), (1, 1), (0, 1)]
    for f, poly in enumerate(me.polygons):
        for k, li in enumerate(poly.loop_indices):
            u, v = corners[k]
            if f == 0:
                u, v = v, 1 - u  # turned by 90 degrees
                uv.data[li].uv = tb.cell_uv(2, u, v)
            else:
                uv.data[li].uv = tb.cell_uv(3, 1 - u, v)  # mirrored
    me.shade_smooth()
    return tb.link(bpy.data.objects.new(name, me))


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
    scene = bpy.context.scene
    scene.frame_set(1)
    scene.render.engine = 'CYCLES'
    s = scene.fss_ao_bake
    s.distance, s.samples, s.threads, s.padding, s.normal_padding = 0.1, 16, 12, tb.PAD, tb.PAD
    tb.set_baker(s)
    s.output_folder = str(OUT)
    s.run_kind = 'REPLACE'
    MAPS['path'] = make_map(WORK / 'N.png')
    mat = node_material('NM_SET', MAPS['path'])
    grid('NP', mat, 0, 4)
    grid('NC', mat, 1, 8, bend=1.2).location = (1, 0, 0)
    turned('NR', mat).location = (2, 0, 0)
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND))
    tb.refresh()


def set_source(name, kind, space='TANGENT', path=None):
    o = bpy.data.objects[name].fss_ao_bake
    o.v_normal_source = kind
    o.v_normal_map_space = space
    o.tex_file_normal = path or ''


def run_tab(names, layer='NORMAL', tab='TO'):
    tb.select(list(names))
    why = panel.enqueue_problem(bpy.context, layer, tab)
    assert not why, (layer, tab, why)
    got = bpy.ops.fss.bake_enqueue(layer=layer, tab=tab, hidden=True)
    assert got == {'FINISHED'}, (layer, tab, got)
    job = queue.Q['jobs'][-1]
    queue.run(wait=True)
    assert job['state'] == queue.DONE, (queue.label(job), job['state'], job['lines'])
    tb.refresh()
    return job


def stem_of(name):
    return store._state['by_object'][name]


def master(name, threads=None):
    """(normals (H, W, 3) float32 row 0 the bottom, the layout: muv, tri_src, codes (H, W))."""
    st = stem_of(name)
    nat = core.native_copy()
    vals = nat.normal_read(core.normal_path(str(FOLDER), st), threads=threads)
    _img, mp, npz = core.master_paths(str(FOLDER), st, 'normal')  # decision 62: its own layout
    with np.load(npz) as z:
        lay = core._layout(z)
    mW, mH, rows = core.map_rows(mp)
    code = np.empty((mH, mW), np.int32)
    y = 0
    for block in rows:
        n = block.shape[0]
        code[mH - y - n:mH - y] = block[::-1]
        y += n
    lay['codes'] = code
    return vals, lay


def bary(p, a, b, c):
    v0, v1, v2 = b - a, c - a, p - a
    den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    l1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
    l2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
    return np.stack([1 - l1 - l2, l1, l2], 1)


def inside(w, eps=1e-9):
    return (w >= -eps).all(axis=1)


def footprint_in(tri_uv, uv, size):
    """The bilinear footprint (the 2 x 2 texel centres around uv, at texel centres (i + 0.5) / size) lies in the
    triangle tri_uv (n, 3, 2) (uv 0..1 or px with size 1)."""
    x, y = uv[:, 0] * size - 0.5, uv[:, 1] * size - 0.5
    x0, y0 = np.floor(x), np.floor(y)
    ok = np.ones(len(uv), bool)
    for dx in (0, 1):
        for dy in (0, 1):
            c = np.stack([(x0 + dx + 0.5) / size, (y0 + dy + 0.5) / size], -1)
            ok &= inside(bary(c, tri_uv[:, 0], tri_uv[:, 1], tri_uv[:, 2]))
    return ok


def master_texels(name, vals, lay):
    """The master's texels whose centre lies in their face: (ys, xs, master triangle, weights, evaluated triangle)."""
    code = lay['codes']
    filled = (code & 1) == 1
    face = (code >> 1) - 1
    ys, xs = np.nonzero(filled & (face >= 0))
    t = face[ys, xs]
    muv = np.asarray(lay['muv'], np.float64).reshape(-1, 3, 2)
    p = np.stack([xs + 0.5, ys + 0.5], -1)
    w = bary(p, muv[t, 0], muv[t, 1], muv[t, 2])
    ok = inside(w)
    return ys[ok], xs[ok], t[ok], w[ok], np.asarray(lay['tri_src'], np.int64)[t[ok]]


# ---------------------------------------------------------------------------------------------------------------------
# Cycles references, baked in this Blender
# ---------------------------------------------------------------------------------------------------------------------

def cycles_bake(obj, img, space, normal_g='POS_Y'):
    """A Cycles Normal bake (one sample, margin 0) of obj's material into img, cleared to -1; (h, w, 4) float32."""
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 1
    scene.cycles.device = 'CPU'
    w, h = img.size
    px = np.full(w * h * 4, -1.0, np.float32)
    px[3::4] = 1.0
    img.pixels.foreach_set(px)
    mats, was = [], [sl.material for sl in obj.material_slots]
    for sl in obj.material_slots:
        m = sl.material.copy()
        tex = m.node_tree.nodes.new('ShaderNodeTexImage')
        tex.image = img
        m.node_tree.nodes.active = tex
        sl.material = m
        mats.append(m)
    for o in bpy.context.view_layer.objects:
        o.select_set(o == obj)
    bpy.context.view_layer.objects.active = obj
    try:
        bpy.ops.object.bake(type='NORMAL', normal_space=space, normal_r='POS_X', normal_g=normal_g,
                            normal_b='POS_Z', margin=0, use_clear=False, use_selected_to_active=False,
                            target='IMAGE_TEXTURES')
    finally:
        for sl, m in zip(obj.material_slots, was):
            sl.material = m
        for m in mats:
            bpy.data.materials.remove(m)
    img.pixels.foreach_get(px)
    return px.reshape(h, w, 4).copy()


def ref_on_master(name, lay):
    """Cycles' object-space Normal bake onto the master's layout: a copy of the object (its mesh, at the origin) with
    a UV map BAKE of the master's muv, made active (UVMap stays the render one the material reads)."""
    obj = bpy.data.objects[name]
    me = obj.data.copy()
    cp = tb.link(bpy.data.objects.new(name + '_REF', me))
    for i, sl in enumerate(obj.material_slots):
        cp.material_slots[i].material = sl.material
    dg = bpy.context.evaluated_depsgraph_get()
    ev = core.evaluated_triangles(cp, dg, ['UVMap'])
    W, H = int(lay['W']), int(lay['H'])
    bake = me.uv_layers.new(name='BAKE')
    uvs = np.zeros((len(me.loops), 2), np.float32)
    muv = np.asarray(lay['muv'], np.float64).reshape(-1, 3, 2)
    loops = ev['loops'][np.asarray(lay['tri_src'], np.int64)]
    uvs[loops.ravel()] = (muv / [W, H]).reshape(-1, 2)
    bake.uv.foreach_set('vector', uvs.ravel())
    me.uv_layers.active = bake
    me.uv_layers['UVMap'].active_render = True
    img = bpy.data.images.new('REF', W, H, alpha=False, float_buffer=True, is_data=True)
    img.colorspace_settings.name = 'Non-Color'
    try:
        px = cycles_bake(cp, img, 'OBJECT')
    finally:
        bpy.data.images.remove(img)
        bpy.data.objects.remove(cp)
        bpy.data.meshes.remove(me)
    return px


def ref_on_uvmap(name, size, space):
    """Cycles' Normal bake of the object onto UVMap (tangent: DirectX, green down; object)."""
    obj = bpy.data.objects[name]
    img = bpy.data.images.new('REF', size, size, alpha=False, float_buffer=True, is_data=True)
    img.colorspace_settings.name = 'Non-Color'
    try:
        return cycles_bake(obj, img, space, normal_g='NEG_Y' if space == 'TANGENT' else 'POS_Y')
    finally:
        bpy.data.images.remove(img)


def decode(rgb):
    n = np.asarray(rgb, np.float64) * 2 - 1
    return n / np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-30)


# ---------------------------------------------------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------------------------------------------------

def test_texture_file():
    """Finish lines 1, 4 and 6: Texture File (tangent space) against Cycles' object-space bake of the material on the
    master's layout; the file read back at 1, 12 and all threads; the grade after the settings change."""
    t0 = time.time()
    for name in OBJECTS:
        set_source(name, 'TEXTURE_FILE', 'TANGENT', MAPS['path'])
    run_tab(OBJECTS)
    out = {}
    # decision 62: written with no AO master present (no .ao.jxl, .ao.map or .ao.npz), in its own layout
    for name in OBJECTS:
        ao = core.master_paths(str(FOLDER), stem_of(name))
        assert not any(Path(p).exists() for p in ao), (name, [p for p in ao if Path(p).exists()])
        assert all(Path(p).exists() for p in core.master_paths(str(FOLDER), stem_of(name), 'normal')), name
    RESULTS['no_ao_master'] = True
    for name in OBJECTS:
        vals, lay = master(name)
        MAPS[('file', name)] = vals
        ys, xs, t, w, ev_t = master_texels(name, vals, lay)
        obj = bpy.data.objects[name]
        ev = core.evaluated_triangles(obj, bpy.context.evaluated_depsgraph_get(), ['UVMap'])
        tuv = ev['uv']['UVMap'][ev_t]
        uv = np.einsum('nk,nkd->nd', w, tuv)
        foot = footprint_in(tuv, uv, N)
        ref = ref_on_master(name, lay)
        baked = ref[ys, xs, 0] >= 0
        want = 0.5 + 0.5 * decode(ref[ys, xs, :3])
        got = 0.5 + 0.5 * vals[ys, xs].astype(np.float64)
        d = np.abs(got - want).max(axis=1)
        sel = foot & baked
        out[name] = dict(texels=int(len(ys)), compared=int(sel.sum()), not_one_face=int((~foot).sum()),
                         not_baked=int((~baked).sum()), max=round(float(d[sel].max()) * 255, 4) if sel.any() else None,
                         over=int((d[sel] > TOL).sum()), rest_max=round(float(d[~sel].max()) * 255, 3)
                         if (~sel).any() else None)
        assert out[name]['over'] == 0, (name, out[name])
        # finish line 4: read back at 1, 12 and all threads, bit for bit
        for th in (1, 12, 0):
            again, _l = master(name, threads=th or None)
            assert again.tobytes() == vals.tobytes(), (name, th)
        out[name]['bytes'] = Path(core.normal_path(str(FOLDER), stem_of(name))).stat().st_size
        out[name]['size'] = [int(lay['W']), int(lay['H'])]
    RESULTS['texture_file'] = out
    grades_after_settings('Texture File')
    print(f'PASS: test_texture_file ({time.time() - t0:.1f} s; max off in 1/255 '
          + ', '.join(f"{k} {v['max']} on {v['compared']} of {v['texels']}" for k, v in out.items()) + ')')


def grades_after_settings(source):
    """Finish line 6: the normal up to date after the bake settings change (decision 59: its mesh alone)."""
    s = bpy.context.scene.fss_ao_bake
    keep = (s.distance, s.samples, s.channel_samples, s.curv_width, s.normal_padding)
    s.distance, s.samples, s.channel_samples, s.curv_width = 0.2, 32, 8, s.curv_width * 2
    try:
        tb.refresh()
        got = {n: store._state['items'][stem_of(n)].get('nm_grade') for n in OBJECTS}
    finally:
        s.distance, s.samples, s.channel_samples, s.curv_width, s.normal_padding = keep
        tb.refresh()
    assert all(g == 'UP_TO_DATE' for g in got.values()), (source, got)
    RESULTS.setdefault('grades', {})[source] = got


def test_from_master():
    """Finish line 2: From Master into a Separate File, Tangent and Object, against Cycles' tangent and object bakes
    onto UVMap, on the texels whose centre and master footprint lie in one face."""
    t0 = time.time()
    if ('file', 'NP') not in MAPS:
        test_texture_file()
    mat = bpy.data.materials['NM_SET']
    a = mat.fss_ao_apply
    a.normal_target = 'FILE'
    a.write = 'ALL'
    size = 256
    a.resolution = '512'  # bake panel P-8b (hand-off 8): the AO's Resolution no longer sizes the normal's file
    a.normal_resolution = str(size)  # the Normal's own
    path = Path(apply_mod.output_folder(bpy.context.scene)) / f'{apply_mod.safe_name(mat)}.normal.png'
    out = {}
    for space in ('TANGENT', 'OBJECT'):
        a.normal_space = space
        if path.exists():
            path.unlink()
        run_tab(OBJECTS, tab='FROM')
        vals, bits, _ct = apply_mod.read_texture(str(path))
        assert bits == 16 and vals.shape[:2] == (size, size), (bits, vals.shape)
        got_all = vals[:, :, :3].astype(np.float64) / 65535.0
        for name in OBJECTS:
            obj = bpy.data.objects[name]
            ev = core.evaluated_triangles(obj, bpy.context.evaluated_depsgraph_get(), ['UVMap'])
            _v, lay = master(name)
            ref = ref_on_uvmap(name, size, space)
            ys, xs = np.nonzero(ref[:, :, 0] >= 0)
            # the texel's face: the triangle of UVMap whose barycentric weights at its centre are all >= 0
            tri_src = np.asarray(lay['tri_src'], np.int64)
            of = np.full(len(ev['tris']), -1)
            of[tri_src] = np.arange(len(tri_src))
            muv = np.asarray(lay['muv'], np.float64).reshape(-1, 3, 2)
            p = np.stack([(xs + 0.5) / size, (ys + 0.5) / size], -1)
            face = np.full(len(ys), -1)
            wts = np.zeros((len(ys), 3))
            for k in tri_src:
                tuv = ev['uv']['UVMap'][k]
                w = bary(p, *[np.repeat(tuv[None, i], len(p), 0) for i in range(3)])
                hit = inside(w) & (face < 0)
                face[hit], wts[hit] = k, w[hit]
            ok = face >= 0
            mp = np.einsum('nk,nkd->nd', wts[ok], muv[of[face[ok]]])
            foot = np.zeros(len(ys), bool)
            foot[ok] = footprint_in(muv[of[face[ok]]], mp, 1.0)
            want = ref[ys, xs, :3].astype(np.float64)
            if space == 'OBJECT':
                want = 0.5 + 0.5 * decode(want)
            d = np.abs(got_all[ys, xs] - want).max(axis=1)
            r = dict(texels=int(len(ys)), compared=int(foot.sum()), not_one_face=int((~foot).sum()),
                     max=round(float(d[foot].max()) * 255, 4) if foot.any() else None, over=int((d[foot] > TOL).sum()),
                     rest_max=round(float(d[~foot].max()) * 255, 3) if (~foot).any() else None)
            out[f'{space} {name}'] = r
            assert r['over'] == 0, (space, name, r)
    RESULTS['from_master'] = out
    RESULTS['normal_resolution'] = f"AO {a.resolution}, Normal {a.normal_resolution}: the file {size} x {size}"
    print(f'PASS: test_from_master ({time.time() - t0:.1f} s; the file at the Normal\'s own Resolution {size} with '
          f'the AO\'s {a.resolution}; max off in 1/255 '
          + ', '.join(f"{k} {v['max']} on {v['compared']} of {v['texels']}" for k, v in out.items()) + ')')


def test_sources():
    """Finish line 3: Material within 1/255 of Texture File, Mesh within 1e-5 of the corner normals interpolated,
    Texture Slot bit for bit Texture File's master; the grades after the settings change for each."""
    t0 = time.time()
    if ('file', 'NP') not in MAPS:
        test_texture_file()
    out = {}
    for name in OBJECTS:
        set_source(name, 'TEXTURE_SLOT', 'TANGENT')
    run_tab(OBJECTS)
    grades_after_settings('Texture Slot')
    for name in OBJECTS:
        vals, _lay = master(name)
        same = vals.tobytes() == MAPS[('file', name)].tobytes()
        out[f'slot {name}'] = dict(bit_for_bit=bool(same))
        assert same, name
    for name in OBJECTS:
        set_source(name, 'MATERIAL')
    run_tab(OBJECTS)
    grades_after_settings('Material')
    for name in OBJECTS:
        vals, lay = master(name)
        ys, xs, t, w, ev_t = master_texels(name, vals, lay)
        obj = bpy.data.objects[name]
        ev = core.evaluated_triangles(obj, bpy.context.evaluated_depsgraph_get(), ['UVMap'])
        tuv = ev['uv']['UVMap'][ev_t]
        foot = footprint_in(tuv, np.einsum('nk,nkd->nd', w, tuv), N)
        f = MAPS[('file', name)]
        d = np.abs(0.5 * (vals[ys, xs].astype(np.float64) - f[ys, xs])).max(axis=1)
        r = dict(compared=int(foot.sum()), of=int(len(ys)), max=round(float(d[foot].max()) * 255, 4),
                 over=int((d[foot] > TOL).sum()), rest_max=round(float(d[~foot].max()) * 255, 3) if (~foot).any()
                 else None)
        out[f'material {name}'] = r
        assert r['over'] == 0, (name, r)
    for name in OBJECTS:
        set_source(name, 'MESH')
    run_tab(OBJECTS)
    grades_after_settings('Mesh')
    for name in OBJECTS:
        vals, lay = master(name)
        ys, xs, t, w, ev_t = master_texels(name, vals, lay)
        obj = bpy.data.objects[name]
        ev = core.evaluated_triangles(obj, bpy.context.evaluated_depsgraph_get(), ['UVMap'])
        n = np.einsum('nk,nkd->nd', w, ev['cn'][ev_t])
        n /= np.linalg.norm(n, axis=1, keepdims=True)
        d = np.abs(vals[ys, xs].astype(np.float64) - n).max()
        out[f'mesh {name}'] = dict(texels=int(len(ys)), max=float(d))
        assert d <= 1e-5, (name, d)
    RESULTS['sources'] = out
    print(f'PASS: test_sources ({time.time() - t0:.1f} s; ' + json.dumps(out) + ')')


def test_write():
    """Finish line 5: into the normal slot (a copy of the map), Selected Objects Only changes only the texels NP owns
    and its padding; All Objects Sharing the Material writes every object's."""
    t0 = time.time()
    if ('file', 'NP') not in MAPS:
        test_texture_file()
    for name in OBJECTS:
        set_source(name, 'TEXTURE_FILE', 'TANGENT', MAPS['path'])
    run_tab(OBJECTS)
    mat = bpy.data.materials['NM_SET']
    slot = make_map(WORK / 'NW.png', flat=True)
    img = bpy.data.images.load(slot, check_existing=False)
    mat.msfs_normal_texture = img
    a = mat.fss_ao_apply
    a.normal_target, a.normal_space = 'SLOT', 'TANGENT'
    before, _b, _c = apply_mod.read_texture(slot)
    # who owns each texel (the DLL's rule, every object written, labels 1 to 3), and the texels each writes
    nat = core.native_copy()
    dg = bpy.context.evaluated_depsgraph_get()
    from fss_blender_tools import ao_bake_normal as nm
    parts = []
    for i, name in enumerate(OBJECTS):
        obj = bpy.data.objects[name]
        ev = core.evaluated_triangles(obj, dg, ['UVMap'])
        tg, sg = nm.tangent_frames(obj, dg, 'UVMap', ev)
        parts.append(nat.NormalPart(ev['uv']['UVMap'], ev['cn'], tg, sg, write=True, label=i + 1))
    px = np.zeros(before.shape[:2] + (3,), np.uint16)
    owner = np.zeros(before.shape[:2], np.uint16)
    nat.normal_apply(px, parts, 65535, bpy.context.scene.fss_ao_bake.normal_padding, 'TANGENT', owner=owner)
    out = {}
    a.write = 'SELECTED'
    run_tab(['NP'], tab='FROM')
    sel, _b, _c = apply_mod.read_texture(slot)
    changed = (sel != before).any(axis=2)
    out['selected'] = dict(changed=int(changed.sum()), outside_np=int((changed & (owner != 1)).sum()),
                           np_texels=int((owner == 1).sum()))
    assert out['selected']['outside_np'] == 0 and out['selected']['changed'] > 0, out
    shutil.copy2(WORK / 'normal.bake' / 'normal_backup' / 'NW.png', slot)  # the texture as it was
    bpy.data.images.remove(img)
    mat.msfs_normal_texture = bpy.data.images.load(slot, check_existing=False)
    a.write = 'ALL'
    run_tab(['NP'], tab='FROM')
    whole, _b, _c = apply_mod.read_texture(slot)
    changed = (whole != before).any(axis=2)
    per = {name: int((changed & (owner == i + 1)).sum()) for i, name in enumerate(OBJECTS)}
    out['all'] = dict(changed=int(changed.sum()), per_object=per, outside=int((changed & (owner == 0)).sum()))
    assert all(v > 0 for v in per.values()) and out['all']['outside'] == 0, out
    same_np = bool((whole[owner == 1] == sel[owner == 1]).all())
    out['np_same_in_both'] = same_np
    assert same_np, out
    RESULTS['write'] = out
    print(f'PASS: test_write ({time.time() - t0:.1f} s; ' + json.dumps(out) + ')')


def test_mesh_changed():
    """Finish line 6: Mesh Changed after a face is deleted."""
    t0 = time.time()
    if ('file', 'NP') not in MAPS:
        test_texture_file()
    import bmesh
    me = bpy.data.objects['NP'].data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.faces[0]], context='FACES')
    bm.to_mesh(me)
    bm.free()
    tb.refresh()
    got = store._state['items'][stem_of('NP')].get('nm_grade')
    RESULTS.setdefault('grades', {})['after a face deleted'] = got
    assert got == 'MESH', got
    print(f'PASS: test_mesh_changed ({time.time() - t0:.1f} s; NP {got})')


def test_draw():
    """Finish line 9: every panel draws with Normal in each tab (To Master each source, From Master each target and
    Write), without writing."""
    t0 = time.time()
    st = bpy.context.window_manager.fss_bake_panel
    tb.select(['NP'])
    before = tp._stored()
    n = 0
    for tab in ('TO', 'FROM'):
        st.tab_NORMAL = tab
        for kind in ('TEXTURE_SLOT', 'TEXTURE_FILE', 'MATERIAL', 'MESH'):
            bpy.data.objects['NP'].fss_ao_bake.v_normal_source = kind
            for target in ('FILE', 'SLOT'):
                bpy.data.materials['NM_SET'].fss_ao_apply.normal_target = target
                for write in ('DEFAULT', 'SELECTED', 'ALL'):
                    bpy.data.materials['NM_SET'].fss_ao_apply.write = write
                    before = tp._stored()
                    got = tp.draw_all()
                    assert 'sel_normal' in got, sorted(got)
                    assert tp._stored() == before
                    n += 1
    RESULTS['draws'] = n
    print(f'PASS: test_draw ({time.time() - t0:.1f} s; {n} draws)')


def test_own_layout():
    """Decision 62: the Normal master in a layout of its own, at another density and method than the object's AO
    master (NP: AO from Texture File in the master layout, Fold Unwrap at 81.92 px/cm; Normal Per Face at 40 px/cm),
    both kept and both up to date after each other's To Master (the other's files byte for byte); the Normal Layout
    Changed (the AO not) after its own density changes. Under the new layout rule (core.LAYOUT_RULE)."""
    t0 = time.time()
    keep = core.LAYOUT_RULE
    core.LAYOUT_RULE = True
    try:
        build()
        o = bpy.data.objects['NP'].fss_ao_bake
        o.v_ao_source, o.v_ao_comp, o.tex_file_ao = 'TEXTURE_FILE', 'R', MAPS['path']
        run_tab(['NP'], 'AO')
        sh = bpy.data.objects['NP'].data.fss_ao_shared
        sh.v_normal_master_layout = 'PER_FACE'
        sh.v_normal_density_mode = 'PX_CM'
        sh.v_normal_density_px_cm_mode = 'MANUAL'
        sh.v_normal_density_px_cm = 40.0
        set_source('NP', 'TEXTURE_FILE', 'TANGENT', MAPS['path'])
        st = stem_of('NP')

        def files(kind):
            return {Path(p).name: Path(p).read_bytes() for p in core.master_paths(str(FOLDER), st, kind)}

        def states():
            it = store._state['items'][st]
            return panel.layer_state(it, 'AO'), panel.layer_state(it, 'NORMAL')

        ao0 = files('ao')
        run_tab(['NP'])
        e = store.read_index(str(FOLDER), use_cache=False)['masters'][st]
        n = e['normal']
        out = dict(ao=dict(size=[e['W'], e['H']], method=e['layout']['method'], density=e['layout']['density']),
                   normal=dict(size=[n['W'], n['H']], method=n['layout']['method'], density=n['layout']['density']))
        assert out['ao']['method'] == 'AUTO' and out['normal']['method'] == 'PER_FACE', out
        assert out['ao']['density'] != out['normal']['density'] and out['ao']['size'] != out['normal']['size'], out
        assert files('ao') == ao0, 'the AO master changed by the Normal To Master'
        out['after_normal'] = states()
        assert out['after_normal'] == ('UP_TO_DATE', 'UP_TO_DATE'), out
        nm0 = files('normal')
        run_tab(['NP'], 'AO')
        assert files('normal') == nm0, 'the Normal master changed by the AO To Master'
        out['after_ao'] = states()
        assert out['after_ao'] == ('UP_TO_DATE', 'UP_TO_DATE'), out
        sh.v_normal_density_px_cm = 30.0
        tb.refresh()
        out['after_density'] = states()
        assert out['after_density'] == ('UP_TO_DATE', 'LAYOUT'), out
    finally:
        core.LAYOUT_RULE = keep
    RESULTS['own_layout'] = out
    print(f'PASS: test_own_layout ({time.time() - t0:.1f} s; {json.dumps(out)})')


def test_preview_space():
    """Decision 81: the Normal preview's Space: every pixel of its copy equals what From Master writes into a new file
    of the same size, in Tangent and in Object; each space keeps its own stored copy, so switching copies nothing."""
    t0 = time.time()
    preview = sys.modules['fss_blender_tools.ao_bake_preview']
    if ('file', 'NP') not in MAPS:
        test_texture_file()
    mat = bpy.data.materials['NM_SET']
    a, s = mat.fss_ao_apply, bpy.context.scene.fss_ao_bake
    a.normal_target, a.write, a.normal_resolution = 'FILE', 'ALL', '512'
    path = Path(apply_mod.output_folder(bpy.context.scene)) / f'{apply_mod.safe_name(mat)}.normal.png'
    assert s.preview_normal_space == 'OBJECT'
    rows = {}
    for space in ('OBJECT', 'TANGENT'):
        a.normal_space = s.preview_normal_space = space
        if path.exists():
            path.unlink()
        run_tab(OBJECTS, tab='FROM')
        want = apply_mod.read_texture(str(path))[0][:, :, :3]
        got = preview.build(bpy.context, mat, 'NORMAL', 512)
        assert not got.get('error'), got
        rows[space] = got['got'][0][0]
        assert rows[space].shape == want.shape and np.array_equal(rows[space], want), (
            space, rows[space].shape, want.shape, int(np.abs(rows[space].astype(int) - want.astype(int)).max()))
    apart = int((rows['OBJECT'] != rows['TANGENT']).any(axis=2).sum())
    assert apart > 10000, apart
    again = {}
    for space in ('OBJECT', 'TANGENT'):
        s.preview_normal_space = space  # its update drops the copies in memory: read from the bake folder
        got = preview.build(bpy.context, mat, 'NORMAL', 512)
        again[space] = got['report']['stored']
        assert np.array_equal(got['got'][0][0], rows[space]) and again[space]['copied'] == 0, (space, again[space])
    s.preview_normal_space = 'OBJECT'
    RESULTS['preview_space'] = dict(pixels_apart=apart, again=again)
    print(f'PASS: test_preview_space ({time.time() - t0:.1f} s; Object and Tangent as From Master writes them, every '
          f'pixel; {apart} pixels differ between the two; switching back copied nothing)')


TESTS = (test_texture_file, test_from_master, test_preview_space, test_sources, test_write, test_draw, test_mesh_changed,
         test_own_layout)


def main():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    only = next((a[5:].split(',') for a in args if a.startswith('only=')), None)
    keep_going = any(a == 'keep_going=1' for a in args)
    t0 = time.time()
    build()
    failed = []
    for fn in TESTS:
        if only and fn.__name__ not in only:
            continue
        try:
            fn()
        except Exception:
            traceback.print_exc()
            print(f'FAIL: {fn.__name__}')
            failed.append(fn.__name__)
            if not keep_going:
                break
    print('RESULTS: ' + json.dumps(RESULTS, default=str))
    if failed:
        print(f'FAILED: {failed}')
        sys.exit(1)
    print(f'ALL NORMAL LAYER TESTS PASSED ({time.time() - t0:.1f} s)')


if __name__ == '__main__':
    main()
