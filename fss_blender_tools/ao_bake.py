"""Bake panel (auto-bake journal, decision 29 and P46; named Bake, decision 76): bake masters in a second Blender,
apply them to textures. The current design: fss_blender_tools/README.md, Bake: Current Design.

FSS MSFS Tools > Bake, with its sub-panel Run (decision 75):
- Bake: AO distance (scene, decision 16), Auto Distance (decision 51), Distance Falloff (decision 53), Curvature Map
  (decision 54), the baker (Auto, FSS OptiX or Cycles: OptiX baker journal decision 22) with FSS OptiX's samples
  (decision 24) and Cycles' samples and device; poses of moving parts and the occluders (scene defaults, decisions 34
  and 35), the run mode (Hidden or Visible, decision 36); the active object's overrides (poses, occluders; Custom:
  Scene as occluder and a list whose items are added or ignored, filled by an eyedropper field or Add Selected, with
  Remove and Clear, decision 60; an item With its children covers a parent's branch, decision 63; the occluders the
  scene rule detected at the last Refresh as a tree with their parents, joined for several selected objects, with
  [+] and [-] per row (on a parent: its branch) and a button selecting the object, decisions 62, 63 and 66, with a
  Refresh button); the masters' counts (up to date,
  surroundings changed, mesh changed, missing, excluded); Select Missing, Select Stale and Missing and Stale (they
  select; the bake runs from Run); while a bake runs, object n of m with the share done (tiles and views), its name, tile, copy and pose, time
  spent and left, and Cancel (no preview of the master being baked: the FSS OptiX window shows it, OptiX baker
  decision 30); the bake reads a snapshot of the current state (unsaved changes included); the report of the last
  bake.
- Texture Target (the Apply box before decision 75): padding; a row per texture set with its state (masters complete, or the number missing or stale; faces under
  4 x); for the active row: target (ORM slot texture or separate file) and the separate file's output folder,
  name, resolution, layout, green and blue, sampling (the AO's, also roughness and metal's); while Apply Albedo or
  Apply Emissive is ticked, their own section (decision 96: in place in the base colour or emissive slot's texture,
  or a separate file with its own folder, name, resolution) and padding; Curvature Map; the problems of every ticked
  Apply channel's target (decision 97; Apply runs from Run).
- Run (decisions 75, 79, 82, 84, 85): one grid of ticks, a row each for AO, CM, Albedo, Roughness, Metal and Emissive
  (the channels off by default), Bake Selected left and Apply right, an Apply tick alert while a selected master's
  mesh changed since that bake (applied anyway, the warning line counts them); the Object box lists the channels the
  master has with their grades, and a shared mesh with several copies selected shows Bake Copy while Albedo,
  Roughness or Metal is ticked to bake (the emissive is combined over the copies, decision 87); under the grid, per
  ticked Bake of AO, Albedo, Roughness and Metal, its vertex colour source and, when ticked, Overwrite or Multiply
  (decisions 88, 89, 95; Emissive too), and once, while a source is ticked, which colour attribute they read
  (decision 91); then Fetch Albedo, Fetch ORM and Fetch Emis (decision 93), greyed with the reason; after Run, the
  Preview (light-occlusion journal decision 15, ao_bake_preview). In Edit Mode (light-occlusion journal decision 64,
  ao_bake_paint): the paint's own ticks (AO, Albedo, Alpha, Roughness, Metal, Emissive; off, and cleared at every
  entry into Edit Mode, Session 56) in place of the bake's (CM, LO and GI greyed), each with its Custom value or colour
  and Overwrite or Multiply (no Material or Vertex Color source), no Fetch; Run paints, then applies the selected
  faces when Apply is ticked and its texture sets allow it (else only the Apply is skipped, reported).
The panel draws without writing: the hashes are computed by Refresh (and before a bake), index.json is read when a
file opens and after a bake.
"""

import fnmatch
import json
import math
import os
import time

import bpy
from bpy.app.handlers import persistent

from . import ao_bake_apply as apply_mod
from . import ao_bake_blend as blend_mod
from . import ao_bake_native as native
from . import ao_bake_paint as paint_mod
from . import ao_bake_preview as preview
from . import ao_bake_queue as queue
from . import ao_bake_store as store
from . import ao_bake_values as values

DEVICES = [('CPU', 'CPU', 'Bake on the CPU'), ('GPU', 'GPU', 'Bake on the first GPU type found (OptiX, CUDA, HIP, oneAPI)')]
BAKERS = [  # OptiX baker journal decision 22
    ('AUTO', 'Auto', "FSS OptiX when it can run here (an NVIDIA GPU), else Cycles"),
    ('OPTIX', 'FSS OptiX', "The add-on's own baker of AO, LO and GI on the NVIDIA GPU (OptiX), with its own "
     "denoiser; where it cannot run, or fails, Cycles bakes and the report says why"),
    ('CYCLES', 'Cycles', "Blender's Cycles bakes every master (CPU or GPU, Device)")]
_res_items = {}  # Blender keeps no reference to a dynamic enum's strings: kept here, per material


def resolution_items(self, context):
    """A new file's size: the ORM texture's (only when the material has one), or a size of its own. The numbers
    are the static list's (ORM 0, then the sizes), so stored values keep their meaning."""
    mat = self.id_data
    size = apply_mod.orm_size(mat)
    items = []
    if size is not None:
        items.append(('ORM', f'ORM Texture Size ({size[0]} x {size[1]})',
                      "The size of the texture in the material's ORM slot", 0))
    items += [(r, f'{r} x {r}', f'{r} x {r} pixels', i + 1) for i, r in enumerate(apply_mod.RESOLUTIONS)]
    _res_items[mat.name] = items
    return items


def _res_get(self, key):
    """The stored choice; ORM Texture Size without an ORM texture: the texture set's size (UV Auto Packing)."""
    v = self.get(key, 0)
    if v == 0 and apply_mod.orm_size(self.id_data) is None:
        size = str(store.texture_size(self.id_data))
        rs = apply_mod.RESOLUTIONS
        return rs.index(size) + 1 if size in rs else rs.index('2048') + 1
    return v


def _get_resolution(self):
    return _res_get(self, 'resolution')


def _set_resolution(self, value):
    self['resolution'] = value


def _get_curv_resolution(self):
    return _res_get(self, 'curv_resolution')


def _get_normal_resolution(self):
    return _res_get(self, 'normal_resolution')


def _set_normal_resolution(self, value):
    self['normal_resolution'] = value


def _set_curv_resolution(self, value):
    self['curv_resolution'] = value


def _get_lo_loss(self):
    """Light-occlusion journal decision 30 (replacing decision 28's Light Reach): Lost per Bounce, the share of the
    light a surface does not send back, in percent: 100 x (1 - grey); the grey stays the stored setting."""
    return (1.0 - float(self.lo_grey)) * 100.0


def _set_lo_loss(self, value):
    self.lo_grey = min(max(1.0 - float(value) / 100.0, 0.0), 0.999)


def lo_loss_text(s):
    """Decision 28: what the grey means for the light, on one line: after how many bounces it is halved, and how much
    the Bounces limit cuts off."""
    import math
    g = float(s.lo_grey)
    if g <= 0.5:
        half = 'at the first bounce'
    else:
        half = f'every {math.log(0.5) / math.log(g):.0f} bounces'
    cut = g ** int(s.lo_bounces) * 100.0
    return f'Grey {g:.3f}: halves {half}' + (f'; {cut:.0f}% cut off at {int(s.lo_bounces)}' if cut >= 1.0 else '')


def _get_albedo_resolution(self):
    return _res_get(self, 'albedo_resolution')


def _set_albedo_resolution(self, value):
    self['albedo_resolution'] = value


def _get_emis_resolution(self):
    return _res_get(self, 'emis_resolution')


def _set_emis_resolution(self, value):
    self['emis_resolution'] = value


_flatten_sync = []  # light-occlusion journal decision 71: set while the copies of a shared mesh are set


def _on_flatten(settings=None):
    """Light-occlusion journal decision 54: a Flatten LO change grades the masters again (Flatten LO changed until a
    bake records it); Preview and Apply keep what the last bake recorded, so nothing is copied again. Decision 71: a
    shared mesh has one master, so one Flatten LO: the value set on one copy is set on every copy."""
    if _flatten_sync:  # a copy set by the sync below: graded once, after all of them
        return
    obj = getattr(settings, 'id_data', None)
    me = getattr(obj, 'data', None)
    if isinstance(me, bpy.types.Mesh) and me.users > 1:
        _flatten_sync.append(True)
        try:
            for o in bpy.data.objects:
                if (o is not obj and o.data is me and o.library is None
                        and o.fss_ao_bake.lo_flatten != settings.lo_flatten):
                    o.fss_ao_bake.lo_flatten = settings.lo_flatten
        finally:
            _flatten_sync.clear()
    if store._state.get('refreshed') is not None:
        store.regrade()
    _redraw(sidebar_only=True)


def _redraw(sidebar_only=False):
    """The 3D views redrawn; sidebar_only: only their sidebar (the panel's progress while a bake or an Apply runs: a
    whole 3D view of a large scene takes long to draw, and Apply drew it after every 0.1 s of work)."""
    wm = bpy.context.window_manager
    for window in getattr(wm, 'windows', ()):
        for area in window.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            if not sidebar_only:
                area.tag_redraw()
                continue
            for region in area.regions:
                if region.type == 'UI':
                    region.tag_redraw()


def _get_curv_folder(self):
    """The curvature's Output Folder: its own, else the AO's (shown in the box; stored empty, it follows the AO's)."""
    return self.get('curv_output_folder', '') or self.output_folder


def _set_curv_folder(self, value):
    self['curv_output_folder'] = '' if value == self.output_folder else value


def _get_albedo_folder(self):
    """Decision 96: the albedo's Output Folder, as the curvature's (stored empty, it follows the AO's)."""
    return self.get('albedo_output_folder', '') or self.output_folder


def _set_albedo_folder(self, value):
    self['albedo_output_folder'] = '' if value == self.output_folder else value


def _get_emis_folder(self):
    """Decision 96: the emissive's Output Folder, as the curvature's (stored empty, it follows the AO's)."""
    return self.get('emis_output_folder', '') or self.output_folder


def _set_emis_folder(self, value):
    self['emis_output_folder'] = '' if value == self.output_folder else value


VC_MODES = [  # decision 89
    ('OVERWRITE', 'Overwrite', "The master's channel becomes the vertex colour's value"),
    ('MULTIPLY', 'Multiply', "The master's channel times the vertex colour's value (1.0 changes nothing); each bake "
     "multiplies again. Without a master of the channel (or after a mesh change) the same as Overwrite"),
]


SLOT_NAMES = {'albedo': 'the Base Color texture', 'rough': "the ORM texture's green",
              'metal': "the ORM texture's blue", 'emis': 'the Emissive texture', 'ao': "the ORM texture's red"}


def _source_items(g, comp=None, key=None):
    """Decisions 99 and 100: the source of the roughness, metal, albedo or emissive bake (one choice); comp: the
    vertex colour's component (None: its colour). Bake-panel redesign hand-off 3b (decisions 10, 27): Texture Slot
    (the texture set's own texture) and Texture File (a file of the object's, through a UV map of its)."""
    vc_name = f'Vertex Color {comp}' if comp else 'Vertex Color'
    vc_desc = (f"A component of a colour attribute of the mesh (Read; {comp.lower()} unless chosen)" if comp else
               "The colour of a colour attribute of the mesh (Read)")
    what = 'value' if comp else 'colour'
    return [('MATERIAL', 'Material', f"The {g} of the object's material", 0),
            ('VERTEX_COLOR', vc_name, vc_desc, 1),
            ('CUSTOM', 'Custom', f"The object's own {g} {what} (set on the active object below), the same on every "
             "face", 2),
            ('TEXTURE_SLOT', 'Texture Slot', f"The texture in {SLOT_NAMES[key]} of the object's texture set, read "
             "through its UV map as it is (not what the material makes of it)", 3),
            ('TEXTURE_FILE', 'Texture File', "A texture file of the object's, read as it is through the UV map "
             "chosen", 4)]


def _source_get(g):
    def get(self):
        tex = int(getattr(self, f'tex_{g}', 0) or 0)  # hand-off 3b: 1 Texture Slot, 2 Texture File
        if not self.is_property_set(f'tex_{g}') and any(self.is_property_set(f'{k}_{g}') for k in ('vc', 'cv')):
            tex = 0  # decision 80: a choice stored before hand-off 3b is kept over the default (Texture Slot)
        if tex in (1, 2):
            return 2 + tex
        return 2 if getattr(self, f'cv_{g}') else (1 if getattr(self, f'vc_{g}') else 0)
    return get


def _source_set(g):
    def set_(self, value):
        setattr(self, f'vc_{g}', value == 1)
        setattr(self, f'cv_{g}', value == 2)
        setattr(self, f'tex_{g}', value - 2 if value in (3, 4) else 0)
    return set_


# hand-off 3b (decisions 10, 24, 27): To Master's sources of the AO, the curvature, LO and GI, and the component of a
# vertex colour or a texture file a grey layer reads
AO_SOURCES = [
    ('VERTEX_COLOR', 'Vertex Color', "A component of a colour attribute of the mesh (Read; red unless chosen)", 0),
    ('TEXTURE_SLOT', 'Texture Slot', "The red of the ORM texture of the object's texture set, through its UV map", 1),
    ('TEXTURE_FILE', 'Texture File', "A texture file of the object's, read as it is through the UV map chosen", 2),
    ('CUSTOM', 'Custom', "The object's own AO value, the same on every face", 3)]
CURV_SOURCES = [
    ('TEXTURE_FILE', 'Texture File', "A curvature map of the object's (0.5 flat), read through the UV map chosen", 0),
    ('VERTEX_COLOR', 'Vertex Color', "A component of a colour attribute of the mesh (Read; red unless chosen)", 1),
    ('CUSTOM', 'Custom', "The object's own curvature value (0.5 flat), the same on every face", 2)]
LO_SOURCES = [
    ('TEXTURE_FILE', 'Texture File', "A texture file of the object's, read as it is through the UV map chosen", 0),
    ('VERTEX_COLOR', 'Vertex Color', "A colour attribute of the mesh (Read)", 1)]
# bake panel hand-off 6 (decisions 11, 42, 43, 61; P-6a, P-6b): the Normal layer's To Master sources and the space
# a normal map is read in; From Master's space and Write (decision 60)
NORMAL_SOURCES = [
    ('TEXTURE_SLOT', 'Texture Slot', "The texture in the Normal slot of the object's texture set, read through its "
     "UV map", 0),
    ('TEXTURE_FILE', 'Texture File', "A normal map of the object's, read through the UV map chosen", 1),
    ('MATERIAL', 'Material', "The normal the object's material gives (its normal map, bump and the mesh), baked by "
     "Cycles in object space; costs a Cycles bake of every tile", 2),
    ('MESH', 'Mesh', "The mesh's own smooth normals: a flat normal map", 3)]
NORMAL_SPACES = [
    ('TANGENT', 'Tangent', "A tangent-space normal map (the MSFS kind): DirectX, green down, in the tangent space of "
     "its UV map", 0),
    ('OBJECT', 'Object', "An object-space normal map: each texel the normal's X, Y, Z in the object's space", 1)]
WRITE_ITEMS = [
    ('SELECTED', 'Selected Objects Only', "Writes the texels of the selected objects (where they lie over another "
     "object of the texture set, the one Apply puts on top) and their padding; every other texel stays", 1),
    ('ALL', 'All Objects Sharing the Material', "Writes every object of the texture set", 2)]
_write_items = []  # Blender keeps no reference to a dynamic enum's strings: kept here


def write_items(self, context):
    """Decision 60's Write of a texture set; Default first, naming Default Settings' Write (decision 17's form,
    "Default (Selected Objects Only)"). The numbers are the static list's, so stored values keep their meaning."""
    scene = getattr(context, 'scene', None) if context is not None else None
    s = getattr(scene if scene is not None else bpy.context.scene, 'fss_ao_bake', None)
    names = {k: n for k, n, _d, _i in WRITE_ITEMS}
    name = names.get(getattr(s, 'apply_write', 'SELECTED'), names['SELECTED'])
    _write_items[:] = [('DEFAULT', f'Default ({name})', "Default Settings' Write", 0)] + WRITE_ITEMS
    return _write_items
COMPONENT_ITEMS = [('R', 'Red', 'The red component'), ('G', 'Green', 'The green component'),
                   ('B', 'Blue', 'The blue component'), ('A', 'Alpha', 'The alpha (a file without one: 1)')]


def _comp_prop(default, what):
    return bpy.props.EnumProperty(name="Component", items=COMPONENT_ITEMS, default=default,
                                  description=f"The component of the vertex colour or the texture file {what} reads "
                                  "(a grey file's grey whatever is chosen)")


POSE_COMBINES = [  # bake-panel redesign decision 12: Frame Blending
    ('LIGHTEST', 'Most Lit', "Each pixel takes its lightest frame, so a surface that one frame leaves open stays lit; "
     "every frame is baked with all the samples (as many times slower as there are frames)"),
    ('AVERAGE', 'Average', "The frames are averaged, so a shadow only some frames have shows faintly; with Split "
     "Samples the frames share the samples"),
    ('DARKEST', 'Darkest', "Each pixel takes its darkest frame, so a shadow any frame casts stays; every frame is "
     "baked with all the samples (as many times slower as there are frames)")]  # bake panel decision 18
POSE_COMBINE_NAMES = {k: n for k, n, _d in POSE_COMBINES}


