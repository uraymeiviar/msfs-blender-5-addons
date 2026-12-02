"""
This module contains function wrappers for the built-in glTF exporter.

These wrappers monkey-patch internal exporter functions because no
appropriate public hooks are currently provided by the glTF addon.

This approach is fragile and version-dependent, and should be used
only as a last resort.

Be carrefull, these wrappers are not correctly reloaded at runtime. It's safer to restart
blender after updating them.
"""
import copy
import os
from pathlib import Path

from _addons_common import p4

from io_scene_gltf2_msfs_fss.io.com.extensions import asobo_property_animation
from io_scene_gltf2_msfs_fss.io.com import msfs_logs

import bpy


# Functions before patch - Force Keep animation patch
_original_gather_sample_object_channel = None
_original_gather_sample_bone_channel = None
_original_get_positions = None
_original_get_normals = None
_PrimitiveCreator = None
_gltf2_blender_extract = None
_original_gather_mesh = None
_nodes = None

def _msfs2020_export() -> bool:
    """
    Unified add-on: these patches implement MSFS 2024 export behaviour and are installed globally,
    so they step aside while the scene exports for MSFS 2020 (FSS MSFS 2020 pipeline parity).
    """
    from io_scene_gltf2_msfs_fss.msfs2020_target import is_msfs2020_target
    return is_msfs2020_target(bpy.context.scene)

# region Animation Fix
def _reset_force_keep_animation(khronos_export_settings: dict):
    khronos_export_settings["gltf_optimize_animation_keep_object"] = (
        asobo_property_animation.export_cache.force_keep_obj_anim_original_value
    )
    khronos_export_settings["gltf_optimize_animation_keep_armature"] = (
        asobo_property_animation.export_cache.force_keep_bone_anim_original_value
    )

def _force_keep_animation(khronos_export_settings: dict):
    """
    Prevent an action from being skipped by the glTF addon.
    By default, Empty or constant animations are ignored 
    (see `keyframes.py` and `fcurve_is_constant()` in the glTF addon).

    Only supported since version 3.6.0
    """
    khronos_export_settings["gltf_optimize_animation_keep_object"] = True
    khronos_export_settings["gltf_optimize_animation_keep_armature"] = True

def force_keep_animation(
    obj_uuid: str,
    action_name: str,
    slot_identifier: None | str,
    channel: str,
    khronos_export_settings: dict,
    bone_name: str = "",
):
    """
    Preserve animation channels that are listed in export_cache.animations_to_force_keep.
    """

    if _msfs2020_export():
        return
    if not asobo_property_animation.export_cache:
        return
    _reset_force_keep_animation(khronos_export_settings)
    anims_to_keep = asobo_property_animation.export_cache.animations_to_force_keep.get(obj_uuid, None)
    if not anims_to_keep:
        return  
    for anim in anims_to_keep:
        if channel not in anim.channels:
            continue
        # In nla track export mode, slot identifier is always None. 
        # It's not implemented yet in builtin gltf exporter.
        # So in this case we only check if action_name matches
        # slot_identifier only works in action mode
        if (
            slot_identifier is None
            and action_name == anim.name
            and bone_name == anim.bone_name
        ) or (
            slot_identifier is not None
            and slot_identifier == anim.slot_identifier
            and action_name == anim.name
            and bone_name == anim.bone_name
        ):
            _force_keep_animation(khronos_export_settings)
            break


if bpy.app.version >= (4,5,0):           

    def msfs_gather_sampled_object_channel(
            obj_uuid: str,
            channel: str,
            action_name: str,
            slot_identifier: str | None,
            node_channel_is_animated: bool,
            node_channel_interpolation: str,
            khronos_export_settings:dict
    ):
        """
        Empty or constant animations are ignored (see `keyframes.py` and `fcurve_is_constant()` in the glTF addon),
        except when the export setting `gltf_optimize_animation_keep_object` is enabled.

        We patch `gather_sampled_object_channel` because there is no available hook that allows
        enabling `gltf_optimize_animation_keep_object` selectively for specific actions
        that must be preserved for material animations.

        The hook `gather_animation_object_sampled_channel_target_hook` is invoked just before
        channel sampling and appears suitable, but it fails in a specific case.

        This hook is called only once per object because it is executed inside the cached
        function `gather_object_sampled_channel_target(obj_uuid, channel, export_settings)`.

        As a result in blender 4.5, in Action export mode, if an object has an active action unrelated to
        material animation (i.e., the action does not share the same name), the unrelated action
        is sampled, while the placeholder action added on the NLA track for material animation
        is ignored.
        """

        force_keep_animation(
            obj_uuid, 
            action_name, 
            slot_identifier, 
            channel, 
            khronos_export_settings
        )
        global _original_gather_sample_object_channel
        return _original_gather_sample_object_channel(
            obj_uuid,
            channel,
            action_name,
            slot_identifier,
            node_channel_is_animated,
            node_channel_interpolation,
            khronos_export_settings
        )

    def msfs_gather_sampled_bone_channel(
        armature_uuid: str,
        bone: str,
        channel: str,
        action_name: str,
        slot_identifier: str,
        node_channel_is_animated: bool,
        node_channel_interpolation: str,
        khronos_export_settings
    ):  
        """Same thing that msfs_gather_sampled_object_channel but for bones.
        """
        force_keep_animation(
            armature_uuid,
            action_name,
            slot_identifier,
            channel,
            khronos_export_settings,
            bone,
        )
        global _original_gather_sample_bone_channel
        return _original_gather_sample_bone_channel(
            armature_uuid,
            bone,
            channel,
            action_name,
            slot_identifier,
            node_channel_is_animated,
            node_channel_interpolation,
            khronos_export_settings
        ) # type: ignore

