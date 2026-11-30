"""LO and GI bakes (light-occlusion journal decision 16, Session 10's hand-off, its finish lines 1 to 9).

Synthetic scenes, each saved to tests/_work/lo_gi_suite/<name>.blend and baked through the tool's operators in a
hidden second Blender (as tests/test_ao_bake.py, which this suite imports: the deployed add-ons purged, this
repository's enabled). The light comes in through objects tagged Light Portal (tag 'portal'): a hemisphere of radius
20 m over the scene, or a face of a box. Checked:
1. calibration: a black plane under the hemisphere bakes LO 1.0 within 2 % at every texel and a neutral tint (each
   channel of tint = GI / lum(GI) within 1 % of 1, my reading of neutral after the colour denoise);
   the .blend, its datablocks and its texture file unchanged by the bake (finish line 9); the log says LO and GI bake
   with Cycles when the Baker is Auto;
2. a closed box without a portal bakes LO 0 at every texel; with its top a portal and a slab inside, the walls above
   the slab are lit, and with Bounces 0 the floor under the slab that cannot see the portal is 0 (raw: denoise off;
   the denoised value is reported);
3. in that box, Grey mode: the mean LO rises with Bounces 0 < 2 < 8 and with the grey 0.21 < 0.5;
4. a white floor beside a large red wall: GI tint red > green and red > blue at every texel, the tint's luminance 1
   within 1e-3; in Grey mode the floor's LO equals a bake whose surfaces are all that grey, its tint still red;
5. a Non-AO-Occluder plane and a hidden plane over the floor change its mean LO by less than the noise (two seeds), an
   ordinary plane darkens it; a Decal on the floor leaves the LO under it as without it within the noise, tints the
   floor's GI next to it, gets no master of any layer and casts no AO;
6. a shared mesh's two copies combined as the AO's setting says (Average, Most Lit, Darkest) and a mover's poses as
   Most Lit, against each view's own bake (FSS_LO_BAKE_DUMP, denoise off); Most Lit never darker than any pose;
7. staleness: the mesh, Bounces, the grey, Bounce Surfaces, LO Samples and LO Density make LO and GI stale (Mesh
   Changed, Settings Changed), a bake makes them up to date;
8. the Preview: LO, GI Tint, LO x AO and Albedo + GI offered once their masters exist; on a plane whose UVs map one
   preview texel to one master pixel the LO preview equals the master filtered as Apply's copy reads it (2 x 2
   bilinear sub-samples) within one 16-bit step, and its difference from the master pixel itself is reported (the
   finish line's comparison, NOT MET while the copy filters); the composites equal
   their formulas on the layers' previews; on, Update and off leave the node trees, the files and the datablock counts
   as they were, no preview data left.

To run (the second Blender inherits the CPU cap):
C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b --factory-startup
    --python tests/test_lo_gi_bake.py [-- only=test_calibration,test_box]
"""

import os
import shutil
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / 'tests'))
import test_ao_bake as tb  # noqa: E402  (the deployed add-ons purged, this repository's enabled)
from test_ao_bake import bpy, np, core, store, tags  # noqa: E402
from fss_blender_tools import ao_bake_preview as preview  # noqa: E402

WORK = REPO_ROOT / 'tests' / '_work' / 'lo_gi_suite'
REC709 = np.array([0.2126, 0.7152, 0.0722])
FOUND = {}


# ---------------------------------------------------------------------------------------------------------------------
# Scenes
# ---------------------------------------------------------------------------------------------------------------------

def new_scene(name):
    """An empty scene with the suite's settings, saved as <name>.blend (its bake folder removed)."""
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    for coll in (bpy.data.meshes, bpy.data.materials, bpy.data.images, bpy.data.actions):
        for x in list(coll):
            if x.users == 0:
                coll.remove(x)
    scene = bpy.context.scene
    scene.frame_set(1)
    s = scene.fss_ao_bake
    s.distance, s.samples, s.threads, s.baker, s.device = 0.1, 16, 12, 'CYCLES', 'CPU'
    s.bake_ao = s.curvature = s.denoise = False
    for g in core.CHANNEL_GROUPS:
        setattr(s, f'bake_{g}', False)
    s.bake_lo = s.bake_gi = True
    s.lo_bounce, s.lo_grey, s.lo_bounces, s.lo_samples, s.lo_density = 'SURFACE', 0.21, 8, 1024, '4'
    s.shared_combine, s.occluders, s.poses, s.pose_combine = 'AVERAGE', 'SCENE', 5, 'LIGHTEST'
    tags.set_mark_tags(scene, tags.LIGHT_PORTAL_PROP, ['portal'])
    tags.set_mark_tags(scene, tags.DECAL_PROP, ['decal'])
    tags.set_mark_tags(scene, tags.AO_NO_OCCLUDER_PROP, ['noocc'])
    WORK.mkdir(parents=True, exist_ok=True)
    blend = WORK / f'{name}.blend'
    folder = WORK / f'{name}.bake'
    if folder.exists():
        shutil.rmtree(folder)
    return blend


def save(blend):
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))