class FSS_AOBakeSettings(bpy.types.PropertyGroup):
    distance: bpy.props.FloatProperty(name="AO Distance", default=0.25, min=0.001, soft_max=1.0, unit='LENGTH',
                                      precision=3, description="How far other geometry darkens a surface, one value "
                                      "for the whole file. With Auto Distance (shown as Max Distance): the most any "
                                      "object gets; objects larger than it bake at this distance. Good values are "
                                      "about the gaps where large parts should still shade each other; a cockpit: a "
                                      "few cm to 10 cm. Changing it makes the masters it affects stale")
    auto_distance: bpy.props.BoolProperty(
        name="Auto Distance", default=True,
        description="Small objects bake with a shorter AO distance: the factor times the longest axis of the object's "
        "own box, at most AO Distance. A small part is then shaded by its own shape and what is close to it, not by "
        "everything within AO Distance. A shared mesh's copies all use the first copy's distance")
    auto_distance_factor: bpy.props.FloatProperty(
        name="Factor", default=1.0, min=0.05, soft_max=4.0, precision=2,
        description="AO distance of an object = this factor times the longest axis of its box (at most AO Distance)")
    falloff: bpy.props.BoolProperty(
        name="Distance Falloff", default=True,
        description="An occluder darkens less the farther it is: full at the surface, nothing at the AO distance "
        "(linear). Each view is baked once per step and averaged, so the bake takes about as many times longer")
    falloff_steps: bpy.props.IntProperty(
        name="Steps", default=3, min=2, max=16,
        description="Distances of the falloff baked by Cycles (FSS OptiX follows the curve exactly): with Linear the "
        "AO distance times 1/n, 2/n ... 1, other curves place them along the curve. More steps make the falloff "
        "smoother and the bake longer")
    falloff_curve: bpy.props.EnumProperty(  # decision 105
        name="Curve", default='SHARP',
        description="How an occluder's darkening fades from the surface (full) to the AO distance (none)",
        items=[('LINEAR', "Linear", "Fades evenly: an occluder at half the distance darkens half"),
               ('SHARP', "Sharp", "Fades fast, then slowly: contact shadows stay dark, farther occluders fade "
                "quickly (half the distance: a quarter)"),
               ('SMOOTH', "Smooth", "S-curve: full near the surface, a soft end at the distance (half the "
                "distance: half)"),
               ('ROOT', "Root", "Stays strong far out, then drops near the distance: darker AO (half the "
                "distance: 0.71)")])
    master_layout: bpy.props.EnumProperty(  # decision 107; bake panel redesign decisions 30, 34
        name="Master UV Layout", default='AUTO',
        description="How a new master's islands are laid out. Changing it leaves the masters as they are (shown "
        "as Layout Changed after a Refresh); their next bake lays them out anew",
        items=[('AUTO', "Fold Unwrap", "The master's own unwrap: islands grow across folds up to the Fold Angle, "
                "every face laid flat with its exact shape (no stretch). A UV change of the texture needs only Apply"),
               ('PER_FACE', "Per Face", "Every face its own island, laid flat with its exact shape: the smallest "
                "master, with the most island borders"),
               ('OBJECT_UV', "Object UV", "The object's own UV map at 4 x 4 master pixels per texel; Apply averages "
                "each texel's block. Objects whose baked faces use one texture set only (others stay on Fold "
                "Unwrap). A UV or texture size change needs a re-bake")])
    # bake panel redesign hand-off 1 (decisions 33 to 38): the layout of a new master
    fold_angle: bpy.props.FloatProperty(
        name="Fold Angle", default=math.radians(30.0), min=0.0, max=math.pi, subtype='ANGLE', precision=1,
        description="Fold Unwrap and Per Face: an island grows across a fold between two faces up to this angle. "
        "Smaller: more, flatter islands")
    shape_cut: bpy.props.FloatProperty(
        name="Shape Cut", default=0.5, min=0.0, max=1.0, precision=2,
        description="Fold Unwrap: an island takes a face only while its faces cover at least this share of the "
        "smallest rectangle around it, so long bent strips are cut into compact islands and the master gets "
        "smaller. 0: off")
    split_seams: bpy.props.BoolProperty(
        name="Split at Marked Seams", default=True,
        description="Fold Unwrap: the master's islands also split at the edges marked as seams, where a join in "
        "the texture is expected. The master's own cuts (folds, overlaps, the shape cut) come on top")
    density_mode: bpy.props.EnumProperty(
        name="Master Density", default='PX_CM',
        description="How many master pixels a new master gets",
        items=[('PX_CM', "px/cm", "Pixels per centimetre of surface, the same on every object whatever its UVs"),
               ('TEXTURE', "x Texture", "A multiple of the object's texture density (the median over its faces)")])
    density_px_cm: bpy.props.FloatProperty(
        name="px/cm", default=81.92, min=0.01, soft_min=1.0, soft_max=400.0, precision=2,
        description="Master pixels per centimetre of surface (40.96: 4,096 per metre, a pixel 0.24 mm). Twice the "
        "value: four times the pixels, the bake and Apply take about that much longer")
    density_factor: bpy.props.FloatProperty(
        name="x Texture", default=4.0, min=0.01, soft_min=0.5, soft_max=16.0, precision=2,
        description="Master pixels per texture pixel (each way), from the object's median texel density. Twice the "
        "value: four times the pixels")
    bake_ao: bpy.props.BoolProperty(
        name="AO Bake Selected", default=True,
        description="Run bakes the AO masters of the selected objects (Baker); with CM also ticked, each object's "
        "curvature is written with its AO")
    curvature: bpy.props.BoolProperty(
        name="CM Bake Selected", default=False,
        description="Run writes the curvature masters (CM) of the selected objects: each object's curvature from its geometry in "
        "its AO master's layout, no rays, seconds per object. Without AO, only objects whose AO master is up to date "
        "in mesh (its layout is used). 50 % grey flat, lighter convex, darker concave")
    curv_width: bpy.props.FloatProperty(
        name="Curvature Width", default=0.001, min=0.00001, soft_max=0.005, unit='LENGTH', precision=2,
        update=preview.on_copy_setting,
        description="How far from a sharp edge its curvature band reaches, and the width over which a smooth bend is "
        "measured, in the model's units: the same on every island. Changing it makes the curvature masters stale "
        "(bake CM; the AO is not touched)")
    # decision 56: the master denoised after its bake, guided by its geometry and its curvature master
    denoise: bpy.props.BoolProperty(
        name="Denoise", default=False,
        description="Each AO master is denoised after its bake (Method). The raw bake is kept beside it, so changing "
        "these options re-runs only the denoise (Bake Selected with AO ticked), not the rays")
    dn_method: bpy.props.EnumProperty(name="Method", default='OIDN', items=[
        ('OIDN', 'OIDN', "Intel Open Image Denoise run on each group of islands apart (islands do not bleed into "
         "one another). With FSS OptiX its own OIDN on the GPU, which also keeps each area's mean AO and moves no "
         "pixel further than its noise; with Cycles the one Blender ships, on the GPU when the bake runs on the GPU. "
         "Fast, only Strength"),
        ('FILTER', 'Surface Filter', "An edge-aware filter of our own: smooths along the surface, keeps sharp edges, "
         "curvature changes and real AO changes (contact shadows); its options below")])
    dn_strength: bpy.props.FloatProperty(
        name="Strength", default=1.0, min=0.0, max=1.0, subtype='FACTOR',
        description="How much of the filtered value replaces the baked one: 1 the filtered, 0.5 halfway, 0 the bake")
    dn_radius: bpy.props.FloatProperty(
        name="Radius", default=0.001, min=0.00001, soft_max=0.01, unit='LENGTH', precision=2,
        description="How far on the surface a pixel is averaged with others (the spread of a Gaussian in 3D). "
        "Larger: smoother, but more AO detail can be lost; it reaches at most what Max Levels allow")
    dn_levels: bpy.props.IntProperty(
        name="Max Levels", default=5, min=1, max=7,
        description="The filter's passes, each reaching twice as far (5: about 18 master pixels of spread, 7: 74). "
        "Fewer than the Radius needs are used when they reach it; more levels take longer and read more rows")
    dn_detail: bpy.props.FloatProperty(
        name="Smoothing", default=3.0, min=0.25, soft_max=8.0, precision=2,
        description="How different two pixels' AO may be, counted in their noise, and still be averaged: higher "
        "smooths more (and can soften contact shadows), lower keeps more AO detail (and more noise)")
    dn_normal: bpy.props.FloatProperty(
        name="Sharp Angle Threshold", default=0.5235988, min=0.0174533, max=3.14159, subtype='ANGLE',
        description="Pixels whose shading normals differ by more are never averaged: the faces of a sharp edge stay "
        "apart")
    dn_curv_mode: bpy.props.EnumProperty(
        name="Curvature Guide", default='SIMILAR', items=[
            ('SIMILAR', 'Similar', "A pixel counts less the more its curvature differs (by Threshold): a sharp edge's "
             "band is smoothed along the edge, not across it. Uses the object's Curvature master when it is up to "
             "date (a layer of its own, baked in the Curvature panel); without one the filter runs without it"),
            ('SHRINK', 'Shrink', "The radius shrinks with the curvature: no filtering at Threshold from flat and "
             "beyond, so edge bands and tight bends stay as baked (and keep their noise)"),
            ('OFF', 'Off', "The curvature is not used: the sharp angle and the AO difference only")])
    dn_curv_threshold: bpy.props.FloatProperty(
        name="Threshold", default=0.1, min=0.005, max=1.0, precision=3,
        description="The curvature difference (0 to 1, flat grey 0.5) that counts as different: Similar's spread, "
        "Shrink's curvature where the filter stops")
    dn_noise: bpy.props.EnumProperty(
        name="Noise", default='MEASURED', items=[
            ('MEASURED', 'Measured', "The noise is measured on the master itself (each pixel against its neighbours "
             "on the same face)"),
            ('SAMPLES', 'From Samples', "The noise expected from the sample count (v (1 - v) / samples); usually more "
             "than the bake has, so it smooths more")])
    apply_ao: bpy.props.BoolProperty(
        name="Apply AO to Texture", default=True,
        description="Run writes the selected objects' AO masters into their texture sets' AO target (Texture "
        "Target), after the bake when one is ticked")
    # light-occlusion journal decisions 38 and 39: what Apply AO writes, the AO or one of the Preview's two LO and AO
    # combinations with its M Level, Contrast, Pivot and B; the numbers keep a saved file's choice
    apply_occlusion: bpy.props.EnumProperty(
        name="Occlusion", default='AO', items=apply_mod.OCCLUSION_ITEMS,
        description="What Apply AO writes where the AO goes: the AO, or the AO combined with the LO by the formula "
        "the Preview shows under the same name, with the Preview's M Level, Contrast, Pivot and B. Texels without "
        "an LO master keep the AO. Copies the LO too, so Apply takes longer")
    # occlusion-dither journal decision 1: Default Settings' Dither of Apply AO (a texture set's Default)
    apply_dither: bpy.props.BoolProperty(
        name="Dither", default=False,
        description="Apply AO dithers the occlusion it writes where a soft gradient would show bands in the "
        "simulator, which stores the occlusion in 8 bits: each such texel moves to the 8-bit level just below or "
        "above, so the levels average to the gradient (no texel further than one level, flat areas and the padding "
        "unchanged). A texture set's Dither: Default takes this")
    apply_cm: bpy.props.BoolProperty(
        name="Apply CM to Texture", default=False,
        description="Run writes the selected objects' curvature masters into their texture sets' curvature file "
        "(16-bit grey; flat grey where no curvature master is), after the bake when one is ticked")
    # decisions 79 and 82: the material channels a bake bakes and Apply writes (AO alone by default)
    bake_albedo: bpy.props.BoolProperty(name="Albedo", default=False,
                                        description="Run bakes the selected objects' albedo from their material as it "
                                        "is now (the colour before the MSFS AO multiply)")
    bake_rough: bpy.props.BoolProperty(name="Roughness", default=False,
                                       description="Run bakes the selected objects' roughness from their material")
    bake_metal: bpy.props.BoolProperty(name="Metal", default=False,
                                       description="Run bakes the selected objects' metal from their material")
    bake_emis: bpy.props.BoolProperty(name="Emissive", default=False,
                                      description="Run bakes the selected objects' emissive colour from their material")
    # decisions 88 and 89: a channel baked from the mesh's active colour attribute instead (off by default)
    vc_ao: bpy.props.BoolProperty(name="AO from Vertex Color Red", default=False,
                                  description="Bake the AO from the red of a colour attribute of the mesh (Read), "
                                  "not traced")
    vc_albedo: bpy.props.BoolProperty(name="Albedo from Vertex Color", default=False,
                                      description="Bake the albedo from a colour attribute of the mesh (Read), not "
                                      "from the material")
    vc_rough: bpy.props.BoolProperty(name="Roughness from Vertex Color Green", default=False,
                                     description="Bake the roughness from the green of a colour attribute of the "
                                     "mesh (Read), not from the material")
    vc_attribute: bpy.props.EnumProperty(name="Read", default='ACTIVE', items=[  # decision 91
        ('SECOND', 'Second Color Attribute', "The second attribute of the mesh's Color Attributes list, whatever "
         "is active or render (the real vertex colours stay active and render). An object without one is skipped"),
        ('ACTIVE', 'Active Attribute', "The mesh's active colour attribute (the one Vertex Paint paints)")])
    vc_metal: bpy.props.BoolProperty(name="Metal from Vertex Color Blue", default=False,
                                     description="Bake the metal from the blue of a colour attribute of the mesh "
                                     "(Read), not from the material")
    vc_emis: bpy.props.BoolProperty(name="Emissive from Vertex Color", default=False,  # decision 95
                                    description="Bake the emissive colour from a colour attribute of the mesh (Read), "
                                    "not from the material")
    vc_emis_mode: bpy.props.EnumProperty(name="Mode", default='MULTIPLY', items=VC_MODES)
    vc_ao_mode: bpy.props.EnumProperty(name="Mode", default='MULTIPLY', items=VC_MODES)
    vc_albedo_mode: bpy.props.EnumProperty(name="Mode", default='MULTIPLY', items=VC_MODES)
    vc_rough_mode: bpy.props.EnumProperty(name="Mode", default='MULTIPLY', items=VC_MODES)
    vc_metal_mode: bpy.props.EnumProperty(name="Mode", default='MULTIPLY', items=VC_MODES)
    # decision 99: roughness and metal from the object's own value (Custom), one choice with Material and Vertex Color;
    # the choice kept in vc_<g> and cv_<g>, so a file's ticked vertex colour source carries over
    cv_rough: bpy.props.BoolProperty(name="Roughness from Custom Value", default=False)
    cv_metal: bpy.props.BoolProperty(name="Metal from Custom Value", default=False)
    rough_source: bpy.props.EnumProperty(name="Roughness", items=_source_items('roughness', 'Green', 'rough'),
                                         get=_source_get('rough'), set=_source_set('rough'),
                                         description="Where the roughness bake takes its value from")
    metal_source: bpy.props.EnumProperty(name="Metal", items=_source_items('metal', 'Blue', 'metal'),
                                         get=_source_get('metal'), set=_source_set('metal'),
                                         description="Where the metal bake takes its value from")
    cv_rough_mode: bpy.props.EnumProperty(name="Mode", default='OVERWRITE', items=VC_MODES)
    cv_metal_mode: bpy.props.EnumProperty(name="Mode", default='OVERWRITE', items=VC_MODES)
    # decision 100: the albedo and the emissive from the object's own colour too
    cv_albedo: bpy.props.BoolProperty(name="Albedo from Custom Color", default=False)
    cv_emis: bpy.props.BoolProperty(name="Emissive from Custom Color", default=False)
    albedo_source: bpy.props.EnumProperty(name="Albedo", items=_source_items('albedo', None, 'albedo'),
                                          get=_source_get('albedo'), set=_source_set('albedo'),
                                          description="Where the albedo bake takes its colour from")
    emis_source: bpy.props.EnumProperty(name="Emissive", items=_source_items('emissive colour', None, 'emis'),
                                        get=_source_get('emis'), set=_source_set('emis'),
                                        description="Where the emissive bake takes its colour from")
    cv_albedo_mode: bpy.props.EnumProperty(name="Mode", default='OVERWRITE', items=VC_MODES)
    cv_emis_mode: bpy.props.EnumProperty(name="Mode", default='OVERWRITE', items=VC_MODES)
    # light-occlusion journal decision 64: the AO's Custom value, painted on selected faces in Edit Mode only
    cv_ao_mode: bpy.props.EnumProperty(name="Mode", default='OVERWRITE', items=VC_MODES)
    cv_alpha_mode: bpy.props.EnumProperty(name="Mode", default='OVERWRITE', items=VC_MODES)
    tex_albedo: bpy.props.IntProperty(default=1, min=0, max=2, options={'HIDDEN'})  # hand-off 3b: <g>_source's
    tex_rough: bpy.props.IntProperty(default=1, min=0, max=2, options={'HIDDEN'})  # Texture Slot (1) or File (2)
    tex_metal: bpy.props.IntProperty(default=1, min=0, max=2, options={'HIDDEN'})
    tex_emis: bpy.props.IntProperty(default=1, min=0, max=2, options={'HIDDEN'})
    # bake-panel redesign hand-off 3b (decisions 10, 24, 27): To Master's sources of the AO, the curvature, LO and GI
    # (the channels' in <g>_source, a texture's choice kept in tex_<g>), the component a grey layer reads
    ao_source: bpy.props.EnumProperty(name="AO", items=AO_SOURCES, default='VERTEX_COLOR',
                                      description="Where To Master takes the AO from")
    curv_source: bpy.props.EnumProperty(name="Curvature", items=CURV_SOURCES, default='TEXTURE_FILE',
                                        description="Where To Master takes the curvature from")
    lo_source: bpy.props.EnumProperty(name="LO", items=LO_SOURCES, default='TEXTURE_FILE',
                                      description="Where To Master takes the LO from")
    gi_source: bpy.props.EnumProperty(name="GI", items=LO_SOURCES, default='TEXTURE_FILE',
                                      description="Where To Master takes the GI tint from")
    ao_comp: _comp_prop('R', 'AO')
    rough_comp: _comp_prop('G', 'Roughness')
    metal_comp: _comp_prop('B', 'Metal')
    curv_comp: _comp_prop('R', 'Curvature')
    lo_comp: _comp_prop('R', 'LO')
    # a job of the queue (never drawn): To Master (each layer from its source) and its Blend with Master
    to_master: bpy.props.BoolProperty(default=False, options={'HIDDEN'})
    to_blend: bpy.props.BoolProperty(default=False, options={'HIDDEN'})
    # hand-off 3b (decisions 14, 15, 24): From Master of LO and GI into the texture set's file
    apply_lo: bpy.props.BoolProperty(name="LO", default=False,
                                     description="From Master writes the LO masters into <material>.lo.png in the "
                                     "Output Folder")
    apply_gi: bpy.props.BoolProperty(name="GI", default=False,
                                     description="From Master writes the GI masters into <material>.gi.png in the "
                                     "Output Folder")
    # decision 64, Session 56 (the maintainer): the paint's own ticks in Edit Mode, never the bake's; all off, and
    # cleared at every entry into Edit Mode (clear_paint_ticks), so each paint starts with nothing ticked
    paint_ao: bpy.props.BoolProperty(name="AO", default=False,
                                     description="Run paints the object's AO value on the selected faces")
    paint_albedo: bpy.props.BoolProperty(name="Albedo", default=False,
                                         description="Run paints the object's albedo colour on the selected faces")
    paint_alpha: bpy.props.BoolProperty(name="Alpha", default=False,
                                        description="Run paints the object's albedo alpha on the selected faces (an "
                                        "albedo master with an alpha only)")
    paint_rough: bpy.props.BoolProperty(name="Roughness", default=False,
                                        description="Run paints the object's roughness on the selected faces")
    paint_metal: bpy.props.BoolProperty(name="Metal", default=False,
                                        description="Run paints the object's metal on the selected faces")
    paint_emis: bpy.props.BoolProperty(name="Emissive", default=False,
                                       description="Run paints the object's emissive colour on the selected faces")
    apply_albedo: bpy.props.BoolProperty(name="Albedo", default=False,
                                         description="Run writes the albedo masters where Texture Target's Albedo "
                                         "says: the base colour texture, or <material>.albedo.png")
    apply_rough: bpy.props.BoolProperty(name="Roughness", default=False,
                                        description="Run writes the roughness masters where Texture Target's AO "
                                        "says: the green of the ORM texture, or <material>.roughness.png")
    apply_metal: bpy.props.BoolProperty(name="Metal", default=False,
                                        description="Run writes the metal masters where Texture Target's AO says: "
                                        "the blue of the ORM texture, or <material>.metal.png")
    apply_emis: bpy.props.BoolProperty(name="Emissive", default=False,
                                       description="Run writes the emissive masters where Texture Target's Emissive "
                                       "says: the emissive texture, or <material>.emissive.png")
    # bake panel hand-off 6: the Normal layer
    bake_normal: bpy.props.BoolProperty(name="Normal", default=False,
                                        description="To Master writes the selected objects' normal masters from "
                                        "their Normal source")
    apply_normal: bpy.props.BoolProperty(name="Normal", default=False,
                                         description="From Master writes the normal masters where the texture set's "
                                         "Normal Target says: the normal texture, or <material>.normal.png")
    normal_source: bpy.props.EnumProperty(name="Normal", items=NORMAL_SOURCES, default='TEXTURE_SLOT',
                                          description="Where To Master takes the normal from")
    normal_map_space: bpy.props.EnumProperty(name="Space", items=NORMAL_SPACES, default='TANGENT',
                                             description="The space the normal map of Texture Slot or Texture File "
                                             "is in")
    normal_padding: bpy.props.IntProperty(name="Padding", default=8, min=0, max=64, subtype='PIXEL',
                                          update=preview.on_copy_setting,
                                          description="Pixels written around each island by From Master, in the "
                                          "normal map")
    apply_write: bpy.props.EnumProperty(name="Write", items=WRITE_ITEMS, default='SELECTED',
                                        description="Decision 60: what From Master writes into a texture set whose "
                                        "Write is Default")
    # light-occlusion journal decision 16 (P15 to P18): the LO and GI bakes, Cycles only, the light coming in through
    # the Light Portals
    bake_lo: bpy.props.BoolProperty(name="LO", default=False,
                                    description="Run bakes the selected objects' LO: how much of the light coming "
                                    "in through the Light Portals reaches each texel, with its bounces (grey)")
    bake_gi: bpy.props.BoolProperty(name="GI", default=False,
                                    description="Run bakes the selected objects' GI: the colour the bounced light "
                                    "takes from the surfaces it comes from (a tint)")
    lo_bounce: bpy.props.EnumProperty(name="Bounce Surfaces", default='SURFACE', items=[
        ('SURFACE', 'Surface Colour', "The light bounces off each surface's own colour"),
        ('GREY', 'Grey', "The LO bounces off every surface as the Grey value; the GI still takes the surfaces' "
         "colours")], description="What the light of the LO bake bounces off")
    lo_grey: bpy.props.FloatProperty(name="Grey", default=0.21, min=0.0, max=0.999, precision=3,  # decision 26
                                     description="Bounce Surfaces Grey: the grey every surface bounces as. "
                                     "Surface Colour: the grey of a surface without a colour to read (an empty "
                                     "material slot or a material without a Principled BSDF) only")
    lo_loss: bpy.props.FloatProperty(  # light-occlusion journal decision 30
        name="Lost per Bounce", get=_get_lo_loss, set=_set_lo_loss, min=0.1, max=100.0, precision=2,
        subtype='PERCENTAGE',
        description="Bounce Surfaces Grey: the share of the light every surface loses at each bounce (100% minus "
        "the grey). Less is lost, the further the light reaches and the brighter and flatter the LO: 10% is grey "
        "0.9, 1% is 0.99, 0.1% is 0.999. A small loss needs more Bounces")
    # light-occlusion journal decision 36: Surface Colour's calibration, the loss of each surface scaled, its hue kept
    lo_loss_scale: bpy.props.FloatProperty(
        name="Loss Scale", default=25.0, min=0.0, soft_max=200.0, precision=1, subtype='PERCENTAGE',
        description="Bounce Surfaces Surface Colour: each surface loses this share of what its own colour loses at a "
        "bounce, its hue kept (100%: the colour as it is). Below 100% the light reaches further: the LO is brighter "
        "and flatter, most in places lit only by bounces; above, darker. A calibration, not physical; a surface "
        "reflects at most 99.9%")
    # light-occlusion journal decision 60: light passes every surface by a share (its alpha times 1 - the share)
    lo_passthrough: bpy.props.BoolProperty(
        name="Allow Lights Passthrough", default=True,
        description="LO and GI: every surface lets a share of the light pass through it (both sides; Light Portals "
        "excepted), so light reaches what lies behind it. The passed light is taken from what the surface reflects: "
        "the bounces lose that share more. Off: surfaces as their alpha says")
    lo_passthrough_amount: bpy.props.FloatProperty(
        name="Passthrough", default=10.0, min=0.0, max=100.0, precision=1, subtype='PERCENTAGE',
        description="The share of the light that passes every surface (a surface's alpha times 100% minus this)")
    lo_bounces: bpy.props.IntProperty(name="Bounces", default=32, min=0, soft_min=1, max=1024,  # decision 26
                                      description="How many times the light of the LO and GI bakes bounces")
    lo_samples: bpy.props.IntProperty(name="LO Samples", default=1024, min=1, soft_max=4096,
                                      description="Cycles samples per LO master pixel")
    lo_density: bpy.props.EnumProperty(name="LO Density", default='4', items=[
        # light-occlusion journal decision 27: the AO master's own density too (four times the texels of 1/2); the
        # numbers keep the values saved files hold (1/2, 1/4, 1/8 were 0, 1, 2)
        ('1', '1/1', "The LO and GI masters at the AO master's density: the finest, the slowest bake", 3),
        ('2', '1/2', "The LO and GI masters at half the AO master's density", 0),
        ('4', '1/4', "The LO and GI masters at a quarter of the AO master's density (the texture's own)", 1),
        ('8', '1/8', "The LO and GI masters at an eighth of the AO master's density", 2)],
        description="The density of the LO and GI masters, a fraction of the AO master's")
    samples: bpy.props.IntProperty(name="Samples", default=256, min=1, soft_max=1024,
                                   description="Cycles samples per master pixel")
    channel_samples: bpy.props.IntProperty(name="Channel Samples", default=64, min=1, soft_max=256,
                                           description="Cycles samples per master pixel of the material channels "
                                           "(Albedo, Roughness, Metal, Emissive): each averages the material over "
                                           "the pixel")
    baker: bpy.props.EnumProperty(name="Baker", items=BAKERS, default='OPTIX',
                                  description="What bakes the AO, LO and GI masters. A master baked by the other baker is not "
                                  "stale; Bake Selected bakes it again")
    optix_samples: bpy.props.IntProperty(name="Samples", default=4096, min=1, soft_max=16384,
                                         description="FSS OptiX samples per master pixel")
    sample_quality: bpy.props.EnumProperty(name="Quality", default='FULL', items=[
        ('SPLIT', 'Split Samples', "Views that are averaged (a moving object's poses, a shared mesh's copies) share "
         "the samples, so the average is about as clean as one bake and costs about as much (each view at least 4)"),
        ('FULL', 'Full Quality', "Every pose and copy is baked with all the samples: less noise, as many times slower "
         "as there are views")],
        description="How the samples are spent when a master averages several views")
    device: bpy.props.EnumProperty(name="Device", items=DEVICES, default='GPU')
    threads: bpy.props.IntProperty(name="Threads", default=0, min=0, max=1024, soft_max=64,
                                   description="CPU threads of the bake and of Apply. 0: Auto, half of this PC's "
                                               "logical processors, at least 2; a number above this PC's logical "
                                               "processors uses them all")
    padding: bpy.props.IntProperty(name="Padding", default=8, min=0, max=64, subtype='PIXEL',
                                   update=preview.on_copy_setting,
                                   description="Pixels written around each island by From Master, in the AO, the "
                                   "roughness and the metal, and in the LO and GI files: one value shared by AO, "
                                   "Roughness, Metal, LO and GI")
    curv_padding: bpy.props.IntProperty(name="Padding", default=8, min=0, max=64, subtype='PIXEL',
                                        update=preview.on_copy_setting,
                                        description="Pixels written around each island by Apply, in the curvature "
                                        "map")
    albedo_padding: bpy.props.IntProperty(name="Padding", default=8, min=0, max=64, subtype='PIXEL',
                                          update=preview.on_copy_setting,
                                          description="Pixels written around each island by Apply, in the albedo")
    emis_padding: bpy.props.IntProperty(name="Padding", default=8, min=0, max=64, subtype='PIXEL',
                                        update=preview.on_copy_setting,
                                        description="Pixels written around each island by Apply, in the emissive")
    soften_edges: bpy.props.BoolProperty(
        name="Soften Sharp Edges", default=False, update=preview.on_copy_setting,
        description="Apply treats convex sharp edges (a lip, a rim; faces more than 30 degrees apart) as slightly "
        "rounded: the darker side brightens toward the brighter side's value at the edge, the brighter side keeps its "
        "AO. Inside corners keep their contact shadow. The masters are not changed")
    soften_width: bpy.props.FloatProperty(
        name="Width", default=0.0003, min=0.0, soft_max=0.005, unit='LENGTH', precision=2,
        update=preview.on_copy_setting,
        description="How far from the edge the darker side brightens; at least one texel of the texture, so a narrow "
        "width still hides the one-texel step")
    edge_filter: bpy.props.EnumProperty(  # decision 109
        name="Edge Filter", default='BOX', update=preview.on_copy_setting,
        description="How Apply weighs the samples of a texel",
        items=[('BOX', "Box", "Every sample counts the same: each face by its share of the texel"),
               ('ADAPTIVE', "Adaptive", "Samples near the texel's centre count more, the more so the sharper the "
                "fold between the faces (none on a flat join, a full tent at 90 degrees or more): crisper edges at "
                "folds, still without stairs"),
               # light-occlusion journal decision 29
               ('WIDE', "Wide", "Every texel also takes the samples half a texel into its neighbours, weighted "
                "toward its centre: thin contact shadows and rims as smooth lines instead of steps, the whole "
                "texture slightly softer")])
    ao_strength: bpy.props.FloatProperty(  # decision 106
        name="Strength", default=1.0, min=0.0, max=1.0, subtype='FACTOR', update=preview.on_copy_setting,
        description="How much of the AO's darkening Apply writes: 1.0 all of it, 0.5 half (black becomes 50% grey), "
        "0.0 none (white). Every value moves toward white by the same share; the masters are not changed, so a new "
        "value needs only Apply")
    output_folder: bpy.props.StringProperty(name="Output Folder", default='', subtype='DIR_PATH',
                                            description="Where From Master writes the separate files of AO, "
                                            "Roughness, Metal, LO, GI and Normal (one folder shared by them; Albedo, "
                                            "Emissive and Curvature have their own, empty: this one). Empty: a folder "
                                            "<blend name>_ao beside the .blend")
    curv_output_folder: bpy.props.StringProperty(
        name="Output Folder", subtype='DIR_PATH', get=_get_curv_folder, set=_set_curv_folder,
        description="Where Apply writes the curvature files; cleared, it goes back to the AO's Output Folder")
    albedo_output_folder: bpy.props.StringProperty(
        name="Output Folder", subtype='DIR_PATH', get=_get_albedo_folder, set=_set_albedo_folder,
        description="Where Apply writes the albedo files; cleared, it goes back to the AO's Output Folder")
    emis_output_folder: bpy.props.StringProperty(
        name="Output Folder", subtype='DIR_PATH', get=_get_emis_folder, set=_set_emis_folder,
        description="Where Apply writes the emissive files; cleared, it goes back to the AO's Output Folder")
    # bake panel decision 79: one pair for the AO and the LO (the LO keeps the most lit frame, it cannot average)
    poses_static: bpy.props.IntProperty(
        name="Static Frames", default=1, min=1, max=64,
        description="Frames of an object that stands still, AO and LO. 1: the current frame only. More: what moves "
        "near it is placed at that many frames spread evenly over its animation, each a bake of its own, so the bake takes "
        "about as many times longer. An object can have its own")
    poses: bpy.props.IntProperty(
        name="Moving Frames", default=5, min=1, max=64,
        description="Frames of an object that moves (itself or with its parent), AO and LO, spread evenly over the "
        "animation: the AO combines them as Frame Blending says, the LO keeps the most lit. 1: the current frame only. "
        "Each frame is a bake of its own, so the bake takes about as many times longer. An object can have its own")
    pose_combine: bpy.props.EnumProperty(name="Frame Blending", default='LIGHTEST', items=POSE_COMBINES,
                                         description="How the frames of an object with something "
                                         "moving against it are combined; an object can have its own")
    # bake-panel redesign hand-off 3a (decision 6): Flatten LO's Default Settings value (Off, as before)
    lo_flatten: bpy.props.EnumProperty(
        name="Flatten LO", default='OFF',
        description="How an object's LO is used, once a bake has recorded the choice; an object can have its own",
        items=[('OFF', "Off", "As baked; a moving object's LO Frames keep the most lit frame"),
               ('WHITE', "White", "LO 1: the AO alone decides the occlusion. A bake records it without tracing; no "
                "LO or GI is baked for it"),
               ('ON', "Mean", "One value, the mean of its baked LO, on every texel")])
    occluders: bpy.props.EnumProperty(name="Default Occluders", default='SCENE', items=[
        ('SCENE', 'Scene Rule', 'Every visible mesh near the object darkens it (not Non-AO-Occluder or Invisible '
         'objects). Parts that move with it darken it as placed; parts that move against it darken it in each pose'),
        ('SELF', 'Self Only', 'Each object darkens only itself')],
        description="What darkens an object; an object can override it")
    shared_combine: bpy.props.EnumProperty(name="Shared Meshes", default='LIGHTEST', items=[
        ('AVERAGE', 'Average', "Each copy is baked in its own surroundings and the copies are averaged: a shadow all "
         "copies have (the panel under a knob) shows fully, one copy's neighbour only faintly"),
        ('LIGHTEST', 'Most Lit', "Each pixel takes its lightest copy: only shadows every copy has"),
        ('DARKEST', 'Darkest', "Each pixel takes its darkest copy: every copy's shadows, also one copy's neighbour"),
        ('ONE', 'One Instance', "Only one copy is baked, in its own surroundings, and all copies use it: the copy "
         "selected when it is baked (with several selected, the one the drop-down names), kept until a bake of "
         "another selected copy; never baked, its first copy by name")],
        description="How the copies of a mesh shared by several objects are combined into its one AO; a mesh can "
        "override it")
    run_mode: bpy.props.EnumProperty(name="Run In", default='HIDDEN', items=[
        ('HIDDEN', 'Background', 'The second Blender bakes in the background, without a window'),
        ('VISIBLE', 'Foreground', "With FSS OptiX, FSS OptiX's window shows the bake and a preview of the master, "
         'and the second Blender runs in the background; with Cycles, the second Blender opens a window')],
        description="How the bake runs; this panel shows the progress in both")
    # light-occlusion journal decision 70: Blend Run, the bake mixed into the masters
    run_kind: bpy.props.EnumProperty(name="Run Kind", default='REPLACE', items=[
        ('REPLACE', 'Replace', 'Run bakes the selected objects and replaces their masters'),
        ('BLEND', 'Blend', "Run bakes AO, LO and GI of the selected objects in the current frame, as one pose, and "
         "mixes them into their masters; of a shared mesh only the selected copies. CM and the material channels "
         "are not baked")],
        description="Replace the masters, or blend a new pose into them")
    blend_mode: bpy.props.EnumProperty(name="Blend Mode", default='LIGHTEST', items=blend_mod.MODES,
                                       description="How Blend Run mixes the new pose into each master's texels")
    blend_weight: bpy.props.FloatProperty(name="Weight", default=0.5, min=0.0, max=1.0, subtype='FACTOR',
                                          description="Average: the new pose's share of each texel (0 keeps the "
                                          "master, 1 takes the new pose)")
    # light-occlusion journal decision 15: the Preview's layer and image size
    preview_layer: bpy.props.EnumProperty(name="Preview Layer", items=preview.layer_items,
                                          update=preview.on_layer,
                                          description="The layer Preview Selected shows; only the layers whose "
                                          "masters exist (last Refresh) are offered")
    preview_resolution: bpy.props.EnumProperty(name="Preview Resolution", default='2048',
                                               items=preview.RESOLUTION_ITEMS, update=preview.on_copy_setting,
                                               description="The size of the preview images: Auto each texture "
                                               "set's own Texture Size, or one size for all")
    # light-occlusion journal decision 67: the preview images' depth in memory
    preview_depth: bpy.props.EnumProperty(name="Preview Depth", default='16', items=preview.DEPTH_ITEMS,
                                          update=preview.on_depth,
                                          description="The preview images' depth: Auto each texture set's texture's "
                                          "depth, or one for all. Changing it makes the images again from the copies "
                                          "(no copy)")
    preview_gi_strength: bpy.props.FloatProperty(name="GI Strength", default=0.25, min=0.0, max=1.0,
                                                 update=preview.on_value,
                                                 description="How strongly Albedo + GI tints the albedo with the GI "
                                                 "(the preview only)")  # light-occlusion journal P19
    # light-occlusion journal Session 14: the LO and AO combinations of the Preview (the preview only)
    # light-occlusion journal decision 32 (replacing Gain and Curve): M = min(1, Level x (LO / Pivot) ^ Contrast);
    # Contrast dragged from 0.1 to 10 as decision 31's Curve, any value typed
    preview_lo_level: bpy.props.FloatProperty(
        name="M Level", default=0.18, min=0.0, soft_max=1.0, precision=3, update=preview.on_value,
        description="M at the Pivot: the brightness, like the sky's. With Contrast 1 every LO is scaled by Level / "
        "Pivot (Level equal to the Pivot: LO as baked)")
    preview_lo_contrast: bpy.props.FloatProperty(
        name="M Contrast", default=1.0, min=0.0, soft_min=0.1, soft_max=10.0, update=preview.on_value,
        description="How far values move away from the Pivot: 1 keeps the baked ratios (physical); above 1 the "
        "values above the Pivot brighter and those below darker (more contrast), below 1 the other way. 0.5 is as "
        "strong as 2. Useful from about 0.2 to 5")
    preview_lo_pivot: bpy.props.FloatProperty(
        name="M Pivot", default=0.18, min=0.001, soft_max=1.0, precision=3, update=preview.on_value,
        description="The LO value Contrast turns around: it keeps M equal to Level there. A fixed number, the same "
        "for every part")
    preview_lo_base: bpy.props.FloatProperty(name="B (Base)", default=0.21, min=0.0, max=1.0,
                                             update=preview.on_value,
                                             description="B in B x AO + (1 - B) x LO*M: the AO's share of the mix (1: the AO "
                                             "alone, 0: the LO alone); in AO x (B + (1 - B) x LO*M): the floor the "
                                             "light lifts from (1: the AO alone)")
    preview_normal_space: bpy.props.EnumProperty(  # decision 81
        name="Space", default='OBJECT', update=preview.on_copy_setting, items=[
            ('OBJECT', 'Object', "The normal master as it is: each pixel's normal as X, Y, Z in the object's space", 0),
            ('TANGENT', 'Tangent', "As From Master writes it with Space Tangent: in the tangent space of the texture "
             "set's UV map (DirectX, green down); the flat blue is the mesh's own shading", 1)],
        description="The space the Normal preview shows (the preview only)")
    # light-occlusion journal Session 15: the LO and AO combinations times the albedo, or as the material's occlusion
    preview_lo_albedo: bpy.props.BoolProperty(name="× Albedo", default=False,
                                              update=preview.on_check,
                                              description="Show the result times the material's albedo (its colour "
                                              "before the MSFS AO multiply), flat")
    preview_lo_full: bpy.props.BoolProperty(name="Full Material", default=False,
                                            update=preview.on_check,
                                            description="Render the material itself with the result as its "
                                            "occlusion (its .Apply AO Group's AO input); a material without that "
                                            "group shows the result flat")


