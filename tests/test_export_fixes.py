"""Exporter fixes (io_scene_gltf2_msfs_fss/io/exp/gltf_export_fixes.py):
- Khronos warnings name their object: a mesh that fails validate() (named by its source mesh, not the export copy), a
  skinned mesh not parented to its armature, mixed interpolation in one channel.
- Animations are written LINEAR: Bezier keys that move as Linear ones (constant values keyed with LocRotScale) keep
  their keys as LINEAR; curved Bezier keys are baked to LINEAR with a named warning; Constant jumps stay STEP with a
  warning; baked channels that never change are LINEAR, not STEP; the end of the export lists every channel that is
  not LINEAR.

To run:
G:\\e-jets-e2\\tools\\blender\\blender.exe -b --factory-startup --python tests/test_export_fixes.py
"""

import json
import logging
import math
import shutil
import sys
from pathlib import Path

import addon_utils
import bmesh
import bpy

REPO_ROOT = Path(__file__).resolve().parents[1]
ADDONS = ('io_scene_gltf2_msfs_fss',)

# The portable Blender enables its deployed addons_core copies at startup: disable and purge them, then import the
# repository modules first, so addon_utils enables those
for name in reversed(ADDONS):
    if addon_utils.check(name)[1]:
        addon_utils.disable(name)
    for mod in list(sys.modules.keys()):
        if mod == name or mod.startswith(name + '.'):
            del sys.modules[mod]
repo_root_str = str(REPO_ROOT)
while repo_root_str in sys.path:
    sys.path.remove(repo_root_str)
sys.path.insert(0, repo_root_str)

import io_scene_gltf2_msfs_fss  # noqa: E402,F401
from io_scene_gltf2_msfs_fss.io.exp import gltf_export_fixes  # noqa: E402

for name in ADDONS:
    addon_utils.enable(name, default_set=True)
    assert Path(sys.modules[name].__file__).resolve().is_relative_to(REPO_ROOT), sys.modules[name].__file__

SCRATCH_DIR = REPO_ROOT / 'tests' / '_work' / 'export_fixes_scratch'


class Collect(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.messages = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def link(obj, parent=None):
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = parent
    return obj


def new_cube(name, parent=None):
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=0.1)
    bm.to_mesh(mesh)
    bm.free()
    return link(bpy.data.objects.new(name, mesh), parent)


def fcurves(obj):
    from bpy_extras.anim_utils import action_get_channelbag_for_slot
    return action_get_channelbag_for_slot(obj.animation_data.action, obj.animation_data.action_slot).fcurves


def keyed(name, action, frames, values, path="location"):
    """An empty keyed with LocRotScale (Blender's I), all keys Bezier; values[i] sets `path` at frames[i]."""
    obj = link(bpy.data.objects.new(name, None))
    for frame, value in zip(frames, values):
        setattr(obj, path, value)
        obj.keyframe_insert("location", frame=frame)
        obj.keyframe_insert("rotation_euler", frame=frame)
        obj.keyframe_insert("scale", frame=frame)
    obj.animation_data.action.name = action
    return obj


def set_interpolation(obj, interpolation, path=None, index=None):
    for fcurve in fcurves(obj):
        if (path is None or fcurve.data_path == path) and (index is None or fcurve.array_index == index):
            for key in fcurve.keyframe_points:
                key.interpolation = interpolation
            fcurve.update()