elif bpy.app.version >= (3,6,0):

    def msfs_gather_sampled_object_channel(
            obj_uuid: str,
            channel: str,
            action_name: str,
            node_channel_is_animated: bool,
            node_channel_interpolation: str,
            khronos_export_settings:dict
    ):
        force_keep_animation(
            obj_uuid, 
            action_name, 
            None, 
            channel, 
            khronos_export_settings
        )
        global _original_gather_sample_object_channel
        return _original_gather_sample_object_channel(
            obj_uuid,
            channel,
            action_name,
            node_channel_is_animated,
            node_channel_interpolation,
            khronos_export_settings
        ) # type: ignore
    
    def msfs_gather_sampled_bone_channel(
            armature_uuid: str,
            bone: str,
            channel: str,
            action_name: str,
            node_channel_is_animated: bool,
            node_channel_interpolation: str,
            khronos_export_settings
    ):

        force_keep_animation(
            armature_uuid,
            action_name,
            None,
            channel,
            khronos_export_settings,
            bone,
        )
        global _original_gather_sample_bone_channel
        return _original_gather_sample_bone_channel(
            armature_uuid,
            bone,
            channel,
            action_name,
            node_channel_is_animated,
            node_channel_interpolation,
            khronos_export_settings
        ) # type: ignore
# endregion

# region Skinning
def _yup2zup(array):
    # x,z,-y ->  x,y,z
    array[:, [1, 2]] = array[:, [2, 1]]  # x,-y,z
    array[:, 1] *= -1  # x,y,z

if bpy.app.version >= (3, 6, 0):
    def msfs_get_positions(
            self
    ):  
        """Revert the matrix world offset applied to skinned meshes.
        This does not follow the glTF spec, but is required for the
        engine to correctly load skinned meshes.
        """
        global _original_get_positions

        _original_get_positions(self)

        if _msfs2020_export():
            return

        if not self.uuid_for_skined_data:
            return

        apply_mat_to_all = _PrimitiveCreator.apply_mat_to_all
        zup2yup = _PrimitiveCreator.zup2yup

        # Revert location transformation
        _yup2zup(self.locs)
        for vs in self.morph_locs:
            _yup2zup(vs)

        # Revert glTF stores deltas in morph targets
        for vs in self.morph_locs:
            vs += self.locs

        # Revert location transform
        if self.armature and self.blender_object:

            loc_transform = self.blender_object.matrix_world.inverted_safe() 

            self.locs[:] = apply_mat_to_all(loc_transform, self.locs)
            for vs in self.morph_locs:
                vs[:] = apply_mat_to_all(loc_transform, vs)

        # glTF stores deltas in morph targets
        for vs in self.morph_locs:
            vs -= self.locs

        zup2yup(self.locs)
        for vs in self.morph_locs:
            zup2yup(vs)

    def msfs_get_normals(
            self
    ):  
        """Revert the matrix world offset applied to skinned meshes.
        This does not follow the glTF spec, but is required for the
        engine to correctly load skinned meshes.
        """
        global _original_get_normals

        _original_get_normals(self)

        if _msfs2020_export():
            return

        if not self.armature and self.blender_object:
            return

        apply_mat_to_all = _PrimitiveCreator.apply_mat_to_all
        zup2yup = _PrimitiveCreator.zup2yup
        normalize_vecs = _PrimitiveCreator.normalize_vecs

        # Revert location transformation
        _yup2zup(self.normals)
        for ns in self.morph_normals:
            _yup2zup(ns)

        # Revert glTF stores deltas in morph targets
        for ns in self.morph_normals:
            ns += self.normals

        # Revert normals transform
        if self.armature and self.blender_object:
            apply_matrix = (self.armature.matrix_world.inverted_safe() @ self.blender_object.matrix_world)
            apply_matrix = apply_matrix.to_3x3().inverted_safe().transposed()
            normal_transform = self.armature.matrix_world.to_3x3() @ apply_matrix
            normal_transform = normal_transform.inverted_safe()

            self.normals[:] = apply_mat_to_all(normal_transform, self.normals)
            normalize_vecs(self.normals)
            for ns in self.morph_normals:
                ns[:] = apply_mat_to_all(normal_transform, ns)
                normalize_vecs(ns)

        for ns in [self.normals, *self.morph_normals]:
            # Replace zero normals with the unit UP vector.
            # Seems to happen sometimes with degenerate tris?
            is_zero = ~ns.any(axis=1)
            ns[is_zero, 2] = 1

        # glTF stores deltas in morph targets
        for ns in self.morph_normals:
            ns -= self.normals

        zup2yup(self.normals)
        for ns in self.morph_normals:
            zup2yup(ns)