OBJECT_OCCLUDERS = [
    ('DEFAULT', 'Default', "The scene's Default Occluders"),
    ('SCENE', 'Scene Rule', 'Every visible static mesh near the object darkens it'),
    ('SELF', 'Self Only', 'Only the object itself'),
    ('CUSTOM', 'Custom', 'The scene rule (Scene as occluder) or nothing, minus the ignored objects of the list below, '
     'plus its added ones; posed with this object when it moves')]
SCENE_OCCLUDER_NAMES = {'SCENE': 'Scene Rule', 'SELF': 'Self Only'}
_occluder_items = []  # Blender keeps no reference to a dynamic enum's strings: kept here


_pose_combine_items = []  # Blender keeps no reference to a dynamic enum's strings: kept here


def object_pose_combine_items(self, context):
    """Decision 116: the object's pose combine choices; Default names the scene's Pose Combine."""
    scene = getattr(context, 'scene', None) if context is not None else None
    default = (POSE_COMBINE_NAMES.get(scene.fss_ao_bake.pose_combine, 'Most Lit') if scene is not None
               else 'Most Lit')
    items = [('DEFAULT', f'Default ({default})', "Default Settings' Frame Blending", 0)]
    items += [(k, n, d, i + 1) for i, (k, n, d) in enumerate(POSE_COMBINES)]
    _pose_combine_items[:] = items
    return items


def object_occluder_items(self, context):
    """The object's occluder choices; Default names the scene's Default Occluders (values as the static list had)."""
    scene = getattr(context, 'scene', None) if context is not None else None
    default = SCENE_OCCLUDER_NAMES.get(scene.fss_ao_bake.occluders, 'Scene Rule') if scene is not None else 'Scene Rule'
    items = [(k, f'Default ({default})' if k == 'DEFAULT' else name, desc, i)
             for i, (k, name, desc) in enumerate(OBJECT_OCCLUDERS)]
    _occluder_items[:] = items
    return items


_pose_items = []  # Blender keeps no reference to a dynamic enum's strings: kept here


def pose_mode_items(self, context):
    """An object's AO frame choices; Default names Default Settings' Frames for it (Static or Moving, decision 79)."""
    scene = getattr(context, 'scene', None) if context is not None else None
    n = store.default_frames(self.id_data, scene) if scene is not None else 1
    items = [('DEFAULT', f'Default ({n})', "Default Settings' Frames", 0),
             ('MANUAL', 'Manual', "This object's own number of frames", 1)]
    _pose_items[:] = items
    return items


def _get_pose_mode(self):
    return 1 if self.poses > 0 else 0


def _set_pose_mode(self, value):
    if not value:
        self.poses = 0
    elif self.poses <= 0:
        self.poses = store.default_frames(self.id_data, bpy.context.scene)


_lo_pose_items = []  # Blender keeps no reference to a dynamic enum's strings: kept here


def lo_pose_mode_items(self, context):
    """Light-occlusion journal decisions 47 and 68: an object's LO frame choices; Default as pose_mode_items."""
    scene = getattr(context, 'scene', None) if context is not None else None
    n = store.default_frames(self.id_data, scene) if scene is not None else 1
    items = [('DEFAULT', f'Default ({n})', "Default Settings' Frames", 0),
             ('MANUAL', 'Manual', "This object's own number of LO frames", 1)]
    _lo_pose_items[:] = items
    return items


def _get_lo_pose_mode(self):
    return 1 if self.lo_poses > 0 else 0


def _set_lo_pose_mode(self, value):
    if not value:
        self.lo_poses = 0
    elif self.lo_poses <= 0:
        self.lo_poses = store.default_frames(self.id_data, bpy.context.scene)


FLATTEN_DEFAULT = 4  # the stored number of Flatten LO's Default item
FLATTEN_ITEMS = [('OFF', "Off", "As baked; a moving object's LO Frames keep the most lit frame", 3),
                 ('WHITE', "White", "LO 1: the AO alone decides the occlusion. A bake records it without tracing; no "
                  "LO or GI is baked for it", 1),
                 ('ON', "Mean", "One value, the mean of its baked LO, on every texel", 2)]
_dither_items = []  # Blender keeps no reference to a dynamic enum's strings: kept here


def dither_items(self, context):
    """Occlusion-dither journal decision 1: a texture set's Dither, Default first (naming Default Settings' Dither),
    then On and Off (bake panel decision 17)."""
    scene = getattr(context, 'scene', None) if context is not None else None
    on = bool(scene.fss_ao_bake.apply_dither) if scene is not None else False
    items = [('DEFAULT', f"Default ({'On' if on else 'Off'})", "Default Settings' Dither", 0),
             ('ON', 'On', "Dither the occlusion Apply writes into this texture set where it would show bands in the "
              "simulator's 8-bit textures", 1),
             ('OFF', 'Off', 'The occlusion as computed', 2)]
    _dither_items[:] = items
    return items


FLATTEN_NAMES = {'OFF': 'Off', 'WHITE': 'White', 'ON': 'Mean'}
_flatten_items = []  # Blender keeps no reference to a dynamic enum's strings: kept here


def object_flatten_items(self, context):
    """Hand-off 3a: Flatten LO's choices, Default first (naming Default Settings' value), then Off, White, Mean with
    their stored numbers."""
    scene = getattr(context, 'scene', None) if context is not None else None
    default = FLATTEN_NAMES.get(scene.fss_ao_bake.lo_flatten, 'Off') if scene is not None else 'Off'
    items = [('DEFAULT', f'Default ({default})', "Default Settings' Flatten LO", FLATTEN_DEFAULT)] + FLATTEN_ITEMS
    _flatten_items[:] = items
    return items


SHARED_COMBINE_NAMES = {'AVERAGE': 'Average', 'LIGHTEST': 'Most Lit', 'DARKEST': 'Darkest',
                        'ONE': 'One Instance'}
_combine_items = []  # Blender keeps no reference to a dynamic enum's strings: kept here


def mesh_combine_items(self, context):
    """Decision 47: the shared mesh's choices; Default names the scene's."""
    scene = getattr(context, 'scene', None) if context is not None else None
    default = SHARED_COMBINE_NAMES.get(scene.fss_ao_bake.shared_combine, 'Average') if scene is not None else 'Average'
    items = [('DEFAULT', f'Default ({default})', "The scene's Shared Meshes setting", 0)]
    items += [(k, n, '', i + 1) for i, (k, n) in enumerate(SHARED_COMBINE_NAMES.items())]
    _combine_items[:] = items
    return items


def _is_copy(self, obj):
    return obj.type == 'MESH' and obj.data is self.id_data


def selected_copies(context, mesh):
    """Decision 77: the names of the selected copies of this mesh that a bake bakes (sorted)."""
    scene, view_layer = context.scene, context.view_layer
    names = store.shown_names(view_layer)
    return sorted(o.name for o in getattr(context, 'selected_objects', None) or ()
                  if o.data is mesh and store.bakeable_copy(o, view_layer, scene, names))


def bake_copy_choice(context, mesh, names=None):
    """Decision 77: the copy a bake of the selection bakes for this One Instance mesh (its name), or None."""
    names = selected_copies(context, mesh) if names is None else names
    active = getattr(context, 'active_object', None)
    return store.instance_choice(names, active.name if active is not None else None,
                                 mesh.fss_ao_shared.bake_copy_name)


def bake_instances(context):
    """Decision 77: {mesh name: object name}, the copy a bake of the selection bakes for each One Instance mesh with
    a selected copy."""
    scene = context.scene
    out = {}
    meshes = {o.data for o in getattr(context, 'selected_objects', None) or () if o.type == 'MESH'}
    for me in meshes:
        if store.shared_combine(me, scene) == 'ONE':  # refresh uses it only for a mesh with several copies
            choice = bake_copy_choice(context, me)
            if choice:
                out[me.name] = choice
    return out


def bake_groups(s):
    """Decision 79: the material channels the bake toggles choose."""
    return [g for g in store.core.CHANNEL_GROUPS if getattr(s, f'bake_{g}')]


def apply_groups(s):
    """Decision 82: the material channels the apply toggles choose."""
    return [g for g in store.core.CHANNEL_GROUPS if getattr(s, f'apply_{g}')]


def channel_copies(context, stems):
    """Rule item 6 of decision 79's hand-off: {stem: object name}, the copy a shared mesh's material channels are baked
    from: decision 77's choice from the selection (the drop-down, else the active object, else the first selected
    copy by name), without a selected copy the first by name."""
    out = {}
    items = store._state['items']
    for stem in stems:
        item = items.get(stem)
        if item is None or len(item['users']) < 2:
            continue
        me = bpy.data.meshes.get(item['mesh'])
        choice = bake_copy_choice(context, me) if me is not None else None
        out[stem] = choice if choice in item['users'] else min(item['users'])
    return out


_copy_items = []  # Blender keeps no reference to a dynamic enum's strings: kept here


def bake_copy_items(self, context):
    """Decision 77: the drop-down's choices, the mesh's selected copies by name."""
    context = context if context is not None else bpy.context
    items = [(n, n, f'Bake Selected bakes {n} for every copy of the mesh', i)
             for i, n in enumerate(selected_copies(context, self.id_data))]
    _copy_items[:] = items
    return items


def _get_bake_copy(self):
    names = selected_copies(bpy.context, self.id_data)
    choice = bake_copy_choice(bpy.context, self.id_data, names)
    return names.index(choice) if choice in names else 0


def _set_bake_copy(self, value):
    names = selected_copies(bpy.context, self.id_data)
    if 0 <= value < len(names):
        self.bake_copy_name = names[value]


class FSS_AOMeshSettings(bpy.types.PropertyGroup):
    """Decision 47: a shared mesh's override, on the mesh (one master for all its copies, so one choice)."""
    combine: bpy.props.EnumProperty(name="Copies", items=mesh_combine_items, default=0,
                                    description="How this shared mesh's copies are combined into its one AO")
    instance: bpy.props.PointerProperty(type=bpy.types.Object, name="Copy", poll=_is_copy,
                                        description="Decision 48's picked copy, no longer shown (decision 77): read "
                                        "only for a One Instance master baked before decision 77, whose index entry "
                                        "does not name its copy")
    bake_copy_name: bpy.props.StringProperty(name="Copy to Bake", options={'HIDDEN'},
                                             description="Decision 77: the drop-down's copy, by name")
    bake_copy: bpy.props.EnumProperty(name="Copy to Bake", items=bake_copy_items, get=_get_bake_copy,
                                      set=_set_bake_copy,
                                      description="One Instance with several copies selected: the copy Bake Selected "
                                      "bakes, in its own surroundings, for every copy of the mesh")


class FSS_AOOccluderRef(bpy.types.PropertyGroup):
    object: bpy.props.PointerProperty(type=bpy.types.Object, name="Object")
    ignore: bpy.props.BoolProperty(name="Ignore", default=False,
                                   description="Decision 60: on, this object never darkens the object; off, it is "
                                   "added to what darkens it")
    children: bpy.props.BoolProperty(name="With its children", default=False,
                                     description="Decision 63: the item also covers this object's children at every "
                                     "depth, as the hierarchy is now (an item on a child wins)")


_parents = dict(t=-1.0, ptrs=frozenset())  # _listable's parents, taken again after PARENTS_KEPT_S


PARENTS_KEPT_S = 0.5


def _listable(obj):
    """Decision 63: a mesh, or a parent (its item then covers its children). The picker polls every object of the file:
    obj.children scans them all on each call, so the parents are taken once and kept for PARENTS_KEPT_S."""
    if obj.type == 'MESH':
        return True
    now = time.monotonic()
    if now - _parents['t'] > PARENTS_KEPT_S:
        _parents.update(t=now, ptrs=frozenset(o.parent.as_pointer() for o in bpy.data.objects if o.parent is not None))
    return obj.as_pointer() in _parents['ptrs']


def _is_pickable(self, obj):
    return _listable(obj) and obj is not self.id_data


def _add_ref(settings, obj, attr='custom'):
    """An item of the AO's Custom list (attr 'custom') or of the Light Occluders (light-occlusion journal decision
    35, attr 'lo_custom'), as Add."""
    ref = getattr(settings, attr).add()
    ref.object = obj
    ref.children = obj.type != 'MESH'  # an empty or other parent stands for its children
    return ref


def _pick_update(self, context):
    """Decision 60: the eyedropper field adds the picked object to the list (as Add) and empties itself."""
    obj = self.pick
    if obj is None:
        return
    if obj is not self.id_data and all(r.object is not obj for r in self.custom):
        _add_ref(self, obj)
        self.custom_index = len(self.custom) - 1
    self.pick = None


def _lo_pick_update(self, context):
    """Light-occlusion journal decision 35: the eyedropper field adds the picked object to the Light Occluders (as
    Add) and empties itself."""
    obj = self.lo_pick
    if obj is None:
        return
    if obj is not self.id_data and all(r.object is not obj for r in self.lo_custom):
        _add_ref(self, obj, 'lo_custom')
        self.lo_custom_index = len(self.lo_custom) - 1
    self.lo_pick = None


class FSS_AOObjectSettings(bpy.types.PropertyGroup):
    """Per-object overrides of the bake (decisions 34 and 35); `fss_` on the object, so the glTF extras drop them."""
    poses: bpy.props.IntProperty(name="Frames", default=0, min=0, max=64,  # bake-panel decision 12: Frames
                                 description="This object's AO frame count when something moves against it: each "
                                 "frame is a bake of its own, so the bake takes about as many times longer. 0: "
                                 "Default Settings' Frames")
    pose_mode: bpy.props.EnumProperty(name="Frames", get=_get_pose_mode, set=_set_pose_mode, items=pose_mode_items,
        description="How many frames this object's AO is baked in (something moves against it)")
    # light-occlusion journal decision 47: the LO's own pose count
    lo_poses: bpy.props.IntProperty(name="Frames", default=0, min=0, max=64,
                                    description="This object's LO frame count, over the animation of what moves and "
                                    "blocks light (itself included); the most lit frame is kept. Each frame is a whole "
                                    "LO bake. 0: Default Settings' Frames. The copies of a shared mesh share one "
                                    "master: every copy is baked in the highest count among them")
    lo_pose_mode: bpy.props.EnumProperty(name="Frames", get=_get_lo_pose_mode, set=_set_lo_pose_mode,
                                         items=lo_pose_mode_items,
                                         description="How many frames this object's LO is baked in (what moves and "
                                         "blocks light, itself included, placed at each frame)")
    pose_combine: bpy.props.EnumProperty(name="Frame Blending", items=object_pose_combine_items, default=0,
                                         description="How this object's frames are combined")
    # light-occlusion journal decision 35: named AO Occluders beside the Light Occluders
    occluders: bpy.props.EnumProperty(name="AO Occluders", items=object_occluder_items, default=0,
                                      description="What darkens this object's AO")
    # light-occlusion journal decisions 24 and 49: an object's LO not as baked: White (the AO alone, no LO bake), or
    # its mean; decision 73: Off by default, Auto removed (it made a moving object White); the stored numbers kept
    # (Auto was 0, moved to Off on load by _drop_flatten_auto)
    # bake-panel redesign hand-off 3a (decision 6): Default first, Default Settings' Flatten LO (number 4: 0 was the
    # removed Auto, moved to Off when a file opens, decision 73); unset, an object reads Default, which is Off unless
    # Default Settings says otherwise
    lo_flatten: bpy.props.EnumProperty(
        name="Flatten LO", default=FLATTEN_DEFAULT, items=object_flatten_items,
        update=lambda self, context: _on_flatten(self),
        description="How this object's LO is used, once a bake has recorded the choice (until then, as last baked). "
                    "A part that moves would keep shading baked for one position. The copies of a shared mesh share "
                    "one master: set on one, it is set on every copy")
    custom: bpy.props.CollectionProperty(type=FSS_AOOccluderRef)
    custom_index: bpy.props.IntProperty()
    custom_scene: bpy.props.BoolProperty(
        name="Scene as occluder", default=False,
        description="Decision 60: on, the scene rule darkens the object (every visible mesh near it), minus the "
        "list's ignored objects, plus its added ones; off, only the list's added objects")
    pick: bpy.props.PointerProperty(type=bpy.types.Object, name="Add", poll=_is_pickable, update=_pick_update,
                                    description="Pick an object (eyedropper or name) to add it to the list without "
                                    "changing the selection")
    # light-occlusion journal decision 35: the LO and GI blockers start from the scene (static meshes, decision 34);
    # this list adds (where they stand now, even moving) or ignores objects for this object's light
    lo_custom: bpy.props.CollectionProperty(type=FSS_AOOccluderRef)
    lo_custom_index: bpy.props.IntProperty()
    lo_pick: bpy.props.PointerProperty(type=bpy.types.Object, name="Add", poll=_is_pickable, update=_lo_pick_update,
                                       description="Pick an object (eyedropper or name) to add it to the Light "
                                       "Occluders without changing the selection")
    rough_value: bpy.props.FloatProperty(name="Roughness", default=1.0, min=0.0, max=1.0, subtype='FACTOR',
                                         description="Decision 99: this object's roughness when Roughness bakes from "
                                         "Custom (kept with the object, whatever its material)")
    metal_value: bpy.props.FloatProperty(name="Metal", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
                                         description="Decision 99: this object's metal when Metal bakes from Custom "
                                         "(kept with the object, whatever its material)")
    albedo_value: bpy.props.FloatVectorProperty(name="Albedo", size=3, default=(1.0, 1.0, 1.0), min=0.0, max=1.0,
                                                subtype='COLOR', description="Decision 100: this object's albedo "
                                                "when Albedo bakes from Custom, as the material's Base Color would "
                                                "give it (kept with the object, whatever its material)")
    albedo_alpha: bpy.props.FloatProperty(name="Alpha", default=1.0, min=0.0, max=1.0, subtype='FACTOR',
                                          description="Decision 111: this object's albedo alpha when Albedo bakes "
                                          "from Custom (1.0 opaque). Apply writes it only into a texture set whose "
                                          "Albedo has Alpha on")
    emis_value: bpy.props.FloatVectorProperty(name="Emissive", size=3, default=(0.0, 0.0, 0.0), min=0.0, max=1.0,
                                              subtype='COLOR', description="Decision 100: this object's emissive "
                                              "colour when Emissive bakes from Custom, as the material's Emission "
                                              "Color would give it (kept with the object, whatever its material)")
    ao_value: bpy.props.FloatProperty(name="AO", default=1.0, min=0.0, max=1.0, subtype='FACTOR',
                                      description="The AO Run paints on this object's selected faces in Edit Mode "
                                      "(1.0 white, no occlusion); To Master's Custom AO")
    # bake-panel redesign hand-off 3b (decisions 10, 27): To Master's Custom curvature and Texture Files
    curv_value: bpy.props.FloatProperty(name="Curvature", default=0.5, min=0.0, max=1.0, subtype='FACTOR',
                                        description="To Master's Custom curvature of this object (0.5 flat)")


for _g, _what in (('ao', 'AO'), ('curv', 'curvature'), ('lo', 'LO'), ('gi', 'GI tint'), ('albedo', 'albedo'),
                  ('rough', 'roughness'), ('metal', 'metal'), ('emis', 'emissive colour'),
                  ('normal', 'normal map')):
    FSS_AOObjectSettings.__annotations__[f'tex_file_{_g}'] = bpy.props.StringProperty(
        name="File", subtype='FILE_PATH',
        description=f"To Master's Texture File of the {_what}: read as it is, through the UV map below")
    FSS_AOObjectSettings.__annotations__[f'tex_uv_{_g}'] = bpy.props.StringProperty(
        name="UV Map", description="The UV map the texture file is read through (empty: the texture set's, the one "
        "the master is laid out from)")


# bake panel redesign decision 62 (hand-off 6): the Normal master's own layout settings, Default Settings' copies of the
# master layout's (the same defaults, limits and tooltips), per mesh with Default
NORMAL_LAYOUT_KEYS = ('master_layout', 'fold_angle', 'shape_cut', 'split_seams', 'density_mode', 'density_px_cm',
                      'density_factor')
LAYER_DENSITY = 40.96  # decision 80: every layer's px/cm but LO's (General's, kept for old files, stays 81.92)
for _k in NORMAL_LAYOUT_KEYS:
    _a = FSS_AOBakeSettings.__annotations__[_k]
    FSS_AOBakeSettings.__annotations__[f'normal_{_k}'] = _a.function(**dict(
        _a.keywords, **({'default': LAYER_DENSITY} if _k == 'density_px_cm' else {})))