def material(name, colour=(0.8, 0.8, 0.8), size=256, image=None):
    """A plain Principled material built here (not the MSFS material's tree), its base colour constant or an image."""
    mat = bpy.data.materials.new(name)
    mat.fss_uv_texture_size = str(size)
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    p = nt.nodes.new('ShaderNodeBsdfPrincipled')
    nt.links.new(p.outputs[0], out.inputs['Surface'])
    p.inputs['Base Color'].default_value = tuple(colour) + (1.0,)
    if image is not None:
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.image = image
        nt.links.new(tex.outputs['Color'], p.inputs['Base Color'])
    return mat


def set_colour(mat, colour):
    p = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    p.inputs['Base Color'].default_value = tuple(colour) + (1.0,)


AXES = {'+z': ((1, 0, 0), (0, 1, 0)), '-z': ((0, 1, 0), (1, 0, 0)), '+x': ((0, 1, 0), (0, 0, 1)),
        '-x': ((0, 0, 1), (0, 1, 0)), '+y': ((0, 0, 1), (1, 0, 0)), '-y': ((1, 0, 0), (0, 0, 1))}


def grid_faces(center, U, V, su, sv, n, uv_rect, flip=False):
    """An n x n grid of quads (normal U x V, or its opposite with flip), its UVs filling uv_rect."""
    c, U, V = np.array(center, float), np.array(U, float), np.array(V, float)
    u0, v0, u1, v1 = uv_rect
    verts, faces, uvs = [], [], []
    for j in range(n + 1):
        for i in range(n + 1):
            verts.append(tuple(c + (i / n - 0.5) * su * U + (j / n - 0.5) * sv * V))
            uvs.append((u0 + (u1 - u0) * i / n, v0 + (v1 - v0) * j / n))
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            f = (a, a + 1, a + n + 2, a + n + 1)
            faces.append(f[::-1] if flip else f)
    return verts, faces, uvs


def mesh_object(name, parts, mat, location=(0, 0, 0)):
    """parts: [(verts, faces, uvs)] joined into one mesh with the material and the UV map UVMap."""
    V, F, UV = [], [], []
    for verts, faces, uvs in parts:
        off = len(V)
        V += verts
        UV += uvs
        F += [tuple(i + off for i in f) for f in faces]
    me = bpy.data.meshes.new(name)
    me.from_pydata(V, [], F)
    if mat is not None:
        me.materials.append(mat)
    uv = me.uv_layers.new(name='UVMap')
    for poly in me.polygons:
        for li in poly.loop_indices:
            uv.data[li].uv = UV[me.loops[li].vertex_index]
    me.update()
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    return obj


def plane(name, mat, size=1.0, location=(0, 0, 0), n=4, axis='+z', uv_rect=(0.05, 0.05, 0.5, 0.5), sv=None):
    U, V = AXES[axis]
    return mesh_object(name, [grid_faces((0, 0, 0), U, V, size, sv or size, n, uv_rect)], mat, location)


def box(name, mat, half=0.5, faces=('-z', '+x', '-x', '+y', '-y'), inward=True, n=6, location=(0, 0, 0)):
    """A box of these faces (inward normals by default), each face its own UV cell of a 3 x 2 grid."""
    parts = []
    normal = {'+z': (0, 0, 1), '-z': (0, 0, -1), '+x': (1, 0, 0), '-x': (-1, 0, 0), '+y': (0, 1, 0), '-y': (0, -1, 0)}
    for k, f in enumerate(faces):
        U, V = AXES[f]
        cx, cy = k % 3, k // 3
        rect = ((cx + 0.05) / 3, (cy + 0.05) / 2, (cx + 0.95) / 3, (cy + 0.95) / 2)
        parts.append(grid_faces(np.array(normal[f]) * half, U, V, 2 * half, 2 * half, n, rect, flip=inward))
    return mesh_object(name, parts, mat, location)


def hemisphere(name='SKY', radius=20.0, location=(0, 0, 0)):
    """The portal over the scene: the upper half of a UV sphere (its equator at z = 0), tagged 'portal'."""
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=24, radius=radius)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.z < -1e-6], context='VERTS')
    for v in bm.verts:
        if abs(v.co.z) < 1e-6:
            v.co.z = 0.0
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    tags.set_tags(obj, ['portal'])
    return obj


def portal_quad(name, size, location, axis='-z'):
    obj = plane(name, None, size=size, location=location, n=1, axis=axis)
    obj.data.uv_layers.remove(obj.data.uv_layers[0])
    tags.set_tags(obj, ['portal'])
    return obj


# ---------------------------------------------------------------------------------------------------------------------
# Bake and read
# ---------------------------------------------------------------------------------------------------------------------

def bake(names, scope='SELECTED', env=None):
    """The operators' bake of these objects in a hidden second Blender (env: variables for it); every result baked.
    Returns the status."""
    tb.select(names)
    old = {}
    for k, v in (env or {}).items():
        old[k] = os.environ.get(k)
        os.environ[k] = str(v)
    try:
        res = bpy.ops.fss.ao_bake_start(scope=scope, hidden=True, wait=True)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    assert res == {'FINISHED'}, res
    folder = store.bake_folder()
    st = store.read_status(folder)
    bad = [r for r in st['results'] if r['status'] != 'baked']
    assert not bad and st['state'] == 'done', (bad, st['state'], log_tail())
    tb.refresh()
    return st


