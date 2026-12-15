"""Bake: To Master from a source written straight into the master, in the second Blender (bake-panel redesign journal
20261209.bake-panel-redesign.md, hand-off 3b: decisions 10, 19, 24, 27).

Loaded by ao_bake_runner.py by file path (like ao_bake_lo.py) and given the runner's globals (init). A To Master job
(SET['to_master']) reads each layer from the object's source (SET['sources'][group], ao_bake_store.source_specs)
instead of tracing or baking it:

- Texture Slot: the texture set's own texture (Albedo: Base Color; AO, Roughness, Metal: the ORM texture's red, green,
  blue; Emissive: Emissive), per face its material's, read through the texture set's UV map (the master's);
- Texture File: a file of the object's, read through the UV map it names (the texture set's when none);
- Vertex Color: the colour attribute Read names (the second or the active one), one component for a grey layer (AO,
  Roughness, Metal, Curvature, LO), the colour for Albedo, Emissive and GI;
- Custom: the object's own value (AO, Curvature; the channels' Custom stays the runner's channel_item).

Every master pixel a bake fills (the core triangles' pixels and the skirt's, as Cycles fills them: the runner's
channel_item) takes the source at its centre: the source triangle's corner UVs (or colours) interpolated there with
the pixel's barycentric weights (the skirt's: through its corners' weights of the source triangle), and a texture read
bilinearly at that UV (texel centres at (i + 0.5) / size, repeated outside 0..1). A texture's values go into the master
as they are stored (an sRGB albedo stays sRGB-encoded, as the master keeps it); a vertex colour's linear values are
sRGB-encoded for Albedo and Emissive, as the bake from the vertex colour does. The composition (the gutter's fill and
the map) is the bake's (ao_bake_core.bake_paged_multi). Each layer goes into its own layout (bake panel decision
62): LO and GI into theirs (ao_bake_lo.lo_layout), every other layer into its own (the runner's layout_for with the
layer's group), kept or built at that layer's density and method; no layer needs another layer's master.

The material channels' Material, Vertex Color and Custom sources and the AO's vertex colour stay the runner's
(channel_item, with the blend methods of decision 19 added there); this module writes the rest.

Blend with Master (decision 19, blend_rows): Most Lit, Darkest, Multiply, Average (its weight) of the master's image
and the source, per texel and component, on the pixels the master's map fills (the colours of Albedo and Emissive
multiplied and averaged in linear; Most Lit and Darkest the same in either encoding). Without a master of the layer
(or after a mesh change) the source replaces it, said in the log. The images a blend replaces are kept in the undo
folder with the records they had (save_undo), so Undo Blend (ao_bake_blend.undo) puts them back.

Hand-off 3c (decision 57; apply-native-copy decision 6): the texel work is the C++ DLL's (ao_bake_copy, interface
version 15): a window's texels from their sources (source_window: the barycentric weights, the skirt's through its
source triangle, the corners interpolated, the bilinear read with Repeat, the component picked, the sRGB encode of a
vertex colour, quantized) and the four Blend methods (source_blend), byte for byte the numpy code of 0.192.0 they
replaced (tests/data/bake_paths_reference.json). This module plans (the sources, the layout, the records) and keeps
the undo; a texture file is read by the C++ PNG reader, or by Blender for another format, and handed to the DLL as its
stored values."""

import json
import os
import shutil
import time

import bpy
import numpy as np

R = None  # the runner's globals (init)
core = None
KINDS = {}  # a group's images
GREY = ('ao', 'rough', 'metal', 'curv', 'lo')  # one component
SRGB = ('albedo', 'emis')  # sRGB-encoded in the master
NAMES = dict(ao='AO', curv='Curvature', lo='LO', gi='GI', albedo='Albedo', rough='Roughness', metal='Metal',
             emis='Emissive')
SLOT_COMP = {'ao': 0, 'rough': 1, 'metal': 2}  # the ORM texture's component of a grey layer's Texture Slot
SOURCE_WORDS = {'TEXTURE_SLOT': 'Texture Slot', 'TEXTURE_FILE': 'Texture File', 'VERTEX_COLOR': 'Vertex Color',
                'CUSTOM': 'Custom', 'MATERIAL': 'Material'}
DIRECT = ('TEXTURE_SLOT', 'TEXTURE_FILE', 'VERTEX_COLOR', 'CUSTOM')  # the sources this module writes
UNDO = 'blend_undo'  # ao_bake_blend.UNDO
AO_KEYS = ('ao_source', 'denoise', 'baked_at', 'mesh_hash', 'topo_hash', 'ao_blends')  # the AO's record in an entry