elif bpy.app.version >= (3, 3, 0):
    def msfs_get_positions(
            blender_mesh, key_blocks, armature, blender_object, export_settings
    ):  
        """Revert the matrix world offset applied to skinned meshes.
        This does not follow the glTF spec, but is required for the
        engine to correctly load skinned meshes.
        """
        global _original_get_positions

        locs, morph_locs = _original_get_positions(blender_mesh, key_blocks, armature, blender_object, export_settings)

        if not armature:
            return locs, morph_locs

        global _gltf2_blender_extract
        apply_mat_to_all = _gltf2_blender_extract.__apply_mat_to_all
        zup2yup = _gltf2_blender_extract.__zup2yup

        # Revert location transformation
        _yup2zup(locs)
        for vs in morph_locs:
            _yup2zup(vs)

        # Revert glTF stores deltas in morph targets
        for vs in morph_locs:
            vs += locs

        # Revert location transform
        if armature and blender_object:

            loc_transform = blender_object.matrix_world.inverted_safe() 

            locs[:] = apply_mat_to_all(loc_transform, locs)
            for vs in morph_locs:
                vs[:] = apply_mat_to_all(loc_transform, vs)

        # glTF stores deltas in morph targets
        for vs in morph_locs:
            vs -= locs

        zup2yup(locs)
        for vs in morph_locs:
            zup2yup(vs)
        return locs, morph_locs

    def msfs_get_normals(blender_mesh, key_blocks, armature, blender_object, export_settings):
        global _original_get_normals

        normals, morph_normals =_original_get_normals(blender_mesh, key_blocks, armature, blender_object, export_settings)

        if not armature and blender_object:
            return normals, morph_normals

        global _gltf2_blender_extract
        apply_mat_to_all = _gltf2_blender_extract.__apply_mat_to_all
        zup2yup = _gltf2_blender_extract.__zup2yup
        normalize_vecs = _gltf2_blender_extract.__normalize_vecs

        # Revert location transformation
        _yup2zup(normals)
        for ns in morph_normals:
            _yup2zup(ns)

        # Revert glTF stores deltas in morph targets
        for ns in morph_normals:
            ns += normals

        # Revert normals transform
        if armature and blender_object:
            apply_matrix = (armature.matrix_world.inverted_safe() @ blender_object.matrix_world)
            apply_matrix = apply_matrix.to_3x3().inverted_safe().transposed()
            normal_transform = armature.matrix_world.to_3x3() @ apply_matrix
            normal_transform = normal_transform.inverted_safe()

            normals[:] = apply_mat_to_all(normal_transform, normals)
            normalize_vecs(normals)
            for ns in morph_normals:
                ns[:] = apply_mat_to_all(normal_transform, ns)
                normalize_vecs(ns)

        for ns in [normals, *morph_normals]:
            # Replace zero normals with the unit UP vector.
            # Seems to happen sometimes with degenerate tris?
            is_zero = ~ns.any(axis=1)
            ns[is_zero, 2] = 1

        # glTF stores deltas in morph targets
        for ns in morph_normals:
            ns -= normals

        zup2yup(normals)
        for ns in morph_normals:
            zup2yup(ns)

        return normals, morph_normals
# endregion

# region Permission Error Fix
def _create_tex_dir(output_path: str)->bool:
    try:
        os.makedirs(output_path, exist_ok=True)
        return True
    except:
        print(f"Texture dir creation failed: {output_path}")
        return False

class ExportedImageCache():
    """Keep a set of already exported images to prevent 
    writing image multiple times when exporting multiple gltfs.

    Only used when export_settings.export_keep_originals is False and 
    images are saved into provided export_texture_dir.
    """
    _exported_images : set[str] = set()

    @classmethod
    def get_exported_images(cls)->set[str]:
        return cls._exported_images
    
    @classmethod
    def reset(cls):
        cls._exported_images = set()

    @classmethod
    def add_to_cache(cls, path: str):
        cls._exported_images.add(path)

    @classmethod
    def is_already_exported(cls, path: str)->bool:
        return path in cls._exported_images

def _save_image(dst_path: Path, data):
    dst_path = dst_path.resolve()
    dst_path_str = dst_path.as_posix()
    if ExportedImageCache.is_already_exported(dst_path_str):
        return

    if p4.USE_P4:
        MSFS2024_LOGGER = msfs_logs.get_logger()
        p4_output = p4.P4LogOutput()
        if not p4.p4_session_edit(dst_path_str, remove_read_only=True):
            MSFS2024_LOGGER.error(
                message=f"'{dst_path_str}' : Could not be opened for edit.",
                details=f"P4 error:\n{str(p4_output)}",
            )
            ExportedImageCache.add_to_cache(dst_path_str)
            return

    # Add a try except to prevent a permission error when live asset reloading is enabled in engine.
    try:
        with open(dst_path_str, "wb") as f:
            f.write(data)
            ExportedImageCache.add_to_cache(dst_path_str)
    except:
        return


def msfs_finalize_images(self):
    output_path = self.export_settings["gltf_texturedirectory"]
    images = self._GlTF2Exporter__images
    if not images:
        return
    
    result = _create_tex_dir(output_path)
    if not result:
        return

    for image in images.values():
        dst_path = Path(output_path) / image.name
        dst_path = dst_path.with_suffix(image.file_extension)
        _save_image(dst_path, image.data)


# endregion

