"""Merge groups: at export, a node named @MERGE_<name> and its subtree become one mesh named <name>.

The root may be any node: an empty, or a mesh whose own geometry is merged too. The .blend keeps every part as its own
object; only the export sees the merged mesh. A nested @MERGE_ node is not absorbed: it merges its own subtree and
stays a child node of the merged mesh around it, so merged meshes can form a hierarchy. A node that cannot be merged
(animated, skinned, with shape keys, not a mesh or an empty, or carrying one of the "don't merge" tags) is skipped with
its subtree, and the rest of the group still merges; skipped nodes keep their exact transforms because every node
above them that the merge removes is replaced by an object with the same world matrix. The prefix never reaches the
glTF: merged meshes are named without it, and node names are stripped of it as the glTF is written. A node that comes
from a marker (a merged mesh, or any node whose name starts with "@") and whose exported name or unique id is taken by
another node gets the suffix _GROUP (then _GROUP_2, ...) at the end of the export, with a log line: the node without a
marker keeps its name, as the model XML refers to it.
A node named @NOMERGE_<name> inside a group is the opposite marker: it and its subtree are not merged and stay child
nodes of the merged mesh, exported as <name>.
Zone empties (@ZONE_<NAME>) hold the merge groups: a group's topmost marked ancestor must be a zone (UV journal
decision 34). A zone's texel density factor is the zone empty's own density mark (uv_marks, decision 108), which
multiplies everything below it. The Zones & Merge Tree panel lists zones and groups, edits each zone's mark, and flags
groups outside every zone and zones nested inside a group or a zone.

The merge edits the objects being exported, so it only runs where those are throwaway: the MSFS 2024 multi-exporter
(it exports duplicates and purges everything created during the export) or a background Blender run (the deploy
scripts quit without saving). An interactive plain glTF export is left unmerged, with a warning.
Rules and decisions: codes/wasm/doc/journal/20261014.fss-blender-tools-tags-and-merge.md (FSS repository).
"""

import sys

import bpy
import numpy as np

from . import lod_model, tags, uv_marks