class _Globals:
    def __init__(self, d):
        self.__dict__ = d


def init(runner_globals, core_module):
    global R, core
    R = _Globals(runner_globals)
    core = core_module
    KINDS.update(core.CHANNEL_KINDS, ao=('ao',), curv=('curv',), lo=core.LO_KINDS['lo'], gi=core.LO_KINDS['gi'])


class SourceMissing(ValueError):
    """The object has no such source (no texture in a slot, no file, no colour attribute): the layer is skipped."""


# ---------------------------------------------------------------------------------------------------------------------
# Blend (decision 19)
# ---------------------------------------------------------------------------------------------------------------------

MODES = ('LIGHTEST', 'DARKEST', 'MULTIPLY', 'AVERAGE')


def blend_rows(write_rows, cur, mode, weight, srgb):
    """A ChannelWriter's write_rows blending each row into the current image cur ((H, W) uint16, rows from the top):
    on the pixels the map fills, the method's value (Most Lit max, Darkest min, Multiply the product, Average old x
    (1 - weight) + source x weight; srgb (Albedo and Emissive): Multiply and Average on the linear values); elsewhere
    the current value. The DLL's source_blend (hand-off 3c)."""
    at = [0]
    lib = core.native_copy()
    threads = int((R.SET or {}).get('threads') or 0) or None

    def rows(values, codes):
        y0, n = at[0], values.shape[0]
        at[0] += n
        write_rows(lib.source_blend(cur[y0:y0 + n], values, codes, mode, weight, srgb, threads=threads), codes)
    return rows


def to_blend():
    """The job's Blend with Master: dict(mode, weight), or None (Replace)."""
    b = R.SET.get('to_blend')
    return dict(b) if b and b.get('mode') in MODES else None


# ---------------------------------------------------------------------------------------------------------------------
# Undo Blend: the images replaced and their records kept
# ---------------------------------------------------------------------------------------------------------------------

def group_record(entry, g):
    """The index entry's record of a layer (what Undo Blend puts back)."""
    entry = entry or {}
    if g == 'ao':  # the keys the entry has (a None kept as None, a missing key left out)
        return {k: entry[k] for k in AO_KEYS if k in entry}
    if g == 'curv':
        return entry.get('curvature')
    if g in core.LO_GROUPS:
        return ((entry.get('lo') or {}).get('layers') or {}).get(g)
    return (entry.get('channels') or {}).get(g)


def group_stamp(entry, g):
    """When the layer was last written (its record's baked_at): Undo Blend is refused once it changed."""
    rec = group_record(entry, g)
    return (rec or {}).get('baked_at')


def restore_record(entry, g, rec):
    """A layer's record put back into the entry (rec None: removed)."""
    if g == 'ao':
        for k in AO_KEYS:
            if k in (rec or {}):
                entry[k] = rec[k]
            else:
                entry.pop(k, None)
    elif g == 'curv':
        if rec is None:
            entry.pop('curvature', None)
        else:
            entry['curvature'] = rec
    elif g in core.LO_GROUPS:
        lo = dict(entry.get('lo') or {})
        layers = dict(lo.get('layers') or {})
        if rec is None:
            layers.pop(g, None)
        else:
            layers[g] = rec
        lo['layers'] = layers
        entry['lo'] = lo
    else:
        ch = dict(entry.get('channels') or {})
        if rec is None:
            ch.pop(g, None)
        else:
            ch[g] = rec
        entry['channels'] = ch


def save_undo(key, groups, entry, replaced, created):
    """Before a blend's images are put in place: the current files of the blended layers (replaced: paths, and the
    files the blend removes) moved into the undo folder, the layers' records kept; created: files the blend adds that
    were not there (removed by Undo). The master's earlier undo record is dropped (one step back). Returns the record
    (written by finish_undo once the index has the new stamps)."""
    undo = os.path.join(R.FOLDER, UNDO)
    os.makedirs(undo, exist_ok=True)
    clear_undo(key)
    images = []
    for p in replaced:
        if os.path.isfile(p):
            dst = os.path.join(undo, os.path.basename(p))
            shutil.copy2(p, dst)
            images.append(os.path.basename(p))
    return dict(to_master=True, images=images, created=[os.path.basename(p) for p in created if not os.path.isfile(p)],
                kinds=[k for g in groups for k in KINDS[g]], groups=list(groups),
                old={g: group_record(entry, g) for g in groups}, at=time.strftime('%Y-%m-%d %H:%M:%S'))


