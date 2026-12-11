"""Paint the masters on selected faces (light-occlusion journal decision 64): in Edit Mode, Run writes each ticked
channel's Custom value or colour into the masters of the objects in Edit Mode, on the texels of their selected faces.

- The channels and their ticks (Session 56: the paint's own ticks, the scene's paint_<g>, never the bake's; all off
  by default and cleared at every entry into Edit Mode, ao_bake.clear_paint_ticks): AO (the object's ao_value),
  Albedo (its colour), Alpha (the albedo's alpha, decision 111), Roughness, Metal and Emissive (the object's Custom
  values and colours of decisions 99 and 100), each in the scene's cv_<g>_mode, Overwrite or Multiply as the bake's
  Custom value writes it (ao_bake_runner, decision 101): the value quantized to 16 bits as the master keeps it
  (albedo and emissive sRGB-encoded; the AO, roughness, metal and the alpha linear); Multiply the master's value times
  that value (the colours in linear), quantized again. Alpha only into an albedo master that has an alpha image.
- The texels: those of the master's map (.ao.map) that are filled and whose face is a triangle of a selected face, the
  skirt included (its texels carry their nearest face); every other texel of every image byte for byte as before.
- Every object in Edit Mode (multi-object editing) is painted into its own master with its own values, as a bake of
  the selected objects: its selected faces (update_from_editmode), its evaluated triangles, its master by the last
  Refresh's item. A channel is refused, with the reason, without a master of it, when the mesh changed since that
  channel's bake (its mesh hash against the mesh now, or the layer in an older layout, decision 57), or when a modifier
  adds or removes vertices (the selected faces cannot be found among the evaluated ones; Session 62: a modifier that
  only splits faces, Triangulate, is followed, each triangle in the face that holds its vertices). An object without a
  selected face is skipped and named; one refused does not stop the others. A shared mesh's master is painted once, with the
  values of its active copy in Edit Mode (else the first by name); the report names its copies.
- All or nothing per object (Session 56): every image of its master is encoded to a temporary file first; then each
  image in place is moved aside and the new one moved in; when any step fails, the images moved aside are put back
  and the temporary files removed, so the master is as before. The error is reported with the object's name and the
  other objects are painted.
- Nothing traced, no second Blender, nothing recorded: index.json is not written, the grades stay as they were. A
  whole-object bake of the channel replaces the paint, as it replaces any earlier bake.
- Memory: one image of the master at a time, read whole (2 bytes per master pixel: 200 MB for a 10,000 x 10,000 px
  master), the painted texels as bits (12.5 MB there), the map read 256 rows at a time; each image written as JPEG XL
  through ChannelWriter (its raw scratch file on disk, 2 bytes per pixel).

Apply on the selected faces (ao_bake_apply.apply_set_steps' faces) follows the paint in the same Run.
"""

import os

import numpy as np

from . import ao_bake_core as core
from . import ao_bake_store as store

GROUPS = ('ao', 'albedo', 'alpha', 'rough', 'metal', 'emis')  # the paint's channels, in the panel's order
NAMES = dict(ao='AO', alpha='Alpha', **core.CHANNEL_NAMES)
KINDS = dict(core.CHANNEL_KINDS, ao=('ao',), alpha=core.CHANNEL_EXTRA['albedo'])
SRGB = ('albedo', 'emis')
LAYER = dict(alpha='albedo')  # the master layer a channel is part of (the alpha the albedo's)
ROWS = 256  # master rows painted at a time (the result does not depend on it)
ASIDE = '.paint_old'  # an image in place moved aside while a master's new images go in


def paint_groups(s):
    """The channels Run paints in Edit Mode: the paint's own ticks (paint_<g>), never the bake's."""
    return [g for g in GROUPS if getattr(s, f'paint_{g}', False)]


def custom_value(obj, g):
    """The object's own value of a channel: the AO's ao_value, the alpha's albedo_alpha, else its Custom value or
    colour (decisions 99, 100; the albedo with its alpha last, decision 111)."""
    o = obj.fss_ao_bake
    if g == 'ao':
        return round(float(getattr(o, 'ao_value', 1.0)), 6)
    if g == 'alpha':
        return round(float(getattr(o, 'albedo_alpha', 1.0)), 6)
    return store.custom_values(obj)[g]


def edit_objects(context):
    """The meshes in Edit Mode, by name."""
    return sorted((o for o in getattr(context, 'objects_in_mode', None) or () if o.type == 'MESH'),
                  key=lambda o: o.name)


def has_selection(context):
    """A face is selected in an object in Edit Mode (the edit mesh's count; nothing written)."""
    return any(o.data.total_face_sel for o in edit_objects(context))


