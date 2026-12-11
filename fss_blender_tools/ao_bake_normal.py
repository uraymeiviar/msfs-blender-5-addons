"""Bake: the Normal layer's To Master, in the second Blender (bake-panel redesign journal 20261209.bake-panel-redesign.md,
hand-off 6: decisions 11, 42, 43, 59 and 61).

Loaded by ao_bake_runner.py by file path (like ao_bake_source.py) and given the runner's globals (init). A To Master
job's item whose channels hold 'normal' writes the master's object-space normal, <stem>.normal.jxl (float32 RGB,
lossless JPEG XL, the C++ DLL's), in a layout of its own (decision 62: <stem>.normal.map and <stem>.normal.npz, laid
out by the Normal's own Master UV Layout and Master Density, item['nm_layout']; it never reads the AO master's layout),
from the object's source (SET['sources']['normal'], ao_bake_store.source_specs):

- Texture Slot: the texture in the normal slot of each face's texture set, read through the texture set's UV map;
- Texture File: a file of the object's, read through the UV map it names (the texture set's when none);
  either read in tangent space (the UV map's MikkTSpace frame, Blender's calc_tangents; DirectX, green down, the MSFS
  rule) or in object space, as the source's Space says;
- Material: Cycles' Normal bake in object space of what the material's shader gives (each slot's material as it is,
  on the bake meshes of the material channels: the core and the skirt of each tile);
- Mesh: the corner normals interpolated (a flat normal map).

Replace only (P-6c: Most Lit, Darkest, Multiply and Average are rules for values, not directions). Graded by its mesh
alone (decision 59). Every per-texel step is the DLL's (decision 61): the coverage of each tile
(ao_bake_copy.source_window with a constant, the To Master texels of hand-off 3b), the composition's map
(ao_bake_core.bake_paged_multi, the face of every texel), the texel values (normal_master: each filled texel's face at
its centre; normal_tile and normal_grow for a Cycles bake), the file (normal_write_tiles). This module plans, reads
Blender's data (UVs, corner normals, tangents) and keeps the records.

Paged (review of hand-off 7): the master's map, its values and (Material) the baked texels live in page files of the
bake folder (<stem>.normal.*.page, memory-mapped, removed when the item ends), and the file is written in libjxl's
groups (normal_write_tiles, streamed): no array of the master's size is held in memory. The job's test_normal_write
(tests) asks for the path before it: 'WHOLE' (arrays in memory, normal_write) or 'CHUNKED' (paged, libjxl's chunked
input without its streaming: the same bytes as 'WHOLE')."""

import os
import tempfile
import time

import bpy
import numpy as np

R = None  # the runner's globals (init)
core = None
WORDS = {'TEXTURE_SLOT': 'Texture Slot', 'TEXTURE_FILE': 'Texture File', 'MATERIAL': 'Material', 'MESH': 'Mesh'}
SPACE_WORDS = {'TANGENT': 'tangent space', 'OBJECT': 'object space'}
GROW = 8  # Material: the steps a Cycles bake's texels grow into the map's other filled texels (the gutter's fill)


class _Pages:
    """Arrays of the master's size: memory-mapped page files in the bake folder (paged), or in memory (whole).
    A page file is a temporary file deleted when its last handle closes (close(), or the process's end)."""

    def __init__(self, folder, stem, paged):
        self.folder, self.stem, self.paged = folder, stem, paged
        self.files = []

    def zeros(self, name, shape, dtype):
        if not self.paged:
            return np.zeros(shape, dtype)
        f = tempfile.TemporaryFile(dir=self.folder, prefix=f'{self.stem}.normal.{name}.', suffix='.page')
        self.files.append(f)
        return np.memmap(f, dtype, 'w+', shape=tuple(shape))  # a new file's bytes are zero

    def close(self):
        for f in self.files:
            f.close()
        self.files = []


class _Globals:
    def __init__(self, d):
        self.__dict__ = d


def init(runner_globals, core_module):
    global R, core
    R = _Globals(runner_globals)
    core = core_module


class SourceMissing(ValueError):
    """The object has no such source: the layer is skipped with why."""


