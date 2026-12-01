"""
FSS: fixes around the Khronos exporter's warnings and animation interpolation.

Warnings name their object
--------------------------
Some Khronos warnings do not say which object they are about, so they cannot be acted on:
- "Armature must be the parent of skinned mesh..." (tree.py, VExportTree.recursive_node_traverse)
- "Mesh <data name> is not valid, and may be exported wrongly" (nodes.py, names the export copy of the mesh data)
- "Baking animation because there are keyframes with different interpolation methods in one channel"
  (animation/fcurves/channels.py, needs_baking)
While one of those functions runs, the export log's warning() appends the object (with its action and channel for
needs_baking), unless the message already has the name in quotes; a mesh copy's name is replaced by its source's.
Nested calls name the innermost object.

Animations are written as LINEAR
--------------------------------
MSFS drops CUBICSPLINE channels (an animation made only of them fails to load), and STEP is unverified. Khronos writes
a channel whose keys are all Bezier as CUBICSPLINE and all Constant as STEP, judging by the first key only. Per
segment (a key and the next one):
- Linear, Bezier with both handles on the straight line between the keys, and Constant between two equal values give
  the same motion as Linear. A channel made only of such segments is written LINEAR with its keys, no tangents, and
  is not baked for mixing key types.
- A channel with a curved Bezier segment is baked (sampled per frame, written LINEAR), with a warning naming it.
- A Constant jump stays STEP, with a warning.
- Baking writes a channel whose value never changes (a filler for a node the animation does not move, or 2 equal
  keys) as STEP; it is written LINEAR, which plays the same (sampled object and bone samplers).
At the end of the export every sampler that is not LINEAR is logged with its animation, node and channel
(report_non_linear, called from gltf_hooks.Export.gather_gltf_extensions_hook).
"""

import contextlib

import bpy

# fss_blender_tools/merge.py: ORIGINAL_NAME_KEY, MERGED_FROM_KEY; multi_export sets ORIGINAL_NAME_KEY on duplicates
_ORIGINAL_NAME_KEY = "msfs_original_name"
_MERGED_FROM_KEY = "fss_merged_from"
# fss_blender_tools/lod_model.py: EMPTIED_KEY, on a LOD export mesh whose pieces were all dropped by size
_LOD_EMPTIED_KEY = "fss_lod_emptied"
_NO_PRIMITIVES = "Mesh '{}' has no primitives"
# Khronos joins two sentences without a separator
_SKIN_PARENT = "Armature must be the parent of skinned mesh"


# region Warnings name their object

def _object_label(obj, bone=None):
    """(name, label) for a node's Blender object or collection, or None."""
    if obj is None:
        return None
    if isinstance(obj, bpy.types.Collection):
        return obj.name, f"collection '{obj.name}'"
    original = obj.get(_ORIGINAL_NAME_KEY)
    name = original if isinstance(original, str) else obj.name
    label = f"object '{name}'"
    merged_from = obj.get(_MERGED_FROM_KEY)
    if isinstance(merged_from, str):
        label += f", merged from '{merged_from}'"
    if bone is not None:
        label += f", bone '{bone.name}'"
    return name, label


@contextlib.contextmanager
def _labelled(export_settings, named, renames=(), quiet=()):
    """named: (name, label) or None; renames: (old, new) text replacements, such as a mesh copy's name;
    quiet: messages starting with one of these are not logged."""
    log = export_settings.get("log") if named is not None else None
    if log is None:
        yield
        return
    labels = log.__dict__.setdefault("_fss_labels", [])
    if not labels:
        original = log.warning

        def warning(message, popup=False):
            message = str(message)
            if message.startswith(_SKIN_PARENT) and not message.startswith(_SKIN_PARENT + "."):
                message = f"{_SKIN_PARENT}. {message[len(_SKIN_PARENT):]}"
            if labels:
                (name, label), replacements, silenced = labels[-1]
                if message.startswith(silenced):
                    return
                for old, new in replacements:
                    message = message.replace(old, new)
                if f"'{name}'" not in message:
                    message = f"{message} ({label})"
            original(message, popup)

        log._fss_warning = original
        log.warning = warning
    labels.append((named, renames, tuple(quiet)))
    try:
        yield
    finally:
        labels.pop()
        if not labels:
            log.warning = log._fss_warning
            del log._fss_warning