# bake panel redesign decision 62 (hand-off 7): every layer's own layout settings, <layer>_<key> (the Normal's above,
# one scheme for all); the same definitions as the master layout's of hand-off 1, which General no longer shows (kept
# for the files saved before: migrate_layouts copies them into every layer once). LO and GI: one layout for both, its
# density in px/cm like every other layer's, starting at a quarter of the AO's (the LO Density of 1/4 before)
LAYER_LAYOUT_PREFIXES = ('ao', 'curv', 'lo', 'albedo', 'rough', 'metal', 'emis')
LO_LAYOUT_DEFAULTS = dict(density_px_cm=81.92 / 4, density_factor=1.0)
for _p in LAYER_LAYOUT_PREFIXES:
    for _k in NORMAL_LAYOUT_KEYS:
        _a = FSS_AOBakeSettings.__annotations__[_k]
        _kw = dict(_a.keywords)
        if _p == 'lo' and _k in LO_LAYOUT_DEFAULTS:
            _kw['default'] = LO_LAYOUT_DEFAULTS[_k]
        elif _k == 'density_px_cm':
            _kw['default'] = LAYER_DENSITY
        FSS_AOBakeSettings.__annotations__[f'{_p}_{_k}'] = _a.function(**_kw)
FSS_AOBakeSettings.__annotations__['layouts_split'] = bpy.props.BoolProperty(
    name='Layouts per Layer', default=False, options={'HIDDEN'},
    description='Decision 62: the master layout settings of General copied into every layer (migrate_layouts)')
FSS_AOBakeSettings.__annotations__['defaults_rev'] = bpy.props.IntProperty(
    name='Defaults', default=0, options={'HIDDEN'},
    description='Decision 80: the Default Settings this file was made with (keep_old_defaults)')

# bake-panel redesign hand-off 3a (decisions 6, 48, 52): the per-mesh and per-object values with Default
FSS_AOMeshSettings.__annotations__.update(values.annotations(FSS_AOBakeSettings, 'MESH'))
FSS_AOObjectSettings.__annotations__.update(values.annotations(FSS_AOBakeSettings, 'OBJECT'))


def _get_curv_file_name(self):
    """The set's curvature file name, else <material>_curvature.png (stored empty, it follows a rename)."""
    return self.get('curv_file_name', '') or apply_mod.default_curvature_name(self.id_data)


def _set_curv_file_name(self, value):
    value = value.strip()
    self['curv_file_name'] = '' if value == apply_mod.default_curvature_name(self.id_data) else value


def _get_albedo_file_name(self):
    """Decision 96: the set's albedo file name, else <material>_ALBD_RGB16.png or _ALBD_RGBA16.png (decision 111;
    stored empty, it follows a rename and the Alpha switch)."""
    return self.get('albedo_file_name', '') or apply_mod.channel_file_name(self.id_data, 'albedo')


def _set_albedo_file_name(self, value):
    value = value.strip()
    self['albedo_file_name'] = '' if value == apply_mod.channel_file_name(self.id_data, 'albedo') else value


def _get_emis_file_name(self):
    """Decision 96: the set's emissive file name, else <material>.emissive.png (stored empty, it follows a
    rename)."""
    return self.get('emis_file_name', '') or apply_mod.channel_file_name(self.id_data, 'emis')


def _set_emis_file_name(self, value):
    value = value.strip()
    self['emis_file_name'] = '' if value == apply_mod.channel_file_name(self.id_data, 'emis') else value


def _get_file_name(self):
    """The set's own name, else <material>_COMP_RGB16.png (decision 111; shown in the box; stored empty, it follows a
    rename)."""
    return self.get('file_name', '') or apply_mod.default_file_name(self.id_data)


def _set_file_name(self, value):
    value = value.strip()
    self['file_name'] = '' if value == apply_mod.default_file_name(self.id_data) else value


class FSS_AOApplySettings(bpy.types.PropertyGroup):
    use: bpy.props.BoolProperty(name="Apply", default=True,
                                description="From Master writes this texture set (unticked: it is left as it is)")
    write: bpy.props.EnumProperty(name="Write", default=0, items=write_items,  # decision 60; decision 17's Default
                                  description="What From Master writes into this texture set")
    normal_target: bpy.props.EnumProperty(name="Target", default='FILE', items=[  # bake panel hand-off 6
        ('FILE', 'Separate File', "<material>.normal.png in the Output Folder, 16-bit RGB, at the Normal's own "
         "Resolution"),
        ('SLOT', 'Texture Set', "The texture set's Normal texture (the material's Normal slot), in place, at its own "
         "size and bit depth; alpha stays")], description="Where From Master writes the normal")
    normal_space: bpy.props.EnumProperty(name="Space", items=NORMAL_SPACES, default='TANGENT',
                                         description="The space From Master writes the normal in: tangent space of "
                                         "the texture set's UV map (DirectX, the MSFS kind) or object space")
    target: bpy.props.EnumProperty(name="Target", default='FILE', items=[  # bake panel P-8a: one word per target
        ('FILE', 'Separate File', 'A file of its own in the output folder (Roughness and Metal: '
         '<material>.roughness.png and <material>.metal.png beside it)'),
        ('ORM', 'Texture Set', "The texture set's ORM texture (the material's ORM slot), in place: the AO into its "
         "red, Roughness into its green, Metal into its blue; the channels not written stay")],
        description="Where From Master writes the AO, the roughness and the metal. Shared by AO, Roughness and Metal: "
        "one ORM texture per texture set, so a change in one of their tabs changes the other two")
    albedo_target: bpy.props.EnumProperty(name="Target", default='FILE', items=[  # decision 96
        ('FILE', 'Separate File', 'A file of its own in its output folder'),
        ('SLOT', 'Texture Set', "The texture set's Base Color texture (the material's base colour slot), in place: "
         "its red, green and blue, and its alpha with Alpha on")], description="Where From Master writes the albedo")
    albedo_alpha: bpy.props.BoolProperty(  # decision 111
        name="Alpha", default=False,
        description="This texture set's albedo has an alpha channel: Apply writes the albedo's alpha (a Custom "
        "albedo's), a new file is RGBA (<material>_ALBD_RGBA16.png). Off: RGB (<material>_ALBD_RGB16.png), the "
        "alpha of an existing texture stays")
    emis_target: bpy.props.EnumProperty(name="Target", default='FILE', items=[  # decision 96
        ('FILE', 'Separate File', 'A file of its own in its output folder'),
        ('SLOT', 'Texture Set', "The texture set's Emissive texture (the material's emissive slot), in place: its "
         "red, green and blue; alpha stays")], description="Where From Master writes the emissive")
    albedo_file_name: bpy.props.StringProperty(name="File", get=_get_albedo_file_name, set=_set_albedo_file_name,
                                               description="The albedo file's name in its output folder; cleared, "
                                               "it goes back to <material>_ALBD_RGB16.png, or _ALBD_RGBA16.png "
                                               "with Alpha on")
    emis_file_name: bpy.props.StringProperty(name="File", get=_get_emis_file_name, set=_set_emis_file_name,
                                             description="The emissive file's name in its output folder; cleared, "
                                             "it goes back to <material>.emissive.png")
    albedo_resolution: bpy.props.EnumProperty(name="Resolution", items=resolution_items, get=_get_albedo_resolution,
                                              set=_set_albedo_resolution, description="A new albedo file's size (an "
                                              "existing file keeps its own)")
    emis_resolution: bpy.props.EnumProperty(name="Resolution", items=resolution_items, get=_get_emis_resolution,
                                            set=_set_emis_resolution, description="A new emissive file's size (an "
                                            "existing file keeps its own)")
    file_name: bpy.props.StringProperty(name="File", get=_get_file_name, set=_set_file_name,
                                        description="The file's name in the output folder; cleared, it goes back to "
                                        "<material>_COMP_RGB16.png")
    resolution: bpy.props.EnumProperty(name="Resolution", items=resolution_items, get=_get_resolution,
                                       set=_set_resolution, description="A new AO file's size (an existing file "
                                       "keeps its own); the roughness and metal files beside it take the AO file's")
    # bake panel P-8b (hand-off 8): the Normal's Separate File its own size (decision 62), at the AO's until set
    # (migrate_normal_resolution copies a file's stored AO value once)
    normal_resolution: bpy.props.EnumProperty(name="Resolution", items=resolution_items, get=_get_normal_resolution,
                                              set=_set_normal_resolution, description="A new normal file's size (an "
                                              "existing file keeps its own)")
    curv_file_name: bpy.props.StringProperty(name="File", get=_get_curv_file_name, set=_set_curv_file_name,
                                             description="The curvature file's name in its output folder; cleared, "
                                             "it goes back to <material>_curvature.png")
    curv_resolution: bpy.props.EnumProperty(name="Resolution", items=resolution_items, get=_get_curv_resolution,
                                            set=_set_curv_resolution, description="A new curvature file's size (an "
                                            "existing file keeps its own)")
    layout: bpy.props.EnumProperty(name="Channels", default='GREY', items=[
        ('GREY', 'Greyscale', 'The AO in red, green and blue'),
        ('ORM', 'Red (ORM)', 'The AO in red, as in an ORM texture; green and blue as chosen')])
    green_blue: bpy.props.EnumProperty(name="Green and Blue", default='WHITE', items=[
        ('WHITE', 'White', 'Empty: MSFS then uses the material\'s roughness and metallic factors'),
        ('COPY', 'From ORM Texture', "Roughness and metallic taken from the texture in the material's ORM slot"),
        ('CUSTOM', 'Custom', 'Roughness and metallic set to the two values below (decision 98)')])
    orm_roughness: bpy.props.FloatProperty(name="Roughness", default=1.0, min=0.0, max=1.0, subtype='FACTOR',
                                           description="Green of a new ORM-layout file with Green and Blue Custom: "
                                           "MSFS multiplies the material's roughness factor by it (1.0 keeps the "
                                           "factor)")
    orm_metal: bpy.props.FloatProperty(name="Metal", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
                                       description="Blue of a new ORM-layout file with Green and Blue Custom: MSFS "
                                       "multiplies the material's metallic factor by it (0.0: not metallic)")
    # occlusion-dither journal decision 1: the occlusion dithered, here or as Default Settings say (Off)
    dither: bpy.props.EnumProperty(
        name="Dither", default=0, items=dither_items,
        description="Soft gradients of the occlusion (AO, or AO with LO) show bands in the simulator, which stores "
        "the occlusion in 8 bits. Dither moves the texels of such a band to the 8-bit level just below or above, so "
        "the levels average to the gradient, also in the texture's smaller mip levels; no texel goes further than "
        "one level, flat areas and the padding stay. For the occlusion Apply writes into the ORM texture or the AO "
        "file")
    sampling: bpy.props.EnumProperty(name="Sampling", default='AUTOMATIC', items=[
        ('AUTOMATIC', 'Automatic', 'The mean of the covered pixels when smaller, bilinear when larger'),
        ('NEAREST', 'Nearest', 'No in-between values: hard metallic edges stay hard'),
        ('BICUBIC', 'Bicubic', 'A sharper enlargement; may overshoot slightly at hard edges (clamped)')])


class FSS_AOSetRow(bpy.types.PropertyGroup):
    material: bpy.props.StringProperty()
    state: bpy.props.StringProperty()
    warn: bpy.props.BoolProperty()
    n_missing: bpy.props.IntProperty()
    n_stale: bpy.props.IntProperty()  # mesh or surroundings changed
    n_total: bpy.props.IntProperty()
    chan_only: bpy.props.BoolProperty()  # decision 110


class FSS_AOBakeState(bpy.types.PropertyGroup):
    """What the panel shows (written by Refresh, the bake's status and Apply; never while drawing)."""
    refreshed: bpy.props.BoolProperty()
    up_to_date: bpy.props.IntProperty()
    surroundings: bpy.props.IntProperty()
    shape: bpy.props.IntProperty()  # bake decision 117: the same triangles, moved or other normals or UVs
    mesh: bpy.props.IntProperty()
    missing: bpy.props.IntProperty()
    excluded: bpy.props.IntProperty()
    layout_changed: bpy.props.IntProperty()  # bake panel redesign hand-off 1: laid out with other settings
    index_masters: bpy.props.IntProperty()
    cm_up_to_date: bpy.props.IntProperty()  # decision 55: the curvature masters' state
    cm_width: bpy.props.IntProperty()
    cm_missing: bpy.props.IntProperty()
    cm_needs_ao: bpy.props.IntProperty()
    dn_up_to_date: bpy.props.IntProperty()  # decision 56: the denoise state
    dn_stale: bpy.props.IntProperty()
    dn_needs_ao: bpy.props.IntProperty()
    phase: bpy.props.StringProperty()  # the runner's step after the rays (Denoising)
    running: bpy.props.BoolProperty()
    n_done: bpy.props.IntProperty()
    progress: bpy.props.FloatProperty()  # the bake's share done: objects, and the current one's tiles and views
    n_total: bpy.props.IntProperty()
    tile: bpy.props.IntProperty()
    n_tiles: bpy.props.IntProperty()
    pose: bpy.props.IntProperty()
    n_poses: bpy.props.IntProperty()
    copy: bpy.props.IntProperty()  # decision 47: the copy and its pose being baked
    n_copies: bpy.props.IntProperty()
    copy_name: bpy.props.StringProperty()
    copy_pose: bpy.props.IntProperty()
    copy_poses: bpy.props.IntProperty()
    current: bpy.props.StringProperty()
    elapsed: bpy.props.FloatProperty()
    left: bpy.props.FloatProperty(default=-1.0)
    report: bpy.props.StringProperty()
    apply_report: bpy.props.StringProperty()
    applying: bpy.props.BoolProperty()  # decision 45: Apply in steps, with progress
    apply_set: bpy.props.IntProperty()
    apply_sets: bpy.props.IntProperty()
    apply_material: bpy.props.StringProperty()
    apply_what: bpy.props.StringProperty()
    apply_factor: bpy.props.FloatProperty()
    apply_elapsed: bpy.props.FloatProperty()
    sets: bpy.props.CollectionProperty(type=FSS_AOSetRow)
    active_set: bpy.props.IntProperty()
    detected_index: bpy.props.IntProperty(default=-1)  # decision 62: the highlighted row of the Detected list
    detected_view: bpy.props.EnumProperty(  # decision 70
        name='View', items=[('TREE', 'Tree', 'The detected objects with their parents', 'OUTLINER', 0),
                            ('FLAT', 'Flat', 'The detected objects alone', 'ALIGN_JUSTIFY', 1)])
    detected_sort: bpy.props.EnumProperty(  # decision 71
        name='Sort', items=[('NAME', 'By Name', 'Sort the rows by name', 'SORTALPHA', 0),
                            ('DISTANCE', 'By Distance', 'Sort the rows nearest first (a parent row: by the nearest in '
                             'its branch), then by name', 'DRIVER_DISTANCE', 1)])


def _state(context=None):
    return (context or bpy.context).window_manager.fss_ao_bake_state


def sync_state(context):
    """Copies the store's last refresh into the window manager's state for drawing."""
    st = _state(context)
    c = store.counts()
    st.refreshed = store._state['refreshed'] is not None
    st.up_to_date, st.surroundings, st.shape, st.mesh, st.missing, st.excluded = (
        c['UP_TO_DATE'], c['SURROUNDINGS'], c['SHAPE'], c['MESH'], c['MISSING'], c['EXCLUDED'])
    st.layout_changed = store.layout_count()  # hand-off 1
    cc = store.curv_counts()
    st.cm_up_to_date, st.cm_width, st.cm_missing, st.cm_needs_ao = (
        cc['UP_TO_DATE'], cc['WIDTH'], cc['MISSING'], cc['NEEDS_AO'])
    dc = store.dn_counts()
    st.dn_up_to_date, st.dn_stale, st.dn_needs_ao = dc['UP_TO_DATE'], dc['STALE'], dc['NEEDS_AO']
    active = st.sets[st.active_set].material if 0 <= st.active_set < len(st.sets) else ''
    st.sets.clear()
    for name, row in sorted(store._state['sets'].items()):
        r = st.sets.add()
        r.material = name
        bad = row['MISSING'] + row['MESH']
        parts = []
        if bad:
            parts.append(f"{row['MISSING']} missing" if row['MISSING'] else '')
            parts.append(f"{row['MESH']} mesh changed" if row['MESH'] else '')
        if row['SURROUNDINGS'] + row['SHAPE']:  # bake decision 117: a shape change is stale, copied by Apply
            parts.append(f"{row['SURROUNDINGS'] + row['SHAPE']} stale")
        parts = [p for p in parts if p]
        r.state = ', '.join(parts) if parts else f"{len(row['items'])} complete"
        r.chan_only = bool(row.get('channels_only'))
        if r.chan_only:  # decision 110: a set of Skip-AO-Bake objects (decision 112), the channels alone
            r.state = f"{len(row['items'])} object{'s' if len(row['items']) != 1 else ''}, material channels only"
        r.warn = bool(parts)
        r.n_missing, r.n_stale, r.n_total = row['MISSING'], row['MESH'] + row['SURROUNDINGS'] + row['SHAPE'], len(
            row['items'])
    for i, r in enumerate(st.sets):
        if r.material == active:
            st.active_set = i


def read_index_on_open():
    st = _state()
    folder = store.bake_folder()
    st.index_masters = len(store.read_index(folder).get('masters', {})) if folder else 0


# ---------------------------------------------------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------------------------------------------------

def ao_unavailable():
    """Apply-native-copy decision 6: why the AO Bake cannot run here (fss_ao_copy.dll or libjxl not loaded), on one
    line, or None."""
    return store.core.native_copy().unavailable()


def drop_empty_scene_animation():
    """Remove the scenes' empty animation data (no action, driver or NLA track: left behind when a scene's keys or
    drivers were deleted). While a scene has animation data, Blender looks up every drawn setting of an add-on stored on
    the scene among all the values add-ons store there, to ask whether it is animated: the Bake panel took 48 ms per
    redraw instead of 4 on the E2 cockpit. It holds nothing, so nothing changes in the file but the speed. The names
    of the scenes it was removed from."""
    gone = []
    for sc in bpy.data.scenes:
        ad = sc.animation_data
        if (ad is None or sc.library is not None or ad.action is not None or len(ad.drivers)
                or len(ad.nla_tracks)):
            continue
        try:
            sc.animation_data_clear()
        except RuntimeError:  # a scene Blender does not let change (a library override)
            continue
        gone.append(sc.name)
    return gone


def _available(cls):
    """For the polls of the AO Bake operators (decision 6; not Cancel): False, the reason as the poll's message, when
    the AO Bake cannot run here (the button greyed, its tooltip saying why)."""
    why = ao_unavailable()
    if why:
        cls.poll_message_set(f'AO Bake not available: {why}')
        return False
    return True


