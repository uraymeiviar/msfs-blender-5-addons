"""AO Bake: the masters outside the .blend, their staleness, and the bake in a second Blender (auto-bake journal,
decisions 12 to 18, 21 and 27; P32 to P35).

- Storage (decisions 13, 18, 21): `<blend_name>.bake/` beside the .blend holds index.json (schema, settings, each
  master's keys) and per master `<stem>.ao.jxl` (16-bit grey, lossless JPEG XL, decision 37; a `<stem>.ao.png` of
  0.55, or one baked without the JPEG XL library, counts as missing: apply-native-copy decision 6), `<stem>.ao.map`
  (filled pixels and the face map, written row by row; Session 23) and `<stem>.ao.npz` (the layout). A master belongs to an
  object, or to a mesh that several objects share (self-shading only, P35). Its stem is the name made safe for the file
  system plus a short hash of the name (ao_bake_core.safe_stem).
- Staleness (decision 17, P33): mesh changed when the hash of the evaluated triangles, positions and corner normals
  differs; surroundings changed when the hash of the object's world matrix, each occluder within the AO distance of its
  bounds (name, world matrix, geometry hash, tags) and the settings differs. A master missing for an object whose
  geometry hash matches exactly one orphaned master (its object or mesh gone) is linked to it again (a rename).
- Rules (P35, decision 15; decision 112: the tags alone, no rule of material classes): baked are the visible LOD0
  mesh objects with faces and a UV map, without the Skip-AO-Bake, No Texture or Invisible tags, and their
  faces with a material (a texture set); an object without such faces is excluded (decision 30). An object with the
  Skip-AO-Bake tag alone gets a master of the material channels only (decision 110). Occluders are the visible LOD0
  meshes without the Non-AO-Occluder or Invisible tags, all their faces (light-occlusion
  journal decision 59: No Export is about the export only). Before decision 112 decal, glass,
  windshield, invisible and occluder materials (uv_autoseam._is_skip_material) were neither baked nor occluders
  (MATERIAL_RULE, kept for the tests' recorded references). Moving ones too (decision 59): Refresh steps through the frames of the file's animation once (motion()) and
  compares every object's placement; an occluder rigid to the object (both static, or moving together) shades it as
  placed; one that moves against it (or the object against it) is placed at each of the object's poses, spread over
  their animation, and averaged (one pose: the current frame). Near means within the AO distance (decisions 15 and
  64 and 65): the world boxes' gap first, then the gap of the objects' own boxes as placed (rotated with the
  object): at the current frame for one pose, else at each sampled frame, near when near at any of them. A mover whose motion cannot be sampled (a driver only,
  a driver only) casts no AO, as before. A shared mesh gets its self-shading only.
- Options (decisions 34 and 35; a scene default and a per-object override, `fss_ao_bake` on the object): an object
  with something moving against it is baked in N poses spread over that motion's frames and averaged (N = 1: the
  current frame, decision 59); the occluders are the
  scene rule, the object alone (Self only) or Custom: the scene rule when its Scene as occluder is on, else none,
  minus the list's ignored objects, plus its added ones (decision 60; posed with the target). Changing one makes the
  master "surroundings changed"; at one pose and the scene rule the hashes are those of 0.57.
- The bake (decisions 12 and 36, P34) runs in a second Blender (ao_bake_runner.py), hidden or with its window, on a
  snapshot of the current state (a copy of the open file written into the bake folder, unsaved changes included, the
  .blend untouched; removed after the bake); this module writes the snapshot and the job, starts it, reads its
  status.json and creates the `cancel` file.
- Material channels (decisions 79 to 81): the entry's `channels` ({group: mesh_hash, baked_at, samples, object,
  skipped}); a channel's grade is UP_TO_DATE, MESH (baked for another mesh) or MISSING, never stale from the material
  or the surroundings; a bake bakes only the chosen channels (Missing and Stale: those not up to date).
The hashes are computed by refresh(), never while a panel draws.
"""

import hashlib
import json
import math
import os
import subprocess
import time
from pathlib import Path

import bpy
import numpy as np

from . import ao_bake_core as core
from . import ao_bake_values as values
from . import lod_model, tags

RUNNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ao_bake_runner.py')
TEST_JOB = {}  # tests: keys added to every job (tile_px, test_normal_write: ao_bake_normal's doc)
# decision 117: SHAPE, the mesh's triangles as baked, moved or with other normals or UVs (copied, re-bake recommended)
GRADES = ('UP_TO_DATE', 'SURROUNDINGS', 'SHAPE', 'MESH', 'MISSING')
# decision 55: a master's curvature: up to date, baked at another width, missing, or waiting for an AO bake (no AO
# master or its mesh changed: the curvature is written in the AO master's layout)
CURV_GRADES = ('UP_TO_DATE', 'WIDTH', 'MISSING', 'NEEDS_AO', 'SHAPE', 'MESH')  # bake panel decision 62: in its own
# layout the curvature never needs an AO master: SHAPE and MESH as every layer's (NEEDS_AO only under the old rule)
# decision 56: a master's denoise against the panel's: as set, to re-run (from the raw bake kept beside it), or waiting
# for an AO bake (no master, its mesh changed, or its raw bake is gone)
DN_GRADES = ('UP_TO_DATE', 'STALE', 'NEEDS_AO')
GRADE_TEXT = {'UP_TO_DATE': 'up to date', 'SURROUNDINGS': 'surroundings changed', 'MESH': 'mesh changed',
              'SHAPE': 'shape changed',  # decision 117
              'MISSING': 'missing', 'SETTINGS': 'settings changed',
              'WHITE': 'white (the AO alone)',  # light-occlusion journal decision 49: Flatten LO White
              'FLATTEN': 'Flatten LO changed: a bake records it'}  # decision 54: set, not yet baked

# the last refresh (computed by refresh(), read by the panel and Apply)
_state = dict(items={}, by_object={}, excluded={}, sets={}, refreshed=None, folder=None)
_index_cache = {}
_run = dict(proc=None, folder=None, job=None, started=None, log=None)


# ---------------------------------------------------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------------------------------------------------

def bake_folder(blend_path=None):
    """`<blend_name>.bake` beside the .blend, or None for an unsaved file."""
    blend_path = blend_path if blend_path is not None else bpy.data.filepath
    if not blend_path:
        return None
    p = Path(blend_path)
    return str(p.with_name(p.stem + '.bake'))


index_problems = {}  # light-occlusion journal decision 50: {folder: why its index.json was not read}


def read_index(folder, use_cache=True):
    """index.json of a bake folder ({'schema', 'settings', 'masters': {stem: entry}}), cached by modification time.
    Decision 50: an unreadable index.json is read from index.json.bak (index_problems says so)."""
    empty = dict(schema=core.SCHEMA, settings={}, masters={})
    if not folder:
        return empty
    path = os.path.join(folder, 'index.json')
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        mtime = None
    cached = _index_cache.get(path)
    if use_cache and mtime is not None and cached is not None and cached[0] == mtime:
        return cached[1]
    index, problem = core.read_index_file(folder)
    if problem:
        index_problems[folder] = problem
    else:
        index_problems.pop(folder, None)
    if index is None:
        return empty
    if problem or mtime is None:  # read from the backup (or nothing there): not cached
        index.setdefault('masters', {})
        return index
    index.setdefault('masters', {})
    _index_cache[path] = (mtime, index)
    return index