def _gather_node(vnode, export_settings):
    obj = vnode.blender_object or getattr(vnode, "original_object", None)
    renames = quiet = ()
    data = getattr(obj, "data", None)
    if isinstance(data, bpy.types.Mesh):
        source = data.get(_ORIGINAL_NAME_KEY)
        if isinstance(source, str) and source != data.name:
            renames = ((f"Mesh {data.name} ", f"Mesh {source} "), (f"Mesh '{data.name}' ", f"Mesh '{source}' "))
        # The LOD report lists these objects as emptied by size
        if data.get(_LOD_EMPTIED_KEY):
            quiet = (_NO_PRIMITIVES.format(data.name),)
    with _labelled(export_settings, _object_label(obj, getattr(vnode, "blender_bone", None)), renames, quiet):
        return _originals["gather_node"](vnode, export_settings)


def _recursive_node_traverse(self, blender_object, blender_bone, *args, **kwargs):
    with _labelled(self.export_settings, _object_label(blender_object, blender_bone)):
        return _originals["recursive_node_traverse"](self, blender_object, blender_bone, *args, **kwargs)

# endregion


# region Animations are written as LINEAR

def _segment_is_linear(key, following):
    """Whether the segment from key to following moves as a Linear one would."""
    if key.interpolation == "LINEAR":
        return True
    (t0, v0), (t1, v1) = key.co, following.co
    tolerance = 1e-5 * max(1.0, abs(v0), abs(v1))
    if key.interpolation == "CONSTANT":
        return abs(v1 - v0) <= tolerance
    if key.interpolation != "BEZIER" or t1 <= t0:
        return False
    slope = (v1 - v0) / (t1 - t0)
    return all(abs(v - (v0 + slope * (t - t0))) <= tolerance for t, v in (key.handle_right, following.handle_left))


def _segments(fcurve):
    keys = fcurve.keyframe_points
    return [(keys[i], keys[i + 1]) for i in range(len(keys) - 1)]


def _plain(channels):
    """The F-curves of a channel when no F-curve modifier changes them (else Khronos's own handling is kept)."""
    fcurves = [c for c in channels if c is not None]
    if not fcurves or any(len(c.modifiers) for c in fcurves):
        return None
    return fcurves


def _is_linear(channels):
    fcurves = _plain(channels)
    return fcurves is not None and all(_segment_is_linear(*s) for c in fcurves for s in _segments(c))


def _has_curved_bezier(channels):
    fcurves = _plain(channels)
    return fcurves is not None and any(
        key.interpolation == "BEZIER" and not _segment_is_linear(key, following)
        for c in fcurves for key, following in _segments(c))


def _has_step(channels):
    fcurves = _plain(channels)
    return fcurves is not None and any(
        key.interpolation == "CONSTANT" and not _segment_is_linear(key, following)
        for c in fcurves for key, following in _segments(c))


class _LinearKey:
    """A key that reads as Linear, for needs_baking's interpolation checks."""
    interpolation = "LINEAR"

    def __init__(self, key):
        self._key = key

    def __getattr__(self, name):
        return getattr(self._key, name)


class _LinearChannel:
    """An F-curve whose keys read as Linear; everything else is the F-curve's."""

    def __init__(self, fcurve):
        self._fcurve = fcurve
        self.keyframe_points = [_LinearKey(key) for key in fcurve.keyframe_points]

    def __getattr__(self, name):
        return getattr(self._fcurve, name)


def _channel_label(obj_uuid, channels, export_settings):
    vtree = export_settings.get("vtree")
    node = vtree.nodes.get(obj_uuid) if vtree is not None else None
    named = _object_label(node.blender_object) if node is not None else None
    fcurve = next((c for c in channels if c is not None), None)
    if named is not None and fcurve is not None:
        named = (named[0], f"{named[1]}, action '{fcurve.id_data.name}', {fcurve.data_path}")
    return named


def _needs_baking(obj_uuid, channels, export_settings):
    with _labelled(export_settings, _channel_label(obj_uuid, channels, export_settings)):
        if _is_linear(channels):
            linear = tuple(_LinearChannel(c) if c is not None else None for c in channels)
            return _originals["needs_baking"](obj_uuid, linear, export_settings)
        if _originals["needs_baking"](obj_uuid, channels, export_settings):
            return True
        if _has_curved_bezier(channels):
            export_settings["log"].warning(
                "Baking curved Bezier keys: MSFS does not play CUBICSPLINE (set the keys to Linear if no curve is meant)")
            return True
        if _has_step(channels):
            export_settings["log"].warning(
                "Constant keys written as STEP: not verified to play in MSFS")
        return False


def _gather_interpolation(channel_group, export_settings):
    if _is_linear(channel_group):
        return "LINEAR"
    return _originals["fcurve_interpolation"](channel_group, export_settings)


def _gather_fcurve_keyframes(obj_uuid, channel_group, *args, **kwargs):
    keyframes = _originals["fcurve_keyframes"](obj_uuid, channel_group, *args, **kwargs)
    if keyframes and _is_linear(channel_group):
        for keyframe in keyframes:
            keyframe._Keyframe__in_tangent = None
            keyframe._Keyframe__out_tangent = None
    return keyframes