def tangent_frames(obj, dg, uv_name, ev):
    """(tangent (T, 3, 3), sign (T, 3)) of the evaluated mesh's loop triangles ev['loops'] for the UV map: Blender's
    MikkTSpace (Mesh.calc_tangents) of the evaluated mesh; a mesh with n-gons (which calc_tangents refuses) is
    computed on its loop triangles, as Blender renders it."""
    ev_obj = obj.evaluated_get(dg)
    me = ev_obj.to_mesh(preserve_all_data_layers=True, depsgraph=dg)
    try:
        if me.uv_layers.get(uv_name) is None:
            raise SourceMissing(f'no UV map {uv_name}')
        try:
            me.calc_tangents(uvmap=uv_name)
            n = len(me.loops)
            t = np.empty(n * 3, np.float32)
            me.loops.foreach_get('tangent', t)
            s = np.empty(n, np.float32)
            me.loops.foreach_get('bitangent_sign', s)
            loops = ev['loops']
            return (t.reshape(-1, 3)[loops].astype(np.float64), s[loops].astype(np.float64))
        except RuntimeError:
            pass
    finally:
        ev_obj.to_mesh_clear()
    return _triangle_frames(ev, uv_name)


def _triangle_frames(ev, uv_name):
    """calc_tangents of a mesh of the loop triangles (each a face, the vertices shared, the UVs and corner normals
    per corner): for a mesh with n-gons."""
    T = len(ev['tris'])
    me = bpy.data.meshes.new('FSS_NORMAL_FRAMES')
    try:
        me.vertices.add(len(ev['co']))
        me.vertices.foreach_set('co', np.asarray(ev['co'], np.float32).ravel())
        me.loops.add(T * 3)
        me.loops.foreach_set('vertex_index', np.asarray(ev['tris'], np.int32).ravel())
        me.polygons.add(T)
        me.polygons.foreach_set('loop_start', np.arange(0, T * 3, 3, dtype=np.int32))
        me.update(calc_edges=True)
        layer = me.uv_layers.new(name=uv_name)
        layer.uv.foreach_set('vector', np.asarray(ev['uv'][uv_name], np.float32).ravel())
        me.normals_split_custom_set(np.asarray(ev['cn'], np.float32).reshape(-1, 3).tolist())
        me.calc_tangents(uvmap=uv_name)
        t = np.empty(T * 9, np.float32)
        me.loops.foreach_get('tangent', t)
        s = np.empty(T * 3, np.float32)
        me.loops.foreach_get('bitangent_sign', s)
    finally:
        bpy.data.meshes.remove(me)
    return t.reshape(T, 3, 3).astype(np.float64), s.reshape(T, 3).astype(np.float64)


def plan_source(spec, obj, dg, item, ev, tri_src):
    """(ao_bake_copy.NormalSource or None for Material, words) of the item's source, or SourceMissing."""
    nat = core.native_copy()
    kind = spec.get('kind') or 'TEXTURE_SLOT'
    space = spec.get('space') or 'TANGENT'
    cn = np.ascontiguousarray(ev['cn'][tri_src], np.float64)
    if kind == 'MESH':
        return nat.NormalSource('MESH', cn), 'Mesh'
    if kind == 'MATERIAL':
        return None, 'Material'
    uv = spec.get('uv') or item['uv']
    if uv not in ev['uv']:
        raise SourceMissing(f'{WORDS.get(kind, kind)}: no UV map {uv}')
    mats = np.asarray(ev['mat'][tri_src], np.int64)
    rs = R.source_module()
    try:
        if kind == 'TEXTURE_FILE':
            path = spec.get('path') or ''
            if not path:
                raise SourceMissing('Texture File: no file chosen')
            textures = [rs.read_texture(path)]
            tex_of = np.zeros(len(tri_src), np.int64)
            words = f'Texture File {os.path.basename(path)}'
        elif kind == 'TEXTURE_SLOT':
            files = {int(k): v for k, v in (spec.get('files') or {}).items()}
            used = sorted(set(int(x) for x in np.unique(mats).tolist()))
            missing = [i for i in used if not files.get(i)]
            if missing:
                names = spec.get('materials') or {}
                raise SourceMissing('Texture Slot: no normal texture in ' + ', '.join(
                    str(names.get(str(i), f'slot {i}')) for i in missing))
            paths = sorted({files[i] for i in used})
            textures = [rs.read_texture(q) for q in paths]
            tex_of = np.array([paths.index(files[int(s)]) for s in mats.tolist()], np.int64)
            words = f"Texture Slot {', '.join(os.path.basename(q) for q in paths)}"
        else:
            raise SourceMissing(f'{kind}: not a source of the normal')
    except rs.SourceMissing as exc:
        raise SourceMissing(str(exc))
    if any(t.C < 3 for t in textures):
        raise SourceMissing(f'{words}: not an RGB texture')
    tangent = sign = None
    if space == 'TANGENT':
        tg, sg = tangent_frames(obj, dg, uv, ev)
        tangent, sign = tg[tri_src], sg[tri_src]
    src = nat.NormalSource('MAP', cn, space=space, uv=ev['uv'][uv][tri_src], tangent=tangent, sign=sign,
                           textures=textures, tex_of=tex_of)
    return src, f'{words} ({uv}, {SPACE_WORDS[space]})'