def log_tail(n=40):
    try:
        return ''.join(Path(store.bake_folder(), 'bake.log').read_text(encoding='utf-8').splitlines(True)[-n:])
    except OSError:
        return ''


def entry_of(name):
    stem = store._state['by_object'][name]
    return store.read_index(store.bake_folder(), use_cache=False)['masters'].get(stem), stem


def _bary(p, a, b, c):
    v0, v1, v2 = b - a, c - a, p - a
    den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    den = np.where(np.abs(den) > 1e-30, den, 1e-30)
    l1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
    l2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
    return np.stack([1 - l1 - l2, l1, l2], 1)


def lo_read(name):
    """An object's LO and GI masters: dict(lo (H, W) or None, gi (H, W, 3) stored or None, inside (texel centres
    inside a face), P (H, W, 3) world point of each, W, H, entry, stem); row 0 the bottom."""
    folder = store.bake_folder()
    entry, stem = entry_of(name)
    have_lo = os.path.isfile(core.lo_paths(folder, stem, 'lo')[0])
    m = core.load_master(folder, stem, 'lo' if have_lo else 'gi_r')
    assert m is not None, (name, stem)
    W, H = m['W'], m['H']
    muv = np.asarray(m['muv'], np.float64)
    own = core.rasterize_ids(muv, W, H)[0]
    obj = bpy.data.objects[name]
    ev = core.evaluated_triangles(obj, bpy.context.evaluated_depsgraph_get())
    pos, _ = core.to_world(ev)
    tri = ev['tris'][np.asarray(m['tri_src'], np.int64)]
    yy, xx = np.nonzero(own >= 0)
    t = own[yy, xx]
    pc = np.stack([xx + 0.5, yy + 0.5], 1)
    b = _bary(pc, muv[t, 0], muv[t, 1], muv[t, 2])
    P = np.zeros((H, W, 3))
    P[yy, xx] = np.einsum('nk,nkd->nd', b, pos[tri[t]])
    out = dict(inside=own >= 0, P=P, W=W, H=H, entry=entry, stem=stem, lo=None, gi=None)
    if have_lo:
        out['lo'] = m['image'] / 65535.0
    if os.path.isfile(core.lo_paths(folder, stem, 'gi')[0]):
        out['gi'] = np.stack([core.read_image(p) / 65535.0 for p in core.lo_paths(folder, stem, 'gi')], -1)
    return out


def tint(gi):
    """The tint from the stored GI: c / lum(c)."""
    y = gi @ REC709
    return gi / np.maximum(y, 1e-30)[..., None]


def lum(rgb):
    return rgb @ REC709


# ---------------------------------------------------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------------------------------------------------

def test_calibration():
    """Finish lines 1 and 9: a black plane (its base colour an image texture file, black) under the hemisphere; the
    log line of the Baker Auto."""
    t0 = time.time()
    blend = new_scene('calib')
    img_path = WORK / 'calib_black.png'
    core.write_png_int(str(img_path), np.zeros((8, 8, 3), np.int64), 16)
    img = bpy.data.images.load(str(img_path))
    mat = material('BLACK', (0.0, 0.0, 0.0), image=img)
    plane('PLANE', mat, size=1.0)
    hemisphere()
    bpy.context.scene.fss_ao_bake.baker = 'AUTO'
    save(blend)
    tb.refresh()
    assert store._state['excluded'].get('SKY') == store.LIGHT_PORTAL, store._state['excluded']
    before_blend, before_png = tb.file_hash(blend), tb.file_hash(img_path)
    snap = tb.snapshot()
    dirty = bpy.data.is_dirty
    bake(['PLANE'])
    assert tb.file_hash(blend) == before_blend and tb.file_hash(img_path) == before_png
    assert tb.snapshot() == snap and bpy.data.is_dirty == dirty
    log = Path(store.bake_folder(), 'bake.log').read_text(encoding='utf-8')
    assert 'LO and GI of 1 master(s) by Cycles (FSS OptiX bakes the AO only)' in log, log_tail()
    r = lo_read('PLANE')
    ins = r['inside']
    lo = r['lo'][ins]
    worst = float(np.abs(lo - 1.0).max())
    assert worst <= 0.02, (worst, float(lo.min()), float(lo.max()))
    tdev = float(np.abs(tint(r['gi'][ins]) - 1.0).max())  # neutral: each channel of the tint within 1 % of 1
    assert tdev <= 1e-2, tdev
    e = r['entry']['lo']
    FOUND['1'] = (f"{int(ins.sum())} texels of {r['W']} x {r['H']}: LO {lo.min():.4f} to {lo.max():.4f} (worst "
                  f"{worst * 100:.2f} %), tint channels within {tdev:.2e} of 1; {e['times']['total_s']} s")
    FOUND['9'] = ('.blend and texture file SHA-256 unchanged, datablocks, matrices, materials, images, slots and '
                  'is_dirty as before')
    bpy.context.scene.fss_ao_bake.baker = 'CYCLES'
    print(f"PASS: test_calibration ({time.time() - t0:.1f} s; {FOUND['1']}; {FOUND['9']})")