class FSS_OT_AOBakeRefresh(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_refresh'
    bl_label = 'Refresh'
    bl_description = "Compute the masters' hashes and states against the bake folder (links renamed objects again)"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        if not _available(cls):
            return False
        return context.mode == 'OBJECT'

    def execute(self, context):
        t = time.time()
        gone = drop_empty_scene_animation()
        state = store.refresh(context)
        sync_state(context)
        read_index_on_open()
        msg = f"AO Bake: {len(state['items'])} masters checked in {time.time() - t:.1f} s"
        if state.get('relinked'):
            msg += f"; linked again: {', '.join(f'{a} -> {b}' for a, b in state['relinked'])}"
        if gone:
            msg += f"; the empty animation data of {', '.join(gone)} removed (it slowed the panels down)"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


def read_progress():
    """The running bake's status.json into the panel's state."""
    st = _state()
    status = store.read_status()
    if status:
        st.n_done = status.get('n_done', 0)
        st.progress = status.get('progress', 0.0) or 0.0
        st.n_total = status.get('n_total', 0)
        st.current = status.get('current', '')
        st.elapsed = status.get('elapsed_s', 0.0)
        st.left = status.get('left_s') if status.get('left_s') is not None else -1.0
        st.tile = status.get('tile', 0) or 0
        st.n_tiles = status.get('n_tiles', 0) or 0
        st.phase = status.get('phase', '') or ''
        st.pose = status.get('pose', 0) or 0
        st.n_poses = status.get('n_poses', 0) or 0
        st.copy = status.get('copy', 0) or 0
        st.n_copies = status.get('n_copies', 0) or 0
        st.copy_name = status.get('copy_name', '') or ''
        st.copy_pose = status.get('copy_pose', 0) or 0
        st.copy_poses = status.get('copy_poses', 0) or 0


def _poll_timer():
    read_progress()
    if store.running():
        _redraw(sidebar_only=True)
        return 0.5
    finish_bake()
    return None


def excluded_lines(limit=8):
    """The objects the last Refresh excluded, per reason (decision 30: also those without a face of a texture set)."""
    by = {}
    for name, why in sorted(store._state.get('excluded', {}).items()):
        by.setdefault(why, []).append(name)
    lines = []
    for why, names in sorted(by.items()):
        more = f' and {len(names) - limit} more' if len(names) > limit else ''
        lines.append(f"excluded ({why}): {len(names)}: {', '.join(names[:limit])}{more}")
        for name in names:
            print(f'AO Bake: excluded {name} ({why})')
    return lines


def baked_kinds(status):
    """Light-occlusion journal Session 41 (decision 42): {stem: Apply's kinds} the finished bake changed (its items
    baked or updated: the AO, the curvature, the material channels, LO and GI), from its job.json and results; None
    when the job is not readable."""
    folder = store.bake_folder()
    try:
        with open(os.path.join(folder, 'job.json'), encoding='utf-8') as f:
            items = json.load(f).get('items') or []
    except (OSError, ValueError, TypeError):
        return None
    out, pos = {}, 0
    for r in status.get('results') or ():
        i = next((i for i in range(pos, len(items)) if items[i].get('key') == r.get('key')), None)
        if i is None:
            continue
        it, pos = items[i], i + 1
        if r.get('status') not in ('baked', 'updated'):
            continue
        kinds = out.setdefault(it['key'], set())
        if it.get('layer') == 'LO':
            kinds.update(it.get('lo') or ())
            if r.get('flatten_only'):  # light-occlusion journal decision 54: a Flatten LO recorded changes its use
                kinds.update(store.core.LO_GROUPS)
            continue
        if it.get('ao', True) or it.get('dn'):
            kinds.add('ao')
        if it.get('cm'):
            kinds.add('curv')
        kinds.update(it.get('channels') or ())
    return out


def flatten_recorded(results):
    """Light-occlusion journal decision 54: the Flatten LO a bake recorded, at once in the last Refresh's items
    (Preview and Apply use item['lo_flat'], the panel draws the grades), without waiting for the next Refresh."""
    items = store._state.get('items') or {}
    for r in results:
        it = items.get(r.get('key'))
        if it is None or r.get('status') != 'baked' or not r.get('flatten_only'):
            continue
        it['lo_flat'] = r.get('flatten')
        if it['lo_flat'] == 'WHITE':
            it['lo_grades'] = {g: 'WHITE' for g in store.core.LO_GROUPS}
        elif it.get('lo_base'):
            it['lo_grades'] = dict(it['lo_base'])


def finish_bake():
    st = _state()
    blend = store._run.pop('blend', None)
    blend_rep = None
    if blend:  # light-occlusion journal decision 70: what the scratch bake baked mixed into the masters
        status = store.read_status() or {}
        store.finish_run()  # its log closed first: the mix removes the scratch folder that holds it
        try:
            blend_rep = blend_mod.mix(store.bake_folder(), blend, status.get('results'), blend['frame'],
                                      int(bpy.context.scene.fss_ao_bake.threads))
        except Exception as exc:  # noqa: BLE001 -- reported; the masters each as before or blended
            import traceback
            traceback.print_exc()
            blend_rep = dict(kinds={}, lines=[f'Blend Run: the mix failed: {type(exc).__name__}: {exc}'],
                             mixed={}, failed=[('Blend Run', str(exc))])
            blend_mod.discard(store.bake_folder())
        store.regrade()
    else:
        status = store.finish_run() or {}
    st.running = False  # running again while the bake's last step (the Preview's copies) runs
    results = status.get('results', [])
    by = {}
    for r in results:
        by.setdefault(r['status'], []).append(r)
    lines = [f"{status.get('state', 'ended')}: {status.get('n_done', 0)} of {status.get('n_total', 0)} in "
             f"{status.get('elapsed_s', 0)} s; baked {len(by.get('baked', []))}"
             + (f", updated without rays {len(by['updated'])}" if by.get('updated') else '')]
    if status.get('baker'):  # OptiX baker decision 22: the baker, and why Cycles when FSS OptiX was asked for
        n_by = {}
        for r in by.get('baked', []):
            n_by[r.get('baker') or 'Cycles'] = n_by.get(r.get('baker') or 'Cycles', 0) + 1
        lines.append('baked by ' + (', '.join(f'{k} {v}' for k, v in n_by.items()) or status['baker'])
                     + (f"; Cycles because {status['baker_why']}" if status.get('baker_why') else ''))
    if status.get('curvature_by'):  # bake panel decision 54: the curvature's baker and device, and why the add-on's
        lines.append('curvature by ' + ', '.join(f'{k} {v}' for k, v in status['curvature_by'].items())
                     + (f"; the add-on's because {status['curvature_why']}" if status.get('curvature_why') else ''))
    for kind in ('skipped', 'failed', 'cancelled'):
        for r in by.get(kind, []):
            lines.append(f"{kind}: {r['name']} ({r.get('reason', '')})")
    for r in by.get('baked', []):  # decision 34: a mover not baked in its poses, and why
        if r.get('note'):
            lines.append(f"{r['name']}: {r['note']}")
    lines += excluded_lines()
    if blend_rep is not None:  # decision 70: each master's blend, and the ones refused before the bake
        lines += blend_rep['lines'] + list(_blend_refused)
    for line in lines:  # decision 74: the whole report in the console; the panel one line, and what failed
        print('AO Bake:', line)
    shown = [f"{'Blend Run: ' if blend_rep is not None else ''}{status.get('state', 'ended')} "
             f"{status.get('n_done', 0)} of {status.get('n_total', 0)}, in "
             f"{float(status.get('elapsed_s', 0) or 0):.1f} s, {time.strftime('%Y-%m-%d %H:%M')}"]
    shown += [f"failed: {r['name']} ({r.get('reason', '')})" for r in by.get('failed', [])]
    if blend_rep is not None:
        shown += blend_rep['lines'] + list(_blend_refused)
        _blend_refused[:] = []
    else:
        flatten_recorded(results)  # a Blend Run records no Flatten LO (its scratch bake's is dropped)
    sync_state(bpy.context)
    read_index_on_open()
    # light-occlusion journal decision 37: the kept copies are of the old masters; Session 41 (decision 42): only the
    # kinds the bake changed, of the texture sets that hold what it baked
    baked = blend_rep['kinds'] if blend_rep is not None else baked_kinds(status)
    preview.drop_baked(baked)
    lo_stems = {k for k, kinds in (baked or {}).items() if kinds & set(store.core.LO_KINDS)}
    lo_sets = sorted(n for n, row in store._state['sets'].items() if lo_stems & set(row.get('items', ())))
    materials = [bpy.data.materials[n] for n in lo_sets if n in bpy.data.materials]

    def done(extra=()):
        """The bake reported done: after its last step, the preview's copies (decision 42), when it has one."""
        st.running = False
        for line in extra:
            print('AO Bake:', line)
        st.report = '\n'.join(shown + [line for line in extra if 'cancelled' in line or 'failed' in line])
        _redraw()
        if not materials:
            preview.request_update()  # light-occlusion journal Session 16: the shown preview follows the new masters
        if _run_next['objects'] is not None:  # decision 75: Run's apply after its bake (not after a cancelled one)
            if status.get('state') in ('cancelled', 'paused'):
                _run_next['objects'] = None
            elif bpy.app.background:
                _start_queued_apply()
            else:
                bpy.app.timers.register(_start_queued_apply, first_interval=0.1)
        queue.bake_ended(status)  # bake-panel journal hand-off 2: the jobs queue's next step

    if materials and status.get('state') not in ('cancelled', 'paused') and not ao_unavailable():
        # decision 42: the bake's last step: the baked sets' copies for the Preview, then the bake reports done (and
        # Run's Apply starts: the copy reads the masters, Apply writes the textures)
        st.running, st.current = True, "Copying the preview"
        _redraw(sidebar_only=True)
        s = bpy.context.scene.fss_ao_bake
        preview.bake_copies(materials, preview.current_layer(s), preview.size_setting(s), done)
    else:
        if materials and status.get('state') in ('cancelled', 'paused'):
            preview.request_update()
        done()


_run_next = dict(objects=None)  # decision 75: the objects Run applies once its bake has finished (names)
_blend_refused = []  # light-occlusion journal decision 70: the Blend Run's refusals, reported when it ends
_painted = dict(faces=None)  # light-occlusion journal decision 64: {stem: selected evaluated triangles} Apply writes
_apply_plan = {}  # light-occlusion journal decision 57: the Apply invoke planned, while its dialog is open


def _start_queued_apply():
    """Decision 75: Run's apply, on the objects selected when Run was pressed."""
    names = _run_next['objects']
    _run_next['objects'] = None
    if names is None:
        return None
    objs = [o for o in (bpy.data.objects.get(n) for n in names) if o is not None]
    wm = bpy.context.window_manager
    window = wm.windows[0] if getattr(wm, 'windows', None) else None
    with bpy.context.temp_override(window=window, selected_objects=objs):
        bpy.ops.fss.ao_apply('INVOKE_DEFAULT' if window is not None else 'EXEC_DEFAULT', scope='SELECTED')
    return None


def run_problems(context):
    """Decision 75: why Run cannot start, as short lines (empty: it can). Light-occlusion journal decision 64: in Edit
    Mode, a channel to paint or Apply ticked, and a selected face."""
    s = context.scene.fss_ao_bake
    lines = []
    if context.mode == 'EDIT_MESH':  # Session 56: the Apply's problems do not stop the paint (apply_problems)
        if not paint_mod.paint_groups(s):
            lines.append('Tick a channel to paint')
        if not paint_mod.has_selection(context):
            lines.append('Select the faces to paint')
        return lines
    if s.run_kind == 'BLEND':  # light-occlusion journal decision 70: a Blend Run bakes AO, LO and GI only
        if not (s.bake_ao or store.lo_layers_wanted(s)):
            lines.append('Blend Run: tick AO, LO or GI Bake')
    elif not (s.bake_ao or s.curvature or s.apply_ao or s.apply_cm or bake_groups(s) or apply_groups(s)
              or store.lo_layers_wanted(s)):  # light-occlusion journal decision 16
        lines.append('Tick what to run')
    if not context.selected_objects:
        lines.append('Select the objects to run')
    return lines + apply_problems(context)


def apply_problems(context):
    """Why the ticked Apply cannot write the selection's texture sets, as short lines (empty: it can, or nothing is
    ticked to apply)."""
    s = context.scene.fss_ao_bake
    lines = []
    if ((s.apply_ao or s.apply_cm or apply_groups(s) or s.apply_lo or s.apply_gi) and context.selected_objects
            and store._state['refreshed'] is not None):
        ticked, blocked = apply_check(context)
        if not ticked:
            lines.append("None of the selection's texture sets is ticked")
        lines += [f'{name}: {problem}' for name, problem in blocked]
    return lines


def clear_paint_ticks():
    """Decision 64, Session 56: every paint tick off (an entry into Edit Mode); only those on are written."""
    for scene in bpy.data.scenes:
        s = getattr(scene, 'fss_ao_bake', None)
        for g in paint_mod.GROUPS:
            if s is not None and getattr(s, f'paint_{g}', False):
                setattr(s, f'paint_{g}', False)


_mode_owner = object()  # the message bus subscription's owner


def _on_mode_change():
    """Decision 64, Session 56: an object's mode changed; on an entry into Edit Mode the paint ticks are cleared."""
    try:
        if bpy.context.mode == 'EDIT_MESH':
            clear_paint_ticks()
    except (AttributeError, RuntimeError):
        pass


def subscribe_mode():
    """The message bus subscription to an object's mode (made at register and again after a file load, which
    clears the subscriptions)."""
    bpy.msgbus.clear_by_owner(_mode_owner)
    bpy.msgbus.subscribe_rna(key=(bpy.types.Object, 'mode'), owner=_mode_owner, args=(), notify=_on_mode_change,
                             options={'PERSISTENT'})


_fetch_report = []  # the last Fetch's lines, drawn under its buttons


def fetch_problems(context):
    """Decision 93: {what: why its Fetch button is greyed ('' when it can run)}."""
    out = {}
    if store._state['refreshed'] is None:
        return {w: 'press Refresh first' for w in apply_mod.FETCH}
    if not context.selected_objects:
        return {w: 'select the objects' for w in apply_mod.FETCH}
    items = store._state['items']
    stems = store.items_for_objects(context.selected_objects)
    for w in apply_mod.FETCH:
        has = any(apply_mod.fetch_ready(items[k], w) for k in stems if k in items)
        out[w] = '' if has else f'no {apply_mod.FETCH_NAMES[w]} master in the selection'
    return out


class FSS_OT_AOFetchVertexColor(bpy.types.Operator):
    bl_idname = 'fss.ao_fetch_vertex_color'
    bl_label = 'Fetch'
    bl_description = ("Read the selected objects' masters at every face corner into the colour attribute the vertex "
                      "colour sources read (Read), to paint over and bake back. Replaces what is painted there")
    bl_options = {'REGISTER', 'UNDO'}

    what: bpy.props.EnumProperty(items=[('ALBEDO', 'Albedo', 'The albedo master'),
                                        ('ORM', 'ORM', 'Red the AO, green the roughness, blue the metal'),
                                        ('EMIS', 'Emis', 'The emissive master')], options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        return {'ALBEDO': "Read the selected objects' albedo masters at every face corner into the colour attribute "
                          "Read names",
                'ORM': "Read the selected objects' AO, roughness and metal masters at every face corner into the red, "
                       "green and blue of the colour attribute Read names (a channel without a master keeps its "
                       "component)",
                'EMIS': "Read the selected objects' emissive masters at every face corner into the colour attribute "
                        "Read names"}.get(properties.what, cls.bl_description)

    @classmethod
    def poll(cls, context):
        if not _available(cls):
            return False
        return context.mode == 'OBJECT' and store._state['refreshed'] is not None

    def execute(self, context):
        why = fetch_problems(context)[self.what]
        if why:
            self.report({'WARNING'}, f'Fetch {apply_mod.FETCH_NAMES[self.what]}: {why}')
            return {'CANCELLED'}
        rep = fetch(context, list(context.selected_objects), self.what)
        _fetch_report[:] = [f"Fetch {apply_mod.FETCH_NAMES[self.what]}: {rep['corners']} corners"] + rep['lines']
        self.report({'INFO'}, '; '.join(_fetch_report))
        return {'FINISHED'} if rep['corners'] else {'CANCELLED'}


def fetch(context, objs, what):
    """Decision 93's Fetch of these objects, each into the colour attribute its own Read names (bake-panel redesign
    hand-off 3a: a per-object value, Default: Default Settings'): one Fetch per attribute choice, the reports joined."""
    by = {}
    for o in objs:
        by.setdefault(values.resolve(context.scene, 'vc_attribute', o), []).append(o)
    out = dict(corners=0, lines=[])
    for attr, group in sorted(by.items()):
        rep = apply_mod.fetch_vertex_color(context, group, what, attr)
        out['corners'] += rep['corners']
        out['lines'] += rep['lines']
    return out


PAINT_DESCRIPTION = ("Paint the selected faces of the objects in Edit Mode into their masters with each ticked "
                     "channel's Custom value or colour (Overwrite or Multiply), the skirt texels of those faces "
                     "included; nothing is traced. With Apply ticked, then only those faces' pixels of the textures")


class FSS_OT_AORun(bpy.types.Operator):
    bl_idname = 'fss.ao_run'
    bl_label = 'Run'
    bl_description = ("Add what is ticked for the selected objects to the jobs queue, the bake and then the apply "
                      "into their texture sets as two jobs, each with the settings as they are now, and run the "
                      "queue (when it runs, is paused or stopped on a failed job: only add them). In Edit Mode: "
                      "paint the selected faces")
    bl_options = {'REGISTER'}

    hidden: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})  # tests: hidden, whatever the run mode
    wait: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})  # tests: return when done
    # tests: the bake job's options (ao_bake_start's)
    test_tile_delay: bpy.props.FloatProperty(default=0.0, options={'HIDDEN', 'SKIP_SAVE'})
    tile: bpy.props.IntProperty(default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})
    enqueue_only: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})  # tests: do not run

    @classmethod
    def description(cls, context, properties):
        return PAINT_DESCRIPTION if context.mode == 'EDIT_MESH' else cls.bl_description

    @classmethod
    def poll(cls, context):
        if not _available(cls):
            return False
        if not (context.mode in ('OBJECT', 'EDIT_MESH') and bool(bpy.data.filepath)):
            return False
        busy = store.running() or _apply_run['gen'] is not None
        # bake-panel journal decision 1: jobs are added while the queue runs (the paint runs at once: not then)
        return not busy or (context.mode == 'OBJECT' and queue.active())

    def _paint(self, context):
        """Light-occlusion journal decision 64: in Edit Mode, the selected faces painted into the masters (ao_bake_paint),
        in this Blender; with Apply ticked, then the selected faces' pixels of the textures."""
        s = context.scene.fss_ao_bake
        groups = paint_mod.paint_groups(s)
        apply = s.apply_ao or s.apply_cm or bool(apply_groups(s))
        problems = run_problems(context)
        if problems:
            self.report({'WARNING'}, 'AO Run: ' + '; '.join(problems))
            return {'CANCELLED'}
        objs = paint_mod.edit_objects(context)
        if store._state['refreshed'] is None or any(o.name not in store._state['by_object'] for o in objs):
            store.refresh(context)
            sync_state(context)
        folder = store.bake_folder()
        preview.cancel_copy('the masters painted')  # light-occlusion journal Session 40: a copy reads the masters
        modes = {g: getattr(s, f'cv_{g}_mode') for g in groups}
        _painted.update(faces=None)
        rep = paint_mod.paint(context, groups, modes, folder)
        if not rep['selected']:
            self.report({'WARNING'}, 'AO Run: no face selected in the objects in Edit Mode')
            return {'CANCELLED'}
        if rep['painted']:  # decision 64, step 5: the Preview's copies of the painted masters copied again
            preview.drop_baked({stem: set(gs) for stem, gs in rep['painted'].items()})
            preview.request_update()
        lines = rep['lines']
        n_painted = len(rep['painted'])
        head = f'Paint: {n_painted} master{"s" if n_painted != 1 else ""} painted'
        for line in [head] + lines:
            print('AO Run:', line)
        _state(context).report = '\n'.join([head] + lines)
        self.report({'INFO'} if not (rep['refused'] or rep['failed']) else {'WARNING'}, f'AO Run: {head}' + (
            '; ' + '; '.join(lines) if lines else ''))
        if apply and rep['objects']:
            objects = [bpy.data.objects[n] for n in rep['objects']]
            with context.temp_override(selected_objects=objects):
                why = apply_problems(context)
            if why:  # Session 56: the masters painted, only the Apply skipped
                line = 'Apply skipped: ' + '; '.join(why)
                print('AO Run:', line)
                st = _state(context)
                st.report = st.report + '\n' + line
                self.report({'WARNING'}, f'AO Run: {line}')
            else:
                _painted.update(faces=rep['faces'])
                with context.temp_override(selected_objects=objects):
                    bpy.ops.fss.ao_apply('INVOKE_DEFAULT' if context.window is not None and not self.wait
                                         else 'EXEC_DEFAULT', scope='SELECTED', faces=True)
        return {'FINISHED'} if rep['painted'] else {'CANCELLED'}

    def execute(self, context):
        if context.mode == 'EDIT_MESH':
            return self._paint(context)
        s = context.scene.fss_ao_bake
        bake = s.bake_ao or s.curvature or bool(bake_groups(s)) or bool(store.lo_layers_wanted(s))
        apply = s.apply_ao or s.apply_cm or bool(apply_groups(s))
        if apply and store._state['refreshed'] is None:
            store.refresh(context)
            sync_state(context)
        problems = run_problems(context)
        if problems:
            self.report({'WARNING'}, 'AO Run: ' + '; '.join(problems))
            return {'CANCELLED'}
        # bake-panel journal hand-off 2, step 7: the ticked bake and the ticked Apply as two jobs, the bake first
        # (a Blend Run's bake: light-occlusion journal decision 70)
        opts = dict(hidden=self.hidden, test_tile_delay=self.test_tile_delay, tile=self.tile)
        # the queue runs when it is idle; while it runs, is paused or stopped on a failed job, the jobs only wait
        # (decision 41: the artist intervenes; a script's Run with wait runs it)
        startable = queue.Q['state'] == 'IDLE' and (self.wait or not queue.blocked())
        jobs = []
        if bake or s.run_kind == 'BLEND':
            jobs.append(queue.enqueue(context, queue.BAKE, opts))
        if apply:
            jobs.append(queue.enqueue(context, queue.APPLY, opts))
        self.report({'INFO'}, 'Jobs queue: ' + ', '.join(queue.label(j) for j in jobs) + ' added')
        if self.enqueue_only or not startable:
            return {'FINISHED'}
        queue.run(wait=self.wait)
        if self.wait and any(j['state'] in (queue.FAILED, queue.CANCELLED) for j in jobs):
            return {'CANCELLED'}
        return {'FINISHED'}


def _selected_meshes(context):
    return sorted((o for o in getattr(context, 'selected_objects', None) or () if o.type == 'MESH'),
                  key=lambda o: o.name)


class FSS_OT_AOObjectStep(bpy.types.Operator):
    bl_idname = 'fss.ao_object_step'
    bl_label = 'Next Object'
    bl_description = 'Make the previous or next selected object the active one; the selection stays as it is'
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    step: bpy.props.IntProperty(default=1, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _available(cls)

    def execute(self, context):
        objs = _selected_meshes(context)
        if not objs:
            return {'CANCELLED'}
        names = [o.name for o in objs]
        active = context.view_layer.objects.active
        i = names.index(active.name) + self.step if active is not None and active.name in names else 0
        context.view_layer.objects.active = objs[i % len(objs)]
        return {'FINISHED'}


class FSS_OT_AOBakeStart(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_start'
    bl_label = 'Bake'
    bl_description = ("Bake masters in a second Blender on a snapshot of the current state (unsaved changes "
                      "included); this Blender, its scene and the .blend on disk are not touched")
    bl_options = {'REGISTER'}

    scope: bpy.props.EnumProperty(items=[
        ('AUTO', 'Selected', "The selected objects: of each, what is missing or stale (the denoise alone re-run from "
         "its raw bake, without rays); an object that is up to date is baked again in full"),
        ('STALE', 'Missing and Stale', ''), ('SELECTED', 'Selected, All', '')], default='AUTO')
    hidden: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})  # tests: hidden, whatever the run mode
    wait: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})  # tests: return when done
    test_delay: bpy.props.FloatProperty(default=0.0, options={'HIDDEN', 'SKIP_SAVE'})  # tests: pause per object
    test_tile_delay: bpy.props.FloatProperty(default=0.0, options={'HIDDEN', 'SKIP_SAVE'})  # tests: pause per tile
    tile: bpy.props.IntProperty(default=0, min=0, options={'HIDDEN', 'SKIP_SAVE'})  # tests: force the tile size
    then_apply: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})  # Run: its Apply after the bake
    # light-occlusion journal decision 70: a Blend Run (the scene's Blend Mode and Weight)
    blend: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        if not _available(cls):
            return False
        return (context.mode == 'OBJECT' and bool(bpy.data.filepath) and not store.running()
                and _apply_run['gen'] is None)

    def _plan_blend(self, context):
        """Decision 70: the Refresh with the selected copies of shared meshes, then what the Blend Run bakes and
        mixes; the operator's result when nothing."""
        preview.cancel_copy('a bake started')
        kept = preview.before_refresh()
        store.refresh(context, instances=bake_instances(context), blend_copies=blend_mod.selected_copies(context))
        preview.after_refresh(kept)
        sync_state(context)
        s = context.scene.fss_ao_bake
        if not (s.bake_ao or store.lo_layers_wanted(s)):
            self.report({'WARNING'}, 'Blend Run: tick AO, LO or GI')
            return {'CANCELLED'}
        got = blend_mod.plan(context, s, s.blend_mode)
        lines = [f'{name}: not blended: {why}' for name, why in got['refused']]
        for line in lines:
            print('AO Run:', line)
        _blend_refused[:] = lines
        if not got['mix']:
            _state(context).report = '\n'.join(['Blend Run: nothing to blend'] + lines)
            self.report({'WARNING'}, 'Blend Run: nothing to blend' + ('; ' + '; '.join(lines[:3]) if lines else ''))
            return {'CANCELLED'}
        return dict(what=got['what'], channels={}, lo=got['lo'], mix=got['mix'])

    def invoke(self, context, event):
        """The bake starts at once. Light-occlusion journal decision 57: a new layout loses no layer (decision 48's
        dialog is gone): the layers not baked stay in an older layout."""
        return self.execute(context)

    def execute(self, context):
        plan = self._plan_blend(context) if self.blend else self._plan(context)
        if isinstance(plan, set):
            return plan
        return self._launch(context, plan)

    def _plan(self, context):
        """The Refresh and the choice of what to bake: dict(what, channels, lo), or the operator's result
        when there is nothing to bake."""
        preview.cancel_copy('a bake started')  # light-occlusion journal Session 40: the masters change
        kept = preview.before_refresh()
        # decision 77: a bake of the selection bakes a One Instance mesh's selected copy; Missing and Stale keeps the
        # copy each master was baked from
        store.refresh(context, instances=bake_instances(context) if self.scope in ('AUTO', 'SELECTED') else None)
        preview.after_refresh(kept)  # light-occlusion journal Session 41: the Preview's copies of unchanged sets kept
        sync_state(context)
        items = store._state['items']
        s = context.scene.fss_ao_bake
        if getattr(s, 'to_master', False):  # bake-panel redesign hand-off 3b
            return FSS_OT_AOBakeStart._plan_to_master(self, context, s)  # the queue passes its _Shim as self
        groups = bake_groups(s)  # decision 79: the material channels
        lo_groups = store.lo_layers_wanted(s)  # light-occlusion journal decision 16
        if not (s.bake_ao or s.curvature or groups or lo_groups):
            self.report({'WARNING'}, 'AO Bake: tick AO, CM or both')
            return {'CANCELLED'}
        dn_opts = store.denoise_opts(context.scene)
        channels, lo = {}, {}
        if self.scope == 'AUTO':
            what, needs_ao = store.bake_auto(store.items_for_objects(context.selected_objects), s.bake_ao,
                                             s.curvature, dn_opts, groups, channels, lo_groups, lo)
        else:
            sel = self.scope == 'SELECTED'
            cands = (store.items_for_objects(context.selected_objects) if sel else
                     [st for st, it in sorted(items.items(), key=lambda kv: kv[1]['name'])])
            what, needs_ao = store.bake_choice(cands, s.bake_ao, s.curvature, sel, dn_opts)
            channels = store.channel_choice(cands, groups, sel)  # decision 80
            lo = store.lo_choice(cands, lo_groups, sel)
        for stem in channels:  # a master whose material channels alone are baked
            what.setdefault(stem, (False, False, False))
        stems = list(what)
        if needs_ao:
            self.report({'WARNING'}, f'AO Bake: {len(needs_ao)} object(s) need an AO bake before their curvature '
                        f'(no AO master, or its mesh changed): ' + ', '.join(needs_ao[:5])
                        + (' ...' if len(needs_ao) > 5 else ''))
        if not stems and not lo:
            if not needs_ao:
                self.report({'INFO'}, 'AO Bake: nothing to bake')
            return {'CANCELLED'}
        return dict(what=what, channels=channels, lo=lo)

    def _plan_to_master(self, context, s):
        """Bake-panel redesign hand-off 3b: a To Master job writes the chosen layers of each selected master from
        their sources, whatever their grades (the source replaces the master's layer or blends into it); the AO, LO
        and GI not for a master of the material channels alone (decision 110), its curvature as any master's (bake
        panel decision 25, in the curvature's own layout)."""
        items = store._state['items']
        groups = bake_groups(s) + (['normal'] if getattr(s, 'bake_normal', False) else [])  # hand-off 6
        lo_groups = store.lo_layers_wanted(s)
        what, channels, lo, only = {}, {}, {}, []
        for stem in store.items_for_objects(context.selected_objects):
            it = items[stem]
            co = bool(it.get('channels_only'))
            ao = bool(s.bake_ao) and not co
            cm = bool(s.curvature) and (not co or store.core.LAYER_LAYOUTS)  # decision 25
            if co and (s.bake_ao or lo_groups or (s.curvature and not cm)):
                only.append(it['name'])
            if groups:
                channels[stem] = list(groups)
            if lo_groups and not co:
                lo[stem] = list(lo_groups)
            if ao or cm or channels.get(stem):
                what[stem] = (ao, cm, False)
        if only:
            self.report({'WARNING'}, f"To Master: {len(only)} object(s) get no AO, LO or GI (Skip AO Bake): "
                        f"{', '.join(only[:5])}")
        if not what and not lo:
            self.report({'INFO'}, 'To Master: nothing to write')
            return {'CANCELLED'}
        return dict(what=what, channels=channels, lo=lo)

    def _launch(self, context, plan):
        """The bake of the plan started."""
        s = context.scene.fss_ao_bake
        what, channels, lo = plan['what'], plan['channels'], plan['lo']
        stems = list(what)
        if self.then_apply:  # Run (decision 75): its Apply once this bake has finished
            _run_next['objects'] = [o.name for o in context.selected_objects]
        visible = not (self.hidden or s.run_mode == 'HIDDEN')  # decision 36
        # OptiX baker decision 28: Foreground with FSS OptiX shows its window, the second Blender in the background
        baker_window = visible and s.baker != 'CYCLES' and native.available()[0]
        blend = None
        if plan.get('mix'):  # light-occlusion journal decision 70: baked into the scratch folder, mixed when done
            folder = blend_mod.prepare(store.bake_folder(), sorted(set(stems) | set(lo)))
            blend = dict(mix=plan['mix'], mode=s.blend_mode, weight=float(s.blend_weight),
                         frame=float(context.scene.frame_current))
            job = store.make_job(context, stems, self.test_delay, self.tile, self.test_tile_delay, what=what,
                                 baker_window=baker_window, lo=lo, folder=folder, blend=True,
                                 resume=getattr(self, 'resume', False))
        else:
            job = store.make_job(context, stems, self.test_delay, self.tile, self.test_tile_delay, what=what,
                                 baker_window=baker_window, channels=channels,
                                 channel_objects=channel_copies(context, channels), lo=lo,
                                 resume=getattr(self, 'resume', False))
        proc = store.start_bake(job, hidden=not visible or baker_window)
        store._run['blend'] = blend
        st = _state(context)
        n_items = len(stems) + len(lo)  # light-occlusion journal decision 16: LO and GI as items of their own
        st.running, st.n_done, st.n_total, st.current, st.report = True, 0, n_items, '', ''
        st.progress = 0.0
        st.tile = st.n_tiles = st.pose = st.n_poses = st.copy = st.n_copies = 0
        if self.wait:
            proc.wait()
            finish_bake()
        elif getattr(self, 'own_timer', True) and not bpy.app.timers.is_registered(_poll_timer):
            # bake-panel journal hand-off 2: a job of the queue is followed by the queue's timer instead
            bpy.app.timers.register(_poll_timer, first_interval=0.5)
        self.report({'INFO'}, f"{'Blend Run' if blend else 'AO Bake'}: {n_items} masters in a second Blender")
        return {'FINISHED'}


