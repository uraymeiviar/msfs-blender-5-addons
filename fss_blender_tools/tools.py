"""Tools: scene authoring helpers for parenting, object origins and mesh names.

Add Parent inserts one empty parent above the selected siblings, at the active object's location and rotation (unit
scale), taking over their parent and the active object's collections while keeping world transforms. Naming supports
Manual (default <ActiveObjectName>_PARENT), Suffix (default _PARENT), Prefix (default PARENT_) and the markers @MERGE_,
@NOMERGE_ and @ZONE_ with an editable name.
Rename Meshes names the meshes of the selection and everything below it MESH_<object>, or MESH_SHARED_<first object>.
Origin to Bounding Box computes the minimum-volume oriented bounding box (OBB) of each selected object's own geometry
(children excluded), aligns the object's origin orientation to the OBB and moves its origin to the chosen point (from
8 corners, 6 face centers or 12 edge centers) without moving the geometry or any child objects in world space. In Edit
Mode the box is that of the selected vertices of each edited mesh; with faces selected, its Z is their area-weighted
normal. Create Clickspot adds a box mesh around one object (as its child) or several siblings (under their parent), on
the active object's origin axes, with the material and in the collection chosen in the panel.
"""

import itertools
import math

import bpy
import mathutils
from mathutils import Matrix, Vector
import numpy as np

CORNER_TARGETS = (
    ("CORNER_NNN", "Bottom Front Left (-X -Y -Z)", (-1.0, -1.0, -1.0)),
    ("CORNER_PNN", "Bottom Front Right (+X -Y -Z)", (1.0, -1.0, -1.0)),
    ("CORNER_NPN", "Bottom Back Left (-X +Y -Z)", (-1.0, 1.0, -1.0)),
    ("CORNER_PPN", "Bottom Back Right (+X +Y -Z)", (1.0, 1.0, -1.0)),
    ("CORNER_NNP", "Top Front Left (-X -Y +Z)", (-1.0, -1.0, 1.0)),
    ("CORNER_PNP", "Top Front Right (+X -Y +Z)", (1.0, -1.0, 1.0)),
    ("CORNER_NPP", "Top Back Left (-X +Y +Z)", (-1.0, 1.0, 1.0)),
    ("CORNER_PPP", "Top Back Right (+X +Y +Z)", (1.0, 1.0, 1.0)),
)

FACE_TARGETS = (
    ("FACE_NZ", "Bottom (-Z)", (0.0, 0.0, -1.0)),
    ("FACE_PZ", "Top (+Z)", (0.0, 0.0, 1.0)),
    ("FACE_NY", "Front (-Y)", (0.0, -1.0, 0.0)),
    ("FACE_PY", "Back (+Y)", (0.0, 1.0, 0.0)),
    ("FACE_NX", "Left (-X)", (-1.0, 0.0, 0.0)),
    ("FACE_PX", "Right (+X)", (1.0, 0.0, 0.0)),
)

EDGE_TARGETS = (
    ("EDGE_0NN", "Bottom Front (0 -Y -Z)", (0.0, -1.0, -1.0)),
    ("EDGE_0PN", "Bottom Back (0 +Y -Z)", (0.0, 1.0, -1.0)),
    ("EDGE_N0N", "Bottom Left (-X 0 -Z)", (-1.0, 0.0, -1.0)),
    ("EDGE_P0N", "Bottom Right (+X 0 -Z)", (1.0, 0.0, -1.0)),
    ("EDGE_0NP", "Top Front (0 -Y +Z)", (0.0, -1.0, 1.0)),
    ("EDGE_0PP", "Top Back (0 +Y +Z)", (0.0, 1.0, 1.0)),
    ("EDGE_N0P", "Top Left (-X 0 +Z)", (-1.0, 0.0, 1.0)),
    ("EDGE_P0P", "Top Right (+X 0 +Z)", (1.0, 0.0, 1.0)),
    ("EDGE_NN0", "Front Left (-X -Y 0)", (-1.0, -1.0, 0.0)),
    ("EDGE_PN0", "Front Right (+X -Y 0)", (1.0, -1.0, 0.0)),
    ("EDGE_NP0", "Back Left (-X +Y 0)", (-1.0, 1.0, 0.0)),
    ("EDGE_PP0", "Back Right (+X +Y 0)", (1.0, 1.0, 0.0)),
)

ALL_TARGETS = CORNER_TARGETS + FACE_TARGETS + EDGE_TARGETS
TARGET_COORDS = {item[0]: item[2] for item in ALL_TARGETS}
TARGET_LABELS = {item[0]: item[1] for item in ALL_TARGETS}
TARGET_ENUM_ITEMS = tuple((item[0], item[1], "") for item in ALL_TARGETS)

NAMING_MODES = (
    ("MANUAL", "Manual", "Type the full empty name"),
    ("SUFFIX", "Suffix", "Append the suffix to the active object's name"),
    ("PREFIX", "Prefix", "Prepend the prefix to the active object's name"),
    ("MERGE", "@MERGE_", "A merge group: @MERGE_ plus the name you type"),
    ("NOMERGE", "@NOMERGE_", "Stays out of its merge group: @NOMERGE_ plus the name you type"),
    ("ZONE", "@ZONE_", "A zone: @ZONE_ plus the name you type"),
)
MARKER_PREFIXES = {"MERGE": "@MERGE_", "NOMERGE": "@NOMERGE_", "ZONE": "@ZONE_"}
NAMING_MODE_LABELS = {item[0]: item[1] for item in NAMING_MODES}

