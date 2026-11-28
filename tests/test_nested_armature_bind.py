"""Skinned armature below an animated bone (FSS patch over the Khronos exporter, `gltf_exporter_patches`: inverse bind
matrices from the tree's rest armature world, and no posed-to-rest delta on bones). The scene copies the E2 yoke
checklist rig: CHILD_ARM sits under a pivot under an empty parented to the bone Roll of PARENT_ARM, which is posed
(37 deg) at the export frame by an NLA track. Exported through the MSFS 2024 multi-exporter, every skinned mesh must
have jointWorld x IBM = I at the exported rest pose (what MSFS and Glider deform against), and an object parented to a
bone of CHILD_ARM must sit at its Blender rest-pose position. TOP_ARM (not nested) is the control. With the patch off,
the nested skin and the object show the bug.

To run:
G:\\e-jets-e2\\tools\\blender\\blender.exe -b --factory-startup --python tests/test_nested_armature_bind.py
"""

import json
import math
import shutil
import sys
from pathlib import Path

import addon_utils
import bpy
import numpy as np
from mathutils import Matrix

REPO_ROOT = Path(__file__).resolve().parents[1]
ADDON = 'io_scene_gltf2_msfs_fss'

# The portable Blender enables its deployed addons_core copy at startup: disable and purge it, then import the
# repository's module first, so addon_utils enables that one
if addon_utils.check(ADDON)[1]:
    addon_utils.disable(ADDON)
for mod in list(sys.modules.keys()):
    if mod == ADDON or mod.startswith(ADDON + '.'):
        del sys.modules[mod]
repo_root_str = str(REPO_ROOT)
while repo_root_str in sys.path:
    sys.path.remove(repo_root_str)
sys.path.insert(0, repo_root_str)

import io_scene_gltf2_msfs_fss  # noqa: E402,F401

addon_utils.enable(ADDON, default_set=True)
assert Path(sys.modules[ADDON].__file__).resolve().is_relative_to(REPO_ROOT), sys.modules[ADDON].__file__

from io_scene_gltf2_msfs_fss.io.exp import export_settings, gltf_exporter_patches  # noqa: E402

SCRATCH_DIR = REPO_ROOT / 'tests' / '_work' / 'nested_armature_scratch'
TOLERANCE = 1e-4
# Blender Z-up to glTF Y-up
Y_UP = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print('PASS:', message)


def new_object(name, data, collection, parent=None, parent_bone=None):
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    if parent is not None:
        obj.parent = parent
        if parent_bone is not None:
            obj.parent_type = 'BONE'
            obj.parent_bone = parent_bone
    return obj


def place(obj, matrix):
    bpy.context.view_layer.update()
    obj.matrix_world = matrix
    bpy.context.view_layer.update()


def armature(name, bones, collection, parent=None):
    obj = new_object(name, bpy.data.armatures.new(name), collection, parent)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode='EDIT')
    for bone_name, head, tail, bone_parent in bones:
        edit_bone = obj.data.edit_bones.new(bone_name)
        edit_bone.head = head
        edit_bone.tail = tail
        if bone_parent:
            edit_bone.parent = obj.data.edit_bones[bone_parent]
            edit_bone.use_connect = True
    bpy.ops.object.mode_set(mode='OBJECT')
    return obj


