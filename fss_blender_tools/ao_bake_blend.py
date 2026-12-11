"""Blend Run (light-occlusion journal decision 70): a bake of the selected objects mixed into their masters instead of
replacing them, to add a pose to the LO (and the AO) of something that moves.

- What is baked: AO, LO and GI only (their bake ticks), in the current frame, one pose: every object where it stands
  now. A shared mesh's selected copies only, each in its own place; several selected copies are averaged (each counts
  the same) before the mix. CM and the material channels are not baked by a Blend Run.
- Where: the second Blender bakes into a scratch folder (<bake folder>/blend_run) that holds a copy of each master's
  index entry and its layouts (.ao.map/.ao.npz, .lo.map/.lo.npz), so its layouts are kept and the real masters and
  index.json are not touched while it runs. A master whose layout the bake did not keep is refused.
- The mix, per texel, the master's value (old) and the bake's (new), all linear: Most Lit max(old, new), Darkest
  min(old, new), Multiply old x new, Average old x (1 - Weight) + new x Weight. AO: its image and its raw bake (what a
  later denoise starts from) when both have one. GI follows the LO: Most Lit takes the GI of the lighter LO, Darkest
  and Multiply of the darker; Average mixes the GI by the Weight.
- Refused, with the reason, before the bake: no master of that layer yet, the mesh changed since its bake (or the
  layer is in an older layout), LO Density changed since its LO bake, an AO from a vertex colour, a PNG master; LO and
  GI of an object used as White (Flatten LO).
- All or nothing per master: every mixed image encoded to a temporary file first, then each image in place moved into
  the undo folder (<bake folder>/blend_undo) and the new one moved in; on a failure the images are put back.
- Recorded: the entry's ao_blends (the AO) and lo.blends (LO and GI), one dict per blend (time, mode, weight, frame,
  copies, groups); a normal bake of that layer writes its record anew and so drops them. The grades are not changed.
- Undo Blend: one step back per master, the images of its last blend put back and its record restored; refused once
  that layer was baked again since.
"""

import json
import os
import shutil
import time

import numpy as np

from . import ao_bake_core as core
from . import ao_bake_store as store

SCRATCH = 'blend_run'
UNDO = 'blend_undo'
ROWS = 256
MODES = [
    ('LIGHTEST', 'Most Lit', "Each texel keeps the lighter of the master and the new pose: a surface the new pose "
     "leaves open lights up"),
    ('DARKEST', 'Darkest', "Each texel keeps the darker of the master and the new pose: the new pose's shadows are "
     "added where they are darker"),
    ('MULTIPLY', 'Multiply', "The master times the new pose: the shadows of both add up"),
    ('AVERAGE', 'Average', "The master and the new pose mixed by the Weight: a shadow only one has shows faintly")]
MODE_NAMES = {k: n for k, n, _d in MODES}


def scratch_folder(folder):
    return os.path.join(folder, SCRATCH)


def undo_folder(folder):
    return os.path.join(folder, UNDO)


def selected_copies(context):
    """{mesh name: [names of its selected copies]} of the shared meshes with a selected copy."""
    out = {}
    for o in getattr(context, 'selected_objects', None) or ():
        if o.type == 'MESH' and o.data is not None and o.data.users > 1:
            out.setdefault(o.data.name, []).append(o.name)
    return {k: sorted(v) for k, v in out.items()}


def _ao_problem(folder, stem, entry, item):
    if entry is None or not core.group_in_main(folder, stem, entry, 'ao'):
        if entry is not None and core.layer_source(folder, stem, entry, 'ao')[0]:
            return 'the mesh changed since its bake'
        return 'no AO master yet'
    if item.get('grade') == 'MESH':
        return 'the mesh changed since its bake'
    if item.get('grade') == 'SHAPE':  # bake decision 117: a new layout: Replace first
        return 'the shape changed since its bake (bake it with Replace first)'
    if (entry.get('ao_source') or {}).get('vertex_color'):
        return 'its AO comes from a vertex colour'
    if not os.path.isfile(core.image_paths(folder, stem)[0]):
        return 'an old PNG master: bake it again first'
    return None