def normal_layout(item, mh, tri_src, pos, tris, cnm, uvpx, seam, poly):
    """Decision 62: (m, kept, its record) of the Normal master's own layout, as the runner's layout_for does for the
    master's (decisions 81, 107, 114; hand-off 1): kept while the mesh and its layout settings are the stored layout's
    (built again at its density, the stored islands when that differs), else a new one at the density its settings
    give."""
    s = dict(item.get('nm_layout') or core.LAYOUT_LEGACY)
    old = (R._index_entry(item['key']) or {}).get('normal') or {}
    _img, mp, npz = core.master_paths(R.FOLDER, item['key'], core.NORMAL)
    lay = None
    if old.get('mesh_hash') == mh and os.path.isfile(mp) and os.path.isfile(npz):
        try:
            with np.load(npz) as z:
                lay = core._layout(z)
        except (OSError, ValueError, KeyError):
            lay = None
        if lay is not None and not np.array_equal(np.asarray(lay['tri_src'], np.int64), np.asarray(tri_src, np.int64)):
            lay = None
    if s.get('method') == 'OBJECT_UV':
        m = core.object_uv_layout(pos, tris, cnm, uvpx, gutter=core.GUTTER)
        m['layout'] = dict(method='OBJECT_UV')
        if lay is not None and (lay.get('meta') or {}).get('object_uv') == m['object_uv'] and not core.same_layout(m, lay):
            return m, True, old
        return m, False, old
    if lay is not None and ((lay.get('meta') or {}).get('object_uv')
                            or core.layout_key(core.recorded_layout(old)) != core.layout_key(s)):
        lay = None
    if lay is not None:
        m = core.build_layout(pos, tris, cnm, float(lay['density']), s, seam=seam, poly=poly)
        if not core.same_layout(m, lay):
            return m, True, old
        try:
            return core.rebuild_layout(pos, tris, cnm, lay, s, seam=seam), True, old
        except ValueError as exc:
            R.log(f"  {item['name']}: the Normal's layout could not be used ({exc}): a new layout")
    D = core.layout_density(pos, tris, uvpx, s)
    if D <= 0:
        raise SourceMissing('no face with UV area')
    m = core.build_layout(pos, tris, cnm, D, s, seam=seam, poly=poly)
    return m, False, old