def finish_undo(key, rec):
    entry = R._index_entry(key) or {}
    rec['after'] = {g: group_stamp(entry, g) for g in rec['groups']}
    core.write_json(os.path.join(R.FOLDER, UNDO, key + '.json'), rec)


def clear_undo(key):
    undo = os.path.join(R.FOLDER, UNDO)
    path = os.path.join(undo, key + '.json')
    try:
        import json
        with open(path, encoding='utf-8') as f:
            names = json.load(f).get('images') or []
    except (OSError, ValueError):
        names = []
    for n in names + [key + '.json']:
        try:
            os.remove(os.path.join(undo, n))
        except OSError:
            pass


# ---------------------------------------------------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------------------------------------------------

def read_texture(path):
    """A texture file's stored values for the DLL (ao_bake_copy.Texture), row 0 = bottom (as UV v = 0): PNG by the
    C++ reader (8 or 16 bits, its uint16 values), any other file Blender reads as Non-Color (its float32 pixels, no
    colour transform; the components of its channels)."""
    lib = core.native_copy()
    try:
        vals, bits, _ct = core.read_png(path)
        return lib.Texture(vals, bits=bits)
    except FileNotFoundError:
        raise SourceMissing(f'{path}: no such file')
    except core.PngNotDecoded:
        pass
    if not os.path.isfile(path):
        raise SourceMissing(f'{path}: no such file')
    image = bpy.data.images.load(path, check_existing=False)
    try:
        image.colorspace_settings.name = 'Non-Color'
        w, h = image.size
        ch = int(image.channels)
        if not w or not h:
            raise SourceMissing(f'{path}: not read')
        px = np.empty(w * h * 4, np.float32)
        image.pixels.foreach_get(px)
    finally:
        bpy.data.images.remove(image)
    idx = {1: [0], 2: [0, 3], 3: [0, 1, 2], 4: [0, 1, 2, 3]}.get(ch, [0, 1, 2, 3])
    return lib.Texture(px.reshape(h, w, 4), channels=idx)


def read_packed(name, library=''):
    """read_texture of a texture packed in the .blend (bake panel decision 63): the packed file's bytes from the
    snapshot this Blender opened, as they are, through a file of the bake folder removed again."""
    found = [im for im in bpy.data.images if im.name == name and bool(im.library) == bool(library)
             and im.packed_file is not None]
    if library:  # two libraries with an image of this name: the one whose file has the library's name
        tail = os.path.basename(library.replace('\\', '/'))
        found.sort(key=lambda im: os.path.basename(im.library.filepath.replace('\\', '/')) != tail)
    if not found:
        raise SourceMissing(f'{name}: not packed in the .blend any more')
    path = os.path.join(R.FOLDER, f'packed_{os.getpid()}.tmp')
    try:
        with open(path, 'wb') as f:
            f.write(found[0].packed_file.data)
        return read_texture(path)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def slot_textures(spec, used):
    """A Texture Slot's textures for the material slots used: ([ao_bake_copy.Texture], {slot: its index}, their names),
    each texture once, the packed ones read from the .blend (read_packed)."""
    files = {int(k): v for k, v in (spec.get('files') or {}).items()}
    packed = {int(k): tuple(v) for k, v in (spec.get('packed') or {}).items()}
    key = {i: (files[i], packed.get(i, ())) for i in used}
    keys = sorted(set(key.values()))
    textures = [read_packed(*ref) if ref else read_texture(path) for path, ref in keys]
    names = [os.path.basename(path) + (' (packed)' if ref else '') for path, ref in keys]
    return textures, {i: keys.index(key[i]) for i in used}, names


def _attr(src, name, kind):
    for aname, k, _dt, vals in src['attrs']:
        if aname == name and k == kind:
            return np.asarray(vals, np.float64)
    return None