# "@" keeps markers from clashing with real node names; every leading "@" is stripped before the glTF is written
PREFIX = "@MERGE_"
NO_MERGE_PREFIX = "@NOMERGE_"
MARKERS = (PREFIX, NO_MERGE_PREFIX)
# Zone empties keep their name at export, without the "@" (@ZONE_FWD exports as ZONE_FWD)
ZONE_PREFIX = "@ZONE_"
# Never written: its children go to the glTF root, in place (Asobo wants collision meshes at the root; the empty lets
# the artist move them together in Blender)
ROOT_PREFIX = "@ROOT_"
# Set by the MSFS 2024 multi-exporter on its duplicates; the exporter writes it as the glTF node name
ORIGINAL_NAME_KEY = "msfs_original_name"
# Set by the multi-exporter on its export copies of materials: the material the artist assigned
ORIGINAL_DATA_KEY = "msfs_original_data"
MESH_LIKE = {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META'}
LOG_PREFIX = "[FSS merge]"
# Added to a marker node whose exported name another node already has (@MERGE_X holding a button named X)
CLASH_SUFFIX = "_GROUP"
# On the merged objects of an export: the @MERGE_ root they replace. fss_ keys never reach the glTF extras
MERGED_FROM_KEY = "fss_merged_from"
UNIQUE_ID_EXTENSION = "ASOBO_unique_id"


def _log(export_settings, message, warning, detail=False):
    line = f"{LOG_PREFIX} {'WARNING ' if warning else ''}{message}"
    print(line)
    # Deploys run in background with stdout going to the export log: summaries and warnings also go to stderr, which
    # stays on the console; per-node details stay in the log
    if bpy.app.background and not detail:
        print(line, file=sys.stderr, flush=True)
    logger = export_settings.get("log") if export_settings else None
    if warning and logger is not None:
        logger.warning(f"{LOG_PREFIX} {message}")


def logical_name(obj) -> str:
    """The name the node gets in the glTF (duplicates carry their source name)."""
    name = obj.get(ORIGINAL_NAME_KEY)
    return name if isinstance(name, str) else obj.name


def strip_markers(name):
    """The exported name: without a leading @MERGE_ or @NOMERGE_, and without any other leading '@' (@ZONE_FWD
    exports as ZONE_FWD); unchanged when that would leave it empty."""
    if isinstance(name, str):
        for marker in MARKERS:
            if name.startswith(marker) and len(name) > len(marker):
                return name[len(marker):]
        stripped = name.lstrip("@")
        if stripped:
            return stripped
    return name


def is_merge_root(obj) -> bool:
    return logical_name(obj).startswith(PREFIX)


def is_zone(obj) -> bool:
    return logical_name(obj).startswith(ZONE_PREFIX)


def is_root_marker(obj) -> bool:
    return logical_name(obj).startswith(ROOT_PREFIX)


def visible_objects(context):
    """The scene's visible objects as the export sees them. Run from a 3D viewport, visible_get also applies that
    viewport's Object Types filter and local view, so an Empty filter would drop every empty; without a viewport in
    the context it tests only the visibility the file stores."""
    view_layer = context.view_layer
    with context.temp_override(area=None, region=None, space_data=None):
        return [obj for obj in context.scene.objects if obj.visible_get(view_layer=view_layer)]


def nearest_zone(obj):
    """The nearest @ZONE_ empty at or above obj, or None outside every zone."""
    while obj is not None:
        if is_zone(obj):
            return obj
        obj = obj.parent
    return None


def _is_animated(obj) -> bool:
    data = obj.animation_data
    return data is not None and (data.action is not None or len(data.nla_tracks) > 0)


def skip_reason(obj, skip_tags) -> str:
    """Why obj (and its subtree) stays out of the group being merged, or "" when it can be merged."""
    if is_merge_root(obj):
        return f"own {PREFIX} group"
    if logical_name(obj).startswith(NO_MERGE_PREFIX):
        return f"{NO_MERGE_PREFIX} node"
    if is_root_marker(obj):
        return f"{ROOT_PREFIX} node"
    return _unmergeable(obj, skip_tags)


def _unmergeable(obj, skip_tags, is_root=False) -> str:
    """Why obj itself cannot be merged, or "" (also decides whether a group root can merge).

    A root that follows a bone rigidly can merge: the merged mesh keeps the same bone parent. A member that follows a
    bone of its own moves differently from the group, so it stays separate.
    """
    if _is_animated(obj):
        return "animated"
    if obj.type == 'ARMATURE' or any(m.type == 'ARMATURE' for m in obj.modifiers):
        return "skinned"
    if obj.parent_type == 'BONE' and not is_root:
        return "bone-parented"
    hit = skip_tags.intersection(tags.get_tags(obj))
    if hit:
        return "tag " + ", ".join(sorted(hit))
    if obj.type == 'MESH' and obj.data.shape_keys is not None and len(obj.data.shape_keys.key_blocks) > 1:
        return "shape keys"
    if obj.type not in MESH_LIKE and obj.type != 'EMPTY':
        return obj.type.lower()
    return ""


def source_material(material):
    """The artist's material behind an export copy made by the multi-exporter."""
    if material is None:
        return None
    original = material.get(ORIGINAL_DATA_KEY)
    return original if isinstance(original, bpy.types.Material) else material


def _material_kind(material) -> str:
    """Opaque and blended surfaces never share a merged mesh: transparent parts sort by their mesh centre."""
    material = source_material(material)
    if material is None:
        return "OPAQUE"
    alpha_mode = getattr(material, "msfs_alpha_mode", None)
    if alpha_mode is not None:
        return "TRANSPARENT" if alpha_mode == 'BLEND' else "OPAQUE"
    return "TRANSPARENT" if getattr(material, "surface_render_method", "") == 'BLENDED' else "OPAQUE"


class _Group:
    def __init__(self, root):
        self.root = root
        self.members = []       # mesh-like objects whose geometry is merged
        self.removed = []       # nodes the merge removes (members and pass-through empties)
        self.kept = []          # nodes that stay because a skipped node lies below them (replaced by empties)
        self.skipped = []       # (object, reason)
        self.root_reason = ""   # why the whole group stays unmerged


def _collect(group, obj, skip_tags, exported, kids):
    """Walks the children of obj (kids: tags.children_map()); returns True when something below obj stays as its own
    node."""
    keeps_below = False
    for child in kids.get(obj, ()):
        if not exported(child):
            continue
        reason = skip_reason(child, skip_tags)
        if reason:
            group.skipped.append((child, reason))
            keeps_below = True
            continue
        child_keeps = _collect(group, child, skip_tags, exported, kids)
        if child.type in MESH_LIKE:
            group.members.append(child)
        if child_keeps:
            group.kept.append(child)
            keeps_below = True
        else:
            group.removed.append(child)
    return keeps_below


def merge_roots(scene, exported):
    """@MERGE_ nodes of the export, outermost first: an outer group stops at an inner one, which then merges in place."""
    roots = [obj for obj in scene.objects if exported(obj) and is_merge_root(obj)]

    def depth(obj):
        count = 0
        while obj.parent is not None:
            obj, count = obj.parent, count + 1
        return count

    return sorted(roots, key=depth)


def collect_group(root, exported, skip_tags, kids=None):
    """The root's own reason not to merge (animated, skinned, ...) leaves the whole group unmerged. kids:
    tags.children_map() of the file as it is now (taken here when not given)."""
    group = _Group(root)
    reason = _unmergeable(root, skip_tags, is_root=True)
    if reason:
        group.root_reason = reason
        return group
    if root.type in MESH_LIKE:
        group.members.append(root)
    _collect(group, root, skip_tags, exported, tags.children_map() if kids is None else kids)
    return group


def plan(scene, exported, skip_tags):
    """Merge groups as they are now: for the preview."""
    kids = tags.children_map()
    return [collect_group(root, exported, skip_tags, kids) for root in merge_roots(scene, exported)]


def _read(collection, attribute, count, width, dtype):
    values = np.empty(count * width, dtype=dtype)
    collection.foreach_get(attribute, values)
    return values


class _Buffer:
    """Geometry of one material kind, gathered from several evaluated meshes."""

    def __init__(self):
        self.positions, self.loop_starts, self.vertex_indices, self.material_indices = [], [], [], []
        # UV maps by position, not by name: MSFS materials address them by index (texCoord 0, 1), and members
        # may name the same map differently. uv_names counts the corners using each name at each position.
        self.normals, self.uvs, self.uv_names, self.colors = [], {}, {}, []
        self.vertex_count = self.loop_count = 0
        self.has_color = False

    def add(self, mesh, matrix, normal_matrix, faces, slot_globals):
        if not len(faces):
            return
        positions = _read(mesh.vertices, "co", len(mesh.vertices), 3, np.float32).reshape(-1, 3)
        loop_starts = _read(mesh.polygons, "loop_start", len(mesh.polygons), 1, np.int32)
        loop_ends = np.append(loop_starts[1:], len(mesh.loops))
        vertex_indices = _read(mesh.loops, "vertex_index", len(mesh.loops), 1, np.int32)
        corner_normals = _read(mesh.corner_normals, "vector", len(mesh.corner_normals), 3, np.float32).reshape(-1, 3)
        materials = _read(mesh.polygons, "material_index", len(mesh.polygons), 1, np.int32)

        loops = np.concatenate([np.arange(loop_starts[f], loop_ends[f]) for f in faces])
        used_vertices, remapped = np.unique(vertex_indices[loops], return_inverse=True)

        world = np.c_[positions[used_vertices], np.ones(len(used_vertices))] @ np.array(matrix).T
        self.positions.append(world[:, :3].astype(np.float32))
        self.vertex_indices.append((remapped + self.vertex_count).astype(np.int32))
        sizes = loop_ends[faces] - loop_starts[faces]
        self.loop_starts.append((np.concatenate(([0], np.cumsum(sizes)[:-1])) + self.loop_count).astype(np.int32))
        self.material_indices.append(slot_globals[np.clip(materials[faces], 0, len(slot_globals) - 1)])
        normals = corner_normals[loops] @ np.array(normal_matrix).T
        lengths = np.linalg.norm(normals, axis=1, keepdims=True)
        self.normals.append((normals / np.where(lengths > 0, lengths, 1)).astype(np.float32))

        for index, layer in enumerate(mesh.uv_layers):
            values = _read(layer.uv, "vector", len(mesh.loops), 2, np.float32).reshape(-1, 2)[loops]
            self.uvs.setdefault(index, {})[len(self.positions) - 1] = values
            names = self.uv_names.setdefault(index, {})
            names[layer.name] = names.get(layer.name, 0) + len(loops)

        color = mesh.color_attributes.active_color
        if color is not None:
            values = _read(color.data, "color", len(color.data), 4, np.float32).reshape(-1, 4)
            values = values[vertex_indices[loops]] if color.domain == 'POINT' else values[loops]
            self.colors.append(values)
            self.has_color = True
        else:
            self.colors.append(np.ones((len(loops), 4), dtype=np.float32))

        self.vertex_count += len(used_vertices)
        self.loop_count += len(loops)

    def build(self, name, materials):
        mesh = bpy.data.meshes.new(name)
        positions = np.concatenate(self.positions)
        mesh.vertices.add(len(positions))
        mesh.vertices.foreach_set("co", positions.ravel())
        mesh.loops.add(self.loop_count)
        mesh.loops.foreach_set("vertex_index", np.concatenate(self.vertex_indices))
        loop_starts = np.concatenate(self.loop_starts)
        mesh.polygons.add(len(loop_starts))
        mesh.polygons.foreach_set("loop_start", loop_starts)
        mesh.polygons.foreach_set("material_index", np.concatenate(self.material_indices))
        for material in materials:
            mesh.materials.append(material)
        mesh.update(calc_edges=True)

        for index in sorted(self.uvs):
            parts = self.uvs[index]
            names = self.uv_names[index]
            layer = mesh.uv_layers.new(name=max(names, key=names.get))
            values = np.concatenate([parts.get(index, np.zeros((len(self.normals[index]), 2), dtype=np.float32))
                                     for index in range(len(self.positions))])
            layer.uv.foreach_set("vector", values.ravel())
        if self.has_color:
            color = mesh.color_attributes.new("Color", 'FLOAT_COLOR', 'CORNER')
            color.data.foreach_set("color", np.concatenate(self.colors).ravel())
            mesh.color_attributes.active_color = color
            mesh.color_attributes.render_color_index = mesh.color_attributes.active_color_index

        mesh.polygons.foreach_set("use_smooth", np.ones(len(loop_starts), dtype=bool))
        mesh.normals_split_custom_set(np.concatenate(self.normals).tolist())
        return mesh


def _new_object(name, data, like, collections):
    obj = bpy.data.objects.new(name, data)
    for collection in collections:
        collection.objects.link(obj)
    obj.parent = like.parent
    if like.parent is not None:
        obj.parent_type = like.parent_type
        obj.parent_bone = like.parent_bone
    obj.matrix_world = like.matrix_world.copy()
    return obj


def _replace_parent(old, new):
    """Moves the children of old under new, which has the same world matrix, so their transforms do not change."""
    for child in list(old.children):
        inverse = child.matrix_parent_inverse.copy()
        child.parent = new
        child.matrix_parent_inverse = inverse


def merge_group(group, context, log, depsgraph):
    """Reads the evaluated meshes of one group and returns a function that builds the merged mesh(es) and swaps
    them into the export, returning the new objects. Reading every group before building any keeps the scene
    evaluated once: each built group adds objects, and the next evaluation re-evaluates the whole scene."""
    root = group.root
    root_name = logical_name(root)
    target = root_name[len(PREFIX):] or root_name
    collections = list(root.users_collection)
    inverse = root.matrix_world.inverted()

    materials, material_users, kinds, uv_slots = [], {}, {}, []
    buffers = {}

    def to_global(material):
        if material not in materials:
            materials.append(material)
        return materials.index(material)

    for obj in group.members:
        obj_eval = obj.evaluated_get(depsgraph)
        mesh = obj_eval.to_mesh()
        try:
            if mesh is None or not len(mesh.polygons):
                continue
            face_materials = _read(mesh.polygons, "material_index", len(mesh.polygons), 1, np.int32)
            # The evaluated object returns evaluated copies of its materials; meshes may only use the originals
            slots = [slot.material.original if slot.material else None for slot in obj_eval.material_slots] or [None]
            face_materials = np.clip(face_materials, 0, len(slots) - 1)
            used = np.unique(face_materials)
            slot_globals = np.array([to_global(slots[i]) if i in used else 0 for i in range(len(slots))],
                                    dtype=np.int32)
            face_kinds = np.array([_material_kind(slots[i]) for i in face_materials])
            _add_uv_names(uv_slots, mesh)
            for material in {slots[i] for i in used}:
                source = source_material(material)
                material_users.setdefault(source.name if source else "(none)", []).append(logical_name(obj))
            matrix = inverse @ obj.matrix_world
            normal_matrix = matrix.to_3x3().inverted_safe().transposed()
            for kind in np.unique(face_kinds):
                kinds.setdefault(kind, []).append(logical_name(obj))
                buffers.setdefault(kind, _Buffer()).add(mesh, matrix, normal_matrix,
                                                         np.nonzero(face_kinds == kind)[0], slot_globals)
        finally:
            obj_eval.to_mesh_clear()

    if not buffers:
        log(f"{root_name}: nothing to merge", warning=False)
        return lambda: []
    return lambda: _build_group(group, log, root, root_name, target, collections, materials, material_users, kinds,
                                uv_slots, buffers)


def _build_group(group, log, root, root_name, target, collections, materials, material_users, kinds, uv_slots,
                 buffers):

    # A merged mesh named like another node is renamed at the end of the export (_resolve_name_clashes)
    # Replaced originals (plain export without duplicates) give up their names so the merged objects get them
    kept_names_by_node = {node: logical_name(node) for node in group.kept}
    for obj in dict.fromkeys([root] + group.members + group.kept):
        if ORIGINAL_NAME_KEY not in obj and not obj.name.endswith(".fssmerge"):
            obj.name = obj.name + ".fssmerge"

    new_objects = []
    main = None
    for kind in ("OPAQUE", "TRANSPARENT"):
        if kind not in buffers:
            continue
        name = target if main is None else f"{target}_{kind}"
        obj = _new_object(name, buffers[kind].build(name, materials), root, collections)
        obj[ORIGINAL_NAME_KEY] = name
        obj[MERGED_FROM_KEY] = root_name
        new_objects.append(obj)
        if main is None:
            main = obj
        else:
            # A plain child of the main mesh: drop the bone parent copied from a bone-parented root
            obj.parent = main
            obj.parent_type = 'OBJECT'
            obj.parent_bone = ""
            obj.matrix_parent_inverse.identity()
            obj.matrix_basis.identity()

    # Nodes that stay because a skipped node lies below them become empties with the same world matrix
    for node in group.kept:
        empty = _new_object(kept_names_by_node[node], None, node, list(node.users_collection))
        empty.empty_display_size = 0.01
        empty[ORIGINAL_NAME_KEY] = kept_names_by_node[node]
        _replace_parent(node, empty)
        new_objects.append(empty)
        group.removed.append(node)

    _replace_parent(root, main)
    group.removed.append(root)

    merged_count = len(group.members)
    log(f"{root_name} -> {target}: {merged_count} object(s) merged into {len(buffers)} mesh(es), "
        f"{len(materials)} material(s), {len(group.skipped)} node(s) kept separate", warning=False)
    for obj, reason in group.skipped:
        log(f"  kept separate: {logical_name(obj)} ({reason})", warning=False, detail=True)
    if len(materials) > 1:
        parts = []
        for name, users in sorted(material_users.items(), key=lambda item: -len(item[1])):
            parts.append(f"{name}: {len(users)}" + (f" [{', '.join(users)}]" if len(users) <= 3 else ""))
        detail = ", ".join(parts)
        log(f"{root_name}: {len(materials)} materials merged ({detail}); check that this is intended",
            warning=True)
    if len(kinds) > 1:
        log(f"{root_name}: opaque and transparent parts found; transparent parts exported separately as "
            f"{target}_TRANSPARENT", warning=True)
    if len(uv_slots) > 2:
        log(f"{root_name}: {len(uv_slots)} UV maps; the exporter keeps only two", warning=True)
    for index, names in enumerate(uv_slots):
        if len(names) > 1:
            log(f"{root_name}: UV map {index + 1} is named differently by its members ({', '.join(names)}); "
                f"merged by position", warning=True)
    return new_objects


def run(context, exported, selected_export, log):
    """Merges every group of the export. Returns (groups merged, objects created)."""
    settings = context.scene.fss_merge
    in_export = exported
    # No Export objects never reach the glTF (decision 130): never merge them into a mesh that does
    exported = lambda obj: in_export(obj) and not tags.is_no_export(obj, context.scene)  # noqa: E731
    skip_tags = set(tags.parse_tag_list(settings.skip_tags))
    created = []
    merged = 0
    depsgraph = context.evaluated_depsgraph_get()
    pending = []
    for root in merge_roots(context.scene, exported):
        group = collect_group(root, exported, skip_tags)
        if group.root_reason:
            log(f"{logical_name(root)}: not merged ({group.root_reason} {PREFIX} node)", warning=True)
            continue
        pending.append((group, merge_group(group, context, log, depsgraph)))
    for group, build in pending:
        new_objects = build()
        if not new_objects:
            continue
        merged += 1
        for obj in group.removed:
            obj.select_set(False)
            obj.hide_set(True)
        for obj in new_objects:
            obj.hide_set(False)
            if selected_export:
                obj.select_set(True)
        created.extend(new_objects)
    if created:
        context.view_layer.update()
    return merged, created


def _strip_fss_extras(gltf2_element):
    """FSS settings are tool data, not model data: drop them from the extras that Include Extras writes (Blender 5.2
    writes registered properties such as the density marks fss_uv_density_min too). Other custom properties stay."""
    extras = getattr(gltf2_element, "extras", None)
    if isinstance(extras, dict):
        for key in [key for key in extras if key.startswith("fss_")]:
            del extras[key]
        if not extras:
            gltf2_element.extras = None


def _unique_id_data(gltf2_node):
    """The dictionary holding the node's ASOBO_unique_id "id" (the exporter wraps it in an Extension), or None."""
    extension = (gltf2_node.extensions or {}).get(UNIQUE_ID_EXTENSION)
    data = getattr(extension, "extension", extension)
    return data if isinstance(data, dict) else None


def _unique_id(gltf2_node):
    data = _unique_id_data(gltf2_node)
    return data.get("id") if data else None


def _resolve_name_clashes(nodes, marked, export_settings):
    """Gives every marker node (marked: id(node) -> its marked source name) whose exported name or unique id another
    node already has the suffix _GROUP, then _GROUP_2 and so on, and logs it; its unique id follows when it was the
    name. Nodes without a marker keep their names. Then warns about unique ids that are still shared. Returns the
    renames as (source, old name, new name)."""
    taken = set()
    for node in nodes:
        if id(node) not in marked:
            taken.update(value for value in (node.name, _unique_id(node)) if value)
    renames = []
    for node in nodes:
        if id(node) not in marked or not node.name:
            continue
        old_name, old_id = node.name, _unique_id(node)
        if old_name in taken or (old_id and old_id in taken):
            new_name, number = f"{old_name}{CLASH_SUFFIX}", 2
            while new_name in taken:
                new_name, number = f"{old_name}{CLASH_SUFFIX}_{number}", number + 1
            node.name = new_name
            if old_id == old_name:
                _unique_id_data(node)["id"] = new_name
            renames.append((marked[id(node)], old_name, new_name))
            _log(export_settings, f"{marked[id(node)]}: exported as {new_name}, as another node is already named "
                 f"{old_name}", warning=False)
        taken.update(value for value in (node.name, _unique_id(node)) if value)

    # What is left comes from names without a marker; the MSFS package compile fails on a shared unique id
    users = {}
    for node in nodes:
        value = _unique_id(node)
        if value:
            users.setdefault(value, []).append(node.name)
    for value, names in users.items():
        if len(names) > 1:
            _log(export_settings, f"{len(names)} nodes share the unique id {value} ({', '.join(names)}); the MSFS "
                 "package compile fails on it: rename one", warning=True)
    if renames:
        _log(export_settings, f"{len(renames)} marker node(s) renamed with {CLASH_SUFFIX}: their names were taken",
             warning=True)
    return renames


class glTF2ExportUserExtension:
    """Found by the glTF exporter on every enabled add-on; pre_export_hook runs before it collects the objects."""

    def gather_node_hook(self, gltf2_node, blender_object, export_settings):
        # Unmerged roots and @NOMERGE_ nodes still export: the markers never reach the glTF. Runs after the MSFS
        # exporter's node hook (enabled first), which writes msfs_original_name into the node name.
        source = gltf2_node.name
        gltf2_node.name = strip_markers(source)
        merged_from = blender_object.get(MERGED_FROM_KEY) if blender_object is not None else None
        original = blender_object.get(ORIGINAL_NAME_KEY) if isinstance(merged_from, str) else None
        if isinstance(original, str) and original != gltf2_node.name:
            # A plain export names nodes after the objects: a merged mesh whose name was taken in the scene is X.001
            data = _unique_id_data(gltf2_node)
            if data and data.get("id") == source:
                data["id"] = original
            gltf2_node.name = original
        if isinstance(merged_from, str) or (isinstance(source, str) and source != gltf2_node.name):
            # Remembered for the clash check at the end of the export; the list keeps the node alive, so its id stays
            if not hasattr(self, "_marked_nodes"):
                self._marked_nodes, self._marked_keep = {}, []
            self._marked_nodes[id(gltf2_node)] = merged_from if isinstance(merged_from, str) else source
            self._marked_keep.append(gltf2_node)
        _strip_fss_extras(gltf2_node)

    def gather_gltf_extensions_hook(self, gltf2_plan, export_settings):
        # After the MSFS exporter's own hook (enabled first), which may still rename nodes (LOD prefixes)
        marked = getattr(self, "_marked_nodes", None)
        if marked and gltf2_plan.nodes:
            _resolve_name_clashes(gltf2_plan.nodes, marked, export_settings)
        self._marked_nodes, self._marked_keep = {}, []

    def gather_mesh_hook(self, gltf2_mesh, blender_mesh, blender_object, vertex_groups, modifiers, materials,
                         export_settings):
        # Mesh data is often named after its object, marker included
        gltf2_mesh.name = strip_markers(gltf2_mesh.name)
        _strip_fss_extras(gltf2_mesh)

    def gather_material_hook(self, gltf2_material, blender_material, export_settings):
        _strip_fss_extras(gltf2_material)

    def gather_scene_hook(self, gltf2_scene, blender_scene, export_settings):
        _strip_fss_extras(gltf2_scene)

    def gather_tree_filter_tag_hook(self, vtree, export_settings):
        # After the exporter decides what to keep and before it removes the rest
        scene = bpy.context.scene
        if tags.get_mark_tags(scene, tags.NO_EXPORT_PROP):
            # No Export (UV journal decision 130): a removed node's kept children would move up to the nearest kept
            # parent, so the whole subtree goes
            stack = [uuid for uuid, node in vtree.nodes.items()
                     if node.blender_object is not None and tags.is_no_export(node.blender_object, scene)]
            while stack:
                uuid = stack.pop()
                node = vtree.nodes.get(uuid)
                if node is None or node.keep_tag is False:
                    continue
                node.keep_tag = False
                stack.extend(node.children)
        _lift_root_markers(vtree, export_settings)

    def pre_export_hook(self, export_settings):
        # light-occlusion journal decision 15: the Bake Preview's nodes and images never reach an export
        from . import ao_bake_preview
        ao_bake_preview.before_export()
        # Emissive Preview: the real emissive values on every material for the export, the preview back after it
        from . import emissive_preview
        emissive_preview.before_export()
        self._marked_nodes, self._marked_keep = {}, []
        context = bpy.context
        settings = getattr(context.scene, "fss_merge", None)
        if settings is None:
            return

        def log(message, warning, detail=False):
            _log(export_settings, message, warning, detail)

        if export_settings.get("gltf_active_collection"):
            log("export limited to the active collection: merge groups are not merged", warning=True)
            return
        selected_export = bool(export_settings.get("gltf_selected"))
        visible_export = bool(export_settings.get("gltf_visible"))
        view_layer = context.view_layer
        # A name lookup in view_layer.objects scans the collection; called for every object several times per export
        # (146,666 times for the E2 cockpit's seven LODs). Objects created later (merged meshes) use the lookup.
        view_layer_names = {obj.name for obj in view_layer.objects}

        def exported(obj):
            if obj.name not in view_layer_names and obj.name not in view_layer.objects:
                return False
            if selected_export and not obj.select_get(view_layer=view_layer):
                return False
            if visible_export and not obj.visible_get(view_layer=view_layer):
                return False
            return True

        lod_model.cull_export(context, exported, log)
        if not settings.enabled:
            return
        roots = [obj for obj in context.scene.objects if exported(obj) and is_merge_root(obj)]
        if not roots:
            return
        throwaway = bpy.app.background or all(ORIGINAL_NAME_KEY in obj for obj in roots)
        if not throwaway:
            log(f"{len(roots)} merge group(s) not merged: an interactive export of the original objects; use the "
                "MSFS 2024 multi-exporter or a background export", warning=True)
            return
        merged, created = run(context, exported, selected_export, log)
        lod_model.record_merge(created)
        log(f"{merged} merge group(s) merged, {len(created)} object(s) created for the export", warning=False)


def _lift_root_markers(vtree, export_settings):
    """Every @ROOT_ node becomes a root that is not written, so the exporter moves its kept children to the glTF root;
    grandchildren keep their parents. The exporter computes local transforms afterwards from world transforms (static
    and sampled), so the children stay in place."""
    from io_scene_gltf2.blender.exp.tree import VExportNode
    for uuid, node in list(vtree.nodes.items()):
        obj = node.blender_object
        # A bone node carries its armature object
        if obj is None or node.blender_type == VExportNode.BONE or not is_root_marker(obj):
            continue
        if node.parent_uuid is not None:
            parent = vtree.nodes[node.parent_uuid]
            parent.children.remove(uuid)
            parent.children_type.pop(uuid, None)
            node.parent_uuid = None
            node.parent_bone_uuid = None
            vtree.roots.append(uuid)
        node.keep_tag = False
        name = logical_name(obj)
        _log(export_settings, f"{name}: {len(node.children)} child node(s) moved to the glTF root", warning=False,
             detail=True)
        # A child that is not animated itself is written once, in place: motion from above it is lost
        moving = obj
        while moving is not None and not _is_animated(moving) and moving.parent_type != 'BONE':
            moving = moving.parent
        if moving is not None:
            _log(export_settings, f"{name}: {logical_name(moving)} is animated or follows a bone; its children at the "
                 "glTF root do not follow that motion", warning=True)


def _group_summary(group):
    """Counts shown in the Merge Groups tree, from the original objects (no evaluation, cheap). Faces decide, as in the
    export: a slot no face uses does not count, and faces without a material count as one (None)."""
    materials, kinds, uv_slots = [], set(), []
    for obj in group.members:
        for used in _used_materials(obj):
            material = source_material(used)
            if material not in materials:
                materials.append(material)
                kinds.add(_material_kind(material))
        if obj.type == 'MESH' and _has_geometry(obj):
            _add_uv_names(uv_slots, obj.data)
    reasons = {}
    for _obj, reason in group.skipped:
        reasons[reason] = reasons.get(reason, 0) + 1
    return materials, kinds, uv_slots, reasons


def _has_geometry(obj):
    """A mesh without faces is written as a plain node, unless a modifier other than normals may make faces for it."""
    if obj.type != 'MESH' or len(obj.data.polygons):
        return obj.type in MESH_LIKE
    return any(modifier.type not in {'WEIGHTED_NORMAL', 'NORMAL_EDIT'} for modifier in obj.modifiers)


def _used_materials(obj):
    """The materials the faces of a mesh use, None for faces without one; all slots of another mesh-like type."""
    slots = [slot.material for slot in obj.material_slots] or [None]
    if obj.type != 'MESH' or not len(obj.data.polygons):
        return slots if _has_geometry(obj) else []
    faces = _read(obj.data.polygons, "material_index", len(obj.data.polygons), 1, np.int32)
    return [slots[index] for index in np.unique(np.clip(faces, 0, len(slots) - 1))]


def _merged_mesh_count(group, kinds):
    """How many meshes the merge makes of a group: one for each of opaque and transparent faces."""
    return max(len(kinds), 1) if any(_has_geometry(obj) for obj in group.members) else 0


def _name_clashes(group, mesh_count):
    """The merged meshes named like a node that stays in the group."""
    root_name = logical_name(group.root)
    target = root_name[len(PREFIX):] or root_name
    stays = {logical_name(node) for node in group.kept} | {logical_name(obj) for obj, _ in group.skipped}
    names = [target, f"{target}_TRANSPARENT"][:mesh_count]
    return ", ".join(name for name in names if name in stays)


def _add_uv_names(uv_slots, mesh):
    """Adds the mesh's UV map names to uv_slots, a list of name lists by map position."""
    for index, layer in enumerate(mesh.uv_layers):
        if index == len(uv_slots):
            uv_slots.append([])
        if layer.name not in uv_slots[index]:
            uv_slots[index].append(layer.name)


def _uses_material(obj, test):
    return any(test(source_material(material)) for material in _used_materials(obj))


def pick_objects(group, what, value="", index=0):
    """The objects of a group behind one row of the details box: the members using a material, the members with
    transparent parts, the members with a UV map name at a map position, or the nodes kept separate for a reason. The
    value of faces without a material is empty."""
    if what == 'MATERIAL':
        return [obj for obj in group.members if _uses_material(obj, lambda material: (material.name if material else "") == value)]
    if what == 'TRANSPARENT':
        return [obj for obj in group.members
                if _uses_material(obj, lambda material: _material_kind(material) == "TRANSPARENT")]
    if what == 'UV':
        return [obj for obj in group.members if obj.type == 'MESH' and _has_geometry(obj)
                and index < len(obj.data.uv_layers)
                and obj.data.uv_layers[index].name == value]
    return [obj for obj, reason in group.skipped if reason == value]


def is_animated_object(obj, scene) -> bool:
    """An object with animation, or directly under an empty with animation (light-occlusion journal decision 63: the
    Animated tag mark is removed). The animation of a parent that is not an empty animates that parent's own
    geometry, so its children do not count."""
    def animated(item):
        return _is_animated(item)

    parent = obj.parent
    return animated(obj) or (parent is not None and parent.type == 'EMPTY' and animated(parent))


def stray_objects(scene, visible, groups, skip_tags):
    """Objects that may have missed a merge group, as (with no marker above, below a @MERGE_ or @NOMERGE_ node): visible
    objects with geometry that no group merges, not @NOMERGE_ themselves, not marked invisible, not animated, and able
    to merge."""
    members = {obj for group in groups for obj in group.members}
    stray, below = [], []
    for obj in visible:
        if (not _has_geometry(obj) or obj in members or logical_name(obj).startswith(NO_MERGE_PREFIX)
                or tags.is_marked_invisible(obj, scene) or is_animated_object(obj, scene)
                or _unmergeable(obj, skip_tags)):
            continue
        parent = obj.parent
        while parent is not None and not (is_merge_root(parent) or logical_name(parent).startswith(NO_MERGE_PREFIX)):
            parent = parent.parent
        (stray if parent is None else below).append(obj)
    return stray, below


def _row_warns(item):
    """A row with a warning triangle: what the export warns about for a group, a misplaced zone, the Unzoned row."""
    if item.kind == 'ZONE':
        return bool(item.flag)
    if item.kind == 'GROUP':
        return (bool(item.root_reason) or bool(item.name_clash) or item.material_count > 1 or item.transparent
                or any(pick.what == 'UV' for pick in item.picks))
    return item.kind == 'UNZONED'


def _set_expanded(items, before):
    """Zones open, groups closed; a row with a warning below it always opens, so Refresh never hides a warning.
    Otherwise a row keeps the state it had before the Refresh."""
    for index, item in enumerate(items):
        warns_below = False
        for below in items[index + 1:]:
            if below.depth <= item.depth:
                break
            if _row_warns(below):
                warns_below = True
                break
        default = item.kind in {'ZONE', 'UNZONED'}
        item.expanded = warns_below or before.get((item.kind, item.root), default)
        item.has_expanded = True


def _on_tree_active(settings, context):
    if 0 <= settings.active < len(settings.items):
        obj = context.scene.objects.get(settings.items[settings.active].root)
        if obj is not None and obj.visible_get():
            for other in context.selected_objects:
                other.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj


PICK_KINDS = (('MATERIAL', "Material", ""), ('TRANSPARENT', "Transparent", ""), ('UV', "UV Map", ""),
              ('KEPT', "Kept Separate", ""))


class FSS_MergePick(bpy.types.PropertyGroup):
    """One clickable row of a group's details: what it selects, and how many objects it found at Refresh."""
    what: bpy.props.EnumProperty(items=PICK_KINDS)
    value: bpy.props.StringProperty()
    index: bpy.props.IntProperty()
    count: bpy.props.IntProperty()


class FSS_MergeTreeItem(bpy.types.PropertyGroup):
    # name (built in) is the merged mesh name (the zone name for zones), so the list's name filter works
    kind: bpy.props.EnumProperty(items=(('GROUP', "Merge Group", ""), ('NOMERGE', "Stays Separate", ""),
                                        ('ZONE', "Zone", ""), ('UNZONED', "Unzoned", "")))
    root: bpy.props.StringProperty()
    # The empty of a zone row: its density mark is drawn from it and edited in place, without Refresh
    zone: bpy.props.PointerProperty(type=bpy.types.Object)
    flag: bpy.props.StringProperty()
    groups: bpy.props.IntProperty()
    depth: bpy.props.IntProperty()
    objects: bpy.props.IntProperty()
    # Zone rows: the meshes left below the zone after the merge (objects is the meshes before it)
    merged: bpy.props.IntProperty()
    material_count: bpy.props.IntProperty()
    kept: bpy.props.IntProperty()
    transparent: bpy.props.BoolProperty()
    root_reason: bpy.props.StringProperty()
    name_clash: bpy.props.StringProperty()
    picks: bpy.props.CollectionProperty(type=FSS_MergePick)
    uv_names: bpy.props.StringProperty()
    # The disclosure triangle of a row with rows below it; Refresh keeps it by kind and object name. A row saved before
    # the triangle existed reads True without anyone opening it: has_expanded tells Refresh to use the default there.
    expanded: bpy.props.BoolProperty(default=True)
    has_expanded: bpy.props.BoolProperty()


class FSS_MergeSettings(bpy.types.PropertyGroup):
    items: bpy.props.CollectionProperty(type=FSS_MergeTreeItem)
    active: bpy.props.IntProperty(update=_on_tree_active)
    scanned: bpy.props.BoolProperty()
    # The totals above the list, from the last Refresh
    zone_count: bpy.props.IntProperty()
    group_count: bpy.props.IntProperty()
    nomerge_count: bpy.props.IntProperty()
    warning_count: bpy.props.IntProperty()
    material_count: bpy.props.IntProperty()
    objects_before: bpy.props.IntProperty()  # every visible object with geometry, in a zone or not
    objects_after: bpy.props.IntProperty()
    stray_count: bpy.props.IntProperty()
    stray_below_count: bpy.props.IntProperty()
    enabled: bpy.props.BoolProperty(
        name="Merge on Export", default=True,
        description=f"At export, merge every node named {PREFIX}<name> and its subtree into one mesh named <name>")
    skip_tags: bpy.props.StringProperty(
        name="Don't Merge Tags",
        description="Objects with any of these tags (separate with ;) are never merged, with their subtree")


class FSS_OT_MergeRefresh(bpy.types.Operator):
    bl_idname = "fss.merge_refresh"
    bl_label = "Refresh"
    bl_description = ("List the zones and merge groups of the visible objects, nested as they are, without changing "
                      "anything")

    def execute(self, context):
        settings = context.scene.fss_merge
        skip_tags = set(tags.parse_tag_list(settings.skip_tags))
        visible = visible_objects(context)
        visible_set = set(visible)
        groups = plan(context.scene, visible_set.__contains__, skip_tags)
        by_root = {group.root: group for group in groups}

        def parent_group(obj):
            obj = obj.parent
            while obj is not None and obj not in by_root:
                obj = obj.parent
            return obj

        children = {}
        for group in groups:
            children.setdefault(parent_group(group.root), []).append(group.root)
        expanded = {(item.kind, item.root): item.expanded for item in settings.items if item.has_expanded}
        settings.items.clear()

        # The zone of each visible object (the nearest zone above it) and of each outermost group. A hidden zone with
        # visible groups below is still listed, so its groups are not reported as unzoned.
        zone_groups, zone_meshes, zone_merged, zoned = {}, {}, {}, {}
        for obj in visible:
            zone = nearest_zone(obj.parent)
            if zone is not None:
                if _has_geometry(obj):
                    zone_meshes[zone] = zone_meshes.get(zone, 0) + 1
                if obj in by_root:
                    zone_groups[zone] = zone_groups.get(zone, 0) + 1
        # A member leaves its own zone and the merged mesh appears at the root's: they differ for a zone inside a group
        for group in groups:
            for obj in group.members:
                if _has_geometry(obj):
                    zone = nearest_zone(obj.parent)
                    zone_merged[zone] = zone_merged.get(zone, 0) - 1
            zone = nearest_zone(group.root.parent)
            count = _merged_mesh_count(group, _group_summary(group)[1])
            zone_merged[zone] = zone_merged.get(zone, 0) + count
        for root in children.get(None, []):
            zoned.setdefault(nearest_zone(root.parent), []).append(root)
        zones = {obj for obj in visible if is_zone(obj)} | {zone for zone in zoned if zone is not None}

        def zone_flag(zone):
            """A zone never lies inside a merge group (it would be merged away) or inside another zone."""
            inside_group = inside_zone = None
            obj = zone.parent
            while obj is not None:
                if inside_group is None and is_merge_root(obj):
                    inside_group = obj
                elif inside_zone is None and is_zone(obj):
                    inside_zone = obj
                obj = obj.parent
            return "; ".join(f"inside {logical_name(obj)}" for obj in (inside_group, inside_zone) if obj is not None)

        def add(root, depth):
            group = by_root[root]
            materials, kinds, uv_slots, reasons = _group_summary(group)
            item = settings.items.add()
            item.kind = 'GROUP'
            item.name = strip_markers(logical_name(root))
            item.root = root.name
            item.depth = depth
            item.objects = len(group.members)
            item.material_count = len(materials)
            item.kept = len(group.skipped)
            item.transparent = len(kinds) > 1
            item.root_reason = group.root_reason
            item.name_clash = _name_clashes(group, _merged_mesh_count(group, kinds))
            item.uv_names = ", ".join("/".join(names) for names in uv_slots)

            def add_pick(what, value="", index=0):
                pick = item.picks.add()
                pick.what, pick.value, pick.index = what, value, index
                pick.count = len(pick_objects(group, what, value, index))

            for material in materials:
                add_pick('MATERIAL', material.name if material else "")
            if item.transparent:
                add_pick('TRANSPARENT')
            # The UV maps the export warns about: a position named differently by its members, and any third map
            for index, names in enumerate(uv_slots):
                if index >= 2 or len(names) > 1:
                    for name in names:
                        add_pick('UV', name, index)
            for reason, _count in sorted(reasons.items(), key=lambda entry: -entry[1]):
                add_pick('KEPT', reason)
            # The @NOMERGE_ nodes the merge stops at, so the artist sees what stays separate under the merged tree
            separate = [obj for obj, _reason in group.skipped if logical_name(obj).startswith(NO_MERGE_PREFIX)]
            for obj in sorted(separate, key=lambda obj: obj.name):
                item = settings.items.add()
                item.kind = 'NOMERGE'
                item.name = strip_markers(logical_name(obj))
                item.root = obj.name
                item.depth = depth + 1
            for child in sorted(children.get(root, []), key=lambda obj: obj.name):
                add(child, depth + 1)

        for zone in sorted(zones, key=lambda obj: obj.name):
            item = settings.items.add()
            item.kind = 'ZONE'
            item.name = logical_name(zone)[len(ZONE_PREFIX):] or logical_name(zone)
            item.root = zone.name
            item.zone = zone
            item.flag = zone_flag(zone)
            item.groups = zone_groups.get(zone, 0)
            item.objects = zone_meshes.get(zone, 0)
            item.merged = item.objects + zone_merged.get(zone, 0)
            for root in sorted(zoned.get(zone, []), key=lambda obj: obj.name):
                add(root, 1)
        # Decision 34 of the UV journal: a merge group's topmost marked ancestor must be a zone
        if None in zoned:
            item = settings.items.add()
            item.kind = 'UNZONED'
            item.name = "Unzoned"
            item.groups = len(zoned[None])
            for root in sorted(zoned[None], key=lambda obj: obj.name):
                add(root, 1)
        _set_expanded(settings.items, expanded)
        settings.zone_count = len(zones)
        settings.group_count = len(groups)
        settings.nomerge_count = sum(1 for item in settings.items if item.kind == 'NOMERGE')
        settings.warning_count = sum(1 for item in settings.items if _row_warns(item))
        settings.material_count = len({source_material(material) for obj in visible if obj.type in MESH_LIKE
                                       for material in _used_materials(obj)} - {None})
        settings.objects_before = sum(1 for obj in visible if _has_geometry(obj))
        settings.objects_after = settings.objects_before + sum(zone_merged.values())
        stray, below = stray_objects(context.scene, visible, groups, skip_tags)
        settings.stray_count, settings.stray_below_count = len(stray), len(below)
        settings.scanned = True
        if settings.active >= len(settings.items):
            settings.active = max(len(settings.items) - 1, 0)
        self.report({'INFO'}, f"{len(zones)} zone(s), {len(groups)} merge group(s)")
        return {'FINISHED'}


def _plural(count, word):
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _totals_text(settings):
    return (f"{_plural(settings.zone_count, 'zone')}  {settings.group_count} merge  {settings.nomerge_count} no-merge  "
            f"{_plural(settings.warning_count, 'warning')}  {_plural(settings.material_count, 'material')}")


def _objects_text(settings):
    before, after = settings.objects_before, settings.objects_after
    percent = round((after - before) * 100 / before) if before else 0
    return f"Objects: {before} -> {after} ({percent:+d}%)" if percent else f"Objects: {before} -> {after} (0%)"


def _draw_zone_mark(row, zone, text):
    """The zone empty's own density mark: the toggle, then Min and Max (greyed while the mark is off)."""
    row.prop(zone, uv_marks.OWN_PROP, text=text)
    fields = row.row(align=True)
    fields.enabled = getattr(zone, uv_marks.OWN_PROP)
    fields.prop(zone, uv_marks.MIN_PROP, text="")
    fields.prop(zone, uv_marks.MAX_PROP, text="")


class FSS_UL_MergeTree(bpy.types.UIList):
    bl_idname = "FSS_UL_merge_tree"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        for _ in range(item.depth):
            row.label(icon='BLANK1')
        items = data.items
        if index + 1 < len(items) and items[index + 1].depth > item.depth:
            row.prop(item, "expanded", text="", emboss=False,
                     icon='DISCLOSURE_TRI_DOWN' if item.expanded else 'DISCLOSURE_TRI_RIGHT')
        else:
            row.label(icon='BLANK1')
        if item.kind == 'ZONE':
            row.label(text=f"{item.name} ({item.flag})" if item.flag else item.name,
                      icon='ERROR' if item.flag else 'SHADING_BBOX')
            row.label(text=f"{item.objects} -> {item.merged} obj")
            if item.zone is not None:
                _draw_zone_mark(row, item.zone, "")
            return
        if item.kind == 'UNZONED':
            row.label(text=f"{item.name}: {item.groups} group(s) outside every {ZONE_PREFIX} empty", icon='ERROR')
            return
        if item.kind == 'NOMERGE':
            row.label(text=f"{item.name} (stays separate)", icon='UNLINKED')
            return
        if item.root_reason:
            row.label(text=f"{item.name} (not merged: {item.root_reason})", icon='ERROR')
            return
        row.label(text=item.name, icon='ERROR' if _row_warns(item) else 'MESH_DATA')
        row.label(text=f"{item.objects} obj  {item.material_count} mat  {item.kept} kept")

    def filter_items(self, context, data, propname):
        """A collapsed row hides its subtree; a name filter searches every row, collapsed or not."""
        items = getattr(data, propname)
        if self.filter_name:
            return bpy.types.UI_UL_list.filter_items_by_name(self.filter_name, self.bitflag_filter_item, items,
                                                             "name"), []
        flags = [self.bitflag_filter_item] * len(items)
        collapsed = None  # the depth of the collapsed row whose subtree is hidden
        for index, item in enumerate(items):
            if collapsed is not None and item.depth > collapsed:
                flags[index] = 0
                continue
            collapsed = None if item.expanded else item.depth
        return flags, []


class FSS_OT_MergeSelect(bpy.types.Operator):
    bl_idname = "fss.merge_select"
    bl_label = "Select"
    bl_description = "Select the visible objects of this merge group behind this row (Shift: add to the selection)"
    bl_options = {'REGISTER', 'UNDO'}

    root: bpy.props.StringProperty(name="Group")
    what: bpy.props.EnumProperty(name="What", items=PICK_KINDS)
    value: bpy.props.StringProperty(name="Value")
    index: bpy.props.IntProperty(name="Index")
    extend: bpy.props.BoolProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def invoke(self, context, event):
        self.extend = event.shift
        return self.execute(context)

    def execute(self, context):
        root = context.scene.objects.get(self.root)
        if root is None:
            self.report({'ERROR'}, f"No object '{self.root}': press Refresh")
            return {'CANCELLED'}
        view_layer = context.view_layer
        skip_tags = set(tags.parse_tag_list(context.scene.fss_merge.skip_tags))
        # Worked out from the scene as it is now, so a list older than the last edit cannot select the wrong objects
        group = collect_group(root, set(visible_objects(context)).__contains__, skip_tags)
        objects = pick_objects(group, self.what, self.value, self.index)
        if not objects:
            self.report({'WARNING'}, "No visible object matches any more: press Refresh")
            return {'CANCELLED'}
        if not self.extend:
            for obj in view_layer.objects:
                if obj.select_get(view_layer=view_layer):
                    obj.select_set(False, view_layer=view_layer)
        for obj in objects:
            obj.select_set(True, view_layer=view_layer)
        view_layer.objects.active = objects[0]
        self.report({'INFO'}, f"{len(objects)} object(s) selected")
        return {'FINISHED'}


class FSS_OT_MergeSelectStray(bpy.types.Operator):
    bl_idname = "fss.merge_select_stray"
    bl_label = "Select Stray"
    bl_options = {'REGISTER', 'UNDO'}

    below: bpy.props.BoolProperty(options={'SKIP_SAVE'})
    extend: bpy.props.BoolProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        if properties.below:
            return (f"Select the objects below a {NO_MERGE_PREFIX} node, or below another node that stays out of a "
                    f"{PREFIX} group, that nothing merges: for review, many can be meant to stay (Shift: add to the "
                    "selection)")
        return (f"Select the objects with no {PREFIX} or {NO_MERGE_PREFIX} node above them that could merge but are "
                "not marked: they may have missed a group (Shift: add to the selection)")

    def invoke(self, context, event):
        self.extend = event.shift
        return self.execute(context)

    def execute(self, context):
        scene, view_layer = context.scene, context.view_layer
        skip_tags = set(tags.parse_tag_list(scene.fss_merge.skip_tags))
        visible = visible_objects(context)
        visible_set = set(visible)
        # Worked out from the scene as it is now, so a count older than the last edit cannot select the wrong objects
        objects = stray_objects(scene, visible, plan(scene, visible_set.__contains__, skip_tags), skip_tags)[self.below]
        if not objects:
            self.report({'WARNING'}, "No such object now: press Refresh")
            return {'CANCELLED'}
        if not self.extend:
            for obj in view_layer.objects:
                if obj.select_get(view_layer=view_layer):
                    obj.select_set(False, view_layer=view_layer)
        for obj in objects:
            obj.select_set(True, view_layer=view_layer)
        view_layer.objects.active = objects[0]
        self.report({'INFO'}, f"{len(objects)} object(s) selected")
        return {'FINISHED'}


def _draw_pick(column, item, pick, text, icon):
    op = column.operator(FSS_OT_MergeSelect.bl_idname, text=f"{text}  {pick.count} obj", icon=icon)
    op.root, op.what, op.value, op.index = item.root, pick.what, pick.value, pick.index


class FSS_OT_MergeCreateGroup(bpy.types.Operator):
    bl_idname = "fss.merge_create_group"
    bl_label = "New Merge Group"
    bl_description = (f"Create an empty named {PREFIX}<name> under the selected objects' parent (or parent bone) and "
                      "parent them to it, keeping their transforms")
    bl_options = {'REGISTER', 'UNDO'}

    group_name: bpy.props.StringProperty(name="Name", default="GROUP")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.selected_objects

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        selected = list(context.selected_objects)
        active = context.active_object if context.active_object in selected else selected[0]
        owners = {(obj.parent, obj.parent_type if obj.parent else 'OBJECT', obj.parent_bone if obj.parent else "")
                  for obj in selected}
        if len(owners) > 1:
            self.report({'ERROR'}, "The selected objects have different parents or parent bones: group them separately")
            return {'CANCELLED'}
        parent, parent_type, parent_bone = owners.pop()
        empty = bpy.data.objects.new(PREFIX + self.group_name.strip(), None)
        empty.empty_display_type = 'PLAIN_AXES'
        empty.empty_display_size = 0.02
        for collection in active.users_collection:
            collection.objects.link(empty)
        # The empty takes over the selection's parent, including a parent bone, so the group moves as the parts did
        empty.parent = parent
        if parent is not None and parent_type == 'BONE':
            empty.parent_type = 'BONE'
            empty.parent_bone = parent_bone
            pose_bone = parent.pose.bones.get(parent_bone) if parent.pose else None
            if pose_bone is not None:
                empty.matrix_world = parent.matrix_world @ pose_bone.matrix
        elif parent is not None:
            empty.matrix_world = parent.matrix_world.copy()
        context.view_layer.update()
        for obj in selected:
            world = obj.matrix_world.copy()
            obj.parent = empty
            obj.parent_type = 'OBJECT'
            obj.parent_bone = ""
            obj.matrix_world = world
        self.report({'INFO'}, f"{empty.name}: {len(context.selected_objects)} object(s)")
        return {'FINISHED'}


class FSS_PT_Merge(bpy.types.Panel):
    bl_idname = "FSS_PT_merge"
    bl_label = "Zones & Merge Tree"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "FSS MSFS Tools"
    bl_order = 0

    def draw(self, context):
        layout = self.layout
        settings = context.scene.fss_merge
        layout.prop(settings, "enabled")
        row = layout.row(align=True)
        row.operator(FSS_OT_MergeCreateGroup.bl_idname, icon='EMPTY_AXIS')
        row.operator(FSS_OT_MergeRefresh.bl_idname, icon='FILE_REFRESH')
        if not settings.scanned:
            layout.label(text=f"{ZONE_PREFIX}name zones, {PREFIX}name merges, {NO_MERGE_PREFIX}name stays", icon='INFO')
            return
        if not settings.items:
            layout.label(text=f"No visible {ZONE_PREFIX} or {PREFIX} nodes", icon='INFO')
            return
        layout.label(text=_totals_text(settings))
        layout.label(text=_objects_text(settings))
        row = layout.row(align=True)
        row.operator(FSS_OT_MergeSelectStray.bl_idname, text=f"Stray: {settings.stray_count}").below = False
        row.operator(FSS_OT_MergeSelectStray.bl_idname, text=f"Below {NO_MERGE_PREFIX}: {settings.stray_below_count}").below = True
        layout.template_list(FSS_UL_MergeTree.bl_idname, "", settings, "items", settings, "active", rows=6)
        item = settings.items[settings.active] if 0 <= settings.active < len(settings.items) else None
        if item is not None and item.kind != 'GROUP':
            box = layout.box()
            if item.kind == 'ZONE':
                box.label(text=f"{item.root}: {item.groups} merge group(s), {item.objects} -> {item.merged} object(s)",
                          icon='SHADING_BBOX')
                if item.flag:
                    box.label(text=f"Zone {item.flag}", icon='ERROR')
                if item.zone is not None:
                    _draw_zone_mark(box.row(align=True), item.zone, "Density")
            elif item.kind == 'UNZONED':
                box.label(text=f"Put these groups below a {ZONE_PREFIX} empty", icon='ERROR')
            else:
                box.label(text=f"{item.root} -> {item.name}: not merged, with its subtree", icon='UNLINKED')
        elif item is not None:
            box = layout.box()
            box.label(text=f"{item.root} -> {item.name}", icon='OUTLINER_OB_EMPTY')
            if item.root_reason:
                box.label(text=f"Not merged: {item.root_reason}", icon='ERROR')
            else:
                column = box.column(align=True)
                column.label(text=f"Merged: {item.objects} object(s), {item.material_count} material(s)")
                picks = {what: [pick for pick in item.picks if pick.what == what] for what, _name, _text in PICK_KINDS}
                for pick in picks['MATERIAL']:
                    _draw_pick(column, item, pick, pick.value or "(no material)", 'MATERIAL')
                for pick in picks['TRANSPARENT']:
                    _draw_pick(column, item, pick, f"Transparent parts become {item.name}_TRANSPARENT", 'ERROR')
                if item.uv_names:
                    column.label(text=f"UV maps: {item.uv_names}", icon='ERROR' if picks['UV'] else 'GROUP_UVS')
                for pick in picks['UV']:
                    _draw_pick(column, item, pick, f"UV map {pick.index + 1}: {pick.value}", 'ERROR')
                if item.name_clash:
                    column.label(text=f"{item.name_clash}: named like a node that stays; exports with {CLASH_SUFFIX}",
                                 icon='ERROR')
                column.label(text=f"Kept separate: {item.kept}", icon='OUTLINER_OB_GROUP_INSTANCE')
                for pick in picks['KEPT']:
                    _draw_pick(column, item, pick, pick.value, 'RESTRICT_SELECT_OFF')


CLASSES = (
    FSS_MergePick,
    FSS_MergeTreeItem,
    FSS_MergeSettings,
    FSS_OT_MergeRefresh,
    FSS_UL_MergeTree,
    FSS_OT_MergeSelect,
    FSS_OT_MergeSelectStray,
    FSS_OT_MergeCreateGroup,
    FSS_PT_Merge,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.fss_merge = bpy.props.PointerProperty(type=FSS_MergeSettings)


def unregister():
    del bpy.types.Scene.fss_merge
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