# region Object linked materials (unified add-on, both simulators)
def msfs_gather_mesh(vnode, blender_object, export_settings):
    """
    With modifiers applied, Khronos takes the materials of the evaluated mesh, which only carries the mesh data's
    materials: slots linked to the object lost their material. Blender 5 turns Auto Smooth into a modifier, so
    objects that exported correctly with Blender 4.0 or older are affected. For this object's export only, the mesh
    data gets the object's materials in those slots.
    """
    swapped = []
    if (export_settings.get("gltf_apply") and blender_object is not None and blender_object.type == "MESH"
            and blender_object.modifiers and blender_object.data.library is None):
        materials = blender_object.data.materials
        for index, slot in enumerate(blender_object.material_slots):
            if slot.link == "OBJECT" and index < len(materials) and materials[index] != slot.material:
                swapped.append((index, materials[index]))
                materials[index] = slot.material
    try:
        return _original_gather_mesh(vnode, blender_object, export_settings)
    finally:
        for index, material in swapped:
            blender_object.data.materials[index] = material


def assign_linked_materials(objects):
    """
    The same fix as msfs_gather_mesh, done once for all throwaway objects before the gather: each swap in
    msfs_gather_mesh changes mesh data, so Khronos' next evaluated_depsgraph_get() re-evaluates the whole scene
    (589 objects of the E2 cockpit took 171 s). Only for objects whose changes are discarded after the export
    (multi-exporter duplicates, background runs), so nothing is restored. A mesh shared by objects that disagree on
    a slot's material is copied for each object that needs a change; objects with modifiers are exported as their
    own glTF mesh anyway, and the export purges the copies with its other temporary data.
    """
    needs = {}
    for obj in objects:
        if obj.type != "MESH" or not obj.modifiers or obj.data.library is not None:
            continue
        materials = obj.data.materials
        wanted = {index: slot.material for index, slot in enumerate(obj.material_slots)
                  if slot.link == "OBJECT" and index < len(materials) and materials[index] != slot.material}
        if wanted:
            needs.setdefault(obj.data, []).append((obj, wanted))
    users_of = {}
    if needs:
        for obj in bpy.data.objects:
            if obj.data in needs:
                users_of.setdefault(obj.data, []).append(obj)
    assigned = 0
    for mesh, entries in needs.items():
        users = users_of[mesh]
        agreed = all(all(index < len(user.material_slots) and user.material_slots[index].material == material
                         for user in users)
                     for _obj, wanted in entries for index, material in wanted.items())
        if agreed:
            for _obj, wanted in entries:
                for index, material in wanted.items():
                    mesh.materials[index] = material
            assigned += len(entries)
            continue
        for obj, wanted in entries:
            obj.data = mesh.copy()
            for index, material in wanted.items():
                obj.data.materials[index] = material
            assigned += 1
    return assigned
# endregion


# region FSS: own texture info per material
# Asobo 8.4.2 assigns the texture info cached per image (MSFS2024_MaterialUtils._tex_infos_cache) to each material
# itself, so materials that share an image overwrote each other's Normal Scale and Detail Normal Scale (and the UV2
# occlusion's tex_coord). Each caller gets its own copy; the cache keeps the original.
_original_get_texture_info = None


def msfs_get_texture_info(blender_material, attribute, export_settings, is_normal=False):
    texture_info = _original_get_texture_info(blender_material, attribute, export_settings, is_normal)
    return copy.copy(texture_info) if texture_info is not None else None
# endregion


# region FSS: ForceNoAlpha kept when a texture XML is rewritten
# Asobo's XmlSerializer.update_xml_tree removes an existing <ForceNoAlpha> even when the config needs it, so rewriting
# an ORM or direction XML (a flag changed) dropped it and the next write added it back. After Asobo's update the tag
# follows the config: present when force_no_alpha is true, absent otherwise.
_original_update_xml_tree = None


def msfs_update_xml_tree(self):
    from xml.etree import ElementTree
    _original_update_xml_tree(self)
    root = self.xml_data.getroot()
    node = root.find("ForceNoAlpha")
    if self.bmp_config.force_no_alpha:
        if node is None:
            node = ElementTree.SubElement(root, "ForceNoAlpha")
        node.text = "true"
    elif node is not None:
        root.remove(node)
# endregion


# region FSS: detail normal BitmapSlot
# Asobo's GltfMaterial.get_detail_normal_tex_config swaps the two slots. Its own comments, the detail colour slots and
# the SDK say: no blend mask -> MTL_BITMAP_DETAILNORMAL (9; also the Windshield's Icing Normal, the SDK's
# Frost_Detail_norm.png.xml), blend mask -> MTL_BITMAP_ADD_NORMAL (6). Every material with a detail normal is affected.
_original_get_detail_normal_tex_config = None


def msfs_get_detail_normal_tex_config(self, blend_mask_texture_index=-1):
    config = _original_get_detail_normal_tex_config(self, blend_mask_texture_index)
    if config is not None:
        config.bitmap_config.material_bitmap = 9 if blend_mask_texture_index == -1 else 6
    return config
# endregion