class Plan:
    """How a layer's values come from its source: corner data (T, 3, D) of the master's triangles and what turns
    their interpolation into the layer's values as stored, for the DLL (source(): ao_bake_copy.Source). Per texel
    (fss_ao_source_window): the corners interpolated with the texel's weights; a vertex colour's component (a grey
    layer: comp, red to alpha, alpha 1 without one) or RGB, sRGB-encoded for Albedo and Emissive, else clipped; a
    texture's bilinear read at the interpolated UV (texel centres at (i + 0.5) / size, repeated outside 0..1), the
    component (a grey file's grey whatever comp is; a Texture Slot's the ORM's own) or RGB (a grey file's grey three
    times), clipped; a Custom value as it is."""

    def __init__(self, g, spec, words):
        self.g, self.spec, self.words = g, spec, words
        self.corners = None  # (T, 3, D)
        self.textures = []  # ao_bake_copy.Texture
        self.tex_of = None  # (T,) the texture of each triangle (index into textures)
        self.const = None  # a Custom value (C,)

    def source(self):
        """The DLL's description of this source (ao_bake_copy.Source)."""
        lib = core.native_copy()
        C = len(KINDS[self.g])
        if self.const is not None:
            return lib.Source('CONSTANT', C, value=self.const)
        comp = int(self.spec.get('comp', 0))
        if not self.textures:  # a vertex colour: linear values
            return lib.Source('COLOR', C, comp=comp, srgb=self.g in SRGB, corners=self.corners)
        if self.spec.get('kind') == 'TEXTURE_SLOT' and self.g in SLOT_COMP:
            comp = SLOT_COMP[self.g]
        return lib.Source('TEXTURE', C, comp=comp, corners=self.corners, textures=self.textures, tex_of=self.tex_of)


def plan_of(g, spec, src, src_obj, dg, item, mats):
    """The Plan of a layer's source, or SourceMissing with why. mats (T,) the master triangles' material slots."""
    kind = spec.get('kind')
    words = SOURCE_WORDS.get(kind, kind)
    p = Plan(g, spec, words)
    C = len(KINDS[g])
    if kind == 'CUSTOM':
        v = np.atleast_1d(np.asarray(spec.get('value', 1.0), np.float64))
        if g in SRGB:
            v = core.srgb_encode(v[:3] if len(v) >= 3 else np.repeat(v[:1], 3))
        p.const = np.clip(np.resize(v, C), 0.0, 1.0)
        p.words = f"Custom {', '.join(f'{x:g}' for x in np.atleast_1d(spec.get('value', 1.0)))}"
        return p
    if kind == 'VERTEX_COLOR':
        name, dtype, why = R.source_color(src_obj, dg)
        if name is None:
            raise SourceMissing(f'Vertex Color: {src_obj.name}: {why}')
        cols = _attr(src, name, 'color')
        if cols is None:
            raise SourceMissing(f'Vertex Color: {name} not read')
        p.corners = cols
        p.words = f"Vertex Color {name}" + ('' if g not in GREY else f" {'RGBA'[int(spec.get('comp', 0))]}")
        return p
    if kind in ('TEXTURE_FILE', 'TEXTURE_SLOT'):
        uv = spec.get('uv') or item['uv']
        cu = _attr(src, uv, 'uv')
        if cu is None:
            raise SourceMissing(f'{words}: no UV map {uv}')
        p.corners = cu
        if kind == 'TEXTURE_FILE':
            path = spec.get('path') or ''
            if not path:
                raise SourceMissing('Texture File: no file chosen')
            p.textures = [read_texture(path)]
            p.tex_of = np.zeros(len(mats), np.int64)
            p.words = f'Texture File {os.path.basename(path)} ({uv})'
            return p
        files = {int(k): v for k, v in (spec.get('files') or {}).items()}
        used = sorted(set(int(x) for x in np.unique(mats).tolist()))
        missing = [i for i in used if not files.get(i)]
        if missing:
            names = spec.get('materials') or {}
            raise SourceMissing('Texture Slot: no texture in ' + ', '.join(
                str(names.get(str(i), f'slot {i}')) for i in missing))
        p.textures, at, names = slot_textures(spec, used)
        p.tex_of = np.array([at[int(s)] for s in np.asarray(mats).tolist()], np.int64)
        p.words = f"Texture Slot {', '.join(names)} ({uv})"
        return p
    raise SourceMissing(f'{words}: not a source of {NAMES[g]}')


# ---------------------------------------------------------------------------------------------------------------------
# The item
# ---------------------------------------------------------------------------------------------------------------------

def routes(item):
    """(groups the runner's channel_item writes, its AO from the vertex colour, groups this module writes) of a To
    Master item of the master's layout."""
    srcs = R.SET.get('sources') or {}
    want = (['ao'] if item.get('ao') else []) + (['curv'] if item.get('cm') else []) + [
        g for g in core.CHANNEL_GROUPS if g in (item.get('channels') or ())]
    vc_ao = 'ao' in want and (srcs.get('ao') or {}).get('kind', 'VERTEX_COLOR') == 'VERTEX_COLOR' and \
        'ao' in (R.VC or {})
    legacy = [g for g in core.CHANNEL_GROUPS if g in want
              and (srcs.get(g) or {}).get('kind', 'MATERIAL') in ('MATERIAL', 'VERTEX_COLOR', 'CUSTOM')]
    direct = [g for g in want if g not in legacy and not (g == 'ao' and vc_ao)]
    return legacy, vc_ao, direct