def _lo_problem(folder, entry, item, g, want_density, mode):
    base = item.get('lo_base') or {}
    gr = base.get(g, 'MISSING')
    if gr == 'MISSING':
        return f'no {core.LO_NAMES[g]} master yet'
    if gr == 'MESH':
        return 'the mesh changed since its bake'
    if gr == 'SHAPE':  # bake decision 117
        return 'the shape changed since its bake (bake it with Replace first)'
    if core.LAYER_LAYOUTS:  # bake panel decision 62: LO's own layout settings
        if (item.get('lay_changed') or {}).get('lo'):
            return "LO's layout settings changed since its bake"
    elif int(((entry or {}).get('lo') or {}).get('fraction') or 0) != int(want_density):
        return 'LO Density changed since its bake'
    if g == 'gi' and mode != 'AVERAGE' and base.get('lo', 'MISSING') in ('MISSING', 'MESH'):
        return 'GI follows the LO: no LO master'
    return None


def plan(context, s, mode):
    """What a Blend Run bakes and mixes, from the last Refresh's items of the selected objects: dict(what {stem: (ao,
    cm, dn)}, lo {stem: [groups baked]}, mix {stem: dict(ao, lo [groups mixed], name, copies)}, refused [(name,
    why)])."""
    import bpy
    items = store._state['items']
    folder = store.bake_folder()
    masters = store.read_index(folder, use_cache=False).get('masters', {}) if folder else {}
    want_lo = store.lo_layers_wanted(s)
    what, lo, mix, refused = {}, {}, {}, []
    for stem in store.items_for_objects(context.selected_objects):
        it = items.get(stem) or {}
        name = it.get('name') or stem
        if it.get('channels_only'):
            refused.append((name, 'material channels only: no AO, LO or GI'))
            continue
        copies = None
        if len(it.get('users') or ()) > 1:
            copies = [c['object'] for c in it.get('blend_copies') or ()]
            if not copies:
                refused.append((name, 'none of its selected copies is baked (hidden or excluded)'))
                continue
        entry = masters.get(stem)
        m = dict(ao=False, lo=[], name=name, copies=copies)
        if s.bake_ao:
            why = _ao_problem(folder, stem, entry, it)
            if why:
                refused.append((name, f'AO: {why}'))
            else:
                m['ao'] = True
        if want_lo:
            obj = bpy.data.objects.get(it.get('object') or '')
            if store.lo_flatten(obj, context.scene, it) == 'WHITE':
                refused.append((name, 'LO and GI: used as White (Flatten LO)'))
            else:
                for g in want_lo:
                    why = _lo_problem(folder, entry, it, g, s.lo_density, mode)
                    if why:
                        refused.append((name, f'{core.LO_NAMES[g]}: {why}'))
                    else:
                        m['lo'].append(g)
        if m['ao']:
            what[stem] = (True, False, False)
        if m['lo']:  # GI compares by the LO: the LO baked with it, mixed only when asked
            lo[stem] = [g for g in core.LO_GROUPS if g in m['lo'] or g == 'lo']
        if m['ao'] or m['lo']:
            mix[stem] = m
    return dict(what=what, lo=lo, mix=mix, refused=refused)


def prepare(folder, stems):
    """The scratch folder made anew: an index of the masters' entries and a copy of their layouts. Returns its path."""
    scratch = scratch_folder(folder)
    if os.path.isdir(scratch):
        shutil.rmtree(scratch)
    os.makedirs(scratch)
    masters = store.read_index(folder, use_cache=False).get('masters', {})
    index = dict(schema=core.SCHEMA, settings={}, masters={k: masters[k] for k in stems if k in masters})
    core.write_json(os.path.join(scratch, core.INDEX), index)
    for stem in stems:
        # bake panel decision 62: every layer's own layout (the curvature's, LO's), the shared one of 0.195.0
        for ext in [f'.{g}.{e}' for g in ('ao', 'curv', 'lo') + core.CHANNEL_GROUPS for e in ('map', 'npz')]:
            src = os.path.join(folder, stem + ext)
            if os.path.isfile(src):
                shutil.copyfile(src, os.path.join(scratch, stem + ext))
    return scratch