# All 24 right-handed signed permutations of 3 basis vectors
_RIGHT_HANDED_PERMS = []
for _perm in itertools.permutations((0, 1, 2)):
    _parity = (
        (_perm[0] > _perm[1]) + (_perm[0] > _perm[2]) + (_perm[1] > _perm[2])
    ) % 2
    for _sx in (-1.0, 1.0):
        for _sy in (-1.0, 1.0):
            for _sz in (-1.0, 1.0):
                if _sx * _sy * _sz == (-1.0 if _parity else 1.0):
                    _RIGHT_HANDED_PERMS.append((_perm, (_sx, _sy, _sz)))


def _dedup_axes(candidates, limit=24, cos_tol=0.9995):
    """Keeps up to limit unit vectors that are not parallel or anti-parallel within cos_tol."""
    kept = []
    for vec in candidates:
        norm = float(np.linalg.norm(vec))
        if norm < 1e-8:
            continue
        unit = vec / norm
        if any(abs(float(np.dot(unit, prev))) >= cos_tol for prev in kept):
            continue
        kept.append(unit)
        if len(kept) >= limit:
            break
    return kept


def _world_points_and_axes(obj, depsgraph):
    """Returns (world_pts, candidate_axes) for obj's own geometry (children not included), or (None, None)."""
    mat = np.array(obj.matrix_world, dtype=np.float64)
    linear = mat[:3, :3]
    translation = mat[:3, 3]
    rot_ref = np.array(obj.matrix_world.to_quaternion().to_matrix(), dtype=np.float64)
    base_axes = [rot_ref[:, 0], rot_ref[:, 1], rot_ref[:, 2],
                 np.array((1.0, 0.0, 0.0)), np.array((0.0, 1.0, 0.0)), np.array((0.0, 0.0, 1.0))]

    mesh = obj.data if obj.type == 'MESH' else None
    temp_eval = None
    if mesh is None:
        if obj.data is None or not hasattr(obj.data, "transform"):
            return None, None
        temp_eval = obj.evaluated_get(depsgraph) if depsgraph is not None else obj
        try:
            mesh = temp_eval.to_mesh()
        except RuntimeError:
            mesh = None

    try:
        if mesh is not None and len(mesh.vertices) > 0:
            local_pts = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
            mesh.vertices.foreach_get("co", local_pts)
            local_pts = local_pts.reshape(-1, 3).astype(np.float64)
            world_pts = local_pts @ linear.T + translation

            extra_axes = []
            if len(mesh.polygons) > 0:
                normals = np.empty(len(mesh.polygons) * 3, dtype=np.float32)
                areas = np.empty(len(mesh.polygons), dtype=np.float32)
                mesh.polygons.foreach_get("normal", normals)
                mesh.polygons.foreach_get("area", areas)
                normals = normals.reshape(-1, 3).astype(np.float64)
                normal_mat = np.linalg.inv(linear).T if abs(np.linalg.det(linear)) > 1e-12 else rot_ref
                order = np.argsort(-areas)[:64]
                extra_axes.extend(_dedup_axes(normals[order] @ normal_mat.T, limit=12))
            if len(mesh.edges) > 0:
                edges = np.empty(len(mesh.edges) * 2, dtype=np.int32)
                mesh.edges.foreach_get("vertices", edges)
                edges = edges.reshape(-1, 2)
                vecs = world_pts[edges[:, 1]] - world_pts[edges[:, 0]]
                lengths = np.linalg.norm(vecs, axis=1)
                order = np.argsort(-lengths)[:64]
                extra_axes.extend(_dedup_axes(vecs[order], limit=12))
        else:
            if not hasattr(obj, "bound_box"):
                return None, None
            local_pts = np.array([tuple(c) for c in obj.bound_box], dtype=np.float64)
            world_pts = local_pts @ linear.T + translation
            extra_axes = []
    finally:
        if temp_eval is not None:
            temp_eval.to_mesh_clear()

    if len(world_pts) >= 3:
        centered = world_pts - world_pts.mean(axis=0)
        _vals, vecs = np.linalg.eigh(centered.T @ centered)
        base_axes.extend([vecs[:, 0], vecs[:, 1], vecs[:, 2]])

    return world_pts, _dedup_axes(base_axes + extra_axes, limit=32)


def _frame_from_axis(axis, pts_for_hull):
    """Builds the 3x3 orthonormal frame [x, y, z] whose z is axis and (x, y) is the exact 2D minimum box via box_fit_2d."""
    vz = Vector(axis).normalized()
    vu = vz.orthogonal().normalized()
    vv = vz.cross(vu).normalized()
    u = np.array(vu, dtype=np.float64)
    v = np.array(vv, dtype=np.float64)
    z = np.array(vz, dtype=np.float64)
    pts_2d = np.column_stack((pts_for_hull @ u, pts_for_hull @ v))
    angle = mathutils.geometry.box_fit_2d(pts_2d.tolist())
    c, s = math.cos(-angle), math.sin(-angle)
    x = c * u + s * v
    y = -s * u + c * v
    return np.column_stack((x, y, z))


def _box_score(world_pts, frame, fixed_scale):
    """Scores a 3x3 orthonormal frame by bounding box volume, with surface area and extent sum for flat/thin meshes."""
    proj = world_pts @ frame
    extents = np.maximum(proj.max(axis=0) - proj.min(axis=0), 0.0)
    e = extents / fixed_scale
    volume = float(e[0] * e[1] * e[2])
    area = float(e[0] * e[1] + e[1] * e[2] + e[2] * e[0])
    length = float(e[0] + e[1] + e[2])
    return volume + 1e-4 * area + 1e-8 * length