def build_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, 100

    # validate() removes an edge from a vertex to itself; the mesh is an export copy of 'BAD_SOURCE_Mesh'
    bad = new_cube("BAD")
    bad.data.edges.add(1)
    bad.data.edges[-1].vertices = (0, 0)
    bad.data["msfs_original_name"] = "BAD_SOURCE_Mesh"

    # Meshes without faces, export copies: one emptied by the LOD export (silent), one not (named after its source)
    for name, emptied in (("EMPTIED", True), ("HOLLOW", False)):
        mesh = bpy.data.meshes.new(f"{name}_COPY")
        mesh["msfs_original_name"] = f"{name}_SOURCE_Mesh"
        if emptied:
            mesh["fss_lod_emptied"] = True
        link(bpy.data.objects.new(name, mesh))

    # Skinned mesh under an empty instead of its armature
    armature = link(bpy.data.objects.new("ARM", bpy.data.armatures.new("ARM_Data")))
    skinned = new_cube("SKINNED", link(bpy.data.objects.new("HOLDER", None)))
    skinned.modifiers.new("Armature", 'ARMATURE').object = armature

    # Knob: rotation set to Linear, location and scale left Bezier with values that never change
    knob = keyed("KNOB", "KNOB_ACTION", (1, 100), ((0, 0, 0), (0, 0, math.radians(90))), "rotation_euler")
    set_interpolation(knob, 'LINEAR', "rotation_euler")

    # Cover: eased Bezier rotation (curved), its location and scale constant
    keyed("COVER", "COVER_ACTION", (1, 100), ((0, 0, 0), (math.radians(89), 0, 0)), "rotation_euler")

    # Location X Linear and moving, Y and Z Bezier and constant: one channel mixing key types, moving as Linear
    mixed_straight = keyed("MIXED_STRAIGHT", "MIXED_STRAIGHT_ACTION", (1, 100), ((0, 0, 0), (1, 0, 0)))
    set_interpolation(mixed_straight, 'LINEAR', "location", 0)

    # Location X Linear, Y Bezier and moving: mixed key types with a curve, Khronos bakes it
    mixed_curved = keyed("MIXED_CURVED", "MIXED_CURVED_ACTION", (1, 100), ((0, 0, 0), (1, 1, 0)))
    set_interpolation(mixed_curved, 'LINEAR', "location", 0)

    # Location X jumps with Constant keys; rotation and scale Constant and unchanged
    stepper = keyed("STEPPER", "STEPPER_ACTION", (1, 100), ((0, 0, 0), (1, 0, 0)))
    set_interpolation(stepper, 'CONSTANT')


def export():
    shutil.rmtree(SCRATCH_DIR, ignore_errors=True)
    SCRATCH_DIR.mkdir(parents=True)
    handler = Collect()
    logger = logging.getLogger('glTFImporter')
    logger.addHandler(handler)
    path = SCRATCH_DIR / "scene.gltf"
    try:
        bpy.ops.export_scene.gltf(filepath=str(path), export_format='GLTF_SEPARATE', export_force_sampling=False,
                                  export_animation_mode='ACTIONS', export_frame_range=False)
    finally:
        logger.removeHandler(handler)
    return handler.messages, json.loads(path.read_text(encoding="utf-8"))


def find(messages, *texts):
    found = [m for m in messages if all(t in m for t in texts)]
    assert found, f"no warning with {texts!r} in:\n" + "\n".join(messages)
    return found


def channels(gltf, animation):
    """{(node name, path): (interpolation, key count)} of one animation."""
    anim = next((a for a in gltf["animations"] if a["name"] == animation), None)
    assert anim is not None, [a["name"] for a in gltf["animations"]]
    result = {}
    for channel in anim["channels"]:
        sampler = anim["samplers"][channel["sampler"]]
        node = gltf["nodes"][channel["target"]["node"]]["name"]
        result[(node, channel["target"]["path"])] = (
            sampler["interpolation"], gltf["accessors"][sampler["input"]]["count"])
    return result