def write_index(folder, index):
    """Decision 50: never over an index that cannot be read (its backup neither); the one replaced kept as .bak."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, 'index.json')
    have, problem = core.read_index_file(folder)
    if have is None:
        raise RuntimeError(f'{problem} ({folder})')
    core.write_json(path, index, backup=True)
    _index_cache.pop(path, None)
    index_problems.pop(folder, None)


def master_files(folder, stem):
    """(image, npz) of a master: its .ao.jxl, or its .ao.png when only that exists (0.55, or baked without the JPEG XL
    library; not read any more, decision 6); its third file, <stem>.ao.map (schema 2), is in core.master_paths."""
    image, _mp, npz = core.master_paths(folder, stem)
    return image, npz


def layout_settings(scene, method='AUTO', s=None):
    """Bake panel redesign hand-off 1 (decisions 30, 33 to 38): the master layout settings of the panel (Default
    Settings, Advanced) for a master laid out by `method` (AUTO Fold Unwrap, PER_FACE, OBJECT_UV); with
    core.LAYOUT_RULE off (the tests' recorded values), core.LAYOUT_LEGACY's. s: the master's resolved values
    (hand-off 3a, values.View: its mesh's own, else Default Settings'), else Default Settings'."""
    if not core.LAYOUT_RULE:
        return dict(core.LAYOUT_LEGACY, method=method)
    if method == 'OBJECT_UV':
        return dict(method=method)
    s = scene.fss_ao_bake if s is None else s
    px_cm = s.density_mode == 'PX_CM'
    # the panel's values are float32: rounded to 4 decimals (30.000001 degrees is 30)
    return dict(method=method, fold_angle=round(math.degrees(float(s.fold_angle)), 4),
                shape_cut=round(float(s.shape_cut), 4), seams=bool(s.split_seams), density_mode=s.density_mode,
                density=round(float(s.density_px_cm if px_cm else s.density_factor), 4),
                unit_scale=round(float(scene.unit_settings.scale_length), 6))


class NormalLayoutView(values.LayoutView):
    """Decision 62: a values.View read under the master layout's names from the Normal's own (normal_<name>)."""

    def __init__(self, v):
        super().__init__(v, 'normal')


def layout_view(v, prefix):
    """Decision 62 (hand-off 7): a layer's own layout settings (<prefix>_<key>) of v (a values.View or the scene's
    settings); under the rule before it (core.LAYER_LAYOUTS off) the master layout's of General (the Normal its own
    since hand-off 6)."""
    if prefix == 'normal' or core.LAYER_LAYOUTS:
        return values.LayoutView(v, prefix)
    return v


lo_recorded_layout = core.lo_recorded_layout  # decision 62


def layer_layout_changed(item, entry, folder, g):
    """Decision 62: a layer's own layout was built with other settings than its own now (hand-off 1's Layout Changed,
    per layer). The AO: layout_changed; the curvature and channels: their layout's record (P-7a: the shared layout's,
    the entry's, while they read it); LO: lo_recorded_layout; the Normal: normal_layout_changed."""
    if g == 'ao':
        return layout_changed(item, entry, folder)
    if g == 'normal':
        return normal_layout_changed(item, entry, folder)
    want = (item.get('layouts') or {}).get(g)
    if entry is None or not folder or not want or not core.LAYER_LAYOUTS:
        return False
    if g == 'lo':
        lo = entry.get('lo') or {}
        if not lo.get('layers') or not os.path.isfile(core.master_paths(folder, item['key'], 'lo')[2]):
            return False
        return core.layout_key(lo_recorded_layout(lo)) != core.layout_key(want)
    have = entry.get('curvature') if g == 'curv' else (entry.get('channels') or {}).get(g)
    if not have or not os.path.isfile(core.layout_paths(folder, item['key'], g)[1]):
        return False
    rec = core.layout_record(entry, g)
    if rec.get('layout') is None and want.get('method') == 'OBJECT_UV':
        return False
    return core.layout_key(core.recorded_layout(rec)) != core.layout_key(want)


def layers_layout_changed(item, entry, folder):
    """{layer: True} of the layers whose own layout settings changed (decision 62)."""
    return {g: True for g in core.LAYOUT_GROUPS if layer_layout_changed(item, entry, folder, g)}


def normal_layout_changed(item, entry, folder):
    """Decision 62: the Normal master's layout was built with other settings than its own now (hand-off 1's Layout
    Changed for the Normal's layout)."""
    n = (entry or {}).get('normal')
    if not n or not folder or not item.get('nm_layout'):
        return False
    if not os.path.isfile(core.master_paths(folder, item['key'], 'normal')[2]):
        return False
    return core.layout_key(core.recorded_layout(n)) != core.layout_key(item['nm_layout'])


def layout_changed(item, entry, folder):
    """Hand-off 1, step 6 (decision 36): the master's layout was built with other settings than the panel's now (its
    recorded ones, core.layout_key). Not stale: the master stays as it is and Apply uses it; its next bake lays it out
    anew. A master recorded before the settings were (core.LAYOUT_LEGACY) on an Object UV item: told by its
    surroundings key (decision 107), not here."""
    if entry is None or not folder or not item.get('layout'):
        return False
    if not os.path.isfile(core.master_paths(folder, item['key'])[2]):  # no layout (.ao.npz)
        return False
    if entry.get('layout') is None and item['layout'].get('method') == 'OBJECT_UV':
        return False
    return core.layout_key(core.recorded_layout(entry)) != core.layout_key(item['layout'])


def has_files(folder, stem):
    """The master's files are there and the C++ code reads them: the image (.ao.jxl), the .npz and the .ao.map. A
    master it does not read (an .ao.png, schema 1 with its per-pixel data in the .npz; apply-native-copy decision 6,
    core.master_unreadable) counts as missing: Refresh grades it to be baked again."""
    image, mp, npz = core.master_paths(folder, stem)
    if not (os.path.isfile(image) and os.path.isfile(npz) and os.path.isfile(mp)):
        return False
    return core.master_unreadable(folder, stem) is None


# ---------------------------------------------------------------------------------------------------------------------
# Rules (P35)
# ---------------------------------------------------------------------------------------------------------------------

# Decision 112: the bake reads the tags alone. True: the rule before it, by material class (decal, glass, windshield,
# invisible and occluder materials neither baked nor occluding), for the tests whose references were recorded with it
MATERIAL_RULE = False


def is_skip_material(material):
    from .uv_autoseam import _is_skip_material
    return _is_skip_material(material)


def material_skip_slots(obj):
    """The slots of the material rule before decision 112 (its skip materials), whatever rule is in force."""
    return [i for i, slot in enumerate(obj.material_slots) if is_skip_material(slot.material)]


def skip_slots(obj):
    """The slots whose faces are neither baked nor occluding: none since decision 112."""
    return material_skip_slots(obj) if MATERIAL_RULE else []


def all_skip(obj):
    """An object of skip materials only, under the material rule (MATERIAL_RULE); never since decision 112."""
    slots = obj.material_slots
    return MATERIAL_RULE and bool(len(slots)) and all(is_skip_material(slot.material) for slot in slots)


# decision 110: the skip classes that never carry a material channel (no texture of their own)
NO_CHANNEL_CLASSES = ('INVIS', 'OCCLUDER')
NO_CHANNEL_TYPES = ('msfs_invisible', 'msfs_environment_occluder')


def is_channel_material(material):
    """Decision 110: a skip material whose faces take the material channels (albedo, roughness, metal, emissive):
    glass, windshield and decals; not invisible or occluder materials."""
    if material is None or not is_skip_material(material):
        return False
    import re
    base = re.sub(r'\.\d+$', '', material.name.upper())
    if any(base == c or base.endswith('_' + c) for c in NO_CHANNEL_CLASSES):
        return False
    mtype = getattr(material, 'msfs_material_type', None)
    if (mtype is None or mtype == 'NONE') and 'msfs_material_type' in material:
        mtype = material['msfs_material_type']
    return mtype not in NO_CHANNEL_TYPES


def channels_only(obj, why):
    """Decision 110: a master of the material channels alone (no AO, no curvature) for an object with this exclusion
    (bake_exclusion): decision 112, the Skip-AO-Bake tag alone; under the material rule, an object of skip materials
    only, with at least one that takes the material channels."""
    if MATERIAL_RULE:
        return why == SKIP_ONLY and any(is_channel_material(slot.material) for slot in obj.material_slots)
    return why == SKIP_AO


def in_lod0(obj):
    """In LOD0: no Visible-from mark above LOD0 on the object or a parent (Object LOD's marks)."""
    while obj is not None:
        if lod_model.mark(obj, lod_model.SHOW_KEY) > 0:
            return False
        obj = obj.parent
    return True


def _has_animation(idb):
    """Light-occlusion journal decision 17 (core.has_animation, shared with the second Blender since Session 63)."""
    return core.has_animation(idb)


def deformers(obj):
    """Light-occlusion journal decision 68 (core.deformers, shared with the second Blender since Session 63)."""
    return core.deformers(obj)


def is_mover(obj, scene):
    """Animated: an action, NLA strip or driver on the object or a parent (light-occlusion journal decision 63: the
    Animated tag mark is removed); decision 68: or its mesh bent by an animated armature or animated shape keys."""
    o = obj
    while o is not None:
        if _has_animation(o):
            return True
        o = o.parent
    return bool(deformers(obj))


def _anim_range(idb):
    """(start, end) frames of the action and the unmuted NLA strips of one ID, or None."""
    ad = getattr(idb, 'animation_data', None)
    if ad is None:
        return None
    lo, hi = float('inf'), float('-inf')
    act = ad.action
    if act is not None and not getattr(act, 'is_empty', False):
        r = act.frame_range
        lo, hi = min(lo, float(r[0])), max(hi, float(r[1]))
    for track in ad.nla_tracks:
        if track.mute:
            continue
        for strip in track.strips:
            if not strip.mute:
                lo, hi = min(lo, float(strip.frame_start)), max(hi, float(strip.frame_end))
    return (lo, hi) if lo <= hi else None


def mover_range(obj):
    """Decision 34: the frame range of a mover's own animation, from the actions and NLA strips of the object and its
    animated parents; None when there is none (a driver only). Light-occlusion journal decision 68: with the range of
    what bends its mesh (its armatures' and their parents', its shape keys')."""
    lo, hi = float('inf'), float('-inf')
    chain = []
    o = obj
    while o is not None:
        chain.append(o)
        o = o.parent
    for d in deformers(obj):
        a = d
        while a is not None:
            chain.append(a)
            a = getattr(a, 'parent', None)  # shape keys have no parent
    for o in chain:
        r = _anim_range(o)
        if r is not None:
            lo, hi = min(lo, r[0]), max(hi, r[1])
    return (lo, hi) if lo <= hi else None


def _fcurves_of(act, slot):
    """The F-curves of an action for a slot (its channel bag in a layered action)."""
    if act is None:
        return []
    try:
        from bpy_extras import anim_utils
        bag = anim_utils.action_get_channelbag_for_slot(act, slot)
        return list(bag.fcurves) if bag is not None else []
    except (ImportError, AttributeError):
        return list(getattr(act, 'fcurves', ()))


def _fcurves(ad):
    """The F-curves of an animation data's action."""
    return _fcurves_of(getattr(ad, 'action', None), getattr(ad, 'action_slot', None))


def _channels(obj, frame):
    """[(F-curve, the frame to evaluate it at)] of the object's own animation at a scene frame: its action, or its one
    unmuted NLA strip (time mapped: start, scale, repeat; held outside the strip); [] without animation; None when it
    cannot be read this way (an action and strips together, several strips)."""
    ad = obj.animation_data
    if ad is None:
        return []
    strips = [s for t in ad.nla_tracks if not t.mute for s in t.strips if not s.mute]
    if not strips:
        return [(fc, frame) for fc in _fcurves(ad)]
    if ad.action is not None or len(strips) != 1:
        return None
    s = strips[0]
    a0, a1 = float(s.action_frame_start), float(s.action_frame_end)
    if frame <= s.frame_start:
        af = a0
    elif frame >= s.frame_end:
        af = a1
    else:
        local = (frame - s.frame_start) / (s.scale or 1.0)
        af = a0 + (local % (a1 - a0) if s.repeat > 1 and a1 > a0 else local)
    return [(fc, af) for fc in _fcurves_of(s.action, getattr(s, 'action_slot', None))]


def _basis_at(obj, frame, channels=None):
    """The object's own transform (matrix_basis) at a frame, from its animation's F-curves over its current values."""
    from mathutils import Euler, Matrix, Quaternion, Vector
    loc, scale = Vector(obj.location), Vector(obj.scale)
    mode = obj.rotation_mode
    eul = Euler(obj.rotation_euler, mode if mode not in ('QUATERNION', 'AXIS_ANGLE') else 'XYZ')
    quat, aa = Quaternion(obj.rotation_quaternion), list(obj.rotation_axis_angle)
    if channels is None:
        channels = _channels(obj, frame) or []
    for fc, f in channels:
        p, i, v = fc.data_path, fc.array_index, fc.evaluate(f)
        if p == 'location':
            loc[i] = v
        elif p == 'scale':
            scale[i] = v
        elif p == 'rotation_euler':
            eul[i] = v
        elif p == 'rotation_quaternion':
            quat[i] = v
        elif p == 'rotation_axis_angle':
            aa[i] = v
    if mode == 'QUATERNION':
        rot = quat.normalized()
    elif mode == 'AXIS_ANGLE':
        rot = Quaternion(Vector(aa[1:]), aa[0])
    else:
        rot = eul.to_quaternion()
    return Matrix.LocRotScale(loc, rot, scale)


def ends_coincide(obj, lo, hi, tol=1e-5):
    """P59 (decision 41): the mover is in the same pose at both ends of its range (a full turn): the transforms of the
    object and of every animated parent equal at lo and hi. Read from an action or one NLA strip per object; anything
    else (both, several strips) is taken as not coinciding."""
    o, seen = obj, False
    while o is not None:
        c_lo, c_hi = _channels(o, lo), _channels(o, hi)
        if c_lo is None or c_hi is None:
            return False
        if c_lo:
            a, b = _basis_at(o, lo, c_lo), _basis_at(o, hi, c_hi)
            if max(abs(a[r][c] - b[r][c]) for r in range(4) for c in range(4)) > tol:
                return False
            seen = True
        o = o.parent
    return seen


def obj_moves(obj, scene):
    """The object itself moves (or with its parent, or bent by an animation): as the last Refresh found, its copy's for
    a shared mesh; before one, by its animation (is_mover)."""
    item = _state['items'].get(_state['by_object'].get(obj.name))
    if item is not None:
        src = next((c for c in item.get('copies') or () if c['object'] == obj.name), None)
        if src is not None or not item.get('copies'):  # One Instance: a copy not baked itself is not in the item
            return bool((src or item).get('mover'))
    return is_mover(obj, scene)


def default_frames(obj, scene, mover=None):
    """Bake panel decision 79: Default Settings' Frames of the object, one pair for the AO and the LO: Static for an
    object that stands still (whatever moves near it), Moving for one that moves. mover: known by the caller."""
    s = scene.fss_ao_bake
    return int(s.poses if (obj_moves(obj, scene) if mover is None else mover) else s.poses_static)


def pose_count(obj, scene, mover=None):
    """Decision 34: the object's AO pose count (its override, else Default Settings', decision 79)."""
    n = int(getattr(getattr(obj, 'fss_ao_bake', None), 'poses', 0) or 0)
    return n if n > 0 else default_frames(obj, scene, mover)


def lo_pose_count(obj, scene, mover=None):
    """Light-occlusion journal decision 47: the object's LO pose count (its override, else Default Settings', bake
    panel decision 79)."""
    n = int(getattr(getattr(obj, 'fss_ao_bake', None), 'lo_poses', 0) or 0)
    return n if n > 0 else default_frames(obj, scene, mover)


def lo_pose_count_shared(obj, scene):
    """Light-occlusion journal decision 74: the LO pose count the object is baked in: for a copy of a shared mesh the
    highest count among its copies (the settings stay each copy's own), else its own."""
    me = getattr(obj, 'data', None)
    n = lo_pose_count(obj, scene)
    if isinstance(me, bpy.types.Mesh) and me.users > 1:
        for o in bpy.data.objects:
            if o.data is me and o is not obj:
                n = max(n, lo_pose_count(o, scene))
    return n


def lo_pose_key(item):
    """Light-occlusion journal decision 47: the LO pose frames an item's master is baked with (per copy for a shared
    mesh's), as its LO entry stores them; None when every source is baked in one pose. Decision 68: an object that
    stands still has them too (what moves around it is placed at each pose's frame)."""
    srcs = item.get('copies') or [item]
    key = [list(c['lo_poses']) if c.get('lo_poses') else None for c in srcs]
    return key if any(k is not None for k in key) else None


def lo_flatten(obj, scene, item=None):
    """Light-occlusion journal decisions 24 and 49: how the object's LO is used: 'WHITE' (LO 1, so the AO alone in
    the Occlusion; no LO or GI bake), 'MEAN' (its master's mean on every texel) or None (as baked). Its Flatten LO
    override. Decision 73: Off by default, Auto (White for a mover) removed; a moving object's LO Poses keep the most
    lit pose."""
    mode = getattr(getattr(obj, 'fss_ao_bake', None), 'lo_flatten', 'DEFAULT') or 'DEFAULT'
    if mode == 'DEFAULT':  # bake-panel redesign hand-off 3a: Default Settings' Flatten LO (Off unless changed)
        mode = getattr(bpy.context.scene.fss_ao_bake if scene is None else scene.fss_ao_bake, 'lo_flatten', 'OFF')
    return {'WHITE': 'WHITE', 'ON': 'MEAN'}.get(mode)


def lo_white(item, scene=None):
    """Decision 49: the item's LO is used as White. Decision 54: as the last bake recorded it (item['lo_flat'], set by
    lo_grades), not as Flatten LO is set now."""
    return item.get('lo_flat') == 'WHITE'


def lo_recorded(entry):
    """Light-occlusion journal decision 54: the Flatten LO a bake recorded for the master ('WHITE', 'MEAN' or None, as
    baked); None for a master baked before it."""
    return ((entry or {}).get('lo') or {}).get('flatten')


def pose_combine(obj, scene):
    """Decision 116: how the object's poses are combined, 'LIGHTEST' (Most Lit), 'AVERAGE' or (bake panel decision
    18) 'DARKEST': its override, else the scene's Frame Blending."""
    mode = getattr(getattr(obj, 'fss_ao_bake', None), 'pose_combine', 'DEFAULT') or 'DEFAULT'
    return scene.fss_ao_bake.pose_combine if mode == 'DEFAULT' else mode


def pose_frames(obj, scene, n=None):
    """Decision 34: (frames, note) of a mover's poses: n frames spread evenly over its animation range, both ends
    included; when both ends are the same pose (a full turn, decision 41), n frames spread over the range without its
    end, so no pose counts twice; (None, note) for the current frame only (n = 1, or no range)."""
    n = pose_count(obj, scene) if n is None else int(n)
    if n <= 1:
        return None, ''
    r = mover_range(obj)
    if r is None:
        return None, 'no animation range (a driver only): baked in the current frame'
    lo, hi = r
    if hi <= lo:
        return None, f'its animation range is one frame ({lo:g}): baked in the current frame'
    if ends_coincide(obj, lo, hi):
        return [round(lo + (hi - lo) * k / n, 4) for k in range(n)], ''
    return [round(lo + (hi - lo) * k / (n - 1), 4) for k in range(n)], ''


def motion_frames(obj, scene, involved, sampled, n=None):
    """Decision 59: (frames, note, range) of the poses of an object with something moving against it: n poses (its
    count) spread evenly over the animation of the objects that move (involved: the object itself when it moves, and
    its occluders that move against it), both ends included; when every one of them is in the same pose at both ends
    (decision 41), spread without the end. A mover whose range cannot be read (a constraint, a driver) counts with
    the sampled frames' range. (None, note, range) for the current frame (n = 1, or no range)."""
    n = pose_count(obj, scene) if n is None else int(n)
    lo, hi = float('inf'), float('-inf')
    for o in involved:
        r = mover_range(o) or ((sampled[0], sampled[-1]) if sampled else None)
        if r is not None:
            lo, hi = min(lo, r[0]), max(hi, r[1])
    rng = (lo, hi) if lo <= hi else None
    if n <= 1:
        return None, '', rng
    if rng is None:
        return None, 'no animation range: baked in the current frame', rng
    if hi <= lo:
        return None, f'its animation range is one frame ({lo:g}): baked in the current frame', rng
    if all(ends_coincide(o, lo, hi) for o in involved):
        return [round(lo + (hi - lo) * k / n, 4) for k in range(n)], '', rng
    return [round(lo + (hi - lo) * k / (n - 1), 4) for k in range(n)], '', rng


def occluder_mode(obj, scene):
    """Decision 35: 'SCENE' (the scene rule, decision 15), 'SELF' (the object alone) or 'CUSTOM' (its own list): the
    object's override, else the scene's default."""
    mode = getattr(getattr(obj, 'fss_ao_bake', None), 'occluders', 'DEFAULT') or 'DEFAULT'
    return scene.fss_ao_bake.occluders if mode == 'DEFAULT' else mode


SHARED_COMBINES = ('AVERAGE', 'LIGHTEST', 'DARKEST', 'ONE')


def shared_combine(mesh, scene):
    """Decision 47: how a shared mesh's copies are combined into its one master: the mesh's override, else the
    scene's default ('AVERAGE', 'LIGHTEST' (most lit) or 'DARKEST')."""
    mode = getattr(getattr(mesh, 'fss_ao_shared', None), 'combine', 'DEFAULT') or 'DEFAULT'
    return scene.fss_ao_bake.shared_combine if mode == 'DEFAULT' else mode


def shared_instance(mesh, copies, entry=None, chosen=None):
    """Decision 77: the copy One Instance grades against and bakes, and where it came from, first that applies:
    ('bake') `chosen`, the bake's choice from the selection, when it is one of `copies`; ('entry') the master's index
    entry's `instance` when that object is still one of them; ('pointer') an entry without `instance` (a master baked
    before decision 77): the mesh's old picked copy (decision 48) when it is one of them; ('first') the first copy by
    name. Returns (object, source)."""
    by_name = {o.name: o for o in copies}
    if chosen in by_name:
        return by_name[chosen], 'bake'
    if entry is not None:
        if 'instance' in entry:
            if entry['instance'] in by_name:
                return by_name[entry['instance']], 'entry'
        else:
            picked = getattr(getattr(mesh, 'fss_ao_shared', None), 'instance', None)
            if picked is not None and picked.name in by_name:
                return picked, 'pointer'
    return by_name[min(by_name)], 'first'


def shown_names(view_layer):
    """Decision 102: the names of the objects the view layer shows, whatever a 3D view shows (its local view, local
    collections and object type filters): the object in a collection that is not excluded, nor hidden in viewports
    (the monitor) or in the view layer (the eye) itself or by a parent collection. As Blender's visible_get without a 3D
    view (the file opening's Refresh); with the object's own hide_viewport and hide_get, see shown()."""
    names = set()

    def walk(lc, hidden):  # as Blender's sync: the hiding inherited, the exclusion not (a child may be included)
        hidden = hidden or lc.collection.hide_viewport or lc.hide_viewport
        if not hidden and not lc.exclude:
            names.update(o.name for o in lc.collection.objects)
        for c in lc.children:
            walk(c, hidden)
    if view_layer.layer_collection is not None:  # None in a view layer never synced, which has no objects either
        walk(view_layer.layer_collection, False)
    return names


def shown(obj, view_layer, names=None):
    """Decision 102: is the object visible in the view layer, ignoring any 3D view's local view (shown_names)."""
    if names is None:
        names = shown_names(view_layer)
    return obj.name in names and not obj.hide_viewport and not obj.hide_get(view_layer=view_layer)


def bakeable_copy(obj, view_layer, scene, names=None):
    """Whether this object is one of the copies Refresh bakes: a visible LOD0 mesh with faces and no exclusion
    (visible: decision 102, a 3D view's local view does not count)."""
    return (obj.type == 'MESH' and obj.data is not None and len(obj.data.polygons) > 0
            and shown(obj, view_layer, names) and not obj.hide_render and in_lod0(obj)
            and not bake_exclusion(obj, scene))


def instance_choice(selected, active=None, picked=''):
    """Decision 77: the copy a bake of the selection bakes for a One Instance mesh, from the names of its selected
    copies: the drop-down's copy when it is one of them, else the active object when it is, else the first by name;
    None without a selected copy."""
    if not selected:
        return None
    if picked and picked in selected:
        return picked
    if active and active in selected:
        return active
    return min(selected)


def custom_refs(obj, attr='custom'):
    """Decisions 60 and 63: the object's Custom list by object name: (ignore, with its children); an object listed
    twice is ignored when one of its items ignores it. attr 'lo_custom': its Light Occluders (light-occlusion journal
    decision 35)."""
    refs = {}
    for ref in getattr(getattr(obj, 'fss_ao_bake', None), attr, ()):
        o = ref.object
        if o is None:
            continue
        ignore, children = refs.get(o.name, (False, False))
        refs[o.name] = (ignore or bool(getattr(ref, 'ignore', False)),
                        children or bool(getattr(ref, 'children', False)))
    return refs


def custom_state(refs, o):
    """Decision 63: what the Custom list says about object `o`: 'ADD', 'IGNORE' or None. An item on the object
    itself decides; else the nearest parent whose item has With its children on."""
    entry = refs.get(o.name)
    if entry is not None:
        return 'IGNORE' if entry[0] else 'ADD'
    p = o.parent
    while p is not None:
        entry = refs.get(p.name)
        if entry is not None and entry[1]:
            return 'IGNORE' if entry[0] else 'ADD'
        p = p.parent
    return None


def custom_state_chain(refs, chain):
    """custom_state by names: `chain` is the object's name and its parents' names, nearest first (Session 53: the
    panel's tree draws without looking objects up by name, which scans every object)."""
    entry = refs.get(chain[0])
    if entry is not None:
        return 'IGNORE' if entry[0] else 'ADD'
    for name in chain[1:]:
        entry = refs.get(name)
        if entry is not None and entry[1]:
            return 'IGNORE' if entry[0] else 'ADD'
    return None


def names_of(objects):
    """{name: object} of a bpy collection, the first of a name kept as its get() finds it; get() and `in` scan the whole
    collection on each call."""
    out = {}
    for o in objects:
        out.setdefault(o.name, o)
    return out


def _below(obj, kids):
    """Every object below obj at any depth, from tags.children_map() (as obj.children_recursive, which takes the map
    again on each call)."""
    out, stack = [], list(kids.get(obj, ()))
    while stack:
        o = stack.pop()
        out.append(o)
        stack.extend(kids.get(o, ()))
    return out


def custom_occluders(obj, view_layer, scene_names=(), attr='custom', scene_on=None, by_name=None, kids=None):
    """Decisions 35, 60 and 63: the occluders of a Custom object, by name, sorted: `scene_names` (the scene rule's
    occluders, given when Scene as occluder is on) minus the objects the list ignores, plus the objects it adds that
    can occlude (meshes with faces in the view layer, not the object itself). An item with With its children on
    covers the object's children at every depth; an item nearer to an object wins. attr 'lo_custom' with scene_on
    True: the Light Occluders over the LO scene's blockers (light-occlusion journal decision 35). by_name:
    names_of(view_layer.objects), taken here when not given and the names are many; kids: tags.children_map(), when
    the caller has it."""
    settings = getattr(obj, 'fss_ao_bake', None)
    if settings is None:
        return []
    refs = custom_refs(obj, attr)
    if scene_on is None:
        scene_on = getattr(settings, 'custom_scene', False)
    names = set(scene_names) if scene_on else set()
    if by_name is None:
        by_name = names_of(view_layer.objects) if len(names) + len(refs) > 32 else view_layer.objects
    candidates = {n: by_name.get(n) for n in refs}
    for ref in getattr(settings, attr, ()):
        if ref.object is not None and getattr(ref, 'children', False):
            below = ref.object.children_recursive if kids is None else _below(ref.object, kids)
            candidates.update((c.name, c) for c in below)
    occ = set()
    for n in names | set(candidates):
        o = candidates.get(n) or by_name.get(n)
        if o is None or o == obj:
            continue
        state = custom_state(refs, o)
        if state == 'IGNORE':
            continue
        if n in names:
            occ.add(n)
        elif (state == 'ADD' and o.type == 'MESH' and o.data is not None and len(o.data.polygons)
                and n in by_name):
            occ.add(n)
    return sorted(occ)


def _visible_meshes(view_layer):
    """The visible LOD0 meshes, the bake's targets and occluders; decision 102: whatever a 3D view's local view shows,
    so a bake started there takes the same objects as the file opening's Refresh."""
    names = shown_names(view_layer)
    return [o for o in view_layer.objects if o.type == 'MESH' and o.data is not None and len(o.data.polygons)
            and shown(o, view_layer, names) and not o.hide_render and in_lod0(o)]


def bake_exclusion(obj, scene):
    """Why a visible LOD0 mesh gets no master, or ''. Light-occlusion journal: a Light Portal is never baked (decision
    16), nor is a decal (decision 10: no master of any layer)."""
    if tags.is_light_portal(obj, scene):
        return LIGHT_PORTAL
    if tags.is_decal(obj, scene):
        return DECAL
    skip_ao = False
    if not tags.is_ao_baked(obj, scene):
        if MATERIAL_RULE or tags.needs_no_texture(obj, scene):
            return 'Skip-AO-Bake or No Texture tag'
        skip_ao = True  # decision 112: the material channels alone, if nothing below excludes it
    if tags.is_marked_invisible(obj, scene):
        return 'Invisible tag'
    # light-occlusion journal decision 59: No Export is about the export only; a bake treats the object as any other
    if obj.data.uv_layers.active is None:
        return 'no UV map'
    if skip_ao:
        return SKIP_AO
    if all_skip(obj):
        return SKIP_ONLY
    return ''


SKIP_ONLY = 'skip materials only'  # the material rule (before decision 112)
LIGHT_PORTAL = 'Light Portal tag'  # light-occlusion journal decision 16
DECAL = 'Decal tag'  # light-occlusion journal decision 10
SKIP_AO = 'Skip-AO-Bake tag'  # decision 112: a master of the material channels alone (decision 110)


def is_occluder(obj, scene):
    """Can shade others (decision 15); a mover too (decision 59: refresh() leaves out the movers it cannot sample).
    Light-occlusion journal: never a Light Portal (decision 16) or a decal (decision 10); a No Export object shades as
    any other (light-occlusion journal decision 59)."""
    return (tags.is_ao_occluder(obj, scene) and not tags.is_marked_invisible(obj, scene)
            and not all_skip(obj) and not tags.is_light_portal(obj, scene) and not tags.is_decal(obj, scene))


MOTION_TOL = 1e-4  # decision 59: placements this close (m, and rotation-scale matrix units) are the same
MOTION_SAMPLES = 64  # frames sampled at most


def _key_times(idb):
    """The frames of an ID's own animation: its range's ends, its action's keyframes, its strips' ends."""
    ad = getattr(idb, 'animation_data', None)
    if ad is None:
        return []
    out = []
    r = _anim_range(idb)
    if r is not None:
        out += [r[0], r[1]]
    for fc in _fcurves(ad):
        n = len(fc.keyframe_points)
        if n:
            co = np.empty(2 * n, np.float64)
            fc.keyframe_points.foreach_get('co', co)
            out += co[0::2].tolist()
    for track in ad.nla_tracks:
        for strip in track.strips:
            out += [float(strip.frame_start), float(strip.frame_end)]
    return out


def sample_frames(view_layer):
    """Decision 59: the frames Refresh steps through: every key and range end of the view layer's animated objects
    and the middles between them, at most MOTION_SAMPLES (spread evenly, both ends kept)."""
    t = set()
    for o in view_layer.objects:
        t.update(round(float(x), 4) for x in _key_times(o))
    t = sorted(t)
    if len(t) < 2:
        return t
    mids = [round(0.5 * (a + b), 4) for a, b in zip(t, t[1:])]
    t = sorted(set(t) | set(mids))
    if len(t) > MOTION_SAMPLES:
        idx = np.unique(np.rint(np.linspace(0, len(t) - 1, MOTION_SAMPLES)).astype(int))
        t = [t[i] for i in idx]
    return t


def motion(scene, view_layer, objs):
    """Decision 59: every object's world placement at the current frame and at each sampled frame (the scene set to
    each, then back to the current frame). Returns dict(frames, index {name: row}, M (n, 1 + frames, 4, 4), moving
    (n,) bool: its placement changes)."""
    import math
    frames = sample_frames(view_layer)
    objs = list(objs)
    index = {o.name: i for i, o in enumerate(objs)}

    def grab():
        return np.array([np.array(o.matrix_world, dtype=np.float64) for o in objs]).reshape(len(objs), 4, 4)
    mats = [grab()]
    if frames and objs:
        f0, s0 = scene.frame_current, scene.frame_subframe
        try:
            for f in frames:
                fi = int(math.floor(f))
                scene.frame_set(fi, subframe=float(f - fi))
                mats.append(grab())
        finally:
            scene.frame_set(f0, subframe=s0)
    M = np.stack(mats, axis=1)
    moving = (np.abs(M - M[:, :1]).max(axis=(1, 2, 3)) > MOTION_TOL) if len(objs) else np.zeros(0, bool)
    return dict(frames=frames, index=index, M=M, moving=moving)


def texture_size(material):
    from .uv_marks import texture_size as size_of
    return size_of(material)


# an object's axes further from square than this (a shear from a parent's scale): its world box only (decision 64)
ORTHO_TOL = 1e-4


def _texture_density(ev, uv, sizes, skip):
    """Decision 38: the area-weighted median texel density (px per world unit) of a master's faces in their texture
    sets' UVs at the textures' sizes, as the runner measures it for x Texture; 0.0 without UVs or area."""
    if uv not in ev['uv']:
        return 0.0
    sel = np.array([(m not in skip) and (str(int(m)) in sizes) for m in ev['mat'].tolist()], dtype=bool)
    if not sel.any():
        return 0.0
    pos, _ = core.to_world(ev)
    size = np.array([float(sizes[str(int(m))]) for m in ev['mat'][sel]])
    return float(core.master_density(pos, ev['tris'][sel], ev['uv'][uv][sel] * size[:, None, None], 1.0))


def denoise_opts(scene, s=None):
    """Decision 56: the denoise options as core.denoise_master takes them, or None when Denoise is off. What a
    master's denoise is compared with (the curvature width too when the curvature guides it). s: a master's resolved
    values (hand-off 3a), else Default Settings'."""
    import math
    s = scene.fss_ao_bake if s is None else s
    if not s.denoise:
        return None
    if s.dn_method == 'OIDN':  # Open Image Denoise: only the strength (the device does not change the result's kind)
        return dict(method='OIDN', strength=round(float(s.dn_strength), 4))
    o = dict(method='FILTER', radius=round(float(s.dn_radius), 6), strength=round(float(s.dn_strength), 4),
             max_levels=int(s.dn_levels), detail=round(float(s.dn_detail), 4),
             normal_deg=round(math.degrees(float(s.dn_normal)), 3), curv_mode=s.dn_curv_mode, noise=s.dn_noise)
    if s.dn_curv_mode != 'OFF':
        o.update(curv_threshold=round(float(s.dn_curv_threshold), 4), curv_width=round(float(s.curv_width), 6))
    if s.dn_noise == 'SAMPLES':
        o['samples'] = int(s.samples)
    return o


def settings_dict(scene, s=None):
    """The job's settings (the runner's SET). s: a master's resolved values (hand-off 3a), else Default Settings'."""
    v = scene.fss_ao_bake if s is None else s
    s = scene.fss_ao_bake
    return dict(ao_distance=round(float(v.distance), 6), samples=int(v.samples), device=s.device,
                threads=core.native_copy().threads_of(s.threads),  # decision 5 of apply-native-copy: 0 is Auto
                sample_split=v.sample_quality == 'SPLIT', curvature=bool(s.curvature),
                curv_width=round(float(v.curv_width), 6), denoise=denoise_opts(scene, v),
                baker=s.baker, optix_samples=int(v.optix_samples),  # OptiX baker decisions 22, 24
                channel_samples=int(v.channel_samples), vertex_color=vertex_color_sources(v),
                vc_attribute=v.vc_attribute,  # decision 91
                custom_value=custom_value_sources(v),  # decision 99
                lo=lo_settings(scene, v),  # light-occlusion journal decision 16
                **to_master_settings(s))  # bake-panel redesign hand-off 3b


def to_master_settings(s):
    """Bake-panel redesign hand-off 3b: a To Master job (to_master: each layer from its source) and its Blend with
    Master (to_blend: dict(mode, weight), decision 19; None: Replace). Nothing for any other job, so its settings are
    as before."""
    if not getattr(s, 'to_master', False):
        return {}
    blend = dict(mode=s.blend_mode, weight=round(float(s.blend_weight), 6)) if s.to_blend else None
    return dict(to_master=True, to_blend=blend)


# bake-panel redesign hand-off 3a: the settings a job item carries, its own (per object, per mesh); the job's
# baker, device, threads and the ticks (curvature) stay the job's; hand-off 3b: the sources of To Master
ITEM_SETTINGS = ('ao_distance', 'samples', 'sample_split', 'curv_width', 'denoise', 'optix_samples',
                 'channel_samples', 'vertex_color', 'vc_attribute', 'custom_value', 'lo')


def item_settings(scene, obj=None, mesh=None, source=None):
    """Hand-off 3a, step 2: a job item's own settings, from its object's and mesh's resolved values (Default:
    Default Settings'); source: the object the material channels come from (a shared mesh's bake copy), whose
    sources and colour attribute it carries. Hand-off 3b: a To Master job's items also carry their sources
    (source_specs) and the vertex colour components (vc_comp)."""
    v = values.view(scene, obj, mesh)
    d = settings_dict(scene, v)
    if source is not None and source is not obj:
        vs = values.view(scene, source, mesh)
        d.update(vertex_color=vertex_color_sources(vs), vc_attribute=vs.vc_attribute,
                 custom_value=custom_value_sources(vs))
    out = {k: d[k] for k in ITEM_SETTINGS}
    if getattr(scene.fss_ao_bake, 'to_master', False):
        out['sources'] = source_specs(scene, obj, source)
        vs = values.view(scene, source if source is not None else obj, mesh)
        out['vc_comp'] = {g: COMPONENTS.index(getattr(v if g == 'ao' else vs, f'{g}_comp'))
                          for g in ('ao', 'rough', 'metal')}
    return out


# ---------------------------------------------------------------------------------------------------------------------
# Hand-off 3b: To Master's sources (decisions 10, 24, 27)
# ---------------------------------------------------------------------------------------------------------------------

COMPONENTS = ('R', 'G', 'B', 'A')
SOURCE_LAYERS = ('ao', 'curv', 'lo', 'gi', 'albedo', 'rough', 'metal', 'emis', 'normal')
SLOT_PROPS = {'albedo': 'msfs_base_color_texture', 'emis': 'msfs_emissive_texture', 'normal': 'msfs_normal_texture',
              'ao': 'msfs_occlusion_metallic_roughness_texture', 'rough': 'msfs_occlusion_metallic_roughness_texture',
              'metal': 'msfs_occlusion_metallic_roughness_texture'}  # ao_bake_apply's P_BASE, P_EMIS, P_ORM
SLOT_WORDS = {'albedo': 'Base Color', 'emis': 'Emissive', 'ao': 'ORM', 'rough': 'ORM', 'metal': 'ORM',
              'normal': 'Normal'}


def layer_source(scene, obj, g):
    """An object's To Master source of a layer (its resolved value: Default, Default Settings'): TEXTURE_SLOT,
    TEXTURE_FILE, VERTEX_COLOR, CUSTOM or MATERIAL."""
    return str(values.resolve(scene, f'{g}_source', obj))


def packed_data(image):
    """The packed file (bpy.types.PackedFile) of a texture kept inside the .blend, else None. Bake panel decision 63: a
    texture slot's texture is the one Blender shows, the packed one when it is packed (whatever file lies at its path)
    or its file; a tiled image is not read either way."""
    if not isinstance(image, bpy.types.Image) or image.source != 'FILE':
        return None
    pf = image.packed_file
    return pf if pf is not None and pf.size > 0 else None


def image_file(image):
    """The absolute path of an image's file ('' without one); a packed image's without a path: its name."""
    if not isinstance(image, bpy.types.Image) or image.source not in ('FILE', 'TILED'):
        return ''
    path = image.filepath_raw or image.filepath
    if not path:
        return image.name if packed_data(image) is not None else ''
    return os.path.normpath(bpy.path.abspath(path, library=image.library))


def slot_images(obj, g):
    """{material slot index: its material's texture of the layer's slot, or None}."""
    prop = SLOT_PROPS[g]
    return {i: getattr(sl.material, prop, None) if sl.material is not None else None
            for i, sl in enumerate(getattr(obj, 'material_slots', ()))}


def slot_files(obj, g):
    """{material slot index: the file of its texture of the layer's slot} (decision 27: Albedo Base Color, AO,
    Roughness and Metal the ORM texture, Emissive Emissive); a slot without one: ''. A packed texture's: the path it
    has, whether or not a file is there (slot_packed)."""
    return {i: image_file(image) for i, image in slot_images(obj, g).items()}


def slot_packed(obj, g):
    """{material slot index: [image name, its library's path or '']} of the slots whose texture is packed in the
    .blend: the bake reads it from the snapshot (ao_bake_source.read_packed)."""
    return {i: [image.name, image.library.filepath if image.library is not None else '']
            for i, image in slot_images(obj, g).items() if packed_data(image) is not None}


def texture_file(obj, g):
    """The object's Texture File of a layer (absolute) and its UV map ('': the texture set's)."""
    o = getattr(obj, 'fss_ao_bake', None)
    path = (getattr(o, f'tex_file_{g}', '') or '').strip()
    return (os.path.normpath(bpy.path.abspath(path)) if path else ''), (getattr(o, f'tex_uv_{g}', '') or '').strip()


def source_problem(scene, obj, g, kind=None):
    """Why an object does not have its To Master source of a layer ('' when it has): no texture in a slot of its,
    no file, a file that is not there, no colour attribute to read."""
    kind = kind or layer_source(scene, obj, g)
    if kind == 'TEXTURE_SLOT':
        if g not in SLOT_PROPS:
            return f'no texture slot for {g}'
        files = slot_files(obj, g)
        used = {i for i, sl in enumerate(obj.material_slots) if sl.material is not None}
        miss = [obj.material_slots[i].material.name for i in sorted(used) if not files.get(i)]
        if miss:
            return f"no {SLOT_WORDS[g]} texture in {', '.join(miss[:3])}"
        packed = slot_packed(obj, g)
        gone = [p for p in {files[i] for i in used if i not in packed} if not os.path.isfile(p)]
        if gone:
            return f'{os.path.basename(gone[0])} not found'
        return ''
    if kind == 'TEXTURE_FILE':
        path, uv = texture_file(obj, g)
        if not path:
            return 'choose the texture file'
        if not os.path.isfile(path):
            return f'{os.path.basename(path)} not found'
        if uv and uv not in getattr(obj.data, 'uv_layers', {}):
            return f'no UV map {uv}'
        return ''
    if kind == 'VERTEX_COLOR':
        ca = getattr(obj.data, 'color_attributes', None)
        read = values.resolve(scene, 'vc_attribute', obj)
        if ca is None or (read == 'SECOND' and len(ca) < 2):
            return 'no second colour attribute'
        if read == 'ACTIVE' and ca.active_color is None:
            return 'no colour attribute'
    return ''


def source_specs(scene, obj, source=None):
    """{layer: spec} of an item's To Master sources (hand-off 3b): kind, and per kind its file and UV map
    (TEXTURE_FILE), the files of its material slots (TEXTURE_SLOT), its component (VERTEX_COLOR and TEXTURE_FILE of
    a grey layer), its value (CUSTOM); the material channels' from source (a shared mesh's bake copy)."""
    out = {}
    if obj is None:
        return out
    for g in SOURCE_LAYERS:
        o = source if (source is not None and g in core.CHANNEL_GROUPS) else obj
        kind = layer_source(scene, o, g)
        spec = dict(kind=kind)
        comp_key = f'{g}_comp'
        if comp_key in values.SPEC:
            spec['comp'] = COMPONENTS.index(values.resolve(scene, comp_key, o))
        if g == 'normal':  # bake panel hand-off 6: the space its normal map is read in
            spec['space'] = str(values.resolve(scene, 'normal_map_space', o))
        if kind == 'TEXTURE_FILE':
            spec['path'], spec['uv'] = texture_file(o, g)
        elif kind == 'TEXTURE_SLOT' and g in SLOT_PROPS:
            spec['files'] = {str(i): p for i, p in slot_files(o, g).items()}
            packed = {str(i): ref for i, ref in slot_packed(o, g).items()}
            if packed:
                spec['packed'] = packed
            spec['materials'] = {str(i): sl.material.name for i, sl in enumerate(o.material_slots)
                                 if sl.material is not None}
        elif kind == 'CUSTOM':
            st = getattr(o, 'fss_ao_bake', None)
            spec['value'] = round(float(getattr(st, f'{g}_value', 1.0 if g == 'ao' else core.CURV_FLAT / 65535.0)),
                                  6) if g in ('ao', 'curv') else None
        out[g] = spec
    return out


VC_GROUPS = ('ao', 'albedo', 'rough', 'metal', 'emis')  # decisions 88, 95: the channels with a vertex colour source


def vertex_color_sources(s):
    """Decision 88: {group: 'OVERWRITE' or 'MULTIPLY'} of the ticked vertex colour sources (the runner uses one only
    for a channel it bakes)."""
    return {g: getattr(s, f'vc_{g}_mode') for g in VC_GROUPS
            if getattr(s, f'vc_{g}', False) and not getattr(s, f'cv_{g}', False)}


# decisions 99 and 100: the channels with a Custom source (the object's own value or colour)
CV_GROUPS = ('albedo', 'rough', 'metal', 'emis')
CHANNEL_NAMES_CV = {'albedo': 'Albedo', 'rough': 'Roughness', 'metal': 'Metal', 'emis': 'Emissive'}
CV_DEFAULTS = {'albedo': (1.0, 1.0, 1.0), 'rough': 1.0, 'metal': 0.0, 'emis': (0.0, 0.0, 0.0)}


def custom_value_sources(s):
    """Decision 99: {group: 'OVERWRITE' or 'MULTIPLY'} of the channels whose source is Custom."""
    return {g: getattr(s, f'cv_{g}_mode') for g in CV_GROUPS if getattr(s, f'cv_{g}', False)}


def custom_values(obj):
    """Decisions 99 and 100: {group: value} of an object's own Custom values (a colour: a list of 3, linear; decision
    111: the albedo a list of 4, its alpha last)."""
    o = getattr(obj, 'fss_ao_bake', None)
    out = {}
    for g in CV_GROUPS:
        v = getattr(o, f'{g}_value', CV_DEFAULTS[g])
        out[g] = [round(float(c), 6) for c in v] if isinstance(CV_DEFAULTS[g], tuple) else round(float(v), 6)
    out['albedo'].append(round(float(getattr(o, 'albedo_alpha', 1.0)), 6))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# LO and GI (light-occlusion journal, decision 16; Session 10's P15 to P18)
# ---------------------------------------------------------------------------------------------------------------------

# decision 49: WHITE, Flatten LO White (recorded by a bake, decision 54); decision 54: FLATTEN, Flatten LO set to
# another use than the last bake recorded (a bake records it, without rays when the LO is up to date)
LO_GRADES = ('UP_TO_DATE', 'SETTINGS', 'SHAPE', 'MESH', 'MISSING', 'WHITE', 'FLATTEN')  # SHAPE: decision 117


def lo_settings(scene, s=None):
    """The LO and GI settings a master is baked with and graded against (P18): Bounce Surfaces, the grey, Bounces, LO
    Samples and LO Density (the AO master's density divided by it). s: a master's resolved values (hand-off 3a)."""
    s = scene.fss_ao_bake if s is None else s
    out = dict(bounce=str(s.lo_bounce), grey=round(float(s.lo_grey), 4), bounces=int(s.lo_bounces),
               samples=int(s.lo_samples), density=int(s.lo_density))
    # light-occlusion journal decision 36: Surface Colour's Loss Scale, a key only when not 100% (so the masters baked
    # before it stay up to date)
    scale = round(float(getattr(s, 'lo_loss_scale', 100.0)) / 100.0, 4)
    if out['bounce'] == 'SURFACE' and scale != 1.0:
        out['loss_scale'] = scale
    # decision 60: Allow Lights Passthrough, a key only when on (the masters baked without it stay up to date)
    share = round(float(getattr(s, 'lo_passthrough_amount', 0.0)) / 100.0, 4)
    if getattr(s, 'lo_passthrough', False) and share > 0.0:
        out['passthrough'] = share
    return out


def lo_layers_wanted(s):
    """The LO groups the bake toggles choose ('lo', 'gi')."""
    return [g for g in core.LO_GROUPS if getattr(s, f'bake_{g}', False)]


def lo_grade(item, entry, folder, group, want):
    """P18: an LO group's grade (LO_GRADES): MISSING without its entry or a file of it (its images, the LO layout's
    .lo.map and .lo.npz), MESH when baked for another mesh, SETTINGS when baked with other LO settings. A change
    elsewhere in the scene or of an albedo is not detected (the artist bakes again)."""
    lay = (((entry or {}).get('lo') or {}).get('layers') or {}).get(group)
    if not lay or not folder:
        return 'MISSING'
    base = os.path.join(folder, item['key'])
    files = core.lo_paths(folder, item['key'], group) + [base + '.lo.map', base + '.lo.npz']
    if not all(os.path.isfile(p) for p in files):
        return 'MISSING'
    state = mesh_state(lay, item, (entry.get('lo') or {}).get('tris'))  # bake journal decision 117
    if state == 'MESH' or faces_left_out(item, entry.get('lo')):  # decision 75
        return 'MESH'
    if state == 'SHAPE':
        return 'SHAPE'
    have = lay.get('settings')
    if core.LAYER_LAYOUTS:  # bake panel decision 62: the LO's density is its layout's (Layout Changed), not a setting
        have = {k: v for k, v in (have or {}).items() if k != 'density'}
        want = {k: v for k, v in want.items() if k != 'density'}
    if from_source(lay):  # bake panel journal decision 59: made by another tool, not by the LO settings or poses
        return 'SETTINGS' if (have or {}).get('density') != want.get('density') else 'UP_TO_DATE'
    if (have or {}).get('grey', 0) is None:  # decision 25: baked with no surface using the grey
        want = dict(want, grey=None)
    if have != want:
        return 'SETTINGS'
    # decision 47: the LO Poses; a master baked before it holds no 'poses': up to date only when it was baked in one
    # pose (not Most Lit) and is wanted in one
    want_p = lo_pose_key(item)
    if ('poses' in lay and lay['poses'] != want_p) or ('poses' not in lay and (lay.get('most_lit') or want_p)):
        return 'SETTINGS'
    return 'UP_TO_DATE'


def lo_grades(item, entry, folder, want, obj=None):
    """{group: grade} of LO and GI for an item that can have them (not the material channels alone), else {}.
    Decision 54: Flatten LO is a bake setting. item['lo_flat'] is what the last bake recorded (what Preview and Apply
    use), item['lo_base'] the grades of the baked LO itself (MISSING: no master). Set to White: WHITE once a bake
    recorded it, else FLATTEN; set otherwise: the LO's grades, an up-to-date one FLATTEN while the recorded use
    differs. obj: the item's object when the caller has it (bpy.data.objects.get scans the whole list)."""
    item['lo_flat'] = lo_recorded(entry)
    if item.get('channels_only'):  # auto-bake decision 110: no AO, so no LO either
        item['lo_base'] = {}
        return {}
    base = {g: lo_grade(item, entry, folder, g, want) for g in core.LO_GROUPS}
    item['lo_base'] = base
    if obj is None:
        obj = bpy.data.objects.get(item.get('object') or '')
    want_flat = lo_flatten(obj, bpy.context.scene, item)
    if want_flat == 'WHITE':  # decision 49: the LO taken as 1, nothing to trace
        return {g: 'WHITE' if item['lo_flat'] == 'WHITE' else 'FLATTEN' for g in core.LO_GROUPS}
    if item['lo_flat'] != want_flat:  # bake panel journal decision 59: a layer from a source is not traced again
        src = {g for g in core.LO_GROUPS if from_source((((entry or {}).get('lo') or {}).get('layers') or {}).get(g))}
        return {g: 'FLATTEN' if gr == 'UP_TO_DATE' and g not in src else gr for g, gr in base.items()}
    return base


def lo_choice(stems, groups, selected):
    """{stem: [groups]} a bake traces of LO and GI (as channel_choice): selected, every chosen group; else those not
    up to date. Decision 54: a master whose Flatten LO the bake records is in it too, with the groups to trace
    (none for White, or for an up-to-date LO whose use alone changed)."""
    out = {}
    for stem in stems:
        item = _state['items'][stem]
        have = item.get('lo_grades') or {}
        if not have:
            continue
        if lo_flatten(bpy.data.objects.get(item.get('object') or ''), bpy.context.scene, item) == 'WHITE':
            if 'FLATTEN' in have.values():  # set to White, not yet recorded: the bake records it, no rays
                out[stem] = []
            continue  # decision 49: White, recorded: nothing to do
        base = item.get('lo_base') or have
        got = [g for g in core.LO_GROUPS if g in groups and (selected or base.get(g, 'MISSING') != 'UP_TO_DATE')]
        if got or any(have.get(g) == 'FLATTEN' for g in groups):
            out[stem] = got
    return out


def is_lo_blocker(obj, scene):
    """Light-occlusion journal decision 18: could block light in LO and GI, independent of the AO's rule (the AO looks
    at close range, the light at the whole scene): every shown mesh, except a Light Portal, a decal, and an object
    with the Non-AO-Occluder, Non-Light-Occluder or Invisible tag (light passes it); decision 59: a No Export object
    blocks as any other. Decision 63: a moving one blocks where it stands at the bake's frame (decision 34 left it
    out); the Non-Light-Occluder mark leaves out the parts whose shadow would stay behind."""
    return (tags.is_ao_occluder(obj, scene) and tags.is_light_occluder(obj, scene)
            and not tags.is_marked_invisible(obj, scene)
            and not tags.is_light_portal(obj, scene) and not tags.is_decal(obj, scene))


def lo_moves(obj, scene, sampled=None):
    """Light-occlusion journal decision 34: the object moves as Flatten LO's Auto sees it (decision 24): animated
    itself or through a parent (muted tracks are no animation, decision 17), or seen moving by Refresh's motion
    sampling (sampled: name -> bool, for a constraint following a mover)."""
    return is_mover(obj, scene) or bool(sampled is not None and sampled(obj.name))


def lo_scene_names(scene, meshes, sampled=None):
    """The objects of an LO and GI bake's scene (decisions 16, 18 and 34), by name: the blockers at any distance, the
    Light Portals, the decals; and the movers among the blockers and decals (decision 63: they block where they stand
    at the bake's frame, for the log; decision 34 left them out). A moving Light Portal stays (its light, where it
    stands).
    Decision 52: every shown Light Portal, whatever its export tags (No Export, Invisible): a bake helper such as a
    cylinder around the windows need not be exported. Hidden objects are not among the visible meshes. sampled: as
    lo_moves."""
    portals, decals, movers = [], [], []
    for o in meshes:
        if tags.is_light_portal(o, scene):  # decision 52: before the export tags
            portals.append(o.name)
            continue
        if tags.is_marked_invisible(o, scene):  # decision 59: No Export does not keep a decal out
            continue
        if tags.is_decal(o, scene):
            decals.append(o.name)
            if lo_moves(o, scene, sampled):
                movers.append(o.name)
    blockers = []
    for o in meshes:
        if is_lo_blocker(o, scene):
            blockers.append(o.name)
            if lo_moves(o, scene, sampled):
                movers.append(o.name)
    return dict(occluders=sorted(blockers), portals=sorted(portals), decals=sorted(decals), movers=sorted(movers))


def lo_occluders(obj, scene, view_layer):
    """Decisions 18, 35 and 63: an object's blockers in LO and GI: the scene's (is_lo_blocker, moving ones too), whatever
    its AO's occluder mode (Self Only and Custom are short-range settings of the AO), with its Light Occluders: an
    added object blocks where it stands (even moving), an ignored one never; a Light Portal or a decal is not added
    (each has its own part in the scene)."""
    names = _state.get('lo_scene') or {}
    base = list(names.get('occluders') or [])
    if not len(getattr(getattr(obj, 'fss_ao_bake', None), 'lo_custom', ())):
        return 'SCENE', base
    special = set(names.get('portals') or ()) | set(names.get('decals') or ())
    occ = [n for n in custom_occluders(obj, view_layer, base, attr='lo_custom', scene_on=True) if n not in special]
    return 'SCENE', occ


def lo_job_items(context, lo, blend=False):
    """The job items of the LO and GI bakes (decision 16), after every other item: per master its groups (lo: {stem:
    [groups]}), its occluders, poses and shared-mesh copies as its AO's (the copies combined as the AO's setting says,
    the poses always Most Lit), the Light Portals and the decals. Decision 47: its LO Poses, not the AO's; decision
    68: for every object, over the animation of what moves and blocks light and of the object itself (decision 34
    gave poses only to an object that moves itself); lo_movers, the count of moving objects that block where they
    stand, for the log."""
    scene, view_layer = context.scene, context.view_layer
    names = _state.get('lo_scene') or {}
    out = []
    for stem, groups in (lo or {}).items():
        item = _state['items'][stem]
        obj = bpy.data.objects[item['object']]
        mode, occ = lo_occluders(obj, scene, view_layer)
        job_item = dict(key=stem, layer='LO', lo=list(groups), kind=item['kind'], name=item['name'],
                        object=item['object'], uv=item['uv'], skip_slots=item['skip_slots'], tex_size=item['tex_size'],
                        mesh_hash=item['mesh_hash'], occluder_mode=mode, occluders=occ,
                        layouts=item.get('layouts'),  # bake panel decision 62: LO's own layout
                        poses=item.get('lo_poses'),  # decisions 47 and 68: LO Poses
                        portals=list(names.get('portals') or ()), decals=list(names.get('decals') or ()),
                        lo_movers=len(names.get('movers') or ()),
                        flatten=lo_flatten(obj, scene, item),  # decision 54: what the bake records
                        settings=item_settings(scene, obj, bpy.data.meshes.get(item['mesh'])))  # hand-off 3a
        if item.get('copies'):  # auto-bake decision 47: each copy in its own placement, poses and occluders
            job_item['combine'] = item['combine']
            copies = []
            for c in item['copies']:
                o = bpy.data.objects.get(c['object'])
                if o is None:
                    continue
                c_mode, c_occ = lo_occluders(o, scene, view_layer)
                copies.append(dict(object=c['object'], occluder_mode=c_mode, occluders=c_occ,
                                   poses=c.get('lo_poses')))  # decisions 47 and 68
            job_item['copies'] = copies
        if blend:  # decision 70: a Blend Run, the current frame, a shared mesh's selected copies averaged
            job_item['poses'] = None
            if item.get('blend_copies') is not None:
                job_item['combine'] = 'AVERAGE'
                job_item['copies'] = []
                for c in item['blend_copies']:
                    o = bpy.data.objects.get(c['object'])
                    if o is not None:
                        c_mode, c_occ = lo_occluders(o, scene, view_layer)
                        job_item['copies'].append(dict(object=c['object'], occluder_mode=c_mode, occluders=c_occ,
                                                       poses=None))
        out.append(job_item)
    return out


def vc_overwritten(entry):
    """Rule item 4 of decision 88's hand-off: the AO is the vertex colour's alone (Overwrite): it does not depend on
    the surroundings and has no denoise."""
    return ((entry or {}).get('ao_source') or {}).get('mode') == 'OVERWRITE'


def item_distance(obj, scene):
    """Decision 51: a master's AO distance. The scene's; with Auto Distance, the factor times the longest axis of the
    object's own box (its local bounding box at its world scale), at most the scene's, so only small objects get a
    shorter one. A shared mesh measures its first copy, so every copy bakes at one distance. Hand-off 3a: the values
    of the object's mesh (decision 52), Default: Default Settings'."""
    s = values.view(scene, obj)
    d = round(float(s.distance), 6)
    if not s.auto_distance:
        return d
    c = np.array([tuple(v) for v in obj.bound_box], dtype=np.float64)
    scale = np.linalg.norm(np.array(obj.matrix_world, dtype=np.float64)[:3, :3], axis=0)
    longest = float(((c.max(axis=0) - c.min(axis=0)) * scale).max())
    return min(d, round(max(float(s.auto_distance_factor) * longest, 0.001), 6))


def falloff_steps(scene, s=None):
    """Decision 53: the steps of the distance falloff (0: off). Each view is baked at the master's AO distance times
    1/n, 2/n ... 1 and the results averaged, so an occluder darkens less the farther it is (linear, 0 at the
    distance). s: a master's resolved values (hand-off 3a)."""
    s = scene.fss_ao_bake if s is None else s
    return int(s.falloff_steps) if s.falloff else 0


def falloff_curve(scene, s=None):
    """Decision 105: the falloff's curve (core.FALLOFF_CURVES), 'LINEAR' when the falloff is off."""
    s = scene.fss_ao_bake if s is None else s
    return str(s.falloff_curve) if s.falloff and s.falloff_curve in core.FALLOFF_CODE else 'LINEAR'


def _surround_settings(scene):
    s = settings_dict(scene)
    return dict(ao_distance=s['ao_distance'], **core.method_settings())


def _hash(obj):
    import hashlib
    return hashlib.sha1(json.dumps(obj, sort_keys=True).encode('utf-8')).hexdigest()[:20]


# ---------------------------------------------------------------------------------------------------------------------
# Refresh: the items to bake, their hashes and grades
# ---------------------------------------------------------------------------------------------------------------------

RULE_STATS = {}  # the last pass's scene rule: how close a gap came to its distance (fss_ao_near_stats), the pairs


def _rule_tools(scene, view_layer, meshes, baked):
    """The scene rule's state for one pass (decisions 15, 59, 64 and 65): the candidates, their motion and boxes.
    Returns dict(candidates, occluders, mo, moving, unknown, obj_of, near, prepare, against, prepare_against);
    near(obj, 'now' or 'swept', distance) gives the object's occluders by name, sorted; prepare(queries) computes the
    near() of many (obj, which, distance) in one call; against(obj, names) the names that move against obj
    (decision 59), prepare_against(pairs) many (name, name) pairs in one call. The geometry is the C++ DLL's
    (ao_bake_copy.SceneRule, bake-post-native journal Session 5), on the bake's Threads."""
    candidates = sorted(set(baked) | {o for o in meshes if is_occluder(o, scene)}, key=lambda o: o.name)
    mo = motion(scene, view_layer, candidates)  # decision 59: who moves, and against whom

    bent = {}  # light-occlusion journal decision 68: its mesh bent by an animation, though it stays in place

    def moving(o):
        if mo['moving'][mo['index'][o.name]]:
            return True
        if o.name not in bent:
            bent[o.name] = bool(deformers(o))
        return bent[o.name]

    def unknown(o):
        """A mover whose motion is not sampled: animated without a range (a driver only)."""
        return not moving(o) and is_mover(o, scene) and mover_range(o) is None
    occluders = [o for o in candidates if is_occluder(o, scene) and not unknown(o)]
    by_name = {o.name: o for o in candidates}  # bpy.data.objects[name] scans the whole list: looked up here instead

    def obj_of(name):
        o = by_name.get(name)
        if o is None:
            o = by_name[name] = bpy.data.objects[name]
        return o
    # decisions 15, 64 and 65 in C++: each candidate's bound_box and its world matrix now; motion()'s placements at
    # the sampled frames (mo['M'][:, 0] is the current frame). The DLL makes the world boxes (now, and swept over the
    # sampled frames for a moving one) and the own boxes (an object whose axes are not square, a shear, keeps its world
    # box only)
    corners = np.array([[tuple(v) for v in o.bound_box] for o in candidates], dtype=np.float64).reshape(-1, 8, 3)
    now = np.array([np.array(o.matrix_world, dtype=np.float64) for o in candidates]).reshape(-1, 4, 4)
    occ_names = [o.name for o in occluders]
    occ_pos = {n: i for i, n in enumerate(occ_names)}
    geo = core.native_copy().SceneRule(corners, now, mo['M'], mo['moving'], [mo['index'][n] for n in occ_names],
                                       ORTHO_TOL, MOTION_TOL)
    threads = int(scene.fss_ao_bake.threads)  # decision 5 of apply-native-copy: 0 is Auto
    found = {}  # (name, which, distance): (occluder names, {name: gap})
    moved = {}  # (name, name): moves against
    RULE_STATS.clear()

    def note(st):
        for k, v in st.items():
            if k.startswith('closest'):
                RULE_STATS[k] = min(RULE_STATS.get(k, float('inf')), v)
            else:
                RULE_STATS[k] = RULE_STATS.get(k, 0) + v

    def prepare(queries):
        """near() of many objects in one call: queries [(obj, 'now' or 'swept', distance)]."""
        todo = list({(o.name, w, d): (o, w, d) for o, w, d in queries if (o.name, w, d) not in found}.values())
        if not todo:
            return
        res = geo.near([mo['index'][o.name] for o, _w, _d in todo], [1 if w == 'swept' else 0 for _o, w, _d in todo],
                       [d for _o, _w, d in todo], [occ_pos.get(o.name, -1) for o, _w, _d in todo], threads)
        for (o, w, d), (idx, gap) in zip(todo, res):
            names = [occ_names[i] for i in idx.tolist()]
            found[(o.name, w, d)] = (names, dict(zip(names, gap.tolist())))
        note(geo.stats)

    def near(obj, which, distance, gaps=None):
        """The occluders within the distance of the object (decisions 15, 64 and 65): their world boxes' gap first
        ('swept': over the sampled frames of a moving one), then the gap of the objects' own boxes as placed: at the
        current frame ('now'), else at each sampled frame, the smallest counting (one frame when neither moves). With
        `gaps` (a dict), each occluder's gap is put in it (decision 70: the larger of the two boxes' gaps, in metres;
        0 where the boxes touch)."""
        if (obj.name, which, distance) not in found:
            prepare([(obj, which, distance)])
        names, g = found[(obj.name, which, distance)]
        if gaps is not None:
            gaps.update(g)
        return sorted(names)

    def prepare_against(pairs):
        """Decision 59 for many (object name, occluder name) pairs in one call."""
        todo = sorted({p for p in pairs if p not in moved})
        if not todo:
            return
        res, singular = geo.moves([(mo['index'][a], mo['index'][b]) for a, b in todo], threads)
        moved.update(zip(todo, [None if s else r for r, s in zip(res.tolist(), singular.tolist())]))
        note(geo.stats)

    def against(obj, names):
        """Decision 59: the names (in motion()) whose placement relative to the object changes over the sampled frames
        (one moves, the other does not, or both move differently)."""
        prepare_against([(obj.name, n) for n in names])
        if any(moved[(obj.name, n)] is None for n in names):  # its matrix singular (a zero scale), as before
            raise np.linalg.LinAlgError('Singular matrix')
        return [n for n in names if moved[(obj.name, n)]]
    return dict(candidates=candidates, occluders=occluders, mo=mo, moving=moving, unknown=unknown, obj_of=obj_of,
                near=near, prepare=prepare, against=against, prepare_against=prepare_against)


def detect_occluders(context, objs):
    """Decision 68: the scene rule alone for these objects (the Detected tree's Refresh): their occluders by the rule,
    as Refresh finds them, written into _state['scene_rule'] (a new dict, so the panel's tree cache sees the change);
    no hashes, no grades. Returns the names done (objects that get a master)."""
    scene, view_layer = context.scene, context.view_layer
    meshes = _visible_meshes(view_layer)
    baked = [o for o in meshes if not bake_exclusion(o, scene)]
    tools = _rule_tools(scene, view_layer, meshes, baked)
    names = {o.name for o in baked}
    rule = dict(_state.get('scene_rule') or {})
    rule_gap = dict(_state.get('scene_gap') or {})
    done = []
    plan = []
    for obj in objs:
        if obj.name not in names:
            continue
        copies = sorted((u for u in baked if u.data is obj.data), key=lambda u: u.name)
        distance = item_distance(copies[0] if len(copies) > 1 else obj, scene)
        mover = tools['moving'](obj) or tools['unknown'](obj)
        plan.append((obj, 'swept' if pose_count(obj, scene, mover) > 1 else 'now', distance))
    tools['prepare'](plan)  # every object's scene rule in one call into the DLL
    for obj, which, distance in plan:
        rule_gap[obj.name] = {}
        rule[obj.name] = tools['near'](obj, which, distance, rule_gap[obj.name])
        done.append(obj.name)
    _state['scene_rule'], _state['scene_gap'] = rule, rule_gap
    _state['rule_gen'] = _state.get('rule_gen', 0) + 1
    return done


def refresh(context, relink=True, instances=None, blend_copies=None):
    """Computes every master's keys and grade against index.json; links renamed masters again. Returns _state.
    instances: {mesh name: object name}, a bake's choice of the copy of One Instance meshes (decision 77).
    blend_copies: {mesh name: [object names]}, a Blend Run's selected copies of shared meshes (light-occlusion journal
    decision 70): each item of those gets item['blend_copies'], their surroundings in the current frame, beside its
    usual copies (its keys and grades as without)."""
    scene = context.scene
    view_layer = context.view_layer
    depsgraph = context.evaluated_depsgraph_get()
    if not scene.fss_ao_bake.defaults_rev and scene.library is None:  # decision 80: made with the defaults of now
        scene.fss_ao_bake.defaults_rev = 1  # (a file opened with the old ones has them stored by the opening)
    folder = bake_folder()
    index = read_index(folder, use_cache=False) if folder else dict(masters={})
    masters = index.get('masters', {})
    instances = instances or {}
    meshes = _visible_meshes(view_layer)
    excluded = {}
    baked = []
    chan_only = []  # decision 110: the material channels alone (outside the scene rule)
    for obj in meshes:
        why = bake_exclusion(obj, scene)
        if why and channels_only(obj, why):
            chan_only.append(obj)
        elif why:
            excluded[obj.name] = why
        else:
            baked.append(obj)
    tools = _rule_tools(scene, view_layer, meshes, baked)
    candidates, occluders, mo, obj_of, near = (tools[k] for k in ('candidates', 'occluders', 'mo', 'obj_of', 'near'))
    moving, unknown = tools['moving'], tools['unknown']
    occ_key = {}  # an occluder's part of the surroundings key, once per Refresh
    scene_rule = {}  # decisions 60 and 62: each baked object's scene-rule occluders (names, sorted), for the panel
    scene_gap = {}  # decision 70: their gaps {name: metres}, for the panel's distance column
    geo = {}
    evs = {}

    item_uv = {}  # a master's first object: its mesh's active UV map, taken with its first evaluation (an occluder's
    # surroundings key evaluates it before its own item does; the item then needs no second evaluation)

    def ev_of(obj, uv_names=()):
        if obj.name not in evs or (uv_names and not set(uv_names) <= set(evs[obj.name]['uv'])):
            want = list(uv_names)
            extra = item_uv.get(obj.name)
            if extra is not None and extra not in want:
                want.append(extra)
            evs[obj.name] = core.evaluated_triangles(obj, depsgraph, want)
        return evs[obj.name]

    threads = int(scene.fss_ao_bake.threads)

    def geo_hash(obj):
        if obj.name not in geo:
            geo[obj.name] = core.mesh_hash(ev_of(obj), threads)
        return geo[obj.name]

    users = {}
    for obj in baked:
        users.setdefault(obj.data, []).append(obj)
    chan_names = {o.name for o in chan_only}
    for obj in chan_only:
        if obj.data not in users:  # a mesh also used by a baked object stays that object's
            users.setdefault(obj.data, [])
        users[obj.data].append(obj)
    for me, objs in users.items():
        if me.uv_layers.active is not None:
            item_uv[min(o.name for o in objs)] = me.uv_layers.active.name
    # the scene rule of every baked object, then the motion of every (object, occluder) pair, each in one call into the
    # DLL (bake-post-native journal Session 5): each object at its master's AO distance (a shared mesh's first copy's)
    plan = {}  # name: (which, distance)
    for objs in users.values():
        d = item_distance(sorted(objs, key=lambda o: o.name)[0], scene)
        for o in objs:
            # an object of the material channels alone that does not occlude has no motion (and no AO frames)
            mover = o.name in mo['index'] and (moving(o) or unknown(o))
            plan[o.name] = ('swept' if pose_count(o, scene, mover) > 1 else 'now', d)
    tools['prepare']([(o, *plan[o.name]) for o in baked])
    chosen = {}  # name: (mode, the scene rule's occluders, the occluders)
    vl_names = names_of(view_layer.objects)
    vl_kids = tags.children_map()
    for o in baked:
        mode = occluder_mode(o, scene)
        rule = near(o, *plan[o.name])
        if mode == 'SELF':
            occ = []
        elif mode == 'CUSTOM':  # decision 60: the scene rule (when on) minus the ignored, plus the added
            occ = custom_occluders(o, view_layer, rule, by_name=vl_names, kids=vl_kids)
        else:
            occ = rule
        chosen[o.name] = (mode, rule, occ)
    tools['prepare_against']([(o.name, n) for o in baked for n in chosen[o.name][2] if n in mo['index']])
    base = _surround_settings(scene)
    frame = scene.frame_current
    items = {}
    by_object = {}
    # bake-panel redesign hand-off 3a: each master's values resolved from its first object and its mesh (decision
    # 52: the values that shape the master are the mesh's); Default: Default Settings'

    def occluder_key(n):
        if n not in occ_key:
            o = obj_of(n)
            occ_key[n] = (n, core.matrix_key(o.matrix_world), geo_hash(o), sorted(tags.get_tags(o)))
            if not MATERIAL_RULE and material_skip_slots(o):
                # decision 112: faces the material rule left out now shade: the masters near it are stale
                occ_key[n] += (True,)
        return occ_key[n]

    # decision 63: the movers as Flatten LO sees them, Refresh's motion sampling included (they block where they stand)
    lo_names = lo_scene_names(scene, meshes, sampled=lambda n: n in mo['index'] and bool(mo['moving'][mo['index'][n]]))
    lo_movers = [obj_of(n) for n in lo_names['movers']]
    lo_mover_names = set(lo_names['movers'])
    lo_cache = {}  # n: the frames over the LO movers alone

    def lo_frames(obj, mover, n=None):
        """Light-occlusion journal decisions 47 and 68: the LO's pose frames of any object, n = its LO Poses (decision
        74: a shared mesh's copies the highest of theirs), spread over the animation of what moves and blocks light
        (the LO scene's movers) and of the object itself when it moves; at each pose's frame every object stands where
        it is then. None for one pose (n = 1, nothing moves)."""
        n = lo_pose_count(obj, scene, mover) if n is None else int(n)
        if n <= 1:
            return None
        if not mover or obj.name in lo_mover_names:
            if n not in lo_cache:
                lo_cache[n] = motion_frames(obj, scene, lo_movers, mo['frames'], n=n)[0] if lo_movers else None
            return lo_cache[n]
        return motion_frames(obj, scene, lo_movers + [obj], mo['frames'], n=n)[0]

    def surroundings(obj, mover, distance, rv):
        """One object's occluders within its master's AO distance (a moving one's box over its motion), poses and
        surroundings key (decisions 15, 34, 35, 51, 59): (mode, occluder names, pose frames or None, pose note, posed
        occluder names, key, the occluders moving against it, the poses' frame range). rv: the master's resolved
        values (hand-off 3a)."""
        split, samples = rv.sample_quality == 'SPLIT', int(rv.samples)
        falloff, curve = falloff_steps(scene, rv), falloff_curve(scene, rv)
        frames, pose_note, rng = None, '', None
        # the scene rule: several poses, what comes near over the motion; one pose, what is near at the current frame.
        # Kept for every object for the panel's Detected list (decision 62), whatever its occluders
        scene_gap[obj.name] = {}
        near(obj, *plan[obj.name], scene_gap[obj.name])
        mode, rule, occ = chosen[obj.name]
        scene_rule[obj.name] = list(rule)
        known = [n for n in occ if n in mo['index']]
        posed = [n for n in known if moving(obj_of(n))]  # placed at each pose frame
        against = tools['against'](obj, known)
        if against:
            involved = ([obj] if moving(obj) else []) + [obj_of(n) for n in against if moving(obj_of(n))]
            frames, pose_note, rng = motion_frames(obj, scene, involved, mo['frames'], pose_count(obj, scene, mover))
        elif unknown(obj) and mode != 'SELF':
            # the text is in the scene rule reference's locked digest: kept as recorded (no Animated tag since
            # light-occlusion journal decision 63)
            pose_note = 'moves without keys (a driver or the Animated tag): baked in the current frame'
        one_pose = (bool(against) or unknown(obj)) and not frames  # its current frame matters
        key = dict(base, ao_distance=distance, matrix=core.matrix_key(obj.matrix_world), mover=mover,
                   frame=frame if one_pose else None,
                   occluders=[occluder_key(n) for n in occ])
        if falloff:  # decision 53: a key only with falloff, so the hashes without it stay
            key['falloff'] = falloff
            if curve != 'LINEAR':  # decision 105: a key only for another curve
                key['falloff_curve'] = curve
        # decisions 34 and 35: keys only when not the 0.57 bake (one pose, the scene rule), so its hashes stay
        if mode != 'SCENE':
            key['occluder_mode'] = mode
        if frames:
            key['poses'] = frames
            key['posed'] = posed
            pc = pose_combine(obj, scene)
            if pc in ('LIGHTEST', 'DARKEST'):  # decision 116 (bake panel decision 18: Darkest): a key only for
                key['pose_combine'] = pc  # Most Lit and Darkest, so Average's stay
            elif split:  # decision 49: the poses share the samples
                key['samples_per_view'] = core.view_samples(samples, len(frames), True)
        return mode, occ, frames, pose_note, posed, key, against, rng
    for me, objs in sorted(users.items(), key=lambda kv: kv[0].name):
        objs = sorted(objs, key=lambda o: o.name)
        shared = len(objs) > 1
        first = objs[0]
        rv = values.view(scene, first, me)  # hand-off 3a: the master's own values
        split, falloff, curve = rv.sample_quality == 'SPLIT', falloff_steps(scene, rv), falloff_curve(scene, rv)
        kind, name = ('mesh', me.name) if shared else ('object', first.name)
        stem = core.safe_stem(kind, name)
        uv = me.uv_layers.active.name
        ev = ev_of(first, [uv])
        slots = [slot.material for slot in first.material_slots]
        skip = skip_slots(first)
        mats = sorted(set(int(m) for m in np.unique(ev['mat']).tolist()))
        # decision 30: only faces with a material (a texture set) are baked; under the material rule, not a skip one
        set_mats = [m for m in mats if m < len(slots) and slots[m] is not None and m not in skip]
        chan = all(o.name in chan_names for o in objs)  # decision 110: the material channels alone
        if chan and MATERIAL_RULE:
            set_mats = [m for m in mats if m < len(slots) and is_channel_material(slots[m])]
            skip = [i for i in skip if i not in set_mats]
        if not set_mats:
            for o in objs:
                excluded[o.name] = ((SKIP_ONLY if MATERIAL_RULE else SKIP_AO) if chan
                                    else 'no face with a texture set (material)')
            continue
        mh = geo_hash(first)
        th = core.topo_hash(ev)  # decision 117: the triangles alone
        tris_now = int(np.isin(ev['mat'], np.array(set_mats)).sum())  # the triangles a bake takes (its tri_src)
        all_tris = None
        if not MATERIAL_RULE:
            # decision 112: faces the material rule left out of the master are in it now: the master's mesh changed.
            # Light-occlusion journal decision 75: told by the master's triangle count (all_tris, the faces of a texture
            # set as the bake selects them), the hash kept as the bake records it (a wrapped hash read every master
            # baked since decision 112 as stale)
            old = set(material_skip_slots(first))
            old_mats = ([m for m in mats if m < len(slots) and is_channel_material(slots[m])] if chan
                        else [m for m in set_mats if m not in old])
            if old_mats != set_mats:
                all_tris = int(np.isin(ev['mat'], np.array([m for m in set_mats if m not in skip])).sum())
        mover = False if chan else (moving(first) or unknown(first))
        dist = item_distance(first, scene)
        copies, combine = None, None
        blend_list = None  # light-occlusion journal decision 70: a Blend Run's copies of a shared mesh
        one = None  # decision 77: One Instance's (copy, source, the copy the master was baked from)
        if chan:  # decision 110: no AO, so no surroundings (the scene rule does not see these objects)
            key = dict(channels_only=True)
            sur = _hash(key)
            mode, occ, frames, pose_note, posed, against, rng = 'SCENE', [], None, '', [], [], None
        elif shared:
            # decision 47: every copy baked in its own surroundings, its own poses; combined per master pixel
            combine = shared_combine(me, scene)
            copies, keys = [], []
            if combine == 'ONE':
                # decision 77: One Instance bakes one copy for all of them: the bake's choice from the selection,
                # else the copy its master was baked from, else the first by name
                entry = masters.get(stem)
                rep, src = shared_instance(me, objs, entry, instances.get(me.name))
                baked_from = None
                if entry is not None:
                    baked_from = entry['instance'] if 'instance' in entry else shared_instance(me, objs, entry)[0].name
                one = (rep, src, baked_from)
            # decision 74: every copy in the highest count
            lo_n = max(lo_pose_count(o, scene, moving(o) or unknown(o)) for o in objs)
            for o in ([one[0]] if one else objs):
                m_o = moving(o) or unknown(o)
                c_mode, c_occ, c_frames, c_note, c_posed, c_key, c_against, c_rng = surroundings(o, m_o, dist, rv)
                copies.append(dict(object=o.name, occluder_mode=c_mode, occluders=c_occ, poses=c_frames,
                                   pose_note=c_note, posed=c_posed, mover=m_o, against=c_against, pose_range=c_rng,
                                   pose_combine=pose_combine(o, scene), lo_poses=lo_frames(o, m_o, lo_n)))
                keys.append([o.name, c_key])
            sur = dict(base, ao_distance=dist, shared=True, combine=combine, copies=keys, sample_split=split)
            if falloff:
                sur['falloff'] = falloff
                if curve != 'LINEAR':
                    sur['falloff_curve'] = curve
            sur = _hash(sur)
            if me.name in (blend_copies or {}):  # decision 70 of the light-occlusion journal: a Blend Run's copies
                by_name = {o.name: o for o in objs}
                blend_list = []
                for n in blend_copies[me.name]:
                    o = by_name.get(n)
                    if o is None:
                        continue
                    m_o = moving(o) or unknown(o)
                    b = surroundings(o, m_o, dist, rv)
                    blend_list.append(dict(object=o.name, occluder_mode=b[0], occluders=b[1], poses=None,
                                           pose_note='', posed=b[4], mover=m_o, against=[], pose_range=None,
                                           pose_combine='AVERAGE', lo_poses=None))
            mode = 'COPIES'
            occ = sorted({n for c in copies for n in c['occluders']})
            frames, pose_note, posed, against, rng = None, '', [], [], None
        else:
            mode, occ, frames, pose_note, posed, key, against, rng = surroundings(first, mover, dist, rv)
            sur = _hash(key)
        # light-occlusion journal decision 62: a shared mesh's users may hold other materials (object-linked slots); its
        # master goes into every user's texture set at those faces
        sets = sorted({sl[m].name for sl in ([slots] + [[s.material for s in o.material_slots] for o in objs[1:]])
                       for m in set_mats if m < len(sl) and sl[m] is not None})
        tex = {str(m): int(texture_size(slots[m])) for m in set_mats}  # faces of other indices are not baked
        # decision 107: an Object UV master for an object whose baked faces are in one texture set; its key holds the
        # UVs of those faces and the texture size, so a UV change makes it stale
        layout = 'AUTO'
        ao_v = layout_view(rv, 'ao')  # bake panel decision 62: the AO's own layout settings
        one_set = len({slots[m].name for m in set_mats}) == 1
        # decision 62: the first user's own sets, as before (other users' materials leave the master's key alone)
        if ao_v.master_layout == 'PER_FACE':  # hand-off 1: every polygon its own island
            layout = 'PER_FACE'
        if ao_v.master_layout == 'OBJECT_UV' and one_set:
            layout = 'OBJECT_UV'
            sel_t = np.isin(ev['mat'], np.array(set_mats))
            uvh = hashlib.sha1(np.ascontiguousarray(ev['uv'][uv][sel_t], np.float32).tobytes()).hexdigest()
            lay_key = dict(master_layout=layout, uv_hash=uvh, uv_size=sorted(set(tex.values())))
            if shared:
                sur = _hash(dict(sur=sur, **lay_key))
            else:
                sur = _hash(dict(key, **lay_key))
        seam_h = []  # the marked seams' hash, computed once for the layers that split at them

        def with_seams(d):
            if d.get('method') == 'AUTO' and d.get('seams'):  # its marked seams (a change: Layout Changed)
                if not seam_h:
                    seam_h.append(core.seam_hash(core.tri_seams(ev, np.nonzero(np.isin(ev['mat'], set_mats))[0])))
                d['seam_hash'] = seam_h[0]
            return d
        lay_s = with_seams(layout_settings(scene, layout, s=ao_v))  # hand-off 1: recorded with the master

        def layer_lay(p):
            """Decision 62: a layer's own layout settings (its mesh's, else Default Settings' of the layer); Object
            UV for one texture set only, never for LO (laid out by Fold Unwrap, as before)."""
            v = layout_view(rv, p)
            meth = str(v.master_layout)
            if meth == 'OBJECT_UV' and (not one_set or p == 'lo'):
                meth = 'AUTO'
            d = with_seams(layout_settings(scene, meth, s=v))
            if p == 'lo' and not core.LAYOUT_RULE:  # the tests' recorded values: the rule before hand-off 1 at LO
                d['density'] = core.DENSITY_FACTOR / int(rv.lo_density)  # Density's share
            return d
        # decision 62: the Normal master's own layout settings (its mesh's, else Default Settings' Normal)
        nm_lay = layer_lay('normal')
        layouts = dict(ao=lay_s, normal=nm_lay)  # hand-off 7: every layer's own (under the old rule the AO's)
        for p in ('curv', 'albedo', 'rough', 'metal', 'emis'):
            layouts[p] = layer_lay(p) if core.LAYER_LAYOUTS else lay_s
        layouts['lo'] = layer_lay('lo') if core.LAYER_LAYOUTS else None
        item = dict(key=stem, kind=kind, name=name, object=first.name, mesh=me.name, users=[o.name for o in objs],
                    uv=uv, mesh_hash=mh, topo_hash=th, tris_now=tris_now,
                    surround_hash=sur, occluders=occ, mover=mover, frame=frame,
                    skip_slots=skip, tex_size=tex, sets=sets, grade='MISSING', occluder_mode=mode, poses=frames,
                    pose_note=pose_note, posed=posed, copies=copies, combine=combine, ao_distance=dist,
                    falloff=falloff, falloff_curve=curve if falloff else None, against=against, pose_range=rng,
                    master_layout=layout, layout=lay_s, channels_only=chan, pose_combine=pose_combine(first, scene),
                    lo_poses=None if shared else lo_frames(first, mover), nm_layout=nm_lay, layouts=layouts)
        if all_tris is not None:  # light-occlusion journal decision 75
            item['all_tris'] = all_tris
        item['tex_density'] = _texture_density(ev, uv, tex, skip)  # decision 38: the panel's ratio
        # hand-off 3a, step 2: what the master's grades compare with, its own resolved values
        item['want'] = dict(curv_width=round(float(rv.curv_width), 6), dn=denoise_opts(scene, rv),
                            lo=lo_settings(scene, rv))
        if one:  # decision 77: the copy graded and baked, where it came from, the copy the master was baked from
            item.update(instance=one[0].name, instance_from=one[1], baked_from=one[2])
        if blend_list is not None:
            item['blend_copies'] = blend_list
        items[stem] = item
        for o in objs:
            by_object[o.name] = stem
    masters = index.get('masters', {})
    relinked = []
    if relink and folder:
        orphans = {k: e for k, e in masters.items() if k not in items}
        for stem, item in items.items():
            if stem in masters:
                continue
            match = [k for k, e in orphans.items() if e.get('mesh_hash') == item['mesh_hash']
                     and e.get('kind') == item['kind']]
            if len(match) != 1:
                continue
            old = match[0]
            entry = orphans.pop(old)
            pairs = list(zip(core.all_master_files(folder, old), core.all_master_files(folder, stem)))
            for aid in entry.get('older') or {}:  # light-occlusion journal decision 57: its older layouts too
                pairs += zip(core.all_master_files(folder, core.layout_stem(old, aid)),
                             core.all_master_files(folder, core.layout_stem(stem, aid)))
            for src, dst in pairs:
                if os.path.isfile(src):
                    os.replace(src, dst)
            entry.update(key=stem, name=item['name'], object=item['object'], mesh=item['mesh'],
                         relinked_from=entry.get('name'))
            del masters[old]
            masters[stem] = entry
            relinked.append((entry['relinked_from'], item['name']))
        if relinked:
            write_index(folder, index)
    width = round(float(scene.fss_ao_bake.curv_width), 6)  # Default Settings' (the panel's lines)
    dn_want = denoise_opts(scene)
    lo_want = lo_settings(scene)  # light-occlusion journal decision 16
    _state['lo_scene'] = lo_names  # decisions 63 and 68: made before the items (their LO Poses)
    _state['lo_want'] = lo_want
    for stem, item in items.items():  # hand-off 3a: each master against its own values (item['want'])
        want = item['want']
        item['grade'] = grade(item, masters.get(stem), folder)
        item['layout_changed'] = layout_changed(item, masters.get(stem), folder)  # hand-off 1
        item['cm_grade'] = curv_grade(item, masters.get(stem), folder, want['curv_width'])
        item['dn_grade'] = dn_grade(item, masters.get(stem), folder, want['dn'])
        item['ch_grades'] = channel_grades(item, masters.get(stem), folder)
        item['nm_grade'] = normal_grade(item, masters.get(stem), folder)  # bake panel hand-off 6
        item['nm_layout_changed'] = normal_layout_changed(item, masters.get(stem), folder)  # decision 62
        item['lay_changed'] = layers_layout_changed(item, masters.get(stem), folder)  # hand-off 7, per layer
        item['lo_grades'] = lo_grades(item, masters.get(stem), folder, want['lo'],
                                      vl_names.get(item.get('object') or ''))
    _state.update(items=items, by_object=by_object, excluded=excluded, refreshed=time.time(), folder=folder,
                  relinked=relinked, sets=texture_set_rows(items, masters), curv_width=width,
                  dn_want=dn_want, motion_frames=len(mo['frames']), moving=int(mo['moving'].sum()),
                  scene_rule=scene_rule, scene_gap=scene_gap, rule_gen=_state.get('rule_gen', 0) + 1)
    return _state


def mesh_state(rec, item, tris_rec=None):
    """Bake decision 117: core.mesh_state of a baked layer's record against the item's mesh of the last Refresh."""
    return core.mesh_state(rec, item['mesh_hash'], item.get('topo_hash'), item.get('tris_now'), tris_rec)


def faces_left_out(item, rec):
    """Light-occlusion journal decision 75 (decision 112 of the bake): a master (rec: its entry, or its LO record)
    baked under the material rule, without the faces of the skip materials the item now bakes: fewer triangles than
    item['all_tris'] (set only for an item with such faces)."""
    n = item.get('all_tris')
    return n is not None and int((rec or {}).get('tris') or 0) != int(n)


def grade(item, entry, folder):
    if entry is None or not folder:
        return 'MISSING'
    if not has_files(folder, item['key']):  # light-occlusion journal decision 57: the AO in an older layout
        aid, rec = core.layer_source(folder, item['key'], entry, 'ao')
        if not aid:
            return 'MISSING'
        # decision 117: the same triangles, SHAPE (re-bake recommended; Apply copies it)
        return 'SHAPE' if mesh_state(rec, item) == 'SHAPE' and not faces_left_out(item, rec) else 'MESH'
    state = mesh_state(entry, item)  # decision 117
    if state == 'MESH' or faces_left_out(item, entry):
        return 'MESH'
    if state == 'SHAPE':
        return 'SHAPE'
    if entry.get('surround_hash') != item['surround_hash'] and not vc_overwritten(entry):  # decision 88
        return 'SURROUNDINGS'
    return 'UP_TO_DATE'


def from_source(rec):
    """Bake panel journal decision 59: a layer's record (the curvature's, an LO group's) written by To Master from a
    texture, the vertex colour or a Custom value: made outside the bake, so its grade follows its mesh alone, never
    the bake's settings (Curvature Width, the LO settings, poses, Flatten LO)."""
    return (rec or {}).get('baker') == 'source'


def curv_grade(item, entry, folder, width):
    """Decision 55: the state of a master's curvature (CURV_GRADES); item['grade'] is its AO grade. Decision 59 of
    the bake panel journal: a curvature from a source is up to date until its mesh changes, whatever the width, and
    with or without an AO master. Bake panel decision 62 (hand-off 7): the curvature in its own layout (or, P-7a, the
    shared one it still reads) is graded by its own mesh record: MISSING without its image or layout, MESH or SHAPE
    when written for another mesh, WIDTH (a bake's, not a source's) at another width; it never needs an AO master."""
    c = (entry or {}).get('curvature')
    if core.LAYER_LAYOUTS:
        if not c or not folder or not os.path.isfile(core.image_paths(folder, item['key'], 'curv')[0]):
            return 'MISSING'
        if not os.path.isfile(core.layout_paths(folder, item['key'], 'curv')[1]):
            return 'MISSING'
        lay = core.layout_record(entry, 'curv')
        state = mesh_state(core.layer_mesh_record(entry, 'curv'), item, lay.get('tris'))
        if state == 'MESH' or faces_left_out(item, lay):
            return 'MESH'
        if state == 'SHAPE':
            return 'SHAPE'
        if not from_source(c) and round(float(c.get('width', -1.0)), 6) != round(float(width), 6):
            return 'WIDTH'
        return 'UP_TO_DATE'
    if from_source(c):
        if not folder or not os.path.isfile(core.image_paths(folder, item['key'], 'curv')[0]):
            return 'MISSING'
        return 'NEEDS_AO' if mesh_state(entry, item) == 'MESH' or faces_left_out(item, entry) else 'UP_TO_DATE'
    if item['grade'] in ('MISSING', 'MESH'):
        return 'NEEDS_AO'
    if not c or not os.path.isfile(core.image_paths(folder, item['key'], 'curv')[0]):  # .curv.jxl (decision 6)
        return 'MISSING'
    if round(float(c.get('width', -1.0)), 6) != round(float(width), 6):
        return 'WIDTH'
    return 'UP_TO_DATE'


def dn_grade(item, entry, folder, want):
    """Decision 56: the state of a master's denoise (DN_GRADES) against the options wanted (None: off)."""
    if item['grade'] in ('MISSING', 'MESH'):
        return 'NEEDS_AO'
    if vc_overwritten(entry):  # decision 88: an AO from the vertex colour alone is not denoised
        return 'UP_TO_DATE'
    have = ((entry or {}).get('denoise') or {}).get('settings')
    if have is not None:  # masters denoised before Follow Gradient and Bridge Seams were removed (both off)
        have = {k: v for k, v in have.items() if not (k in ('bridge', 'gradient') and v is False)}
        have.setdefault('method', 'FILTER')  # denoised before the method choice: the Surface Filter
    if have == want:
        return 'UP_TO_DATE'
    if have is not None and not os.path.isfile(core.image_paths(folder, item['key'], 'ao.raw')[0]):
        return 'NEEDS_AO'
    return 'STALE'


def channel_grade(item, entry, folder, group):
    """Decisions 79 and 80: a material channel's grade (UP_TO_DATE, MESH, MISSING): MISSING without its entry or a
    file of it (an image, the layout's .ao.npz or .ao.map), MESH when the mesh it was baked from is not the item's; not
    stale when the material or the surroundings change."""
    if not folder:
        return 'MISSING'
    aid, rec = core.layer_source(folder, item['key'], entry, group)
    if aid:  # light-occlusion journal decision 57: in an older layout (baked for an older mesh)
        stem = core.layout_stem(item['key'], aid)
        _img, mp, npz = core.master_paths(folder, stem, core.CHANNEL_KINDS[group][0])
        ok = all(os.path.isfile(p) for p in core.channel_paths(folder, stem, group) + [mp, npz])
        if not ok:
            return 'MISSING'
        c = (rec.get('channels') or {}).get(group)  # decision 117: the same triangles, SHAPE
        return 'SHAPE' if mesh_state(c, item, rec.get('tris')) == 'SHAPE' and not faces_left_out(item, rec) else 'MESH'
    c = ((entry or {}).get('channels') or {}).get(group)
    if not c:
        return 'MISSING'
    # bake panel decision 62: its own layout (P-7a: the shared one while it reads it)
    _img, mp, npz = core.master_paths(folder, item['key'], core.CHANNEL_KINDS[group][0])
    if not all(os.path.isfile(p) for p in core.channel_paths(folder, item['key'], group) + [mp, npz]):
        return 'MISSING'
    lay = core.layout_record(entry, group)
    state = mesh_state(c, item, lay.get('tris'))  # decision 117
    if state == 'MESH' or faces_left_out(item, lay):  # decision 75: in its layout
        return 'MESH'
    return 'SHAPE' if state == 'SHAPE' else 'UP_TO_DATE'


def normal_grade(item, entry, folder):
    """Bake panel hand-off 6: the normal master's grade (UP_TO_DATE, SHAPE, MESH, MISSING). Decision 59: made from
    a source, so it follows its mesh alone, never the bake's settings; MISSING without its record or its files (the
    image and its own layout's .normal.map and .normal.npz, decision 62). Layout Changed: normal_layout_changed."""
    if not folder:
        return 'MISSING'
    n = (entry or {}).get('normal')
    if not n:
        return 'MISSING'
    img, mp, npz = core.master_paths(folder, item['key'], 'normal')  # decision 62: its own layout
    if not all(os.path.isfile(p) for p in (img, mp, npz)):
        return 'MISSING'
    state = mesh_state(n, item, n.get('tris'))
    if state == 'MESH' or faces_left_out(item, n):
        return 'MESH'
    return 'SHAPE' if state == 'SHAPE' else 'UP_TO_DATE'


def channel_grades(item, entry, folder):
    """{group: grade} of the material channels the master's entry has (decision 79); the others are missing."""
    have = set((entry or {}).get('channels') or {})
    for rec in ((entry or {}).get('older') or {}).values():  # decision 57: those in an older layout
        have |= set(rec.get('groups') or ())
    return {g: channel_grade(item, entry, folder, g) for g in core.CHANNEL_GROUPS if g in have}


def channel_choice(stems, groups, selected):
    """Decision 80: {stem: [groups]} a bake bakes of the chosen material channels: Selected, all of them; Missing and
    Stale, those not up to date (a channel the master does not have is missing)."""
    out = {}
    for stem in stems:
        have = _state['items'][stem].get('ch_grades') or {}
        got = [g for g in core.CHANNEL_GROUPS if g in groups and (selected or have.get(g, 'MISSING') != 'UP_TO_DATE')]
        if got:
            out[stem] = got
    return out


def layout_count():
    """Hand-off 1: the masters shown as Layout Changed."""
    return sum(1 for item in _state['items'].values() if item.get('layout_changed'))


def dn_counts():
    c = {g: 0 for g in DN_GRADES}
    for item in _state['items'].values():
        if not item.get('channels_only'):  # decision 110
            c[item.get('dn_grade', 'UP_TO_DATE')] += 1
    return c


def curv_counts():
    c = {g: 0 for g in CURV_GRADES}
    for item in _state['items'].values():
        # decision 110; bake panel decision 25: a master of the material channels alone has a curvature of its own
        # layout (under the rule before decision 62 it needed the AO's layout: none)
        if core.LAYER_LAYOUTS or not item.get('channels_only'):
            c[item.get('cm_grade', 'MISSING')] += 1
    return c


def bake_choice(stems, want_ao, want_cm, selected, denoise=None):
    """Decision 55: what a bake button bakes of each master: ({stem: (ao, cm, dn)}, names that need an AO bake before
    their curvature). Selected: everything ticked; Missing and Stale: the stale parts. When the AO is baked and CM is
    ticked, the curvature is written with it (the layout may change). Decision 56: with AO ticked, a master whose AO
    is up to date but whose denoise is not gets the filter again from its raw bake (dn, no rays); when the curvature
    guides the denoise (denoise: the options, None off; a master's own from its Refresh, hand-off 3a), a stale
    curvature is written first, CM ticked or not. Bake panel decision 62 (hand-off 7): the curvature is a layer of its
    own, in its own layout: baked when ticked and not up to date (Selected: when ticked), never because the AO is or
    because it guides the denoise (the denoise uses an up-to-date curvature when there is one), never waiting for an
    AO master. Bake panel decision 25 (hand-off 8): a master of the material channels alone (a Skip-AO-Bake object,
    decision 110) has no AO and no denoise, but its curvature as any master's (in its own layout)."""
    what, needs_ao = {}, []
    for stem in stems:
        it = _state['items'][stem]
        if it.get('channels_only'):  # decision 110: no AO or denoise; decision 25: its curvature
            if core.LAYER_LAYOUTS and want_cm and (selected or it.get('cm_grade') != 'UP_TO_DATE'):
                what[stem] = (False, True, False)
            continue
        ao = want_ao and (selected or it['grade'] != 'UP_TO_DATE')
        dn = want_ao and not ao and it.get('dn_grade') == 'STALE'
        if core.LAYER_LAYOUTS:
            cm = want_cm and (selected or it.get('cm_grade') != 'UP_TO_DATE')
            if ao or cm or dn:
                what[stem] = (ao, cm, dn)
            continue
        dn_opts = it['want'].get('dn') if it.get('want') else denoise  # hand-off 3a: the master's own denoise
        guide = dn_opts is not None and dn_opts.get('curv_mode', 'OFF') != 'OFF'
        cm = want_cm and (ao or selected or it.get('cm_grade') != 'UP_TO_DATE')
        if guide and (ao or dn) and (ao or it.get('cm_grade') != 'UP_TO_DATE'):
            cm = True
        if cm and not ao and it.get('cm_grade') == 'NEEDS_AO':
            needs_ao.append(it['name'])
            cm = False
        if ao or cm or dn:
            what[stem] = (ao, cm, dn)
    return what, needs_ao


def bake_auto(stems, want_ao, want_cm, denoise=None, groups=(), channels=None, lo_groups=(), lo=None):
    """The panel's Bake Selected: per master, its missing or stale parts as
    Missing and Stale bakes them (a stale denoise alone re-run from the raw bake, without rays); a master with
    nothing out of date is baked in full (everything ticked). Returns bake_choice's pair. groups: the chosen material
    channels (decision 80), their choice per master put into `channels` ({stem: [groups]}) the same way; lo_groups
    and lo: LO and GI the same way (light-occlusion journal decision 16)."""
    what, needs_ao, full = {}, [], []
    channels = {} if channels is None else channels
    lo = {} if lo is None else lo
    for stem in stems:
        w, n = bake_choice([stem], want_ao, want_cm, False, denoise)
        c = channel_choice([stem], groups, False)
        g = lo_choice([stem], lo_groups, False)
        if w or n or c or g:
            what.update(w)
            needs_ao += n
            channels.update(c)
            lo.update(g)
        else:
            full.append(stem)
    w, n = bake_choice(full, want_ao, want_cm, True, denoise)
    what.update(w)
    channels.update(channel_choice(full, groups, True))
    lo.update(lo_choice(full, lo_groups, True))
    return what, needs_ao + n


LAYER_NAMES = dict(ao='AO', curv='Curvature', **core.CHANNEL_NAMES)


def regrade():
    """After a bake: the grades again from index.json, with the hashes of the last refresh."""
    folder = _state.get('folder')
    masters = read_index(folder, use_cache=False).get('masters', {}) if folder else {}
    for stem, item in _state['items'].items():
        if 'baked_from' in item:  # decision 77: One Instance's master, baked from the copy its entry names
            entry = masters.get(stem)
            if entry is None:
                item['baked_from'] = None
            elif 'instance' in entry:
                item['baked_from'] = entry['instance']
        item['grade'] = grade(item, masters.get(stem), folder)
        item['layout_changed'] = layout_changed(item, masters.get(stem), folder)  # hand-off 1
        want = item.get('want') or dict(curv_width=_state.get('curv_width', 0.0), dn=_state.get('dn_want'),
                                        lo=_state.get('lo_want'))  # hand-off 3a: the master's own values
        item['cm_grade'] = curv_grade(item, masters.get(stem), folder, want['curv_width'])
        item['dn_grade'] = dn_grade(item, masters.get(stem), folder, want['dn'])
        item['ch_grades'] = channel_grades(item, masters.get(stem), folder)
        item['nm_grade'] = normal_grade(item, masters.get(stem), folder)  # bake panel hand-off 6
        item['nm_layout_changed'] = normal_layout_changed(item, masters.get(stem), folder)  # decision 62
        item['lay_changed'] = layers_layout_changed(item, masters.get(stem), folder)  # hand-off 7, per layer
        if want.get('lo') is not None:  # light-occlusion journal decision 16
            item['lo_grades'] = lo_grades(item, masters.get(stem), folder, want['lo'])
    _state['sets'] = texture_set_rows(_state['items'], masters)


def texture_set_rows(items, masters):
    """{material name: dict(items, MISSING, MESH, SURROUNDINGS, UP_TO_DATE)} over the baked items' faces."""
    rows = {}
    for stem, item in items.items():
        for name in item['sets']:
            row = rows.setdefault(name, dict(items=[], MISSING=0, MESH=0, SHAPE=0, SURROUNDINGS=0, UP_TO_DATE=0,
                                             channels_only=True))
            row['items'].append(stem)
            if item.get('channels_only'):  # decision 110: a set of the material channels alone has no AO grades
                continue
            row['channels_only'] = False
            row[item['grade']] += 1
    return rows


def counts():
    c = {g: 0 for g in GRADES}
    for item in _state['items'].values():
        if item.get('channels_only'):  # decision 110: no AO
            continue
        c[item['grade']] += 1
    c['EXCLUDED'] = len(_state['excluded'])
    return c


def items_for_objects(objects):
    """The item stems of these objects (a shared mesh once)."""
    out = []
    for obj in objects:
        stem = _state['by_object'].get(obj.name)
        if stem and stem not in out:
            out.append(stem)
    return out


# ---------------------------------------------------------------------------------------------------------------------
# The bake in a second Blender
# ---------------------------------------------------------------------------------------------------------------------

SNAPSHOT = 'snapshot.blend'  # the current state the second Blender opens (in the bake folder)


def remove_snapshot(folder):
    """The snapshot (and a .blend1 Blender may have kept of an older one) removed, if there."""
    for name in (SNAPSHOT, SNAPSHOT + '1'):
        try:
            os.remove(os.path.join(folder, name))
        except OSError:
            pass


def write_snapshot(folder):
    """The open file's current state, unsaved changes included, written as a copy into the bake folder: the .blend
    on disk, its path and its unsaved state stay as they are; relative paths are remapped to the copy's folder.
    Returns its path."""
    remove_snapshot(folder)
    path = os.path.join(folder, SNAPSHOT)
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, check_existing=False, compress=False, relative_remap=True)
    return path