class _MapOnly:
    """The composition's codes of a To Master of the normal: a new layout's .normal.map written (and its .normal.npz
    at commit), a kept layout's compared with the stored map (map_differs, as ChannelWriter's 'check'); the codes kept
    whole (H, W), row 0 the bottom, for the texel values."""

    def __init__(self, folder, stem, W, H, mode, threads, codes):
        _img, self.map_path, self.npz = core.master_paths(folder, stem, core.NORMAL)
        self.W, self.H, self.mode, self.map_differs = int(W), int(H), mode, 0
        self.codes = codes  # (H, W) int32 of zeros, row 0 the bottom: a page file's when paged
        self.at = 0
        self.map = self._rows = self._buf = None
        if mode == 'write':
            self.map = core.map_writer(self.map_path + '.tmp', W, H, threads=threads)
        else:
            mW, mH, self._rows = core.map_rows(self.map_path)
            if (mW, mH) != (self.W, self.H):
                self._rows.close()
                raise ValueError(f'{self.map_path}: {mW} x {mH} px, the master is {W} x {H}')
            self._pos = 0

    def write_rows(self, values, codes):
        n = codes.shape[0]
        self.codes[self.H - self.at - n:self.H - self.at] = codes[::-1]
        self.at += n
        if self.map is not None:
            self.map.write(codes)
            return
        k = 0
        while k < n:
            if self._buf is None or self._pos >= len(self._buf):
                self._buf, self._pos = next(self._rows), 0
            take = min(n - k, len(self._buf) - self._pos)
            self.map_differs += int((self._buf[self._pos:self._pos + take] != codes[k:k + take]).sum())
            self._pos += take
            k += take

    def close(self):
        if self.map is not None:
            self.map.close()
        if self._rows is not None:
            self._rows.close()
            self._rows = None

    def commit(self, m, tri_src, meta):
        if self.mode == 'write':
            core.write_layout(self.npz + '.tmp', m, tri_src, meta)
            core.replace_file(self.map_path + '.tmp', self.map_path)
            core.replace_file(self.npz + '.tmp', self.npz)

    def abort(self):
        if self.map is not None:
            self.map.abort()
            self.map = None
        if self._rows is not None:
            self._rows.close()
            self._rows = None
        try:
            os.remove(self.npz + '.tmp')
        except OSError:
            pass


def _material_copy(material, image, holder):
    """A temporary copy of a slot's material with an Image Texture node of `image` active for the bake (Cycles bakes
    the Normal of its shader as it is); a slot without a material: an empty material."""
    if material is None:
        mat = bpy.data.materials.new('FSS_NM_EMPTY')
        mat.use_nodes = True
    else:
        mat = material.copy()
        mat.name = f'FSS_NM_{material.name}'
    if not mat.use_nodes or mat.node_tree is None:
        mat.use_nodes = True
    tex = mat.node_tree.nodes.new('ShaderNodeTexImage')
    tex.image = image if image is not None else holder
    mat.node_tree.nodes.active = tex
    return mat


def bake_normal(obj, img, px, samples):
    """One Cycles Normal bake (object space) of obj into img (pre-filled with -1, margin 0) in the bake's own scene;
    its pixels (h, w, 4) float32, row 0 the bottom (R < 0 where nothing was baked)."""
    scene = R.BAKE['scene']
    view_layer = scene.view_layers[0]
    scene.cycles.samples = int(samples)
    scene.cycles.seed = core.SEEDS[0]
    R.clear_image(img, px)
    for o in view_layer.objects:
        if o is not None:
            o.select_set(False, view_layer=view_layer)
    obj.select_set(True, view_layer=view_layer)
    view_layer.objects.active = obj
    rb = scene.render.bake
    rb.margin = 0
    rb.use_clear = False
    rb.use_selected_to_active = False
    rb.target = 'IMAGE_TEXTURES'
    sel = [obj]
    with bpy.context.temp_override(scene=scene, view_layer=view_layer, active_object=obj, object=obj,
                                   selected_objects=sel, selected_editable_objects=sel):
        bpy.ops.object.bake(type='NORMAL', normal_space='OBJECT', normal_r='POS_X', normal_g='POS_Y',
                            normal_b='POS_Z', margin=0, margin_type='ADJACENT_FACES', use_clear=False,
                            use_selected_to_active=False, target='IMAGE_TEXTURES')
    w, h = img.size
    img.pixels.foreach_get(px)
    return px.reshape(h, w, 4)


NORMAL_SAMPLES = 1  # Cycles samples per texel of a Material normal (one sample: the texel's centre, no jitter)