def encoded(g, value):
    """[(image kind, 16-bit value)] of a channel's value as its master keeps it."""
    v = np.atleast_1d(np.asarray(value, np.float64))
    enc = core.srgb_encode(v[:3]) if g in SRGB else np.clip(v[:1], 0.0, 1.0)
    return [(k, int(q)) for k, q in zip(KINDS[g], np.atleast_1d(core.quantize16(enc)))]


def channel_problem(folder, stem, entry, g, mh):
    """Why the channel's master cannot be painted ('' when it can): none, in an older layout or baked for another mesh
    (mesh changed), one the C++ code does not read, or (the alpha) an albedo master without an alpha image."""
    what = NAMES[g]
    layer = LAYER.get(g, g)
    if entry is None:
        return f'no {NAMES[layer]} master'
    aid, rec = core.layer_source(folder, stem, entry, layer)
    if aid:
        return f'{what}: mesh changed since its bake'
    if rec is None:
        return f'no {NAMES[layer]} master'
    mp, npz = core.layout_paths(folder, stem, core.group_of(layer))  # bake panel decision 62: its own layout
    if not (os.path.isfile(mp) and os.path.isfile(npz)):
        return f'no {NAMES[layer]} master'
    if g == 'ao':
        if core.master_unreadable(folder, stem):
            return f'{what}: {core.REBAKE}'
        baked = entry.get('mesh_hash')
    else:
        baked = ((entry.get('channels') or {}).get(layer) or {}).get('mesh_hash')
    if baked != mh:
        return f'{what}: mesh changed since its bake'
    if g == 'alpha' and not os.path.isfile(core.image_paths(folder, stem, KINDS['alpha'][0])[0]):
        return 'no alpha in its albedo master'
    return ''


def selected_polygons(obj):
    """The mesh's selected faces (bool per polygon), the edit mesh written to the mesh first."""
    obj.update_from_editmode()
    me = obj.data
    sel = np.zeros(len(me.polygons), bool)
    me.polygons.foreach_get('select', sel)
    return sel


def own_faces(obj, ev):
    """The evaluated faces are the mesh's own (each polygon its triangles, in order), so a polygon index is the same
    in both: modifiers that only move vertices or set normals keep them, one that adds or removes faces does not."""
    me = obj.data
    totals = np.zeros(len(me.polygons), np.int64)
    me.polygons.foreach_get('loop_total', totals)
    n = np.bincount(ev['poly'], minlength=len(totals)) if len(ev['poly']) else np.zeros(len(totals), np.int64)
    return len(n) == len(totals) and np.array_equal(n, totals - 2)


def triangle_faces(obj, ev):
    """Light-occlusion journal Session 62: the mesh's own face of each evaluated triangle (int64 per triangle), or None
    when one cannot be found. The evaluated faces' own when they are the mesh's (own_faces); else by the vertices: a
    modifier that splits faces without adding vertices (Triangulate) keeps the vertex indices, so a triangle lies in the
    one face of the mesh that holds its three vertices. None when the vertex counts differ (a modifier adds or removes
    vertices) or a triangle lies in no face or in more than one."""
    if own_faces(obj, ev):
        return ev['poly']
    me = obj.data
    nv, nt = len(me.vertices), len(ev['tris'])
    if len(ev['co']) != nv:
        return None
    if not nt:
        return np.zeros(0, np.int64)
    starts = np.zeros(len(me.polygons), np.int64)
    totals = np.zeros(len(me.polygons), np.int64)
    me.polygons.foreach_get('loop_start', starts)
    me.polygons.foreach_get('loop_total', totals)
    lv = np.zeros(len(me.loops), np.int64)
    me.loops.foreach_get('vertex_index', lv)
    poly_of_loop = np.repeat(np.arange(len(starts), dtype=np.int64), totals)
    offs = np.arange(int(totals.sum()), dtype=np.int64) - np.repeat(np.cumsum(totals) - totals, totals)
    vert_of_loop = lv[np.repeat(starts, totals) + offs]  # each face's corners, the faces in order
    keys = np.unique(poly_of_loop * nv + vert_of_loop)  # (face, vertex) pairs, sorted
    # the faces of each vertex (sorted by vertex), the candidates of a triangle's first vertex
    by_v = np.argsort(vert_of_loop, kind='stable')
    v_sorted, p_sorted = vert_of_loop[by_v], poly_of_loop[by_v]
    tris = np.asarray(ev['tris'], np.int64)
    a = tris[:, 0]
    lo, hi = np.searchsorted(v_sorted, a, 'left'), np.searchsorted(v_sorted, a, 'right')
    deg = hi - lo
    t_of = np.repeat(np.arange(nt, dtype=np.int64), deg)
    cand = p_sorted[np.repeat(lo, deg) + (np.arange(len(t_of)) - np.repeat(np.cumsum(deg) - deg, deg))]

    def holds(p, v):
        k = p * nv + v
        i = np.minimum(np.searchsorted(keys, k), len(keys) - 1)
        return keys[i] == k
    ok = holds(cand, tris[t_of, 1]) & holds(cand, tris[t_of, 2])
    # each (triangle, face) once (a face that repeats a vertex lists it twice among the candidates)
    pairs = np.unique(t_of[ok] * len(starts) + cand[ok])
    t_ok = pairs // len(starts)
    if len(t_ok) != nt or not np.array_equal(t_ok, np.arange(nt)):  # a triangle in no face, or in more than one
        return None
    return pairs % len(starts)