def make_job(context, stems, test_delay_s=0.0, tile_px=0, test_tile_delay_s=0.0, what=None, baker_window=False,
             channels=None, channel_objects=None, lo=None, folder=None, blend=False, resume=False):
    """The job file of a bake, and the snapshot of the current state the bake opens. what: {stem: (ao, cm, dn)}
    (decisions 55, 56), else the AO of each, with the curvature when CM is ticked. baker_window: FSS OptiX shows its
    window although the second Blender runs in the background (OptiX baker decision 28). channels: {stem: [groups]},
    the material channels to bake (decision 79), from the copy channel_objects names ({stem: object name}, a shared
    mesh's bake choice; else the master's object). folder: where the job, the snapshot and the masters go (the bake
    folder). blend (light-occlusion journal decision 70): a Blend Run's job: every item in the current frame, one
    pose, a shared mesh's selected copies (item['blend_copies']) averaged. resume (bake-panel journal decision 40): the
    job continues a paused one, whose master in the middle reads its kept tiles (pause_folder) when it is baked for
    the same."""
    scene = context.scene
    folder = folder or bake_folder()
    os.makedirs(folder, exist_ok=True)
    items = []
    for stem in stems:
        item = _state['items'][stem]
        posed = set(item.get('posed') or ())
        occ = [dict(name=n, skip_slots=skip_slots(bpy.data.objects[n]), posed=n in posed) for n in item['occluders']]
        job_item = dict(key=stem, kind=item['kind'], name=item['name'], object=item['object'], uv=item['uv'],
                        skip_slots=item['skip_slots'], tex_size=item['tex_size'], occluders=occ,
                        surround_hash=item['surround_hash'], mesh_hash=item['mesh_hash'], mover=item['mover'],
                        frame=item['frame'], occluder_mode=item.get('occluder_mode', 'SCENE'),
                        poses=item.get('poses'), pose_note=item.get('pose_note', ''),
                        ao_distance=item['ao_distance'], falloff=item.get('falloff', 0),
                        falloff_curve=item.get('falloff_curve') or 'LINEAR',
                        master_layout=item.get('master_layout') or 'AUTO',
                        layout=item.get('layout'),  # bake panel redesign hand-off 1
                        nm_layout=item.get('nm_layout'),  # decision 62: the Normal master's own layout
                        layouts=item.get('layouts'),  # hand-off 7: every layer's own
                        pose_combine=item.get('pose_combine') or 'AVERAGE')
        ao, cm, dn = (what or {}).get(stem, (True, bool(scene.fss_ao_bake.curvature), False))
        job_item.update(ao=bool(ao), cm=bool(cm), dn=bool(dn))
        first = bpy.data.objects.get(item['object'])
        src = None
        if (channels or {}).get(stem):  # decision 79
            job_item.update(channels=list(channels[stem]),
                            channel_object=(channel_objects or {}).get(stem) or item['object'])
            src = bpy.data.objects.get(job_item['channel_object']) or first
            if src is not None:  # decision 99: the Custom values of the object the channels come from
                job_item['custom_values'] = custom_values(src)
        # bake-panel redesign hand-off 3a, step 2: the item's own settings (its object's and mesh's values)
        job_item['settings'] = item_settings(scene, first, bpy.data.meshes.get(item['mesh']), source=src)
        if item.get('copies'):  # decision 47: a shared mesh's copies, each with its own surroundings
            job_item['combine'] = item['combine']
            job_item['copies'] = [dict(c, occluders=[dict(name=n, skip_slots=skip_slots(bpy.data.objects[n]),
                                                          posed=n in c['posed']) for n in c['occluders']])
                                  for c in item['copies']]
        if blend:  # decision 70: the current frame, the selected copies
            job_item.update(poses=None, pose_note='')
            if item.get('blend_copies') is not None:
                job_item['combine'] = 'AVERAGE'
                job_item['copies'] = [dict(c, occluders=[dict(name=n, skip_slots=skip_slots(bpy.data.objects[n]),
                                                              posed=n in c['posed']) for n in c['occluders']])
                                      for c in item['blend_copies']]
        items.append(job_item)
    items += lo_job_items(context, lo, blend=blend)  # light-occlusion journal decision 16: LO and GI after the rest
    source = write_snapshot(folder)
    job = dict(schema=core.SCHEMA, blend=bpy.data.filepath, source=source, folder=folder, settings=settings_dict(scene),
               items=items, created=time.strftime('%Y-%m-%d %H:%M:%S'), test_delay_s=float(test_delay_s),
               tile_px=int(tile_px), test_tile_delay_s=float(test_tile_delay_s), baker_window=bool(baker_window),
               pause_folder=pause_folder(), resume=bool(resume),
               layer_layouts=bool(core.LAYER_LAYOUTS))  # bake panel decision 62 (off: the tests' old rule)
    job.update(TEST_JOB)
    path = os.path.join(folder, 'job.json')
    core.write_json(path, job)  # light-occlusion journal decision 50: safe against a crash
    return path