def test_export():
    build_scene()
    messages, gltf = export()
    for line in messages:
        print("LOG", line)

    # Warnings name their object
    mesh = find(messages, "is not valid, and may be exported wrongly")
    assert any("Mesh BAD_SOURCE_Mesh " in m and "(object 'BAD')" in m for m in mesh), mesh
    skin = find(messages, "Armature must be the parent of skinned mesh. Armature is selected by its name")
    assert all("(object 'SKINNED')" in m for m in skin), skin
    find(messages, "different interpolation methods in one channel",
         "(object 'MIXED_CURVED', action 'MIXED_CURVED_ACTION', location)")
    hollow = find(messages, "has no primitives")
    assert hollow == ["Mesh 'HOLLOW_SOURCE_Mesh' has no primitives and will be omitted. (object 'HOLLOW')"], hollow
    print("names: OK")

    # Knob: Bezier location and scale that never change are LINEAR with their 2 keys
    knob = channels(gltf, "KNOB_ACTION")
    assert set(knob.values()) == {("LINEAR", 2)}, knob
    assert not [m for m in messages if "'KNOB'" in m], messages

    # Cover: the curved rotation is baked to LINEAR (one key per frame), named; location and scale stay 2 keys
    cover = channels(gltf, "COVER_ACTION")
    assert cover[("COVER", "rotation")][0] == "LINEAR" and cover[("COVER", "rotation")][1] > 2, cover
    find(messages, "Baking curved Bezier keys", "(object 'COVER', action 'COVER_ACTION', rotation_euler)")
    assert all(interpolation == "LINEAR" for interpolation, _count in cover.values()), cover

    # Mixed key types that move as Linear: LINEAR with the authored keys, not baked
    mixed = channels(gltf, "MIXED_STRAIGHT_ACTION")
    assert set(mixed.values()) == {("LINEAR", 2)}, mixed
    assert not [m for m in messages if "'MIXED_STRAIGHT'" in m], messages

    # Mixed with a curve: baked by Khronos, LINEAR
    curved = channels(gltf, "MIXED_CURVED_ACTION")
    assert curved[("MIXED_CURVED", "translation")][1] > 2, curved

    # Constant jump: STEP, warned; unchanged Constant rotation and scale are LINEAR
    stepper = channels(gltf, "STEPPER_ACTION")
    assert stepper[("STEPPER", "translation")][0] == "STEP", stepper
    assert stepper[("STEPPER", "rotation")][0] == "LINEAR" and stepper[("STEPPER", "scale")][0] == "LINEAR", stepper
    find(messages, "Constant keys written as STEP", "(object 'STEPPER', action 'STEPPER_ACTION', location)")

    # End of export: every channel not LINEAR is listed, and only those
    report = [m for m in messages if "has channels MSFS may not play" in m]
    assert len(report) == 1 and "'STEPPER_ACTION'" in report[0] and "STEPPER translation STEP" in report[0], report
    no_cubic = [(a["name"], s["interpolation"]) for a in gltf["animations"] for s in a["samplers"]
                if s["interpolation"] == "CUBICSPLINE"]
    assert not no_cubic, no_cubic
    for m in messages:
        assert m.count(" (object '") <= 1, m
    print("animation: OK")


class FakeKey:
    def __init__(self, value):
        self.value = value


def test_sampled_step():
    """Baked channels that never change are LINEAR; a baked jump stays STEP."""
    from io_scene_gltf2.blender.exp.animation.sampled.armature import sampler as bone_sampler
    from io_scene_gltf2.blender.exp.animation.sampled.object import sampler as object_sampler
    settings = {'gltf_sampling_interpolation_fallback': 'LINEAR'}
    same = [FakeKey((1.0, 1.0, 1.0)), FakeKey((1.0, 1.0, 1.0))]
    moving = [FakeKey((0.0, 0.0, 0.0)), FakeKey((1.0, 0.0, 0.0))]
    jumps = [FakeKey((0.0,)), FakeKey((0.0,)), FakeKey((1.0,))]
    for module in (object_sampler, bone_sampler):
        interpolation = getattr(module, "__gather_interpolation")
        assert interpolation(False, "LINEAR", same, settings) == "LINEAR"  # filler for a node not animated
        assert interpolation(True, "LINEAR", same, settings) == "LINEAR"  # 2 equal keys
        assert interpolation(False, "LINEAR", same[:1], settings) == "LINEAR"  # 1 key
        assert interpolation(False, "LINEAR", moving, settings) == "STEP"  # not animated, yet changes: kept
        assert interpolation(True, "STEP", jumps, settings) == "STEP"  # Constant jump: kept
    print("sampled step: OK")


def test_unregister_restores():
    targets = [(owner, attribute) for _key, owner, attribute, _wrapper in gltf_export_fixes._targets()]
    # gltf_exporter_patches wraps recursive_node_traverse after us and stays installed: ours stays below it
    ours = {(owner, attribute): getattr(owner, attribute) for owner, attribute in targets
            if getattr(getattr(owner, attribute), "_fss_export_fixes", False)}
    assert len(ours) >= len(targets) - 1, ours
    gltf_export_fixes.unregister()
    assert all(getattr(owner, attribute) is not wrapper for (owner, attribute), wrapper in ours.items())
    gltf_export_fixes.register()
    assert all(getattr(owner, attribute) is wrapper for (owner, attribute), wrapper in ours.items())
    # A reload re-runs the module: registering again keeps one wrapper per function, no loop
    import importlib
    importlib.reload(gltf_export_fixes)
    gltf_export_fixes.register()
    for owner, attribute in ours:
        assert getattr(getattr(owner, attribute), "_fss_export_fixes", False), attribute
    test_export()
    test_sampled_step()
    print("unregister: OK")


if __name__ == "__main__":
    test_export()
    test_sampled_step()
    test_unregister_restores()
    print("ALL PASSED")