# region FSS: Dither keeps a valid core alphaMode
# Asobo 8.4.2 copies the material's Alpha Mode into the core glTF alphaMode (AsoboMaterialCommon.to_extension for MSFS
# 2024, MSFS2020_Material_IO.export for MSFS 2020), so a Dither material was written as "alphaMode": "DITHER", which glTF
# does not allow (OPAQUE, MASK, BLEND); the package builder warns "unknown alpha mode, defaulting to opaque". Asobo's
# own samples and 3ds Max exporter write no core alphaMode (OPAQUE) and only ASOBO_material_alphamode_dither. The
# dither extension runs after the core alphaMode is set in both lists.
_original_dither_to_extension = None
_original_dither_to_extension_2020 = None


def _opaque_core_alpha(gltf2_material):
    if gltf2_material.alpha_mode == "DITHER":
        gltf2_material.alpha_mode = "OPAQUE"


def msfs_dither_to_extension(blender_material, gltf2_material, export_settings):
    _original_dither_to_extension(blender_material, gltf2_material, export_settings)
    _opaque_core_alpha(gltf2_material)


def msfs2020_dither_to_extension(blender_material, gltf2_material, export_settings):
    _original_dither_to_extension_2020(blender_material, gltf2_material, export_settings)
    _opaque_core_alpha(gltf2_material)
# endregion


# region FSS: inverse bind matrices of an armature below a bone
# With Rest Position Armature (always on for MSFS), the Khronos tree writes an object parented to a bone, and
# everything below it, at its rest-pose world (VExportTree: _rest @ _delta, original_matrix_world keeps the posed one).
# skins.__gather_inverse_bind_matrices still takes the armature object's evaluated matrix_world, which carries the
# parent bone's pose at the export frame. For an armature nested under an animated bone (E2 yoke checklist under
# BONE_YOKE_ROLL_PILOT, frame 0 = yoke rolled 37 deg) jointWorld x IBM is then not the identity at the exported rest
# pose: MSFS and Glider deform the mesh against the exported bones and tear it, Blender (edit-bone rest) does not.
# The armature world here is the tree's corrected one, re-expressed without a collection-instance offset as the
# original was; armatures the tree did not correct keep the original function (identical output).
# The tree also corrects the bones of such an armature twice: recursive_node_traverse passes the delta flag on to
# them, so a bone already built from the corrected armature world (armature @ bone.matrix_local) gets the
# posed-to-rest delta again. Only the root bones' locals show it (children sit under a parent with the same error).
# Bones never need the delta, so it stops at them.
# An object parented to a bone of such an armature takes its delta from `armature @ bone.matrix`, with the corrected
# armature world where the posed one belongs; the doubled bones cancelled that only while the bone was at rest.
# After the object (and everything below it) is built, it is moved by the difference.
# The traverse wrapper is installed once and keeps the original and its on/off switch on the class: gltf_log_names
# wraps the same method, and either may be unregistered first.
# Asobo's gather_gltf2_node_transform (skinned nodes get a TRS for MSFS) stores the object's posed matrix_world on
# the node after computing its local, and gltf_hooks._gather_nodes_transforms visits a node more than once: the
# second visit measured the mesh with the posed world against the rest-corrected armature (E2: the yoke roll baked
# into CHECKLIST_YOKE_01's TRS, 16 cm off). A node the tree corrected keeps the tree's world.
_skins = None
_original_gather_inverse_bind_matrices = None
_tree_class = None
_node_utils = None
_original_gather_gltf2_node_transform = None


def msfs_gather_gltf2_node_transform(blender_object, scene_vexport_nodes_copy, msfs_export_settings, vtree):
    vnode = scene_vexport_nodes_copy.get(blender_object)
    corrected = vnode is not None and getattr(vnode, "original_matrix_world", None) is not None
    tree_world = vnode.matrix_world if corrected else None
    transform = _original_gather_gltf2_node_transform(blender_object, scene_vexport_nodes_copy, msfs_export_settings,
                                                      vtree)
    if corrected and vnode.matrix_world is not tree_world and             vnode.matrix_world == blender_object.matrix_world:
        vnode.matrix_world = tree_world
    return transform


def _move_subtree(tree, uuid, correction):
    stack = [uuid]
    while stack:
        vnode = tree.nodes[stack.pop()]
        vnode.matrix_world = correction @ vnode.matrix_world
        stack.extend(vnode.children)


def _correct_object_on_bone(tree, parent_uuid, blender_object):
    parent = tree.nodes[parent_uuid]
    if parent.blender_type != parent.BONE or not parent.children:
        return
    armature = tree.nodes[parent.armature]
    posed_armature = getattr(armature, "original_matrix_world", None)
    vnode = tree.nodes[parent.children[-1]]
    if posed_armature is None or vnode.blender_object is not blender_object             or getattr(vnode, "original_matrix_world", None) is None:
        return
    pose_bone = parent.blender_bone
    rest = armature.matrix_world @ pose_bone.bone.matrix_local @ tree.axis_basis_change
    pose_used = armature.matrix_world @ pose_bone.matrix @ tree.axis_basis_change
    pose_true = posed_armature @ pose_bone.matrix @ tree.axis_basis_change
    _move_subtree(tree, vnode.uuid, rest @ pose_true.inverted_safe() @ pose_used @ rest.inverted_safe())


