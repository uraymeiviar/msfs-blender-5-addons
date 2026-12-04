"""The Bake Preview's copies stored on disk (light-occlusion journal decision 55): one copy per texture set, Apply's
kind and preview size, kept beside the masters so a copy is made once and reused after Blender is restarted.

- Where: <blend>.bake/preview/<set>.<kind>.<size>.png, .own.png and .json (the set's name as Apply makes a file
  name of it).
- <...>.png: the copy's values, 16-bit, the rows as Apply's new separate file of this size would hold them (grey for
  AO, curvature, roughness, metal and LO; RGB for albedo, emissive and GI). Any image viewer opens it.
- <...>.own.png: 16-bit grey, per pixel which object wrote it: 1 + its index in the record's `stems` (0: none) in
  the low 14 bits, bit 15 its face without a master (magenta in the preview), bit 14 Flatten LO White (decision 49).
- <...>.json: the record: the schema, the set, kind and size, the settings the copy used (`settings`), the set's
  items in order (`stems`), and for each item copied into the file what it was copied from (`sigs`: its master's
  files, its mesh, its object; ao_bake_preview.stem_sig). An item not in `sigs` has not been copied.
- Written safe against a crash (decision 50): each image written to a .tmp, forced to disk and swapped in; the record
  last, with the images' sizes, so a record never describes images that are not whole. A file that does not read is
  treated as no file: the copy is made again.
Numpy and the C++ PNG code only: a worker thread may run read and write.
"""

import json
import os
import time

import numpy as np

from . import ao_bake_core as core

SCHEMA = 1  # raised when the copy changes what it writes: every stored copy is made again
FOLDER = 'preview'
GREY = ('ao', 'curv', 'rough', 'metal', 'lo')  # stored as one grey channel (the AO and curvature R = G = B)
OWNER_MAX = (1 << 14) - 1  # the items a set can have for its copy to be stored
MISSING_BIT = np.uint16(1 << 15)
WHITE_BIT = np.uint16(1 << 14)
ROWS = 256  # rows per block given to the PNG writer


def folder_of(bake_folder):
    return os.path.join(bake_folder, FOLDER) if bake_folder else None


def safe(name):
    return ''.join(c if (c.isalnum() or c in '-_.') else '_' for c in name)


def base_path(bake_folder, set_name, kind, size):
    """<bake folder>/preview/<set>.<kind>.<size> (None without a bake folder)."""
    folder = folder_of(bake_folder)
    return os.path.join(folder, f'{safe(set_name)}.{kind}.{int(size)}') if folder else None


def paths(base):
    return base + '.png', base + '.own.png', base + '.json'


def remove(base):
    """The stored copy's three files removed (Update copies the whole set again)."""
    for p in paths(base):
        try:
            os.remove(p)
        except OSError:
            pass


def _write_png(path, vals, threads):
    """vals (H, W, C) uint16, the bottom row first, as a 16-bit PNG (the top first in the file), safe against a
    crash. Returns its size in bytes."""
    H, W, C = vals.shape
    tmp = path + '.tmp'
    writer = core.png_writer(tmp, W, H, 16, C, threads=threads)
    try:
        for top in range(0, H, ROWS):
            r0, r1 = H - min(H, top + ROWS), H - top
            writer.write(np.ascontiguousarray(vals[r0:r1][::-1]))
        writer.close()
    except BaseException:
        writer.abort()
        raise
    core.replace_file(tmp, path)
    return os.path.getsize(path)


def write(base, kind, rows, owner, missing, white, record, threads=None):
    """A copy stored: rows uint16 (H, W, 3) the bottom row first (as the Preview keeps it), owner uint16 (H, W),
    missing and white bool (H, W) or None; record the dict of the module's docstring (its `files` set here)."""
    os.makedirs(os.path.dirname(base), exist_ok=True)
    png, own, rec = paths(base)
    vals = rows[:, :, :1] if kind in GREY else rows
    own_v = owner.copy()
    if missing is not None:
        own_v[missing] |= MISSING_BIT
    if white is not None:
        own_v[white] |= WHITE_BIT
    record = dict(record, schema=SCHEMA, kind=kind, size=[int(rows.shape[1]), int(rows.shape[0])],
                  written_at=time.strftime('%Y-%m-%d %H:%M:%S'))
    record['files'] = dict(png=_write_png(png, vals, threads), own=_write_png(own, own_v[:, :, None], threads))
    core.write_json(rec, record)


def read_record(base):
    """The stored record, or None (no file, another schema, its images not as it says)."""
    if base is None:
        return None
    png, own, rec = paths(base)
    try:
        with open(rec, encoding='utf-8') as f:
            record = json.load(f)
        files = record.get('files') or {}
        if (record.get('schema') != SCHEMA or os.path.getsize(png) != files.get('png')
                or os.path.getsize(own) != files.get('own')):
            return None
    except (OSError, ValueError, AttributeError):
        return None
    return record


def read(base, record, threads=None):
    """(rows uint16 (H, W, 3) the bottom row first, owner uint16 (H, W), missing, white bool (H, W)) of a stored copy
    whose record read_record returned; None when its images do not read or do not match the record."""
    png, own, _rec = paths(base)
    W, H = record['size']
    try:
        vals, bits, _ct = core.read_png(png, threads=threads)
        ov, obits, _oct = core.read_png(own, threads=threads)
    except (OSError, ValueError, RuntimeError, core.PngNotDecoded, Exception):  # a damaged file: copied again
        return None
    if vals.ndim == 2:
        vals = vals[:, :, None]
    if ov.ndim == 3:
        ov = ov[:, :, 0]
    if bits != 16 or obits != 16 or vals.shape[:2] != (H, W) or ov.shape != (H, W):
        return None
    if vals.shape[2] not in (1, 3):
        return None
    nat = core.native_copy()
    if not nat.unavailable():  # the same arrays from one threaded pass each (performance-pass journal)
        if vals.shape[2] == 1:
            vals = nat.preview_grey3(vals, threads)
        owner, missing, white = nat.preview_owner(ov, OWNER_MAX, MISSING_BIT, WHITE_BIT, threads)
        return np.ascontiguousarray(vals), owner, missing, white
    if vals.shape[2] == 1:
        vals = np.repeat(vals, 3, axis=2)
    missing = (ov & MISSING_BIT) != 0
    white = (ov & WHITE_BIT) != 0
    owner = (ov & np.uint16(OWNER_MAX)).astype(np.uint16)
    return np.ascontiguousarray(vals), owner, missing, white