def _same_layout(folder, scratch, stem, lay):
    try:
        with np.load(os.path.join(folder, f'{stem}.{lay}.npz')) as z:
            a = core._layout(z)
        with np.load(os.path.join(scratch, f'{stem}.{lay}.npz')) as z:
            b = core._layout(z)
    except (OSError, ValueError, KeyError):
        return False
    return (a['W'] == b['W'] and a['H'] == b['H'] and np.array_equal(a['tri_src'], b['tri_src'])
            and np.array_equal(a['muv'], b['muv']))


def _op(mode, weight, a, b):
    if mode == 'LIGHTEST':
        return np.maximum(a, b)
    if mode == 'DARKEST':
        return np.minimum(a, b)
    if mode == 'MULTIPLY':
        return a * b
    return a * (1.0 - weight) + b * weight


def _read(path, threads):
    return core.jxl().read_whole(path, threads=threads or core.jxl().THREADS)


def _mixed(folder, stem, kind, old, new, mode, weight, threads, take_new=None):
    """One image mixed into a ChannelWriter (encoded, not yet in place). take_new: GI's per-texel choice (the LO's)."""
    H, W = old.shape
    w = core.ChannelWriter(folder, stem, kind, W, H, threads=threads)
    try:
        for y0 in range(0, H, ROWS):
            a = old[y0:y0 + ROWS].astype(np.float32) / 65535.0
            b = new[y0:y0 + ROWS].astype(np.float32) / 65535.0
            if take_new is None or mode == 'AVERAGE':
                out = _op(mode, weight, a, b)
            else:
                out = np.where(take_new[y0:y0 + ROWS], b, a)
            w.write_rows(np.ascontiguousarray(core.quantize16(out)), None)
        w.encode()
    except BaseException:
        w.abort()
        raise
    return w


def _put_in_place(writers, undo, stem):
    """The encoded images put in place, all or none; the images replaced moved into the undo folder."""
    moved = []
    try:
        for w in writers:
            dst = os.path.join(undo, os.path.basename(w.image))
            core.replace_file(w.image, dst, flush=False)
            moved.append((w.image, dst))
            w.commit()
    except BaseException:
        for image, dst in reversed(moved):
            core.replace_file(dst, image, flush=False)
        for w in writers:
            w.abort()
        raise
    return [os.path.basename(d) for _i, d in moved]


def _clear_undo(undo, stem):
    rec = os.path.join(undo, stem + '.json')
    try:
        with open(rec, encoding='utf-8') as f:
            names = json.load(f).get('images') or []
    except (OSError, ValueError):
        names = []
    for n in names + [stem + '.json']:
        try:
            os.remove(os.path.join(undo, n))
        except OSError:
            pass


def baked_layers(scratch, results):
    """{stem: {'ao', 'lo'}}: the layers the scratch bake baked (its job items and results)."""
    try:
        with open(os.path.join(scratch, 'job.json'), encoding='utf-8') as f:
            items = json.load(f).get('items') or []
    except (OSError, ValueError):
        return {}
    out, pos = {}, 0
    for r in results or ():
        i = next((i for i in range(pos, len(items)) if items[i].get('key') == r.get('key')), None)
        if i is None:
            continue
        pos = i + 1
        if r.get('status') == 'baked':
            out.setdefault(r['key'], set()).add('lo' if items[i].get('layer') == 'LO' else 'ao')
    return out