def msfs_recursive_node_traverse(self, blender_object, blender_bone, parent_uuid, parent_coll_matrix_world, delta,
                                 *args, **kwargs):
    original = type(self)._fss_original_recursive_node_traverse
    if not type(self)._fss_nested_armature_patch or self.export_settings.get('gltf_rest_position_armature') is not True:
        return original(self, blender_object, blender_bone, parent_uuid, parent_coll_matrix_world, delta,
                        *args, **kwargs)
    if blender_bone is not None:
        delta = False
    result = original(self, blender_object, blender_bone, parent_uuid, parent_coll_matrix_world, delta,
                      *args, **kwargs)
    if blender_bone is None and blender_object is not None and parent_uuid is not None:
        _correct_object_on_bone(self, parent_uuid, blender_object)
    return result


def _rest_armature_world(vnode, blender_armature_object):
    posed = getattr(vnode, "original_matrix_world", None)
    if posed is None or vnode.matrix_world is None:
        return None
    return blender_armature_object.matrix_world @ posed.inverted_safe() @ vnode.matrix_world


def msfs_gather_inverse_bind_matrices(armature_uuid, export_settings):
    vtree = export_settings['vtree']
    vnode = vtree.nodes[armature_uuid]
    blender_armature_object = vnode.blender_object
    armature_world = None
    if export_settings.get('gltf_rest_position_armature', False) is True:
        armature_world = _rest_armature_world(vnode, blender_armature_object)
    if armature_world is None:
        return _original_gather_inverse_bind_matrices(armature_uuid, export_settings)

    mathutils = _skins.mathutils
    axis_basis_change = mathutils.Matrix.Identity(4)
    if export_settings['gltf_yup']:
        axis_basis_change = mathutils.Matrix(
            ((1.0, 0.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, -1.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0)))

    # Read by the neutral bone (VExportTree.add_neutral_bones) for its own inverse bind matrix.
    vnode.matrix_world_armature = armature_world.copy()

    matrices = []
    for b in vtree.get_all_bones(armature_uuid):
        bone_vnode = vtree.nodes[b]
        if bone_vnode.leaf_reference is None:
            bone = blender_armature_object.pose.bones[bone_vnode.blender_bone.name]
            bind = armature_world @ bone.bone.matrix_local
        else:
            bind = armature_world @ vtree.nodes[bone_vnode.leaf_reference].matrix_world_tail
        matrices.append((axis_basis_change @ bind).inverted_safe())

    inverse_matrices = []
    for matrix in matrices:
        for column in range(0, 4):
            for row in range(0, 4):
                inverse_matrices.append(matrix[row][column])

    constants = _skins.gltf2_io_constants
    binary_data = _skins.gltf2_io_binary_data.BinaryData.from_list(inverse_matrices, constants.ComponentType.Float)
    return _skins.gltf2_blender_gather_accessors.gather_accessor(
        binary_data,
        constants.ComponentType.Float,
        len(inverse_matrices) // constants.DataType.num_elements(constants.DataType.Mat4),
        None,
        None,
        constants.DataType.Mat4,
        None,
        export_settings
    )
# endregion


_original_export_execute = None


def msfs_export_execute(self, context):
    """The glTF export without the 3D viewport in the context. Started from a viewport (the multi-exporter's sidebar
    button in the foreground), visible_get also applies that viewport's Object Types filter and local view: Visible
    Objects then drops every empty an Empty filter hides, with the zones, merge groups and pivots it carries, and the
    export hooks (merge, instancing) see the same. A file browser export is left as it is."""
    if context.area is None or context.area.type != 'VIEW_3D':
        return _original_export_execute(self, context)
    with context.temp_override(area=None, region=None, space_data=None):
        return _original_export_execute(self, bpy.context)