def build_box(top_portal=True, slab=True):
    blend = new_scene('box')
    white = material('WHITE', (0.8, 0.8, 0.8))
    faces = ('-z', '+x', '-x', '+y', '-y') + (() if top_portal else ('+z',))
    box('BOX', white, faces=faces)
    if top_portal:
        portal_quad('PORTAL', 1.0, (0, 0, 0.5))
    if slab:  # x from -0.5 to 0.3: a gap of 0.2 m at +x
        plane('SLAB', white, size=0.8, sv=1.0, location=(-0.1, 0, -0.2), n=4)
    save(blend)
    return blend


def test_box():
    """Finish lines 2 and 3."""
    t0 = time.time()
    s = bpy.context.scene
    # 2a: closed, no portal
    build_box(top_portal=False, slab=False)
    s.fss_ao_bake.bake_gi = False
    bake(['BOX'])
    r = lo_read('BOX')
    closed = float(r['lo'][r['inside']].max())
    assert closed == 0.0, closed
    FOUND['2 closed'] = f"{int(r['inside'].sum())} texels, LO max {closed}"
    # 2b: the top a portal, Bounces 0, raw and denoised
    build_box()
    s = bpy.context.scene.fss_ao_bake
    s.bake_gi = False
    s.lo_bounces = 0
    got = {}
    for label, env in (('raw', {'FSS_LO_BAKE_NO_DENOISE': '1'}), ('denoised', None)):
        bake(['BOX'], env=env)
        r = lo_read('BOX')
        P, ins, lo = r['P'], r['inside'], r['lo']
        floor = ins & (np.abs(P[..., 2] + 0.5) < 1e-4)
        unseen = floor & (P[..., 0] < 0.15)
        walls_up = ins & (np.abs(P[..., 2] + 0.5) > 1e-4) & (P[..., 2] > -0.15) & (P[..., 2] < 0.45)
        got[label] = (float(lo[unseen].max()), float(lo[walls_up].min()), int(unseen.sum()), int(walls_up.sum()))
    assert got['raw'][0] == 0.0, got
    assert got['raw'][1] > 0.0 and got['denoised'][1] > 0.0, got
    FOUND['2 portal'] = (f"Bounces 0: the floor under the slab that cannot see the portal ({got['raw'][2]} texels) "
                         f"max {got['raw'][0]} raw, {got['denoised'][0]:.2e} denoised; the walls above the slab "
                         f"({got['raw'][3]} texels) min {got['raw'][1]:.4f} raw, {got['denoised'][1]:.4f} denoised")
    # 3: Grey mode, Bounces 0 < 2 < 8 and grey 0.21 < 0.5
    s.lo_bounce = 'GREY'
    means = {}
    for b, g in ((0, 0.21), (2, 0.21), (8, 0.21), (8, 0.5)):
        s.lo_bounces, s.lo_grey = b, g
        bake(['BOX'])
        r = lo_read('BOX')
        means[(b, g)] = float(r['lo'][r['inside']].mean())
    assert means[(0, 0.21)] < means[(2, 0.21)] < means[(8, 0.21)] < means[(8, 0.5)], means
    FOUND['3'] = 'mean LO ' + ', '.join(f'Bounces {b} grey {g}: {v:.4f}' for (b, g), v in means.items())
    s.lo_bounce, s.lo_grey, s.lo_bounces, s.bake_gi = 'SURFACE', 0.21, 8, True
    print(f"PASS: test_box ({time.time() - t0:.1f} s; {FOUND['2 closed']}; {FOUND['2 portal']}; {FOUND['3']})")


def test_colour():
    """Finish line 4."""
    t0 = time.time()
    blend = new_scene('colour')
    floor_m = material('FLOOR_M', (0.8, 0.8, 0.8))
    wall_m = material('WALL_M', (0.8, 0.05, 0.05))
    plane('FLOOR', floor_m, size=2.0, n=8)
    plane('WALL', wall_m, size=2.0, location=(1.0, 0, 1.0), axis='-x', n=4)
    hemisphere()
    save(blend)
    s = bpy.context.scene.fss_ao_bake
    s.lo_samples = 512
    bake(['FLOOR'])
    r = lo_read('FLOOR')
    ins = r['inside'] & (r['lo'] > 0)
    c = tint(r['gi'])[ins]
    rg, rb = float((c[:, 0] - c[:, 1]).min()), float((c[:, 0] - c[:, 2]).min())
    ldev = float(np.abs(lum(c) - 1.0).max())
    assert rg > 0 and rb > 0 and ldev <= 1e-3, (rg, rb, ldev)
    # Grey mode at 0.5 against every surface 0.5 in Surface Colour; the noise: Surface Colour at another seed
    s.lo_bounce, s.lo_grey = 'GREY', 0.5
    bake(['FLOOR'])
    g = lo_read('FLOOR')
    cg = tint(g['gi'])[ins]
    rg_g, rb_g = float((cg[:, 0] - cg[:, 1]).min()), float((cg[:, 0] - cg[:, 2]).min())
    s.lo_bounce = 'SURFACE'
    set_colour(floor_m, (0.5, 0.5, 0.5))
    set_colour(wall_m, (0.5, 0.5, 0.5))
    bake(['FLOOR'])
    a = lo_read('FLOOR')
    bake(['FLOOR'], env={'FSS_AO_BAKE_SEED_OFFSET': 1})
    a2 = lo_read('FLOOR')
    d = np.abs(g['lo'] - a['lo'])[ins]
    noise = np.abs(a2['lo'] - a['lo'])[ins]
    assert rg_g > 0 and rb_g > 0, (rg_g, rb_g)
    assert float(d.max()) <= float(noise.max()) and float(d.mean()) <= float(noise.mean()), (
        float(d.max()), float(d.mean()), float(noise.max()), float(noise.mean()))
    FOUND['4'] = (f"{int(ins.sum())} floor texels: tint R - G min {rg:.4f}, R - B min {rb:.4f}, luminance within "
                  f"{ldev:.1e} of 1; Grey 0.5 against surfaces 0.5: |dLO| max {d.max():.2e} mean {d.mean():.2e} "
                  f"(two seeds: max {noise.max():.2e} mean {noise.mean():.2e}), its tint R - G min {rg_g:.4f}, "
                  f"R - B min {rb_g:.4f}")
    s.lo_grey, s.lo_samples = 0.21, 1024
    print(f"PASS: test_colour ({time.time() - t0:.1f} s; {FOUND['4']})")