class FSS_OT_AOBakeCancel(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_cancel'
    bl_label = 'Cancel'
    bl_description = ('Stop the bake after the current tile; the finished masters are kept, the object being baked '
                      'keeps its old master')
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return store.running()

    def execute(self, context):
        store.cancel()
        return {'FINISHED'}


def blend_undo_stems(context, objects=None):
    """Light-occlusion journal decision 70: the masters of these objects (None: the selected objects) whose last blend
    can be undone."""
    folder = store.bake_folder()
    if not folder or store._state.get('refreshed') is None:
        return []
    try:
        have = set(os.listdir(blend_mod.undo_folder(folder)))
    except OSError:
        return []
    masters = store.read_index(folder).get('masters', {})
    objs = context.selected_objects if objects is None else objects
    return [stem for stem in store.items_for_objects(objs) if stem + '.json' in have
            and blend_mod.undo_problem(folder, stem, masters.get(stem), blend_mod.undo_record(folder, stem)) is None]


def job_undo_objects(job_id):
    """Bake panel hand-off 8: the objects of a queue job (its entry's Undo Blend), None when the job is gone."""
    job = queue.job_of(job_id)
    return None if job is None else queue.job_objects(job)[0]


class FSS_OT_AOBlendUndo(bpy.types.Operator):
    bl_idname = 'fss.ao_blend_undo'
    bl_label = 'Undo Blend'
    bl_description = ("Take back the last blend of this job's objects' masters, whatever is selected: every layer it "
                      "blended (Bake Master of AO, LO and GI; To Master of AO, Curvature, LO, GI, Albedo, Roughness, "
                      "Metal and Emissive) as before it. One step; not once that layer was baked or written again")
    bl_options = {'REGISTER'}

    job: bpy.props.IntProperty(default=0, options={'HIDDEN', 'SKIP_SAVE'})  # the queue entry's job; 0: the selection

    @classmethod
    def poll(cls, context):
        return (_available(cls) and context.mode == 'OBJECT' and not store.running() and _apply_run['gen'] is None
                and not queue.active())

    def execute(self, context):
        folder = store.bake_folder()
        objs = None
        if self.job:  # hand-off 8: the job's objects, not the selection
            objs = job_undo_objects(self.job)
            if objs is None:
                self.report({'WARNING'}, 'Undo Blend: the job is no longer in the queue')
                return {'CANCELLED'}
        stems = blend_undo_stems(context, objs)
        if not stems:
            self.report({'WARNING'}, 'Undo Blend: nothing to undo')
            return {'CANCELLED'}
        preview.cancel_copy('a blend undone')
        rep = blend_mod.undo(folder, stems)
        for line in rep['lines']:
            print('AO Run:', line)
        _state(context).report = '\n'.join(['Undo Blend'] + rep['lines'])
        if rep['kinds']:
            preview.drop_baked(rep['kinds'])
            preview.request_update()
        store.regrade()
        sync_state(context)
        self.report({'INFO'}, 'Undo Blend: ' + ('; '.join(rep['lines']) or 'nothing undone'))
        return {'FINISHED'} if rep['kinds'] else {'CANCELLED'}


class FSS_OT_AOBakeSelect(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_select'
    bl_label = 'Select'
    bl_description = 'Select the objects whose master is in this state (from the last Refresh)'
    bl_options = {'REGISTER', 'UNDO'}

    which: bpy.props.EnumProperty(items=[
        ('OUTDATED', 'Missing and Stale', "Select the objects with something to bake for the ticked AO and CM: a "
         "missing or stale master, a stale denoise or curvature (from the last Refresh)"),
        ('STALE', 'Stale', "Select the objects whose AO master is stale: their mesh, shape or surroundings "
         "changed"),
        ('MISSING', 'Missing', "Select the objects without an AO master")], default='OUTDATED')
    material: bpy.props.StringProperty(options={'SKIP_SAVE'})  # only this texture set's objects (the list's buttons)
    @classmethod
    def description(cls, context, props):
        return cls.bl_rna.properties['which'].enum_items[props.which].description or cls.bl_description

    @classmethod
    def poll(cls, context):
        if not _available(cls):
            return False
        return context.mode == 'OBJECT' and store._state['refreshed'] is not None

    def execute(self, context):
        items = store._state['items']
        if self.which == 'OUTDATED':
            s = context.scene.fss_ao_bake
            what, _needs = store.bake_choice(list(items), s.bake_ao, s.curvature, False,
                                             store.denoise_opts(context.scene))
            stems = set(what) | set(store.channel_choice(list(items), bake_groups(s), False))
            stems |= set(store.lo_choice(list(items), store.lo_layers_wanted(s), False))  # light-occlusion d. 16
        else:
            grades = {'STALE': ('MESH', 'SHAPE', 'SURROUNDINGS'), 'MISSING': ('MISSING',)}[self.which]
            stems = {st for st, it in items.items() if it['grade'] in grades and not it.get('channels_only')}
        if self.material:
            stems &= set(store._state['sets'].get(self.material, {}).get('items', ()))
        names = {n for st in stems for n in items[st]['users']}
        n_sel, hidden = 0, 0
        for obj in context.view_layer.objects:
            want = obj.name in names
            obj.select_set(want)
            if want:
                if obj.select_get():
                    n_sel += 1
                else:
                    hidden += 1
        self.report({'WARNING'} if hidden else {'INFO'},
                    f'{n_sel} objects selected' + (f'; {hidden} hidden, not selected' if hidden else ''))
        return {'FINISHED'}


def _active_mesh(context):
    obj = context.active_object
    return obj if obj is not None and obj.type == 'MESH' else None


def tree_targets(context):
    """Decision 63: the objects the Detected tree is for: the selected meshes when there are several, else the
    active mesh."""
    sel = sorted((o for o in getattr(context, 'selected_objects', None) or () if o.type == 'MESH'),
                 key=lambda o: o.name)
    if len(sel) > 1:
        return sel
    obj = _active_mesh(context)
    return [obj] if obj is not None else []


_tree_cache = dict(key=None, tree=None)
_tree_open = set()  # the unfolded rows (names); panel state only, not saved


def detected_tree(context):
    """Decision 63: the occluders the scene rule detected (last Refresh) for the tree's objects, joined, with their
    parents: dict(targets (names with a Refresh result), missing (names without), rules {target: set}, members {row:
    detected names in its branch}, children {row: sorted child rows}, parent {row: its parent row}, roots, depth {row:
    n}, count {row: number of targets that detect something in its branch}, gap {row: the smallest gap in its branch,
    metres}, own_gap {detected: its gap}, detected (the detected names)). An empty parent is a row only when its
    branch holds two objects or more that are not empties (decision 70); its children move up to the next row above.
    Cached until the targets or the Refresh change."""
    targets = tree_targets(context)
    rules_all = store._state.get('scene_rule', {})
    key = (tuple(o.name for o in targets), store._state.get('rule_gen', 0))
    if _tree_cache['key'] == key:
        return _tree_cache['tree']
    rules = {o.name: set(rules_all[o.name]) for o in targets if o.name in rules_all}
    objects = context.scene.objects
    members, kids, parent, chains = {}, {}, {}, {}
    by_name = {o.name: o for o in objects}  # one pass: objects.get scans every object per call
    for d in sorted(set().union(*rules.values()) if rules else ()):
        o = by_name.get(d)
        if o is None:
            continue
        chain = []
        whole = []  # Session 53: the whole parent chain by name, for the rows' state
        p = o
        while p is not None:
            whole.append(p.name)
            p = p.parent
        chains[d] = whole
        while o is not None:
            chain.append(o.name)
            o = o.parent if o.parent is not None and o.parent.name in by_name else None
        for i, n in enumerate(chain):
            members.setdefault(n, []).append(d)
            if i + 1 < len(chain):
                parent[n] = chain[i + 1]
                kids.setdefault(chain[i + 1], set()).add(n)
    solid = {}  # objects that are not empties in each row's branch, the row not counted

    def count_solid(n):
        if n not in solid:
            solid[n] = sum(count_solid(c) + (by_name[c].type != 'EMPTY') for c in kids.get(n, ()))
        return solid[n]
    shown = {n for n in members if by_name[n].type != 'EMPTY' or count_solid(n) >= 2}
    up = {}  # decision 70: a row's parent among the shown rows
    for n in shown:
        p = parent.get(n)
        while p is not None and p not in shown:
            p = parent.get(p)
        if p is not None:
            up[n] = p
    kids = {}
    for n, p in up.items():
        kids.setdefault(p, set()).add(n)
    members = {n: m for n, m in members.items() if n in shown}
    depth = {}
    for n in members:
        k, p = 0, up.get(n)
        while p is not None:
            k, p = k + 1, up.get(p)
        depth[n] = k
    count = {n: sum(1 for t in rules.values() if not t.isdisjoint(m)) for n, m in members.items()}
    gaps_all = store._state.get('scene_gap') or {}
    own_gap = {}
    for t, rule in rules.items():
        g = gaps_all.get(t) or {}
        for d in rule:
            if d in g:
                own_gap[d] = min(own_gap.get(d, g[d]), g[d])
    gap = {n: min((own_gap[d] for d in m if d in own_gap), default=None) for n, m in members.items()}
    tree = dict(targets=list(rules), missing=[o.name for o in targets if o.name not in rules], rules=rules,
                members=members, children={n: sorted(c) for n, c in kids.items()}, parent=up,
                roots=sorted(n for n in members if n not in up), depth=depth, count=count, gap=gap, own_gap=own_gap,
                chains=chains,
                detected=sorted(set().union(*rules.values()) & set(members)) if rules else [])
    _tree_cache.update(key=key, tree=tree)
    return tree


def tree_rows(tree, filter_name='', flat=False, by_distance=False):
    """Decision 63: the rows shown, in order: depth first by name, a branch only when its row is unfolded; with a
    name filter, the matching rows and their parents, folded or not. Flat (decision 70): the detected objects alone.
    By distance (decision 71): nearest first (a parent row by the nearest in its branch), then by name."""
    inf = float('inf')
    gaps = tree['own_gap'] if flat else tree['gap']

    def order(names):
        if not by_distance:
            return sorted(names)
        return sorted(names, key=lambda n: (inf if gaps.get(n) is None else gaps[n], n))
    if flat:
        pattern = f'*{filter_name.lower()}*'
        return order(n for n in tree['detected'] if not filter_name or fnmatch.fnmatchcase(n.lower(), pattern))
    rows, keep = [], set()
    if filter_name:
        pattern = f'*{filter_name.lower()}*'
        for n in tree['members']:
            if fnmatch.fnmatchcase(n.lower(), pattern):
                p = n
                while p is not None and p not in keep:
                    keep.add(p)
                    p = tree['parent'].get(p)

    def walk(n):
        if filter_name and n not in keep:
            return
        rows.append(n)
        if filter_name or n in _tree_open:
            for c in order(tree['children'].get(n, ())):
                walk(c)
    for r in order(tree['roots']):
        walk(r)
    return rows


def _darkens(target, refs, mode, name, rule, chains):
    """Decision 63: does object `name` (in `rule`, the scene rule's occluders of `target`) darken the target, with
    its occluders setting (`mode`) and Custom list (`refs`); `chains`: the tree's parent chains by name (Session
    53)."""
    if mode == 'SCENE':
        return name in rule
    if mode == 'SELF':
        return False
    chain = chains.get(name)
    state = store.custom_state_chain(refs, chain) if chain else None
    if target.fss_ao_bake.custom_scene:
        return state != 'IGNORE' and (name in rule or state == 'ADD')
    return state == 'ADD'


def row_state(context, tree, name):
    """Decision 63: 'ON' (every detected object of the row's branch darkens each tree object that detects it), 'OFF'
    (none does) or 'MIXED'."""
    on = off = False
    targets = {o.name: o for o in tree_targets(context)}  # Session 53: no lookup by name while drawing
    for t, rule in tree['rules'].items():
        target = targets.get(t)
        if target is None:
            continue
        refs = store.custom_refs(target)
        mode = store.occluder_mode(target, context.scene)
        for d in tree['members'].get(name, ()):
            if d not in rule:
                continue
            hit = _darkens(target, refs, mode, d, rule, tree['chains'])
            on, off = on or hit, off or not hit
            if on and off:
                return 'MIXED'
    return 'ON' if on else 'OFF'


def set_row(context, tree, name, on):
    """Decision 63: make the row's branch darken (on) or not darken each tree object that detects something in it.
    Self Only becomes Custom (on), Scene Rule becomes Custom with Scene as occluder (off); the items inside the branch
    are removed and one item on the row (With its children for a parent row) is added when the parents' items do not
    already give the wanted state. Returns the names of the objects changed."""
    objects = context.scene.objects
    row_obj = objects.get(name)
    if row_obj is None:
        return []
    branch = {name} | {c.name for c in row_obj.children_recursive}
    changed = []
    for t, rule in tree['rules'].items():
        target = objects.get(t)
        if target is None or rule.isdisjoint(tree['members'].get(name, ())):
            continue
        s = target.fss_ao_bake
        mode = store.occluder_mode(target, context.scene)
        if (mode == 'SCENE' and on) or (mode == 'SELF' and not on):
            continue  # already so, whatever its list
        scene_on = True if mode == 'SCENE' else False if mode == 'SELF' else s.custom_scene
        kept = [(r.object.name, r.ignore, r.children) for r in s.custom
                if r.object is not None and r.object.name not in branch]
        refs = {}
        for n, ignore, children in kept:
            was = refs.get(n, (False, False))
            refs[n] = (was[0] or ignore, was[1] or children)
        state = store.custom_state(refs, row_obj)
        add = (state != 'IGNORE' if scene_on else state == 'ADD') != on
        before = [(r.object.name, r.ignore, r.children) for r in s.custom if r.object is not None]
        after = kept + ([(name, not on, bool(tree['children'].get(name)))] if add else [])
        if mode == 'CUSTOM' and sorted(after) == sorted(before):
            continue  # already so: its list stays as it is
        if mode != 'CUSTOM':
            s.occluders, s.custom_scene = 'CUSTOM', scene_on
        for i in reversed(range(len(s.custom))):
            if s.custom[i].object is not None and s.custom[i].object.name in branch:
                s.custom.remove(i)
        if add:
            ref = s.custom.add()
            ref.object, ref.ignore = row_obj, not on
            ref.children = bool(tree['children'].get(name))
        s.custom_index = min(max(s.custom_index, 0), len(s.custom) - 1)
        changed.append(t)
    return changed


class FSS_OT_AOTreeSet(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_tree_set'
    bl_label = 'Darkens or Not'
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    name: bpy.props.StringProperty(options={'SKIP_SAVE'})
    on: bpy.props.BoolProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        if properties.on:
            return ('It darkens the object(s) that detect it: Self Only becomes Custom with it added; with Custom, '
                    'it is added (a parent row: with its children)')
        return ('It never darkens the object(s) that detect it: Scene Rule becomes Custom with Scene as occluder and '
                'it ignored; with Custom, it is ignored (a parent row: with its children)')

    @classmethod
    def poll(cls, context):
        if not _available(cls):
            return False
        return context.mode == 'OBJECT'

    def execute(self, context):
        changed = set_row(context, detected_tree(context), self.name, self.on)
        if not changed:
            return {'CANCELLED'}
        what = 'darkens' if self.on else 'ignored for'
        self.report({'INFO'}, f"{self.name} {what} {', '.join(changed)}")
        return {'FINISHED'}


class FSS_OT_AODetect(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_detect'
    bl_label = 'Find Occluders'
    bl_description = ("Find the occluders of the selected objects (the active one) by the scene rule, for the tree; "
                      "only that: the masters' counts stay as the last Refresh left them")
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        if not _available(cls):
            return False
        return context.mode == 'OBJECT' and bool(tree_targets(context))

    def execute(self, context):
        t = time.perf_counter()
        done = store.detect_occluders(context, tree_targets(context))
        if not done:
            self.report({'WARNING'}, 'No selected object gets a master')
            return {'CANCELLED'}
        self.report({'INFO'}, f'Occluders found for {len(done)} object(s) in {time.perf_counter() - t:.2f} s')
        _redraw(sidebar_only=True)
        return {'FINISHED'}


class FSS_OT_AOTreeFold(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_tree_fold'
    bl_label = 'Fold'
    bl_description = "Show or hide this row's children"
    bl_options = {'INTERNAL'}

    name: bpy.props.StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _available(cls)

    def execute(self, context):
        if self.name in _tree_open:
            _tree_open.discard(self.name)
        else:
            _tree_open.add(self.name)
        _redraw(sidebar_only=True)
        return {'FINISHED'}


def branch_objects(view_layer, name):
    """Decision 69: the row's object and all its children at every depth, those visible in the view layer."""
    obj = view_layer.objects.get(name)
    if obj is None:
        return []
    return [o for o in [obj] + list(obj.children_recursive)
            if o.name in view_layer.objects and o.visible_get(view_layer=view_layer)]


class FSS_OT_AOTreeSelect(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_tree_select'
    bl_label = 'Select'
    bl_description = ('Select this object and all its children (only them) and make it the active one (the panel '
                      'then shows it)')
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    name: bpy.props.StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        if not _available(cls):
            return False
        return context.mode == 'OBJECT'

    def execute(self, context):
        view_layer = context.view_layer
        objs = branch_objects(view_layer, self.name)
        if not objs:
            self.report({'WARNING'}, f'{self.name} is not visible in the view layer')
            return {'CANCELLED'}
        for o in view_layer.objects:
            if o.select_get():
                o.select_set(False)
        for o in objs:
            o.select_set(True)
        view_layer.objects.active = view_layer.objects[self.name]
        return {'FINISHED'}


_highlight = dict(names=frozenset(), key=None, batch=None, objs=None)  # decisions 69, 72: the highlighted rows
_highlight_handle = None
HIGHLIGHT_COLOR = (1.0, 0.1, 0.9, 1.0)


def _highlight_draw():
    names = _highlight['names']
    if not names:
        return
    context = bpy.context
    view_layer = context.view_layer
    try:  # Session 53: the objects are found once per highlight, not on every viewport redraw
        if _highlight['objs'] is None:
            by_name = {o.name: o for o in view_layer.objects}
            found = {}
            for n in sorted(names):
                o = by_name.get(n)
                for c in ([o] + list(o.children_recursive)) if o is not None else ():
                    if c.type == 'MESH' and c.name in by_name and c.visible_get(view_layer=view_layer):
                        found[c.name] = c
            _highlight['objs'] = list(found.values())
        objs = _highlight['objs']
        key = (tuple(sorted(names)), context.scene.frame_current, len(objs),
               tuple(tuple(o.matrix_world.translation) for o in objs[:64]))
    except ReferenceError:  # an object removed since
        _highlight.update(objs=None, key=None, batch=None)
        return
    if _highlight['key'] != key:
        import gpu
        import numpy as np
        from gpu_extras.batch import batch_for_shader
        pts = []
        for o in objs:
            me = o.data
            n_v, n_e = len(me.vertices), len(me.edges)
            if not n_e:
                continue
            co = np.empty(n_v * 3, np.float32)
            me.vertices.foreach_get('co', co)
            ed = np.empty(n_e * 2, np.int32)
            me.edges.foreach_get('vertices', ed)
            M = np.array(o.matrix_world, np.float32)
            w = co.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]
            pts.append(w[ed])
        shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')  # as Empty Bounds: line width works everywhere
        coords = np.concatenate(pts) if pts else np.zeros((0, 3), np.float32)
        _highlight.update(key=key, batch=(shader, batch_for_shader(shader, 'LINES', {'pos': coords})))
    import gpu
    shader, batch = _highlight['batch']
    region = context.region
    gpu.state.depth_test_set('NONE')  # on top: seen through what hides it
    gpu.state.blend_set('ALPHA')
    shader.bind()
    shader.uniform_float('viewportSize', (region.width, region.height))
    shader.uniform_float('lineWidth', 2.0)
    shader.uniform_float('color', HIGHLIGHT_COLOR)
    batch.draw(shader)
    gpu.state.blend_set('NONE')


def _tag_views():
    for window in getattr(bpy.context.window_manager, 'windows', ()):
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


class FSS_OT_AOTreeHighlight(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_tree_highlight'
    bl_label = 'Highlight'
    bl_description = ('Draw this object and all its children as a bright wire over the viewport, without selecting '
                      'them; again to clear')
    bl_options = {'INTERNAL'}

    name: bpy.props.StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _available(cls)

    def execute(self, context):
        names = frozenset() if _highlight['names'] == {self.name} else frozenset((self.name,))
        _highlight.update(names=names, key=None, batch=None, objs=None)
        _tag_views()
        _redraw(sidebar_only=True)
        return {'FINISHED'}


class FSS_OT_AOTreeSelectAll(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_tree_select_all'
    bl_label = 'Select All'
    bl_description = ('Select every detected object of the list (only them) and make the first row of the flat view '
                      'the active one')
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    @classmethod
    def poll(cls, context):
        if not _available(cls):
            return False
        return context.mode == 'OBJECT' and bool(detected_tree(context)['detected'])

    def execute(self, context):
        view_layer = context.view_layer
        st = context.window_manager.fss_ao_bake_state
        rows = tree_rows(detected_tree(context), '', True, st.detected_sort == 'DISTANCE')
        objs = [view_layer.objects[n] for n in rows if n in view_layer.objects
                and view_layer.objects[n].visible_get(view_layer=view_layer)]
        if not objs:
            self.report({'WARNING'}, 'No detected object is visible in the view layer')
            return {'CANCELLED'}
        for o in view_layer.objects:
            if o.select_get():
                o.select_set(False)
        for o in objs:
            o.select_set(True)
        view_layer.objects.active = objs[0]
        self.report({'INFO'}, f'{len(objs)} detected objects selected')
        return {'FINISHED'}


class FSS_OT_AOTreeHighlightAll(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_tree_highlight_all'
    bl_label = 'Highlight All'
    bl_description = 'Draw every detected object of the list as a bright wire over the viewport, without selecting them'
    bl_options = {'INTERNAL'}

    clear: bpy.props.BoolProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _available(cls)

    @classmethod
    def description(cls, context, properties):
        return 'Clear the highlight' if properties.clear else cls.bl_description

    def execute(self, context):
        names = frozenset() if self.clear else frozenset(detected_tree(context)['detected'])
        _highlight.update(names=names, key=None, batch=None, objs=None)
        _tag_views()
        _redraw(sidebar_only=True)
        return {'FINISHED'}


class FSS_OT_AOTreeToggle(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_tree_toggle'
    bl_label = 'Switch'
    bl_description = 'Switch the Detected list between tree and flat view, or between sorting by name and by distance'
    bl_options = {'INTERNAL'}

    what: bpy.props.EnumProperty(items=[('VIEW', 'View', ''), ('SORT', 'Sort', '')], options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _available(cls)

    def execute(self, context):
        st = context.window_manager.fss_ao_bake_state
        if self.what == 'VIEW':
            st.detected_view = 'TREE' if st.detected_view == 'FLAT' else 'FLAT'
        else:
            st.detected_sort = 'NAME' if st.detected_sort == 'DISTANCE' else 'DISTANCE'
        _redraw(sidebar_only=True)
        return {'FINISHED'}


TREE_BUTTONS = ('fss.ao_bake_tree_set', 'fss.ao_bake_tree_highlight', 'fss.ao_bake_tree_select',
                'fss.ao_bake_tree_fold')


def _is_detected_button(context):
    """Decision 72: the right-clicked button is a row of the Detected list (its row, which holds the highlighted
    index, or one of its buttons)."""
    prop = getattr(context, 'button_prop', None)
    ptr = getattr(context, 'button_pointer', None)
    if prop is not None and prop.identifier == 'detected_index' and isinstance(ptr, FSS_AOBakeState):
        return True
    op = getattr(context, 'button_operator', None)
    if op is None:
        return False
    ident = op.rna_type.identifier.lower()  # FSS_OT_ao_bake_tree_select
    return any(ident == 'fss_ot_' + b.split('.', 1)[1] for b in TREE_BUTTONS)


def _detected_menu(self, context):
    """Decision 72: the Detected list's right-click menu: Find Occluders, the view, the sort, Select All and
    Highlight All."""
    if not _is_detected_button(context):
        return
    st = context.window_manager.fss_ao_bake_state
    layout = self.layout
    layout.separator()
    layout.operator('fss.ao_bake_detect', icon='FILE_REFRESH')
    flat = st.detected_view == 'FLAT'
    layout.operator('fss.ao_bake_tree_toggle', text='Tree View' if flat else 'Flat View',
                    icon='OUTLINER' if flat else 'ALIGN_JUSTIFY').what = 'VIEW'
    by_distance = st.detected_sort == 'DISTANCE'
    layout.operator('fss.ao_bake_tree_toggle', text='Sort by Name' if by_distance else 'Sort by Distance',
                    icon='SORTALPHA' if by_distance else 'DRIVER_DISTANCE').what = 'SORT'
    layout.operator('fss.ao_bake_tree_select_all', icon='RESTRICT_SELECT_OFF')
    layout.operator('fss.ao_bake_tree_highlight_all', icon='HIDE_OFF')
    if _highlight['names']:
        layout.operator('fss.ao_bake_tree_highlight_all', text='Clear Highlight', icon='HIDE_ON').clear = True


class FSS_OT_AOCustomOccluders(bpy.types.Operator):
    bl_idname = 'fss.ao_bake_custom_occluders'
    bl_label = 'Custom Occluders'
    bl_description = "Edit the active object's list of occluders"
    bl_options = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(items=[
        ('ADD', 'Add Selected', 'Add the selected objects (but the active one) to the list'),
        ('REMOVE', 'Remove', 'Remove the highlighted object from the list'),
        ('CLEAR', 'Clear', 'Empty the list'),
        ('TOGGLE', 'Add or Ignore', 'Switch the item between Add and Ignore'),
        ('CHILDREN', 'With Its Children', 'Switch whether the item also covers its children')], default='ADD')
    index: bpy.props.IntProperty(default=-1, options={'SKIP_SAVE'})
    # light-occlusion journal decision 35: the AO's Custom list or the Light Occluders
    which: bpy.props.EnumProperty(items=[('AO', 'AO Occluders', ''), ('LO', 'Light Occluders', '')], default='AO',
                                  options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        if properties.which == 'LO':
            return {'ADD': "Add the selected objects (but the active one) to the active object's Light Occluders: "
                           "each blocks this object's light where it stands now, even when it moves",
                    'REMOVE': 'Remove the highlighted object from the list',
                    'CLEAR': "Empty the active object's Light Occluders",
                    'TOGGLE': "Switch between Add (it blocks this object's light where it stands now, even when it "
                              "moves) and Ignore (it never blocks this object's light)",
                    'CHILDREN': "Switch whether the item also covers the object's children at every depth (an item on "
                                "a child wins)"}[properties.action]
        return {'ADD': "Add the selected objects (but the active one) to the active object's occluders",
                'REMOVE': 'Remove the highlighted object from the list',
                'CLEAR': "Empty the active object's list of occluders",
                'TOGGLE': 'Switch between Add (it darkens the object) and Ignore (it never darkens the object)',
                'CHILDREN': "Switch whether the item also covers the object's children at every depth (an item on a "
                            "child wins)"}[properties.action]

    @classmethod
    def poll(cls, context):
        if not _available(cls):
            return False
        return context.mode == 'OBJECT' and _active_mesh(context) is not None

    def execute(self, context):
        obj = _active_mesh(context)
        s = obj.fss_ao_bake
        attr = 'lo_custom' if self.which == 'LO' else 'custom'
        refs = getattr(s, attr)
        idx = attr + '_index'
        if self.action == 'ADD':
            have = {r.object for r in refs if r.object is not None}
            added = 0
            for o in context.selected_objects:
                if o != obj and _listable(o) and o not in have:
                    _add_ref(s, o, attr)
                    added += 1
            what = 'Light Occluders' if self.which == 'LO' else 'occluders'
            self.report({'INFO'}, f'{added} added to the {what} of {obj.name}')
        elif self.action == 'CHILDREN':
            if 0 <= self.index < len(refs):
                refs[self.index].children = not refs[self.index].children
                setattr(s, idx, self.index)
        elif self.action == 'TOGGLE':
            if 0 <= self.index < len(refs):
                refs[self.index].ignore = not refs[self.index].ignore
                setattr(s, idx, self.index)
        elif self.action == 'REMOVE':
            i = getattr(s, idx)
            if 0 <= i < len(refs):
                refs.remove(i)
                setattr(s, idx, min(i, len(refs) - 1))
        else:
            refs.clear()
        return {'FINISHED'}


_apply_run = dict(gen=None, cancel=False, t0=0.0)  # the panel's Apply in steps (decision 45)
APPLY_SLICE_S = 0.1  # work per timer tick before Blender redraws and takes input


class FSS_OT_AOApply(bpy.types.Operator):
    bl_idname = 'fss.ao_apply'
    bl_label = 'Apply'
    bl_description = "Copy the masters into the texture set's AO target (writes files only)"
    bl_options = {'REGISTER'}

    scope: bpy.props.EnumProperty(items=[('SET', 'Texture Set', ''), ('ALL', 'All', ''),
                                         ('SELECTED', 'Selected', '')], default='SET')
    material: bpy.props.StringProperty(options={'SKIP_SAVE'})
    # light-occlusion journal decision 57: what a layer baked for another mesh does; the dialog asks when there is one
    # (its buttons, FSS_OT_AOApplyOutdated, run this operator again with planned set)
    outdated: bpy.props.EnumProperty(
        name="Baked for an Older Mesh", default='KEEP', options={'SKIP_SAVE'},
        items=[('KEEP', "Skip", "Apply writes nothing for those objects in those layers: the texture's pixels under "
                "their faces stay as they were"),
               ('APPLY', "Force Apply", "Copy those layers as they were baked: where the mesh changed, values can "
                "land in the wrong place")])
    planned: bpy.props.BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    # light-occlusion journal decision 64: Run after a paint in Edit Mode: only the selected faces' pixels (_painted)
    faces: bpy.props.BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        if not _available(cls):
            return False
        mode_ok = context.mode == 'OBJECT' or (context.mode == 'EDIT_MESH' and _painted['faces'] is not None)
        return (mode_ok and store._state['refreshed'] is not None and bool(bpy.data.filepath)
                and _apply_run['gen'] is None and not store.running())

    def _faces(self):
        return _painted['faces'] if self.faces else None

    def _materials(self, context):
        """(materials, objects) to apply, or None (reported)."""
        sets = store._state['sets']
        objects = None
        if self.scope == 'SET':
            names = [self.material] if self.material in sets else []
            if names and self.material in bpy.data.materials:
                problem = target_problem(context, bpy.data.materials[self.material])
                if problem:
                    self.report({'ERROR'}, f'AO Apply: {self.material}: {problem}')
                    return None
        elif self.scope == 'ALL':
            names = sorted(sets)
        else:
            objects = list(context.selected_objects)
            stems = set(store.items_for_objects(objects))
            names = sorted(n for n, row in sets.items() if stems & set(row['items']))
        materials = [bpy.data.materials[n] for n in names if n in bpy.data.materials]
        if self.scope == 'SELECTED':  # only the ticked texture sets, each one's target writable
            ticked = [m for m in materials if m.fss_ao_apply.use]
            if materials and not ticked:
                self.report({'WARNING'}, "AO Apply: none of the selection's texture sets is ticked")
                return None
            blocked = [f'{m.name}: {target_problem(context, m)}' for m in ticked if target_problem(context, m)]
            if blocked:
                self.report({'ERROR'}, 'AO Apply: ' + '; '.join(blocked))
                return None
            materials = ticked
        if not materials:
            self.report({'WARNING'}, 'AO Apply: no texture set')
            return None
        return materials, objects

    def _done(self, context, reports, extra=''):
        lines = [line for rep in reports for line in apply_mod.report_lines(rep)]
        if extra:
            lines.append(extra)
        # decision 74: the panel shows only what failed (and Cancel); the whole report goes to the console
        shown = [line for rep in reports if rep.get('error') for line in apply_mod.report_lines(rep)]
        _state(context).apply_report = '\n'.join(shown + ([extra] if extra else []))
        self._reports = reports
        apply_mod.packed_changed()  # bake panel decision 63
        for line in lines:
            print('AO Apply:', line)
        self.report({'WARNING'} if (extra or any(r.get('error') for r in reports)) else {'INFO'},
                    f'AO Apply: {len(reports)} texture set(s)' + (f'; {extra}' if extra else ''))
        if self.faces:  # decision 64: done with the painted faces
            _painted['faces'] = None

    def execute(self, context):
        """In one go (scripts and tests; a layer baked for another mesh as `outdated` says, Skip Object by default);
        after the dialog of decision 57, in steps."""
        got = _apply_plan.pop('got', None) if self.planned else None
        _apply_plan.clear()
        if self.planned and got is None:
            self.report({'WARNING'}, 'AO Apply: nothing planned (press Apply again)')
            return {'CANCELLED'}
        if got is not None and context.window is not None and not bpy.app.background:  # a background Blender has
            return self._start(context, got)  # a window but runs no timer: there in one go
        preview.cancel_copy('an Apply started')  # light-occlusion journal Session 40: one copy at a time
        got = got or self._materials(context)
        if got is None:
            if self.faces:
                _painted['faces'] = None
            return {'CANCELLED'}
        self._done(context, apply_mod.apply(context, *got, outdated=self.outdated, faces=self._faces()))
        return {'FINISHED'}

    def invoke(self, context, event):
        """From the panel: in steps on a timer, with progress and Cancel (decision 45). Light-occlusion journal
        decision 57: when a layer it would copy was baked for another mesh, a dialog names them first; its buttons
        (FSS_OT_AOApplyOutdated) select one or all of them, Force Apply, Apply but Skip, or Cancel."""
        _apply_plan.clear()
        if context.window is None or bpy.app.background:
            return self.execute(context)
        preview.cancel_copy('an Apply started')  # light-occlusion journal Session 40: one copy at a time
        got = self._materials(context)
        if got is None:
            if self.faces:
                _painted['faces'] = None
            return {'CANCELLED'}
        # decision 64: Run's Apply of the painted faces asks nothing (a layer baked for an older mesh is skipped, as
        # Apply but Skip)
        listed = apply_mod.outdated_layers(context, *got) if not self.faces else None
        if listed:
            _apply_plan.update(got=got, listed=listed)
            context.window_manager.popup_menu(_outdated_dialog, title='Apply: Layers Baked for an Older Mesh',
                                              icon='ERROR')
            return {'CANCELLED'}  # the dialog's buttons run the Apply (planned) or select the objects
        return self._start(context, got)

    def _start(self, context, got):
        """The Apply in steps on a timer (decision 45)."""
        _apply_plan.clear()
        st = _state(context)
        st.applying, st.apply_set, st.apply_sets, st.apply_factor = True, 0, len(got[0]), 0.0
        st.apply_material, st.apply_what, st.apply_elapsed = got[0][0].name, 'Starting', 0.0
        # bpy.context, not the invoke's context, which is not valid after invoke returns
        _apply_run.update(gen=apply_mod.apply_steps(bpy.context, *got, outdated=self.outdated, faces=self._faces()),
                          cancel=False, t0=time.time())
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.02, window=context.window)
        wm.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _end(self, context):
        context.window_manager.event_timer_remove(self._timer)
        gen = _apply_run['gen']
        _apply_run.update(gen=None, cancel=False)
        _state(context).applying = False
        _redraw()
        return gen

    def modal(self, context, event):
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        st = _state(context)
        gen = _apply_run['gen']
        if _apply_run['cancel']:
            self._end(context)
            gen.close()  # the set being applied: its .tmp removed, its file untouched
            done = st.apply_set
            self._done(context, [], f'cancelled: {done} of {st.apply_sets} texture set(s) written before, '
                                    f'{st.apply_material} not written')
            return {'CANCELLED'}
        t = time.time()
        try:
            while time.time() - t < APPLY_SLICE_S:
                i, n, name, frac, what = next(gen)
                st.apply_set, st.apply_sets, st.apply_material, st.apply_what = i, n, name, what
                st.apply_factor = (i + frac) / max(n, 1)
        except StopIteration as stop:
            self._end(context)
            self._done(context, stop.value or [])
            return {'FINISHED'}
        except Exception as exc:
            self._end(context)
            gen.close()
            self._done(context, [], f'stopped by an error: {exc}')
            return {'CANCELLED'}
        st.apply_elapsed = time.time() - _apply_run['t0']
        _redraw(sidebar_only=True)
        return {'RUNNING_MODAL'}


OUTDATED_LISTED = 12  # the dialog's object buttons at most; Select All selects every one


def _outdated_dialog(menu, context):
    """Light-occlusion journal decision 57's dialog (as the maintainer drew it): the objects whose layers were baked
    for an older mesh, each a button that selects it, Select All, then Force Apply, Apply but Skip (n) objects and
    Cancel. A popup menu: a button closes it and runs its action."""
    listed = _apply_plan.get('listed') or []
    layout = menu.layout
    layout.operator_context = 'EXEC_DEFAULT'
    layout.label(text='These layers were baked before the mesh changed (Mesh Changed):')
    layout.operator('fss.ao_apply_outdated', text='Select All', icon='RESTRICT_SELECT_OFF').action = 'SELECT_ALL'
    for name, layers in listed[:OUTDATED_LISTED]:
        op = layout.operator('fss.ao_apply_outdated', text=f"{name}: {', '.join(layers)}", icon='OBJECT_DATA')
        op.action, op.name = 'SELECT', name
    if len(listed) > OUTDATED_LISTED:
        layout.label(text=f'and {len(listed) - OUTDATED_LISTED} more (Select All selects them too)', icon='BLANK1')
    layout.separator()
    row = layout.row()
    row.operator('fss.ao_apply_outdated', text='Force Apply').action = 'FORCE'
    n = len(listed)
    row.operator('fss.ao_apply_outdated',
                 text=f"Apply but Skip ({n}) object{'s' if n != 1 else ''}").action = 'SKIP'
    row.operator('fss.ao_apply_outdated', text='Cancel').action = 'CANCEL'


class FSS_OT_AOApplyOutdated(bpy.types.Operator):
    """A button of the Apply's dialog for layers baked for an older mesh (light-occlusion journal decision 57)."""
    bl_idname = 'fss.ao_apply_outdated'
    bl_label = 'Layers Baked for an Older Mesh'
    bl_options = {'INTERNAL'}

    action: bpy.props.EnumProperty(items=[('SELECT', 'Select', ''), ('SELECT_ALL', 'Select All', ''),
                                          ('FORCE', 'Force Apply', ''), ('SKIP', 'Apply but Skip', ''),
                                          ('CANCEL', 'Cancel', '')], options={'SKIP_SAVE'})
    name: bpy.props.StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        return {'SELECT': 'Select this object (only it) and close, without applying',
                'SELECT_ALL': 'Select these objects (only them) and close, without applying',
                'FORCE': 'Apply every object, these too: where their mesh changed, values can land in the wrong '
                         'place',
                'SKIP': "Apply every object but these: the texture's pixels under their faces stay as they were",
                'CANCEL': 'Close without applying'}.get(props.action, '')

    def execute(self, context):
        if self.action in ('FORCE', 'SKIP'):
            if 'got' not in _apply_plan:
                return {'CANCELLED'}
            # the Apply runs on (in steps on its own timer, with a window); this button's work is done
            bpy.ops.fss.ao_apply('EXEC_DEFAULT', outdated='APPLY' if self.action == 'FORCE' else 'KEEP',
                                 planned=True)
            return {'FINISHED'}
        listed = [name for name, _layers in (_apply_plan.get('listed') or [])]
        _apply_plan.clear()
        if self.action == 'CANCEL':
            return {'CANCELLED'}
        names = [self.name] if self.action == 'SELECT' else listed
        view_layer = context.view_layer
        objs = [o for o in (view_layer.objects.get(n) for n in names) if o is not None]
        if not objs:
            self.report({'WARNING'}, 'Not in this view layer: ' + ', '.join(names))
            return {'CANCELLED'}
        for o in view_layer.objects:
            if o.select_get(view_layer=view_layer):
                o.select_set(False, view_layer=view_layer)
        for o in objs:
            o.select_set(True, view_layer=view_layer)
        view_layer.objects.active = objs[0]
        hidden = [o.name for o in objs if not o.visible_get(view_layer=view_layer)]
        if hidden:
            self.report({'WARNING'}, 'Selected, but hidden: ' + ', '.join(hidden))
        return {'FINISHED'}


class FSS_OT_AOApplyCancel(bpy.types.Operator):
    bl_idname = 'fss.ao_apply_cancel'
    bl_label = 'Cancel'
    bl_description = ('Stop Apply: the texture set being applied keeps its file as it was; sets already applied '
                      'stay written')
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return _apply_run['gen'] is not None

    def execute(self, context):
        _apply_run['cancel'] = True
        return {'FINISHED'}


# ---------------------------------------------------------------------------------------------------------------------
# Panel
# ---------------------------------------------------------------------------------------------------------------------

def selected_sets(context):
    """The texture sets of the selected objects' masters (from the last Refresh); None when nothing is selected."""
    objs = list(getattr(context, 'selected_objects', None) or [])
    if not objs:
        return None
    items = store._state['items']
    return {m for s in store.items_for_objects(objs) if s in items for m in items[s]['sets']}


def apply_material(context, st):
    """The texture set the Apply box is for: the only one of the selection, else the highlighted row when the list
    shows it; None when there is no such row."""
    sel = selected_sets(context)
    shown = [r.material for r in st.sets if sel is None or r.material in sel]
    if sel is not None and len(shown) == 1:
        name = shown[0]
    else:
        row = st.sets[st.active_set] if 0 <= st.active_set < len(st.sets) else None
        name = row.material if row is not None and row.material in shown else None
    return bpy.data.materials.get(name) if name else None


CH_TARGETS = {'albedo': ('Albedo', apply_mod.P_BASE, 'base colour', 'Base colour texture'),  # decision 96
              'emis': ('Emissive', apply_mod.P_EMIS, 'emissive', 'Emissive texture')}


def target_problems(context, material, groups=None):
    """Decision 97: why Apply cannot write this texture set's targets, per ticked Apply channel (the AO, Roughness
    and Metal: the AO section's Target; Albedo and Emissive: their own; the curvature: its folder), each once.
    groups: the layers asked for ('ao', 'curv', 'albedo', 'rough', 'metal', 'emis'; bake-panel redesign hand-off 3a:
    one layer's From Master), else the Apply ticks."""
    a = material.fss_ao_apply
    s = context.scene.fss_ao_bake
    if groups is not None:
        from types import SimpleNamespace
        s = SimpleNamespace(apply_ao='ao' in groups, apply_cm='curv' in groups, apply_normal='normal' in groups,
                            **{f'apply_{g}': g in groups for g in store.core.CHANNEL_GROUPS + store.core.LO_GROUPS})
    out = []
    no_ao = set_channels_only(material)  # decision 110: no AO applied to it (bake panel decision 25: its curvature)
    orm_users = (s.apply_ao and not no_ao) or s.apply_rough or s.apply_metal
    if orm_users and a.target == 'ORM':
        orm = apply_mod.orm_image(material)
        if orm is None:
            out.append('No texture in the ORM slot')
        elif apply_mod.slot_missing(orm):
            out.append(f'ORM texture file not found: {apply_mod.image_path(orm) or orm.name}')
        elif apply_mod.packed_problem(orm):  # bake panel decision 63
            out.append(apply_mod.packed_problem(orm))
    for g, (_title, prop, slot, label) in CH_TARGETS.items():
        if getattr(s, f'apply_{g}') and getattr(a, f'{g}_target') == 'SLOT':
            image = getattr(material, prop, None)
            if not isinstance(image, bpy.types.Image):
                out.append(f'No texture in the {slot} slot')
            elif apply_mod.slot_missing(image):
                out.append(f'{label} file not found: {apply_mod.image_path(image) or image.name}')
            elif apply_mod.packed_problem(image):
                out.append(apply_mod.packed_problem(image))
    if getattr(s, 'apply_normal', False) and getattr(a, 'normal_target', 'FILE') == 'SLOT':  # hand-off 6
        image = getattr(material, 'msfs_normal_texture', None)
        if not isinstance(image, bpy.types.Image):
            out.append('No texture in the normal slot')
        elif apply_mod.slot_missing(image):
            out.append(f'Normal texture file not found: {apply_mod.image_path(image) or image.name}')
        elif apply_mod.packed_problem(image):
            out.append(apply_mod.packed_problem(image))
    for kind, on in (('ao', orm_users and a.target == 'FILE'),
                     ('curv', s.apply_cm and (not no_ao or store.core.LAYER_LAYOUTS)),
                     ('albedo', s.apply_albedo and a.albedo_target == 'FILE'),
                     ('emis', s.apply_emis and a.emis_target == 'FILE'),
                     ('ao', getattr(s, 'apply_normal', False) and getattr(a, 'normal_target', 'FILE') == 'FILE'),
                     ('ao', getattr(s, 'apply_lo', False) or getattr(s, 'apply_gi', False))):  # hand-off 3b
        if on:
            folder = apply_mod.output_folder(context.scene, kind)
            line = f'Output folder cannot be made: {folder}'
            if (not (os.path.isdir(folder) or os.path.isdir(os.path.dirname(folder.rstrip('\\/'))))
                    and line not in out):
                out.append(line)
    return out


def set_channels_only(material):
    """Decision 110: a texture set of objects with the Skip-AO-Bake tag only (decision 112): the material channels alone."""
    row = store._state['sets'].get(material.name)
    return bool(row and row.get('channels_only'))


def target_problem(context, material):
    """Why Apply cannot write this texture set's ticked targets, or '' (target_problems joined)."""
    return '; '.join(target_problems(context, material))


def _draw_size(layout, settings, prop, path):
    """Resolution: the file's own size when it exists (Apply keeps it), else the choice for a new file."""
    size = apply_mod.existing_size(path)
    if size is None:
        layout.prop(settings, prop)
        return
    row = layout.row(align=True)
    row.label(text='Resolution:')
    row.label(text=f'{size[0]} x {size[1]} (the file\'s size)')


def apply_check(context):
    """Apply Selected's texture sets: (ticked set names of the selection, [(name, why its target cannot be written)])."""
    sel = selected_sets(context) if context.selected_objects else set()
    ticked, blocked = [], []
    for name in sorted(sel or ()):
        mat = bpy.data.materials.get(name)
        if mat is None or not mat.fss_ao_apply.use:
            continue
        ticked.append(name)
        problem = target_problem(context, mat)
        if problem:
            blocked.append((name, problem))
    return ticked, blocked


class FSS_UL_AOSets(bpy.types.UIList):
    """The texture sets; with objects selected, only theirs."""

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        mat = bpy.data.materials.get(item.material)
        if mat is not None:
            row.prop(mat.fss_ao_apply, 'use', text='')
        split = row.split(factor=0.55, align=True)
        split.label(text=item.material, icon='MATERIAL')
        if item.chan_only:  # decision 110: no AO grades
            split.label(text=f'{item.n_total} channels only', icon='COLOR')
            return
        if not (item.n_missing or item.n_stale):
            split.label(text=f'{item.n_total} complete', icon='CHECKMARK')
            return
        cols = split.split(factor=0.5, align=True)
        for n, which, word in ((item.n_missing, 'MISSING', 'missing'), (item.n_stale, 'STALE', 'stale')):
            if n:
                cell = cols.row(align=True)
                cell.alert = True
                op = cell.operator('fss.ao_bake_select', text=f'{n} {word}', icon='RESTRICT_SELECT_OFF')
                op.which, op.material = which, item.material
            else:
                cols.label(text='')

    def filter_items(self, context, data, propname):
        sel = selected_sets(context)
        rows = getattr(data, propname)
        return [self.bitflag_filter_item if (sel is None or r.material in sel) else 0 for r in rows], []


def _inherited(refs, o):
    """Decision 63: what the parents' items with With its children on say about `o`: 'ADD', 'IGNORE' or None."""
    p = o.parent
    while p is not None:
        entry = refs.get(p.name)
        if entry is not None and entry[1]:
            return 'IGNORE' if entry[0] else 'ADD'
        p = p.parent
    return None


class FSS_UL_AOOccluders(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        """Decision 60: the icon switches Add (green plus) and Ignore (red cross, the row in red); an item without
        effect is greyed: Ignore with Scene as occluder off (unless a parent's item adds it), Add with it on for an
        object the scene rule already includes (known after a Refresh). Decision 63: the second icon switches With
        its children; such an item is never greyed."""
        row = layout.row(align=True)
        if item.object is None:
            row.label(text='(deleted)', icon='ERROR')
            return
        obj = data.id_data
        if item.children:
            effective = True
        elif item.ignore:
            effective = data.custom_scene or _inherited(store.custom_refs(obj), item.object) == 'ADD'
        else:
            effective = not (data.custom_scene and
                             item.object.name in store._state.get('scene_rule', {}).get(obj.name, ()))
        row.active = effective
        row.alert = item.ignore
        op = row.operator('fss.ao_bake_custom_occluders', text='', emboss=False,
                          icon='CANCEL' if item.ignore else 'ADD')
        op.action = 'TOGGLE'
        op.index = index
        op = row.operator('fss.ao_bake_custom_occluders', text='', icon='CON_CHILDOF', depress=item.children)
        op.action = 'CHILDREN'
        op.index = index
        row.label(text=item.object.name + ('  + children' if item.children else '') +
                  ('  (ignored)' if item.ignore else ''))


class FSS_UL_LightOccluders(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        """Light-occlusion journal decision 35: as the AO's list, the icon switching Add (green plus) and Ignore (red
        cross, the row in red); an item without effect is greyed (known after a Refresh): Add on an object that
        blocks light anyway (a static blocker), Ignore on one that blocks none anyway (a mover, decision 34)."""
        row = layout.row(align=True)
        if item.object is None:
            row.label(text='(deleted)', icon='ERROR')
            return
        lo_scene = store._state.get('lo_scene') or {}
        blocks = item.object.name in set(lo_scene.get('occluders') or ())
        row.active = item.children or (blocks if item.ignore else not blocks)
        row.alert = item.ignore
        op = row.operator('fss.ao_bake_custom_occluders', text='', emboss=False,
                          icon='CANCEL' if item.ignore else 'ADD')
        op.action, op.index, op.which = 'TOGGLE', index, 'LO'
        op = row.operator('fss.ao_bake_custom_occluders', text='', icon='CON_CHILDOF', depress=item.children)
        op.action, op.index, op.which = 'CHILDREN', index, 'LO'
        row.label(text=item.object.name + ('  + children' if item.children else '') +
                  ('  (ignored)' if item.ignore else ''))


OBJECT_ICONS = {'MESH': 'OUTLINER_OB_MESH', 'EMPTY': 'OUTLINER_OB_EMPTY', 'ARMATURE': 'OUTLINER_OB_ARMATURE',
                'CURVE': 'OUTLINER_OB_CURVE', 'LIGHT': 'OUTLINER_OB_LIGHT', 'CAMERA': 'OUTLINER_OB_CAMERA'}


class FSS_UL_AODetected(bpy.types.UIList):
    """Decisions 62 and 63: the occluders the scene rule detected at the last Refresh for the active object, or
    joined for the selected meshes when several are selected, as a tree with their parents (the scene's objects
    filtered and ordered). Each row: [+] (lit: it darkens) and [-] (lit red: it never darkens; both unlit: mixed),
    the highlight and select buttons (the object with its children, decisions 66 and 69), the fold arrow of a parent
    row, the name (a click highlights the row), on a parent row the number of detected objects in its branch, the gap
    (decision 70: the smallest in the branch; flat view: the object's own), joined the number of selected objects that
    detect it."""

    def filter_items(self, context, data, propname):
        objects = getattr(data, propname)
        st = context.window_manager.fss_ao_bake_state
        rows = tree_rows(detected_tree(context), self.filter_name, st.detected_view == 'FLAT',
                         st.detected_sort == 'DISTANCE')
        pos = {n: i for i, n in enumerate(rows)}
        flags = [self.bitflag_filter_item if o.name in pos else 0 for o in objects]
        order, k = [], len(rows)
        for o in objects:
            if o.name in pos:
                order.append(pos[o.name])
            else:
                order.append(k)
                k += 1
        return flags, order

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        tree = detected_tree(context)
        name = item.name
        if name not in tree['members']:
            return
        state = row_state(context, tree, name)
        row = layout.row(align=True)
        sub = row.row(align=True)
        sub.active = state != 'OFF'
        op = sub.operator('fss.ao_bake_tree_set', text='', icon='ADD', depress=state == 'ON')
        op.name, op.on = name, True
        sub = row.row(align=True)
        sub.active = state != 'ON'
        sub.alert = state == 'OFF'
        op = sub.operator('fss.ao_bake_tree_set', text='', icon='REMOVE', depress=state == 'OFF')
        op.name, op.on = name, False
        op = row.operator('fss.ao_bake_tree_highlight', text='', icon='HIDE_OFF', depress=name in _highlight['names'])
        op.name = name
        op = row.operator('fss.ao_bake_tree_select', text='', icon='RESTRICT_SELECT_OFF')
        op.name = name
        row.separator()
        flat = context.window_manager.fss_ao_bake_state.detected_view == 'FLAT'
        for _ in range(0 if flat else tree['depth'].get(name, 0)):
            row.label(text='', icon='BLANK1')
        kids = None if flat else tree['children'].get(name)
        if flat:
            pass
        elif kids:
            op = row.operator('fss.ao_bake_tree_fold', text='', emboss=False,
                              icon='DISCLOSURE_TRI_DOWN' if name in _tree_open or self.filter_name
                              else 'DISCLOSURE_TRI_RIGHT')
            op.name = name
        else:
            row.label(text='', icon='BLANK1')
        text = f"{name}  ({len(tree['members'][name])})" if kids else name
        row.label(text=text, icon=OBJECT_ICONS.get(item.type, 'OBJECT_DATA'))  # a click highlights the row
        g = tree['own_gap'].get(name) if flat else tree['gap'].get(name)  # decision 70: the distance column
        sub = row.row(align=True)
        sub.alignment = 'RIGHT'
        sub.ui_units_x = 2.6
        sub.label(text='' if g is None else f'{g * 1000:.0f} mm')
        if len(tree['targets']) > 1:  # a narrow column on the right: the name keeps the row's width
            sub = row.row(align=True)
            sub.alignment = 'RIGHT'
            sub.ui_units_x = 2.0
            sub.label(text=f"{tree['count'].get(name, 0)}/{len(tree['targets'])}")


def _motion_info(obj):
    """Decision 59: the object's motion from the last Refresh (its copy's for a shared mesh): dict(mover, against,
    pose_range, pose_note), or None before a Refresh or for an object without a master."""
    item = store._state['items'].get(store._state['by_object'].get(obj.name))
    if item is None:
        return None
    src = next((c for c in item.get('copies') or () if c['object'] == obj.name), None) or item
    if src is item and item.get('copies'):  # One Instance: a copy not baked itself
        return None
    return dict(mover=bool(src.get('mover')), against=src.get('against') or [], pose_range=src.get('pose_range'),
                pose_note=src.get('pose_note') or '', occluder_mode=src.get('occluder_mode'),
                occluders=src.get('occluders') or [])


def _draw_blends(box, item, which):
    """Light-occlusion journal decision 70: the master's Blend Runs since its bake (which 0: AO, 1: LO and GI)."""
    folder = store.bake_folder()
    if not item or not folder:
        return
    entry = store.read_index(folder).get('masters', {}).get(item.get('key'))
    line = blend_mod.blend_lines(entry)[which]
    if line:
        box.label(text=f"{'AO' if which == 0 else 'LO and GI'}: {line}", icon='MOD_OPACITY')


def draw_detected(body, context, obj, o):
    """Decisions 62, 63, 66, 68, 115: the Detected Occluders tree of the selected objects (bake-panel redesign: in the
    Ambient Occlusion panel's Bake Master tab)."""
    tree = detected_tree(context)  # decisions 62 and 63
    joined = len(tree_targets(context)) > 1
    if joined and o.occluders == 'CUSTOM':
        body.label(text=f'The list above is {obj.name}\'s; the tree below is for the selected', icon='INFO')
    if not tree['targets']:  # decision 68: the scene rule alone, quick
        body.operator('fss.ao_bake_detect', icon='VIEWZOOM')
    else:
        n = len(set().union(*tree['rules'].values()))
        what = f"for {len(tree['targets'])} selected" if joined else 'by the scene rule'
        row = body.row(align=True)
        row.label(text=f"Detected {what}: {n} object{'s' if n != 1 else ''}", icon='VIEWZOOM')
        # decision 72: refresh, view and sort in the list's right-click menu
        if tree['missing']:
            body.label(text=f"{len(tree['missing'])} selected not found yet", icon='ERROR')
        if n:
            body.template_list('FSS_UL_AODetected', '', context.scene, 'objects',
                               context.window_manager.fss_ao_bake_state, 'detected_index', rows=6)
        else:  # no row to right-click
            body.operator('fss.ao_bake_detect', icon='FILE_REFRESH')




def _section(layout, idname, title, default_closed=True):
    """Decision 115: a collapsible part of a box (Blender's layout panel, its open state kept per region): its body,
    or None while it is closed (nothing in it is drawn or computed)."""
    header, body = layout.panel(idname, default_closed=default_closed)
    header.label(text=title)
    return body


def _lines(layout, text, icon='NONE'):
    for i, line in enumerate(text.splitlines()):
        layout.label(text=line, icon=icon if i == 0 else 'BLANK1')


def _fmt_time(seconds):
    seconds = max(0, int(seconds))
    return f'{seconds // 60}:{seconds % 60:02d}'


class FSS_PT_AOBake(bpy.types.Panel):
    """Bake-panel redesign decisions 2, 73: why the bake cannot run here, the progress of a bake or Apply started
    without the queue, then Masters, the selected objects, Default Settings, the Jobs Queue and the preview
    (ao_bake_panel.draw_panel)."""
    bl_idname = 'FSS_PT_ao_bake'
    bl_label = 'Bake'  # decision 76: more than AO
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'FSS MSFS Tools'
    bl_order = 8

    def draw(self, context):
        layout = self.layout
        st = _state(context)
        why = ao_unavailable()
        if why:  # apply-native-copy decision 6: the reason on one line; the operators' polls grey the buttons
            layout.label(text=f'Not available: {why}', icon='ERROR')
        if not queue.active():  # a bake or Apply not of the queue (a script's): its progress and Cancel
            _draw_progress(layout, st)
        if st.report:
            _lines(layout.column(align=True), st.report, 'INFO')
        if st.apply_report:
            _lines(layout.column(align=True), st.apply_report, 'INFO')
        from . import ao_bake_panel
        ao_bake_panel.draw_panel(layout, context)


def _draw_progress(layout, st):
    """While a bake or Apply runs: only its progress and Cancel (decisions 44, 45; OptiX baker decision 30); Run's
    apply waiting for the bake (decision 75). Returns True when drawn. AO Bake draws it; Run is hidden meanwhile."""
    if st.running and preview.copying() and preview._job['origin'] == 'bake':
        # light-occlusion journal decision 42: the bake's last step, the Preview's copies of the baked sets
        box = layout.box()
        box.label(text='Baking', icon='RENDER_STILL')
        col = box.column(align=True)
        f = float(preview._job['done'])
        col.progress(factor=f, text=f'Copying the preview, {f * 100:.0f} %')
        col.label(text=preview._job['what'] or '...')
        col.operator('fss.ao_preview_cancel', icon='CANCEL')
        return True
    if st.running:
        box = layout.box()
        box.label(text='Baking', icon='RENDER_STILL')
        col = box.column(align=True)
        f = max(st.progress, st.n_done / max(st.n_total, 1))
        col.progress(factor=f, text=f'Object {min(st.n_done + 1, st.n_total)} of {st.n_total}, {f * 100:.0f} %')
        col.label(text=st.current or '...')
        if st.phase:  # decision 56
            col.label(text=f'{st.phase}: band {st.tile} of {st.n_tiles}')
        elif st.n_tiles > 1:
            col.label(text=f'Tile {st.tile} of {st.n_tiles}')
        if st.n_copies > 1:  # decision 47: a shared mesh, its copies in their own poses
            col.label(text=f'Copy {max(st.copy, 1)} of {st.n_copies}: {st.copy_name}')
            if st.copy_poses > 1:
                col.label(text=f'Pose {max(st.copy_pose, 1)} of {st.copy_poses}')
        elif st.n_poses > 1:
            col.label(text=f'Pose {max(st.pose, 1)} of {st.n_poses}')
        left = _fmt_time(st.left) if st.left >= 0 else '-'
        col.label(text=f'Spent {_fmt_time(st.elapsed)}, left {left}')
        if _run_next['objects'] is not None:
            col.label(text='Then: apply to the textures', icon='TEXTURE')
        col.operator('fss.ao_bake_cancel', icon='CANCEL')
        return True
    if st.applying:
        box = layout.box()
        box.label(text='Applying', icon='TEXTURE')
        col = box.column(align=True)
        col.progress(factor=st.apply_factor,
                     text=f'Texture set {min(st.apply_set + 1, st.apply_sets)} of {st.apply_sets}')
        col.label(text=st.apply_material)
        col.label(text=st.apply_what)
        f = st.apply_factor
        left = _fmt_time(st.apply_elapsed / f * (1 - f)) if f > 0.02 else '-'
        col.label(text=f'Spent {_fmt_time(st.apply_elapsed)}, left {left}')
        col.operator('fss.ao_apply_cancel', icon='CANCEL')
        return True
    return False


def _target_block(layout, title):
    """A titled, indented column of the Texture Target (AO, Albedo, Emissive, Curvature Map)."""
    layout.label(text=title)
    ind = layout.row()
    ind.separator(factor=2.0)
    return ind.column(align=True)


def draw_ao_target_advanced(col, context, s, a, material, shared=None):
    """Decision 115: the AO target's rows under Advanced (bake-panel redesign: the Ambient Occlusion panel's From
    Master): the ORM texture or the new file's size, its channels, green and blue, the padding, Soften Sharp Edges,
    Strength, Edge Filter. shared(layout, prop): the line under a row shared with other layers (P-8c)."""
    orm = apply_mod.orm_image(material)
    if a.target == 'ORM':
        if orm is not None:
            col.label(text=f'ORM texture: {orm.name}', icon='IMAGE_DATA')
    else:
        _draw_size(col, a, 'resolution', os.path.join(apply_mod.output_folder(context.scene),
                                                      apply_mod.file_name(material, a)))
        row = col.row(align=True)
        row.label(text='Channels')
        row.prop(a, 'layout', expand=True)
        # decision 113: green and blue the roughness and metal Apply fill are not chosen here
        g_fill, b_fill = apply_mod.ao_fills(context.scene, a)
        if a.layout == 'ORM' and not (g_fill and b_fill):
            col.prop(a, 'green_blue', text='Blue' if g_fill else 'Green' if b_fill else None)
            if a.green_blue == 'CUSTOM':  # decision 98
                if not g_fill:
                    col.prop(a, 'orm_roughness', slider=True)
                if not b_fill:
                    col.prop(a, 'orm_metal', slider=True)
            if a.green_blue == 'COPY':
                if orm is None:
                    col.label(text='No ORM texture: green and blue white', icon='ERROR')
                elif a.resolution != 'ORM' and tuple(orm.size) != (int(a.resolution), int(a.resolution)):
                    col.label(text="Another size: roughness and metallic are resampled", icon='ERROR')
                    col.prop(a, 'sampling')
    col.prop(s, 'padding')  # the scene's, shown where it is used
    if shared is not None:
        shared(col, 'padding')
    row = col.row(align=True)
    row.prop(s, 'soften_edges')
    cell = row.row(align=True)
    cell.enabled = s.soften_edges
    cell.prop(s, 'soften_width', text='Width')
    col.prop(s, 'ao_strength', slider=True)  # decision 106
    col.prop(s, 'edge_filter')  # decision 109


def _draw_channel_target(sub, context, s, a, material, g):
    """Decision 96: the Albedo or Emissive section, laid out as the AO's: Target; a Separate File its folder and
    file; in place only the texture's warnings (decision 115: the rest under Advanced)."""
    title, prop, _slot, label = CH_TARGETS[g]
    col = _target_block(sub, title)
    row = col.row(align=True)
    row.label(text='Target')
    row.prop(a, f'{g}_target', expand=True)
    if getattr(a, f'{g}_target') == 'SLOT':
        image = getattr(material, prop, None)
        if isinstance(image, bpy.types.Image):
            if image.depth and image.depth < 48 and not image.is_float:  # decision 74, as the ORM texture's
                col.label(text='8-bit file: written as 16-bit', icon='ERROR')
            if g == 'albedo' and a.albedo_alpha and image.channels < 4:  # decision 111
                col.label(text='The texture has no alpha channel: the alpha is not written', icon='ERROR')
    else:
        col.prop(s, f'{g}_output_folder')
        col.prop(a, f'{g}_file_name')


def _draw_channel_advanced(adv, context, s, a, material, g):
    """Decision 115: the Albedo or Emissive rows under Advanced: the Alpha switch (decision 111), the slot's texture
    or the new file's resolution, the padding."""
    title, prop, _slot, label = CH_TARGETS[g]
    col = _target_block(adv, title)
    if g == 'albedo':  # decision 111: whether the set's albedo has an alpha channel
        col.prop(a, 'albedo_alpha')
    if getattr(a, f'{g}_target') == 'SLOT':
        image = getattr(material, prop, None)
        if isinstance(image, bpy.types.Image):
            col.label(text=f'{label}: {image.name}', icon='IMAGE_DATA')
    else:
        _draw_size(col, a, f'{g}_resolution', os.path.join(apply_mod.output_folder(context.scene, g),
                                                           apply_mod.channel_name(material, g)))
    col.prop(s, f'{g}_padding')


@persistent
def _forget_highlight_objects(*_args):
    """Decision 77: undo, redo and a file load replace the objects; the highlight finds them again."""
    _highlight.update(objs=None, key=None, batch=None)


FLATTEN_AUTO = 0  # light-occlusion journal decision 73: the stored number of the removed Flatten LO Auto


def _drop_flatten_auto():
    """Decision 73: objects whose Flatten LO was Auto (removed) set to Off, in the file's stored values (no update
    callback). Returns their names."""
    off = next(n for k, _n, _d, n in FLATTEN_ITEMS if k == 'OFF')  # a dynamic enum: its numbers from the list
    moved = []
    for o in bpy.data.objects:
        if o.library is not None:
            continue
        try:
            grp = o.bl_system_properties_get().get('fss_ao_bake')
        except (AttributeError, TypeError):
            continue
        if grp is not None and grp.get('lo_flatten') == FLATTEN_AUTO:
            grp['lo_flatten'] = off
            moved.append(o.name)
    return moved


def migrate_normal_resolution():
    """Bake panel P-8b (hand-off 8): the Normal's Separate File has its own Resolution per texture set, starting at
    the AO file's: a material whose AO Resolution is stored and whose Normal Resolution is not gets the AO's value,
    as stored (no update callback). Returns the materials' names."""
    moved = []
    for mat in bpy.data.materials:
        if mat.library is not None:
            continue
        try:
            grp = mat.bl_system_properties_get().get('fss_ao_apply')
        except (AttributeError, TypeError):
            continue
        if grp is None or 'resolution' not in grp.keys() or 'normal_resolution' in grp.keys():
            continue
        grp['normal_resolution'] = grp['resolution']
        moved.append(mat.name)
    return moved


def migrate_layouts():
    """Bake panel decision 62, P-7a: a file saved before every layer had its own layout: General's master layout
    settings (and a mesh's own) copied into every layer's (AO, Curvature, LO and GI, the channels; the Normal kept its
    own since hand-off 6), LO's density its LO Density's share of the AO's; once per scene (layouts_split), and never
    over a layer value already set. Returns (scenes, meshes) changed."""
    keys = NORMAL_LAYOUT_KEYS
    n_sc = n_me = 0
    for scene in bpy.data.scenes:
        s = getattr(scene, 'fss_ao_bake', None)
        if s is None or scene.library is not None or s.layouts_split:
            continue
        own = any(s.is_property_set(f'{p}_{k}') for p in LAYER_LAYOUT_PREFIXES for k in keys)
        general = [k for k in keys if s.is_property_set(k)]
        if not own and (general or s.is_property_set('lo_density')):
            frac = int(s.lo_density)
            for p in LAYER_LAYOUT_PREFIXES:
                for k in keys:
                    v = getattr(s, k)
                    if p == 'lo' and k == 'master_layout' and v == 'OBJECT_UV':
                        v = 'AUTO'  # LO was laid out by Fold Unwrap for an Object UV master
                    elif p == 'lo' and k in ('density_px_cm', 'density_factor'):
                        v = v / frac
                    elif k not in general:
                        continue
                    setattr(s, f'{p}_{k}', v)
            n_sc += 1
        s.layouts_split = True
    for me in bpy.data.meshes:
        sh = getattr(me, 'fss_ao_shared', None)
        if sh is None or me.library is not None:
            continue
        if any(values.own(f'{p}_{k}', sh) is not None for p in LAYER_LAYOUT_PREFIXES for k in keys):
            continue
        general = [k for k in keys if values.own(k, sh) is not None]
        lo_own = values.own('lo_density', sh) is not None
        if not general and not lo_own:
            continue
        for p in LAYER_LAYOUT_PREFIXES:
            for k in general:
                if p != 'lo' or k not in ('density_px_cm', 'density_factor'):
                    values.copy_raw(sh, k, f'{p}_{k}')
        if lo_own or any(k in general for k in ('density_px_cm', 'density_factor')):
            scene = bpy.context.scene
            frac = int(values.resolve(scene, 'lo_density', mesh=me))
            for k in ('density_px_cm', 'density_factor'):
                setattr(sh, f'v_lo_{k}_mode', 'MANUAL')
                setattr(sh, f'v_lo_{k}', float(values.resolve(scene, k, mesh=me)) / frac)
        if values.own('master_layout', sh) == 'OBJECT_UV':
            sh.v_lo_master_layout = 'AUTO'
        n_me += 1
    return n_sc, n_me


# decision 80: the defaults before 0.204.0 of the settings that shape a master
OLD_DEFAULTS = dict(
    auto_distance=False, falloff=False, falloff_curve='LINEAR', shared_combine='AVERAGE', sample_quality='SPLIT',
    vc_attribute='SECOND', lo_loss_scale=100.0, lo_passthrough=False, lo_bounces=8, curv_width=0.0005,
    tex_albedo=0, tex_rough=0, tex_metal=0, tex_emis=0,
    **{f'{p}_density_px_cm': 81.92 for p in ('ao', 'curv', 'albedo', 'rough', 'metal', 'emis', 'normal')})


def pin_old_defaults(scene):
    """The defaults before 0.204.0 stored in the scene for every setting it does not store. Returns their names."""
    s = scene.fss_ao_bake
    got = [k for k in OLD_DEFAULTS if not s.is_property_set(k)]
    for k in got:
        setattr(s, k, OLD_DEFAULTS[k])
    return got


def keep_old_defaults():
    """Decision 80: a file opened for the first time since the defaults changed that already has masters keeps the
    values they were baked with; a file without masters gets the new ones. Once per scene (defaults_rev; a Refresh
    marks a new file's). Returns the settings stored."""
    got = []
    has = None
    for scene in bpy.data.scenes:
        s = getattr(scene, 'fss_ao_bake', None)
        if s is None or scene.library is not None or s.defaults_rev:
            continue
        if has is None:
            folder = store.bake_folder() if bpy.data.filepath else None
            has = bool(folder and store.read_index(folder).get('masters'))
        if has:
            got += pin_old_defaults(scene)
        s.defaults_rev = 1
    return got


@persistent
def _on_load_post(*_args):
    store._state.update(items={}, by_object={}, excluded={}, sets={}, refreshed=None, folder=None)
    try:
        n_sc, n_me = migrate_layouts()  # bake panel decision 62
        if n_sc or n_me:
            print(f'FSS Bake: the master layout settings copied into every layer ({n_sc} scene(s), {n_me} mesh(es))')
    except (AttributeError, KeyError, RuntimeError, TypeError, ValueError) as exc:
        print(f'FSS Bake: the master layout settings could not be copied into the layers ({exc})')
    try:
        kept = keep_old_defaults()  # after migrate_layouts: what it copied stays
        if kept:
            print(f"FSS Bake: this file has masters: the old defaults kept for {', '.join(kept)}")
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
        print(f'FSS Bake: the old defaults could not be kept ({exc})')
    try:
        moved = migrate_normal_resolution()  # bake panel P-8b
        if moved:
            print(f"FSS Bake: the Normal's Resolution set to the AO's in {len(moved)} texture set(s)")
    except (AttributeError, KeyError, RuntimeError, TypeError) as exc:
        print(f"FSS Bake: the Normal's Resolution could not be set to the AO's ({exc})")
    try:
        moved = _drop_flatten_auto()
        if moved:
            print(f'FSS Bake: Flatten LO Auto (removed) set to Off on {len(moved)} object(s)')
    except (AttributeError, KeyError, RuntimeError, StopIteration) as exc:
        print(f'FSS Bake: Flatten LO Auto could not be moved to Off ({exc})')
    try:
        gone = drop_empty_scene_animation()
        if gone:
            print(f"FSS Bake: the empty animation data of {', '.join(gone)} removed (it slowed the panels down)")
    except (AttributeError, RuntimeError) as exc:
        print(f'FSS Bake: the empty animation data could not be removed ({exc})')
    try:
        wm = bpy.context.window_manager
        st = wm.fss_ao_bake_state
        st.refreshed = False
        st.applying = False  # a file load ends a running Apply's modal operator
        _run_next['objects'] = None  # decision 75: a queued apply belongs to the file it was run in
        if _apply_run['gen'] is not None:
            _apply_run['gen'].close()
            _apply_run.update(gen=None, cancel=False)
        st.sets.clear()
        st.report = st.apply_report = ''
        read_index_on_open()
    except AttributeError:
        pass
    subscribe_mode()  # decision 64, Session 56: a file load clears the message bus subscriptions


CLASSES = (FSS_AOBakeSettings, FSS_AOMeshSettings, FSS_AOOccluderRef, FSS_AOObjectSettings, FSS_AOApplySettings,
           FSS_AOSetRow,
           FSS_AOBakeState, FSS_OT_AOBakeRefresh, FSS_OT_AOBakeStart, FSS_OT_AOBakeCancel, FSS_OT_AOBlendUndo,
           FSS_OT_AOBakeSelect,
           FSS_OT_AOCustomOccluders, FSS_OT_AODetect, FSS_OT_AOTreeSet, FSS_OT_AOTreeFold, FSS_OT_AOTreeSelect, FSS_OT_AOTreeHighlight,
           FSS_OT_AOTreeSelectAll, FSS_OT_AOTreeHighlightAll, FSS_OT_AOTreeToggle, FSS_OT_AOApply, FSS_OT_AOApplyOutdated, FSS_OT_AOApplyCancel, FSS_UL_AOSets, FSS_UL_AOOccluders, FSS_UL_LightOccluders, FSS_UL_AODetected,
           FSS_OT_AORun, FSS_OT_AOFetchVertexColor, FSS_OT_AOObjectStep, FSS_PT_AOBake)


def register():
    for cls in CLASSES + values.CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.fss_ao_bake = bpy.props.PointerProperty(type=FSS_AOBakeSettings)
    bpy.types.Object.fss_ao_bake = bpy.props.PointerProperty(type=FSS_AOObjectSettings)
    bpy.types.Mesh.fss_ao_shared = bpy.props.PointerProperty(type=FSS_AOMeshSettings)
    bpy.types.Material.fss_ao_apply = bpy.props.PointerProperty(type=FSS_AOApplySettings)
    bpy.types.WindowManager.fss_ao_bake_state = bpy.props.PointerProperty(type=FSS_AOBakeState)
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    subscribe_mode()  # decision 64, Session 56: the paint ticks cleared at every entry into Edit Mode
    for handlers in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post, bpy.app.handlers.load_post):
        if _forget_highlight_objects not in handlers:
            handlers.append(_forget_highlight_objects)
    global _highlight_handle
    if not bpy.app.background and _highlight_handle is None:
        _highlight_handle = bpy.types.SpaceView3D.draw_handler_add(_highlight_draw, (), 'WINDOW', 'POST_VIEW')
    bpy.types.UI_MT_button_context_menu.append(_detected_menu)


def unregister():
    global _highlight_handle
    if _highlight_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_highlight_handle, 'WINDOW')
        _highlight_handle = None
    _highlight.update(names=frozenset(), key=None, batch=None, objs=None)
    bpy.types.UI_MT_button_context_menu.remove(_detected_menu)
    bpy.msgbus.clear_by_owner(_mode_owner)
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    for handlers in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post, bpy.app.handlers.load_post):
        if _forget_highlight_objects in handlers:
            handlers.remove(_forget_highlight_objects)
    if bpy.app.timers.is_registered(_poll_timer):
        bpy.app.timers.unregister(_poll_timer)
    del bpy.types.WindowManager.fss_ao_bake_state
    del bpy.types.Object.fss_ao_bake
    del bpy.types.Mesh.fss_ao_shared
    del bpy.types.Material.fss_ao_apply
    del bpy.types.Scene.fss_ao_bake
    for cls in reversed(CLASSES + values.CLASSES):
        bpy.utils.unregister_class(cls)