def normal_item(item, coll):
    """The item's normal master from its source (a generator like the runner's bake_item)."""
    t0 = time.time()
    obj = bpy.data.objects.get(item['object'])
    if obj is None or obj.type != 'MESH':
        return dict(status='skipped', reason='object not in the baked file')
    spec = dict((R.SET.get('sources') or {}).get('normal') or {})
    kind = spec.get('kind') or 'TEXTURE_SLOT'
    key = item['key']
    dg = bpy.context.evaluated_depsgraph_get()
    uv_name = item['uv']
    uvs = [uv_name] + ([spec['uv']] if spec.get('uv') and spec['uv'] != uv_name else [])
    ev = core.evaluated_triangles(obj, dg, uvs)
    if uv_name not in ev['uv']:
        return dict(status='skipped', reason=f'no UV map {uv_name} in the baked file')
    mh = core.mesh_hash(ev)
    th = core.topo_hash(ev)
    sizes = item['tex_size']
    skip = set(item['skip_slots'])
    sel = np.array([(m_ not in skip) and (str(int(m_)) in sizes) for m_ in ev['mat'].tolist()], dtype=bool)
    tri_src = np.nonzero(sel)[0]
    if not len(tri_src):
        return dict(status='skipped', reason='no face of a texture set')
    pos_w, _ = core.to_world(ev)
    used = np.unique(ev['tris'][tri_src])
    shift = (pos_w[used].min(axis=0) + pos_w[used].max(axis=0)) / 2
    pos, cn = core.to_world(ev, shift)
    tris, cnm = ev['tris'][tri_src], cn[tri_src]
    size = np.array([float(sizes[str(int(m_))]) for m_ in ev['mat'][tri_src]])
    uvpx = ev['uv'][uv_name][tri_src] * size[:, None, None]
    seam, poly = core.tri_seams(ev, tri_src), ev['poly'][tri_src]
    try:
        source, words = plan_source(spec, obj, dg, item, ev, tri_src)
    except SourceMissing as exc:
        R.log(f"  {item['name']}: Normal skipped ({exc})")
        return dict(status='skipped', reason=f'Normal skipped: {exc}')
    try:
        m, kept, old = normal_layout(item, mh, tri_src, pos, tris, cnm, uvpx, seam, poly)
    except SourceMissing as exc:
        return dict(status='skipped', reason=str(exc))
    W, H = int(m['W']), int(m['H'])
    notes = []
    if R.SET.get('to_blend'):  # P-6c: Replace only
        notes.append('Normal: Blend with Master is for values, not directions: as Replace')
    S = len(m['skirt_pos'])
    if S:
        P = pos[tris[m['skirt_src']]]
        Bs = np.stack([R._bary3(m['skirt_pos'][:, k], P[:, 0], P[:, 1], P[:, 2]) for k in range(3)], axis=1)
    else:
        Bs = np.zeros((0, 3, 3))
    ws0, _peak0 = core.process_memory()
    forced = int(R.JOB.get('tile_px') or 0)
    tile = forced or core.choose_tile(W, H, R.BUDGET, ws0 or 0, views=1)[0]
    n = len(core.tile_grid(W, H, tile))
    threads = int(R.SET['threads'])
    R.log(f"  {item['name']}: To Master Normal from {words}, master {W} x {H} px "
          f"({'its own layout kept' if kept else 'its own new layout, ' + R.layout_words(m.get('layout') or {})}), "
          f"tile {tile} px, {n} tile(s)")
    R.state.update(tile=0, n_tiles=n, size=[W, H], tile_px=int(tile))
    R.write_status()
    nat = core.native_copy()
    core_tris = np.ascontiguousarray(m['core_tris'], np.int64)
    cuv = np.ascontiguousarray(m['muv'][core_tris], np.float64)
    skirt_uv = np.ascontiguousarray(m['skirt_uv'], np.float64).reshape(-1, 3, 2)
    skirt_src = np.ascontiguousarray(m['skirt_src'], np.int64)
    Bs = np.ascontiguousarray(Bs, np.float64)
    cover = [nat.Source('CONSTANT', 1, value=[0.0])]  # the coverage: the To Master texels of hand-off 3b
    material = kind == 'MATERIAL'
    how = R.JOB.get('test_normal_write') or 'TILES'  # tests: 'WHOLE' or 'CHUNKED' (the module's doc)
    pages = _Pages(R.FOLDER, key, how != 'WHOLE')
    mem0 = core.process_private()
    vals = pages.zeros('vals', (H, W, 3), np.float32) if material else None
    have = pages.zeros('have', (H, W), np.uint8) if material else None
    done = [0]
    times = dict(bake=0.0)
    mats_made, temps = [], []
    holder = R.new_float_image('FSS_NM_TILE', 4, 4)
    temps.append(holder)
    src = None
    if material:
        src = R.channel_source(obj, dg, tri_src)
        slot_mats = [_material_copy(s_.material, None, holder) for s_ in obj.material_slots] or [
            _material_copy(None, None, holder)]
        mats_made += slot_mats

    def bake_tile(i, rect, values, baked):
        x0, y0, w, h = rect
        done[0] += 1
        R.state['tile'] = done[0]
        R.write_status()
        csel = core.tris_in_window(cuv, x0, y0, w, h)
        ssel = core.tris_in_window(skirt_uv, x0, y0, w, h) if S else np.zeros(0, dtype=np.int64)
        if not (len(csel) or len(ssel)):
            yield done[0]
            return
        rect_ok = core.skirt_ok(m, x0, y0, w, h)
        if not material:
            core_win = skirt_win = None
            if len(csel):
                own, _c = core.raster_window(cuv[csel], w, h, 1, x0, y0, threads=threads)
                core_win = (own, csel, cuv, core_tris)
            if len(ssel):
                own, _c = core.raster_window(skirt_uv[ssel], w, h, 1, x0, y0, threads=threads)
                skirt_win = (own, ssel, skirt_uv, skirt_src, Bs, rect_ok)
            nat.source_window(cover, x0, y0, w, h, values, baked, core=core_win, skirt=skirt_win, threads=threads)
            yield done[0]
            return
        # Material: Cycles' Normal bake of the slots' materials on the core (every core triangle, so MikkTSpace sees
        # each vertex's faces) and the skirt of the tile, as the material channels bake theirs
        img = R.new_float_image('FSS_NM_TILE', w, h)
        px = np.empty(w * h * 4, np.float32)
        objs = []
        try:
            for mat in slot_mats:
                mat.node_tree.nodes.active.image = img
            off = np.array([x0, y0], np.float64)
            wh = np.array([w, h], np.float64)
            me = R.channel_mesh('FSS_NM_CORE', src, core_tris, None, (cuv - off) / wh, slot_mats)
            objs.append(('core', R.temp_object(coll, 'FSS_NM_CORE', me)))
            if len(ssel):
                me = R.channel_mesh('FSS_NM_SKIRT', src, m['skirt_src'][ssel], Bs[ssel],
                                    (m['skirt_uv'][ssel] - off) / wh, slot_mats)
                objs.append(('skirt', R.temp_object(coll, 'FSS_NM_SKIRT', me)))
            got = {}
            for part, o in objs:  # the bake mesh in the object's space: its object space is the object's
                tb = time.time()
                got[part] = bake_normal(o, img, px, NORMAL_SAMPLES).copy()
                times['bake'] += time.time() - tb
            nat.normal_tile(got.get('core'), got.get('skirt'), rect_ok, x0, y0, vals, have, baked=baked[0],
                            threads=threads)
        finally:
            R._remove([o for _k, o in objs])
            for mat in slot_mats:
                mat.node_tree.nodes.active.image = holder
            bpy.data.images.remove(img)
        yield done[0]

    writer = None
    finished = False
    path = core.normal_path(R.FOLDER, key)
    try:
        writer = _MapOnly(R.FOLDER, key, W, H, 'check' if kept else 'write', threads,
                          pages.zeros('codes', (H, W), np.int32))
        tp = time.time()
        yield from core.bake_paged_multi(m, tile, 1, bake_tile, [writer.write_rows], threads=threads)
        t_compose = time.time() - tp - times['bake']
        writer.close()
        muv = np.ascontiguousarray(m['muv'], np.float64)
        tv = time.time()
        if material:
            grown, left = nat.normal_grow(writer.codes, vals, have, GROW, threads=threads)
            mesh_src = nat.NormalSource('MESH', np.ascontiguousarray(ev['cn'][tri_src], np.float64))
            out, cnt = nat.normal_master(mesh_src, muv, writer.codes, out=vals, have=have, threads=threads)
            cnt.update(grown=grown, from_mesh=cnt['written'])
            if left:
                notes.append(f'Normal: {left} px of the map without a baked texel near, from the mesh')
        else:
            out, cnt = nat.normal_master(source, muv, writer.codes, out=pages.zeros('out', (H, W, 3), np.float32),
                                         threads=threads)
        t_values = time.time() - tv
        tw = time.time()
        if how == 'WHOLE':
            nbytes = nat.normal_write(path + '.tmp', out, threads=threads)
        else:
            nbytes = nat.normal_write_tiles(path + '.tmp', out, threads=threads, stream=how != 'CHUNKED')
        t_write = time.time() - tw
        out = vals = have = None
        writer.codes = None
        mem1 = core.process_private()
        meta = dict(schema=core.SCHEMA, key=key, kind=item['kind'], name=item['name'], object=obj.name, mesh_hash=mh,
                    layer=core.NORMAL, **core.method_settings())
        if m.get('object_uv'):
            meta['object_uv'] = m['object_uv']
        writer.commit(m, tri_src, meta)
        core.replace_file(path + '.tmp', path)
        finished = True
    finally:
        if not finished:
            if writer is not None:
                writer.abort()
            try:
                os.remove(path + '.tmp')
            except OSError:
                pass
        for mat in mats_made:
            if mat.name in bpy.data.materials:
                bpy.data.materials.remove(mat)
        for img in temps:
            if img.name in bpy.data.images:
                bpy.data.images.remove(img)
        out = vals = have = None
        if writer is not None:
            writer.codes = None
        pages.close()
    differs = writer.map_differs if kept else 0
    # the private bytes (not the page files' mapped ones) this item held at its peak; the peak is the process's, so a
    # peak reached before the item (Blender's start) bounds it from above
    mb = 2 ** 20
    memory = dict(paged=how != 'WHOLE', write=how, private_before_mb=round((mem0[0] or 0) / mb, 1),
                  peak_before_mb=round((mem0[1] or 0) / mb, 1), peak_after_mb=round((mem1[1] or 0) / mb, 1),
                  master_mb=round(W * H * 12 / mb, 1), tile=int(tile), tiles=int(n))
    memory['item_peak_mb'] = (round(memory['peak_after_mb'] - memory['private_before_mb'], 1)
                              if mem1[1] and mem1[1] > (mem0[1] or 0) else None)
    stamp = time.strftime('%Y-%m-%d %H:%M:%S')
    entry = R._index_entry(key)
    if entry is None:  # decision 62: no master yet: an entry of the Normal alone (the other layers missing)
        entry = dict(key=key, kind=item['kind'], name=item['name'], object=obj.name, mesh=obj.data.name, uv=uv_name,
                     schema=core.SCHEMA, baked_at=stamp)
    lay_rec = (old or {}).get('layout') if kept else m.get('layout')
    entry['normal'] = dict(mesh_hash=mh, topo_hash=th, baked_at=stamp, baker='source', object=obj.name,
                           W=W, H=H, density=float(m['density']), tris=int(len(tri_src)),
                           islands=int(m['n_islands']), layout=lay_rec, method=core.METHOD,
                           source=dict(kind=kind, words=words, space=spec.get('space') if kind in (
                               'TEXTURE_FILE', 'TEXTURE_SLOT') else None, mode='OVERWRITE'),
                           samples=NORMAL_SAMPLES if material else 0, bytes=int(nbytes),
                           map_differs_px=int(differs), texels=cnt, memory=memory)
    R.update_index(entry)
    if kept and differs:
        R.log(f"  {item['name']}: {differs} px of the stored map differ from this write's coverage")
    R.log(f"  {item['name']}: Normal in {time.time() - t0:.2f} s (composed {t_compose:.2f} s"
          + (f", Cycles {times['bake']:.2f} s" if material else '')
          + f", values {t_values:.2f} s, written {t_write:.2f} s, {nbytes} bytes"
          + (', paged' if memory['paged'] else '') + f", peak private {memory['peak_after_mb']} MB); {cnt}")
    res = dict(status='baked', W=W, H=H, tile=int(tile), n_tiles=int(n), bake_s=round(times['bake'], 3),
               total_s=round(time.time() - t0, 3), baker='Cycles' if material else 'source', channels=['normal'],
               layers=['normal'], layout_kept=bool(kept), map_differs_px=int(differs), memory=memory,
               sources=dict(normal=dict(words=words, mode='OVERWRITE')))
    if notes:
        res['note'] = '; '.join(notes)
    return res