def _align_axes_to_reference(frame, ref_frame):
    """Picks the right-handed signed permutation of frame's columns closest to ref_frame."""
    best_frame = frame
    best_trace = -4.0
    for perm, signs in _RIGHT_HANDED_PERMS:
        cand = np.column_stack((
            frame[:, perm[0]] * signs[0],
            frame[:, perm[1]] * signs[1],
            frame[:, perm[2]] * signs[2],
        ))
        trace = float(np.trace(cand.T @ ref_frame))
        if trace > best_trace:
            best_trace = trace
            best_frame = cand
    return best_frame


def compute_obb(obj, depsgraph):
    """Returns (rotation_matrix_3x3, b_min_3, b_max_3) of obj's minimum-volume OBB in world space, or None."""
    world_pts, axes = _world_points_and_axes(obj, depsgraph)
    if world_pts is None or len(world_pts) == 0:
        return None
    ref_frame = np.array(obj.matrix_world.to_quaternion().to_matrix(), dtype=np.float64)
    return _obb_of_points(world_pts, axes, ref_frame)


def compute_box_on_axes(objects, depsgraph, ref_obj):
    """The box around the own geometry of the objects on ref_obj's origin axes (rotation only, scale left out):
    (rotation_matrix_3x3, b_min_3, b_max_3) in world space, or None without geometry."""
    all_pts = []
    for obj in objects:
        world_pts, _axes = _world_points_and_axes(obj, depsgraph)
        if world_pts is not None and len(world_pts):
            all_pts.append(world_pts)
    if not all_pts:
        return None
    frame = np.array(ref_obj.matrix_world.to_quaternion().to_matrix(), dtype=np.float64)
    proj = np.concatenate(all_pts) @ frame
    return Matrix(frame.tolist()), proj.min(axis=0), proj.max(axis=0)


def _turn_about_z_to_reference(frame, ref_frame):
    """Of the four quarter turns of frame about its own z, the one whose axes are closest to ref_frame."""
    x, y, z = frame[:, 0], frame[:, 1], frame[:, 2]
    turns = [np.column_stack((a, b, z)) for a, b in ((x, y), (y, -x), (-x, -y), (-y, x))]
    return max(turns, key=lambda cand: float(np.trace(cand.T @ ref_frame)))


