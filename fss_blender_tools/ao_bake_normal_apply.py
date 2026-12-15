"""Bake: the Normal layer's From Master (bake-panel redesign journal 20261209.bake-panel-redesign.md, hand-off 6:
decisions 42, 43, 60 and 61), in the artist's Blender.

The object-space normal masters (<stem>.normal.jxl) of a texture set's objects written into its normal texture:

- Target Texture Set: the texture in the material's normal slot (msfs_normal_texture), in place, at its own size and
  bit depth (P-6e), its alpha kept; its file backed up once into the bake folder's normal_backup;
- Separate File: <material>.normal.png in the Output Folder, 16-bit RGB (a new one at the set's Resolution, flat
  (0.5, 0.5, 1.0) where nothing is written);
- Space Tangent (the default): each face's normal in the tangent space of the target's UV map (the texture set's, the
  object's active UV map; MikkTSpace from Blender's calc_tangents), DirectX (green down, the MSFS rule), as Blender's
  tangent-space Normal bake writes it; Space Object: the object-space normal as it is;
- Write (decision 60): Selected Objects Only (objects given) writes the texels the selected objects own over every
  object of the set and their padding, every other texel as it was; All Objects Sharing the Material (objects None)
  every object of the set.

The DLL does every per-texel step (ao_bake_copy.normal_apply: which triangle owns each texel, the padding, the
master's bilinear read, the conversion, the quantization; the PNG reader and writer); this module reads Blender's
data (UVs, corner normals, tangents), opens the masters and keeps the report. The masters are copied one
object at a time (the others' triangles only claim their texels). Bake panel hand-off 7 (Session 29's paged reader):
a master is opened paged (ao_bake_copy.PagedNormal: decoded once into a tiled page file in the bake folder, read
through its mapping), never held whole; PAGED False: read whole (normal_read), as hand-off 6 did."""

PAGED = True

import os
import shutil
import time

import bpy
import numpy as np

from . import ao_bake_core as core
from . import ao_bake_store as store

P_NML = 'msfs_normal_texture'  # texture_sets.P_NML: the material's normal slot
NORMAL_FILE = '.normal.png'
FLAT = (32768, 32768, 65535)  # a new file's texels: (0.5, 0.5, 1.0), the flat tangent-space normal


def normal_file_name(material):
    """The Separate File's name: <material>.normal.png (the name made safe as the AO's)."""
    from .ao_bake_apply import safe_name
    return safe_name(material) + NORMAL_FILE


def in_place(settings):
    return getattr(settings, 'normal_target', 'FILE') == 'SLOT'


class NormalTarget:
    """Where From Master writes the normal of one texture set: pixels (H, W, C) uint16, row 0 the bottom, in the
    file's depth (maxv 255 or 65535); write_steps writes them back as a PNG of that depth and channels."""

    in_memory = False

    def __init__(self, scene, material, settings, folder):
        from . import ao_bake_apply as apply_mod
        self.material, self.channel = material, 'normal'
        self.warnings, self.backup = [], None
        self.packed = None  # bake panel decision 63: the packed texture this target is written back into
        threads = int(scene.fss_ao_bake.threads)
        if in_place(settings):
            self.kind = 'SLOT'
            image = getattr(material, P_NML, None)
            path, self.packed = apply_mod.slot_file(image, folder)
            if not path:
                raise ValueError(f'{material.name}: no texture in the Normal slot')
            vals, bits, _ct = apply_mod.read_texture(path, threads=threads)
            if vals.shape[2] < 3:
                raise ValueError(f'{material.name}: the Normal texture has {vals.shape[2]} channel(s), not RGB')
            self.bits = int(bits)
            backup_dir = os.path.join(folder, 'normal_backup')
            self.backup = os.path.join(backup_dir, os.path.basename(path))
            if not os.path.isfile(self.backup):
                os.makedirs(backup_dir, exist_ok=True)
                shutil.copy2(path, self.backup)
        else:
            self.kind = 'FILE'
            path = os.path.join(apply_mod.output_folder(scene), normal_file_name(material))
            if os.path.isfile(path):
                vals, bits, _ct = apply_mod.read_texture(path, threads=threads)
                vals = vals * np.uint16(257 if bits == 8 else 1)
                if vals.shape[2] < 3:
                    vals = np.repeat(vals[:, :, :1], 3, axis=2)
                vals = vals[:, :, :3]
            else:
                # bake panel P-8b: the Normal's own Resolution (a script's settings without it: the AO's)
                res = getattr(settings, 'normal_resolution', None) or settings.resolution
                if res == 'ORM':
                    size = apply_mod.orm_size(material)
                    W, H = size if size is not None else (store.texture_size(material),) * 2
                else:
                    W = H = int(res)
                vals = np.empty((int(H), int(W), 3), np.uint16)
                vals[:] = FLAT
            self.bits = 16
        self.pixels = np.ascontiguousarray(vals, np.uint16)
        self.maxv = 255 if self.bits == 8 else 65535
        self.path = path
        self.H, self.W = self.pixels.shape[:2]

    def write_steps(self, threads):
        """The pixels into the file (a .tmp replaced at the end), rows from the top; a generator of 'write' steps.
        Returns the PNG writer's `by`."""
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        H, W, C = self.pixels.shape
        tmp = self.path + '.tmp'
        writer = core.png_writer(tmp, W, H, self.bits, C, threads=threads)
        try:
            for top in range(0, H, 256):
                yield 'write', top, H, os.path.basename(self.path)
                r0, r1 = H - min(H, top + 256), H - top
                writer.write(self.pixels[r0:r1][::-1])
            writer.close()
        except BaseException:
            writer.abort()
            raise
        core.replace_file(tmp, self.path)
        return writer.by