def mix(folder, blend, results, frame, threads=None):
    """After the scratch bake: each master's baked layers mixed into it (module docstring). blend: dict(mix, mode,
    weight) as planned. Returns dict(kinds {stem: Apply's kinds changed}, lines, mixed {stem: [groups]}, failed)."""
    scratch = scratch_folder(folder)
    mode, weight = blend['mode'], float(blend.get('weight', 0.5))
    undo = undo_folder(folder)
    os.makedirs(undo, exist_ok=True)
    baked = baked_layers(scratch, results)
    index = store.read_index(folder, use_cache=False)
    masters = index.get('masters', {})
    out = dict(kinds={}, lines=[], mixed={}, failed=[])
    stamp = time.strftime('%Y-%m-%d %H:%M:%S')
    changed_index = False
    for stem, m in blend['mix'].items():
        name = m.get('name') or stem
        entry = masters.get(stem)
        got = baked.get(stem, set())
        want_ao = m['ao'] and 'ao' in got
        want_lo = [g for g in m['lo'] if 'lo' in got]
        notes = []
        if m['ao'] and not want_ao:
            notes.append('AO not baked')
        if m['lo'] and not want_lo:
            notes.append('LO and GI not baked')
        if want_ao and not _same_layout(folder, scratch, stem, 'ao'):
            want_ao = False
            notes.append('AO: the bake made a new layout (bake it with Replace first)')
        if want_lo and not _same_layout(folder, scratch, stem, 'lo'):
            want_lo = []
            notes.append('LO: the bake made a new layout (bake it with Replace first)')
        if entry is None or not (want_ao or want_lo):
            out['lines'].append(f"{name}: not blended: {'; '.join(notes) or 'nothing baked'}")
            continue
        writers, kinds = [], []
        try:
            if want_ao:
                for kind in ('ao', 'ao.raw'):
                    a, b = core.image_paths(folder, stem, kind)[0], core.image_paths(scratch, stem, kind)[0]
                    if os.path.isfile(a) and os.path.isfile(b):
                        old, new = _read(a, threads), _read(b, threads)
                        if old.shape != new.shape:
                            raise ValueError(f'{kind}: {new.shape[1]} x {new.shape[0]} px, the master '
                                             f'{old.shape[1]} x {old.shape[0]}')
                        writers.append(_mixed(folder, stem, kind, old, new, mode, weight, threads))
                        kinds.append(kind)
                        del old, new
                if 'ao' not in kinds:
                    want_ao = False
                    notes.append('AO: no image in the bake')
            if want_lo:
                lo_old = _read(core.lo_paths(folder, stem, 'lo')[0], threads)
                lo_new = _read(core.lo_paths(scratch, stem, 'lo')[0], threads)
                if lo_old.shape != lo_new.shape:
                    raise ValueError('LO: the bake and the master differ in size')
                if 'lo' in want_lo:
                    writers.append(_mixed(folder, stem, 'lo', lo_old, lo_new, mode, weight, threads))
                    kinds.append('lo')
                if 'gi' in want_lo:
                    take_new = None
                    if mode == 'LIGHTEST':
                        take_new = lo_new > lo_old
                    elif mode in ('DARKEST', 'MULTIPLY'):
                        take_new = lo_new < lo_old
                    del lo_old, lo_new
                    for k in core.LO_KINDS['gi']:
                        old = _read(core.image_paths(folder, stem, k)[0], threads)
                        new = _read(core.image_paths(scratch, stem, k)[0], threads)
                        writers.append(_mixed(folder, stem, k, old, new, mode, weight, threads, take_new))
                        kinds.append(k)
                        del old, new
        except Exception as exc:  # noqa: BLE001 -- the master as before, the others blended
            for w in writers:
                w.abort()
            out['failed'].append((name, f'{type(exc).__name__}: {exc}'))
            out['lines'].append(f'{name}: not blended, failed (its master unchanged): {type(exc).__name__}: {exc}')
            continue
        if not writers:
            out['lines'].append(f"{name}: not blended: {'; '.join(notes) or 'nothing baked'}")
            continue
        _clear_undo(undo, stem)
        try:
            images = _put_in_place(writers, undo, stem)
        except Exception as exc:  # noqa: BLE001
            out['failed'].append((name, f'{type(exc).__name__}: {exc}'))
            out['lines'].append(f'{name}: not blended, failed (its master unchanged): {type(exc).__name__}: {exc}')
            continue
        rec = dict(mode=mode, at=stamp, frame=frame)
        if mode == 'AVERAGE':
            rec['weight'] = round(weight, 4)
        if m.get('copies'):
            rec['copies'] = list(m['copies'])
        lo_rec = entry.get('lo') or {}
        undo_rec = dict(images=images, kinds=kinds, at=stamp, ao_baked_at=entry.get('baked_at'),
                        ao_blends=entry.get('ao_blends'), lo_blends=lo_rec.get('blends'),
                        lo_baked_at={g: ((lo_rec.get('layers') or {}).get(g) or {}).get('baked_at') for g in want_lo})
        core.write_json(os.path.join(undo, stem + '.json'), undo_rec)
        groups = []
        if want_ao:
            entry['ao_blends'] = list(entry.get('ao_blends') or []) + [dict(rec)]
            groups.append('ao')
        if want_lo:
            lo_rec = dict(lo_rec)
            lo_rec['blends'] = list(lo_rec.get('blends') or []) + [dict(rec, groups=list(want_lo))]
            entry['lo'] = lo_rec
            groups += want_lo
        changed_index = True
        out['mixed'][stem] = groups
        out['kinds'][stem] = set(groups)
        words = ', '.join({'ao': 'AO', 'lo': 'LO', 'gi': 'GI'}[g] for g in groups)
        line = f"{name}: {words} blended ({MODE_NAMES[mode]}" + (f', weight {weight:.2f}' if mode == 'AVERAGE' else '')
        line += f', frame {frame:g})'
        if m.get('copies') and len(m['copies']) > 1:
            line += f"; copies {', '.join(m['copies'])} averaged"
        if notes:
            line += '; ' + '; '.join(notes)
        out['lines'].append(line)
    if changed_index:
        store.write_index(folder, index)
    _append_log(folder, scratch)
    shutil.rmtree(scratch, ignore_errors=True)
    return out