def test_left_out():
    """Finish line 5."""
    t0 = time.time()
    blend = new_scene('leftout')
    grey = material('GREY_M', (0.2, 0.2, 0.2))
    white = material('WHITE_M', (0.8, 0.8, 0.8))
    red = material('RED_M', (0.2 / 0.2126, 0.0, 0.0))
    plane('FLOOR', grey, size=1.0, n=8)
    hemisphere()
    over = plane('OVER', white, size=0.4, location=(0, 0, 0.3))
    s = bpy.context.scene.fss_ao_bake
    s.lo_samples = 512

    def floor_mean(env=None):
        bake(['FLOOR'], env=env)
        r = lo_read('FLOOR')
        return float(r['lo'][r['inside']].mean()), r
    save(blend)
    over.hide_set(True)
    m0, _r = floor_mean()
    m1, _r = floor_mean({'FSS_AO_BAKE_SEED_OFFSET': 1})
    noise = abs(m1 - m0)
    over.hide_set(False)
    tags.set_tags(over, ['noocc'])
    m_no, _r = floor_mean()
    tags.set_tags(over, [])
    m_ord, _r = floor_mean()
    assert abs(m_no - m0) < noise and m0 - m_ord > 10 * noise, (m0, m1, m_no, m_ord)
    FOUND['5 planes'] = (f"floor mean LO {m0:.5f} (another seed {m1:.5f}, noise {noise:.2e}); hidden plane the "
                         f"baseline itself; Non-AO-Occluder {m_no:.5f} (|d| {abs(m_no - m0):.2e}); ordinary "
                         f"{m_ord:.5f} (darker by {m0 - m_ord:.4f})")
    # the decal: a ceiling over the floor, the decal red (the floor's luminance) on the floor, front up
    over.hide_set(True)
    ceil = plane('CEIL', white, size=0.7, location=(0, 0, 0.25))
    decal = plane('DECAL', red, size=0.2, location=(0, 0, 0.001), n=2)
    tags.set_tags(decal, ['decal'])
    save(blend)
    tb.refresh()
    assert store._state['excluded'].get('DECAL') == store.DECAL, store._state['excluded']
    assert 'DECAL' not in store._state['by_object']
    decal.hide_set(True)
    _m, base = floor_mean()
    _m, base2 = floor_mean({'FSS_AO_BAKE_SEED_OFFSET': 1})
    decal.hide_set(False)
    _m, with_d = floor_mean()
    P, ins = base['P'], base['inside']
    under = ins & (np.abs(P[..., 0]) < 0.08) & (np.abs(P[..., 1]) < 0.08)
    near = ins & (np.maximum(np.abs(P[..., 0]), np.abs(P[..., 1])) > 0.12) & (
        np.maximum(np.abs(P[..., 0]), np.abs(P[..., 1])) < 0.25)
    du = abs(float(with_d['lo'][under].mean()) - float(base['lo'][under].mean()))
    nu = abs(float(base2['lo'][under].mean()) - float(base['lo'][under].mean()))
    rg = lambda r: float((tint(r['gi'])[near][:, 0] - tint(r['gi'])[near][:, 1]).mean())  # noqa: E731
    t_base, t_base2, t_dec = rg(base), rg(base2), rg(with_d)
    assert du < nu, (du, nu)
    assert t_dec - t_base > 10 * abs(t_base2 - t_base) and t_dec > 0, (t_base, t_base2, t_dec)
    folder = store.bake_folder()
    stem = core.safe_stem('object', 'DECAL')
    left = [p for p in os.listdir(folder) if p.startswith(stem + '.')]
    assert not left, left
    # no AO cast: the floor's AO with the decal and without it
    s.bake_ao, s.bake_lo, s.bake_gi = True, False, False
    bake(['FLOOR'])
    ao_with = core.load_master(folder, store._state['by_object']['FLOOR'])['image'].copy()
    decal.hide_set(True)
    bake(['FLOOR'])
    ao_without = core.load_master(folder, store._state['by_object']['FLOOR'])['image']
    ao_d = int(np.abs(ao_with.astype(np.int64) - ao_without).max())
    assert ao_d == 0, ao_d
    decal.hide_set(False)
    s.bake_ao, s.bake_lo, s.bake_gi, s.lo_samples = False, True, True, 1024
    del ceil
    FOUND['5 decal'] = (f"LO under the decal ({int(under.sum())} texels) |d| {du:.2e} against two seeds {nu:.2e}; "
                        f"tint R - G next to it {t_dec:.4f} (without {t_base:.4f}, another seed {t_base2:.4f}); no "
                        f"file of the decal's stem; Refresh: '{store.DECAL}'; the floor's AO with and without it "
                        f"differs by {ao_d} steps")
    print(f"PASS: test_left_out ({time.time() - t0:.1f} s; {FOUND['5 planes']}; {FOUND['5 decal']})")