def preview_pixels(target):
    """A PreviewTarget of the normal as the copy's pixels (H, W, 3) uint16, row 0 the bottom: its stored rows, else
    flat."""
    if target.base is not None:
        return np.ascontiguousarray(target.base[:, :, :3], np.uint16)
    px = np.empty((target.H, target.W, 3), np.uint16)
    px[:] = FLAT
    return px


def _master(folder, stem, entry, ev, item, outdated, threads=None):
    """(master (a PagedNormal, the caller closes it; PAGED False: (mH, mW, 3) float32) or None, muv (n_ev, 3, 2)
    master px with NaN rows, why or '', state) of an item's normal, in its own layout (decision 62: <stem>.normal.npz).
    """
    nrec = (entry or {}).get('normal')
    if not nrec:
        return None, None, 'missing', None
    path, _mp, npz = core.master_paths(folder, stem, core.NORMAL)
    if not all(os.path.isfile(p) for p in (path, npz)):
        return None, None, 'missing', None
    from .ao_bake_apply import mesh_state
    state = mesh_state(nrec, ev, item, nrec.get('tris'))
    if state != 'SAME' and outdated == 'KEEP':
        return None, None, 'kept', state
    with np.load(npz) as z:
        muv, tri_src = np.asarray(z['muv'], np.float64), np.asarray(z['tri_src'], np.int64)
    n = len(ev['tris'])
    if len(tri_src) and int(tri_src.max()) >= n:
        return None, None, 'mesh changed', 'MESH'
    full = np.full((n, 3, 2), np.nan)
    full[tri_src] = muv.reshape(-1, 3, 2)
    nat = core.native_copy()
    if PAGED:
        master = nat.PagedNormal(path, os.path.join(folder, stem) + '.normal.page', threads=threads)
    else:
        master = nat.normal_read(path)
    return master, full, '', state