def skinned_strip(name, arm, bone_names, collection):
    # a strip along +X in the armature's space, one vertex group per bone (bones are 0.5 long along +X)
    verts, faces = [], []
    for i in range(len(bone_names) * 2 + 1):
        verts += [(i * 0.25, -0.1, 0.0), (i * 0.25, 0.1, 0.0)]
        if i:
            faces.append((2 * i - 2, 2 * i - 1, 2 * i + 1, 2 * i))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    obj = new_object(name, mesh, collection, arm)
    obj.matrix_parent_inverse = Matrix.Identity(4)
    groups = [obj.vertex_groups.new(name=b) for b in bone_names]
    for v in range(len(verts)):
        i = v // 2
        k = min(i // 2, len(bone_names) - 1)
        groups[k].add([v], 1.0, 'REPLACE')
    obj.modifiers.new('Armature', 'ARMATURE').object = arm
    return obj


def keyframe_roll(arm, bone_name, angles):
    pose_bone = arm.pose.bones[bone_name]
    pose_bone.rotation_mode = 'XYZ'
    for frame, degrees in angles:
        pose_bone.rotation_euler = (0.0, math.radians(degrees), 0.0)
        pose_bone.keyframe_insert('rotation_euler', frame=frame)
    action = arm.animation_data.action
    track = arm.animation_data.nla_tracks.new()
    track.strips.new(action.name, int(action.frame_range[0]), action)
    arm.animation_data.action = None


def build():
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    scene.msfs_fss_export_target = 'MSFS2024'
    collection = bpy.data.collections.new('FSS_EXPORT_MSFS2024')
    scene.collection.children.link(collection)

    parent_arm = armature('PARENT_ARM', [('Roll', (0, 0, 0), (0, 0.3, 0), None)], collection)
    place(parent_arm, Matrix.Translation((0.4, 1.5, 0.9)))
    keyframe_roll(parent_arm, 'Roll', [(0, 37.0), (20, -37.0)])
    child_bones = [('Root', (0, 0, 0), (0.5, 0, 0), None), ('Mid', (0.5, 0, 0), (1.0, 0, 0), 'Root'),
                   ('Tip', (1.0, 0, 0), (1.5, 0, 0), 'Mid')]

    empty = new_object('EMPTY_ON_BONE', None, collection, parent_arm, 'Roll')
    place(empty, Matrix.Translation((0.5, 1.6, 1.1)))
    pivot = new_object('PIVOT', None, collection, empty)
    place(pivot, Matrix.Translation((0.55, 1.6, 1.15)) @ Matrix.Rotation(math.radians(20), 4, 'X'))
    child_arm = armature('CHILD_ARM', child_bones, collection, pivot)
    place(child_arm, Matrix.Translation((0.6, 1.7, 1.2)) @ Matrix.Rotation(math.radians(30), 4, 'Z'))
    keyframe_roll(child_arm, 'Mid', [(0, 25.0), (20, 90.0)])
    nested_skin = skinned_strip('NESTED_SKIN', child_arm, ['Root', 'Mid', 'Tip'], collection)
    nested_skin.matrix_parent_inverse = Matrix.Rotation(math.radians(15), 4, 'Z') @ Matrix.Translation((0.1, 0.05, 0))
    tag = new_object('TAG_ON_CHILD_BONE', None, collection, child_arm, 'Mid')
    place(tag, Matrix.Translation((1.2, 1.9, 1.3)))

    top_arm = armature('TOP_ARM', child_bones, collection)
    place(top_arm, Matrix.Translation((-1.0, 0.5, 0.2)))
    keyframe_roll(top_arm, 'Mid', [(0, 30.0), (20, 90.0)])
    skinned_strip('TOP_SKIN', top_arm, ['Root', 'Mid', 'Tip'], collection)

    scene.frame_start = 0
    scene.frame_end = 20
    scene.frame_set(0)

    # rest-pose worlds the export must give the tag and the nested skinned mesh node
    for arm in (parent_arm, child_arm, top_arm):
        arm.data.pose_position = 'REST'
    bpy.context.view_layer.update()
    rest = {o.name: np.array(Y_UP @ o.matrix_world @ Y_UP.inverted()) for o in (tag, nested_skin)}
    for arm in (parent_arm, child_arm, top_arm):
        arm.data.pose_position = 'POSE'
    bpy.context.view_layer.update()
    check(abs(parent_arm.pose.bones['Roll'].matrix.to_euler().y - math.radians(37.0)) < 1e-3,
          'PARENT_ARM is posed (Roll 37 deg) at the export frame')
    check(abs(child_arm.pose.bones['Mid'].rotation_euler.y - math.radians(25.0)) < 1e-3,
          'CHILD_ARM is posed (Mid 25 deg) at the export frame')
    return collection, rest


def export_multi(out_dir):
    collection, rest = build()
    scene = bpy.context.scene
    scene.msfs_background_export = False
    scene.msfs_export_mode = 'PRESETS'
    export_settings.init_setting_presets(scene)
    settings = export_settings.get_active_export_settings(scene)
    settings.enable_msfs_extension = True
    settings.generate_texturelib = False
    settings.export_apply = True
    settings.export_keep_originals = False
    settings.export_texture_dir = ''
    for existing in scene.msfs_multi_exporter_presets:
        existing.enabled = False
    preset = scene.msfs_multi_exporter_presets.add()
    preset.preset_name = 'nested'
    preset.folder_path = str(out_dir)
    preset.enabled = True
    layer = preset.layers.add()
    layer.collection = collection
    layer.enabled = True
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True)
    bpy.ops.msfs2024.multi_export_gltf(export_mode='PRESETS')
    return next(out_dir.glob('*.gltf')), rest


def local_matrix(node):
    if 'matrix' in node:
        return np.array(node['matrix']).reshape(4, 4).T
    t = node.get('translation', [0, 0, 0])
    x, y, z, w = node.get('rotation', [0, 0, 0, 1])
    s = node.get('scale', [1, 1, 1])
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    m = np.eye(4)
    m[:3, :3] = r * np.array(s)
    m[:3, 3] = t
    return m