def to_master_item(item, coll):
    """A To Master job's item (a generator like the runner's bake_item): its layers from their sources."""
    if item.get('layer') == 'LO':
        groups = [g for g in core.LO_GROUPS if g in (item.get('lo') or ())]
        return (yield from direct_item(item, groups, 'lo'))
    normal = 'normal' in (item.get('channels') or ())  # bake panel hand-off 6: the Normal layer's own module
    if normal:
        item = dict(item, channels=[g for g in item['channels'] if g != 'normal'])
    legacy, vc_ao, direct = routes(item)
    results = []
    if legacy or vc_ao:
        results.append((yield from R.channel_item(dict(item, channels=legacy, cm=False), coll, ao=vc_ao)))
    if direct and core.LAYER_LAYOUTS:  # bake panel decision 62: the layers of one layout's settings at a time
        passes = {}
        for g in direct:
            k = json.dumps(core.layout_key(R.item_layout(item, g)), sort_keys=True, default=str)
            passes.setdefault(k, []).append(g)
        for gs in passes.values():
            results.append((yield from direct_item(item, gs, 'ao')))
    elif direct:
        results.append((yield from direct_item(item, direct, 'ao')))
    if normal:
        results.append((yield from R.normal_module().normal_item(item, coll)))
    if not results:
        return dict(status='skipped', reason='nothing to write')
    baked = [r for r in results if r.get('status') == 'baked']
    res = dict(baked[0] if baked else results[0])
    if len(baked) > 1:
        res['channels'] = [g for r in baked for g in r.get('channels') or ()]
        res['layers'] = [g for r in baked for g in r.get('layers') or r.get('channels') or ()]
    notes = [r.get('note') or (r.get('reason') if r.get('status') != 'baked' else None) for r in results]
    notes = [x for x in notes if x]
    if baked and notes:
        res['note'] = '; '.join(notes)
    return res


