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
   Most Lit, against each view's own bake (FSS_LO_BAKE_DUMP, denoise off); Most Lit never darker than any pose; a
   static plate the mover shades has the mover's LO poses (decision 68), Most Lit, none at the scene's LO Poses 1;
7. staleness: the mesh, Bounces, the grey, Bounce Surfaces, LO Samples and LO Density make LO and GI stale (Mesh
   Changed, Settings Changed), a bake makes them up to date;
8. the Preview: LO, GI Tint, the two LO and AO combinations (decision 38) and Albedo + GI offered once their masters
   exist; on a plane whose UVs map one preview texel to one master pixel the LO preview equals the master filtered as Apply's copy reads it (2 x 2
   bilinear sub-samples) within one 16-bit step, and its difference from the master pixel itself is reported (the
   finish line's comparison, NOT MET while the copy filters); Session 15: the live layers' images hold LO and AO as
   their previews, and what the nodes show (baked) equals the formulas (Albedo + GI, the two LO and AO combinations,
   x Albedo, Full Material on a stand-in .Apply AO Group, whose AO link comes back) with the sliders set after the
   preview is shown and the layers switched without Update; the composites equal
   their formulas on the layers' previews; on, Update and off leave the node trees, the files and the datablock counts
   as they were, no preview data left;
10. decisions 24 and 49 (test_flatten): Flatten LO Auto takes a moving plate's LO as White (no LO master baked;
   LO 1 in the Preview; the AO alone in Apply's Occlusion), a static floor's as baked; Mean flattens to the master's
   mean, Off as baked, per object, each copied again at once.
9. decision 18 (test_own_blockers): LO's blockers are its own, not the AO's: a plane under a rig moved by a driver
   alone (left out by the AO's rule), over a floor whose AO is Self Only, darkens the floor's LO as an ordinary plane.
15. decision 42 (test_bake_keeps_copies): an LO and GI bake drops only the baked sets' LO and GI copies and makes
   the Preview's copies as its last step, before it reports done and before Run's Apply.
18. decision 67 (test_preview_memory): the Preview's memory: pictures made from the copies when shown, grey copies
   one channel, a set without a master a tiny magenta picture (not copied), Preview Depth 8-bit, 16-bit and Float
   (no copy; 8-bit shows within 3/255 of Float), Auto depth and Auto resolution, no copy in memory after Preview Off.
16. decision 47 (test_lo_poses): the LO's own pose count (LO Poses), apart from the AO's, and its grade.
17. decision 57 (test_new_layout): each layer its own layout: a bake for a changed mesh moves the layers it does
   not bake into an older layout (Mesh Changed, applied from there); baking them again deletes it.
12. decision 37 (test_preview_kept): showing again copies nothing (decision 67: Preview Off drops the copies from
   memory, the next preview reads them from the bake folder); a setting the copy uses, a mesh edit, a Refresh, a bake
   and Update copy again.
11. decision 36 (test_loss_scale): Loss Scale 50 % brightens the LO and bakes as the colours whose loss is halved with
   their hue kept, set by hand at 100 %, within the noise; 100 % adds no setting, another value is Settings Changed.
14. Session 34 (test_apply_occlusion, finish lines 2 to 6): Apply AO with each Occlusion combination writes, on the
   texels with an AO and an LO value, the formula on the Preview's own LO and AO images at the same size within one
   16-bit step; every other texel (a face with an AO master and no LO master, the background) as Occlusion AO writes
   it, byte for byte, its object reported; other M and B values change the red as the formula says; Occlusion AO
   again gives the AO's file back byte for byte; an LO master whose mesh changed is applied and reported; the
   combine's time on a 4096 px target reported.
13. LO baker journal (20261202.optix-lo-baker.md) decision 5 (test_fallback): with Baker Auto and the baker missing
   (FSS_AO_BAKER_EXE), or the baker ending during the master (FSS_LO_BAKE_TEST_KILL_BAKER), the master bakes with
   Cycles, LO 1 within 2 % as test_calibration's, and the log says why.

The baker (LO baker journal, Session 7's step 6): baker=cycles (the default) or baker=optix, or FSS_AO_BAKE_TEST_BAKER
(CYCLES, OPTIX): every test bakes with it, and every LO master's result must name it (FSS OptiX: no silent fallback).
test_calibration bakes with Baker Auto under baker=optix and checks the log line of either.

To run (the second Blender inherits the CPU cap):
C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b --factory-startup
    --python tests/test_lo_gi_bake.py [-- only=test_calibration,test_box] [baker=optix]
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
from fss_blender_tools import ao_bake_apply as apply_mod  # noqa: E402
from fss_blender_tools import ao_bake_preview_files as pfiles  # noqa: E402

WORK = REPO_ROOT / 'tests' / '_work' / 'lo_gi_suite'
_baker_arg = next((a[6:] for a in sys.argv[sys.argv.index('--') + 1:] if a.startswith('baker=')), '') \
    if '--' in sys.argv else ''
BAKER = (_baker_arg or os.environ.get('FSS_AO_BAKE_TEST_BAKER') or 'CYCLES').upper()
assert BAKER in ('CYCLES', 'OPTIX'), BAKER
LO_BY = 'FSS OptiX' if BAKER == 'OPTIX' else 'Cycles'  # the baker every LO master of the suite must name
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
    s.distance, s.samples, s.threads, s.baker, s.device = 0.1, 16, 12, BAKER, 'CPU'
    s.bake_ao = s.curvature = s.denoise = False
    for g in core.CHANNEL_GROUPS:
        setattr(s, f'bake_{g}', False)
    s.bake_lo = s.bake_gi = True
    s.lo_bounce, s.lo_grey, s.lo_bounces, s.lo_samples, s.lo_density = 'SURFACE', 0.21, 8, 1024, '4'
    s.shared_combine, s.occluders, s.poses, s.pose_combine = 'AVERAGE', 'SCENE', 1, 'LIGHTEST'
    s.poses_static = 1  # bake panel decision 79: one pair for the AO and the LO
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

def bake(names, scope='SELECTED', env=None, lo_by=None, refresh=True):
    """The operators' bake of these objects in a hidden second Blender (env: variables for it); every result baked,
    each LO master by lo_by (default the suite's baker); then a Refresh (refresh False: none, as after a bake in the
    panel). Returns the status."""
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
    by = lo_by or LO_BY
    wrong = [(r['name'], r.get('baker')) for r in st['results'] if r.get('layers') and r.get('baker') != by]
    assert not wrong, (by, wrong, log_tail())
    if refresh:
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
    bpy.context.scene.fss_ao_bake.baker = 'AUTO' if BAKER == 'OPTIX' else 'CYCLES'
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
    assert f'LO and GI of 1 master(s) by {LO_BY}:' in log, log_tail()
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
    assert r['entry']['lo']['layers']['lo']['baker'] == LO_BY, r['entry']['lo']['layers']['lo']
    bpy.context.scene.fss_ao_bake.baker = BAKER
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
    # decision 52: the portal tagged No Export and Invisible lights as before; hidden (off in renders) it does not
    scene = bpy.context.scene
    marks = {prop: tags.get_mark_tags(scene, prop) for prop in (tags.NO_EXPORT_PROP, tags.INVISIBLE_PROP)}
    raw = {'FSS_LO_BAKE_NO_DENOISE': '1'}
    try:
        for prop in marks:
            tags.set_mark_tags(scene, prop, ['portal'])
        bake(['BOX'], env=raw)
        assert store._state['lo_scene']['portals'] == ['PORTAL'], store._state['lo_scene']
        r = lo_read('BOX')
        P, ins, lo = r['P'], r['inside'], r['lo']
        walls_up = ins & (np.abs(P[..., 2] + 0.5) > 1e-4) & (P[..., 2] > -0.15) & (P[..., 2] < 0.45)
        tagged = float(lo[walls_up].min())
        assert abs(tagged - got['raw'][1]) < 1e-4, (tagged, got['raw'])
        bpy.data.objects['PORTAL'].hide_render = True
        bake(['BOX'], env=raw)
        assert store._state['lo_scene']['portals'] == [], store._state['lo_scene']
        r = lo_read('BOX')
        hidden = float(r['lo'][r['inside']].max())
        assert hidden == 0.0, hidden
    finally:
        for prop, v in marks.items():
            tags.set_mark_tags(scene, prop, v)
        bpy.data.objects['PORTAL'].hide_render = False
    FOUND['2 portal'] += (f"; the portal tagged No Export and Invisible: walls min {tagged:.4f} raw (untagged "
                          f"{got['raw'][1]:.4f}); off in renders: LO max {hidden}")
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


def test_loss_scale():
    """Decision 36: Loss Scale 50 % brightens the LO beyond the noise and bakes as the colours whose loss is halved with
    the hue kept (a grey 0.3 by an RGB node, a red (0.3, 0.15, 0.15) constant), set by hand at 100 %, within the noise;
    100 % adds no setting (masters up to date), another value makes LO and GI Settings Changed."""
    from fss_blender_tools.ao_bake_lo import loss_scaled_value
    t0 = time.time()
    blend = new_scene('loss_scale')
    floor_m = material('FLOOR_M')
    rgb = floor_m.node_tree.nodes.new('ShaderNodeRGB')
    rgb.outputs[0].default_value = (0.3, 0.3, 0.3, 1.0)
    p = next(n for n in floor_m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    floor_m.node_tree.links.new(rgb.outputs[0], p.inputs['Base Color'])
    wall_m = material('WALL_M', (0.3, 0.15, 0.15))
    plane('FLOOR', floor_m, size=2.0, n=8)
    plane('WALL', wall_m, size=2.0, location=(1.0, 0, 1.0), axis='-x', n=4)
    hemisphere()
    save(blend)
    s = bpy.context.scene.fss_ao_bake
    s.lo_samples = 256

    def grades():
        tb.refresh()
        return store._state['items'][store._state['by_object']['FLOOR']]['lo_grades']
    bake(['FLOOR'])
    base = lo_read('FLOOR')
    assert 'loss_scale' not in store.settings_dict(bpy.context.scene)['lo']
    assert grades() == {'lo': 'UP_TO_DATE', 'gi': 'UP_TO_DATE'}, grades()
    s.lo_loss_scale = 50.0
    assert grades() == {'lo': 'SETTINGS', 'gi': 'SETTINGS'}, grades()
    bake(['FLOOR'])
    a = lo_read('FLOOR')
    assert grades() == {'lo': 'UP_TO_DATE', 'gi': 'UP_TO_DATE'}, grades()
    bake(['FLOOR'], env={'FSS_AO_BAKE_SEED_OFFSET': 1})
    a2 = lo_read('FLOOR')
    ins = a['inside'] & (a['lo'] > 0)
    noise = np.abs(a2['lo'] - a['lo'])[ins]
    gain = float((a['lo'] - base['lo'])[ins].mean())
    assert gain > 10 * float(noise.mean()), (gain, float(noise.mean()))
    want_f = loss_scaled_value((0.3, 0.3, 0.3, 1.0), 0.5)
    want_w = loss_scaled_value((0.3, 0.15, 0.15, 1.0), 0.5)
    assert abs(want_f[0] - 0.65) < 1e-9 and abs(sum(w * c for w, c in zip(REC709, want_w[:3])) - (1 - 0.5 * (
        1 - (0.2126 * 0.3 + 0.7152 * 0.15 + 0.0722 * 0.15)))) < 1e-9, (want_f, want_w)
    assert abs(want_w[1] / want_w[0] - 0.5) < 1e-9, want_w  # the hue kept
    s.lo_loss_scale = 100.0
    rgb.outputs[0].default_value = want_f
    set_colour(wall_m, want_w[:3])
    bake(['FLOOR'])
    e = lo_read('FLOOR')
    d = np.abs(e['lo'] - a['lo'])[ins]
    dg = np.abs(tint(e['gi']) - tint(a['gi']))[ins]
    ng = np.abs(tint(a2['gi']) - tint(a['gi']))[ins]
    assert float(d.mean()) <= 1.5 * float(noise.mean()) and float(d.max()) <= 1.5 * float(noise.max()), (
        float(d.mean()), float(noise.mean()), float(d.max()), float(noise.max()))
    assert float(dg.mean()) <= 1.5 * float(ng.mean()), (float(dg.mean()), float(ng.mean()))
    FOUND['loss_scale'] = (f"{int(ins.sum())} floor texels: 50 % raises the mean LO {base['lo'][ins].mean():.4f} -> "
                           f"{a['lo'][ins].mean():.4f} (two seeds: mean |d| {noise.mean():.2e}); against the colours "
                           f"set by hand at 100 %: |dLO| mean {d.mean():.2e} max {d.max():.2e} (seeds: max "
                           f"{noise.max():.2e}), |d tint| mean {dg.mean():.2e} (seeds {ng.mean():.2e})")
    s.lo_samples = 1024
    print(f"PASS: test_loss_scale ({time.time() - t0:.1f} s; {FOUND['loss_scale']})")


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
    # decision 59: No Export is about the export only: the plane tagged No Export blocks as an ordinary one, and is
    # an occluder of the AO and baked (no bake exclusion)
    scene = bpy.context.scene
    keep_ne = tags.get_mark_tags(scene, tags.NO_EXPORT_PROP)
    tags.set_mark_tags(scene, tags.NO_EXPORT_PROP, ['noexp'])
    tags.set_tags(over, ['noexp'])
    try:
        assert tags.is_no_export(over, scene)
        assert store.is_lo_blocker(over, scene) and store.is_occluder(over, scene), 'No Export: a blocker'
        assert store.bake_exclusion(over, scene) == '', store.bake_exclusion(over, scene)
        m_ne, _r = floor_mean()
    finally:
        tags.set_tags(over, [])
        tags.set_mark_tags(scene, tags.NO_EXPORT_PROP, keep_ne)
    assert abs(m_ne - m_ord) <= 3 * max(noise, 1e-6) and m0 - m_ne > 10 * noise, (m_ne, m_ord, noise)
    # decision 60: Allow Lights Passthrough: a key of the settings only when on; at 50% the plane lets half the light
    # through, the floor between the ordinary plane and none; the masters baked without it graded stale
    assert 'passthrough' not in store.settings_dict(scene)['lo']
    s.lo_passthrough_amount = 50.0
    assert 'passthrough' not in store.settings_dict(scene)['lo']  # off: the amount alone changes nothing
    s.lo_passthrough = True
    try:
        assert store.settings_dict(scene)['lo']['passthrough'] == 0.5, store.settings_dict(scene)['lo']
        tb.refresh()
        item = store._state['items'][store._state['by_object']['FLOOR']]
        grades = item.get('lo_grades') or {}
        assert grades.get('lo') not in (None, 'UP_TO_DATE'), grades  # baked without it: not up to date
        m_pt, _r = floor_mean()
    finally:
        s.lo_passthrough = False
        s.lo_passthrough_amount = 10.0
    assert m_ord + 10 * noise < m_pt < m0 - 10 * noise, (m_ord, m_pt, m0, noise)
    FOUND['5 planes'] = (f"floor mean LO {m0:.5f} (another seed {m1:.5f}, noise {noise:.2e}); hidden plane the "
                         f"baseline itself; Non-AO-Occluder {m_no:.5f} (|d| {abs(m_no - m0):.2e}); ordinary "
                         f"{m_ord:.5f} (darker by {m0 - m_ord:.4f}); No Export (decision 59) {m_ne:.5f} (|d| from "
                         f"the ordinary {abs(m_ne - m_ord):.2e}); Passthrough 50% (decision 60) {m_pt:.5f}, between the ordinary "
                         f"plane and none")
    # the decal: a ceiling over the floor, the decal red (the floor's luminance) on the floor, front up
    over.hide_set(True)
    ceil = plane('CEIL', white, size=0.7, location=(0, 0, 0.25))
    decal = plane('DECAL', red, size=0.2, location=(0, 0, 0.001), n=2)
    tags.set_tags(decal, ['decal'])
    save(blend)
    tb.refresh()
    assert store._state['excluded'].get('DECAL') == store.DECAL, store._state['excluded']
    assert 'DECAL' not in store._state['by_object']
    # undenoised, so the texels under the decal are independent samples: the noise of their mean is measured from them
    raw = {'FSS_LO_BAKE_NO_DENOISE': '1'}
    decal.hide_set(True)
    _m, base = floor_mean(raw)
    _m, base2 = floor_mean({**raw, 'FSS_AO_BAKE_SEED_OFFSET': 1})
    decal.hide_set(False)
    _m, with_d = floor_mean(raw)
    P, ins = base['P'], base['inside']
    under = ins & (np.abs(P[..., 0]) < 0.08) & (np.abs(P[..., 1]) < 0.08)
    near = ins & (np.maximum(np.abs(P[..., 0]), np.abs(P[..., 1])) > 0.12) & (
        np.maximum(np.abs(P[..., 0]), np.abs(P[..., 1])) < 0.25)
    du = abs(float(with_d['lo'][under].mean()) - float(base['lo'][under].mean()))
    nu = abs(float(base2['lo'][under].mean()) - float(base['lo'][under].mean()))
    # the noise of a difference of two bakes' means under the decal: the two seeds' texel differences' spread over
    # the root of their count (one seed difference alone, nu, can land near 0 and made `du < nu` a coin toss)
    sigma = float(np.std(base2['lo'][under] - base['lo'][under])) / np.sqrt(int(under.sum()))
    rg = lambda r: float((tint(r['gi'])[near][:, 0] - tint(r['gi'])[near][:, 1]).mean())  # noqa: E731
    t_base, t_base2, t_dec = rg(base), rg(base2), rg(with_d)
    assert du < 3 * sigma, (du, sigma, nu)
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
    FOUND['5 decal'] = (f"LO under the decal ({int(under.sum())} texels, undenoised) |d| {du:.2e} against 3 sigma "
                        f"{3 * sigma:.2e} of the mean (two seeds {nu:.2e}); "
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
    mv.fss_ao_bake.lo_flatten = 'OFF'  # as baked (decision 73: the default)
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
    # decision 74: a shared mesh's copies are baked in the highest LO Poses among them; the settings stay their own
    c2.fss_ao_bake.lo_poses = 3
    tb.refresh()
    item_c = store._state['items'][store._state['by_object']['C1']]
    counts = [len(c.get('lo_poses') or []) for c in item_c['copies']]
    assert counts == [3, 3] and me_obj.fss_ao_bake.lo_poses == 0, (counts, me_obj.fss_ao_bake.lo_poses)
    assert store.lo_pose_count_shared(me_obj, bpy.context.scene) == 3
    c2.fss_ao_bake.lo_poses = 0
    seen['shared'] = 'LO Poses 3 on C2 alone: both copies in 3 poses'
    # the mover: 5 LO poses (decision 47: its own LO Poses), Most Lit
    dump = WORK / 'copies_dump_mover'
    if dump.exists():
        shutil.rmtree(dump)
    env['FSS_LO_BAKE_DUMP'] = str(dump)
    s.poses = s.poses_static = 5
    tb.refresh()
    item = store._state['items'][store._state['by_object']['MV']]
    assert item.get('lo_poses') and len(item['lo_poses']) == 5, item.get('lo_poses')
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
    # the plate does not move, MV moves against it (its AO's poses). Decision 68 (replacing decision 34's one view, made
    # when a moving part blocked no light; since decision 63 MV blocks where it stands): every object has its LO Poses,
    # spread over the animation of what moves and blocks light, so the plate's LO comes in the scene's 5 poses, MV's
    # frames, the most lit kept; with the scene's LO Poses 1 it has none
    item_p = store._state['items'][store._state['by_object']['PLATE']]
    assert item_p.get('poses') and not item_p.get('mover'), (item_p.get('poses'), item_p.get('mover'))
    assert item_p.get('lo_poses') == item['lo_poses'], (item_p.get('lo_poses'), item['lo_poses'])
    dump = WORK / 'copies_dump_plate'
    if dump.exists():
        shutil.rmtree(dump)
    env['FSS_LO_BAKE_DUMP'] = str(dump)
    bake(['PLATE'], env=env)
    del env['FSS_LO_BAKE_DUMP']
    r_p = lo_read('PLATE')
    lay_p = r_p['entry']['lo']['layers']['lo']
    assert lay_p['views'] == 5 and lay_p['most_lit'], lay_p
    views_p = dumps(dump, r_p['stem'])
    E_p = np.stack([views_p[v][0].astype(np.float64) for v in sorted(views_p)])
    ok_p = (E_p[..., 0] >= 0).all(0) & r_p['inside']
    under_p = float(np.abs(combined(E_p, 'LIGHTEST') - r_p['lo'])[ok_p].max())
    spread_p = float((lum(E_p).max(0) - lum(E_p).min(0))[ok_p].max())
    assert len(views_p) == 5 and under_p <= 5e-4, (sorted(views_p), under_p)
    s.poses = s.poses_static = 1
    tb.refresh()
    one = store._state['items'][store._state['by_object']['PLATE']].get('lo_poses')
    assert one is None, one
    FOUND['6'] = (f"copies (2 views): {'; '.join(f'{k}: {v}' for k, v in seen.items())}; mover {len(views)} poses: "
                  f"the master within {under:.1e} of the per-texel lightest pose, never darker than a pose by more "
                  f"than {max(below_any, 0):.1e} (poses differ up to {spread:.3f}); views stored clipped to 0..1; "
                  f"the static plate (the AO's {len(item_p['poses'])} poses) with MV's 5 LO poses (decision 68): the "
                  f"master within {under_p:.1e} of their per-texel lightest (views differ up to {spread_p:.3f}); at the "
                  f"scene's LO Poses 1 no LO poses")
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
    s.lo_grey = 0.4  # decision 25: Surface Colour and every surface a colour, so the grey does not count
    assert grades() == {'lo': 'UP_TO_DATE', 'gi': 'UP_TO_DATE'}, ('Fallback Grey', grades())
    s.lo_grey = 0.21
    for prop, value in (('lo_bounces', 3), ('lo_bounce', 'GREY'), ('lo_samples', 32), ('lo_density', '2')):
        keep = getattr(s, prop)
        setattr(s, prop, value)
        g = grades()
        if prop == 'lo_density' and core.LAYER_LAYOUTS:  # bake panel decision 62: LO's own layout, Layout Changed
            it = store._state['items'][store._state['by_object']['P']]
            st = {k: sys.modules['fss_blender_tools.ao_bake_panel'].layer_state(it, k) for k in ('LO', 'GI')}
            assert g == {'lo': 'UP_TO_DATE', 'gi': 'UP_TO_DATE'} and st == {'LO': 'LAYOUT', 'GI': 'LAYOUT'}, (g, st)
        else:
            assert g == {'lo': 'SETTINGS', 'gi': 'SETTINGS'}, (prop, g)
        setattr(s, prop, keep)
        assert grades() == {'lo': 'UP_TO_DATE', 'gi': 'UP_TO_DATE'}, prop
        seen.append(prop)
    p.data.vertices[0].co.z += 0.01
    p.data.update()
    # bake decision 117: the same triangles, SHAPE (re-bake recommended; a bake of the stale ones takes it)
    assert grades() == {'lo': 'SHAPE', 'gi': 'SHAPE'}, grades()
    s.lo_bounces = 3
    bake(['P'], scope='AUTO')
    assert grades() == {'lo': 'UP_TO_DATE', 'gi': 'UP_TO_DATE'}, grades()
    plane('Q', None, size=0.3, location=(0.0, 0.0, 0.2))  # decision 25: a surface without a material bounces the grey
    bake(['P'])
    assert grades() == {'lo': 'UP_TO_DATE', 'gi': 'UP_TO_DATE'}, grades()
    s.lo_grey = 0.4
    assert grades() == {'lo': 'SETTINGS', 'gi': 'SETTINGS'}, ('Fallback Grey used', grades())
    s.lo_grey = 0.21
    seen.append('lo_grey (only once a surface without a colour is in the scene)')
    stem_p = store._state['by_object']['P']
    d_4 = store.read_index(store.bake_folder())['masters'][stem_p]['lo']['density']  # at LO Density 1/4
    s.lo_density = '1'  # decision 27: LO Density 1/1, the LO master at the AO's density
    bake(['P'])
    lo = store.read_index(store.bake_folder())['masters'][stem_p]['lo']
    if core.LAYER_LAYOUTS:  # bake panel decision 62: LO's own layout, its density 4 x the one at 1/4 (the AO's)
        assert abs(lo['density'] / d_4 - 4) < 1e-5, (lo['density'], d_4)
    else:
        assert lo['fraction'] == 1 and abs(lo['density'] - lo['ao_density']) < 1e-9, lo
    assert grades() == {'lo': 'UP_TO_DATE', 'gi': 'UP_TO_DATE'}, grades()
    s.lo_density = '4'
    seen.append('lo_density 1/1 baked at the AO density')
    s.lo_bounces, s.lo_samples = 8, 1024
    FOUND['7'] = (f"Settings Changed by each of {', '.join(seen)} and back up to date; Shape Changed by a moved vertex; "
                  f"Bake Selected: up to date")
    print(f"PASS: test_staleness ({time.time() - t0:.1f} s; {FOUND['7']})")


def bake_shown(obj_name, mat_name, res, kind='EMIT'):
    """Session 15: what the material shows, by a Cycles bake into a float Non-Color image of res px (EMIT: the flat
    preview's emission; DIFFUSE colour: the base colour Full Material gives), 1 sample, pixel filter 0.01 px, margin
    0; (res, res, 3) linear, the bottom row first. The scratch node, image and settings removed or restored after."""
    mat = bpy.data.materials[mat_name]
    nt = mat.node_tree
    active = nt.nodes.active
    img = bpy.data.images.new('PV_SHOWN_BAKE', res, res, alpha=False, float_buffer=True)
    img.colorspace_settings.name = 'Non-Color'
    node = nt.nodes.new('ShaderNodeTexImage')
    node.image = img
    nt.nodes.active = node
    sc = bpy.context.scene
    keep = (sc.render.engine, sc.cycles.samples, sc.cycles.device, sc.cycles.filter_width, sc.render.bake.margin,
            sc.render.bake.use_clear)
    try:
        sc.render.engine, sc.cycles.samples, sc.cycles.device, sc.cycles.filter_width = 'CYCLES', 1, 'CPU', 0.01
        sc.render.bake.margin, sc.render.bake.use_clear = 0, True
        tb.select([obj_name])
        kw = dict(type=kind, margin=0, use_clear=True)
        if kind == 'DIFFUSE':
            kw['pass_filter'] = {'COLOR'}
        assert bpy.ops.object.bake(**kw) == {'FINISHED'}
        px = np.empty(res * res * 4, np.float32)
        img.pixels.foreach_get(px)
    finally:
        (sc.render.engine, sc.cycles.samples, sc.cycles.device, sc.cycles.filter_width, sc.render.bake.margin,
         sc.render.bake.use_clear) = keep
        nt.nodes.remove(node)
        bpy.data.images.remove(img)
        nt.nodes.active = active
    return px.reshape(res, res, 4)[..., :3].astype(np.float64)


def fake_apply_ao(mat, colour, ao=0.5):
    """Session 15: a stand-in for the MSFS material's .Apply AO Group (inputs Color, AO, AO UV2; output Color x AO)
    between a constant colour and the Principled BSDF's Base Color, its AO input fed by a Value node (the ORM's
    stand-in)."""
    g = bpy.data.node_groups.new('.Apply AO Group', 'ShaderNodeTree')
    g.interface.new_socket('Color', in_out='INPUT', socket_type='NodeSocketColor')
    g.interface.new_socket('AO', in_out='INPUT', socket_type='NodeSocketFloat')
    g.interface.new_socket('AO UV2', in_out='INPUT', socket_type='NodeSocketColor')
    g.interface.new_socket('Color', in_out='OUTPUT', socket_type='NodeSocketColor')
    gin, gout = g.nodes.new('NodeGroupInput'), g.nodes.new('NodeGroupOutput')
    mix = g.nodes.new('ShaderNodeMix')
    mix.data_type, mix.blend_type = 'RGBA', 'MULTIPLY'
    next(x for x in mix.inputs if x.identifier == 'Factor_Float').default_value = 1.0
    g.links.new(gin.outputs[0], next(x for x in mix.inputs if x.identifier == 'A_Color'))
    g.links.new(gin.outputs[1], next(x for x in mix.inputs if x.identifier == 'B_Color'))
    g.links.new(next(x for x in mix.outputs if x.identifier == 'Result_Color'), gout.inputs[0])
    nt = mat.node_tree
    node = nt.nodes.new('ShaderNodeGroup')
    node.node_tree = g
    rgb = nt.nodes.new('ShaderNodeRGB')
    rgb.outputs[0].default_value = tuple(colour) + (1.0,)
    val = nt.nodes.new('ShaderNodeValue')
    val.outputs[0].default_value = ao
    p = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    p.inputs['Specular IOR Level'].default_value = 0.0  # the diffuse colour bake reads the base colour itself
    nt.links.new(rgb.outputs[0], node.inputs[0])
    nt.links.new(val.outputs[0], node.inputs[1])
    nt.links.new(node.outputs[0], p.inputs['Base Color'])
    return node, val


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
    assert not {'LO', 'GI', 'AO_LO_MIX', 'ALBEDO_GI'} & set(preview.available_layers())
    bake(['PV'])
    layers = preview.available_layers()
    lo_ao_layers = ['AO_LO_MIX', 'AO_BASE_LOM']  # Session 14; decision 38: these two
    assert layers == ['AO', 'ALBEDO', 'LO'] + lo_ao_layers + ['GI', 'ALBEDO_GI'], layers
    assert [i[0] for i in preview.layer_items(s, bpy.context)] == layers
    # the LO preview against the master: each texel centre's point in the master
    r = lo_read('PV')
    assert (r['W'], r['H']) == (68, 68) or abs(r['entry']['lo']['density'] - 256.0) < 1e-6, (r['W'], r['H'])
    s.preview_resolution = str(RES)
    s.preview_depth = 'FLOAT'  # decision 67: the 16-bit values exactly
    colour = (0.6, 0.4, 0.3)
    group, ao_value = fake_apply_ao(bpy.data.materials['PV_M'], colour)  # Session 15: for Full Material
    work_files = {str(p.relative_to(WORK)): tb.file_hash(p) for p in sorted(WORK.glob('preview*/**/*'))
                  if p.is_file() and not (p.parent.name == 'preview' and p.parent.parent.name.endswith('.bake'))}
    sig0 = {m.name: tb.pv_signature(m) for m in bpy.data.materials if m.node_tree}
    counts0 = tb.datablocks()
    imgs = {}
    for layer in ['LO', 'GI', 'AO', 'ALBEDO']:
        s.preview_layer = layer
        tb.select(['PV'])
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}, layer
        imgs[layer] = np.rint(tb.pv_image('PV_M', RES)[..., :3].astype(np.float64) * 65535.0)
    # Session 16: no Update button: a layer and a resolution changed while shown are copied at once (background)
    assert preview._state['layer'] == 'ALBEDO'
    s.preview_layer = 'LO'
    auto_lo = np.rint(tb.pv_image('PV_M', RES)[..., :3].astype(np.float64) * 65535.0)
    assert preview._state['layer'] == 'LO' and np.array_equal(auto_lo, imgs['LO']), preview._state['layer']
    s.preview_resolution = '1024'
    assert preview._state['size'] == 1024 and tuple(bpy.data.images[preview.PREFIX + 'PV_M'].size) == (1024, 1024)
    s.preview_resolution = str(RES)
    assert preview._state['size'] == RES
    ev0 = core.evaluated_triangles(bpy.data.objects['PV'], bpy.context.evaluated_depsgraph_get(), ['UVMap'])
    own0 = core.rasterize_ids(ev0['uv']['UVMap'] * RES, RES, RES, eps=-1e-6)[0]  # texel centres inside a face
    yy, xx = np.nonzero(own0 >= 0)
    # Session 16: AO and LO with the checkboxes (shown as their images: the comparison for the combinations below)
    d_aolo = {}
    for layer, ref in (('AO', imgs['AO'][..., 0] / 65535.0), ('LO', imgs['LO'][..., 0] / 65535.0)):
        s.preview_layer = layer  # copied at once (no Update)
        s.preview_lo_albedo = True
        got_alb = bake_shown('PV', 'PV_M', RES)
        s.preview_lo_full = True
        got_full = bake_shown('PV', 'PV_M', RES, 'DIFFUSE')
        s.preview_lo_full = s.preview_lo_albedo = False
        assert group.inputs[1].links[0].from_node == ao_value, ('the AO link not back', layer)
        sm = np.zeros(ref.shape, bool)  # smooth texels of this layer, as for the combinations below
        for ax in (0, 1):
            d = np.abs(np.diff(ref, axis=ax))
            sm |= np.pad(d, [(1, 0) if a == ax else (0, 0) for a in (0, 1)]) > 0.002
            sm |= np.pad(d, [(0, 1) if a == ax else (0, 0) for a in (0, 1)]) > 0.002
        ok = ~sm[yy, xx]
        d_aolo[layer] = max(float(max(np.abs(g_[..., c_] - ref * colour[c_])[yy[ok], xx[ok]].max() for c_ in range(3))
                                  * 65535.0) for g_ in (got_alb, got_full))
    assert max(d_aolo.values()) <= 3.0, d_aolo
    # Session 15: the live layers, their images the inputs, computed by the nodes
    s.preview_layer = 'AO_LO_MIX'
    tb.select(['PV'])
    assert bpy.ops.fss.ao_preview() == {'FINISHED'}
    inp = tb.pv_image('PV_M', RES)[..., :3].astype(np.float64)
    d_in = max(float(np.abs(inp[..., 0] * 65535.0 - imgs['LO'][..., 0])[yy, xx].max()),
               float(np.abs(inp[..., 1] * 65535.0 - imgs['AO'][..., 0])[yy, xx].max()))
    assert d_in <= 0.5, d_in  # LO in red and AO in green, as the LO and AO previews
    # the texels where the inputs are smooth: the bake's pixel filter (0.01 px) moves a sample by 0.005 px at most
    lo_in, ao_in = inp[..., 0], inp[..., 1]
    rough = np.zeros(lo_in.shape, bool)
    # decision 32: M = min(1, Level x (LO / Pivot) ^ Contrast), as the sliders are set below
    lom = np.clip(0.6 * (lo_in / 0.25) ** 0.5, 0, 1)
    for arr in (lom, ao_in):  # what the nodes combine: the curve is steep near LO 0
        for ax in (0, 1):
            d = np.abs(np.diff(arr, axis=ax))
            pad = [(0, 0), (0, 0)]
            pad[ax] = (1, 0)
            rough |= np.pad(d, pad) > 0.002
            pad[ax] = (0, 1)
            rough |= np.pad(d, pad) > 0.002
    smooth = ~rough[yy, xx]
    sy, sx = yy[smooth], xx[smooth]
    # the sliders after the preview is shown: live, no Update
    s.preview_lo_level, s.preview_lo_contrast, s.preview_lo_pivot, s.preview_lo_base = 0.6, 0.5, 0.25, 0.3
    nodes = bpy.data.materials['PV_M'].node_tree.nodes
    assert abs(nodes[preview.NODE_PREFIX + 'Level'].outputs[0].default_value - 0.6) < 1e-6
    assert abs(nodes[preview.NODE_PREFIX + 'Pivot'].outputs[0].default_value - 0.25) < 1e-6
    forms = {'AO_LO_MIX': 0.3 * ao_in + 0.7 * lom, 'AO_BASE_LOM': ao_in * (0.3 + 0.7 * lom)}  # decision 38
    d_forms, spread = {}, {}
    for layer in lo_ao_layers:  # each shown by switching the layer: live, no Update
        s.preview_layer = layer
        assert preview._state['layer'] == layer and nodes.get(preview.NODE_PREFIX + 'Result') is not None, layer
        shown = core.srgb_encode(np.clip(bake_shown('PV', 'PV_M', RES), 0, 1))[..., 0]
        want = np.clip(forms[layer], 0, 1)
        d_forms[layer] = float(np.abs(shown - want)[sy, sx].max() * 65535.0)
        spread[layer] = float(np.ptp(shown[yy, xx]) * 65535.0)  # not constant: the formulas are told apart
    d_loao = max(d_forms.values())
    assert d_loao <= 3.0 and all(v > 1000 for v in spread.values()), (d_forms, spread)
    # x Albedo: the result times the colour before the AO group, flat
    v_bao = np.clip(forms[lo_ao_layers[-1]], 0, 1)  # the layer shown last
    s.preview_lo_albedo = True
    shown = bake_shown('PV', 'PV_M', RES)
    d_alb = float(max(np.abs(shown[..., c_] - v_bao * colour[c_])[sy, sx].max() for c_ in range(3)) * 65535.0)
    # Full Material: the material's own base colour, the result as its occlusion; the group's AO link replaced
    s.preview_lo_full = True
    assert not group.inputs[1].links[0].from_node == ao_value, 'the AO input still fed by the material'
    shown = bake_shown('PV', 'PV_M', RES, 'DIFFUSE')
    d_full = float(max(np.abs(shown[..., c_] - v_bao * colour[c_])[sy, sx].max() for c_ in range(3)) * 65535.0)
    assert d_alb <= 3.0 and d_full <= 3.0, (d_alb, d_full)
    s.preview_lo_full = False
    assert group.inputs[1].links[0].from_node == ao_value, 'the AO link not back'
    s.preview_lo_albedo = False
    s.preview_lo_level, s.preview_lo_contrast, s.preview_lo_pivot, s.preview_lo_base = 0.18, 1.0, 0.18, 0.21
    # Albedo + GI: GI Strength live
    s.preview_layer = 'ALBEDO_GI'
    tb.select(['PV'])
    assert bpy.ops.fss.ao_preview() == {'FINISHED'}
    s.preview_gi_strength = 0.6
    shown_agi = core.srgb_encode(np.clip(bake_shown('PV', 'PV_M', RES), 0, 1))
    s.preview_gi_strength = 0.25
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
    alb = core.srgb_decode(imgs['ALBEDO'] / 65535.0)
    c = tint(imgs['GI'] / 65535.0)
    want = np.clip(core.srgb_encode(np.clip(alb * (1.0 + 0.6 * (c - 1.0)), 0, 1)), 0, 1)
    d_agi = float(np.abs(shown_agi - want)[sy, sx].max() * 65535.0)
    assert d_agi <= 3.0, d_agi
    # non-destructive
    assert not any(tb.pv_leftovers().values()), tb.pv_leftovers()
    assert {m_.name: tb.pv_signature(m_) for m_ in bpy.data.materials if m_.node_tree} == sig0
    counts1 = tb.datablocks()
    assert counts1 == counts0, {k_: (counts0.get(k_), v) for k_, v in counts1.items() if counts0.get(k_) != v}
    files = {str(p.relative_to(WORK)): tb.file_hash(p) for p in sorted(WORK.glob('preview*/**/*'))
                  if p.is_file() and not (p.parent.name == 'preview' and p.parent.parent.name.endswith('.bake'))}
    assert files == work_files
    s.bake_ao, s.bake_albedo, s.lo_samples = False, False, 1024
    FOUND['8'] = (f"layers offered {layers}; {len(yy)} texel centres on master pixel centres within {frac:.1e} px; "
                  f"a layer and a resolution changed while shown copied without Update; AO and LO x Albedo and Full Material "
                  f"within {max(d_aolo.values()):.1f} step; inputs within {d_in:.1f} step of the LO and AO previews; the nodes, baked, on {len(sy)} smooth texels: "
                  f"the two LO and AO combinations (M Level 0.6, Contrast 0.5, Pivot 0.25, B 0.3 set live) within "
                  f"{d_loao:.1f}, "
                  f"x Albedo {d_alb:.1f}, Full Material {d_full:.1f} (the AO link back after), Albedo + GI "
                  f"(GI Strength 0.6 live) {d_agi:.1f} step of their formulas; on (6 layers), Update and off: {len(sig0)} node trees, "
                  f"{len(files)} files of the bake folder and {len(counts0)} datablock counts as before, no preview "
                  f"data left")
    print(f"PASS: test_preview ({time.time() - t0:.1f} s; {FOUND['8 1:1']}; {FOUND['8']})")


def test_own_blockers():
    """Decisions 18 and 63: LO and GI take their own blockers, not the AO's, and a moving object blocks light where
    it stands (decision 34 left it out). A plane over the floor: an ordinary blocker (the floor darker than without
    it, beyond the noise of two seeds); under a rig moved by a driver alone (a mover; the AO's rule leaves it out:
    auto-bake decision 59), with the floor's AO set to Self Only: in the LO scene's blockers and among its movers, the
    floor's LO as with the ordinary blocker; its tag marked Non-Light-Occluder: out of the LO scene, the floor's LO
    as without the plane, the AO's rule unchanged (still an AO occluder by its tags); the floor's Light Occluders add
    it back (decision 35: an added object blocks); under a rig whose action sits on a muted NLA track (no animation,
    decision 17): a blocker, not a mover. The AO's lists are unchanged (the plane is not among the floor's AO
    occluders)."""
    t0 = time.time()
    blend = new_scene('ownblockers')
    grey = material('GREY_M', (0.2, 0.2, 0.2))
    white = material('WHITE_M', (0.8, 0.8, 0.8))
    floor = plane('FLOOR', grey, size=1.0, n=8)
    hemisphere()
    over = plane('OVER', white, size=0.4, location=(0, 0, 0.3))
    s = bpy.context.scene.fss_ao_bake
    s.lo_samples = 512

    def floor_mean(env=None):
        bake(['FLOOR'], env=env)
        r = lo_read('FLOOR')
        return float(r['lo'][r['inside']].mean())
    save(blend)
    over.hide_set(True)
    m_none = floor_mean()
    over.hide_set(False)
    m_plain = floor_mean()
    m_plain1 = floor_mean({'FSS_AO_BAKE_SEED_OFFSET': 1})
    noise = abs(m_plain1 - m_plain)
    rig = bpy.data.objects.new('RIG', None)
    bpy.context.scene.collection.objects.link(rig)
    over.parent = rig  # the rig at the origin: the plane stays where it is
    fc = rig.driver_add('location', 2)
    fc.driver.expression = '0'
    floor.fss_ao_bake.occluders = 'SELF'
    tb.refresh()
    by = store._state['by_object']
    ao_occ = store._state['items'][by['FLOOR']]['occluders']
    assert store.is_mover(over, bpy.context.scene) and 'OVER' not in ao_occ, ao_occ  # the AO's rule as before
    mode, lo_occ = store.lo_occluders(floor, bpy.context.scene, bpy.context.view_layer)
    assert mode == 'SCENE' and 'OVER' in lo_occ, (mode, lo_occ)  # decision 63: a mover blocks where it stands
    lo_scene = store._state['lo_scene']
    assert 'OVER' in lo_scene['movers'] and 'OVER' in lo_scene['occluders'], lo_scene
    m_drv = floor_mean()
    assert m_none - m_plain > 10 * max(noise, 1e-6), (m_none, m_plain, noise)
    assert abs(m_drv - m_plain) <= 3 * max(noise, 1e-6), (m_drv, m_plain, noise)
    # decision 63: its tag marked Non-Light-Occluder: no light blocked; the AO's rule reads its tags as before
    tags.set_tags(over, ['NLO'])
    bpy.ops.fss.tag_toggle_non_light_occluder(tag='NLO')
    tb.refresh()
    assert tags.is_ao_occluder(over, bpy.context.scene) and not tags.is_light_occluder(over, bpy.context.scene)
    _mode, lo_occ = store.lo_occluders(floor, bpy.context.scene, bpy.context.view_layer)
    assert 'OVER' not in lo_occ and 'OVER' not in store._state['lo_scene']['occluders'], lo_occ
    m_nlo = floor_mean()
    assert abs(m_nlo - m_none) <= 3 * max(noise, 1e-6), (m_nlo, m_none, noise)
    # decision 35: the floor's Light Occluders add the marked moving plane, blocking where it stands
    ref = floor.fss_ao_bake.lo_custom.add()
    ref.object = over
    tb.refresh()
    _mode, lo_occ = store.lo_occluders(floor, bpy.context.scene, bpy.context.view_layer)
    assert 'OVER' in lo_occ and not len(floor.fss_ao_bake.custom), lo_occ
    assert 'OVER' not in store._state['lo_scene']['occluders']  # the scene's blockers: left out by the mark
    m_add = floor_mean()
    assert abs(m_add - m_plain) <= 3 * max(noise, 1e-6), (m_add, m_plain, noise)
    bpy.ops.fss.tag_toggle_non_light_occluder(tag='NLO')
    tags.set_tags(over, [])
    # the rig's animation on a muted NLA track: no animation (decision 17), the plane a blocker again
    rig.driver_remove('location', 2)
    rig.keyframe_insert('location', frame=1)
    ad = rig.animation_data
    track = ad.nla_tracks.new()
    track.strips.new('RIG_ACTION', 1, ad.action)
    ad.action = None
    track.mute = True
    tb.refresh()
    assert not store.is_mover(over, bpy.context.scene), 'muted: no mover'
    _mode, lo_occ = store.lo_occluders(floor, bpy.context.scene, bpy.context.view_layer)
    assert 'OVER' in lo_occ and 'OVER' not in store._state['lo_scene']['movers'], lo_occ  # a blocker, not a mover
    m_muted = floor_mean()
    assert abs(m_muted - m_plain) <= 3 * max(noise, 1e-6), (m_muted, m_plain, noise)
    # decision 35: the static plane ignored by the floor's Light Occluders blocks none of its light
    ref.ignore = True
    tb.refresh()
    assert 'OVER' not in store.lo_occluders(floor, bpy.context.scene, bpy.context.view_layer)[1]
    m_ign = floor_mean()
    assert abs(m_ign - m_none) <= 3 * max(noise, 1e-6), (m_ign, m_none, noise)
    floor.fss_ao_bake.lo_custom.clear()
    FOUND['own blockers'] = (f"floor mean LO without the plane {m_none:.5f}, the plane an ordinary blocker {m_plain:.5f} "
                             f"(another seed {m_plain1:.5f}, noise {noise:.2e}); the plane under a driver-moved rig, "
                             f"the floor's AO Self Only: blocks where it stands (decision 63), {m_drv:.5f} (|d| from "
                             f"the ordinary blocker {abs(m_drv - m_plain):.2e}), not among the floor's AO occluders; "
                             f"marked Non-Light-Occluder {m_nlo:.5f} (|d| from without {abs(m_nlo - m_none):.2e}); "
                             f"under a muted track: a "
                             f"blocker, {m_muted:.5f} (|d| from the ordinary blocker {abs(m_muted - m_plain):.2e}); Light Occluders "
                             f"(decision 35): the moving plane added {m_add:.5f} (|d| from the ordinary blocker "
                             f"{abs(m_add - m_plain):.2e}), the static plane ignored {m_ign:.5f} (|d| from without "
                             f"{abs(m_ign - m_none):.2e})")
    print(f"PASS: test_own_blockers ({time.time() - t0:.1f} s; {FOUND['own blockers']})")


def test_preview_kept():
    """Decision 37: Preview Off keeps each layer's copy in memory (none in the file), so Preview Selected again copies
    nothing and shows the same pixels; a combination reuses a kept layer; Session 37: modifiers added, changed or
    evaluated again copy nothing; a setting the copy uses, a mesh edit, a Refresh, a bake and Update copy again; only
    the last preview's copies are kept."""
    t0 = time.time()
    RES = 512
    blend = new_scene('kept')
    mat = material('KP_M', (0.5, 0.5, 0.5), size=RES)
    pl = plane('KP', mat, size=0.3, n=4)
    tb.cube('KP_OCC', (0.05, 0.05, 0.05), material('KP_OCC_M', (0.5, 0.5, 0.5)), 0, size=0.05)
    hemisphere()
    save(blend)
    s = bpy.context.scene.fss_ao_bake
    s.bake_ao, s.lo_samples = True, 64
    s.preview_resolution = str(RES)  # decision 55: the bake's last step stores its LO copy at this size
    s.preview_depth = 'FLOAT'  # decision 67: the 16-bit values exactly
    bake(['KP'])
    calls = []
    real = apply_mod.apply_set_steps

    def counted(*a, **kw):
        calls.append(kw.get('kind'))
        return real(*a, **kw)
    apply_mod.apply_set_steps = counted
    seen = []

    def on(layer=None):
        calls.clear()
        if layer is not None:
            s.preview_layer = layer
        tb.select(['KP'])
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        return list(calls), tb.pv_image('KP_M', RES).copy()

    def off():
        assert bpy.ops.fss.ao_preview_off() == {'FINISHED'}
        assert not preview.present(), 'preview data left in the file'

    try:
        got, first = on('AO_LO_MIX')
        assert sorted(got) == ['ao'], got  # decision 55: the LO the bake's last step stored is read, not copied
        off()
        assert not preview._copies, preview._copies.keys()  # decision 67: Preview Off drops them from memory
        got, again = on()
        assert got == [] and np.array_equal(first, again), (got, float(np.abs(first - again).max()))
        seen.append('off (no copy left in memory) and on: no copy (read from the bake folder), the same pixels')
        off()
        gn = bpy.data.node_groups.new('KP_GN', 'GeometryNodeTree')  # Session 37: a modifier evaluated again
        gn.interface.new_socket('Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
        gn.interface.new_socket('Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
        gn.links.new(gn.nodes.new('NodeGroupInput').outputs[0], gn.nodes.new('NodeGroupOutput').inputs[0])
        mod = pl.modifiers.new('KP_GN', 'NODES')
        mod.node_group = gn
        sub = pl.modifiers.new('KP_SUB', 'SUBSURF')
        bpy.context.view_layer.update()
        sub.levels = 2  # a modifier's setting changed
        bpy.context.view_layer.update()
        pl.modifiers.remove(sub)
        bpy.context.view_layer.update()
        got, _img = on()
        updated = []
        bpy.app.handlers.depsgraph_update_post.append(
            lambda _s, dg: updated.extend(u.id.name for u in dg.updates if u.is_updated_geometry))
        try:
            mat.node_tree.nodes.new('ShaderNodeValue')  # the material changed: the modifier runs again
            bpy.context.view_layer.update()
        finally:
            bpy.app.handlers.depsgraph_update_post.pop()
        off()
        got2, _img = on()
        assert got == [] and got2 == [], ('a modifier evaluated again', got, got2)
        pl.modifiers.remove(mod)
        bpy.data.node_groups.remove(gn)
        bpy.context.view_layer.update()
        off()
        seen.append(f'modifiers added, changed, removed and a geometry-nodes one evaluated again (geometry updates '
                    f'{sorted(set(updated))}): no copy')
        got, again = on()
        assert got == [], ('the modifier removed', got)
        calls.clear()
        s.preview_layer = 'AO'  # shown: copied at once in a background Blender, from the kept AO
        assert calls == [] and {k[1] for k in preview._copies} == {'ao'}, (calls, preview._copies.keys())
        seen.append('the mix to AO: no copy, the LO dropped')
        off()
        keep = s.soften_edges
        s.soften_edges = not keep  # a setting the copy uses
        got, _img = on()
        assert got == ['ao'], got
        off()
        s.soften_edges = keep
        got, _img = on()
        assert got == ['ao'], ('the setting back', got)
        off()
        seen.append('a copy setting changed: copied')
        pl.data.vertices[0].co.z += 0.001  # a mesh edit
        pl.data.update()
        bpy.context.view_layer.update()
        got, _img = on()
        assert got == ['ao'], ('mesh edit', got)
        off()
        seen.append('a mesh edit: copied')
        tb.refresh()
        got, _img = on()
        assert got == ['ao'], ('Refresh', got)
        seen.append('a Refresh: copied')
        calls.clear()
        assert bpy.ops.fss.ao_preview_update() == {'FINISHED'}
        assert calls == ['ao'], ('Update', calls)
        seen.append('Update: copied')
        off()
        bake(['KP'])
        got, _img = on()
        assert got == ['ao'], ('a bake', got)
        off()
        seen.append('a bake: copied')
    finally:
        apply_mod.apply_set_steps = real
    preview.invalidate()
    FOUND['kept'] = '; '.join(seen)
    print(f"PASS: test_preview_kept ({time.time() - t0:.1f} s; {FOUND['kept']})")


def test_bake_keeps_copies():
    """Light-occlusion journal decision 42 (Session 41, finish line C1): an LO and GI bake drops only the kept copies of
    LO and GI of the texture sets it baked; their AO copies and every copy of the other sets stay (the bake's own
    Refresh keeps a set whose items it does not change); as its last step it makes the baked sets' copies of the
    kinds the Preview Layer needs (a kept one not again), then reports done, then Run's Apply follows; Preview Selected
    afterwards copies nothing. A Preview Layer without LO or GI: the step makes LO."""
    t0 = time.time()
    RES = 512
    blend = new_scene('bake_kept')
    ma, mb = material('KB_A', (0.5, 0.5, 0.5), size=RES), material('KB_B', (0.6, 0.6, 0.6), size=RES)
    plane('KB1', ma, size=0.3, n=4)
    plane('KB2', mb, size=0.3, n=4, location=(0.5, 0, 0))
    tb.cube('KB_OCC', (0.05, 0.05, 0.05), material('KB_OCC_M', (0.5, 0.5, 0.5)), 0, size=0.05)
    hemisphere()
    save(blend)
    s = bpy.context.scene.fss_ao_bake
    s.bake_ao, s.lo_samples = True, 64
    bake(['KB1', 'KB2'])
    s.preview_resolution = str(RES)
    s.preview_depth = 'FLOAT'  # decision 67: the 16-bit values exactly
    calls, events = [], []
    real_steps, real_bake_steps = apply_mod.apply_set_steps, preview.bake_steps
    real_apply = tb.ao_bake._start_queued_apply

    def counted(*a, **kw):
        calls.append((a[1].name, kw.get('kind')))
        return real_steps(*a, **kw)

    def bake_steps(*a, **kw):
        events.append(('copy', tb.ao_bake._state().running))
        lines = yield from real_bake_steps(*a, **kw)
        events.append(('copied', tb.ao_bake._state().running))
        return lines

    def queued_apply():
        events.append(('apply', tb.ao_bake._state().running, list(tb.ao_bake._run_next['objects'] or ())))
        tb.ao_bake._run_next['objects'] = None
    apply_mod.apply_set_steps, preview.bake_steps = counted, bake_steps
    tb.ao_bake._start_queued_apply = queued_apply
    seen = []
    try:
        # decision 55: the copies the bake's last step stored removed, so the first preview copies all four
        shutil.rmtree(os.path.join(store.bake_folder(), 'preview'), ignore_errors=True)
        preview.invalidate()
        s.preview_layer = 'AO_BASE_LOM'
        tb.select(['KB1', 'KB2'])
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        assert sorted(calls) == [('KB_A', 'ao'), ('KB_A', 'lo'), ('KB_B', 'ao'), ('KB_B', 'lo')], calls
        assert bpy.ops.fss.ao_preview_off() == {'FINISHED'}
        before = dict(preview._copies)
        s.bake_ao = False  # LO and GI of KB1 alone, as Run's bake with its Apply queued
        tb.select(['KB1'])
        calls.clear()
        tb.ao_bake._run_next['objects'] = ['KB1']
        assert bpy.ops.fss.ao_bake_start(scope='SELECTED', hidden=True, wait=True) == {'FINISHED'}
        st = store.read_status(store.bake_folder())
        assert st['state'] == 'done' and all(r['status'] == 'baked' for r in st['results']), st['results']
        assert [r['name'] for r in st['results']] == ['KB1'], st['results']
        assert calls == [('KB_A', 'lo')], ('the step: the LO of the baked set, its AO kept', calls)
        # decision 67: without a preview the step's copies are stored, not held in memory
        assert not before and not preview._copies, (sorted(before), sorted(preview._copies))
        rec = pfiles.read_record(pfiles.base_path(store.bake_folder(), 'KB_A', 'lo', RES))
        assert rec is not None and rec['kind'] == 'lo', rec
        assert [e[0] for e in events] == ['copy', 'copied', 'apply'], events
        assert events[0][1] and events[1][1] and not events[2][1] and events[2][2] == ['KB1'], events
        seen.append("an LO bake of KB1: its LO copy made by the bake (one copy) and stored, none held in memory "
                    "(decision 67); the bake reported done after the step, then Run's Apply")
        calls.clear()
        tb.select(['KB1'])
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        assert calls == [] and preview.present(), ('Preview Selected after the bake', calls)
        seen.append('Preview Selected with AO x (B + (1-B) x LO*M) afterwards: no copy')
        # the preview on during the bake: shown again from the step's copies; a layer without LO or GI: LO made
        s.preview_layer = 'AO'
        tb.select(['KB1'])
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        calls.clear()
        events.clear()
        assert bpy.ops.fss.ao_bake_start(scope='SELECTED', hidden=True, wait=True) == {'FINISHED'}
        assert calls == [('KB_A', 'lo')], ('layer AO: the step makes LO; the AO shown again from its kept copy',
                                           calls)
        assert preview._state['on'] and preview.present() and preview._state['layer'] == 'AO', preview._state
        seen.append('with the AO shown during an LO bake: the step made LO, the AO shown again without a copy')
        s.preview_layer = 'GI'  # shown: copied at once (a background Blender), only its copy kept (decision 37)
        assert set(preview._copies) == {('KB_A', 'gi', RES)}, preview._copies.keys()
        old_gi = preview._copies[('KB_A', 'gi', RES)]
        calls.clear()
        assert bpy.ops.fss.ao_bake_start(scope='SELECTED', hidden=True, wait=True) == {'FINISHED'}
        assert calls == [('KB_A', 'gi')], ('layer GI Tint: the step makes GI, shown again without a copy', calls)
        assert set(preview._copies) == {('KB_A', 'gi', RES)} and preview._copies[('KB_A', 'gi', RES)] is not old_gi
        assert preview._state['on'] and preview._state['layer'] == 'GI', preview._state
        seen.append('with GI Tint shown: the step made GI, shown again without another copy')
    finally:
        apply_mod.apply_set_steps, preview.bake_steps = real_steps, real_bake_steps
        tb.ao_bake._start_queued_apply = real_apply
        tb.ao_bake._run_next['objects'] = None
        s.bake_ao = True
        bpy.ops.fss.ao_preview_off()
    preview.invalidate()
    FOUND['42'] = '; '.join(seen)
    print(f"PASS: test_bake_keeps_copies ({time.time() - t0:.1f} s; {FOUND['42']})")


def test_preview_memory():
    """Light-occlusion journal decision 67: the Preview's memory. Its pictures are made from the copies when shown (no
    float copy kept in the entries); a grey kind's copy is one channel; a set without a master of the layer is a TINY px
    magenta picture and is not copied; Preview Depth 8-bit (a byte image), 16-bit (float, half on the GPU) and Float,
    changed without a copy, the marks (magenta, the combination's flags) held at 8-bit: what the material shows at
    8-bit within 3/255 of Float; Auto depth 8-bit with an 8-bit ORM PNG, else 16-bit; Preview Resolution Auto each set
    at its Texture Size; Preview Off leaves no copy in memory."""
    t0 = time.time()
    RES = 512
    blend = new_scene('preview_memory')
    ma, mb = material('PM_A', (0.5, 0.5, 0.5), size=RES), material('PM_B', (0.6, 0.6, 0.6), size=RES)
    plane('PM', ma, size=0.3, n=4)
    plane('PM2', mb, size=0.3, n=4, location=(0.6, 0, 0))
    tb.cube('PM_OCC', (0.05, 0.05, 0.05), material('PM_OCC_M', (0.5, 0.5, 0.5)), 0, size=0.05)
    hemisphere()
    save(blend)
    s = bpy.context.scene.fss_ao_bake
    s.bake_ao, s.lo_samples = True, 64
    bake(['PM'])
    calls = []
    real = apply_mod.apply_set_steps

    def counted(*a, **kw):
        calls.append((a[1].name, kw.get('kind')))
        return real(*a, **kw)

    def image(m):
        return bpy.data.images[preview.PREFIX + m]
    faces_a, faces_b = tb.faces_mask('PM', RES, RES), tb.faces_mask('PM2', RES, RES)
    apply_mod.apply_set_steps = counted
    seen = []
    orm = None
    try:
        s.preview_resolution, s.preview_depth, s.preview_layer = str(RES), 'FLOAT', 'AO_LO_MIX'
        assert bpy.ops.fss.ao_preview_all() == {'FINISHED'}
        assert sorted(calls) == [('PM_A', 'ao'), ('PM_A', 'lo')], ('only the set with masters copied', calls)
        entry = preview._state['sets']['PM_B']
        assert entry.get('tiny') and tuple(image('PM_B').size) == (preview.TINY,) * 2, (entry, image('PM_B').size)
        assert all('images' not in e for e in preview._state['sets'].values()), 'a float copy kept in an entry'
        lo_rows = preview._copies[('PM_A', 'lo', RES)]['rows']
        assert lo_rows.shape == (RES, RES, 1) and preview._copies[('PM_A', 'ao', RES)]['rows'].shape[2] == 1, (
            lo_rows.shape)
        ref = bake_shown('PM', 'PM_A', RES)
        mag = bake_shown('PM2', 'PM_B', RES)
        assert np.abs(mag[faces_b] - np.array([1.0, 0.0, 1.0])).max() <= 1e-3, 'the tiny picture not magenta'
        held = sum(c['rows'].nbytes for c in preview._copies.values()) / 2 ** 20
        seen.append(f'Preview All: PM_B (no master) a {preview.TINY} px magenta picture, not copied; PM_A\'s AO and LO '
                    f'copies one channel each ({held:.1f} MB)')
        for depth, is_float, half in (('8', False, None), ('16', True, True), ('FLOAT', True, False)):
            calls.clear()
            s.preview_depth = depth  # made again from the copies
            img = image('PM_A')
            assert calls == [] and img.is_float == is_float, (depth, calls, img.is_float)
            assert half is None or img.use_half_precision == half, (depth, img.use_half_precision)
            got = bake_shown('PM', 'PM_A', RES)
            d = float(np.abs(got[faces_a] - ref[faces_a]).max())
            assert d <= 3.0 / 255.0, (depth, d * 255.0)
            if depth == '8':
                d8 = d
                mag8 = bake_shown('PM2', 'PM_B', RES)
                assert np.abs(mag8[faces_b] - np.array([1.0, 0.0, 1.0])).max() <= 1e-3, '8-bit: not magenta'
        seen.append(f'Depth 8-bit (byte image), 16-bit (half on the GPU), Float: no copy; 8-bit shows within '
                    f'{d8 * 255:.2f}/255 of Float, magenta held')
        assert preview.set_depth(ma, 'AO_LO_MIX', 'AUTO') == '16', 'no ORM file: 16-bit'
        orm = bpy.data.images.new('PM_ORM8', 8, 8)
        orm.filepath_raw = str(WORK / 'pm_orm8.png')
        orm.file_format = 'PNG'
        orm.save()
        setattr(ma, apply_mod.P_ORM, orm)
        assert preview.set_depth(ma, 'AO_LO_MIX', 'AUTO') == '8' and preview.set_depth(ma, 'ALBEDO', 'AUTO') == '16'
        calls.clear()
        s.preview_depth = 'AUTO'
        assert calls == [] and not image('PM_A').is_float and image('PM_B').is_float, 'Auto: PM_A 8-bit, PM_B 16'
        seen.append('Auto depth: 8-bit with an 8-bit ORM PNG, 16-bit without one')
        ma.fss_uv_texture_size = str(RES // 2)
        calls.clear()
        s.preview_resolution = 'AUTO'  # copied at once (a background Blender)
        assert preview._state['size'] == 'AUTO' and tuple(image('PM_A').size) == (RES // 2,) * 2, image('PM_A').size
        assert sorted(calls) == [('PM_A', 'ao'), ('PM_A', 'lo')], calls
        assert set(preview._copies) == {('PM_A', 'ao', RES // 2), ('PM_A', 'lo', RES // 2)}, preview._copies.keys()
        seen.append(f'Resolution Auto: PM_A at its Texture Size {RES // 2} px')
        assert bpy.ops.fss.ao_preview_off() == {'FINISHED'}
        assert not preview._copies and not preview.present(), (preview._copies.keys(), preview.present())
        seen.append('Preview Off: no copy left in memory')
    finally:
        apply_mod.apply_set_steps = real
        if preview._state['on'] or preview.present():
            bpy.ops.fss.ao_preview_off()
        if orm is not None:
            setattr(ma, apply_mod.P_ORM, None)
        s.preview_depth, s.preview_resolution = 'FLOAT', str(RES)
    FOUND['67'] = '; '.join(seen)
    print(f"PASS: test_preview_memory ({time.time() - t0:.1f} s; {FOUND['67']})")


def test_flatten():
    """Decisions 24, 49 and 54: how a moving object's LO is used. Flatten LO Auto: the moving plate White (a bake
    records it without rays; LO 1 in the Preview, red 2 marking it; the AO alone in Apply's Occlusion), the static
    floor as baked; Mean: the plate's master's mean on every texel. Decision 54: a changed Flatten LO is used only
    after a bake has recorded it (Flatten LO Changed until then); a recorded change needs no rays. A floor and a plate
    moving over it, a cube shading part of both, one texture set."""
    t0 = time.time()
    RES = 512
    blend = new_scene('flatten')
    mat = material('FL_M', (0.5, 0.5, 0.5), size=RES)
    floor = plane('FL_FLOOR', mat, size=0.6, n=8, uv_rect=(0.05, 0.05, 0.45, 0.45))
    plate = plane('FL_PLATE', mat, size=0.3, n=8, location=(0.0, 0.0, 0.08), uv_rect=(0.55, 0.55, 0.95, 0.95))
    tb.cube('FL_OCC', (0.1, 0.1, 0.16), material('FL_OCC_M', (0.5, 0.5, 0.5)), 0, size=0.1)
    hemisphere()
    plate.keyframe_insert('location', index=0, frame=0)
    plate.location.x = 0.02
    plate.keyframe_insert('location', index=0, frame=100)
    plate.location.x = 0.0
    bpy.context.scene.frame_set(1)
    s = bpy.context.scene.fss_ao_bake
    keep = dict(output_folder=s.output_folder, apply_occlusion=s.apply_occlusion, lo_samples=s.lo_samples,
                poses=s.poses, bake_ao=s.bake_ao)
    out = WORK / 'flatten_out'
    if out.exists():
        shutil.rmtree(out)
    s.output_folder, s.lo_samples, s.poses, s.bake_ao = str(out), 256, 1, True
    save(blend)
    found = {}
    try:
        scene = bpy.context.scene
        # decision 73: Off by default (Auto removed), the moving plate as baked; White chosen on the plate. Bake-panel
        # hand-off 3a: an object's Flatten LO is Default, Default Settings' Off
        assert plate.fss_ao_bake.lo_flatten == 'DEFAULT' and floor.fss_ao_bake.lo_flatten == 'DEFAULT'
        assert scene.fss_ao_bake.lo_flatten == 'OFF'
        assert store.lo_flatten(plate, scene) is None and store.lo_flatten(floor, scene) is None
        assert 'AUTO' not in {i.identifier for i in plate.fss_ao_bake.bl_rna.properties['lo_flatten'].enum_items}
        plate.fss_ao_bake.lo_flatten = 'WHITE'
        bake(['FL_FLOOR', 'FL_PLATE'])
        assert store.lo_flatten(plate, scene) == 'WHITE' and store.lo_flatten(floor, scene) is None
        items = store._state['items']
        grades = {n: items[store._state['by_object'][n]].get('lo_grades') for n in ('FL_FLOOR', 'FL_PLATE')}
        assert grades['FL_PLATE'] == {'lo': 'WHITE', 'gi': 'WHITE'} and grades['FL_FLOOR']['lo'] == 'UP_TO_DATE', \
            grades
        entry, stem = entry_of('FL_PLATE')
        assert not os.path.isfile(core.lo_paths(store.bake_folder(), stem, 'lo')[0]), 'an LO master for White'
        assert not (entry or {}).get('layers', {}).get('lo'), entry
        assert entry['lo'].get('flatten') == 'WHITE' and not entry['lo'].get('layers'), entry['lo']  # decision 54
        assert items[stem]['lo_flat'] == 'WHITE', items[stem].get('lo_flat')
        assert 'FL_PLATE: Flatten LO White recorded (no rays)' in log_tail(), log_tail()
        found['bake'] = ('Off by default, the moving plate as baked (decision 73); White on it recorded by the '
                          'bake without rays, the floor baked')
        dg = bpy.context.evaluated_depsgraph_get()

        def texels(obj):
            ev = core.evaluated_triangles(obj, dg, ['UVMap'])
            own = core.rasterize_ids(ev['uv']['UVMap'] * RES, RES, RES, eps=-1e-6)[0]
            return np.nonzero(own >= 0)

        t_floor, t_plate = texels(floor), texels(plate)

        def shown():
            img = tb.pv_image('FL_M', RES)[..., 0].astype(np.float64) * 65535.0
            return img[t_floor], img[t_plate]
        s.preview_layer, s.preview_resolution = 'LO', str(RES)
        s.preview_depth = 'FLOAT'  # decision 67: the 16-bit values exactly
        tb.select(['FL_FLOOR', 'FL_PLATE'])
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        f_auto, p_auto = shown()
        # decision 49: White's marker; decision 67: yellow (red 1, blue 0), so an 8-bit picture holds it
        blue = tb.pv_image('FL_M', RES)[..., 2].astype(np.float64)
        assert np.all(p_auto == 65535.0) and np.all(blue[t_plate] == 0.0), (p_auto.min(), p_auto.max())
        assert np.ptp(f_auto) > 1000 and f_auto.max() <= 65535.0, np.ptp(f_auto)  # the floor as baked
        lit = bake_shown('FL_PLATE', 'FL_M', RES)[..., 0]  # what the material shows: LO 1 on the plate
        assert np.abs(lit[t_plate] - 1.0).max() <= 1e-3, (lit[t_plate].min(), lit[t_plate].max())
        found['preview'] = (f"the Preview's LO: the plate {lit[t_plate].min():.4f} to {lit[t_plate].max():.4f} "
                            f"shown, the floor as baked (spread {np.ptp(f_auto):.0f})")
        s.preview_layer = 'AO_LO_MIX'  # the combination: the AO alone on the plate
        inp = tb.pv_image('FL_M', RES)[..., :3].astype(np.float64)
        assert np.all(inp[..., 2][t_plate] == preview.FLAG_WHITE), 'the marker in the composite (decision 67: blue)'
        mix = core.srgb_encode(np.clip(bake_shown('FL_PLATE', 'FL_M', RES), 0, 1))[..., 0]  # as test_preview
        d_mix = float(np.abs(mix[t_plate] - inp[..., 1][t_plate]).max())
        assert d_mix <= 2e-3 and inp[..., 1][t_plate].min() < 0.95, (d_mix, inp[..., 1][t_plate].min())
        found['preview'] += f"; B x AO + (1 - B) x LO*M: the plate's AO alone (within {d_mix:.1e})"
        s.preview_layer = 'LO'
        # decision 54: White chosen on the floor is not used until a bake records it
        f_stem = store._state['by_object']['FL_FLOOR']
        lo_file = core.lo_paths(store.bake_folder(), f_stem, 'lo')[0]
        floor.fss_ao_bake.lo_flatten = 'WHITE'
        g = items[f_stem]['lo_grades']
        assert g == {'lo': 'FLATTEN', 'gi': 'FLATTEN'} and items[f_stem]['lo_flat'] is None, g
        f_wait, _p = shown()  # the Preview kept: its copy is not redone on a switch
        assert np.array_equal(f_wait, f_auto), 'the floor changed before a bake'
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        f_wait, _p = shown()  # made again: still the floor as baked
        assert np.array_equal(f_wait, f_auto), 'the floor changed before a bake'
        mtime = os.stat(lo_file).st_mtime_ns
        bake(['FL_FLOOR'], scope='AUTO')  # the panel's Bake Selected: only the record, no rays
        assert 'FL_FLOOR: Flatten LO White recorded (no rays)' in log_tail(), log_tail()
        assert entry_of('FL_FLOOR')[0]['lo']['flatten'] == 'WHITE'
        assert os.stat(lo_file).st_mtime_ns == mtime, 'the floor LO master written again'
        items = store._state['items']
        assert items[f_stem]['lo_grades'] == {'lo': 'WHITE', 'gi': 'WHITE'}, items[f_stem]['lo_grades']
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        f_white, _p = shown()
        blue = tb.pv_image('FL_M', RES)[..., 2].astype(np.float64)  # decision 67: White yellow (red 1, blue 0)
        assert np.all(f_white == 65535.0) and np.all(blue[t_floor] == 0.0), (f_white.min(), f_white.max())
        # back to Off (as baked): Flatten LO Changed, the floor White until a bake records it, again without rays
        floor.fss_ao_bake.lo_flatten = 'OFF'
        assert items[f_stem]['lo_grades'] == {'lo': 'FLATTEN', 'gi': 'FLATTEN'}, items[f_stem]['lo_grades']
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        assert np.array_equal(shown()[0], f_white), 'the floor changed before a bake'
        bake(['FL_FLOOR'], scope='AUTO')
        assert 'FL_FLOOR: Flatten LO Off (as baked) recorded (no rays)' in log_tail(), log_tail()
        assert os.stat(lo_file).st_mtime_ns == mtime, 'the floor LO master written again'
        items = store._state['items']
        assert items[f_stem]['lo_grades']['lo'] == 'UP_TO_DATE', items[f_stem]['lo_grades']
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        assert np.array_equal(shown()[0], f_auto), 'the floor not as baked again'
        found['record'] = ("decision 54: White on the floor Flatten LO Changed, the Preview as baked until Bake "
                           "Selected recorded it (no rays, its LO master untouched), then White; Off again the same "
                           "way back")
        assert bpy.ops.fss.ao_preview_off() == {'FINISHED'}

        def applied(formula, name):
            s.apply_occlusion = formula
            rep_ = tb.apply_set('FL_M', file_name=name)
            return tb.read(str(out / name))[0][..., 0].astype(np.int64), rep_
        ao0, _r = applied('AO', 'fl_ao.png')
        red, rep_ = applied('AO_LO_MIX', 'fl_mix.png')
        on_plate, on_floor = tb.faces_mask('FL_PLATE', RES, RES), tb.faces_mask('FL_FLOOR', RES, RES)
        assert np.array_equal(red[on_plate], ao0[on_plate]), 'the White plate is not the AO alone'
        assert ao0[on_plate].min() < 60000, ao0[on_plate].min()  # the plate has an AO (the cube's shade)
        moved = int(np.count_nonzero(red[on_floor] != ao0[on_floor]))
        assert moved > 1000, (moved, rep_['occlusion'])  # the floor's LO used
        occ = rep_['occlusion']
        assert occ['lo_white'] == ['FL_PLATE'] and not occ['lo_missing'], occ
        assert '  the AO alone (Flatten LO White): FL_PLATE' in apply_mod.report_lines(rep_)
        found['apply'] = (f"Apply AO with AO x B + (1 - B) x LO*M: the plate's {int(on_plate.sum())} texels the AO "
                          f"alone, {moved} of the floor's changed by its LO")
        # Mean: the plate's LO baked, then its mean on every texel
        plate.fss_ao_bake.lo_flatten = 'ON'
        tb.refresh()
        lo_now = store._state['items'][store._state['by_object']['FL_PLATE']]['lo_grades']
        assert lo_now['lo'] == 'MISSING', lo_now
        bake(['FL_PLATE'])
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        _f, p_mean = shown()
        mean = apply_mod.lo_mean(store.bake_folder(), store._state['by_object']['FL_PLATE']) * 65535.0
        assert np.ptp(p_mean) <= 1.0 and abs(float(p_mean.mean()) - mean) <= 1.0, (np.ptp(p_mean), p_mean.mean(),
                                                                                   mean)
        plate.fss_ao_bake.lo_flatten = 'OFF'  # decision 54: Mean kept until a bake
        p_stem = store._state['by_object']['FL_PLATE']
        assert store._state['items'][p_stem]['lo_grades']['lo'] == 'FLATTEN'
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        assert np.ptp(shown()[1]) <= 1.0, 'Off used before a bake'
        bake(['FL_PLATE'], scope='AUTO', refresh=False)  # the panel's way: no Refresh after the bake
        assert 'FL_PLATE: Flatten LO Off (as baked) recorded (no rays)' in log_tail(), log_tail()
        # the record used at once: the shown preview copied again, the grade up to date, without a Refresh
        p_item = store._state['items'][p_stem]
        assert p_item['lo_flat'] is None and p_item['lo_grades']['lo'] == 'UP_TO_DATE', p_item['lo_grades']
        _f, p_now = shown()
        assert np.ptp(p_now) > 1000, ('the shown preview still flat after the record', np.ptp(p_now))
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        _f, p_off = shown()
        assert np.ptp(p_off) > 1000, np.ptp(p_off)
        tb.refresh()
        assert bpy.ops.fss.ao_preview_off() == {'FINISHED'}
        found['mean'] = (f"Mean: the plate flat at its mean LO {mean / 65535.0:.4f}; Off: Mean kept until a bake "
                         f"recorded Off (no rays), then its spread {np.ptp(p_off):.0f}")
    finally:
        plate.fss_ao_bake.lo_flatten = floor.fss_ao_bake.lo_flatten = 'OFF'
        for k, v in keep.items():
            setattr(s, k, v)
    FOUND['flatten'] = '; '.join(found.values())
    print(f"PASS: test_flatten ({time.time() - t0:.1f} s; {FOUND['flatten']})")


def test_fallback():
    """LO baker journal decision 5 with the OptiX baker journal's decision 22: Baker Auto, the baker missing or ending
    during the master: Cycles bakes it, LO 1 within 2 % under the hemisphere, the log says why."""
    t0 = time.time()
    blend = new_scene('fallback')
    plane('PLANE', material('BLACK', (0.0, 0.0, 0.0)), size=1.0)
    hemisphere()
    s = bpy.context.scene.fss_ao_bake
    s.baker = 'AUTO'
    s.lo_samples = 256
    save(blend)
    tb.refresh()
    seen = []
    missing = str(WORK / 'no_such_baker' / 'aobaker.exe')
    for case, env, why in (('missing', {'FSS_AO_BAKER_EXE': missing},
                            'LO and GI of 1 master(s) by Cycles (FSS OptiX cannot run here: FSS OptiX is not installed'),
                           ('killed', {'FSS_LO_BAKE_TEST_KILL_BAKER': '1'}, 'FSS OptiX failed (PLANE, tile 1 of 1')):
        bake(['PLANE'], env=env, lo_by='Cycles')
        log = Path(store.bake_folder(), 'bake.log').read_text(encoding='utf-8')
        assert why in log, (case, log_tail())
        if case == 'killed':
            assert 'LO and GI of 1 master(s) by FSS OptiX' in log and 'Cycles from here on' in log, log_tail()
        r = lo_read('PLANE')
        lo = r['lo'][r['inside']]
        worst = float(np.abs(lo - 1.0).max())
        assert worst <= 0.02, (case, worst)
        lay = r['entry']['lo']['layers']['lo']
        assert lay['baker'] == 'Cycles' and lay['baker_why'], lay
        seen.append(f"{case}: by Cycles, LO within {worst * 100:.2f} % of 1, why: {lay['baker_why'][:80]}")
    s.baker, s.lo_samples = BAKER, 1024
    FOUND['13'] = '; '.join(seen)
    print(f"PASS: test_fallback ({time.time() - t0:.1f} s; {FOUND['13']})")


def occlusion_numpy(ao, lo, formula, level, contrast, pivot, base):
    """Session 34: the Preview's formula (ao_bake_preview.build's nodes) on 16-bit values, quantized as Apply."""
    a, lo_ = ao.astype(np.float64) / 65535.0, lo.astype(np.float64) / 65535.0
    m = np.minimum(np.maximum(level * np.power(lo_ / pivot, contrast), 0.0), 1.0)  # decision 32
    v = base * a + (1.0 - base) * m if formula == 'AO_LO_MIX' else a * (base + (1.0 - base) * m)  # decision 38
    return np.rint(np.clip(v, 0.0, 1.0) * 65535.0)


@tb.old_mesh_rule  # bake decision 117: written for the rule before it
def test_apply_occlusion():
    """Session 34, finish lines 2 to 6: Apply AO's Occlusion (decision 39). A plane with AO and LO masters and a plane
    with an AO master only, one texture set; Apply into a separate greyscale file at the Preview's size."""
    t0 = time.time()
    RES = 512
    blend = new_scene('occlusion')
    mat = material('OC_M', (0.5, 0.5, 0.5), size=RES)
    rect = (100.5 / RES, 100.5 / RES, 164.5 / RES, 164.5 / RES)  # test_preview's plane
    pl = plane('OC', mat, size=0.25, n=4, uv_rect=rect)
    plane('OC_AO', mat, size=0.25, n=4, location=(2.0, 0.0, 0.0),
          uv_rect=(300.5 / RES, 300.5 / RES, 364.5 / RES, 364.5 / RES))
    tb.cube('OC_OCC', (0.09, 0.09, 0.0), material('OC_OCC_M', (0.5, 0.5, 0.5)), 0, size=0.06)
    tb.cube('OC_OCC2', (2.09, 0.09, 0.0), bpy.data.materials['OC_OCC_M'], 0, size=0.06)
    hemisphere()
    save(blend)
    s = bpy.context.scene.fss_ao_bake
    keep = dict(output_folder=s.output_folder, lo_samples=s.lo_samples, apply_occlusion=s.apply_occlusion,
                **{k: getattr(s, k) for k in ('preview_lo_level', 'preview_lo_contrast', 'preview_lo_pivot',
                                              'preview_lo_base')})
    out = WORK / 'occlusion_out'
    if out.exists():
        shutil.rmtree(out)
    s.output_folder, s.lo_samples, s.bake_ao = str(out), 256, True
    s.bake_lo = s.bake_gi = False
    bake(['OC_AO'])  # the AO alone: no LO master
    s.bake_lo = True
    bake(['OC'])
    items = store._state['items']
    lo_of = {n: (items[store._state['by_object'][n]].get('lo_grades') or {}).get('lo', 'MISSING')
             for n in ('OC', 'OC_AO')}
    assert lo_of == {'OC': 'UP_TO_DATE', 'OC_AO': 'MISSING'}, lo_of
    found = {}
    try:
        def applied(formula, name, **kw):
            s.apply_occlusion = formula
            rep_ = tb.apply_set('OC_M', file_name=name, **kw)
            path = out / name
            return tb.read(str(path))[0][..., 0].astype(np.int64), rep_, tb.file_hash(path)

        ao0, rep0, hash0 = applied('AO', 'occ_ao.png')
        assert 'occlusion' not in rep0, rep0
        # the Preview's own inputs at the same size (test_preview's way): LO in red, AO in green
        s.preview_resolution, s.preview_layer = str(RES), 'AO_LO_MIX'
        s.preview_depth = 'FLOAT'  # decision 67: the 16-bit values exactly
        tb.select(['OC', 'OC_AO'])
        assert bpy.ops.fss.ao_preview() == {'FINISHED'}
        inp = np.rint(tb.pv_image('OC_M', RES)[..., :3].astype(np.float64) * 65535.0)
        assert bpy.ops.fss.ao_preview_off() == {'FINISHED'}
        pv_lo, pv_ao = inp[..., 0], inp[..., 1]
        # the texels with an AO value and an LO value: the copies' written masks at that size
        masks = {}
        for kind in ('ao', 'lo'):
            t_ = apply_mod.PreviewTarget(mat, kind, RES)
            r_ = apply_mod._finish(apply_mod.apply_set_steps(bpy.context, mat, kind=kind, target=t_))
            assert not r_.get('error'), r_
            masks[kind] = t_.written
        both = masks['ao'] & masks['lo']
        on_ao = tb.faces_mask('OC_AO', RES, RES)
        assert both.sum() > 3000 and on_ao.sum() > 3000 and not (both & on_ao).any(), (both.sum(), on_ao.sum())
        assert np.array_equal(pv_ao[masks['ao']], ao0[masks['ao']]), 'the Preview AO is not the AO file'
        # M under 1 on most texels (the plane is mostly in full light: M 1 there gives the AO back), and the defaults
        sets = (('AO_LO_MIX', (0.5, 0.5, 1.0, 0.3)), ('AO_BASE_LOM', (0.4, 1.0, 1.0, 0.3)),
                ('AO_LO_MIX', (0.18, 1.0, 0.18, 0.21)), ('AO_BASE_LOM', (0.3, 2.0, 1.0, 0.6)))
        reds = []
        for k, (formula, (lv, ct, pv, b)) in enumerate(sets):
            s.preview_lo_level, s.preview_lo_contrast, s.preview_lo_pivot, s.preview_lo_base = lv, ct, pv, b
            f32 = [float(np.float32(x)) for x in (lv, ct, pv, b)]  # the properties are float32
            red, rep_, _h = applied(formula, f'occ_{k}.png')
            occ = rep_['occlusion']
            assert occ['formula'] == formula and [occ[n] for n in ('level', 'contrast', 'pivot', 'base')] == [
                round(x, 4) for x in f32], occ
            assert occ['px'] == int(both.sum()) and occ['lo_missing'] == [('OC_AO', 'missing')], occ
            lines = apply_mod.report_lines(rep_)
            assert any(apply_mod.OCCLUSION_NAMES[formula] in ln for ln in lines), lines
            assert '  no LO, the AO alone: OC_AO (missing)' in lines, lines
            want = occlusion_numpy(pv_ao, pv_lo, formula, *f32)
            d3 = float(np.abs(red - want)[both].max())  # finish line 3
            assert d3 <= 1.0, (formula, d3)
            assert np.array_equal(red[~both], ao0[~both]), 'texels without an LO value changed'  # finish line 4
            moved = int(np.count_nonzero(red[both] != ao0[both]))
            expect = int(np.count_nonzero(want[both] != ao0[both]))  # where the formula gives other than the AO
            assert moved > 100 and abs(moved - expect) <= 0.01 * both.sum(), (formula, moved, expect)
            reds.append(red)
            found[f'{k}'] = (f"{formula} Level {lv:g} Contrast {ct:g} Pivot {pv:g} B {b:g}: at most {d3:.0f} step "
                             f"from the formula on {int(both.sum())} texels, {moved} differ from the AO (the formula: "
                             f"{expect})")
        # finish line 5: other values and the formula change the red as the formula says (each checked above)
        changed = [int(np.count_nonzero(reds[i][both] != reds[j][both])) for i, j in ((0, 1), (0, 2), (1, 3))]
        assert all(c > 100 for c in changed), changed
        found['changed'] = f'texels changed between the sets: {changed}'
        # occlusion-dither journal hand-off 2 (decision 1): the Dither after the Occlusion, the first set's values
        s.preview_lo_level, s.preview_lo_contrast, s.preview_lo_pivot, s.preview_lo_base = sets[0][1]
        red_d, rep_d, _h = applied('AO_LO_MIX', 'occ_dither.png', dither='ON')
        cover = tb.faces_mask('OC', RES, RES) | on_ao
        mips_d, rest_d = core.native_copy().dither_model(reds[0].astype(np.uint16), red_d.astype(np.uint16),
                                                          mask=cover)
        dd = rep_d['dither']
        assert dd['band'] > 0 and rest_d['outside'] == 0 and mips_d[0]['most_moved'] <= 1, (dd, rest_d, mips_d[0])
        assert rep_d['occlusion']['px'] == int(both.sum()), rep_d['occlusion']
        found['dither'] = (f"Dither after AO with LO: {dd['band']} px in bands, {dd['levels']} moved a level, within "
                           f"one level of the undithered file, the rest byte for byte")
        red, rep_, hash1 = applied('AO', 'occ_ao.png')
        assert hash1 == hash0 and np.array_equal(red, ao0) and 'occlusion' not in rep_, 'Occlusion AO again'
        found['again'] = 'Occlusion AO again: the AO file byte for byte'
        # an LO master whose mesh changed: applied, reported (decision 85's rule)
        s.preview_lo_level, s.preview_lo_contrast, s.preview_lo_pivot, s.preview_lo_base = 0.6, 0.5, 0.25, 0.3
        pl.data.vertices[0].co.z += 0.001
        pl.data.update()
        tb.refresh()
        _red, rep_s, _h = applied('AO_LO_MIX', 'occ_stale.png')
        assert rep_s['occlusion']['lo_stale'] == ['OC'] and rep_s['occlusion']['px'] == int(both.sum()), rep_s
        assert '  LO: mesh changed since its bake, applied anyway: OC' in apply_mod.report_lines(rep_s)
        found['stale'] = 'an LO master of another mesh: applied, reported'
        pl.data.vertices[0].co.z -= 0.001
        pl.data.update()
        tb.refresh()
        # finish line 6: the combine's time on a 4096 px target (a measurement)
        _red, rep_4k, _h = applied('AO_BASE_LOM', 'occ_4096.png', resolution='4096')
        o4 = rep_4k['occlusion']
        assert rep_4k['size'] == [4096, 4096], rep_4k['size']
        found['4096'] = (f"4096 px: the combine {o4['seconds']:.3f} s, the LO copy {o4['lo_seconds']} s, the whole "
                         f"Apply {rep_4k['seconds']} s")
    finally:
        for k, v in keep.items():
            setattr(s, k, v)
        s.bake_gi = True
    FOUND['14'] = '; '.join(found.values())
    print(f"PASS: test_apply_occlusion ({time.time() - t0:.1f} s; {FOUND['14']})")


def test_lo_poses():
    """Decision 47: the LO's own pose count. A mover with AO Frames 4 of its own and Default Settings' Frames 1 bakes its LO in one
    view (its AO's item keeps 4 poses); its own LO Poses 3 makes the LO Settings Changed, a bake makes it 3 views (Most
    Lit, the frames stored) and up to date; the AO Poses do not touch the LO's grade; an LO master baked before
    decision 47 (no frames stored) is up to date only when it was one pose and one is wanted."""
    t0 = time.time()
    blend = new_scene('lo_poses')
    grey = material('GREY_M', (0.5, 0.5, 0.5))
    mv = plane('MV', grey, size=0.2, location=(0.0, 0, 0))
    plane('PLATE', grey, size=1.2, sv=0.5, location=(0.3, 0, -0.05))  # MV moves against it: the AO's poses
    plane('CEIL', grey, size=0.4, location=(-0.05, 0, 0.12))  # over MV at the start of its path
    mv.fss_ao_bake.lo_flatten = 'OFF'  # as baked (decision 73: the default)
    mv.keyframe_insert('location', frame=1)
    mv.location.x = 0.6
    mv.keyframe_insert('location', frame=50)
    bpy.context.scene.frame_set(1)
    hemisphere()
    save(blend)
    s = bpy.context.scene.fss_ao_bake
    s.lo_samples, s.bake_gi = 64, False
    mv.fss_ao_bake.poses = 4  # bake panel decision 79: Default Settings' Frames are the AO's and the LO's
    tb.refresh()

    def item():
        return store._state['items'][store._state['by_object']['MV']]

    def grade():
        tb.refresh()
        return item()['lo_grades']['lo']
    assert item().get('mover') and len(item().get('poses') or ()) == 4 and item().get('lo_poses') is None, (
        item().get('poses'), item().get('lo_poses'))
    bake(['MV'])
    lay = entry_of('MV')[0]['lo']['layers']['lo']
    assert lay['views'] == 1 and not lay['most_lit'] and lay['poses'] is None, lay
    assert grade() == 'UP_TO_DATE', grade()
    mv.fss_ao_bake.lo_poses = 3
    assert grade() == 'SETTINGS', grade()
    frames = list(item()['lo_poses'])
    assert len(frames) == 3, frames
    bake(['MV'])
    lay = entry_of('MV')[0]['lo']['layers']['lo']
    assert lay['views'] == 3 and lay['most_lit'] and lay['poses'] == [frames], lay
    assert grade() == 'UP_TO_DATE', grade()
    mv.fss_ao_bake.poses = 6  # the AO's poses: the LO stays up to date
    g6 = grade()
    assert len(item()['poses']) == 6 and g6 == 'UP_TO_DATE', (item()['poses'], g6)
    # an LO master of before decision 47: no frames stored
    folder = store.bake_folder()
    path = Path(folder, 'index.json')
    import json
    raw = json.loads(path.read_text(encoding='utf-8'))
    stem = store._state['by_object']['MV']
    del raw['masters'][stem]['lo']['layers']['lo']['poses']
    path.write_text(json.dumps(raw), encoding='utf-8')
    old_multi = grade()  # baked in 3 poses, 3 wanted: frames unknown, so Settings Changed
    mv.fss_ao_bake.lo_poses = 0
    raw['masters'][stem]['lo']['layers']['lo']['most_lit'] = False
    path.write_text(json.dumps(raw), encoding='utf-8')
    old_one = grade()  # one pose baked (not Most Lit), one wanted
    raw['masters'][stem]['lo']['layers']['lo']['most_lit'] = True
    path.write_text(json.dumps(raw), encoding='utf-8')
    old_most = grade()  # several poses baked, one wanted
    assert (old_multi, old_one, old_most) == ('SETTINGS', 'UP_TO_DATE', 'SETTINGS'), (old_multi, old_one, old_most)
    s.lo_samples, s.bake_gi = 1024, True
    FOUND['16'] = (f"AO Poses 4 and LO Poses 1: LO in 1 view; the object's LO Poses 3: Settings Changed, then 3 views "
                   f"(frames {frames}) up to date; AO Poses 6: LO still up to date; an entry without frames: "
                   f"{old_multi.lower()} (several poses wanted), {old_one.lower()} (one baked, one wanted), "
                   f"{old_most.lower()} (several baked, one wanted)")
    print(f"PASS: test_lo_poses ({time.time() - t0:.1f} s; {FOUND['16']})")


@tb.old_mesh_rule  # bake decision 117: written for the rule before it
def test_new_layout():
    """Under the rule before bake panel decision 62 (core.LAYER_LAYOUTS off; tests/test_layer_layouts.py tests the
    layout of each layer): its masters shared one layout."""
    keep = core.LAYER_LAYOUTS
    core.LAYER_LAYOUTS = False
    try:
        _test_new_layout()
    finally:
        core.LAYER_LAYOUTS = keep


def _test_new_layout():
    """Decision 57: each layer keeps its own layout. A bake of Albedo alone for a changed mesh gives the albedo a new
    layout; the AO and curvature move with the old layout into <stem>.o1, graded Mesh Changed, and Apply finds them
    there (Apply's question lists them); baking them again brings them into the current layout and deletes o1."""
    t0 = time.time()
    blend = new_scene('new_layout')
    grey = material('GREY_M', (0.5, 0.5, 0.5))
    p = plane('P', grey, size=0.5, n=4)
    plane('W', grey, size=0.5, location=(0, 0.3, 0.2), axis='-y')
    save(blend)
    s = bpy.context.scene.fss_ao_bake
    s.bake_lo = s.bake_gi = False
    s.bake_ao, s.curvature = True, True
    bake(['P'])
    folder = store.bake_folder()
    stem = store._state['by_object']['P']
    o1 = core.layout_stem(stem, 'o1')

    def have(key):
        out = [g for g in ('ao', 'curv') if Path(core.image_paths(folder, key, g)[0]).is_file()]
        return out + [g for g in core.CHANNEL_GROUPS if all(Path(q).is_file() for q in core.channel_paths(folder,
                                                                                                          key, g))]
    assert have(stem) == ['ao', 'curv'], have(stem)
    old_map = core.master_paths(folder, stem)[1]
    old_bytes = Path(old_map).read_bytes()
    s.bake_ao, s.curvature, s.bake_albedo = False, False, True
    p.data.vertices[0].co.z += 0.02
    p.data.update()
    tb.refresh()
    tb.select(['P'])
    res = bpy.ops.fss.ao_bake_start(scope='SELECTED', hidden=True, wait=True)  # no question at the bake
    assert res == {'FINISHED'}, res
    tb.refresh()
    main, older = have(stem), have(o1)
    entry = entry_of('P')[0]
    item = store._state['items'][stem]
    said = [ln for ln in log_tail(60).splitlines() if 'kept in its older layout' in ln]
    assert main == ['albedo'] and older == ['ao', 'curv'], (main, older, log_tail())
    assert Path(core.master_paths(folder, o1)[1]).read_bytes() == old_bytes, 'o1 is not the old layout'
    assert sorted(entry['older']['o1']['groups']) == ['ao', 'curv'], entry.get('older')
    assert item['grade'] == 'MESH' and item['ch_grades'] == {'albedo': 'UP_TO_DATE'}, (item['grade'],
                                                                                        item['ch_grades'])
    assert said and 'AO, Curvature kept in its older layout' in said[-1], said
    s.apply_ao, s.apply_cm = True, True
    try:
        listed = apply_mod.outdated_layers(bpy.context, [grey])
    finally:
        s.apply_ao = s.apply_cm = False
    assert listed == [('P', ['AO', 'Curvature'])], listed
    # the AO and curvature baked again: into the current layout, o1 deleted
    s.bake_ao, s.curvature, s.bake_albedo = True, True, False
    tb.select(['P'])
    res = bpy.ops.fss.ao_bake_start(scope='SELECTED', hidden=True, wait=True)
    assert res == {'FINISHED'}, res
    tb.refresh()
    main2, older2 = have(stem), have(o1)
    entry = entry_of('P')[0]
    item = store._state['items'][stem]
    left = [q for q in os.listdir(folder) if q.startswith(o1 + '.')]
    assert main2 == ['ao', 'curv', 'albedo'] and older2 == [] and not left, (main2, older2, left)
    assert 'older' not in entry and item['grade'] == 'UP_TO_DATE', (entry.get('older'), item['grade'])
    s.bake_lo = s.bake_gi = True
    FOUND['17'] = (f"mesh changed, Albedo alone: {', '.join(main)} in the new layout, {', '.join(older)} kept in o1 "
                   f"(grade MESH, the log '{said[-1].strip()}'), Apply's question lists {listed}; AO and "
                   f"curvature baked again: {', '.join(main2)} in the current layout, o1 deleted")
    print(f"PASS: test_new_layout ({time.time() - t0:.1f} s; {FOUND['17']})")


def _blend_expect(mode, weight, old, new, take_new=None):
    a, b = old.astype(np.float32) / 65535.0, new.astype(np.float32) / 65535.0
    if take_new is not None and mode != 'AVERAGE':
        out = np.where(take_new, b, a)
    elif mode == 'LIGHTEST':
        out = np.maximum(a, b)
    elif mode == 'DARKEST':
        out = np.minimum(a, b)
    elif mode == 'MULTIPLY':
        out = a * b
    else:
        out = a * (1.0 - weight) + b * weight
    return core.quantize16(out)


def ab_report():
    from fss_blender_tools import ao_bake as ab
    return ab._state(bpy.context).report


def _blend_run(names, keep):
    """A Blend Run of these objects through Run (hidden, waiting), its scratch folder copied to keep before the mix
    removes it. Returns Run's result."""
    from fss_blender_tools import ao_bake_blend as blend_mod
    tb.select(names)
    real = shutil.rmtree

    def keeping(path, *a, **k):
        if os.path.basename(str(path)) == blend_mod.SCRATCH and os.path.isdir(path) and keep is not None:
            if os.path.isdir(keep):
                real(keep)
            shutil.copytree(path, keep)
        return real(path, *a, **k)
    shutil.rmtree = keeping
    try:
        return bpy.ops.fss.ao_run(hidden=True, wait=True)
    finally:
        shutil.rmtree = real


def test_blend_run():
    """Decision 70: Blend Run. A floor baked (Replace) with a plate over its left end at frame 1; at frame 50 the
    plate is over its right end and a Blend Run mixes the new pose into the AO, LO and GI masters: every texel the
    mode's formula on the master before and the scratch bake (Most Lit, Darkest, Multiply, Average 0.3; GI by the
    LO's choice, Average by the weight) within one 16-bit step; the bake in one view, at the current frame; the
    blends recorded, the grades and the bake's records as before; Undo Blend puts every image back byte for byte and
    the records as they were. A shared mesh: one selected copy bakes that copy alone, two selected their average; an
    object without a master is refused and nothing is baked."""
    from fss_blender_tools import ao_bake_blend as blend_mod
    t0 = time.time()
    blend = new_scene('blend_run')
    grey = material('GREY_M', (0.5, 0.5, 0.5))
    floor = plane('FLOOR', grey, size=1.2, sv=0.5, location=(0, 0, 0))
    mv = plane('MV', grey, size=0.3, location=(-0.4, 0, 0.06))
    mv.keyframe_insert('location', frame=1)
    mv.location.x = 0.4
    mv.keyframe_insert('location', frame=50)
    me_t = plane('T1', grey, size=0.3, location=(0, 0.6, 0)).data
    t2 = bpy.data.objects.new('T2', me_t)
    bpy.context.scene.collection.objects.link(t2)
    t2.location = (0.0, -0.6, 0.0)
    plane('LID', grey, size=0.4, location=(0, -0.6, 0.05))  # over T2 only: the copies differ
    plane('LONE', grey, size=0.2, location=(0, 1.5, 0))
    gl = plane('GL', grey, size=0.3, location=(1.2, 1.0, 0))  # decision 75: four faces of a glass material
    gl.data.materials.append(material('BR_MAT_GLASS', (0.5, 0.5, 0.5)))
    for poly in list(gl.data.polygons)[:4]:
        poly.material_index = 1
    bpy.context.scene.frame_set(1)
    hemisphere()
    save(blend)
    s = bpy.context.scene.fss_ao_bake
    s.bake_ao, s.distance, s.lo_samples = True, 0.15, 64
    tb.refresh()
    bake(['FLOOR', 'T1', 'T2', 'GL'])
    tb.refresh()
    # light-occlusion journal decision 75: an object with faces of a former skip material is up to date after its
    # bake (its mesh key the bake's own; its master holds every face)
    git = store._state['items'][store._state['by_object']['GL']]
    n_gl = len(gl.data.polygons) * 2
    assert git.get('all_tris') == n_gl == entry_of('GL')[0]['tris'], (git.get('all_tris'), n_gl)
    assert git['grade'] == 'UP_TO_DATE' and git['lo_base'].get('lo') == 'UP_TO_DATE', (git['grade'], git['lo_base'])
    folder = store.bake_folder()
    entry0, stem = entry_of('FLOOR')
    kinds = ['ao', 'lo', 'gi_r', 'gi_g', 'gi_b']

    def images(st):
        return {k: core.jxl().read_whole(core.image_paths(folder, st, k)[0]) for k in kinds}
    before = images(stem)
    files0 = {k: Path(core.image_paths(folder, stem, k)[0]).read_bytes() for k in kinds}
    grades0 = (store._state['items'][stem]['lo_grades'], store._state['items'][stem]['grade'])
    bpy.context.scene.frame_set(50)
    s.run_kind = 'BLEND'
    keep = str(WORK / 'blend_run_scratch')
    got = {}
    for mode, weight in (('LIGHTEST', 0.5), ('DARKEST', 0.5), ('MULTIPLY', 0.5), ('AVERAGE', 0.3)):
        s.blend_mode, s.blend_weight = mode, weight
        res = _blend_run(['FLOOR'], keep)
        assert res == {'FINISHED'}, (mode, res)
        job = __import__('json').loads(Path(keep, 'job.json').read_text(encoding='utf-8'))
        assert all(it.get('poses') is None for it in job['items']) and len(job['items']) == 2, job['items']
        assert not any(it.get('cm') or it.get('channels') for it in job['items']), job['items']
        new = {k: core.jxl().read_whole(core.image_paths(keep, stem, k)[0]) for k in kinds}
        after = images(stem)
        take = None
        if mode == 'LIGHTEST':
            take = new['lo'] > before['lo']
        elif mode in ('DARKEST', 'MULTIPLY'):
            take = new['lo'] < before['lo']
        worst = 0
        for k in kinds:
            want = _blend_expect(mode, weight, before[k], new[k], take if k.startswith('gi') else None)
            worst = max(worst, int(np.abs(after[k].astype(np.int64) - want).max()))
        assert worst <= 1, (mode, worst)
        changed = int((after['lo'] != before['lo']).sum())
        assert changed > 0, mode
        e, _s = entry_of('FLOOR')
        assert e['ao_blends'][-1]['mode'] == mode and e['lo']['blends'][-1]['groups'] == ['lo', 'gi'], e['lo']
        assert e['ao_blends'][-1]['frame'] == 50.0, e['ao_blends']
        assert e['baked_at'] == entry0['baked_at'] and e['lo']['layers'] == entry0['lo']['layers'], 'records changed'
        tb.refresh()
        assert store._state['items'][stem]['lo_grades'] == grades0[0], store._state['items'][stem]['lo_grades']
        tb.select(['FLOOR'])
        assert bpy.ops.fss.ao_blend_undo() == {'FINISHED'}
        assert all(Path(core.image_paths(folder, stem, k)[0]).read_bytes() == files0[k] for k in kinds), mode
        e, _s = entry_of('FLOOR')
        assert 'ao_blends' not in e and 'blends' not in e['lo'], (e.get('ao_blends'), e['lo'].get('blends'))
        got[mode] = (changed, worst)
    assert not os.path.isdir(blend_mod.scratch_folder(folder)), 'scratch left'
    # a shared mesh: the selected copies only
    tstem = store._state['by_object']['T1']
    for sel, want in ((['T2'], ['T2']), (['T1', 'T2'], ['T1', 'T2'])):
        s.blend_mode = 'LIGHTEST'
        assert _blend_run(sel, keep) == {'FINISHED'}, sel
        job = __import__('json').loads(Path(keep, 'job.json').read_text(encoding='utf-8'))
        for it in job['items']:
            assert it['key'] == tstem and [c['object'] for c in it['copies']] == want, it
            assert it['combine'] == 'AVERAGE' and all(c.get('poses') is None for c in it['copies']), it
        e, _s = entry_of('T1')
        assert e['ao_blends'][-1].get('copies') == want, e['ao_blends']
    # decision 75: the object with glass faces is blended, not refused as changed
    s.blend_mode = 'LIGHTEST'
    assert _blend_run(['GL'], keep) == {'FINISHED'}, ab_report()
    e, _s = entry_of('GL')
    assert e['ao_blends'][-1]['mode'] == 'LIGHTEST' and e['lo']['blends'][-1]['groups'] == ['lo', 'gi'], e['lo']
    # refused: no master
    s.bake_ao = True
    res = _blend_run(['LONE'], None)
    assert res == {'CANCELLED'}, res
    from fss_blender_tools import ao_bake as ab
    report = ab._state(bpy.context).report
    assert 'LONE: not blended: AO: no AO master yet' in report, report
    s.run_kind, s.blend_mode, s.blend_weight, s.lo_samples = 'REPLACE', 'LIGHTEST', 0.5, 1024
    bpy.context.scene.frame_set(1)
    FOUND['19'] = (f"Blend Run on a floor at frame 50 over its frame-1 bake: "
                   + ', '.join(f'{m} {c} LO texels changed, worst {w} step(s)' for m, (c, w) in got.items())
                   + "; Undo Blend byte for byte; a shared mesh's selected copies only; LONE refused")
    print(f"PASS: test_blend_run ({time.time() - t0:.1f} s; {FOUND['19']})")


# test_copies_poses bakes a mover in 5 frames: not in the full run (bake panel journal decision 56), run by
# tests/multi_pose_bakes.py (-- only=test_copies_poses)
TESTS = ('test_calibration', 'test_box', 'test_colour', 'test_left_out', 'test_own_blockers', 'test_staleness',
         'test_preview', 'test_flatten', 'test_loss_scale', 'test_preview_kept', 'test_fallback',
         'test_apply_occlusion', 'test_bake_keeps_copies', 'test_preview_memory', 'test_lo_poses', 'test_new_layout',
         'test_blend_run')

if __name__ == '__main__':
    t0 = time.time()
    names = TESTS
    if '--' in sys.argv and any(a.startswith('only=') for a in sys.argv):
        names = next(a for a in sys.argv if a.startswith('only='))[5:].split(',')
    for name in names:
        globals()[name]()
    print('LO GI BAKE: ' + '; '.join(f'{k}: {v}' for k, v in FOUND.items()))
    print(f"{'SELECTED ' if names != TESTS else ''}LO GI BAKE TESTS PASSED with {LO_BY} ({time.time() - t0:.1f} s)")