def register():
    global _original_export_execute
    from io_scene_gltf2 import ExportGLTF2
    if _original_export_execute is None:
        _original_export_execute = ExportGLTF2.execute
        ExportGLTF2.execute = msfs_export_execute
    global _original_get_texture_info
    from io_scene_gltf2_msfs_fss.io.com.msfs_material_utils import MSFS2024_MaterialUtils
    if _original_get_texture_info is None:
        _original_get_texture_info = MSFS2024_MaterialUtils.get_texture_info
        MSFS2024_MaterialUtils.get_texture_info = staticmethod(msfs_get_texture_info)
    global _original_update_xml_tree
    from io_scene_gltf2_msfs_fss.io.exp.texture_lib.texture_xml import XmlSerializer
    if _original_update_xml_tree is None:
        _original_update_xml_tree = XmlSerializer.update_xml_tree
        XmlSerializer.update_xml_tree = msfs_update_xml_tree
    global _original_get_detail_normal_tex_config
    from io_scene_gltf2_msfs_fss.io.exp.texture_lib.gltf_material import GltfMaterial
    if _original_get_detail_normal_tex_config is None:
        _original_get_detail_normal_tex_config = GltfMaterial.get_detail_normal_tex_config
        GltfMaterial.get_detail_normal_tex_config = msfs_get_detail_normal_tex_config
    global _original_dither_to_extension
    from io_scene_gltf2_msfs_fss.io.com.extensions.material.asobo_material_alphamode_dither import AsoboAlphaModeDither
    if _original_dither_to_extension is None:
        _original_dither_to_extension = AsoboAlphaModeDither.to_extension
        AsoboAlphaModeDither.to_extension = staticmethod(msfs_dither_to_extension)
    global _original_dither_to_extension_2020
    from io_scene_gltf2_msfs_fss._msfs2020.com.msfs_material_props import AsoboAlphaModeDither as Dither2020
    if _original_dither_to_extension_2020 is None:
        _original_dither_to_extension_2020 = Dither2020.to_extension
        Dither2020.to_extension = staticmethod(msfs2020_dither_to_extension)

    # Not following pep8 but import must be done in register in order to correctly patch exporter in background mode.
    global _original_gather_sample_object_channel
    global _original_gather_sample_bone_channel
    if bpy.app.version >= (4, 5, 0):
        from io_scene_gltf2.blender.exp.animation.sampled.object import channels as obj_channels
        _original_gather_sample_object_channel = obj_channels.gather_sampled_object_channel
        obj_channels.gather_sampled_object_channel = msfs_gather_sampled_object_channel

        from io_scene_gltf2.blender.exp.animation.sampled.armature import channels as bone_channels
        _original_gather_sample_bone_channel = bone_channels.gather_sampled_bone_channel
        bone_channels.gather_sampled_bone_channel = msfs_gather_sampled_bone_channel

    elif bpy.app.version >= (4, 2, 0):
        from io_scene_gltf2.blender.exp.animation.sampled.object import gltf2_blender_gather_object_channels
        _original_gather_sample_object_channel = gltf2_blender_gather_object_channels.gather_sampled_object_channel
        gltf2_blender_gather_object_channels.gather_sampled_object_channel = msfs_gather_sampled_object_channel

        from io_scene_gltf2.blender.exp.animation.sampled.armature import armature_channels
        _original_gather_sample_bone_channel = armature_channels.gather_sampled_bone_channel
        armature_channels.gather_sampled_bone_channel = msfs_gather_sampled_bone_channel

    elif bpy.app.version >= (3, 6, 0):
        from io_scene_gltf2.blender.exp.animation.sampled.object import gltf2_blender_gather_object_channels
        _original_gather_sample_object_channel = gltf2_blender_gather_object_channels.gather_sampled_object_channel
        gltf2_blender_gather_object_channels.gather_sampled_object_channel = msfs_gather_sampled_object_channel

        from io_scene_gltf2.blender.exp.animation.sampled.armature import gltf2_blender_gather_armature_channels
        _original_gather_sample_bone_channel = gltf2_blender_gather_armature_channels.gather_sampled_bone_channel
        gltf2_blender_gather_armature_channels.gather_sampled_bone_channel = msfs_gather_sampled_bone_channel

    global _original_get_positions
    global _original_get_normals
    global _PrimitiveCreator
    global _gltf2_blender_extract
    if bpy.app.version >= (4, 5, 0):
        from io_scene_gltf2.blender.exp.primitive_extract import (
            PrimitiveCreator as _PrimitiveCreator,
        )

        _original_get_positions = _PrimitiveCreator._PrimitiveCreator__get_positions
        _PrimitiveCreator._PrimitiveCreator__get_positions = msfs_get_positions
        _original_get_normals = _PrimitiveCreator._PrimitiveCreator__get_normals
        _PrimitiveCreator._PrimitiveCreator__get_normals = msfs_get_normals

    elif bpy.app.version >= (3, 6, 0):
        from io_scene_gltf2.blender.exp.gltf2_blender_gather_primitives_extract import (
            PrimitiveCreator as _PrimitiveCreator,
        )

        _original_get_positions = _PrimitiveCreator._PrimitiveCreator__get_positions
        _PrimitiveCreator._PrimitiveCreator__get_positions = msfs_get_positions
        _original_get_normals = _PrimitiveCreator._PrimitiveCreator__get_normals
        _PrimitiveCreator._PrimitiveCreator__get_normals = msfs_get_normals
    elif bpy.app.version >= (3, 3, 0):
        from io_scene_gltf2.blender.exp import (
            gltf2_blender_extract as _gltf2_blender_extract,
        )

        _original_get_positions = _gltf2_blender_extract.__get_positions
        _gltf2_blender_extract.__get_positions = msfs_get_positions
        _original_get_normals = _gltf2_blender_extract.__get_normals
        _gltf2_blender_extract.__get_normals = msfs_get_normals

    global _original_gather_mesh
    global _nodes
    if bpy.app.version >= (4, 5, 0):
        from io_scene_gltf2.blender.exp import nodes as _nodes
        _original_gather_mesh = getattr(_nodes, "__gather_mesh")
        setattr(_nodes, "__gather_mesh", msfs_gather_mesh)

    global _original_gather_inverse_bind_matrices
    global _skins
    if bpy.app.version >= (4, 5, 0):
        from io_scene_gltf2.blender.exp import skins as _skins
        _original_gather_inverse_bind_matrices = getattr(_skins, "__gather_inverse_bind_matrices")
        setattr(_skins, "__gather_inverse_bind_matrices", msfs_gather_inverse_bind_matrices)
        global _tree_class
        from io_scene_gltf2.blender.exp.tree import VExportTree as _tree_class
        if getattr(_tree_class, "_fss_original_recursive_node_traverse", None) is None:
            _tree_class._fss_original_recursive_node_traverse = _tree_class.recursive_node_traverse
            _tree_class.recursive_node_traverse = msfs_recursive_node_traverse
        _tree_class._fss_nested_armature_patch = True
        global _node_utils
        global _original_gather_gltf2_node_transform
        from io_scene_gltf2_msfs_fss.io.com.msfs_nodes_utils import MSFS2024_NodeUtils as _node_utils
        if _original_gather_gltf2_node_transform is None:
            _original_gather_gltf2_node_transform = _node_utils.gather_gltf2_node_transform
        _node_utils.gather_gltf2_node_transform = staticmethod(msfs_gather_gltf2_node_transform)

    # 'finalize_images' function can trigger a permission error when "live asset reloading" is enabled.
    if bpy.app.version >= (4, 5, 0):
        from io_scene_gltf2.blender.exp.exporter import GlTF2Exporter
    else:   
        from io_scene_gltf2.blender.exp.gltf2_blender_gltf2_exporter import GlTF2Exporter
    GlTF2Exporter.finalize_images = msfs_finalize_images