def dumps(folder, stem):
    """FSS_LO_BAKE_DUMP's files of a master's single tile: {view: core piece's (rgb, y)}."""
    out = {}
    for p in sorted(Path(folder).glob(f'{stem}.t0.v*.p0.npz')):
        v = int(p.name.split('.v')[1].split('.')[0])
        with np.load(p) as z:
            out[v] = (z['rgb'] if 'rgb' in z else None, z['y'] if 'y' in z else None)
    return out


def combined(E, combine):
    """The LO the master holds for views E (n, H, W, 3), as the bake combines them: the mean, or per texel the view
    of the highest (lowest) luminance; each stored clipped to 0..1 per channel."""
    if combine in ('AVERAGE', 'ONE'):
        return lum(np.clip(E.mean(0), 0.0, 1.0))
    Y = lum(E)
    pick = (np.argmax if combine == 'LIGHTEST' else np.argmin)(Y, axis=0)
    return lum(np.clip(np.take_along_axis(E, pick[None, ..., None], axis=0)[0], 0.0, 1.0))


def test_copies_poses():
    """Finish line 6: views dumped (denoise off), the master's LO against their combination at the core pixels."""
    t0 = time.time()
    blend = new_scene('copies')
    grey = material('GREY_M', (0.5, 0.5, 0.5))
    me_obj = plane('C1', grey, size=0.3, location=(0, 0, 0))
    c2 = bpy.data.objects.new('C2', me_obj.data)
    bpy.context.scene.collection.objects.link(c2)
    c2.location = (2.0, 0, 0)
    plane('CEIL2', grey, size=0.3, location=(2.1, 0, 0.08))  # over half of C2
    mv = plane('MV', grey, size=0.2, location=(4.0, 0, 0))
    plane('PLATE', grey, size=1.2, sv=0.5, location=(4.3, 0, -0.05))  # within the AO distance: MV moves against it
    plane('CEIL3', grey, size=0.4, location=(3.95, 0, 0.12))  # over MV at the start of its path
    mv.keyframe_insert('location', frame=1)
    mv.location.x = 4.6
    mv.keyframe_insert('location', frame=50)
    bpy.context.scene.frame_set(1)
    hemisphere(location=(2, 0, 0))
    save(blend)
    s = bpy.context.scene.fss_ao_bake
    s.lo_samples, s.bake_gi = 256, False
    env = {'FSS_LO_BAKE_NO_DENOISE': '1'}
    seen = {}
    for combine in ('AVERAGE', 'LIGHTEST', 'DARKEST'):
        s.shared_combine = combine
        dump = WORK / f'copies_dump_{combine}'
        if dump.exists():
            shutil.rmtree(dump)
        env['FSS_LO_BAKE_DUMP'] = str(dump)
        bake(['C1'], env=env)
        r = lo_read('C1')
        lay = r['entry']['lo']
        assert lay['n_tiles'] == 1 and lay['layers']['lo']['views'] == 2, lay
        views = dumps(dump, r['stem'])
        assert sorted(views) == [0, 1], sorted(views)
        E = np.stack([views[v][0].astype(np.float64) for v in (0, 1)])
        Y = lum(E)
        ok = (views[0][0][..., 0] >= 0) & (views[1][0][..., 0] >= 0) & r['inside']
        want = combined(E, combine)
        d = float(np.abs(r['lo'] - want)[ok].max())
        spread = float(np.abs(Y[0] - Y[1])[ok].max())
        assert d <= 5e-4 and spread > 0.05, (combine, d, spread)
        seen[combine] = f'within {d:.1e} of the views\' {combine.lower()} (views differ up to {spread:.3f})'
    # the mover: 5 poses, Most Lit
    dump = WORK / 'copies_dump_mover'
    if dump.exists():
        shutil.rmtree(dump)
    env['FSS_LO_BAKE_DUMP'] = str(dump)
    item = store._state['items'][store._state['by_object']['MV']]
    assert item.get('poses') and len(item['poses']) == 5, item.get('poses')
    bake(['MV'], env=env)
    r = lo_read('MV')
    lay = r['entry']['lo']['layers']['lo']
    assert lay['views'] == 5 and lay['most_lit'], lay
    views = dumps(dump, r['stem'])
    E = np.stack([views[v][0].astype(np.float64) for v in sorted(views)])
    Y = np.where(E[..., 0] >= 0, lum(E), -1.0)
    ok = (Y >= 0).all(0) & r['inside']
    under = float(np.abs(combined(E, 'LIGHTEST') - r['lo'])[ok].max())
    below_any = float((lum(np.clip(E, 0.0, 1.0)) - r['lo'][None])[:, ok].max())
    spread = float((Y.max(0) - Y.min(0))[ok].max())
    assert under <= 5e-4 and below_any <= 5e-4 and spread > 0.05, (under, below_any, spread)
    FOUND['6'] = (f"copies (2 views): {'; '.join(f'{k}: {v}' for k, v in seen.items())}; mover {len(views)} poses: "
                  f"the master within {under:.1e} of the per-texel lightest pose, never darker than a pose by more "
                  f"than {max(below_any, 0):.1e} (poses differ up to {spread:.3f}); views stored clipped to 0..1")
    s.lo_samples, s.bake_gi, s.shared_combine = 1024, True, 'AVERAGE'
    print(f"PASS: test_copies_poses ({time.time() - t0:.1f} s; {FOUND['6']})")