def _append_log(folder, scratch):
    try:
        with open(os.path.join(scratch, 'bake.log'), encoding='utf-8') as f:
            text = f.read()
    except OSError:
        return
    try:
        with open(os.path.join(folder, 'bake.log'), 'a', encoding='utf-8') as f:
            f.write('--- Blend Run (baked in blend_run) ---\n' + text)
    except OSError:
        pass


def discard(folder):
    """A Blend Run cancelled or failed before its mix: the scratch folder removed (its log kept in bake.log)."""
    scratch = scratch_folder(folder)
    if os.path.isdir(scratch):
        _append_log(folder, scratch)
        shutil.rmtree(scratch, ignore_errors=True)


def undo_record(folder, stem):
    try:
        with open(os.path.join(undo_folder(folder), stem + '.json'), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


TO_MASTER_WORDS = dict(ao='AO', curv='Curvature', lo='LO', gi='GI', **core.CHANNEL_NAMES)


def _to_master_stamp(entry, g):
    """Bake-panel redesign hand-off 3b: when a layer was last written (ao_bake_source.group_stamp)."""
    entry = entry or {}
    if g == 'ao':
        return entry.get('baked_at')
    if g == 'curv':
        return (entry.get('curvature') or {}).get('baked_at')
    if g in core.LO_GROUPS:
        return (((entry.get('lo') or {}).get('layers') or {}).get(g) or {}).get('baked_at')
    return ((entry.get('channels') or {}).get(g) or {}).get('baked_at')


def _to_master_restore(entry, g, rec):
    """A layer's record as it was before a To Master blend (ao_bake_source.restore_record)."""
    if g == 'ao':  # the AO's keys as they were: a key the entry did not have removed
        for k in ('ao_source', 'denoise', 'baked_at', 'mesh_hash', 'topo_hash', 'ao_blends'):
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


def undo_problem(folder, stem, entry, rec):
    """Why the last blend of the master cannot be undone (None: it can)."""
    if rec is None:
        return 'no blend to undo'
    if entry is None:
        return 'no master'
    if rec.get('to_master'):  # hand-off 3b: a To Master job's blend (ao_bake_source.save_undo)
        for g, at in (rec.get('after') or {}).items():
            if _to_master_stamp(entry, g) != at:
                return f'its {TO_MASTER_WORDS.get(g, g)} was written again since the blend'
        return None
    if any(k in ('ao', 'ao.raw') for k in rec.get('kinds') or ()) and entry.get('baked_at') != rec.get('ao_baked_at'):
        return 'its AO was baked again since the blend'
    layers = (entry.get('lo') or {}).get('layers') or {}
    for g, at in (rec.get('lo_baked_at') or {}).items():
        if (layers.get(g) or {}).get('baked_at') != at:
            return f'its {core.LO_NAMES[g]} was baked again since the blend'
    return None


def undo(folder, stems):
    """Undo Blend: the last blend of each master taken back. Returns dict(kinds {stem: set}, lines)."""
    index = store.read_index(folder, use_cache=False)
    masters = index.get('masters', {})
    out = dict(kinds={}, lines=[])
    u = undo_folder(folder)
    changed = False
    for stem in stems:
        entry = masters.get(stem)
        rec = undo_record(folder, stem)
        name = (entry or {}).get('name') or stem
        why = undo_problem(folder, stem, entry, rec)
        if why:
            if rec is not None:
                out['lines'].append(f'{name}: not undone: {why}')
            continue
        missing = [n for n in rec['images'] if not os.path.isfile(os.path.join(u, n))]
        if missing:
            out['lines'].append(f"{name}: not undone: {', '.join(missing)} missing in {UNDO}")
            continue
        for n in rec['images']:
            core.replace_file(os.path.join(u, n), os.path.join(folder, n), flush=False)
        if rec.get('to_master'):  # hand-off 3b: the files the blend added removed, the layers' records put back
            for n in rec.get('created') or ():
                try:
                    os.remove(os.path.join(folder, n))
                except OSError:
                    pass
            for g, old in (rec.get('old') or {}).items():
                _to_master_restore(entry, g, old)
            changed = True
            try:
                os.remove(os.path.join(u, stem + '.json'))
            except OSError:
                pass
            groups = list(rec.get('groups') or ())
            out['kinds'][stem] = set(groups)
            out['lines'].append(f"{name}: last blend undone ({', '.join(TO_MASTER_WORDS.get(g, g) for g in groups)})")
            continue
        kinds = set(rec.get('kinds') or ())
        if kinds & {'ao', 'ao.raw'}:
            if rec.get('ao_blends'):
                entry['ao_blends'] = rec['ao_blends']
            else:
                entry.pop('ao_blends', None)
        if rec.get('lo_baked_at'):
            lo_rec = dict(entry.get('lo') or {})
            if rec.get('lo_blends'):
                lo_rec['blends'] = rec['lo_blends']
            else:
                lo_rec.pop('blends', None)
            entry['lo'] = lo_rec
        changed = True
        try:
            os.remove(os.path.join(u, stem + '.json'))
        except OSError:
            pass
        groups = (['ao'] if kinds & {'ao', 'ao.raw'} else []) + [g for g in core.LO_GROUPS
                                                                  if set(core.LO_KINDS[g]) & kinds]
        out['kinds'][stem] = set(groups)
        out['lines'].append(f"{name}: last blend undone ({', '.join(core.LO_NAMES.get(g, 'AO') for g in groups)})")
    if changed:
        store.write_index(folder, index)
    return out


def blend_lines(entry):
    """The Object box's lines: (AO line or None, LO line or None), e.g. 'blended 2x (Most Lit, Average)'."""
    def line(blends):
        if not blends:
            return None
        modes = list(dict.fromkeys(MODE_NAMES.get(b.get('mode'), b.get('mode')) for b in blends))
        return f"blended {len(blends)}x ({', '.join(modes)})"
    return line((entry or {}).get('ao_blends')), line(((entry or {}).get('lo') or {}).get('blends'))