def start_bake(job_path, hidden=False):
    """Starts the second Blender on the job's snapshot (the saved file for a job without one): hidden (decision 36:
    in the background, no window and no console, its output in runner.log) or with its window. Returns the process."""
    folder = os.path.dirname(job_path)
    with open(job_path, encoding='utf-8') as f:
        source = json.load(f).get('source') or bpy.data.filepath
    for name in ('status.json', 'cancel', 'pause'):
        try:
            os.remove(os.path.join(folder, name))
        except OSError:
            pass
    args = [bpy.app.binary_path, '--factory-startup']
    if hidden:
        args.append('-b')
    args += [source, '--python', RUNNER, '--', job_path]
    kw = {}
    if hidden:
        log = open(os.path.join(folder, 'runner.log'), 'w', encoding='utf-8')
        kw.update(stdout=log, stderr=subprocess.STDOUT)
        _run['log'] = log
        if os.name == 'nt':
            kw['creationflags'] = subprocess.CREATE_NO_WINDOW
    elif os.name == 'nt':
        kw['creationflags'] = subprocess.CREATE_NEW_CONSOLE
    proc = subprocess.Popen(args, cwd=folder, **kw)
    _run.update(proc=proc, folder=folder, job=job_path, started=time.time())
    return proc


def read_status(folder=None):
    folder = folder or _run.get('folder')
    if not folder:
        return None
    try:
        with open(os.path.join(folder, 'status.json'), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def running():
    proc = _run.get('proc')
    return proc is not None and proc.poll() is None


def cancel():
    folder = _run.get('folder')
    if folder:
        with open(os.path.join(folder, 'cancel'), 'w', encoding='utf-8') as f:
            f.write('cancel\n')


def pause_folder(folder=None):
    """Bake-panel journal decision 40: where a paused master's tiles wait for Resume (in the bake folder)."""
    return os.path.join(folder or bake_folder(), 'paused')  # not 'pause': the runner's Pause file


def pause():
    """Bake-panel journal decision 40: the runner stops after the current tile (FSS OptiX inside it), keeps the
    tiles of the master it bakes and quits."""
    folder = _run.get('folder')
    if folder:
        with open(os.path.join(folder, 'pause'), 'w', encoding='utf-8') as f:
            f.write('pause\n')


def drop_paused(folder=None):
    """The kept tiles of a paused master removed (its job cancelled, removed or started again)."""
    import shutil
    shutil.rmtree(pause_folder(folder), ignore_errors=True)


def finish_run():
    """After the second Blender ended: close its log, read index.json again and grade."""
    log = _run.get('log')
    if log is not None:
        log.close()
        _run['log'] = None
    _run['proc'] = None
    if _run.get('folder'):
        remove_snapshot(_run['folder'])
    regrade()
    return read_status()