def normal_set_steps(context, material, objects=None, settings=None, target=None, only=None, outdated='APPLY',
                     poll=None):
    """From Master of the normal into one texture set (apply_set_steps' kind 'normal'): a generator of (phase, done,
    total, name) steps; returns the report (report_lines' keys). objects: Selected Objects Only (their items), None:
    All Objects Sharing the Material. target: a PreviewTarget (the Preview: in its own Space, its rows, missing, written
    and owner set); None: the set's NormalTarget. only: the item stems to copy (the Preview's stored copies)."""
    from . import ao_bake_normal as nm
    t0 = time.time()
    nat = core.native_copy()
    why = nat.unavailable()
    if why:
        return dict(material=material.name, error=f'AO Bake not available: {why}')
    scene = context.scene
    folder = store.bake_folder()
    settings = settings or material.fss_ao_apply
    s = scene.fss_ao_bake
    threads = int(s.threads) or None
    preview = target is not None and getattr(target, 'in_memory', False)
    # decision 81: the Preview's own Space
    space = str(s.preview_normal_space) if preview else getattr(settings, 'normal_space', 'TANGENT')
    tgt = target if target is not None else NormalTarget(scene, material, settings, folder)
    pixels = preview_pixels(tgt) if preview else tgt.pixels
    H, W = pixels.shape[:2]
    row = store._state['sets'].get(material.name) or {}
    stems = list(row.get('items', ()))
    want = set(store.items_for_objects(objects)) if objects is not None else None
    if only is not None:
        want = set(only) if want is None else want & set(only)
    masters = store.read_index(folder).get('masters', {}) if folder else {}
    dg = context.evaluated_depsgraph_get()
    padding = int(getattr(s, 'normal_padding', s.padding))
    report = dict(material=material.name, kind='normal', path=tgt.path, size=(W, H), copied=[], written_px=0,
                  white=[], outdated=[], mesh_changed=[], kept_outdated=[], shape_changed=[], faces_under_4x=0,
                  faces=0, space=space, target=tgt.kind, warnings=list(tgt.warnings))
    parts = []  # (stem, name, NormalPart args without the master, write)
    for i, stem in enumerate(stems):
        item = store._state['items'].get(stem)
        if item is None:
            continue
        yield 'master', i, len(stems), item['name']
        obj, ev, uv, in_set = store_set_tris(item, material, dg)
        if obj is None:
            if want is None or stem in want:
                from .ao_bake_apply import GONE
                report['white'].append((item['name'], GONE, 0))
            continue
        tri = np.nonzero(in_set)[0]
        if not len(tri) or uv is None:
            continue
        report['faces'] += int(len(tri))
        uv_name = obj.data.uv_layers.active.name if obj.data.uv_layers.active else item['uv']
        tangent = sign = None
        if space == 'TANGENT':
            tg, sg = nm.tangent_frames(obj, dg, uv_name, ev)
            tangent, sign = tg[tri], sg[tri]
        write = want is None or stem in want
        parts.append(dict(stem=stem, name=item['name'], item=item, ev=ev, tri=tri, write=write, label=i + 1,
                          uv=uv[tri], normal=ev['cn'][tri], tangent=tangent, sign=sign))
    written = np.zeros((H, W), np.uint8)
    missing = np.zeros((H, W), np.uint8)
    owner = np.zeros((H, W), np.uint16)
    counts = dict(inside=0, padding=0, missing=0)
    todo = [p for p in parts if p['write']]
    for k, p in enumerate(todo):  # one master at a time: the other parts claim their texels, unwritten
        yield 'master', k, len(todo), p['name']
        master, muv, why, state = _master(folder, p['stem'], masters.get(p['stem']), p['ev'], p['item'], outdated,
                                          threads=threads)
        if why == 'kept':
            report['kept_outdated'].append(p['name'])
        elif why:
            report['white'].append((p['name'], why, 0))
        elif state == 'MESH':
            report['mesh_changed'].append(p['name'])
        elif state == 'SHAPE':
            report['shape_changed'].append(p['name'])
        args = []
        for q in parts:
            mine = q is p
            args.append(nat.NormalPart(q['uv'], q['normal'], q['tangent'], q['sign'],
                                       muv=muv[q['tri']] if (mine and muv is not None) else None,
                                       master=master if mine else None, write=mine and why != 'kept',
                                       label=q['label']))
        try:
            c = nat.normal_apply(pixels, args, tgt.maxv if not preview else 65535, padding, space, written=written,
                                 missing=missing, owner=owner, threads=threads)
        finally:
            if hasattr(master, 'close'):
                if hasattr(master, 'stats'):
                    report.setdefault('paged', []).append(dict(name=p['name'], W=master.W, H=master.H,
                                                               **master.stats))
                del args
                master.close()
        for key in counts:
            counts[key] += int(c[key])
        if not why:
            report['copied'].append(p['name'])
        del master, muv
    report['written_px'] = int(written.sum())
    report['counts'] = counts
    if preview:
        tgt.rows = np.ascontiguousarray(pixels[::-1])
        tgt.written, tgt.missing = written.astype(bool), missing.astype(bool) & ~written.astype(bool)
        tgt.owner = owner
        report['white_px'] = 0
    else:
        report['by'] = yield from tgt.write_steps(threads)
        from .ao_bake_apply import put_back, show_written
        put_back(tgt, report)
        show_written(tgt.path)
    if tgt.backup:
        report['backup'] = tgt.backup
    report['seconds'] = round(time.time() - t0, 2)
    return report


def store_set_tris(item, material, dg):
    """ao_bake_apply._set_tris for the normal (the first user that holds the material)."""
    from .ao_bake_apply import _set_tris
    return _set_tris(item, material, dg, kind='normal')