def texel_mask(map_path, sel_t, W, H):
    """(bits (H, ceil(W/8)) rows from the top, count): the filled texels of the map whose face (a layout triangle) is
    selected in sel_t; the skirt's texels carry their nearest face."""
    mW, mH, rows = core.map_rows(map_path, ROWS)
    if (mW, mH) != (W, H):
        rows.close()
        raise ValueError(f'{os.path.basename(map_path)}: {mW} x {mH} px, the layout {W} x {H}')
    bits = np.zeros((H, (W + 7) // 8), np.uint8)
    y, n = 0, 0
    for blk in rows:
        face = core.code_face(blk)
        m = core.code_filled(blk) & (face >= 0) & (face < len(sel_t))
        m[m] = sel_t[face[m]]
        bits[y:y + len(blk)] = np.packbits(m, axis=1)
        n += int(m.sum())
        y += len(blk)
    return bits, n


def paint_image(folder, stem, kind, q, mode, colour, bits, W, H, threads):
    """One image of the master painted into a ChannelWriter (encoded to its temporary file, not yet in place):
    Overwrite q, or Multiply the value by q (colour: in linear) on the texels of bits; every other texel as it was."""
    path = core.image_paths(folder, stem, kind)[0]
    img = core.jxl().read_whole(path, threads=threads or core.jxl().THREADS)
    if img.shape != (H, W):
        raise ValueError(f'{os.path.basename(path)}: {img.shape[1]} x {img.shape[0]} px, the layout {W} x {H}')
    w = core.ChannelWriter(folder, stem, kind, W, H, threads=threads)
    try:
        b = q / 65535.0
        for y0 in range(0, H, ROWS):
            blk = img[y0:y0 + ROWS]
            m = np.unpackbits(bits[y0:y0 + ROWS], axis=1, count=W).astype(bool)
            if m.any():
                if mode == 'MULTIPLY':  # as the bake's Custom Multiply (decisions 89, 99)
                    a = blk[m].astype(np.float64) / 65535.0
                    prod = core.srgb_encode(core.srgb_decode(a) * core.srgb_decode(b)) if colour else a * b
                    blk[m] = core.quantize16(prod)
                else:
                    blk[m] = np.uint16(q)
            w.write_rows(blk, None)
        w.encode()
    except BaseException:
        w.abort()
        raise
    return w


def commit_all(writers):
    """Session 56: the encoded images of one master put in place all or none: each image in place moved aside, the
    new one moved in; on a failure the ones moved aside put back and every temporary file removed."""
    moved = []  # (image, aside)
    try:
        for w in writers:
            aside = w.image + ASIDE
            core.replace_file(w.image, aside, flush=False)
            moved.append((w.image, aside))
            w.commit()
    except BaseException:
        for image, aside in reversed(moved):
            core.replace_file(aside, image, flush=False)
        for w in writers:
            w.abort()
        raise
    for _image, aside in moved:
        try:
            os.remove(aside)
        except OSError:
            pass


def _fmt(v):
    if isinstance(v, (list, tuple)):
        return '(' + ', '.join(f'{float(c):.3g}' for c in v[:3]) + ')'
    return f'{float(v):.3g}'


def paint(context, groups, modes, folder):
    """Decision 64: the selected faces of the objects in Edit Mode painted into their masters. groups: the channels,
    modes {group: 'OVERWRITE' or 'MULTIPLY'}. Returns dict(lines, painted {stem: [groups]}, objects [names of the
    painted objects], faces {stem: bool per evaluated triangle, the selected ones}, texels {stem: count}, refused
    [(name, why)], failed [(name, why)], skipped [names without a selected face], selected (an object had a selected
    face))."""
    out = dict(lines=[], painted={}, objects=[], faces={}, texels={}, refused=[], failed=[], skipped=[],
               selected=False)
    objs = edit_objects(context)
    threads = int(context.scene.fss_ao_bake.threads)
    by_stem = {}
    for o in objs:
        stem = store._state['by_object'].get(o.name)
        if stem is None:
            sel = selected_polygons(o)
            out['selected'] |= bool(sel.any())
            if sel.any():
                out['refused'].append((o.name, 'no master (not in the last Refresh)'))
            else:
                out['skipped'].append(o.name)
            continue
        by_stem.setdefault(stem, []).append(o)
    masters = store.read_index(folder, use_cache=False).get('masters', {}) if folder else {}
    active = getattr(context, 'active_object', None)
    sels = {stem: selected_polygons(lst[0]) for stem, lst in by_stem.items()}  # the edit meshes written first
    dg = context.evaluated_depsgraph_get()
    dg.update()
    for stem, lst in by_stem.items():
        obj = active if active in lst else lst[0]  # a shared mesh: its active copy's values
        names = ', '.join(o.name for o in lst)
        sel = sels[stem]
        if not sel.any():
            out['skipped'].append(names)
            continue
        out['selected'] = True
        try:
            line = _paint_master(out, stem, lst, obj, names, sel, masters, groups, modes, folder, dg, threads)
        except Exception as exc:  # Session 56: reported, the master as before, the other objects painted
            out['failed'].append((obj.name, f'{type(exc).__name__}: {exc}'))
            continue
        if line:
            out['lines'].append(line)
    out['lines'] += list(dict.fromkeys(f'{name}: not painted: {why}' for name, why in out['refused']))  # Alpha's
    # refusal names the Albedo master, as Albedo's does: one line
    out['lines'] += [f'{name}: not painted, failed (its master unchanged): {why}' for name, why in out['failed']]
    out['lines'] += [f'{name}: no face selected, skipped' for name in out['skipped']]
    return out


def _paint_master(out, stem, lst, obj, names, sel, masters, groups, modes, folder, dg, threads):
    """One master painted (paint's loop body): its report line, or None when refused (out['refused'] says why)."""
    item = store._state['items'].get(stem) or {}
    ev = core.evaluated_triangles(obj, dg)
    faces = triangle_faces(obj, ev)  # Session 62: a Triangulate modifier's triangles found in their own faces
    if faces is None:
        out['refused'].append((names, 'a modifier adds or removes vertices: the selected faces are not found in its '
                                      'master'))
        return None
    mh = core.mesh_hash(ev, threads)
    entry = masters.get(stem)
    ok = []
    for g in groups:
        why = channel_problem(folder, stem, entry, g, mh)
        if why:
            out['refused'].append((obj.name, why))
        else:
            ok.append(g)
    if not ok:
        return None
    # bake panel decision 62: each layer in its own layout; the groups of one layout painted with one texel mask
    by_layout = {}
    for g in ok:
        mp, npz = core.layout_paths(folder, stem, core.group_of(LAYER.get(g, g)))
        by_layout.setdefault((mp, npz), []).append(g)
    sel_tri = sel[faces]
    masks = []
    for (mp, npz), gs in by_layout.items():
        with np.load(npz) as z:
            lay = core._layout(z)
        W, H, tri_src = lay['W'], lay['H'], np.asarray(lay['tri_src'], np.int64)
        if len(tri_src) and int(tri_src.max()) >= len(ev['tris']):
            out['refused'].append((obj.name, 'its triangles changed since the bake'))
            return None
        sel_t = sel_tri[tri_src]
        if not sel_t.any():
            out['refused'].append((obj.name, 'none of the selected faces is in its master (no texture set)'))
            return None
        masks.append((gs, mp, sel_t, W, H))
    writers, parts, n = [], [], 0
    try:
        for gs, mp, sel_t, W, H in masks:
            bits, n_ = texel_mask(mp, sel_t, W, H)
            n = max(n, n_)
            for g in gs:
                value = custom_value(obj, g)
                for c, (kind, q) in enumerate(encoded(g, value)):
                    writers.append(paint_image(folder, stem, kind, q, modes[g], g in SRGB and c < 3, bits, W, H,
                                               threads))
                parts.append(f'{NAMES[g]} {_fmt(value)} ({modes[g].lower()})')
    except BaseException:
        for w in writers:
            w.abort()
        raise
    commit_all(writers)
    out['painted'][stem] = ok
    out['objects'] += [o.name for o in lst]
    out['faces'][stem] = sel_tri
    out['texels'][stem] = n
    copies = sorted(item.get('users') or [obj.name])
    line = f"{obj.name}: {', '.join(parts)} on {int(sel.sum())} faces, {n} texels"
    if len(copies) > 1:
        line += f"; one master for the mesh's copies {', '.join(copies)}, every copy shows it"
    return line