def _holds_one_value(keyframes):
    values = [list(keyframe.value) for keyframe in keyframes]
    return all(
        all(abs(a - b) <= 1e-6 * max(1.0, abs(a)) for a, b in zip(values[0], value)) for value in values[1:])


def _sampled_interpolation(key):
    """Baked channels: Khronos writes one that never changes (a filler, or 2 equal keys) as STEP; LINEAR is the same."""
    def wrapper(node_channel_is_animated, node_channel_interpolation, keyframes, export_settings):
        result = _originals[key](node_channel_is_animated, node_channel_interpolation, keyframes, export_settings)
        if result == "STEP" and _holds_one_value(keyframes):
            return "LINEAR"
        return result
    wrapper.__name__ = f"_{key}"
    return wrapper


_object_interpolation = _sampled_interpolation("object_interpolation")
_bone_interpolation = _sampled_interpolation("bone_interpolation")


def report_non_linear(gltf, export_settings):
    """Log every animation sampler of the finished glTF that is not LINEAR, one line per animation."""
    log = export_settings.get("log")
    if log is None:
        return
    nodes = gltf.nodes or []
    for animation in gltf.animations or []:
        found = []
        for channel in animation.channels or []:
            sampler = channel.sampler
            if isinstance(sampler, int):
                sampler = animation.samplers[sampler]
            if sampler.interpolation in (None, "LINEAR"):
                continue
            node = channel.target.node
            if isinstance(node, int):
                node = nodes[node] if node < len(nodes) else None
            name = getattr(node, "name", None) or "(extension)"
            found.append(f"{name} {channel.target.path} {sampler.interpolation}")
        if found:
            log.warning(f"Animation '{animation.name}' has channels MSFS may not play: {', '.join(found)}")

# endregion


# Each wrapped function's original is kept on its owner (module or class), not in this module: an add-on reload
# re-runs this module, and other patches (gltf_exporter_patches.msfs_recursive_node_traverse) may wrap ours and stay
# installed after unregister, so a module-level copy could end up pointing at a wrapper that calls back into ours.
_ORIGINAL_PREFIX = "_fss_export_fixes_original_"
_MARK = "_fss_export_fixes"


def _targets():
    """(key, owner, attribute, wrapper) for each wrapped Khronos function."""
    from io_scene_gltf2.blender.exp import nodes
    from io_scene_gltf2.blender.exp.animation.fcurves import channels, sampler
    from io_scene_gltf2.blender.exp.animation.sampled.armature import sampler as bone_sampler
    from io_scene_gltf2.blender.exp.animation.sampled.object import sampler as object_sampler
    from io_scene_gltf2.blender.exp.tree import VExportTree
    return (
        ("gather_node", nodes, "gather_node", _gather_node),
        ("recursive_node_traverse", VExportTree, "recursive_node_traverse", _recursive_node_traverse),
        ("needs_baking", channels, "needs_baking", _needs_baking),
        ("fcurve_interpolation", sampler, "__gather_interpolation", _gather_interpolation),
        ("fcurve_keyframes", sampler, "gather_fcurve_keyframes", _gather_fcurve_keyframes),
        ("object_interpolation", object_sampler, "__gather_interpolation", _object_interpolation),
        ("bone_interpolation", bone_sampler, "__gather_interpolation", _bone_interpolation),
    )


class _Originals:
    """_originals[key]: the function our wrapper calls."""

    def __getitem__(self, key):
        return getattr(_owners[key], _ORIGINAL_PREFIX + key)


_originals = _Originals()
_owners = {}


def register():
    if bpy.app.version < (4, 5, 0):
        return
    for key, owner, attribute, wrapper in _targets():
        _owners[key] = owner
        setattr(wrapper, _MARK, True)
        stored = _ORIGINAL_PREFIX + key
        current = getattr(owner, attribute)
        if getattr(owner, stored, None) is None:
            setattr(owner, stored, current)
            setattr(owner, attribute, wrapper)
        elif getattr(current, _MARK, False):
            # A reload: replace our previous wrapper, keep the original it called
            setattr(owner, attribute, wrapper)
        # Otherwise another patch wraps ours and calls it: it stays, and calls the current code through _owners


def unregister():
    for key, owner, attribute, _wrapper in _targets():
        stored = _ORIGINAL_PREFIX + key
        if getattr(owner, stored, None) is not None and getattr(getattr(owner, attribute), _MARK, False):
            setattr(owner, attribute, getattr(owner, stored))
            delattr(owner, stored)