def read_result(path):
    """Per skinned mesh node name: max |jointWorld x IBM - I|; per node name: world matrix."""
    gltf = json.loads(path.read_text(encoding='utf8'))
    buffers = [(path.parent / b['uri']).read_bytes() for b in gltf['buffers']]
    nodes = gltf['nodes']
    world = {}

    def walk(index, parent):
        world[index] = parent @ local_matrix(nodes[index])
        for child in nodes[index].get('children', []):
            walk(child, world[index])

    for root in gltf['scenes'][gltf.get('scene', 0)]['nodes']:
        walk(root, np.eye(4))
    errors = {}
    for index, node in enumerate(nodes):
        if 'skin' not in node or 'mesh' not in node:
            continue
        skin = gltf['skins'][node['skin']]
        accessor = gltf['accessors'][skin['inverseBindMatrices']]
        view = gltf['bufferViews'][accessor['bufferView']]
        ibm = np.frombuffer(buffers[view['buffer']], dtype='<f4', count=16 * accessor['count'],
                            offset=view.get('byteOffset', 0) + accessor.get('byteOffset', 0))
        ibm = ibm.reshape(-1, 4, 4).transpose(0, 2, 1)
        errors[node['name']] = max(np.abs(world[j] @ ibm[k] - np.eye(4)).max() for k, j in enumerate(skin['joints']))
    return errors, {node.get('name'): world[i] for i, node in enumerate(nodes) if i in world}


def test_patches_installed():
    check(gltf_exporter_patches._original_gather_inverse_bind_matrices is not None
          and getattr(gltf_exporter_patches._skins, '__gather_inverse_bind_matrices')
          is gltf_exporter_patches.msfs_gather_inverse_bind_matrices,
          'the inverse bind matrix patch is installed at register')
    tree = gltf_exporter_patches._tree_class
    check(getattr(tree, '_fss_original_recursive_node_traverse', None) is not None
          and getattr(tree, '_fss_nested_armature_patch', False) is True,
          'the tree traverse patch is installed and on at register')
    utils = gltf_exporter_patches._node_utils
    check(utils is not None and utils.gather_gltf2_node_transform is gltf_exporter_patches.msfs_gather_gltf2_node_transform,
          'the skinned node transform patch is installed at register')


def test_multi_exporter():
    path, rest = export_multi(SCRATCH_DIR / 'multi')
    errors, world = read_result(path)
    print('|jointWorld x IBM - I|:', errors)
    check(set(errors) == {'NESTED_SKIN', 'TOP_SKIN'}, f'both skinned meshes exported ({sorted(errors)})')
    check(errors['NESTED_SKIN'] < TOLERANCE, 'NESTED_SKIN: jointWorld x IBM = I at the exported rest pose')
    check(errors['TOP_SKIN'] < TOLERANCE, 'TOP_SKIN (control): jointWorld x IBM = I at the exported rest pose')
    offset = np.abs(world['TAG_ON_CHILD_BONE'][:3, 3] - rest['TAG_ON_CHILD_BONE'][:3, 3]).max()
    check(offset < TOLERANCE, f'TAG_ON_CHILD_BONE sits at its rest-pose position (off by {offset:.6f})')
    offset = np.abs(world['NESTED_SKIN'] - rest['NESTED_SKIN']).max()
    check(offset < TOLERANCE, f'NESTED_SKIN node has its rest-pose world, so MSFS places the mesh as Blender '
                              f'(off by {offset:.6f})')


def test_without_patch_shows_bug():
    skins = gltf_exporter_patches._skins
    tree = gltf_exporter_patches._tree_class
    setattr(skins, '__gather_inverse_bind_matrices', gltf_exporter_patches._original_gather_inverse_bind_matrices)
    tree._fss_nested_armature_patch = False
    utils = gltf_exporter_patches._node_utils
    utils.gather_gltf2_node_transform = staticmethod(gltf_exporter_patches._original_gather_gltf2_node_transform)
    try:
        path, rest = export_multi(SCRATCH_DIR / 'multi_unpatched')
    finally:
        setattr(skins, '__gather_inverse_bind_matrices', gltf_exporter_patches.msfs_gather_inverse_bind_matrices)
        tree._fss_nested_armature_patch = True
        utils.gather_gltf2_node_transform = staticmethod(gltf_exporter_patches.msfs_gather_gltf2_node_transform)
    errors, world = read_result(path)
    print('without the patch, |jointWorld x IBM - I|:', errors)
    check(errors['NESTED_SKIN'] > 0.01, f'without the patch NESTED_SKIN mismatches ({errors["NESTED_SKIN"]:.4f}, the bug)')
    check(errors['TOP_SKIN'] < TOLERANCE, 'without the patch TOP_SKIN (control) is unchanged')
    offset = np.abs(world['TAG_ON_CHILD_BONE'][:3, 3] - rest['TAG_ON_CHILD_BONE'][:3, 3]).max()
    check(offset > 0.01, f'without the patch TAG_ON_CHILD_BONE is off its rest position by {offset:.4f} (the bug)')
    offset = np.abs(world['NESTED_SKIN'] - rest['NESTED_SKIN']).max()
    check(offset > 0.01, f'without the patch the NESTED_SKIN node is off its rest-pose world by {offset:.4f} (the bug)')


def main():
    tests = [value for name, value in globals().items() if name.startswith('test_') and callable(value)]
    failed = 0
    for test in tests:
        print(f'--- {test.__name__}')
        try:
            test()
        except Exception:
            failed += 1
            import traceback
            traceback.print_exc()
    if failed:
        print(f'FAILED: {failed} of {len(tests)} test(s)')
        sys.exit(1)
    print(f'ALL {len(tests)} TESTS PASSED')


if __name__ == '__main__':
    main()