def test_staleness():
    """Finish line 7."""
    t0 = time.time()
    blend = new_scene('stale')
    grey = material('GREY_M', (0.5, 0.5, 0.5))
    p = plane('P', grey, size=0.5)
    hemisphere()
    save(blend)
    s = bpy.context.scene.fss_ao_bake
    s.lo_samples = 64
    bake(['P'])

    def grades():
        tb.refresh()
        return store._state['items'][store._state['by_object']['P']]['lo_grades']
    assert grades() == {'lo': 'UP_TO_DATE', 'gi': 'UP_TO_DATE'}, grades()
    seen = []
    for prop, value in (('lo_bounces', 3), ('lo_grey', 0.4), ('lo_bounce', 'GREY'), ('lo_samples', 32),
                        ('lo_density', '2')):
        keep = getattr(s, prop)
        setattr(s, prop, value)
        g = grades()
        assert g == {'lo': 'SETTINGS', 'gi': 'SETTINGS'}, (prop, g)
        setattr(s, prop, keep)
        assert grades() == {'lo': 'UP_TO_DATE', 'gi': 'UP_TO_DATE'}, prop
        seen.append(prop)
    p.data.vertices[0].co.z += 0.01
    p.data.update()
    assert grades() == {'lo': 'MESH', 'gi': 'MESH'}, grades()
    s.lo_bounces = 3
    bake(['P'], scope='AUTO')
    assert grades() == {'lo': 'UP_TO_DATE', 'gi': 'UP_TO_DATE'}, grades()
    s.lo_bounces, s.lo_samples = 8, 1024
    FOUND['7'] = (f"Settings Changed by each of {', '.join(seen)} and back up to date; Mesh Changed by a moved vertex; "
                  f"Bake Selected: up to date")
    print(f"PASS: test_staleness ({time.time() - t0:.1f} s; {FOUND['7']})")