def unregister():
    global _original_export_execute
    if _original_export_execute is not None:
        from io_scene_gltf2 import ExportGLTF2
        ExportGLTF2.execute = _original_export_execute
        _original_export_execute = None
    global _original_get_texture_info
    from io_scene_gltf2_msfs_fss.io.com.msfs_material_utils import MSFS2024_MaterialUtils
    if _original_get_texture_info is not None:
        MSFS2024_MaterialUtils.get_texture_info = staticmethod(_original_get_texture_info)
        _original_get_texture_info = None
    global _original_update_xml_tree
    from io_scene_gltf2_msfs_fss.io.exp.texture_lib.texture_xml import XmlSerializer
    if _original_update_xml_tree is not None:
        XmlSerializer.update_xml_tree = _original_update_xml_tree
        _original_update_xml_tree = None
    global _original_get_detail_normal_tex_config
    from io_scene_gltf2_msfs_fss.io.exp.texture_lib.gltf_material import GltfMaterial
    if _original_get_detail_normal_tex_config is not None:
        GltfMaterial.get_detail_normal_tex_config = _original_get_detail_normal_tex_config
        _original_get_detail_normal_tex_config = None
    global _original_dither_to_extension
    from io_scene_gltf2_msfs_fss.io.com.extensions.material.asobo_material_alphamode_dither import AsoboAlphaModeDither
    if _original_dither_to_extension is not None:
        AsoboAlphaModeDither.to_extension = staticmethod(_original_dither_to_extension)
        _original_dither_to_extension = None
    global _original_dither_to_extension_2020
    from io_scene_gltf2_msfs_fss._msfs2020.com.msfs_material_props import AsoboAlphaModeDither as Dither2020
    if _original_dither_to_extension_2020 is not None:
        Dither2020.to_extension = staticmethod(_original_dither_to_extension_2020)
        _original_dither_to_extension_2020 = None

    # Reload patched modules to undo patch - Force Keep Animation
    to_reload = []

    if bpy.app.version >= (4, 5, 0):
        from io_scene_gltf2.blender.exp.animation.sampled.object import channels
        to_reload.append(channels)
        from io_scene_gltf2.blender.exp.animation.sampled.armature import channels
        to_reload.append(channels)

    elif bpy.app.version >= (4, 2, 0):
        from io_scene_gltf2.blender.exp.animation.sampled.object import gltf2_blender_gather_object_channels
        to_reload.append(gltf2_blender_gather_object_channels)
        from io_scene_gltf2.blender.exp.animation.sampled.armature import armature_channels
        to_reload.append(armature_channels)

    elif bpy.app.version >= (3, 6, 0):
        from io_scene_gltf2.blender.exp.animation.sampled.object import gltf2_blender_gather_object_channels
        to_reload.append(gltf2_blender_gather_object_channels)
        from io_scene_gltf2.blender.exp.animation.sampled.armature import gltf2_blender_gather_armature_channels
        to_reload.append(gltf2_blender_gather_armature_channels)



    primitive_extract = None
    if bpy.app.version >= (4, 5, 0):
        from io_scene_gltf2.blender.exp import primitive_extract
    elif bpy.app.version >= (3, 6, 0):
        from io_scene_gltf2.blender.exp import (
            gltf2_blender_gather_primitives_extract as primitive_extract,
        )
    elif bpy.app.version >= (3, 3, 0):
        from io_scene_gltf2.blender.exp import (
            gltf2_blender_extract as primitive_extract,
        )
    if primitive_extract:
        to_reload.append(primitive_extract)
    if _nodes is not None:
        to_reload.append(_nodes)
    if _skins is not None:
        to_reload.append(_skins)
    if _tree_class is not None:
        _tree_class._fss_nested_armature_patch = False
    if _node_utils is not None and _original_gather_gltf2_node_transform is not None:
        _node_utils.gather_gltf2_node_transform = staticmethod(_original_gather_gltf2_node_transform)

    # Reload patched modules to undo patch - Texture permission error patch
    gltf2_blender_gltf2_exporter = None
    if bpy.app.version >= (4, 5, 0):
        from io_scene_gltf2.blender.exp import exporter as gltf2_blender_gltf2_exporter
    else:   
        from io_scene_gltf2.blender.exp import gltf2_blender_gltf2_exporter
    if gltf2_blender_gltf2_exporter:
        to_reload.append(gltf2_blender_gltf2_exporter)

    if not to_reload:
        return

    for mod in to_reload:
        try:
            import importlib

            importlib.reload(mod)
        except:
            pass