def compute_selection_obb(obj):
    """The OBB of the selected vertices of a mesh in object mode (its edit selection), or None if nothing is selected.

    With selected faces, z is their area-weighted normal and x, y the smallest rectangle in that plane, turned to the
    object's current axes; otherwise the minimum-volume box of the selected vertices, as for whole objects.
    """
    mesh = obj.data
    count = len(mesh.vertices)
    if count == 0:
        return None
    selected = np.zeros(count, dtype=bool)
    mesh.vertices.foreach_get("select", selected)
    if not selected.any():
        return None
    mat = np.array(obj.matrix_world, dtype=np.float64)
    linear, translation = mat[:3, :3], mat[:3, 3]
    local_pts = np.empty(count * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", local_pts)
    world_pts = local_pts.reshape(-1, 3).astype(np.float64)[selected] @ linear.T + translation
    ref_frame = np.array(obj.matrix_world.to_quaternion().to_matrix(), dtype=np.float64)

    if float(np.ptp(world_pts, axis=0).max()) < 1e-9:  # one vertex, or several at one place
        proj = world_pts @ ref_frame
        return Matrix(ref_frame.tolist()), proj[0], proj[0]

    normal = None
    if len(mesh.polygons) > 0:
        face_sel = np.zeros(len(mesh.polygons), dtype=bool)
        mesh.polygons.foreach_get("select", face_sel)
        if face_sel.any():
            normals = np.empty(len(mesh.polygons) * 3, dtype=np.float32)
            areas = np.empty(len(mesh.polygons), dtype=np.float32)
            mesh.polygons.foreach_get("normal", normals)
            mesh.polygons.foreach_get("area", areas)
            normal_mat = np.linalg.inv(linear).T if abs(np.linalg.det(linear)) > 1e-12 else ref_frame
            world_normals = normals.reshape(-1, 3).astype(np.float64)[face_sel] @ normal_mat.T
            lengths = np.linalg.norm(world_normals, axis=1, keepdims=True)
            world_normals = world_normals / np.maximum(lengths, 1e-12)
            total = (world_normals * areas[face_sel].astype(np.float64)[:, None]).sum(axis=0)
            if float(np.linalg.norm(total)) < 1e-9:  # faces without area: their plain mean
                total = world_normals.sum(axis=0)
            if float(np.linalg.norm(total)) > 1e-9:
                normal = total / float(np.linalg.norm(total))

    if normal is not None:
        frame = _turn_about_z_to_reference(_frame_from_axis(normal, world_pts), ref_frame)
    else:
        axes = [ref_frame[:, 0], ref_frame[:, 1], ref_frame[:, 2]]
        if len(world_pts) >= 3:
            centered = world_pts - world_pts.mean(axis=0)
            _vals, vecs = np.linalg.eigh(centered.T @ centered)
            axes.extend([vecs[:, 0], vecs[:, 1], vecs[:, 2]])
        if len(mesh.edges) > 0:
            edges = np.empty(len(mesh.edges) * 2, dtype=np.int32)
            mesh.edges.foreach_get("vertices", edges)
            edges = edges.reshape(-1, 2)
            edges = edges[selected[edges[:, 0]] & selected[edges[:, 1]]]
            all_world = local_pts.reshape(-1, 3).astype(np.float64) @ linear.T + translation
            vecs = all_world[edges[:, 1]] - all_world[edges[:, 0]]
            order = np.argsort(-np.linalg.norm(vecs, axis=1))[:64]
            axes.extend(_dedup_axes(vecs[order], limit=12))
        if len(world_pts) == 2:  # one edge: one axis along it, the axes nearest the object's
            frame = _align_axes_to_reference(_frame_from_axis(world_pts[1] - world_pts[0], world_pts), ref_frame)
        else:
            return _obb_of_points(world_pts, _dedup_axes(axes, limit=32), ref_frame)

    proj = world_pts @ frame
    return Matrix(frame.tolist()), proj.min(axis=0), proj.max(axis=0)


def _obb_of_points(world_pts, axes, ref_frame):
    """(rotation_matrix_3x3, b_min_3, b_max_3) of the minimum-volume box over the candidate axes, axes near ref_frame."""
    fixed_scale = float(np.linalg.norm(world_pts.max(axis=0) - world_pts.min(axis=0)))
    if fixed_scale < 1e-12:
        fixed_scale = 1.0

    best_frame = ref_frame
    best_score = _box_score(world_pts, ref_frame, fixed_scale)

    # Subsample very dense meshes for the 2D rotating-calipers search; full vertices still score and bound the box
    if len(world_pts) > 4096:
        step = max(1, len(world_pts) // 4096)
        hull_pts = world_pts[::step]
    else:
        hull_pts = world_pts

    for axis in axes:
        f1 = _frame_from_axis(axis, hull_pts)
        candidates = [f1, _frame_from_axis(f1[:, 0], hull_pts), _frame_from_axis(f1[:, 1], hull_pts)]
        for cand in candidates:
            score = _box_score(world_pts, cand, fixed_scale)
            # Prefer the current orientation on ties (within floating-point noise)
            if score < best_score * (1.0 - 1e-5):
                best_score = score
                best_frame = cand

    aligned = _align_axes_to_reference(best_frame, ref_frame)
    proj = world_pts @ aligned
    b_min = proj.min(axis=0)
    b_max = proj.max(axis=0)
    rot_mat = Matrix(aligned.tolist())
    return rot_mat, b_min, b_max


def _anchor_object(context):
    """The object the new parent follows: the active object if selected, otherwise the first selected one."""
    selected = context.selected_objects
    if not selected:
        return None
    active = context.active_object
    return active if active is not None and active.select_get() else selected[0]


def _have_same_parent(objects) -> bool:
    keys = {(obj.parent, obj.parent_type, obj.parent_bone) if obj.parent is not None else None for obj in objects}
    return len(keys) <= 1


def _without_marker(name) -> str:
    for prefix in MARKER_PREFIXES.values():
        if name.startswith(prefix):
            return name[len(prefix):]
    return name


def _get_manual_name(scene):
    obj = _anchor_object(bpy.context)
    custom = scene.get("_fss_empty_parent_custom_name", "")
    custom_obj = scene.get("_fss_empty_parent_custom_obj", "")
    if obj is not None:
        if custom and custom_obj == obj.name:
            return custom
        return f"{obj.name}_PARENT"
    return custom or "EMPTY_PARENT"


def _set_manual_name(scene, value):
    obj = _anchor_object(bpy.context)
    scene["_fss_empty_parent_custom_name"] = value
    scene["_fss_empty_parent_custom_obj"] = obj.name if obj is not None else ""


def _get_marker_name(scene):
    obj = _anchor_object(bpy.context)
    custom = scene.get("_fss_empty_parent_marker_name", "")
    custom_obj = scene.get("_fss_empty_parent_marker_obj", "")
    if obj is not None:
        if custom and custom_obj == obj.name:
            return custom
        return _without_marker(obj.name)
    return custom or "GROUP"


def _set_marker_name(scene, value):
    obj = _anchor_object(bpy.context)
    scene["_fss_empty_parent_marker_name"] = value
    scene["_fss_empty_parent_marker_obj"] = obj.name if obj is not None else ""


def build_empty_parent_name(scene, obj) -> str:
    mode = scene.fss_empty_parent_mode
    if mode == 'MANUAL':
        name = scene.fss_empty_parent_manual_name.strip()
        return name if name else f"{obj.name}_PARENT"
    if mode == 'PREFIX':
        return f"{scene.fss_empty_parent_prefix}{obj.name}"
    if mode in MARKER_PREFIXES:
        name = _without_marker(scene.fss_empty_parent_marker_name.strip()) or _without_marker(obj.name)
        return f"{MARKER_PREFIXES[mode]}{name}"
    return f"{obj.name}{scene.fss_empty_parent_suffix}"


class FSS_OT_SelectEmptyParentMode(bpy.types.Operator):
    bl_idname = "fss.select_empty_parent_mode"
    bl_label = "Select Empty Parent Naming Rule"
    bl_description = "Choose how Add Parent names the new empty"

    mode: bpy.props.EnumProperty(name="Rule", items=NAMING_MODES, default="MANUAL")

    def execute(self, context):
        context.scene.fss_empty_parent_mode = self.mode
        return {'FINISHED'}


class FSS_MT_EmptyParentMode(bpy.types.Menu):
    bl_idname = "FSS_MT_empty_parent_mode"
    bl_label = "Naming Rule"

    def draw(self, context):
        layout = self.layout
        current = context.scene.fss_empty_parent_mode

        for mode_id, label, _desc in NAMING_MODES:
            icon = 'RADIOBUT_ON' if current == mode_id else 'RADIOBUT_OFF'
            layout.operator(FSS_OT_SelectEmptyParentMode.bl_idname, text=label, icon=icon).mode = mode_id


class FSS_OT_AddEmptyParent(bpy.types.Operator):
    bl_idname = "fss.add_empty_parent"
    bl_label = "Add Parent"
    bl_description = ("Insert one empty above the selected objects, at the active object's location and rotation, "
                      "keeping all world transforms. Several objects must have the same parent")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT' or not context.selected_objects:
            return False
        if not _have_same_parent(context.selected_objects):
            cls.poll_message_set("The selected objects have different parents")
            return False
        return True

    def execute(self, context):
        scene = context.scene
        selected = list(context.selected_objects)
        anchor = _anchor_object(context)
        worlds = {obj: obj.matrix_world.copy() for obj in selected}
        loc, rot, _scale = worlds[anchor].decompose()
        empty_world = Matrix.LocRotScale(loc, rot, Vector((1.0, 1.0, 1.0)))

        parent = anchor.parent
        parent_type = anchor.parent_type if parent is not None else 'OBJECT'
        parent_bone = anchor.parent_bone if parent is not None else ""

        empty = bpy.data.objects.new(build_empty_parent_name(scene, anchor), None)
        empty.empty_display_type = 'PLAIN_AXES'
        empty.empty_display_size = 0.02
        collections = list(anchor.users_collection) or [context.scene.collection]
        for collection in collections:
            collection.objects.link(empty)

        if parent is not None:
            empty.parent = parent
            empty.parent_type = parent_type
            if parent_type == 'BONE':
                empty.parent_bone = parent_bone
            context.view_layer.update()
        empty.matrix_world = empty_world
        context.view_layer.update()

        for obj in selected:
            obj.parent = empty
            obj.parent_type = 'OBJECT'
            obj.parent_bone = ""
            obj.matrix_parent_inverse.identity()
            obj.matrix_world = worlds[obj]

        context.view_layer.update()
        self.report({'INFO'}, f"Added {empty.name} above {len(selected)} object(s)")
        return {'FINISHED'}


CLICKSPOT_SUFFIX = "_CLICKSPOT"
# Corner i of the box has x, y, z at bit 0, 1, 2 of i (0: minimum, 1: maximum); faces wound outward
_BOX_FACES = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


CLICKSPOT_MIN_SIZE = 1e-5  # metres; a box thinner than this on any axis has no volume
_edit_box_cache = {}  # the last Edit Mode check, keyed by object and selection counts (polls run at every redraw)


def clickspot_name(anchor) -> str:
    return f"{_without_marker(anchor.name)}{CLICKSPOT_SUFFIX}"


def edit_selection_box(obj):
    """The box around the selected vertices of obj's edit mesh on obj's origin axes, or None without a volume."""
    import bmesh
    bm = bmesh.from_edit_mesh(obj.data)
    local = [tuple(v.co) for v in bm.verts if v.select]
    if len(local) < 4:
        return None
    mat = np.array(obj.matrix_world, dtype=np.float64)
    world_pts = np.array(local, dtype=np.float64) @ mat[:3, :3].T + mat[:3, 3]
    frame = np.array(obj.matrix_world.to_quaternion().to_matrix(), dtype=np.float64)
    proj = world_pts @ frame
    b_min, b_max = proj.min(axis=0), proj.max(axis=0)
    if float((b_max - b_min).min()) < CLICKSPOT_MIN_SIZE:
        return None
    return Matrix(frame.tolist()), b_min, b_max


def _edit_selection_has_volume(obj) -> bool:
    """edit_selection_box is not None, recomputed only when the selection counts change (moving vertices keeps it)."""
    mesh = obj.data
    key = (obj.as_pointer(), mesh.total_vert_sel, mesh.total_edge_sel, mesh.total_face_sel, len(mesh.vertices))
    if key not in _edit_box_cache:
        _edit_box_cache.clear()
        _edit_box_cache[key] = edit_selection_box(obj) is not None
    return _edit_box_cache[key]


class FSS_OT_CreateClickspot(bpy.types.Operator):
    bl_idname = "fss.create_clickspot"
    bl_label = "Create Clickspot"
    bl_description = ("Add a box mesh around the selected object (own geometry, children excluded) on its origin "
                      "axes, as its child, with the chosen material and in the chosen collection. Several objects "
                      "must have the same parent: one box around all of them on the active object's axes, under "
                      "that parent. In Edit Mode, a box around the selected vertices, as a child of the edited object")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        scene = context.scene
        if context.mode == 'EDIT_MESH':
            obj = context.edit_object
            if obj is None or obj.type != 'MESH':
                return False
        elif context.mode != 'OBJECT' or not context.selected_objects:
            return False
        elif not _have_same_parent(context.selected_objects):
            cls.poll_message_set("The selected objects have different parents")
            return False
        if scene.fss_clickspot_material is None or scene.fss_clickspot_collection is None:
            cls.poll_message_set("Choose the clickspot material and collection first")
            return False
        if context.mode == 'EDIT_MESH' and not _edit_selection_has_volume(context.edit_object):
            cls.poll_message_set("Select vertices that span a box with depth on all three axes")
            return False
        return True

    def execute(self, context):
        scene = context.scene
        edit_mode = context.mode == 'EDIT_MESH'
        if edit_mode:
            anchor = context.edit_object
            selected = [anchor]
            obb = edit_selection_box(anchor)
            if obb is None:
                self.report({'ERROR'}, "The selected vertices span no box with depth on all three axes")
                return {'CANCELLED'}
        else:
            selected = list(context.selected_objects)
            anchor = _anchor_object(context)
            depsgraph = context.evaluated_depsgraph_get()
            # On the origin axes the artist set (Origin to Bounding Box can set them), not the minimum-volume box
            obb = compute_box_on_axes(selected, depsgraph, anchor)
            if obb is None:
                self.report({'ERROR'}, "The selection has no geometry to put a clickspot around")
                return {'CANCELLED'}
        rot_mat, b_min, b_max = obb
        center = rot_mat @ Vector((0.5 * (b_min + b_max)).tolist())
        corners = [rot_mat @ Vector([float(b_max[k] if (i >> k) & 1 else b_min[k]) for k in range(3)])
                   for i in range(8)]

        name = clickspot_name(anchor)
        mesh = bpy.data.meshes.new(name)
        clickspot = bpy.data.objects.new(name, mesh)
        scene.fss_clickspot_collection.objects.link(clickspot)

        if len(selected) == 1:
            parent, parent_type, parent_bone = anchor, 'OBJECT', ""
        else:
            parent = anchor.parent
            parent_type = anchor.parent_type if parent is not None else 'OBJECT'
            parent_bone = anchor.parent_bone if parent is not None else ""
        if parent is not None:
            clickspot.parent = parent
            clickspot.parent_type = parent_type
            if parent_type == 'BONE':
                clickspot.parent_bone = parent_bone
        context.view_layer.update()
        clickspot.matrix_world = Matrix.LocRotScale(center, rot_mat.to_quaternion(), Vector((1.0, 1.0, 1.0)))
        context.view_layer.update()

        # The corners through the object's actual matrix, so a parent with non-uniform scale does not skew the box
        to_local = clickspot.matrix_world.inverted_safe()
        mesh.from_pydata([tuple(to_local @ corner) for corner in corners], [], _BOX_FACES)
        mesh.update()
        mesh.materials.append(scene.fss_clickspot_material)

        # In Edit Mode the artist stays in the mesh, with its selection
        if not edit_mode and clickspot.name in context.view_layer.objects:
            for obj in selected:
                obj.select_set(False)
            clickspot.select_set(True)
            context.view_layer.objects.active = clickspot
        self.report({'INFO'}, f"Created {clickspot.name} in {scene.fss_clickspot_collection.name}")
        return {'FINISHED'}


def _objects_below(roots) -> set:
    """The roots and every object below them, hidden ones too. One pass over the file: obj.children scans it each time."""
    children = {}
    for obj in bpy.data.objects:
        if obj.parent is not None:
            children.setdefault(obj.parent, []).append(obj)
    found = set()
    stack = list(roots)
    while stack:
        obj = stack.pop()
        if obj not in found:
            found.add(obj)
            stack.extend(children.get(obj, ()))
    return found


def _mesh_name_for(users) -> str:
    """MESH_<node>, or MESH_SHARED_<first node> for a mesh with several users; markers are left out."""
    names = sorted(_without_marker(obj.name) for obj in users)
    return f"MESH_SHARED_{names[0]}" if len(names) > 1 else f"MESH_{names[0]}"


class FSS_OT_RenameMeshes(bpy.types.Operator):
    bl_idname = "fss.rename_meshes"
    bl_label = "Rename Meshes"
    bl_description = ("Name the meshes of the selected objects and everything below them MESH_<object>. A mesh used by "
                      "several objects in the file becomes MESH_SHARED_<first object>, for all of its users")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(context.selected_objects)

    def execute(self, context):
        users = {}
        for obj in bpy.data.objects:
            if obj.type == 'MESH':
                users.setdefault(obj.data, []).append(obj)
        meshes = {obj.data for obj in _objects_below(context.selected_objects) if obj.type == 'MESH'}
        editable = [mesh for mesh in meshes if mesh.library is None and mesh.override_library is None]
        if not editable:
            self.report({'WARNING'}, "No meshes to rename in the selection")
            return {'CANCELLED'}
        wanted = {mesh: _mesh_name_for(users[mesh]) for mesh in editable}
        changing = [mesh for mesh in editable if mesh.name != wanted[mesh]]
        # Through temporary names, so that meshes swapping names do not take each other's name
        for index, mesh in enumerate(changing):
            mesh.name = f"FSS_RENAME_{index}"
        for mesh in sorted(changing, key=wanted.get):
            mesh.name = wanted[mesh]
        taken = sum(mesh.name != wanted[mesh] for mesh in changing)

        message = f"Renamed {len(changing)} mesh(es)"
        for count, text in ((len(editable) - len(changing), "already named"), (len(meshes) - len(editable), "linked, skipped"),
                            (taken, "name taken or too long, Blender changed it")):
            if count:
                message += f"; {count} {text}"
        self.report({'WARNING'} if taken else {'INFO'}, message)
        return {'FINISHED'}


class FSS_OT_SelectOriginTarget(bpy.types.Operator):
    bl_idname = "fss.select_origin_target"
    bl_label = "Select Origin Target"
    bl_description = "Choose the bounding box target position for Origin to Bounding Box"

    target: bpy.props.EnumProperty(name="Position", items=TARGET_ENUM_ITEMS, default="FACE_NZ")

    def execute(self, context):
        context.scene.fss_origin_target = self.target
        return {'FINISHED'}


class FSS_OT_OriginToBounds(bpy.types.Operator):
    bl_idname = "fss.origin_to_bounds"
    bl_label = "Origin to Bounding Box"
    bl_description = ("Move the selected objects' origins to the chosen point of their oriented bounding box "
                      "(own geometry only, children excluded) and align the origin orientation to the bounding box. "
                      "In Edit Mode, the box of the selected vertices, edges or faces; with faces selected, Z "
                      "follows their normal")
    bl_options = {'REGISTER', 'UNDO'}

    target: bpy.props.EnumProperty(name="Position", items=TARGET_ENUM_ITEMS, default="FACE_NZ")

    @classmethod
    def poll(cls, context):
        if context.mode == 'EDIT_MESH':
            return any(obj.type == 'MESH' for obj in context.objects_in_mode)
        return context.mode == 'OBJECT' and bool(context.selected_objects)

    def execute(self, context):
        if context.mode != 'EDIT_MESH':
            return self._run(context, list(context.selected_objects), selection=False)
        # The edit mesh reaches obj.data, with its selection, only in object mode; back to Edit Mode afterwards
        objects = [obj for obj in context.objects_in_mode if obj.type == 'MESH']
        bpy.ops.object.mode_set(mode='OBJECT')
        try:
            return self._run(context, objects, selection=True)
        finally:
            bpy.ops.object.mode_set(mode='EDIT')

    def _run(self, context, objects, selection):
        target_id = self.target or context.scene.fss_origin_target
        coords = np.array(TARGET_COORDS[target_id], dtype=np.float64)
        depsgraph = context.evaluated_depsgraph_get()
        changed = 0
        skipped = 0

        for obj in objects:
            if obj.library is not None or obj.override_library is not None or obj.data is None:
                skipped += 1
                continue
            if not hasattr(obj.data, "transform") or obj.data.library is not None:
                skipped += 1
                continue

            obb = compute_selection_obb(obj) if selection else compute_obb(obj, depsgraph)
            if obb is None:
                skipped += 1
                continue
            rot_mat, b_min, b_max = obb
            center = 0.5 * (b_min + b_max)
            half = 0.5 * (b_max - b_min)
            target_obb = center + coords * half
            origin_world = rot_mat @ Vector(target_obb.tolist())

            old_world = obj.matrix_world.copy()
            _old_loc, _old_rot, old_scale = old_world.decompose()
            new_world = Matrix.LocRotScale(origin_world, rot_mat.to_quaternion(), old_scale)
            delta = new_world.inverted_safe() @ old_world

            if obj.data.users > 1:
                obj.data = obj.data.copy()
            if obj.type == 'MESH':
                obj.data.transform(delta, shape_keys=True)
                obj.data.update()
            else:
                obj.data.transform(delta)

            child_inverses = [
                (child, child.matrix_parent_inverse.copy())
                for child in obj.children
                if child.parent_type == 'OBJECT'
            ]
            obj.matrix_world = new_world
            for child, parent_inv in child_inverses:
                child.matrix_parent_inverse = delta @ parent_inv

            changed += 1

        context.view_layer.update()
        if changed:
            if context.scene.transform_orientation_slots:
                context.scene.transform_orientation_slots[0].type = 'LOCAL'
            label = TARGET_LABELS.get(target_id, target_id)
            msg = f"Origin set to {label} on {changed} object(s)"
            if skipped:
                msg += f" ({skipped} skipped)"
            self.report({'INFO'}, msg)
        else:
            self.report({'WARNING'}, "Nothing selected in the edited meshes" if selection
                        else "No editable geometry objects selected")
            return {'CANCELLED'}
        return {'FINISHED'}


class FSS_MT_OriginBoundsCorners(bpy.types.Menu):
    bl_idname = "FSS_MT_origin_bounds_corners"
    bl_label = "Corners"

    def draw(self, context):
        layout = self.layout
        current = context.scene.fss_origin_target
        for target_id, label, _coords in CORNER_TARGETS:
            icon = 'RADIOBUT_ON' if current == target_id else 'RADIOBUT_OFF'
            layout.operator(FSS_OT_SelectOriginTarget.bl_idname, text=label, icon=icon).target = target_id


class FSS_MT_OriginBoundsFaces(bpy.types.Menu):
    bl_idname = "FSS_MT_origin_bounds_faces"
    bl_label = "Face-Center"

    def draw(self, context):
        layout = self.layout
        current = context.scene.fss_origin_target
        for target_id, label, _coords in FACE_TARGETS:
            icon = 'RADIOBUT_ON' if current == target_id else 'RADIOBUT_OFF'
            layout.operator(FSS_OT_SelectOriginTarget.bl_idname, text=label, icon=icon).target = target_id


class FSS_MT_OriginBoundsEdges(bpy.types.Menu):
    bl_idname = "FSS_MT_origin_bounds_edges"
    bl_label = "Edge-Center"

    def draw(self, context):
        layout = self.layout
        current = context.scene.fss_origin_target
        for target_id, label, _coords in EDGE_TARGETS:
            icon = 'RADIOBUT_ON' if current == target_id else 'RADIOBUT_OFF'
            layout.operator(FSS_OT_SelectOriginTarget.bl_idname, text=label, icon=icon).target = target_id


class FSS_MT_OriginToBounds(bpy.types.Menu):
    bl_idname = "FSS_MT_origin_to_bounds"
    bl_label = "Origin Target"

    def draw(self, context):
        layout = self.layout
        layout.menu(FSS_MT_OriginBoundsCorners.bl_idname, icon='VERTEXSEL')
        layout.menu(FSS_MT_OriginBoundsFaces.bl_idname, icon='FACESEL')
        layout.menu(FSS_MT_OriginBoundsEdges.bl_idname, icon='EDGESEL')


class FSS_PT_Tools(bpy.types.Panel):
    bl_idname = "FSS_PT_tools"
    bl_label = "General"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "FSS Tools"
    bl_order = 0
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        # Row 1: [Add Parent] [Name: mode pulldown] [Text input]; the label is in the pulldown, so it leaves no gap
        mode = scene.fss_empty_parent_mode
        split = layout.split(factor=0.28, align=True)
        split.operator(FSS_OT_AddEmptyParent.bl_idname, text="Add Parent", icon='EMPTY_AXIS')
        name_split = split.split(factor=0.42, align=True)
        name_split.menu(FSS_MT_EmptyParentMode.bl_idname, text=f"Name: {NAMING_MODE_LABELS.get(mode, mode)}")
        if mode == 'MANUAL':
            name_split.prop(scene, "fss_empty_parent_manual_name", text="")
        elif mode == 'PREFIX':
            name_split.prop(scene, "fss_empty_parent_prefix", text="")
        elif mode in MARKER_PREFIXES:
            name_split.prop(scene, "fss_empty_parent_marker_name", text="")
        else:
            name_split.prop(scene, "fss_empty_parent_suffix", text="")
        if not _have_same_parent(context.selected_objects):
            layout.label(text="Add Parent, Clickspot: the selected objects have different parents", icon='INFO')

        # Row 2: [Origin to Bounding Box] [Target pulldown]
        target = scene.fss_origin_target
        row = layout.row(align=True)
        op = row.operator(FSS_OT_OriginToBounds.bl_idname, text="Origin to Bounding Box", icon='OBJECT_ORIGIN')
        op.target = target
        row.menu(FSS_MT_OriginToBounds.bl_idname, text=TARGET_LABELS.get(target, target))

        # Row 3: [Rename Meshes]
        layout.operator(FSS_OT_RenameMeshes.bl_idname, icon='MESH_DATA')

        # Row 4: [Create Clickspot] [Material] [Collection]; both are kept in the file
        split = layout.split(factor=0.36, align=True)
        split.operator(FSS_OT_CreateClickspot.bl_idname, text="Create Clickspot", icon='RESTRICT_SELECT_OFF')
        pickers = split.split(factor=0.5, align=True)
        pickers.prop(scene, "fss_clickspot_material", text="")
        pickers.prop(scene, "fss_clickspot_collection", text="")


CLASSES = (
    FSS_OT_SelectEmptyParentMode,
    FSS_MT_EmptyParentMode,
    FSS_OT_AddEmptyParent,
    FSS_OT_CreateClickspot,
    FSS_OT_RenameMeshes,
    FSS_OT_SelectOriginTarget,
    FSS_OT_OriginToBounds,
    FSS_MT_OriginBoundsCorners,
    FSS_MT_OriginBoundsFaces,
    FSS_MT_OriginBoundsEdges,
    FSS_MT_OriginToBounds,
    FSS_PT_Tools,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.fss_origin_target = bpy.props.EnumProperty(
        name="Origin Target", items=TARGET_ENUM_ITEMS, default="FACE_NZ",
        description="Bounding box target position used by Origin to Bounding Box",
    )
    bpy.types.Scene.fss_empty_parent_mode = bpy.props.EnumProperty(
        name="Naming Rule", items=NAMING_MODES, default="MANUAL",
        description="How Add Parent names the new empty",
    )
    bpy.types.Scene.fss_empty_parent_manual_name = bpy.props.StringProperty(
        name="Name", get=_get_manual_name, set=_set_manual_name,
        description="Empty parent name (defaults to <SelectedObjectName>_PARENT)",
    )
    bpy.types.Scene.fss_empty_parent_suffix = bpy.props.StringProperty(
        name="Suffix", default="_PARENT",
        description="Suffix appended to the active object's name",
    )
    bpy.types.Scene.fss_empty_parent_prefix = bpy.props.StringProperty(
        name="Prefix", default="PARENT_",
        description="Prefix prepended to the active object's name",
    )
    bpy.types.Scene.fss_empty_parent_marker_name = bpy.props.StringProperty(
        name="Name", get=_get_marker_name, set=_set_marker_name,
        description="The name after the marker (defaults to the active object's name)",
    )
    bpy.types.Scene.fss_clickspot_material = bpy.props.PointerProperty(
        name="Clickspot Material", type=bpy.types.Material,
        description="The material Create Clickspot gives the new box; kept in the file",
    )
    bpy.types.Scene.fss_clickspot_collection = bpy.props.PointerProperty(
        name="Clickspot Collection", type=bpy.types.Collection,
        description="The collection Create Clickspot puts the new box in; kept in the file",
    )


def unregister():
    del bpy.types.Scene.fss_clickspot_collection
    del bpy.types.Scene.fss_clickspot_material
    del bpy.types.Scene.fss_empty_parent_marker_name
    del bpy.types.Scene.fss_empty_parent_prefix
    del bpy.types.Scene.fss_empty_parent_suffix
    del bpy.types.Scene.fss_empty_parent_manual_name
    del bpy.types.Scene.fss_empty_parent_mode
    del bpy.types.Scene.fss_origin_target
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