def test_preview():
    """Finish line 8."""
    t0 = time.time()
    RES = 512
    blend = new_scene('preview')
    mat = material('PV_M', (0.6, 0.4, 0.3), size=RES)
    k0 = 100  # the plane's UV corner at a texel centre: 64 texels of 0.25 m, so the LO master's pixels are the texels
    rect = ((k0 + 0.5) / RES, (k0 + 0.5) / RES, (k0 + 64.5) / RES, (k0 + 64.5) / RES)
    plane('PV', mat, size=0.25, n=4, uv_rect=rect)
    tb.cube('PV_OCC', (0.09, 0.09, 0.0), material('OCC_M', (0.5, 0.5, 0.5)), 0, size=0.06)
    hemisphere()
    save(blend)
    s = bpy.context.scene.fss_ao_bake
    s.bake_ao, s.bake_albedo, s.lo_samples = True, True, 512
    tb.refresh()
    assert not {'LO', 'GI', 'LO_AO', 'ALBEDO_GI'} & set(preview.available_layers())
    bake(['PV'])
    layers = preview.available_layers()
    assert layers == ['AO', 'ALBEDO', 'LO', 'GI', 'LO_AO', 'ALBEDO_GI'], layers
    assert [i[0] for i in preview.layer_items(s, bpy.context)] == layers
    # the LO preview against the master: each texel centre's point in the master
    r = lo_read('PV')
    assert (r['W'], r['H']) == (68, 68) or abs(r['entry']['lo']['density'] - 256.0) < 1e-6, (r['W'], r['H'])
    s.preview_resolution = str(RES)
    work_files = {str(p.relative_to(WORK)): tb.file_hash(p) for p in sorted(WORK.glob('preview*/**/*')) if p.is_file()}
    sig0 = {m.name: tb.pv_signature(m) for m in bpy.data.materials if m.node_tree}
    counts0 = tb.datablocks()
    imgs = {}
    for layer in ('LO', 'GI', 'AO', 'ALBEDO', 'LO_AO', 'ALBEDO_GI'):
        s.preview_layer = layer
        tb.select(['PV'])
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}, layer
        imgs[layer] = np.rint(tb.pv_image('PV_M', RES)[..., :3].astype(np.float64) * 65535.0)
    assert bpy.ops.fss.ao_preview_update() == {'FINISHED'}
    assert bpy.ops.fss.ao_preview_off() == {'FINISHED'}
    ev = core.evaluated_triangles(bpy.data.objects['PV'], bpy.context.evaluated_depsgraph_get(), ['UVMap'])
    uvpx = ev['uv']['UVMap'] * RES
    own = core.rasterize_ids(uvpx, RES, RES, eps=-1e-6)[0]  # texel centres strictly inside a face
    yy, xx = np.nonzero(own >= 0)
    t = own[yy, xx]
    b = _bary(np.stack([xx + 0.5, yy + 0.5], 1), uvpx[t, 0], uvpx[t, 1], uvpx[t, 2])
    folder = store.bake_folder()
    m = core.load_master(folder, r['stem'], 'lo')
    src = {int(v): k for k, v in enumerate(np.asarray(m['tri_src']))}
    k_ = np.array([src[int(x)] for x in t])
    muv = np.einsum('nk,nkd->nd', b, np.asarray(m['muv'])[k_])
    mx, my = np.floor(muv[:, 0]).astype(int), np.floor(muv[:, 1]).astype(int)
    frac = np.abs(muv - np.floor(muv) - 0.5).max()
    master = m['image'][my, mx].astype(np.float64)
    got = imgs['LO'][yy, xx, 0]
    err = np.abs(got - master)
    d_lo = float(err.max())
    # Apply's copy (the Preview's): 2 x 2 sub-samples per texel (copy_context: at least twice per master pixel), each
    # read bilinearly from the master; at 1:1 the master filtered by [1/8, 3/4, 1/8] per axis
    img16 = m['image'].astype(np.float64)
    sub = [core.bilinear(img16, muv[:, 0] + ox, muv[:, 1] + oy) for ox in (-0.25, 0.25) for oy in (-0.25, 0.25)]
    filt = np.rint(np.mean(sub, axis=0))
    d_filt = float(np.abs(got - filt).max())
    assert frac < 1e-6 and d_filt <= 1.0, (frac, d_filt, d_lo)
    FOUND['8 1:1'] = (f"LO preview against the master pixel: max {d_lo:.0f} steps, mean {err.mean():.1f}, "
                      f"{int((err <= 1).sum())} of {len(err)} texels within one step (NOT MET: Apply's copy filters); "
                      f"against the master filtered as the copy reads it: max {d_filt:.0f} step")
    # the composites on the layers' previews
    lo_, ao_ = imgs['LO'] / 65535.0, imgs['AO'] / 65535.0
    d_loao = float(np.abs(imgs['LO_AO'] - np.rint(np.clip(lo_ * ao_, 0, 1) * 65535.0))[yy, xx].max())
    alb = core.srgb_decode(imgs['ALBEDO'] / 65535.0)
    c = tint(imgs['GI'] / 65535.0)
    k = float(s.preview_gi_strength)
    want = np.rint(np.clip(core.srgb_encode(alb * (1.0 + k * (c - 1.0))), 0, 1) * 65535.0)
    d_agi = float(np.abs(imgs['ALBEDO_GI'] - want)[yy, xx].max())
    assert d_loao <= 1.0 and d_agi <= 1.0, (d_loao, d_agi)
    # non-destructive
    assert not any(tb.pv_leftovers().values()), tb.pv_leftovers()
    assert {m_.name: tb.pv_signature(m_) for m_ in bpy.data.materials if m_.node_tree} == sig0
    counts1 = tb.datablocks()
    assert counts1 == counts0, {k_: (counts0.get(k_), v) for k_, v in counts1.items() if counts0.get(k_) != v}
    files = {str(p.relative_to(WORK)): tb.file_hash(p) for p in sorted(WORK.glob('preview*/**/*')) if p.is_file()}
    assert files == work_files
    s.bake_ao, s.bake_albedo, s.lo_samples = False, False, 1024
    FOUND['8'] = (f"layers offered {layers}; {len(yy)} texel centres on master pixel centres within {frac:.1e} px; "
                  f"LO x AO within {d_loao:.0f}, Albedo + GI "
                  f"within {d_agi:.0f} step of their formulas; on (6 layers), Update and off: {len(sig0)} node trees, "
                  f"{len(files)} files of the bake folder and {len(counts0)} datablock counts as before, no preview "
                  f"data left")
    print(f"PASS: test_preview ({time.time() - t0:.1f} s; {FOUND['8 1:1']}; {FOUND['8']})")


TESTS = ('test_calibration', 'test_box', 'test_colour', 'test_left_out', 'test_copies_poses', 'test_staleness',
         'test_preview')

if __name__ == '__main__':
    t0 = time.time()
    names = TESTS
    if '--' in sys.argv and any(a.startswith('only=') for a in sys.argv):
        names = next(a for a in sys.argv if a.startswith('only='))[5:].split(',')
    for name in names:
        globals()[name]()
    print('LO GI BAKE: ' + '; '.join(f'{k}: {v}' for k, v in FOUND.items()))
    print(f"{'SELECTED ' if names != TESTS else ''}LO GI BAKE TESTS PASSED ({time.time() - t0:.1f} s)")