def direct_item(item, groups, layout):
    """The groups from their sources into the master's layout (layout 'ao') or its LO layout ('lo'), Replace or Blend
    with Master (decision 19). A generator like the runner's bake_item."""
    t0 = time.time()
    obj = bpy.data.objects.get(item['object'])
    if obj is None or obj.type != 'MESH':
        return dict(status='skipped', reason='object not in the baked file')
    srcs = R.SET.get('sources') or {}
    key = item['key']
    dg = bpy.context.evaluated_depsgraph_get()
    uv_name = item['uv']
    ev = core.evaluated_triangles(obj, dg, [uv_name])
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
    mats = np.asarray(ev['mat'][tri_src], np.int64)
    # the sources: a shared mesh's channels from the bake's copy (rule item 6), as channel_item
    src_obj = obj
    want = item.get('channel_object')
    if want and want != obj.name:
        o = bpy.data.objects.get(want)
        if o is not None and o.type == 'MESH' and core.mesh_hash(core.evaluated_triangles(o, dg)) == mh:
            src_obj = o
    src = R.channel_source(src_obj if any(g in core.CHANNEL_GROUPS for g in groups) else obj, dg, tri_src)
    plans, notes = {}, []
    for g in groups:
        try:
            plans[g] = plan_of(g, srcs.get(g) or {}, src, src_obj if g in core.CHANNEL_GROUPS else obj, dg, item,
                               mats)
        except SourceMissing as exc:
            notes.append(f'{NAMES[g]} skipped: {exc}')
            R.log(f"  {item['name']}: {NAMES[g]} skipped ({exc})")
    del src
    groups = [g for g in groups if g in plans]
    if not groups:
        return dict(status='skipped', reason='; '.join(notes) or 'no source')
    old = R._index_entry(key)
    older = dict((old or {}).get('older') or {})
    lo = R.lo_module() if layout == 'lo' else None
    st = lo.lo_set() if lo is not None else None
    if layout == 'lo':  # bake panel decision 62: LO's own layout (lo_layout_of)
        m, kept, D, D_ao, frac = lo.lo_layout_of(item, key, mh, tri_src, pos, tris, cnm, uvpx, seam=seam, poly=poly)
        if m is None:
            return dict(status='skipped', reason='no face with UV area')
    else:
        lay_g = groups[0] if core.LAYER_LAYOUTS else 'ao'  # decision 62: the layer's own layout
        D = core.layout_density(pos, tris, uvpx, R.item_layout(item, lay_g))
        if D <= 0:
            return dict(status='skipped', reason='no face with UV area')
        m, kept, old = R.layout_for(item, mh, tri_src, pos, tris, cnm, D, uvpx, seam=seam, poly=poly, g=lay_g)
    W, H = int(m['W']), int(m['H'])
    # Blend with Master (decision 19): onto the layer's current image in a kept layout, else as Replace
    bl = to_blend()
    mode = {}
    def now_in_it(g):  # decision 62: the layer's image is in the layout kept (its own or, P-7a, the shared one)
        if not kept or layout == 'lo' or not core.LAYER_LAYOUTS:
            return kept
        here = os.path.normcase(os.path.abspath(m['stored'][1]))
        return here == os.path.normcase(os.path.abspath(core.layout_paths(R.FOLDER, key, g)[1]))

    for g in groups:
        paths = [core.image_paths(R.FOLDER, key, k)[0] for k in KINDS[g]]
        have = now_in_it(g) and all(os.path.isfile(p) for p in paths) and group_record(old, g) is not None
        if bl is not None and have:
            mode[g] = bl['mode']
        else:
            mode[g] = 'OVERWRITE'
            if bl is not None:
                why = 'a new layout (the mesh changed)' if not kept and old else f'no {NAMES[g]} master'
                notes.append(f"{NAMES[g]}: Blend with {why}, as Replace")
                R.log(f"  {item['name']}: {NAMES[g]} Blend with {why}: as Replace")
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
    kinds = [(g, c, k) for g in groups for c, k in enumerate(KINDS[g])]
    threads = int(R.SET['threads'])
    R.log(f"  {item['name']}: To Master {', '.join(f'{NAMES[g]} from {plans[g].words}' for g in groups)}, "
          f"{'LO ' if layout == 'lo' else ''}master {W} x {H} px ({'its layout kept' if kept else 'a new layout'}), "
          f"tile {tile} px, {n} tile(s)"
          + (f"; Blend {bl['mode'].title()}" + (f" {bl['weight']:g}" if bl['mode'] == 'AVERAGE' else '') if bl else ''))
    R.state.update(tile=0, n_tiles=n, size=[W, H], tile_px=int(tile))
    R.write_status()
    core_tris = np.ascontiguousarray(m['core_tris'], np.int64)
    cuv = np.ascontiguousarray(m['muv'][core_tris], np.float64)
    skirt_uv = np.ascontiguousarray(m['skirt_uv'], np.float64).reshape(-1, 3, 2)
    skirt_src = np.ascontiguousarray(m['skirt_src'], np.int64)
    Bs = np.ascontiguousarray(Bs, np.float64)
    nat = core.native_copy()  # (lib below is the JPEG XL module)
    sources = [plans[g].source() for g in groups]  # in the order of kinds
    done = [0]
    times = dict(values=0.0)

    def bake_tile(i, rect, vals, baked):
        """The window's texels from the sources (the DLL's source_window): a core triangle's at its barycentric
        weights, where none covers it the skirt's through its corners' weights in its source triangle."""
        x0, y0, w, h = rect
        done[0] += 1
        R.state['tile'] = done[0]
        R.write_status()
        csel = core.tris_in_window(cuv, x0, y0, w, h)
        ssel = core.tris_in_window(skirt_uv, x0, y0, w, h) if S else np.zeros(0, dtype=np.int64)
        if len(csel) or len(ssel):
            tv = time.time()
            core_win = skirt_win = None
            if len(csel):
                own, _c = core.raster_window(cuv[csel], w, h, 1, x0, y0, threads=threads)
                core_win = (own, csel, cuv, core_tris)
            if len(ssel):
                rect_ok = core.skirt_ok(m, x0, y0, w, h)
                own, _c = core.raster_window(skirt_uv[ssel], w, h, 1, x0, y0, threads=threads)
                skirt_win = (own, ssel, skirt_uv, skirt_src, Bs, rect_ok)
            nat.source_window(sources, x0, y0, w, h, vals, baked, core=core_win, skirt=skirt_win, threads=threads)
            times['values'] += time.time() - tv
        yield done[0]

    writers, finished = [], False
    replaced = []
    own = layout == 'ao' and core.LAYER_LAYOUTS  # decision 62: these layers' own layout
    stored_map = m['stored'][0] if (own and kept and m.get('stored')) else None
    try:
        for j, (g, c, k) in enumerate(kinds):
            writers.append(core.ChannelWriter(R.FOLDER, key, k, W, H, threads=threads,
                                              map_mode=(None if j else ('check' if kept else 'write')),
                                              check_path=stored_map if not j else None))
        lib = core.jxl()

        def rows_of(j, g, c, k):
            w_ = writers[j]
            if mode[g] == 'OVERWRITE':
                return w_.write_rows
            path = core.image_paths(R.FOLDER, key, k)[0]
            replaced.append(path)
            return blend_rows(w_.write_rows, lib.read_whole(path, threads=threads), bl['mode'], bl['weight'],
                              g in SRGB)
        tp = time.time()
        yield from core.bake_paged_multi(m, tile, len(kinds), bake_tile,
                                         [rows_of(j, g, c, k) for j, (g, c, k) in enumerate(kinds)], threads=threads)
        t_compose = time.time() - tp - times['values']
        for w_ in writers:
            w_.encode()
        meta = dict(schema=core.SCHEMA, key=key, kind=item['kind'], name=item['name'], object=obj.name, mesh_hash=mh,
                    **core.method_settings())
        if layout == 'lo':
            meta.update(layer='lo', density=float(D), fraction=frac)  # frac None: LO's own (decision 62)
        elif m.get('object_uv'):
            meta['object_uv'] = m['object_uv']
        blended = [g for g in groups if mode[g] != 'OVERWRITE']
        gone = []  # files a To Master of the AO leaves out (its traced bake and product no longer make it)
        if 'ao' in groups:
            gone = [core.image_paths(R.FOLDER, key, k)[0] for k in ('ao.raw', 'ao_vc')]
        undo = save_undo(key, blended, old, replaced + [p for p in gone if 'ao' in blended], []) if blended else None
        if own and 'ao' in groups and not kept:  # P-7a: the layers reading the shared layout keep it as their own
            cur_entry = R._index_entry(key)
            if core.detach_shared(R.FOLDER, key, cur_entry):
                R.update_index(cur_entry)
        if layout == 'ao' and not kept and not own:  # light-occlusion journal decision 57, as channel_item
            older, moved = R.move_aside(key, old, set(groups))
            if moved:
                R.log(f"  {item['name']}: a new layout: {', '.join(moved)} kept in its older layout")
            R._remove_files(list(core.image_paths(R.FOLDER, key)) + list(core.image_paths(R.FOLDER, key, 'curv'))
                            + list(core.image_paths(R.FOLDER, key, 'ao.raw'))
                            + list(core.image_paths(R.FOLDER, key, 'ao_vc'))
                            + [p for g in core.CHANNEL_GROUPS for p in core.channel_paths(R.FOLDER, key, g, True)])
        if layout == 'lo' and not kept:  # a new LO layout: the LO and GI of the old one no longer fit
            R._remove_files([p for g in core.LO_GROUPS for p in core.lo_paths(R.FOLDER, key, g)])
        for w_ in writers:
            w_.commit(m, tri_src, meta)
        if own:  # decision 62: the pass's layout, each layer's own (P-7d: one link each)
            lead = core.own_layout_paths(R.FOLDER, key, core.group_of(kinds[0][2]))
            if stored_map:
                core.link_layout(m['stored'], lead)
            for g in groups[1:]:
                core.link_layout(lead, core.own_layout_paths(R.FOLDER, key, g))
        R._remove_files(gone)
        for g in groups:  # decision 111: the albedo's alpha of an earlier Custom no longer matches
            if g in core.CHANNEL_EXTRA and mode[g] == 'OVERWRITE':
                R._remove_files([core.image_paths(R.FOLDER, key, k)[0] for k in core.CHANNEL_EXTRA[g]])
        finished = True
    finally:
        if not finished:
            for w_ in writers:
                w_.abort()
    differs = writers[0].map_differs if kept else 0
    stamp = time.strftime('%Y-%m-%d %H:%M:%S')
    entry = R._index_entry(key) if (kept or layout == 'lo' or own) else None
    lay_rec = core.own_layout_fields(m, tri_src, R.layout_record(m, kept, None)) if own else {}
    if layout == 'ao':
        if entry is None:  # a new layout: an entry of the layout and these layers (the others missing)
            entry = dict(key=key, kind=item['kind'], name=item['name'], object=obj.name, mesh=obj.data.name,
                         mesh_hash=mh, topo_hash=th, density=float(m['density']), W=W, H=H, tris=int(len(tri_src)),
                         islands=int(m['n_islands']), uv=uv_name, method=core.METHOD, schema=core.SCHEMA,
                         baked_at=stamp, layout=m.get('layout'))
            older = R.prune_older(key, older, set(groups))
            if older:
                entry['older'] = older
        else:
            entry['older'] = R.prune_older(key, dict(entry.get('older') or {}), set(groups)) or None
            if entry['older'] is None:
                entry.pop('older')
    else:
        if entry is None:
            entry = dict(key=key, kind=item['kind'], name=item['name'], object=obj.name, mesh=obj.data.name,
                         uv=uv_name, schema=core.SCHEMA, baked_at=stamp)
    for g in groups:
        spec = srcs.get(g) or {}
        source = dict(kind=spec.get('kind'), words=plans[g].words, mode=mode[g])
        if mode[g] == 'AVERAGE':
            source['weight'] = float(bl['weight'])
        if g == 'ao':
            # the AO from a source: Replace (OVERWRITE) is the source's alone, not graded by its surroundings and
            # not denoised (as an AO from the vertex colour); a blend keeps the AO's grades and its denoise record,
            # its raw bake and product gone (a later denoise would lose the blend)
            entry['ao_source'] = dict(source, attributes=[])
            if mode[g] == 'OVERWRITE':
                entry['denoise'] = None
            entry.update(mesh_hash=mh, topo_hash=th, baked_at=stamp)
            if own:  # decision 62: the AO's layout is the entry's
                entry.update({k: v for k, v in lay_rec.items() if k != 'own_layout'})
            entry.pop('ao_blends', None)
        elif g == 'curv':
            entry['curvature'] = dict(width=float(R.SET.get('curv_width') or core.CURV_WIDTH), edges=0, seconds=0.0,
                                      baker='source', source=source, baked_at=stamp)
            if own:  # decision 62: its own layout and mesh
                entry['curvature'].update(lay_rec, mesh_hash=mh, topo_hash=th)
        elif g in core.CHANNEL_GROUPS:
            ch = dict(entry.get('channels') or {})
            ch[g] = dict(mesh_hash=mh, topo_hash=th, baked_at=stamp, samples=0, object=src_obj.name, skipped=[],
                         map_differs_px=int(differs), source=source, **lay_rec)
            entry['channels'] = ch
    if layout == 'lo':
        old_lo = entry.get('lo') or {}
        layers = dict(old_lo.get('layers') or {}) if kept else {}
        pose_key = [list(c['poses']) if c.get('poses') else None for c in (item.get('copies') or [item])]
        pose_key = pose_key if any(k is not None for k in pose_key) else None
        for g in groups:
            spec = srcs.get(g) or {}
            source = dict(kind=spec.get('kind'), words=plans[g].words, mode=mode[g])
            if mode[g] == 'AVERAGE':
                source['weight'] = float(bl['weight'])
            layers[g] = dict(mesh_hash=mh, topo_hash=th, settings=dict(st), baked_at=stamp, poses=pose_key,
                             most_lit=False, denoise=None, baker='source', source=source, map_differs_px=int(differs))
        entry['lo'] = dict(old_lo, W=W, H=H, density=float(D), ao_density=None if D_ao is None else float(D_ao),
                           fraction=frac, mesh_hash=mh, tris=int(len(tri_src)), islands=int(m['n_islands']),
                           layers=layers, **lo.lo_record_layout(m, kept, old_lo))
    R.update_index(entry)
    if undo is not None:
        finish_undo(key, undo)
    if kept and differs:
        R.log(f"  {item['name']}: {differs} px of the stored map differ from this write's coverage")
    R.log(f"  {item['name']}: To Master in {time.time() - t0:.2f} s (values {times['values']:.2f} s, composed "
          f"{t_compose:.2f} s); {len(kinds)} images")
    res = dict(status='baked', W=W, H=H, tile=int(tile), n_tiles=int(n), bake_s=0.0,
               total_s=round(time.time() - t0, 3), baker='source', channels=[g for g in groups if g in
                                                                              core.CHANNEL_GROUPS],
               layers=list(groups), layout_kept=bool(kept), map_differs_px=int(differs),
               sources={g: dict(words=plans[g].words, mode=mode[g]) for g in groups})
    if notes:
        res['note'] = '; '.join(notes)
    return res
