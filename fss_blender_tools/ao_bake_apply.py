"""AO Bake, Apply (auto-bake journal, decisions 14, 19, 20, 22 to 28; P44, P45, P47): the masters copied into a texture.

Per texture set (a material, as UV Auto Packing groups them), for all texture sets, or for the selected objects:
- target: the red channel of the texture in the material's ORM slot, at its own size (green, blue and alpha byte for
  byte; an 8-bit file is reported and written as 16-bit with its values kept; a copy of the file is kept in the bake
  folder before the first write), or a separate file in the output folder: greyscale (the AO in R, G and B) or the ORM
  layout (the AO in red; green and blue white, or taken from the ORM slot's texture, resampled inside each island with
  a warning when the sizes differ);
- always 16-bit; the AO comes from the master, through the copy of the prototype (ao_bake_core.copy_master), with the
  padding of the scene setting;
- per object (P47): only the selected objects' faces and their padding are written, padding only into pixels of no
  other face of the texture set; every other pixel stays as it was. A separate file that does not exist yet is
  created white, green and blue as above;
- faces without an up-to-date master (missing, or the mesh changed) are written white and listed; faces whose master
  is under 4 x their density at the target's size are counted;
- paged (decision 33): a master is read through scratch files in the bake folder (deleted afterwards), the copy runs a
  band of target rows at a time, and the file is written row by row, so Apply needs no memory in proportion to a
  master.
Apply writes files only: no datablock is added to the .blend and no material is changed.

Material channels (decision 82): the albedo into the texture of the material's base colour slot, roughness and metal
into the green and blue of its ORM texture (AO stays in red), the emissive into the texture of its emissive slot, each
with its other channels and alpha byte for byte (Target ORM Texture: in place, a copy kept in the bake folder before
the first write, an 8-bit file written 16-bit with its values kept); with Target Separate File, <material>.albedo.png
and <material>.emissive.png in the output folder, and (decision 86) <material>.roughness.png and <material>.metal.png,
single-channel 16-bit grey files (black where nothing was written yet). The copy, padding, per-object rule and bands
are the AO's (no Soften); a channel whose mesh changed since its bake is applied anyway and reported (decision 85);
faces without a master of the channel keep their pixels in it, listed as the AO's missing faces are.
Decision 96: albedo and emissive follow their own Target (in place in the base colour or emissive slot's texture, or a
separate file), with their own output folder (empty: the AO's), file name, resolution and padding; roughness and metal
follow the AO's Target, folder, resolution and padding.

Preview (light-occlusion journal decision 15; ao_bake_preview): the same copy (apply_set_steps with a PreviewTarget)
into rows kept in memory, as a new separate file of the preview's size would hold them; no file is opened.

Occlusion (light-occlusion journal decisions 38 and 39, Session 34): with the scene's Apply Occlusion one of the
Preview's two LO and AO combinations, Apply AO writes that combination where it writes the AO: the LO copied at the
target's size into a PreviewTarget, the AO as always, combined per texel in C++ (ao_bake_copy.occlusion) with the
Preview's M Level, Contrast, Pivot and B. Texels without an LO value keep the AO; the report names the formula, the
values and the objects whose LO was missing, stale or flattened. GI is not written.

Fetch (decisions 93, 94; fetch_vertex_color): the other way, a master read at every face corner of the selected
objects into the colour attribute the vertex colour sources read; the masters are only read.
"""

import hashlib
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait

import bpy
import numpy as np

from . import ao_bake_core as core
from . import ao_bake_store as store

P_ORM = 'msfs_occlusion_metallic_roughness_texture'
P_BASE = 'msfs_base_color_texture'
P_EMIS = 'msfs_emissive_texture'
RESOLUTIONS = [str(1 << n) for n in range(8, 14)]
UNDER_TOLERANCE = 1e-3  # faces under 4 x: float32 UVs make equal densities differ by about 1e-7


def orm_image(material):
    image = getattr(material, P_ORM, None)
    return image if isinstance(image, bpy.types.Image) else None


def image_path(image):
    return os.path.normpath(bpy.path.abspath(image.filepath, library=image.library)) if image.filepath else ''


def texture_info(image):
    """core.png_info of the texture Blender shows (bake panel decision 63): the packed one's, else its file's; None
    for another format or no texture."""
    pf = store.packed_data(image)
    if pf is not None:
        return core.png_info_of(bytes(pf.data[:33]))
    path = image_path(image) if isinstance(image, bpy.types.Image) else ''
    return core.png_info(path) if path and os.path.isfile(path) else None


# Bake panel decision 63: a slot's texture packed in the .blend is written in place too. It is worked on as a file of
# the bake folder's PACKED (slot_file), so the readers, the backup and the C++ writer are the ones of a file, and put
# back into the .blend once it is whole (put_back).
PACKED = 'packed'
_packed_written = []  # the packed textures written since packed_changed


def slot_missing(image):
    """Whether a slot's image has no texture to write: not packed, and no file at its path."""
    return store.packed_data(image) is None and not os.path.isfile(image_path(image) or '')


def packed_problem(image):
    """Why a packed texture cannot be written ('' when it can, or when it is not packed)."""
    if store.packed_data(image) is None:
        return ''
    if image.library is not None:
        return f'{image.name} is packed in a linked .blend ({os.path.basename(image.library.filepath)})'
    if image.is_dirty:
        return f'{image.name} has unsaved painting: Image > Pack in the Image Editor first'
    return ''


def slot_file(image, folder, write=True):
    """(the file to read and write, the packed image's name or None) of a slot's texture; ('', None) without one. A
    packed one's is its packed file, as it is, in the bake folder. write: it is written back (put_back)."""
    pf = store.packed_data(image)
    if pf is None:
        path = image_path(image) if isinstance(image, bpy.types.Image) else ''
        return (path, None) if path and os.path.isfile(path) else ('', None)
    why = packed_problem(image) if write else ''
    if why:
        raise ValueError(why)
    name = os.path.basename(image_path(image)) or ''.join(c if c.isalnum() or c in '-_.' else '_' for c in image.name)
    key = hashlib.sha1(image.name_full.encode('utf-8')).hexdigest()[:12]  # two images with the same file name
    path = os.path.join(folder, PACKED, key, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(pf.data)
    return path, image.name


def put_back(target, report):
    """The written file of a packed texture back into the .blend (nothing for another target). The .blend holds it
    once saved: said in the report, and Blender told of the change (packed_changed)."""
    name = getattr(target, 'packed', None)
    if not name:
        return
    image = bpy.data.images.get((name, None))
    if store.packed_data(image) is None:
        raise ValueError(f'{name}: not packed in the .blend any more, not written')
    with open(target.path, 'rb') as f:
        data = f.read()
    image.pack(data=data, data_len=len(data))
    image.buffers_free()  # read again from the new packed file (reload() would read a file at its path)
    image.update_tag()
    report['packed'] = name
    _packed_written.append(name)
    report['warnings'].append('packed in the .blend: save the .blend to keep it')


def show_written(path):
    """The images that show the file at path read again (not a packed one, which has its own copy, nor one with
    unsaved painting)."""
    for image in bpy.data.images:
        if image.source == 'FILE' and image.packed_file is None and not image.is_dirty and (
                image_path(image) == os.path.normpath(path)):
            image.reload()


def clear_packed(folder):
    if folder:
        shutil.rmtree(os.path.join(folder, PACKED), ignore_errors=True)


def packed_changed():
    """After an Apply that wrote packed textures (one cancelled or paused after some too): an undo step, so Blender
    knows the .blend changed (it asks to save when closed) and Undo takes the textures back. Nothing in a background
    Blender (no undo there)."""
    if not _packed_written:
        return
    _packed_written.clear()
    if bpy.app.background:
        return
    try:
        with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
            bpy.ops.ed.undo_push(message='From Master into Packed Textures')
    except (RuntimeError, IndexError) as exc:
        print(f'AO Apply: no undo step for the packed textures ({exc}): save the .blend to keep them')


OWN_FOLDERS = ('curv', 'albedo', 'emis')  # decisions 54, 96: the files with an Output Folder of their own


def output_folder(scene, kind='ao'):
    """Where Apply writes separate files: the AO's Output Folder (also roughness and metal's); the curvature's, the
    albedo's and the emissive's own (empty: the AO's)."""
    folder = scene.fss_ao_bake.get(f'{kind}_output_folder', '') if kind in OWN_FOLDERS else ''
    folder = folder or scene.fss_ao_bake.output_folder
    if not folder:
        stem = os.path.splitext(os.path.basename(bpy.data.filepath))[0] if bpy.data.filepath else 'untitled'
        folder = f'//{stem}_ao/'
    return os.path.normpath(bpy.path.abspath(folder))


def orm_size(material):
    """(W, H) of the texture in the material's ORM slot (its file's header, else the image), or None."""
    orm = orm_image(material)
    if orm is None:
        return None
    path = image_path(orm)
    info = (core.png_info(path) if store.packed_data(orm) is None and path and os.path.isfile(path)
            else None)  # a packed one: the image's size (read while the panel draws)
    if info is not None:
        return int(info[0]), int(info[1])
    w, h = orm.size[:]
    return (int(w), int(h)) if w and h else None


def existing_size(path):
    """(W, H) of the PNG at path, or None when there is no such file."""
    info = core.png_info(path) if os.path.isfile(path) else None
    return (int(info[0]), int(info[1])) if info is not None else None


def safe_name(material):
    return ''.join(c if (c.isalnum() or c in '-_.') else '_' for c in material.name)


def default_file_name(material):
    """Decision 111: <material>_COMP_RGB16.png (before it, <material>_ao.png)."""
    return safe_name(material) + '_COMP_RGB16.png'


def file_name(material, settings):
    name = settings.file_name.strip() if settings.file_name else ''
    if not name:
        name = default_file_name(material)
    if not name.lower().endswith('.png'):
        name += '.png'
    return name


def read_texture(path, threads=None):
    """(values (H, W, C) uint16 in the file's depth, bits, colour type): core.read_png (the C++ reader, every filter,
    on `threads`). PNGs it does not decode (a palette, interlace) are read through a temporary Blender image, removed
    again."""
    try:
        vals, bits, ct = core.read_png(path, threads=threads)
        if vals.ndim == 2:
            vals = vals[:, :, None]
        return vals, bits, ct
    except core.PngNotDecoded:
        info = core.png_info(path)
        if info is None:
            raise
        w, h, bits, ct, _il = info
        ch = {0: 1, 2: 3, 3: 3, 4: 2, 6: 4}[ct]
        image = bpy.data.images.load(path, check_existing=False)
        try:
            image.colorspace_settings.name = 'Non-Color'
            px = np.empty(w * h * 4, np.float32)
            image.pixels.foreach_get(px)
        finally:
            bpy.data.images.remove(image)
        px = px.reshape(h, w, 4)
        top = 65535.0 if bits == 16 else 255.0
        idx = {1: [0], 2: [0, 3], 3: [0, 1, 2], 4: [0, 1, 2, 3]}[ch]
        return np.rint(px[:, :, idx] * top).astype(np.uint16), bits, (2 if ct == 3 else ct)


class Target:
    """Where Apply writes for one texture set: the file, its size, its pixels before (uint16, 16-bit scale; None for a new`n    file, white)."""

    def __init__(self, scene, material, settings, per_object, folder):
        self.material = material
        self.warnings = []
        self.backup = None
        self.kind = settings.target
        orm = orm_image(material)
        self.packed = None  # decision 63: the packed texture this target is written back into
        self.orm_path = image_path(orm) if orm is not None else ''
        self.orm = None  # (values 16-bit scale (H, W, C), bits), read only when its pixels are needed
        self.orm_size = None  # (H, W)
        if orm is not None and not slot_missing(orm):
            info = texture_info(orm)
            self.orm_size = (info[1], info[0]) if info else (orm.size[1], orm.size[0])
            needs = self.kind == 'ORM' or (settings.layout == 'ORM' and settings.green_blue == 'COPY')
            if needs:
                self.orm_path, name = slot_file(orm, folder, write=self.kind == 'ORM')
                self.packed = name if self.kind == 'ORM' else None
                vals, bits, _ct = read_texture(self.orm_path, threads=int(scene.fss_ao_bake.threads))
                self.orm = (vals * np.uint16(257 if bits == 8 else 1), bits)
        if self.kind == 'ORM':
            if self.orm is None:
                raise ValueError(f'{material.name}: no texture in the ORM slot')
            vals, bits = self.orm
            if vals.shape[2] < 3:
                raise ValueError(f'{material.name}: the ORM texture has {vals.shape[2]} channel(s), not RGB')
            self.path = self.orm_path
            self.H, self.W = vals.shape[:2]
            self.base = vals
            if bits == 8:
                self.warnings.append('the ORM file is 8-bit: written as 16-bit')
            backup_dir = os.path.join(folder, 'orm_backup')
            self.backup = os.path.join(backup_dir, os.path.basename(self.path))
            if not os.path.isfile(self.backup):
                os.makedirs(backup_dir, exist_ok=True)
                shutil.copy2(self.path, self.backup)
            self.layout = 'ORM'
            return
        self.layout = settings.layout
        self.path = os.path.join(output_folder(scene, getattr(settings, 'kind', 'ao')), file_name(material, settings))
        size = getattr(settings, 'size', None)  # (W, H): a measurement script's crop of a layout, never the panel
        info = core.png_info(self.path) if os.path.isfile(self.path) else None
        if size:
            self.W, self.H = int(size[0]), int(size[1])
        elif info is not None:  # the file is there: written at its own size (the panel shows it, no choice)
            self.W, self.H = int(info[0]), int(info[1])
        elif settings.resolution == 'ORM':
            if self.orm_size is not None:
                self.H, self.W = self.orm_size
            else:
                self.H = self.W = store.texture_size(material)
        else:
            self.H = self.W = int(settings.resolution)
        self.gb = settings.green_blue if self.layout == 'ORM' else 'AO'
        self.gb_values = (float(getattr(settings, 'orm_roughness', 1.0)),  # decision 98: Custom
                          float(getattr(settings, 'orm_metal', 0.0)))
        self.sampling = settings.sampling
        self.fills = ao_fills(scene, settings) if self.layout == 'ORM' else (False, False)  # decision 113
        if all(self.fills):  # both filled by their Apply: no choice made
            self.gb = 'WHITE'
        if self.gb == 'COPY' and self.orm is None:
            self.warnings.append('green and blue: no ORM texture to copy from, written white')
            self.gb = 'WHITE'
        if per_object and os.path.isfile(self.path):
            vals, bits, _ct = read_texture(self.path, threads=int(scene.fss_ao_bake.threads))
            if vals.shape[:2] != (self.H, self.W):
                raise ValueError(f'{self.path}: {vals.shape[1]} x {vals.shape[0]} px, the setting says '
                                 f'{self.W} x {self.H}')
            vals = vals * np.uint16(257 if bits == 8 else 1)
            if vals.shape[2] == 1:
                vals = np.repeat(vals, 3, axis=2)
            self.base = vals[:, :, :3] if vals.shape[2] != 4 else vals[:, :, :3]
            self.fresh = False
        else:
            self.base = None  # white, made a band at a time
            self.fresh = True

    def green_blue(self, labels):
        """Green and blue of a new ORM-layout file: white (None), the two Custom values (an array of 2, decision 98),
        or the ORM texture's (resampled inside islands); decision 113: a channel the roughness or metal Apply fills
        white (its pixels without a master stay white)."""
        gb = self._green_blue(labels)
        if gb is None or not any(self.fills):
            return gb
        gb = gb.copy()
        for c, filled in enumerate(self.fills):
            if filled:
                gb[..., c] = 65535
        return gb

    def _green_blue(self, labels):
        if self.layout == 'ORM' and self.gb == 'CUSTOM':
            return np.rint(np.clip(np.array(self.gb_values), 0, 1) * 65535.0).astype(np.uint16)
        if self.layout != 'ORM' or self.gb != 'COPY':
            return None
        src = self.orm[0][:, :, 1:3]
        if src.shape[:2] == (self.H, self.W):
            return src.copy()
        self.warnings.append(f'green and blue resampled from {src.shape[1]} x {src.shape[0]} to {self.W} x {self.H} '
                             f'px ({self.sampling.lower()}): the artist\'s roughness and metallic change')
        src_lab, dst_lab = labels()
        out = core.resample(src.astype(np.float64) / 65535.0, src_lab, dst_lab, self.sampling)
        return np.rint(np.clip(out, 0, 1) * 65535.0).astype(np.uint16)


CH_SLOTS = {'albedo': (P_BASE, 'base colour'), 'emis': (P_EMIS, 'emissive'), 'rough': (P_ORM, 'ORM'),
            'metal': (P_ORM, 'ORM')}
CH_COLUMNS = {'albedo': (0, 1, 2), 'emis': (0, 1, 2), 'rough': (1,), 'metal': (2,), 'lo': (0,), 'gi': (0, 1, 2)}
# a new separate file where nothing is written (bake-panel redesign hand-off 3b: LO and GI white, as the Preview's)
CH_NEW = {'albedo': 65535, 'emis': 0, 'rough': 0, 'metal': 0, 'lo': 65535, 'gi': 65535}
CH_FILES = {'albedo': '_ALBD_RGB16.png', 'emis': '.emissive.png', 'rough': '.roughness.png', 'metal': '.metal.png',
            'lo': '.lo.png', 'gi': '.gi.png'}  # hand-off 3b: LO grey, GI RGB, in the AO's Output Folder
LO_FILE_KINDS = ('lo', 'gi')  # hand-off 3b (decisions 14, 15, 24): only a file of the texture set
ALBEDO_RGBA_FILE = '_ALBD_RGBA16.png'  # decision 111: the albedo's file with Alpha on


def albedo_alpha(material, settings=None):
    """Decision 111: whether the texture set's albedo has an alpha channel (its Albedo's Alpha switch)."""
    a = settings if settings is not None else getattr(material, 'fss_ao_apply', None)
    return bool(getattr(a, 'albedo_alpha', False))
CH_GREY = ('rough', 'metal')  # decision 86: their separate files are single-channel


CH_OWN = ('albedo', 'emis')  # decision 96: a Target, folder, file, resolution and padding of their own


def channel_file_name(material, kind):
    """Decisions 82, 86: <material>.emissive.png, .roughness.png or .metal.png (the name made safe as the AO's); decision
    111: the albedo <material>_ALBD_RGB16.png, or _ALBD_RGBA16.png with Alpha on."""
    if kind == 'albedo' and albedo_alpha(material):
        return safe_name(material) + ALBEDO_RGBA_FILE
    return safe_name(material) + CH_FILES[kind]


def channel_name(material, kind, settings=None):
    """Decision 96: the separate file's name of a channel: the albedo's and emissive's File (settings: the set's
    fss_ao_apply unless given), else the default; roughness and metal always the default."""
    a = settings if settings is not None else getattr(material, 'fss_ao_apply', None)
    name = (getattr(a, f'{kind}_file_name', '') or '').strip() if kind in CH_OWN and a is not None else ''
    name = name or channel_file_name(material, kind)
    return name if name.lower().endswith('.png') else name + '.png'


def channel_in_place(settings, kind):
    """Decision 96: whether a channel is written in place: albedo and emissive by their own Target (SLOT), roughness
    and metal by the AO's (ORM). Settings without the channel's own Target (a script's) follow the AO's."""
    if kind in LO_FILE_KINDS:  # hand-off 3b: LO and GI have no texture slot
        return False
    own = getattr(settings, f'{kind}_target', None) if kind in CH_OWN else None
    return own == 'SLOT' if own is not None else settings.target == 'ORM'


def channel_into_ao(settings, kind):
    """Decision 113: roughness and metal into the green and blue of the AO's Separate File when its Channels are Red
    (ORM), instead of a grey file of their own."""
    return (kind in ('rough', 'metal') and getattr(settings, 'target', None) == 'FILE'
            and getattr(settings, 'layout', None) == 'ORM')


def ao_fills(scene, settings):
    """Decision 113: (green, blue) of the AO's Separate File that the roughness and metal Apply fill (ticked under
    Run): the Green and Blue choice gives only the others."""
    s = scene.fss_ao_bake
    return tuple(bool(getattr(s, f'apply_{g}', False)) and channel_into_ao(settings, g) for g in ('rough', 'metal'))


def channel_padding(scene, kind):
    """Decision 96: the albedo's and emissive's own Padding, else the AO's."""
    s = scene.fss_ao_bake
    return int(getattr(s, f'{kind}_padding') if kind in CH_OWN else s.padding)


class ChannelTarget:
    """Where Apply writes a material channel of one texture set (decision 82): the file, its size, its pixels before
    (uint16, 16-bit scale) and the columns the channel's components go into. In place (channel_in_place): the slot's
    texture; Separate File: the channel's file in the output folder (roughness and metal: a grey file of their own,
    decision 86; albedo and emissive: their own folder, name and resolution, decision 96)."""

    def __init__(self, scene, material, settings, folder, kind):
        self.material, self.channel = material, kind
        self.warnings, self.backup = [], None
        self.packed = None  # decision 63: the packed texture this target is written back into
        self.cols = CH_COLUMNS[kind]
        # decision 111: the albedo's alpha into the fourth column, with the set's Alpha on
        self.alpha = kind == 'albedo' and albedo_alpha(material, settings)
        in_place = channel_in_place(settings, kind)
        into_ao = not in_place and channel_into_ao(settings, kind)  # decision 113
        self.kind = ('SLOT' if kind in CH_OWN else 'ORM') if in_place else 'COMP' if into_ao else 'FILE'
        self.layout = kind
        threads = int(scene.fss_ao_bake.threads)
        prop, slot = CH_SLOTS.get(kind, (None, kind.upper()))
        if into_ao:  # decision 113: the AO's Separate File (Red (ORM)), its green or blue; new: white
            path = os.path.join(output_folder(scene), file_name(material, settings))
            if os.path.isfile(path):
                vals, bits, _ct = read_texture(path, threads=threads)
                vals = vals * np.uint16(257 if bits == 8 else 1)
                if vals.shape[2] < 3:
                    vals = np.repeat(vals[:, :, :1], 3, axis=2)
                self.base = vals
            else:
                if settings.resolution == 'ORM':
                    size = orm_size(material)
                    W, H = size if size is not None else (store.texture_size(material),) * 2
                else:
                    W = H = int(settings.resolution)
                self.base = np.full((int(H), int(W), 3), 65535, np.uint16)
        elif in_place:
            image = getattr(material, prop, None)
            path, self.packed = slot_file(image, folder)
            if not path:
                raise ValueError(f'{material.name}: no texture in the {slot} slot')
            vals, bits, _ct = read_texture(path, threads=threads)
            if vals.shape[2] < 3:
                raise ValueError(f'{material.name}: the {slot} texture has {vals.shape[2]} channel(s), not RGB')
            if bits == 8:
                self.warnings.append(f'the {slot} file is 8-bit: written as 16-bit')
            if self.alpha and vals.shape[2] < 4:  # the artist's texture keeps its format
                self.warnings.append(f'the {slot} texture has no alpha channel: the alpha is not written')
                self.alpha = False
            self.base = vals * np.uint16(257 if bits == 8 else 1)
            backup_dir = os.path.join(folder, 'orm_backup' if prop == P_ORM else f'{kind}_backup')
            self.backup = os.path.join(backup_dir, os.path.basename(path))
            if not os.path.isfile(self.backup):
                os.makedirs(backup_dir, exist_ok=True)
                shutil.copy2(path, self.backup)
        else:
            grey = kind in CH_GREY or kind == 'lo'  # decision 86: one channel, PNG colour type 0 (hand-off 3b: LO)
            if grey:
                self.cols = (0,)
            nch = 1 if grey else 4 if self.alpha else 3
            own = kind in CH_OWN
            path = os.path.join(output_folder(scene, kind if own else 'ao'),
                                channel_name(material, kind, settings if own else None))
            if os.path.isfile(path):
                vals, bits, _ct = read_texture(path, threads=threads)
                vals = vals * np.uint16(257 if bits == 8 else 1)
                if vals.shape[2] < 3 and not grey:
                    vals = np.repeat(vals[:, :, :1], 3, axis=2)
                if nch == 4 and vals.shape[2] == 3:  # decision 111: an RGB file given an opaque alpha
                    vals = np.concatenate([vals, np.full(vals.shape[:2] + (1,), 65535, np.uint16)], axis=2)
                self.base = vals[:, :, :nch].copy() if vals.shape[2] != nch else vals
            else:
                res = (getattr(settings, f'{kind}_resolution', None) if own else None) or settings.resolution
                if res == 'ORM':
                    size = orm_size(material)
                    W, H = size if size is not None else (store.texture_size(material),) * 2
                else:
                    W = H = int(res)
                self.base = np.full((int(H), int(W), nch), CH_NEW[kind], np.uint16)
        if self.alpha:  # decision 111: a new file's alpha opaque where nothing is written
            self.cols = CH_COLUMNS[kind] + (3,)
        self.path = path
        self.H, self.W = self.base.shape[:2]

    def rows(self, Qs, written, masks=None):
        """The target's rows with the components Qs where written, every other pixel and channel as it was: (top,
        rows) from the top, 256 rows at a time, top first (as the PNG holds them). Shared with the Preview
        (PreviewTarget)."""
        H = self.base.shape[0]
        for top in range(0, H, 256):  # rows from the top
            r0, r1 = H - min(H, top + 256), H - top
            vals = self.base[r0:r1].copy()
            wr = written[r0:r1]
            for i, (q, col) in enumerate(zip(Qs, self.cols)):  # decision 111: a component's own mask
                m_ = masks[i][r0:r1] if masks is not None and masks[i] is not None else wr
                vals[:, :, col] = np.where(m_, q[r0:r1], vals[:, :, col])
            yield top, vals[::-1]

    def write_steps(self, Qs, written, threads, masks=None):
        """The file with the components Qs where written, every other pixel and channel as it was; a generator of
        'write' steps. Returns the PNG writer's `by`."""
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        H, W, C = self.base.shape
        tmp = self.path + '.tmp'
        writer = core.png_writer(tmp, W, H, 16, C, threads=threads)
        try:
            for top, vals in self.rows(Qs, written, masks):
                yield 'write', top, H, os.path.basename(self.path)
                writer.write(vals)
            writer.close()
        except BaseException:
            writer.abort()
            raise
        core.replace_file(tmp, self.path)  # light-occlusion journal decision 50: forced to disk, then swapped in
        return writer.by


class PreviewTarget:
    """The Preview's target (light-occlusion journal decision 15, ao_bake_preview): the rows Apply would write into a
    new separate file of this size, kept in memory (`rows`, uint16 (H, W, C), the top first) instead of a file; no
    file is opened. The AO and the curvature as a greyscale file (R = G = B, white or flat where nothing is written);
    a channel as its new separate file (albedo and emissive RGB, without the albedo's alpha; roughness and metal one
    grey channel). `missing`: the pixels of faces without a master of the layer, `written`: the pixels given a value
    (both set by apply_set_steps). height: the rows when they differ from size (Apply's Occlusion: the LO at an AO
    target's size). base (light-occlusion journal decision 55): the rows to copy into (uint16 (H, W, C), the bottom
    row first, C as `blank` gives), a stored preview's; None: a new file's. `owner`: per pixel 1 + the index in the
    set's items of the master that wrote it or marked it missing, 0 for none (set by apply_set_steps)."""

    in_memory = True

    def __init__(self, material, kind, size, height=None, base=None):
        self.material, self.channel = material, kind
        self.W = int(size)
        self.H = int(size if height is None else height)
        self.kind = 'PREVIEW'
        self.path = f'preview of {material.name}'  # for the report: never a file
        self.warnings, self.backup = [], None
        self.fresh, self.alpha = True, False
        self.rows, self.missing, self.written = None, None, None
        self.white = None  # light-occlusion journal decision 49: Flatten LO White's texels and their padding
        self.owner = None  # decision 55
        if kind == 'normal':  # bake panel hand-off 6: the object-space normal as colour, flat where none
            self.layout = kind
            self.cols = (0, 1, 2)
            self.base = np.empty((self.H, self.W, 3), np.uint16)
            self.base[:] = (32768, 32768, 65535)
        elif kind in core.CHANNEL_KINDS:
            grey = kind in CH_GREY
            self.layout = kind
            self.cols = (0,) if grey else CH_COLUMNS[kind]
            self.base = np.full((self.H, self.W, 1 if grey else 3), CH_NEW[kind], np.uint16)
        elif kind in core.LO_KINDS:  # light-occlusion journal decision 16: LO grey, the GI tint in colour; white
            grey = kind == 'lo'
            self.layout = kind
            self.cols = (0,) if grey else (0, 1, 2)
            self.base = np.full((self.H, self.W, 1 if grey else 3), 65535, np.uint16)
        else:
            self.layout = 'GREY'
            self.base = None  # white (the curvature flat), made a band at a time, as a new greyscale file
        if base is not None:  # decision 55: a stored preview's rows
            if base.shape[:2] != (self.H, self.W) or base.shape[2] != self.blank().shape[2]:
                raise ValueError(f'a stored preview of {base.shape} for a target of {self.blank().shape}')
            self.base = base

    def blank(self):
        """The rows of a new file (uint16 (H, W, C), the bottom row first): the AO white and the curvature flat in
        R, G and B; a channel, LO and GI as the base of a new file."""
        if self.layout == 'GREY':
            return np.full((self.H, self.W, 3), core.CURV_FLAT if self.channel == 'curv' else 65535, np.uint16)
        if self.layout == 'normal':
            b = np.empty((self.H, self.W, 3), np.uint16)
            b[:] = (32768, 32768, 65535)
            return b
        return np.full_like(self.base, 65535 if self.channel in core.LO_KINDS else CH_NEW[self.channel])

    def keep(self, vals, top):
        """Rows (from the top) into `rows`."""
        if self.rows is None:
            self.rows = np.empty((self.H, self.W, vals.shape[2]), np.uint16)
        self.rows[top:top + len(vals)] = vals

    def write_steps(self, Qs, written, threads, masks=None):
        """ChannelTarget.write_steps into `rows`."""
        for top, vals in ChannelTarget.rows(self, Qs, written, masks):
            yield 'write', top, self.H, self.path
            self.keep(vals, top)
        return 'memory'


def _hashes(ev):
    """(mesh_hash, topo_hash) of an evaluated mesh, computed once (bake decision 117)."""
    if '_hashes' not in ev:
        ev['_hashes'] = (core.mesh_hash(ev), core.topo_hash(ev))
    return ev['_hashes']


def mesh_state(rec, ev, item, tris_rec=None):
    """Bake decision 117: core.mesh_state of a layer's record against the mesh as Apply evaluates it now."""
    mh, th = _hashes(ev)
    return core.mesh_state(rec, mh, th, (item or {}).get('tris_now'), tris_rec)


def channel_problem(folder, stem, entry, kind, material, ev, item=None):
    """Decision 82: why a master's channel is not applied to these faces ('' when it is): missing, or skipped for this
    texture set (no Principled BSDF); 'mesh changed' when stale (decision 85: applied anyway, reported); 'shape
    changed' (decision 117: the same triangles; copied, reported)."""
    c = ((entry or {}).get('channels') or {}).get(kind)
    # bake panel decision 62: its own layout (P-7a: the shared one while it reads it)
    _img, mp, npz = core.master_paths(folder, stem, core.CHANNEL_KINDS[kind][0])
    if not c or not all(os.path.isfile(p) for p in core.channel_paths(folder, stem, kind) + [mp, npz]):
        return 'missing'
    if material.name in (c.get('skipped') or ()):
        return 'no Principled BSDF'
    state = mesh_state(c, ev, item, core.layout_record(entry, kind).get('tris'))  # decision 117
    if state != 'SAME':
        return 'mesh changed' if state == 'MESH' else 'shape changed'
    return ''


def lo_problem(folder, stem, entry, kind, ev, item=None):
    """Light-occlusion journal decision 16: why a master's LO or GI is not shown on these faces ('' when it is):
    missing; 'mesh changed' when baked for another mesh (shown anyway, as a channel); 'shape changed' (bake decision
    117: the same triangles)."""
    lay = (((entry or {}).get('lo') or {}).get('layers') or {}).get(kind)
    _img, mp, npz = core.master_paths(folder, stem, 'lo')
    if not lay or not all(os.path.isfile(p) for p in core.lo_paths(folder, stem, kind) + [mp, npz]):
        return 'missing'
    state = mesh_state(lay, ev, item, ((entry or {}).get('lo') or {}).get('tris'))  # decision 117
    if state != 'SAME':
        return 'mesh changed' if state == 'MESH' else 'shape changed'
    return ''


GONE = 'not found (renamed or deleted since the last Refresh)'
# light-occlusion journal decisions 38 and 39: Apply's Occlusion, the Preview's two LO and AO combinations
OCCLUSION_NAMES = {'AO_LO_MIX': 'B × AO + (1-B) × LO*M', 'AO_BASE_LOM': 'AO × (B + (1-B) × LO*M)'}
OCCLUSION_ITEMS = [('AO', 'AO', 'The AO as baked (with AO Strength and Soften), as before', 0),
                   ('AO_LO_MIX', OCCLUSION_NAMES['AO_LO_MIX'], "A weighted mix of the AO and the LO mapped by M: B "
                    "the AO's share (1: the AO alone, 0: the LO alone); the Preview's layer of the same name", 1),
                   ('AO_BASE_LOM', OCCLUSION_NAMES['AO_BASE_LOM'], "The AO lifted by the light: B the floor the light "
                    "lifts from, full light gives the AO; the Preview's layer of the same name", 2)]
_LO_MEANS = {}  # light-occlusion journal decision 24: (folder, stem, the LO file's mtime) -> its mean


def lo_mean(folder, stem):
    """Decision 24: the mean LO of a master's baked texels (its pixels have one density in 3D: an area-weighted
    mean), 0..1; None without an LO."""
    path = core.lo_paths(folder, stem, 'lo')[0]
    try:
        key = (folder, stem, os.path.getmtime(path))
    except OSError:
        return None
    if key not in _LO_MEANS:
        m = core.load_master(folder, stem, 'lo')
        if m is None or not m['filled'].any():
            return None
        _LO_MEANS[key] = float(m['image'][m['filled']].mean() / 65535.0)
    return _LO_MEANS[key]


def _set_tris(item, material, depsgraph, kind=None):
    """The item's first user evaluated now, and the triangles (all of them) whose material is `material`; another
    user of its mesh when that one was renamed or deleted since the last Refresh; (None, None, None, None) when none
    is left (the master is skipped and reported, not an error that stops the Apply). Light-occlusion journal decision
    62: for the AO, curvature, LO and GI, the first user that holds `material` (a shared mesh's users may hold other
    materials in object-linked slots); the material channels, baked from one copy's materials, stay with the first."""
    obj = None
    users = [o for o in (bpy.data.objects.get(n) for n in [item['object']] + list(item.get('users') or ()))
             if o is not None and o.type == 'MESH' and o.data is not None]
    if not users:
        return None, None, None, None
    obj = users[0]
    if kind not in core.CHANNEL_KINDS:
        obj = next((o for o in users if any(sl.material == material for sl in o.material_slots)), obj)
    uv = obj.data.uv_layers.active.name if obj.data.uv_layers.active else item['uv']
    ev = core.evaluated_triangles(obj, depsgraph, [uv])
    slots = [slot.material for slot in obj.material_slots]
    match = np.array([s == material for s in slots] + [False], bool)
    in_set = match[np.minimum(ev['mat'], len(match) - 1)]
    return obj, ev, ev['uv'].get(uv), in_set


def _overlap(a, b):
    """The overlap of two crops (x0, y0, w, h), or None."""
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    return (x0, y0, x1 - x0, y1 - y0) if x1 > x0 and y1 > y0 else None


def _crop(uvpx, W, H, border):
    x0, y0, w, h = core.crop_box(uvpx, border)
    x1, y1 = min(W, x0 + w), min(H, y0 + h)
    x0, y0 = max(0, x0), max(0, y0)
    return x0, y0, max(0, x1 - x0), max(0, y1 - y0)


APPLY_BAND = 256  # target rows copied at a time (Session 23); the result does not depend on it
# light-occlusion journal decision 44 (Session 39): the masters of a texture set copied at once, on this many worker
# threads (0: as many as the copy's C++ threads, ao_bake_copy.threads_of of the Threads setting); the result does not
# depend on it
COPY_WORKERS = 0
COPY_CALL_THREADS = 0  # the threads of a worker's C++ calls (0: the Threads setting's shared by the workers copying)
COPY_CALL_MIN = 4  # a worker's C++ calls take at least this many threads (fewer kept a set's large masters waiting)
COPY_POLL_S = 0.05  # the longest a step waits for a worker before it reports progress
# light-occlusion journal decision 46 (Sessions 45 on): a worker copies a master's bands in one C++ call
# (ao_bake_copy.run: copy_master per band, LO's mean, AO Strength, the quantized values); False: band by band through
# copy_master as before (an Object UV master always: its box read follows each band's copy)
COPY_RUN = True


class StopCopy(Exception):
    """A worker of apply_set_steps stopped because the copy was closed (Cancel)."""


def call_threads(threads):
    """Light-occlusion journal decision 51: a worker's C++ threads, fixed: COPY_CALL_MIN (fewer when the Threads
    setting is smaller)."""
    return int(COPY_CALL_THREADS) or max(1, min(COPY_CALL_MIN, core.native_copy().threads_of(threads)))


def copy_workers(threads):
    """Session 39: the masters copied at once. Light-occlusion journal decision 51: workers x call_threads never
    above the Threads setting (12 workers of at least 4 threads each kept all 24 logical processors busy, and the
    maintainer's PC went down)."""
    if COPY_WORKERS > 0:
        return int(COPY_WORKERS)
    return max(1, core.native_copy().threads_of(threads) // call_threads(threads))


def _share(v):
    """A worker's progress: a float, or the C++ run's (a one-element array it writes)."""
    return float(v[0]) if isinstance(v, np.ndarray) else float(v)


def _pad_key(steps, dist=None):
    """Auto-bake decision 118: padding texels' priority keys between masters (fss_ao_copy_run's pend_step with
    rule.touch): step x PAD_KEY + sub, sub a touched texel's distance to its face in 1 / PAD_KEY px (at most
    PAD_KEY - 2), PAD_KEY - 1 for the others. The smaller key wins: the smaller step, at step 1 a touched texel before
    another master's untouched one, the nearer face of two touching. dist: (n,) the distance, -1 where not touched
    (None: none touched, the rule before decision 118)."""
    K = core.native_copy().PAD_KEY
    key = np.asarray(steps).astype(np.int64) * K + (K - 1)
    if dist is not None:
        t = dist >= 0
        key[t] += np.minimum(K - 2, np.floor(dist[t] * K)).astype(np.int64) - (K - 1)
    return key.astype(np.int32)


def _quantize(values):
    return np.rint(np.clip(values, 0, 1) * 65535.0).astype(np.uint16)


def _finish(gen):
    """Runs a step generator to its end; its return value."""
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            return stop.value


def scene_occlusion(scene):
    """Light-occlusion journal decision 39: the scene's Apply Occlusion ('AO', 'AO_LO_MIX' or 'AO_BASE_LOM')."""
    s = getattr(scene, 'fss_ao_bake', None)
    value = getattr(s, 'apply_occlusion', 'AO') if s is not None else 'AO'
    return value if value in OCCLUSION_NAMES else 'AO'


def dither_on(scene, settings):
    """Occlusion-dither journal decision 1: whether Apply AO dithers this texture set's occlusion: its Dither (On or
    Off), or with Default Default Settings' (Off unless set)."""
    value = getattr(settings, 'dither', 'DEFAULT') if settings is not None else 'DEFAULT'
    if value == 'DEFAULT':
        s = getattr(scene, 'fss_ao_bake', None)
        return bool(getattr(s, 'apply_dither', False)) if s is not None else False
    return value == 'ON'


def apply_set(context, material, objects=None, settings=None, band_rows=APPLY_BAND, kind='ao'):
    """Apply for one texture set in one go (apply_set_steps run to its end). Returns the report."""
    return _finish(apply_set_steps(context, material, objects, settings, band_rows, kind))


def _chan_open(folder, stem, kind, threads, extra=False):
    """Decision 82: the master's images of a material channel, paged, all open at once (each with its own map page);
    None when one is missing (those opened are closed). extra (decision 111): its optional components too, where the
    master has them (the albedo's alpha), after the others."""
    out = []
    try:
        opt = core.CHANNEL_EXTRA.get(kind, ()) if extra else ()
        # light-occlusion journal decision 16: LO and GI (their images in the LO layout) the same way
        for comp in (core.CHANNEL_KINDS.get(kind) or core.LO_KINDS[kind]) + opt:
            if comp in opt and not os.path.isfile(core.image_paths(folder, stem, comp)[0]):
                continue
            m = core.open_master(folder, stem, kind=comp, threads=threads, map_page=f'.{comp}.mappage')
            if m is None:
                for o in out:
                    o['close']()
                return None
            out.append(m)
    except BaseException:
        for o in out:
            o['close']()
        raise
    return out


def default_curvature_name(material):
    """Decision 54: a texture set's curvature file, unless the set names its own."""
    return ''.join(c if (c.isalnum() or c in '-_.') else '_' for c in material.name) + '_curvature.png'


def curvature_name(material):
    """The set's curvature file name (its File under Curvature Map, else <material>_curvature.png)."""
    a = getattr(material, 'fss_ao_apply', None)
    name = (getattr(a, 'curv_file_name', '') or '').strip() if a is not None else ''
    name = name or default_curvature_name(material)
    return name if name.lower().endswith('.png') else name + '.png'


def curvature_settings(settings, material):
    """The curvature file: a separate grey file with its own name, size and folder (the Curvature Map rows; settings
    without them, as scripts pass: the AO settings' size), the AO settings' sampling."""
    from types import SimpleNamespace
    res = getattr(settings, 'curv_resolution', None)  # the panel's set; a script's settings: the AO size
    return SimpleNamespace(target='FILE', file_name=curvature_name(material), resolution=res or settings.resolution,
                           layout='GREY', green_blue='WHITE', sampling=settings.sampling, kind='curv')


CURV_MIN_PX = 2.0  # decision 55: a curvature band narrower than this many texture pixels fades in the file


def narrow_islands(pos_w, ev, tris, uvpx, W, H, width, threads=None):
    """Decision 55: the UV islands (of these triangles, uvpx in target pixels) where the curvature width covers fewer
    than CURV_MIN_PX texture pixels: (count, islands, their share of the 3D area, the width that reaches CURV_MIN_PX on
    every island), or None when none. threads: the UV islands' in C++ (core.uv_islands)."""
    if not len(tris):
        return None
    a3 = core.tri_areas_3d(pos_w, tris)
    a2 = np.abs(core.tri_areas_2d(uvpx))
    isl = core.uv_islands(core.weld_ids(ev['co'])[tris], uvpx / np.array([W, H], dtype=np.float64), threads=threads)
    n = int(isl.max()) + 1
    A3, A2 = np.bincount(isl, a3, n), np.bincount(isl, a2, n)
    ok = (A3 > 1e-16) & (A2 > 0)
    dens = np.zeros(n)
    dens[ok] = np.sqrt(A2[ok] / A3[ok])  # px per m of each island
    bad = ok & (width * dens < CURV_MIN_PX)
    if not bad.any():
        return None
    return (int(bad.sum()), int(ok.sum()), float(A3[bad].sum() / A3[ok].sum()),
            float(CURV_MIN_PX / dens[bad].min()))


def apply_set_steps(context, material, objects=None, settings=None, band_rows=APPLY_BAND, kind='ao',
                    ctx_cache=None, target=None, poll=None, only=None, outdated='APPLY', faces=None):
    """Apply for one texture set; objects: the selected objects (per-object Apply, P47) or None for the whole set.
    settings: the material's fss_ao_apply or an object with the same attributes. A generator (decision 45): it yields
    (phase, done, total, name) between pieces of work (a master, a band of its copy, a strip of the file), so the
    panel's modal Apply shows progress and can stop; closing it early writes nothing (the file is written to a .tmp
    and replaced at the end). Returns the report. kind 'curv' (decision 54): the curvature masters into the set's
    curvature file (a separate grey file, flat grey where no master is), with its own folder, name and size (the
    Curvature Map rows), no softening.

    Paged (decision 33, Session 23): a master is open paged (ao_bake_core.open_master: decoded once into scratch files
    in the bake folder, deleted afterwards, read through a cache of tiles); the copy runs a band of band_rows target
    rows at a time (with a halo for the padding); the file is written row by row. Held for the whole target: the AO
    (uint16) and three masks, 8 bytes per target pixel. Light-occlusion journal decision 44 (Session 39): the masters
    are copied on COPY_WORKERS worker threads at once (each master open in its worker), Blender's data read on this
    thread in the masters' order, their results written in that order, so the target, its masks and the report are
    those of one master after another; at most twice the workers' masters are held between their copy and their
    writing.

    kind 'albedo', 'rough', 'metal' or 'emis' (decision 82): a material channel into its target (ChannelTarget), its
    components' masters open at once; faces without an up-to-date master of the channel keep their pixels.
    ctx_cache: a dict shared by the channels of an Apply, so a master's copy_context is computed once per texture set
    and target size.

    target (light-occlusion journal decision 15): a PreviewTarget, the Preview's; the same copy into its rows in
    memory, no file opened or written, and its `missing` mask (the faces without a master) filled.

    poll (Session 40): the longest a step waits for the masters' workers (None: COPY_POLL_S); 0: it does not wait but
    yields ('wait', done, total, name), so a caller on a timer gives Blender back its events at once.

    Occlusion (light-occlusion journal decisions 38 and 39, Session 34): kind 'ao' into a texture with the scene's
    Apply Occlusion a combination: the LO copied first at the target's size (kind 'lo' into a PreviewTarget, the
    Preview's way, with Flatten LO and its padding), then the AO as always, then at every texel with an AO value and
    an LO value the combination (ao_bake_copy.occlusion, C++) with the Preview's M (Level, Contrast, Pivot) and B;
    texels with an AO value and no LO value keep the AO, texels without an AO value their pixels.

    Dither (occlusion-dither journal decision 1, hand-off 2): kind 'ao' into a texture with the set's Dither on
    (dither_on), after the Occlusion: the texels whose centre a face covers and that were written (not the padding)
    dithered in C++ (ao_bake_copy.dither) where the model of MSFS's conversion shows a band.

    only (light-occlusion journal decision 55, the Preview's stored copies): the item stems to copy, as objects
    chooses them (the set's other objects' faces keep their pixels and take no padding); with a PreviewTarget, its
    `owner` says which master wrote each pixel.

    Light-occlusion journal decision 57: each layer read from where it is (core.layer_source: the master's current
    layout or an older one). outdated: what a layer baked for another mesh does (an older layout's, or the current
    one's mesh hash not the mesh's now): 'APPLY' copies it anyway (reported, decisions 73 and 85); 'KEEP' leaves the
    target's pixels on its faces (no padding there), reported as kept; with Occlusion an LO kept so is not used (the
    AO alone there).

    faces (light-occlusion journal decision 64, Run after a paint in Edit Mode): {stem: bool per evaluated triangle,
    the selected faces' ones}; the objects' Apply as always, then only the pixels the selected faces own are written
    (selected_faces_mask): those whose centre a selected face covers, and the padding pixels whose nearest face of
    the whole set (Session 56: the applied objects' and the others') is a selected one; every other pixel keeps its
    value."""
    if kind == 'normal':  # bake panel hand-off 6: the Normal layer's own copy (ao_bake_normal_apply, the DLL's)
        from . import ao_bake_normal_apply as nm_apply
        return (yield from nm_apply.normal_set_steps(context, material, objects, settings=settings, target=target,
                                                     only=only, outdated=outdated, poll=poll))
    t0 = time.time()
    why = core.native_copy().unavailable()  # apply-native-copy decision 6: the DLL and libjxl are required
    if why:
        return dict(material=material.name, error=f'AO Bake not available: {why}')
    scene = context.scene
    folder = store.bake_folder()
    settings = settings or material.fss_ao_apply
    curv = kind == 'curv'

    def lay_rec(e):  # bake panel decision 62: the curvature's own mesh record (its own layout), else the entry
        return core.layer_mesh_record(e, 'curv') if (curv and core.LAYER_LAYOUTS and e is not None) else e
    lo = kind in core.LO_KINDS  # light-occlusion journal decision 16: LO and GI (hand-off 3b: into a file too)
    # decision 39: Apply's Occlusion, into a texture only (the Preview's AO stays the AO)
    occ = scene_occlusion(scene) if kind == 'ao' and not getattr(target, 'in_memory', False) else 'AO'
    chan = kind in core.CHANNEL_KINDS or lo  # decision 82: a material channel (LO and GI copied as one)
    comps = core.CHANNEL_KINDS[kind] if kind in core.CHANNEL_KINDS else core.LO_KINDS[kind] if lo else (kind,)
    if curv:
        settings = curvature_settings(settings, material)
    # decision 96: the albedo and emissive with their own padding
    pad = int(scene.fss_ao_bake.curv_padding) if curv else channel_padding(scene, kind) if chan else int(
        scene.fss_ao_bake.padding)
    # decision 46: the darker side of convex sharp edges brightened toward the edge (m; at least a texel), or None
    soften_width = (float(scene.fss_ao_bake.soften_width) if scene.fss_ao_bake.soften_edges and not curv and not chan
                    else None)
    fill = core.CURV_FLAT if curv else 65535  # where no master is
    # decision 106: the AO's darkening scaled toward white (1.0: as baked), after Soften
    strength = 1.0 if curv or chan else float(scene.fss_ao_bake.ao_strength)
    threads = int(scene.fss_ao_bake.threads)  # the C++ work's threads (ao_bake_copy.threads_of: 0 is Auto)
    row = store._state['sets'].get(material.name)
    if row is None:
        return dict(material=material.name, error='not in the last Refresh (press Refresh)')
    stems = row['items']
    chosen = stems if objects is None else [s for s in store.items_for_objects(objects) if s in stems]
    if only is not None:  # decision 55: these stems only
        chosen = [s for s in stems if s in set(only) and s in chosen]
    if (objects is not None or only is not None) and not chosen:
        return dict(material=material.name, error='no selected object in this texture set')
    if target is None:
        target = (ChannelTarget(scene, material, settings, folder, kind) if chan
                  else Target(scene, material, settings, objects is not None, folder))
    in_memory = getattr(target, 'in_memory', False)  # the Preview (decision 15 of the light-occlusion journal)
    W, H = target.W, target.H
    lo_t = lo_rep = None
    if occ != 'AO':  # decision 39: the LO at the target's size first, as the Preview copies it
        lo_t = PreviewTarget(material, 'lo', W, H)
        sub = apply_set_steps(context, material, objects, None, band_rows, kind='lo', ctx_cache=ctx_cache,
                              target=lo_t, outdated=outdated)
        try:
            while True:
                try:
                    _ph, _done, total, name = next(sub)
                except StopIteration as stop:
                    lo_rep = stop.value
                    break
                yield 'master', 0, max(int(total), 1), f'LO: {name}'
        finally:
            sub.close()  # Cancel: its workers stopped and its masters closed now
        if lo_rep.get('error'):
            return dict(material=material.name, error=f"Occlusion: the LO copy: {lo_rep['error']}")
    masters = store.read_index(folder).get('masters', {}) if folder else {}
    depsgraph = context.evaluated_depsgraph_get()
    report = dict(material=material.name, path=target.path, size=[W, H], target=target.kind, layout=target.layout,
                  copied=[], white=[], outdated=[], mesh_changed=[], narrow=[], faces_under_4x=0, faces=0, stacked_px=0, softened_px=0,
                  soften_mm=None if soften_width is None else round(soften_width * 1000, 3), warnings=target.warnings,
                  strength=None if strength == 1.0 else round(strength, 4),
                  backup=target.backup, per_object=objects is not None, band_rows=int(band_rows), copy=None, open=None,
                  png=None, object_uv=[])
    copies = {}  # the copy's threads (apply-native-copy journal: C++)
    opens = {}  # who opened the masters (apply-native-copy journal, Session 4): 'C++ (n threads)'
    pending = []  # padding ((flat index, values per component, step), k), written once every face of the set is known
    written = np.zeros((H, W), bool)
    missing = np.zeros((H, W), bool) if in_memory else None  # the Preview: faces without a master
    white_m = np.zeros((H, W), bool) if kind == 'lo' else None  # light-occlusion journal decision 49
    owner = np.zeros((H, W), np.uint16) if in_memory and len(stems) < 65535 else None  # decision 55
    cover = np.zeros((H, W), bool)
    pad_step = np.full((H, W), np.iinfo(np.int32).max, np.int32)  # the padding's priority keys (_pad_key)
    alpha = chan and target.alpha  # decision 111: the albedo's alpha too, where a master has it
    if alpha:
        comps = comps + core.CHANNEL_EXTRA[kind]
    written_a = np.zeros((H, W), bool) if alpha else None
    Qs = [np.zeros((H, W), np.uint16) for _c in comps]  # the AO (a channel's components) where written
    Q = Qs[0]
    aoval = np.zeros((H, W), bool) if occ != 'AO' else None  # decision 39: the texels with an AO value
    label_parts = []
    halo = pad + 2  # the padding grows `pad` px: a band copied with this halo equals the whole crop's copy
    sel_parts = []  # decision 64: per item of the set (k, uv px of its triangles of the set, which are selected,
    # crop, applied)

    def bands(crop):
        x0, y0, w, h = crop
        for yb in range(y0, y0 + h, band_rows):
            yield yb, min(y0 + h, yb + band_rows), max(y0, yb - halo), min(y0 + h, yb + band_rows + halo)

    # Session 54: with the selection applied, the other objects of the set matter only where the applied objects'
    # padding can go, inside the applied objects' crops: their faces are rasterized there only
    near = None
    if objects is not None or only is not None:
        near = []
        for stem in chosen:
            _o, ev_c, uv_c, in_c = _set_tris(store._state['items'][stem], material, depsgraph)
            if uv_c is not None and in_c.any():
                near.append(_crop(uv_c[np.nonzero(in_c)[0]] * np.array([W, H], dtype=np.float64), W, H, pad + 4))
            del ev_c, uv_c, in_c
    # light-occlusion journal decision 44 (Session 39): the masters copied at once on COPY_WORKERS threads (Python
    # threads; the C++ calls and numpy release the GIL), Blender's data read on this thread (prep, in order), the copy
    # of each master in a worker (work: no Blender data), the results written in the masters' order (merge), so the
    # target, its masks and the report are the ones a copy of one master after another gives
    mat_name = material.name
    T_all = core.native_copy().threads_of(threads)
    lock = threading.Lock()
    running = np.zeros(1, np.int64)  # the workers copying a master now (read by the C++ run: its bands' threads)
    stop_flag = np.zeros(1, np.int64)  # set with `stop` (the C++ run stops before its next band)
    s_ab = scene.fss_ao_bake
    edge_filter = s_ab.edge_filter
    curv_width = float(s_ab.curv_width)

    def prep(k, stem):
        """This thread (Blender's data): the stem's job; job['ops'] the report's entries, in the copy's order."""
        item = store._state['items'][stem]
        job = dict(k=k, name=item['name'], ops=[], work=False)
        ops = job['ops']
        obj, ev, uv, in_set = _set_tris(item, material, depsgraph, kind)
        if obj is None:  # gone since the last Refresh: its faces keep their pixels, reported
            if stem in chosen:
                ops.append(('append', 'white', (item['name'], GONE, 0)))
            return job
        if uv is None or not in_set.any():
            return job
        tri_ids = np.nonzero(in_set)[0]
        uvpx_all = uv * np.array([W, H], dtype=np.float64)
        label_parts.append((uv[tri_ids], ev, tri_ids))
        crop = _crop(uvpx_all[tri_ids], W, H, pad + 4)
        if crop[2] <= 0 or crop[3] <= 0:
            return job
        mine = stem in chosen
        if faces is not None:  # decision 64: every item's triangles of the set, the selected faces' marked
            sel_f = faces.get(stem) if mine else None
            sel_f = (sel_f[tri_ids] if sel_f is not None and len(sel_f) == len(ev['tris'])
                     else np.zeros(len(tri_ids), bool))
            sel_parts.append((k, uvpx_all[tri_ids], sel_f, crop, mine))
        usable, entry = False, None
        if mine and kind == 'lo' and store.lo_white(item, scene):
            # light-occlusion journal decision 49: Flatten LO White: LO 1 on its faces, no master read; the Occlusion
            # gives the AO alone there. Decision 54: White as a bake recorded it
            ops.append(('add', 'faces', int(len(np.unique(ev['poly'][tri_ids])))))
            ops.append(('append_new', 'lo_white', item['name']))
            job.update(work=True, white=True, stem=stem, src=stem, ev=ev, in_set=in_set, tri_ids=tri_ids,
                       uvpx_all=uvpx_all, crop=crop, mine=True, usable=True, baked_w=None, flatten=None)
            return job
        src = stem  # light-occlusion journal decision 57: the stem of the layout the layer is read from
        if mine and chan:  # decision 82: without an up-to-date master of the channel the faces keep their pixels
            ops.append(('add', 'faces', int(len(np.unique(ev['poly'][tri_ids])))))
            entry = masters.get(stem)
            if not lo:  # decision 57: a channel in an older layout
                aid, rec = core.layer_source(folder, stem, entry, kind)
                if aid:
                    src, entry = core.layout_stem(stem, aid), rec
            why = (lo_problem(folder, stem, entry, kind, ev, item) if lo
                   else channel_problem(folder, src, entry, kind, material, ev, item))
            if why == 'shape changed':  # bake decision 117: the same triangles: copied, re-bake recommended
                ops.append(('append_new', 'shape_changed', item['name']))
                why = ''
            if why == 'mesh changed' and outdated == 'KEEP':  # decision 57: the texture's pixels kept
                ops.append(('append_new', 'kept_outdated', item['name']))
                mine, why = False, ''
            elif why == 'mesh changed':  # decision 85: applied anyway, as the AO (decision 73)
                ops.append(('append', 'mesh_changed', item['name']))
                why = ''
            usable = not why
            if why:
                ops.append(('append', 'white', (item['name'], why, int(len(np.unique(ev['poly'][tri_ids]))))))
        elif mine:
            ops.append(('add', 'faces', int(len(np.unique(ev['poly'][tri_ids])))))
            entry = masters.get(stem)
            aid, rec = core.layer_source(folder, stem, entry, 'curv' if curv else 'ao')
            if aid:  # decision 57: in an older layout
                src, entry = core.layout_stem(stem, aid), rec
            # decision 73: a master whose mesh changed since its bake is applied anyway (reported); white only
            # where there is no master
            # decision 6: a master the C++ code does not read (a PNG image, schema 1) is white, to be baked again
            unreadable = entry is not None and bool(core.master_unreadable(folder, src)
                                                    or (curv and core.master_unreadable(folder, src, 'curv')))
            # bake panel decision 62: the curvature in its own layout needs no AO master
            there = (all(os.path.isfile(p) for p in core.master_paths(folder, src, 'curv'))
                     if curv and (aid or core.LAYER_LAYOUTS) else store.has_files(folder, src))
            usable = entry is not None and not unreadable and there
            if curv and usable and not os.path.isfile(core.master_paths(folder, src, 'curv')[0]):
                usable = False
            if not usable:
                why = (core.REBAKE if unreadable else 'missing' if entry is None or not there
                       else 'no curvature baked')
                ops.append(('append', 'white', (item['name'], why, int(len(np.unique(ev['poly'][tri_ids]))))))
            elif mesh_state(lay_rec(entry), ev, item) == 'MESH' and outdated == 'KEEP' and not in_memory:
                ops.append(('append_new', 'kept_outdated', item['name']))  # decision 57: the texture's pixels kept
                mine = False
            elif mesh_state(lay_rec(entry), ev, item) == 'MESH':
                ops.append(('append', 'mesh_changed', item['name']))
            elif mesh_state(lay_rec(entry), ev, item) == 'SHAPE':  # bake decision 117: the same triangles: copied
                ops.append(('append_new', 'shape_changed', item['name']))
        flatten = None
        baked_w = None
        if mine and usable:
            if entry.get('surround_hash') != item['surround_hash'] and not curv and not chan:
                ops.append(('append', 'outdated', item['name']))
            baked_w = (entry.get('curvature') or {}).get('width')
            # bake-panel redesign hand-off 3a: the object's own Curvature Width (Default: Default Settings')
            item_w = float((item.get('want') or {}).get('curv_width', curv_width))
            if curv and baked_w is not None and baked_w != round(item_w, 6):
                ops.append(('append', 'warnings', f"{item['name']}: curvature baked at "
                                                  f"{entry['curvature']['width'] * 1000:g} mm, the setting is "
                                                  f"{item_w * 1000:g} mm (re-bake)"))
            job['width'] = item_w
            if kind == 'lo':  # light-occlusion journal decision 24: a moving object's LO as its mean
                flatten = item.get('lo_flat') == 'MEAN'  # decision 54: as the last bake recorded it
        job.update(work=True, stem=stem, src=src, ev=ev, in_set=in_set, tri_ids=tri_ids, uvpx_all=uvpx_all,
                   crop=crop, mine=mine, usable=usable, baked_w=baked_w, flatten=flatten)
        return job

    def work(job, stop, prog):
        """A worker (no Blender data): the master's copy, as the ops merge() writes. stop: a threading.Event (the
        copy closed: the master closed, StopCopy raised); prog: {k: fraction done}."""
        with lock:
            running[0] += 1
        try:
            return _work(job, stop, prog)
        finally:
            with lock:
                running[0] -= 1

    per_call = call_threads(threads)

    def calls():
        """A worker's C++ threads, fixed (decision 51: the workers' threads together within the Threads setting; the
        result does not depend on them)."""
        return per_call

    def _work(job, stop, prog):
        ops = []
        k, name = job['k'], job['name']
        ev, in_set, tri_ids, uvpx_all = job['ev'], job['in_set'], job['tri_ids'], job['uvpx_all']
        crop, mine, usable = job['crop'], job['mine'], job['usable']
        x0, y0, w, h = crop
        # the faces of the set (also of the objects not chosen): no padding goes there; an object not chosen only
        # where it overlaps an applied object's crop (Session 54)
        windows = [crop] if mine or near is None else [r for r in (_overlap(crop, c) for c in near) if r]
        lost = mine and not usable
        nat = core.native_copy()
        if job.get('white'):  # light-occlusion journal decision 49: LO 1 on its faces (written, marked White)
            for wx0, wy0, ww, wh in windows:
                mask = nat.cover(uvpx_all[tri_ids], wx0, wy0, ww, wh, band_rows, threads=calls())
                ops.append(('px', wy0, wy0 + wh, wx0, ww, mask, True, False, True))
                ops.append(('white', wy0, wy0 + wh, wx0, ww, mask))
            return ops
        for wx0, wy0, ww, wh in windows:  # decision 46: a window's raster in one C++ call (in bands there)
            mask = nat.cover(uvpx_all[tri_ids], wx0, wy0, ww, wh, band_rows, threads=calls())
            ops.append(('px', wy0, wy0 + wh, wx0, ww, mask, True, lost, lost and not chan))
            del mask
        if not mine or not usable:
            return ops

        def unwritten():
            """The master's faces without a value: missing (the Preview), white (not a channel)."""
            mask_ = nat.cover(uvpx_all[tri_ids], x0, y0, w, h, band_rows, threads=calls())
            ops.append(('px', y0, y0 + h, x0, w, mask_, False, True, not chan))

        if stop.is_set():
            raise StopCopy()
        why = 'missing'
        try:
            if chan:  # decision 82: the channel's components open at once, each with its own map page
                cmasters = _chan_open(folder, job['src'], kind, calls(), extra=alpha)
                master = cmasters[0] if cmasters else None
            else:
                master = core.open_master(folder, job['src'], kind=kind, threads=calls())
                cmasters = [master]
        except core.MasterUnreadable:  # replaced by one the C++ code does not read since Refresh (decision 6)
            master, why = None, core.REBAKE
        if master is None:  # the files went away since Refresh: white, as a missing master
            ops.append(('append', 'white', (name, why, int(len(np.unique(ev['poly'][tri_ids]))))))
            if not (chan and missing is None):  # a channel's faces keep their pixels
                unwritten()
            return ops
        if master.get('open'):  # as one after another named it: the Threads setting's
            ops.append(('opens', f"C++ ({T_all} thread{'s' if T_all != 1 else ''})"))
        try:
            src = master['tri_src']
            if len(src) and int(src.max()) >= len(ev['tris']):  # decision 73: fewer triangles than baked
                ops.append(('append', 'white', (name, 'triangles changed', int(len(np.unique(ev['poly'][tri_ids]))))))
                if not (chan and missing is None):  # a channel's faces keep their pixels
                    unwritten()
                return ops
            pos_w, cn_w = core.to_world(ev)
            tris = ev['tris'][src]
            uvpx = uvpx_all[src]
            sel = in_set[src]
            uvpx = np.where(sel[:, None, None], uvpx, -1e6)
            tisl = np.zeros(len(tris), np.int64)
            # decision 82: one copy_context for a set's channels at this size (per layout: LO has its own)
            ck = (mat_name, job['src'], W, H) + (('lo',) if lo else ())
            ctx = ctx_cache.get(ck) if ctx_cache is not None and chan else None
            if ctx is None:
                ctx = core.copy_context(pos_w, tris, uvpx, master, core.K_MIN, core.K_MAX)
                if ctx_cache is not None and chan:
                    ctx_cache[ck] = ctx
            sctx = (core.soften_context(pos_w, tris, uvpx, ctx, soften_width, use=sel, cn=cn_w[src])
                    if soften_width is not None else None)
            flat = None  # light-occlusion journal decision 24: a moving object's LO as its mean
            if job['flatten']:
                flat = lo_mean(folder, job['stem'])
                if flat is not None:
                    ops.append(('append_new', 'lo_flat', name))
            box = _object_uv_box_ok(master, uvpx, sel)  # decision 107
            if box is not None:
                ops.append(('append', 'warnings', f"{name}: {box}"))
                box = False
            else:
                box = bool((master.get('meta') or {}).get('object_uv'))
                if box:
                    ops.append(('append', 'object_uv', name))
            if COPY_RUN and not box:  # decision 46: the master's bands in one C++ call
                preps = []
                for cm_ in cmasters:
                    pr_ = nat.prepare(cm_, (core.PagedArray, core._PagedView))
                    if pr_ is None:
                        raise core.MasterUnreadable('a master the C++ code does not read (not uint16, a rect_id map, '
                                                    'or other arrays): re-bake needed')
                    preps.append(pr_)
                mesh, keep = nat.mesh_struct(pos_w, tris, uvpx, ctx)
                errors = nat.HingeError()
                rule = core.copy_rule(pos_w, tris, uvpx, ctx, pad, core.K_MAX, core.APPLY_BLEND, edge_filter, None,
                                      core.COPY_CHUNK, sctx, core.SURFACE_COS, errors)
                done_ = np.zeros(1, np.float64)
                prog[k] = done_
                cjob = nat.CopyJob(W=W, H=H, x0=x0, y0=y0, w=w, h=h, band_rows=int(band_rows), halo=halo,
                                   flat=float('nan') if flat is None else float(flat), strength=float(strength),
                                   n_q=len(Qs), stop=stop_flag.ctypes.data, progress=done_.ctypes.data,
                                   running=running.ctypes.data, threads_all=T_all,
                                   threads_min=int(COPY_CALL_MIN), threads_fixed=int(per_call))
                try:
                    inside, vals, pidx, pstep, pvals, counts = nat.run(
                        preps, ctx['tri_normal'], core.SURFACE_COS, [cm_.get('face_map') is not None for cm_ in cmasters],
                        mesh, rule, cjob, errors)
                except nat.StopCopy:
                    raise StopCopy() from None
                if not rule.touch:  # the rule before decision 118: the steps, as keys
                    pstep = _pad_key(pstep)
                del keep, rule
                ops.append(('copies', 'native', T_all))
                ops.append(('add', 'stacked_px', int(counts[2])))
                ops.append(('add', 'softened_px', int(counts[3])))
                ops.append(('band', y0, y0 + h, x0, w, inside, vals, len(cmasters) == len(Qs),
                            (pidx, pvals, pstep) if len(pidx) else None))
                del inside, vals, pidx, pstep, pvals
            for yb, yb1, hy0, hy1 in (bands(crop) if not COPY_RUN or box else ()):
                if stop.is_set():
                    raise StopCopy()
                prog[k] = (yb - y0) / max(h, 1)
                outs = []
                for cm_ in cmasters:  # the AO's one master, or a channel's components (the same layout)
                    out, info, owner_c, steps, count_c = core.copy_master(
                        pos_w, tris, uvpx, tisl, cm_, (x0, hy0, w, hy1 - hy0), core.K_MIN, pad, outside_mode='tri',
                        kmax=core.K_MAX, surface_cos=core.SURFACE_COS, same_face=False, ctx=ctx, soften=sctx,
                        threads=calls(), edge_filter=edge_filter)
                    outs.append(out)
                if box:  # decision 107: each covered texel the mean of its block of master pixels (no Soften)
                    jj, ii = np.nonzero(owner_c >= 0)
                    for o_, cm_ in zip(outs, cmasters):
                        v_, n_ = core.object_uv_box(cm_, uvpx, ii + x0, jj + hy0, threads=calls())
                        got = n_ > 0
                        o_[jj[got], ii[got]] = v_[got]
                if flat is not None:  # decision 24: every value the mean (-1, no value, stays)
                    outs = [np.where(o_ >= 0, flat, o_) for o_ in outs]
                if strength != 1.0:  # decision 106: -1 (no value) stays
                    outs = [np.where(o_ >= 0, 1.0 - strength * (1.0 - o_), o_) for o_ in outs]
                ops.append(('copies', info['copy'], T_all))
                r = slice(yb - hy0, yb1 - hy0)
                outs, owner_c, steps = [o_[r] for o_ in outs], owner_c[r], steps[r]
                out = outs[0]
                ops.append(('add', 'stacked_px', int((count_c[r] > 1).sum())))
                ops.append(('add', 'softened_px', int(info.get('softened_px', 0))))
                inside = (owner_c >= 0) & (out >= 0)
                vals = [_quantize(o_[inside]) for o_ in outs[:len(Qs)]]
                padm = (owner_c < 0) & (steps > 0) & (steps <= pad) & (out >= 0)
                jj, ii = np.nonzero(padm)
                dist = info.get('touch_dist')  # decision 118
                pend = (((jj + yb) * W + ii + x0, [_quantize(o_[jj, ii]) for o_ in outs],
                         _pad_key(steps[jj, ii], None if dist is None else dist[r][jj, ii])) if len(jj) else None)
                ops.append(('band', yb, yb1, x0, w, inside, vals, len(outs) == len(Qs), pend))
                del out, outs, owner_c, steps, count_c, padm
            ops.append(('append', 'copied', name))
            # faces under 4 x: the master's density against each face's density at the target's size
            d = core.densities(pos_w, tris[sel], uvpx[sel])
            low = (d > 0) & (master['density'] < 4.0 * d * (1 - UNDER_TOLERANCE))
            ops.append(('add', 'faces_under_4x', int(len(np.unique(ev['poly'][src[sel][low]])))))
            if curv:  # decision 55: islands where the width is under CURV_MIN_PX texture pixels
                bw = job['baked_w']
                got = narrow_islands(pos_w, ev, tris[sel], uvpx[sel], W, H,
                                     float(bw if bw is not None else job.get('width', curv_width)), threads=calls())
                if got:
                    ops.append(('append', 'narrow', (name,) + got))
            ops.append(('append_new', 'page_loads', [int(p.loads) for p in master.get('pages', ())]))
        finally:
            for cm_ in cmasters:
                cm_['close']()
        prog[k] = 1.0
        return ops

    def merge(ops, k):
        """A master's ops (the k-th of the set's items) into the target, its masks and the report (this thread, in the
        masters' order)."""
        for op in ops:
            what = op[0]
            if what == 'append':
                report[op[1]].append(op[2])
            elif what == 'append_new':
                report.setdefault(op[1], []).append(op[2])
            elif what == 'add':
                report[op[1]] += op[2]
            elif what == 'opens':
                opens.setdefault(op[1], None)
            elif what == 'copies':
                copies.setdefault(op[1], op[2])
            elif what == 'px':  # a raster's faces: the set's cover; without a master missing, and white
                _w, yb, yb1, xa, ww, inside, is_cover, is_missing, is_fill = op
                if is_cover:
                    cover[yb:yb1, xa:xa + ww] |= inside
                if owner is not None and (is_missing or is_fill):  # decision 55
                    owner[yb:yb1, xa:xa + ww][inside] = k + 1
                if is_missing and missing is not None:
                    missing[yb:yb1, xa:xa + ww] |= inside
                if is_fill:
                    Q[yb:yb1, xa:xa + ww][inside] = fill
                    written[yb:yb1, xa:xa + ww] |= inside
                    if aoval is not None:
                        aoval[yb:yb1, xa:xa + ww] &= ~inside
            elif what == 'white':  # light-occlusion journal decision 49: Flatten LO White's texels
                _w, yb, yb1, xa, ww, inside = op
                white_m[yb:yb1, xa:xa + ww] |= inside
            elif what == 'band':  # a band of a master's copy
                _w, yb, yb1, x0, w, inside, vals, has_all, pend = op
                for q_, v_ in zip(Qs, vals):
                    q_[yb:yb1, x0:x0 + w][inside] = v_
                written[yb:yb1, x0:x0 + w] |= inside
                if owner is not None:  # decision 55
                    owner[yb:yb1, x0:x0 + w][inside] = k + 1
                if aoval is not None:
                    aoval[yb:yb1, x0:x0 + w] |= inside
                if alpha and has_all:  # decision 111: this master has the alpha
                    written_a[yb:yb1, x0:x0 + w] |= inside
                if pend is not None:
                    pending.append((pend, k))

    n_workers = max(1, min(copy_workers(threads), len(stems)))
    stop = threading.Event()
    prog = {}
    pool = ThreadPoolExecutor(n_workers, thread_name_prefix='fss_copy')
    lookahead = 2 * n_workers  # masters prepared ahead of the one written next (their copies held until written)
    jobs = []  # (job, future, or the exception its preparation raised), in the masters' order
    try:
        merged = 0
        while merged < len(stems):
            if merged < len(jobs):
                job, got = jobs[merged]
                if isinstance(got, Exception):  # raised in the masters' order, as one after another would
                    raise got
                if got is None or got.done():
                    merge(job['ops'], merged)
                    if got is not None:
                        merge(got.result(), merged)  # a worker's error raised here, in the masters' order
                    jobs[merged] = None  # its arrays freed
                    prog.pop(merged, None)
                    merged += 1
                    yield 'master', merged, len(stems), job['name']
                    continue
            if len(jobs) < len(stems) and len(jobs) - merged < lookahead:
                k = len(jobs)
                try:
                    job = prep(k, stems[k])
                except Exception as exc:
                    jobs.append((dict(k=k, name=stems[k], ops=[], work=False), exc))
                    continue
                jobs.append((job, pool.submit(work, job, stop, prog) if job['work'] else None))
                yield 'master', merged, len(stems), job['name']  # Blender's data read for one master per step
                continue
            job, got = jobs[merged]
            done = merged + sum(_share(prog.get(j, 0.0)) for j in range(merged, len(jobs)))
            if poll == 0:
                yield 'wait', done, len(stems), job['name']
            else:
                yield 'master', done, len(stems), job['name']
                wait([got], timeout=COPY_POLL_S if poll is None else poll)
    finally:
        stop_flag[0] = 1
        stop.set()
        pool.shutdown(wait=True, cancel_futures=True)  # the workers close their masters
    # padding only where no face of the set covers the centre (P47), the nearest island's first (the smallest key:
    # decision 118's touched texels before another master's step 1, the nearer of two touching faces)
    flat_cover, flat_step, flat_w = cover.ravel(), pad_step.ravel(), written.ravel()
    flat_qs = [q_.ravel() for q_ in Qs]
    flat_wa = written_a.ravel() if alpha else None
    flat_av = aoval.ravel() if aoval is not None else None
    flat_own = owner.ravel() if owner is not None else None
    for (idx, vals_, st), k_ in pending:
        take = ~flat_cover[idx] & (st < flat_step[idx])
        if flat_own is not None:  # decision 55
            flat_own[idx[take]] = k_ + 1
        for fq, val in zip(flat_qs, vals_):
            fq[idx[take]] = val[take]
        flat_step[idx[take]] = st[take]
        flat_w[idx[take]] = True
        if flat_av is not None:
            flat_av[idx[take]] = True
        if alpha:  # decision 111: the nearest island's alpha, or none where it has none
            flat_wa[idx[take]] = len(vals_) == len(Qs)
    if white_m is not None and white_m.any() and pad > 0:
        # light-occlusion journal decision 49: Flatten LO White's padding, LO 1, as a master's (the nearest island)
        ids = np.where(white_m, np.maximum(owner.astype(np.int32) - 1, 0) if owner is not None else 0, -1).astype(
            np.int32)
        own, st = core.dilate_ids(ids, pad, threads=threads)
        take = (own >= 0) & ~white_m & ~cover & (st > 0) & (st < pad_step // core.native_copy().PAD_KEY)
        for q_ in Qs:
            q_[take] = fill
        written |= take
        white_m |= take
        if owner is not None:  # decision 55: the padding's owner the nearest White master's
            owner[take] = (own[take] + 1).astype(np.uint16)
        del own, st, take
    if faces is not None:  # decision 64: only the pixels the selected faces own
        keep = selected_faces_mask(sel_parts, cover, W, H, pad, threads)
        written &= keep
        if written_a is not None:
            written_a &= keep
        report['faces_only_px'] = int(keep.sum())
        del keep
    # occlusion-dither journal decision 1: the texels the dither may move, those a face covers that were written
    dither_m = written & cover if kind == 'ao' and not in_memory and dither_on(scene, settings) else None
    pending = cover = pad_step = None  # freed (merge, which writes them, has run for every master)
    if in_memory:
        target.missing, target.written, target.owner = missing, written, owner
        if white_m is not None and white_m.any():  # decision 49: White's texels and their padding
            target.white = white_m
            report['white_mask'] = white_m
        report['white_px'] = int(white_m.sum()) if white_m is not None else 0
    if occ != 'AO':  # decision 39: the combination where the texel has an AO value and an LO value
        yield 'master', len(stems), len(stems), 'Occlusion'
        s_ = scene.fss_ao_bake
        vals = dict(level=float(s_.preview_lo_level), contrast=float(s_.preview_lo_contrast),
                    pivot=float(s_.preview_lo_pivot), base=float(s_.preview_lo_base))
        lo_v = np.ascontiguousarray(lo_t.rows[::-1, :, 0])  # the bottom row first, as Q
        both = aoval & lo_t.written
        if getattr(lo_t, 'white', None) is not None:  # decision 49: Flatten LO White, the AO alone there
            both &= ~lo_t.white
        t_c = time.time()
        core.native_copy().occlusion(Q, lo_v, ~both, occ, threads=threads, out=Q, **vals)
        report['occlusion'] = dict(
            formula=occ, name=OCCLUSION_NAMES[occ], **{k: round(v, 4) for k, v in vals.items()},
            px=int(both.sum()), ao_alone_px=int((aoval & ~both).sum()), seconds=round(time.time() - t_c, 3),
            lo_white=list(lo_rep.get('lo_white', ())),
            lo_missing=[(n, why) for n, why, _f in lo_rep.get('white', ())],
            lo_stale=list(lo_rep.get('mesh_changed', ())), lo_shape=list(lo_rep.get('shape_changed', ())),
            lo_flat=list(lo_rep.get('lo_flat', ())),
            lo_seconds=lo_rep.get('seconds'))
        del lo_v, both, lo_t
    if dither_m is not None:  # occlusion-dither journal decision 1: after the Occlusion, in C++
        yield 'master', len(stems), len(stems), 'Dither'
        t_d = time.time()
        got = core.native_copy().dither(Q, dither_m, bottom_up=True, threads=threads)
        report['dither'] = dict(got, seconds=round(time.time() - t_d, 3))
        dither_m = None
    if chan:  # decision 82: the components into their columns of the target, the rest as it was
        masks = [None] * (len(Qs) - 1) + [written_a] if alpha else None
        report['png'] = yield from target.write_steps(Qs, written, threads, masks)
        put_back(target, report)
        if alpha:
            report['alpha_px'] = int(written_a.sum())
        if not in_memory:
            show_written(target.path)
        report.update(written_px=int(written.sum()), seconds=round(time.time() - t0, 2), kind=kind)
        if copies:
            report['copy'] = ' and '.join(f"C++ ({v} thread{'s' if v != 1 else ''})"
                                          for _k, v in sorted(copies.items()))
        if opens:
            report['open'] = ' and '.join(sorted(opens))
        return report

    def labels():
        parts_src, parts_dst = [], []
        Hs, Ws = target.orm[0].shape[:2]
        for uv_t, ev, tri_ids in label_parts:
            wt = core.weld_ids(ev['co'])[ev['tris'][tri_ids]]
            isl = core.uv_islands(wt, uv_t, threads=threads)
            parts_src.append((uv_t * np.array([Ws, Hs]), isl))
            parts_dst.append((uv_t * np.array([W, H]), isl))
        return (core.island_labels(parts_src, Ws, Hs, pad * max(Ws / W, 1), threads=threads),
                core.island_labels(parts_dst, W, H, pad, threads=threads))

    gb = target.green_blue(labels) if target.kind != 'ORM' and target.fresh and target.layout == 'ORM' else None

    def rows():
        """The target's rows, (top, rows) from the top, 256 at a time (shared with the Preview)."""
        for top in range(0, H, 256):  # rows from the top
            r0, r1 = H - min(H, top + 256), H - top
            if target.base is not None:
                vals = target.base[r0:r1].copy()
            else:
                vals = np.full((r1 - r0, W, 3), fill, np.uint16)
                if gb is not None:
                    vals[:, :, 1:3] = gb if gb.ndim == 1 else gb[r0:r1]
            wr = written[r0:r1]
            vals[:, :, 0] = np.where(wr, Q[r0:r1], vals[:, :, 0])
            if target.kind != 'ORM' and target.layout == 'GREY':
                for c in (1, 2):
                    vals[:, :, c] = np.where(wr, Q[r0:r1], vals[:, :, c])
            yield top, vals[::-1]

    if in_memory:  # the Preview: the same rows into memory, no file
        for top, vals in rows():
            yield 'write', top, H, target.path
            target.keep(vals, top)
        report.update(png='memory', written_px=int(written.sum()), seconds=round(time.time() - t0, 2), kind=kind)
        if copies:
            report['copy'] = ' and '.join(f"C++ ({v} thread{'s' if v != 1 else ''})"
                                          for _k, v in sorted(copies.items()))
        return report
    if target.kind != 'ORM':
        os.makedirs(os.path.dirname(target.path), exist_ok=True)
    channels = target.base.shape[2] if target.base is not None else 3
    tmp = target.path + '.tmp'
    # apply-native-copy journal decisions 4 and 6: the C++ writer
    writer = core.png_writer(tmp, W, H, 16, channels, threads=int(scene.fss_ao_bake.threads))
    report['png'] = writer.by
    try:
        for top, vals in rows():
            yield 'write', top, H, os.path.basename(target.path)
            writer.write(vals)
        writer.close()
    except BaseException:
        writer.abort()
        raise
    core.replace_file(tmp, target.path)  # light-occlusion journal decision 50
    put_back(target, report)
    show_written(target.path)
    report.update(written_px=int(written.sum()), seconds=round(time.time() - t0, 2), kind=kind)
    if copies:
        report['copy'] = ' and '.join(f"C++ ({v} thread{'s' if v != 1 else ''})" for _k, v in sorted(copies.items()))
    if opens:
        report['open'] = ' and '.join(sorted(opens))
    return report


def selected_faces_mask(parts, cover, W, H, pad, threads=None):
    """Light-occlusion journal decision 64: (H, W) bool, the target's pixels the selected faces own. parts: per item
    of the set in its order (k, uv px (T, 3, 2) of its triangles of the set, bool (T,) selected, its crop, applied);
    cover: every face of the set. Session 56: ownership is decided over every face of the set, the objects not
    applied included: a pixel whose centre a selected triangle covers (the raster's owner, the last triangle on an
    overlap), and a padding pixel (no face of the set) within `pad` steps whose nearest triangle of the whole set
    (8-neighbour rings, dilate_ids) is a selected one; a pixel nearer another object's face is not taken, even where
    an applied object's padding reaches it. Computed in one window around the selected faces' items, `pad` + 2
    pixels wider, so every face within reach of a pixel there is in it."""
    keep = np.zeros((H, W), bool)
    painted = [p for p in parts if p[4] and p[2].any() and p[3][2] > 0 and p[3][3] > 0]
    if not painted:
        return keep
    m = pad + 2
    x0 = max(0, min(c[0] for _k, _u, _s, c, _a in painted) - m)
    y0 = max(0, min(c[1] for _k, _u, _s, c, _a in painted) - m)
    x1 = min(W, max(c[0] + c[2] for _k, _u, _s, c, _a in painted) + m)
    y1 = min(H, max(c[1] + c[3] for _k, _u, _s, c, _a in painted) + m)
    ordered = sorted((p for p in parts if len(p[1])), key=lambda p: p[0])
    uv = np.concatenate([p[1] for p in ordered])
    sel = np.concatenate([p[2] for p in ordered])
    own, _count = core.raster_window(uv, x1 - x0, y1 - y0, 1, x0, y0, threads=threads)
    win = (slice(y0, y1), slice(x0, x1))
    keep[win] = (own >= 0) & sel[np.maximum(own, 0)]
    if pad > 0:
        d_own, st = core.dilate_ids(own, pad, threads=threads)
        take = (st > 0) & (st <= pad) & (d_own >= 0) & ~cover[win]
        keep[win] |= take & sel[np.maximum(d_own, 0)]
    return keep


def apply_kinds(scene):
    """The kinds Apply writes, from the panel's ticks (decisions 54, 55, 82)."""
    s = scene.fss_ao_bake
    kinds = (['ao'] if s.apply_ao else []) + (['curv'] if s.apply_cm else [])
    kinds += [g for g in core.CHANNEL_GROUPS if getattr(s, f'apply_{g}', False)]
    kinds += [g for g in LO_FILE_KINDS if getattr(s, f'apply_{g}', False)]  # bake-panel redesign hand-off 3b
    return kinds + (['normal'] if getattr(s, 'apply_normal', False) else [])  # hand-off 6


LAYER_WORDS = dict(ao='AO', curv='Curvature', lo='LO', normal='Normal', **core.CHANNEL_NAMES)


WRITES = ('SELECTED', 'ALL')  # decision 60: Selected Objects Only, All Objects Sharing the Material


def set_write(scene, settings):
    """Decision 60: a texture set's Write (its own, Default: Default Settings' apply_write): 'SELECTED' or 'ALL'."""
    w = getattr(settings, 'write', 'DEFAULT') if settings is not None else 'DEFAULT'
    if w not in WRITES:
        w = getattr(scene.fss_ao_bake, 'apply_write', 'SELECTED')
    return w if w in WRITES else 'SELECTED'


def outdated_layers(context, materials, objects=None):
    """Light-occlusion journal decision 57: [(object name, [layer names])] of the layers this Apply would copy that
    were baked for another mesh (in an older layout, or the current one's mesh hash not the item's of the last
    Refresh); the LO too with Apply Occlusion on."""
    folder = store.bake_folder()
    masters = store.read_index(folder).get('masters', {}) if folder else {}
    kinds = apply_kinds(context.scene)
    occ = scene_occlusion(context.scene) != 'AO' and 'ao' in kinds
    want = set(store.items_for_objects(objects)) if objects is not None else None
    out = {}
    for material in materials:
        row = store._state['sets'].get(material.name) or {}
        for stem in row.get('items', ()):
            item = store._state['items'].get(stem)
            if item is None or (want is not None and stem not in want):
                continue
            entry = masters.get(stem)
            got = []
            for g in kinds:
                if row.get('channels_only') and (g == 'ao' or (g == 'curv' and not core.LAYER_LAYOUTS)):
                    continue
                aid, rec = core.layer_source(folder, stem, entry, g)
                if rec is None:
                    continue
                sub = ((rec.get('channels') or {}).get(g) or {}) if g in core.CHANNEL_GROUPS else rec
                if store.mesh_state(sub, item, rec.get('tris')) == 'MESH':  # decision 117: SHAPE copied, not asked
                    got.append(g)
            lay = (((entry or {}).get('lo') or {}).get('layers') or {}).get('lo')
            if occ and lay and store.mesh_state(lay, item, ((entry or {}).get('lo') or {}).get('tris')) == 'MESH':
                got.append('lo')
            if got:
                have = out.setdefault(item['name'], [])
                have += [LAYER_WORDS[g] for g in got if LAYER_WORDS[g] not in have]
    return sorted(out.items())


def apply(context, materials, objects=None, outdated='APPLY', faces=None):
    """Apply in one go (apply_steps run to its end). Returns the reports."""
    return _finish(apply_steps(context, materials, objects, outdated, faces))


def apply_steps(context, materials, objects=None, outdated='APPLY', faces=None, skip=0):
    """Apply for several texture sets as a generator (decision 45): yields (set index, number of sets, material name,
    fraction of this set done, what is being done); returns the reports. A set's error becomes its report. faces
    (light-occlusion journal decision 64): only the pixels of the selected faces (apply_set_steps). skip (bake-panel
    journal decision 40): the first sets (a set: a texture set's layer) already written before a Pause."""
    reports = []
    n = len(materials)
    kinds = apply_kinds(context.scene)
    # decision 110: a set of Skip-AO-Bake objects only (decision 112) takes the material channels alone, and (bake
    # panel decision 25) its curvature
    no_ao = ('ao', 'lo', 'gi') if core.LAYER_LAYOUTS else ('ao', 'curv', 'lo', 'gi')
    jobs = [(m, k) for m in materials for k in kinds
            if not (k in no_ao and (store._state['sets'].get(m.name) or {}).get('channels_only'))]
    n = len(jobs)
    ctx_cache = {}  # decision 82: a master's copy_context once for a texture set's channels
    for i, (material, kind) in enumerate(jobs):
        if i < skip:
            continue
        # decision 60: All Objects Sharing the Material writes the whole set (objects None)
        objs = None if set_write(context.scene, getattr(material, 'fss_ao_apply', None)) == 'ALL' else objects
        gen = apply_set_steps(context, material, objs, kind=kind, ctx_cache=ctx_cache, outdated=outdated,
                              faces=faces)
        try:
            while True:
                try:
                    phase, done, total, name = next(gen)
                except StopIteration as stop:
                    reports.append(stop.value)
                    break
                if phase == 'master':
                    frac, what = 0.9 * done / max(total, 1), f'Master {int(done) + 1} of {total}: {name}'
                else:
                    frac, what = 0.9 + 0.1 * done / max(total, 1), f'Writing {name}'
                yield i, n, material.name, frac, what
        except Exception as exc:  # the set's error is its report; the other sets are applied
            reports.append(dict(material=material.name, error=f'{type(exc).__name__}: {exc}'
                                if not isinstance(exc, (ValueError, OSError)) else str(exc)))
        finally:
            gen.close()  # on Cancel: the set's master and its .tmp file closed and removed now
            clear_packed(store.bake_folder())  # decision 63: a packed texture's working file
    return reports


def _object_uv_box_ok(master, uvpx, sel):
    """Decision 107: None when the master is not an Object UV one or its UVs equal the object's now (Apply then
    averages each texel's block), else why it is copied face by face instead."""
    ouv = (master.get('meta') or {}).get('object_uv')
    if not ouv:
        return None
    sel = np.asarray(sel, bool) & (np.asarray(master['island']) >= 0)  # degenerate triangles have no island
    now = (np.asarray(uvpx, np.float64) * float(ouv['scale']) - core.object_uv_offsets(master)[:, None, :])[sel]
    was = np.asarray(master['muv'], np.float64)[sel]
    if now.shape != was.shape or (len(now) and float(np.abs(now - was).max()) > 1e-3):
        return 'Object UV master baked for other UVs or another texture size: copied face by face (re-bake)'
    return None


def report_lines(rep):
    if rep.get('error'):
        return [f"{rep['material']}: {rep['error']}"]
    chan = rep.get('kind') in core.CHANNEL_KINDS or rep.get('kind') == 'normal'
    what = f" {core.CHANNEL_NAMES.get(rep['kind'], 'Normal')}" if chan else ''
    lines = [f"{rep['material']}{what}: {os.path.basename(rep['path'])} {rep['size'][0]} x {rep['size'][1]}, "
             f"{len(rep['copied'])} copied, {rep['written_px']} px, {rep['seconds']} s"]
    if rep['white']:
        word = 'kept' if chan else 'flat' if rep.get('kind') == 'curv' else 'white'
        lines.append(f"  {word} (no up-to-date master): "
                     + ', '.join(f'{n} ({why})' for n, why, _f in rep['white']))
    if rep.get('mesh_changed'):
        lines.append('  mesh changed since its bake, applied anyway: ' + ', '.join(rep['mesh_changed']))
    if rep.get('kept_outdated'):  # light-occlusion journal decision 57
        lines.append('  mesh changed since its bake, skipped: ' + ', '.join(rep['kept_outdated']))
    if rep.get('shape_changed'):  # bake decision 117
        lines.append('  shape changed since its bake (the same triangles), re-bake recommended: '
                     + ', '.join(rep['shape_changed']))
    if rep['outdated']:
        lines.append('  surroundings changed, re-bake recommended: ' + ', '.join(rep['outdated']))
    for name, k, n, share, need in rep.get('narrow', ()):
        lines.append(f"  {name}: curvature width under {CURV_MIN_PX:g} px on {k} of {n} islands ({share:.0%} of its "
                     f"area); {need * 1000:.2g} mm would reach {CURV_MIN_PX:g} px on all")
    if rep['faces_under_4x']:
        lines.append(f"  {rep['faces_under_4x']} of {rep['faces']} faces: master under 4 x their density")
    if rep.get('object_uv'):  # decision 107
        lines.append('  Object UV masters, each texel the mean of its master pixels: ' + ', '.join(rep['object_uv']))
    if rep.get('strength') is not None:  # decision 106
        lines.append(f"  strength {rep['strength']:g}: the darkening scaled toward white")
    if rep.get('soften_mm') is not None:
        lines.append(f"  sharp edges softened ({rep['soften_mm']:g} mm, at least a texel): {rep['softened_px']} px")
    occ = rep.get('occlusion')
    if occ:  # light-occlusion journal decision 39
        lines.append(f"  occlusion {occ['name']} (M Level {occ['level']:g}, M Contrast {occ['contrast']:g}, M Pivot "
                     f"{occ['pivot']:g}, B {occ['base']:g}): {occ['px']} px with the LO, {occ['ao_alone_px']} px "
                     f"the AO alone")
        if occ['lo_missing']:
            lines.append('  no LO, the AO alone: ' + ', '.join(f'{n} ({why})' for n, why in occ['lo_missing']))
        if occ['lo_stale']:
            lines.append('  LO: mesh changed since its bake, applied anyway: ' + ', '.join(occ['lo_stale']))
        if occ.get('lo_shape'):  # bake decision 117
            lines.append('  LO: shape changed since its bake (the same triangles), re-bake recommended: '
                         + ', '.join(occ['lo_shape']))
        if occ['lo_flat']:
            lines.append('  LO flattened to its mean (Flatten LO): ' + ', '.join(occ['lo_flat']))
        if occ.get('lo_white'):  # decision 49
            lines.append('  the AO alone (Flatten LO White): ' + ', '.join(occ['lo_white']))
    dit = rep.get('dither')
    if dit:  # occlusion-dither journal decision 1
        lines.append(f"  dither: {dit['band']} of {dit['texels']} px in bands, {dit['levels']} px moved a level")
    lines += [f'  {w}' for w in rep['warnings']]
    return lines


# ---------------------------------------------------------------------------------------------------------------------
# Fetch (decisions 93, 94): a master read at every face corner into the mesh's colour attribute (the masters only read)
# ---------------------------------------------------------------------------------------------------------------------

# bake-panel redesign hand-off 3b (decisions 14, 15, 24): LO into its component (lo_comp, red unless chosen), GI into
# the colour, each on its own (they share the attribute)
FETCH = {'ALBEDO': ('albedo',), 'ORM': ('ao', 'rough', 'metal'), 'EMIS': ('emis',), 'LO': ('lo',), 'GI': ('gi',)}
FETCH_NAMES = {'ALBEDO': 'Albedo', 'ORM': 'ORM', 'EMIS': 'Emis', 'LO': 'LO', 'GI': 'GI'}
FETCH_COLS = {'ao': (0,), 'rough': (1,), 'metal': (2,), 'albedo': (0, 1, 2), 'emis': (0, 1, 2), 'lo': (0,),
              'gi': (0, 1, 2)}
FETCH_WORDS = dict(store.core.CHANNEL_NAMES, ao='AO', lo='LO', gi='GI')


def fetch_cols(scene, obj, group):
    """The colour attribute's components a group goes into: LO its object's component (hand-off 3b), else
    FETCH_COLS."""
    if group == 'lo':
        return ('RGBA'.index(str(store.values.resolve(scene, 'lo_comp', obj))),)
    return FETCH_COLS[group]
FETCH_ATTR = 'FSS_Bake'  # decision 94: the second attribute added beside a mesh's only one
FETCH_RADIUS = 4  # px: a corner whose four nearest texels are none of its triangle's looks this far for one


def fetch_grade(item, group):
    """The grade of a master's group for Fetch: the AO's (item['grade']) or a channel's (ch_grades); LO and GI their
    baked layers' own (lo_base, hand-off 3b)."""
    if group == 'ao':
        return item.get('grade', 'MISSING')
    if group in core.LO_GROUPS:
        return (item.get('lo_base') or {}).get(group, 'MISSING')
    return (item.get('ch_grades') or {}).get(group, 'MISSING')


def fetch_ready(item, what):
    """Decision 93: the groups of `what` the master of this item has (a master not missing; a mesh change is said when
    fetching)."""
    return [g for g in FETCH[what] if fetch_grade(item, g) != 'MISSING']


def corner_values(folder, stem, group):
    """Decision 94: each master triangle's three corners' value of a group, (T, 3, C) linear 0..1 (albedo and
    emissive decoded from sRGB, as Apply decodes them), NaN where none was found: bilinear at the corner's master
    position over the four nearest texels that are the triangle's own baked ones (its face in the .ao.map, filled;
    never a neighbour's island), renormalized; with none of them, the nearest own texel within FETCH_RADIUS px.
    Returns (values, tri_src, fallbacks). The images are read whole."""
    kinds = core.CHANNEL_KINDS.get(group) or core.LO_KINDS.get(group) or ('ao',)  # hand-off 3b: LO and GI too
    m = core.load_master(folder, stem, kind=kinds[0])
    if m is None:
        return None, None, 0
    imgs = [m['image']] + [core.read_image(core.master_paths(folder, stem, k)[0]) for k in kinds[1:]]
    H, W = m['H'], m['W']
    own = np.where(m['filled'], m['face_map'], -1)
    muv = np.asarray(m['muv'], np.float64)
    T = len(muv)
    P = muv.reshape(-1, 2) - 0.5
    t = np.repeat(np.arange(T), 3)
    x0, y0 = np.floor(P[:, 0]).astype(np.int64), np.floor(P[:, 1]).astype(np.int64)
    fx, fy = P[:, 0] - x0, P[:, 1] - y0
    C = len(kinds)
    acc = np.zeros((len(P), C))
    wsum = np.zeros(len(P))
    for dx in (0, 1):
        for dy in (0, 1):
            xi, yi = x0 + dx, y0 + dy
            inside = (xi >= 0) & (xi < W) & (yi >= 0) & (yi < H)
            xc, yc = np.clip(xi, 0, W - 1), np.clip(yi, 0, H - 1)
            ok = inside & (own[yc, xc] == t)
            w = (fx if dx else 1.0 - fx) * (fy if dy else 1.0 - fy) * ok
            wsum += w
            for c, img in enumerate(imgs):
                acc[:, c] += w * img[yc, xc]
    vals = np.full((len(P), C), np.nan)
    good = wsum > 1e-12
    vals[good] = acc[good] / wsum[good, None] / 65535.0
    fallbacks = 0
    for i in np.nonzero(~good)[0]:  # the nearest of the triangle's own texels
        cx, cy = int(round(P[i, 0])), int(round(P[i, 1]))
        xa, xb = max(0, cx - FETCH_RADIUS), min(W, cx + FETCH_RADIUS + 1)
        ya, yb = max(0, cy - FETCH_RADIUS), min(H, cy + FETCH_RADIUS + 1)
        yy, xx = np.nonzero(own[ya:yb, xa:xb] == t[i])
        if not len(yy):
            continue
        k = int(np.argmin((xx + xa - P[i, 0]) ** 2 + (yy + ya - P[i, 1]) ** 2))
        vals[i] = [img[yy[k] + ya, xx[k] + xa] / 65535.0 for img in imgs]
        fallbacks += 1
    if group in ('albedo', 'emis'):
        vals = np.where(np.isnan(vals), vals, core.srgb_decode(np.nan_to_num(vals)))
    return vals.reshape(T, 3, C), np.asarray(m['tri_src'], np.int64), fallbacks


def _target_attribute(me, read):
    """Decisions 91, 94: (attribute, added, why) the Fetch writes: the second colour attribute (read SECOND; beside an
    only one, FSS_Bake added after it, white, corner, not active, not render) or the active one; None and why
    without (a first attribute is never made)."""
    ca = me.color_attributes
    if read == 'ACTIVE':
        a = ca.active_color
        return (a, False, '') if a is not None else (None, False, 'no colour attribute')
    if len(ca) == 0:
        return None, False, 'no colour attribute'
    if len(ca) >= 2:
        return ca[1], False, ''
    active, render = ca.active_color.name if ca.active_color else None, ca.default_color_name
    a = ca.new(FETCH_ATTR, 'FLOAT_COLOR', 'CORNER')
    name = a.name
    a.data.foreach_set('color', np.ones(len(a.data) * 4, np.float32))
    if active:
        ca.active_color = ca[active]
    if render:
        ca.default_color_name = render
    return ca[name], True, ''


def _corner_float(obj, attr):
    """Decision 94: a point-domain or byte attribute converted to a corner float colour attribute of the same name
    (its values kept), by Blender's Convert Color Attribute on it made active for the call; the active and render
    attributes as they were. Returns the attribute."""
    me = obj.data
    ca = me.color_attributes
    name = attr.name
    active, render = ca.active_color.name if ca.active_color else None, ca.default_color_name
    ca.active_color = attr
    with bpy.context.temp_override(object=obj, active_object=obj, selected_objects=[obj]):
        bpy.ops.geometry.color_attribute_convert(domain='CORNER', data_type='FLOAT_COLOR')
    if active and active in ca:
        ca.active_color = ca[active]
    if render and render in ca:
        ca.default_color_name = render
    return ca[name]


def fetch_vertex_color(context, objects, what, read='SECOND'):
    """Decisions 93, 94: for the selected mesh objects, the masters of `what` (ALBEDO, ORM: the AO in red, roughness in
    green, metal in blue, EMIS) read at every face corner of the faces they cover and written into the colour
    attribute `read` names; components without a master, and corners of faces without one, keep their values; alpha
    1 where written. A shared mesh is written once. Returns the report: per object a line, and the skipped ones with
    why. The masters are only read."""
    folder = store.bake_folder()
    items, by_object = store._state['items'], store._state['by_object']
    dg = context.evaluated_depsgraph_get()
    lines, done_meshes, written = [], {}, 0
    for obj in sorted((o for o in objects if o.type == 'MESH'), key=lambda o: o.name):
        stem = by_object.get(obj.name)
        item = items.get(stem) if stem else None
        if item is None:
            lines.append(f'{obj.name}: no master')
            continue
        groups = fetch_ready(item, what)
        if not groups:
            lines.append(f'{obj.name}: no {FETCH_NAMES[what]} master')
            continue
        me = obj.data
        if me.name in done_meshes:
            lines.append(f'{obj.name}: its mesh {me.name} written with {done_meshes[me.name]}')
            continue
        stale = [g for g in groups if fetch_grade(item, g) == 'MESH']
        groups = [g for g in groups if g not in stale]
        notes = [f"{', '.join(FETCH_WORDS[g] for g in stale)} skipped (mesh changed since "
                 f"its bake)"] if stale else []
        if not groups:
            lines.append(f'{obj.name}: ' + '; '.join(notes))
            continue
        ev_me = obj.evaluated_get(dg).data
        lv = np.empty(len(me.loops), np.int64)
        me.loops.foreach_get('vertex_index', lv)
        if len(ev_me.loops) != len(me.loops):
            lines.append(f'{obj.name}: its modifiers change the mesh')
            continue
        ev_lv = np.empty(len(ev_me.loops), np.int64)
        ev_me.loops.foreach_get('vertex_index', ev_lv)
        if not np.array_equal(lv, ev_lv):
            lines.append(f'{obj.name}: its modifiers change the mesh')
            continue
        ev = core.evaluated_triangles(obj, dg, [])
        target, added, why = _target_attribute(me, read)
        if target is None:
            lines.append(f'{obj.name}: {why}')
            continue
        converted = target.domain != 'CORNER' or target.data_type != 'FLOAT_COLOR'
        was = f'{target.data_type.lower()} {target.domain.lower()}'
        if converted:
            target = _corner_float(obj, target)
            notes.append(f'{target.name} converted from {was} to float corner')
        if added:
            notes.append(f'{target.name} added as the second colour attribute')
        cols = np.empty(len(me.loops) * 4, np.float32)
        target.data.foreach_get('color', cols)
        cols = cols.reshape(-1, 4)
        got_any = np.zeros(len(me.loops), bool)
        fb = 0
        entry = (store.read_index(folder).get('masters') or {}).get(stem)
        for g in groups:
            aid = None if g in core.LO_GROUPS else store.core.layer_source(folder, stem, entry, g)[0]  # decision 57
            vals, tri_src, fallbacks = corner_values(folder, store.core.layout_stem(stem, aid), g)
            if vals is None:
                notes.append(f"{FETCH_WORDS[g]} skipped (its master files are missing)")
                continue
            if len(tri_src) and int(tri_src.max()) >= len(ev['loops']):
                notes.append(f"{FETCH_WORDS[g]} skipped (fewer triangles than baked)")
                continue
            fb += fallbacks
            loops = ev['loops'][tri_src].ravel()
            v = vals.reshape(-1, vals.shape[2])
            ok = ~np.isnan(v[:, 0])
            n = len(me.loops)
            cnt = np.bincount(loops[ok], minlength=n)
            for c, col in enumerate(fetch_cols(context.scene, obj, g)):
                s = np.bincount(loops[ok], weights=v[ok, c], minlength=n)
                has = cnt > 0
                cols[has, col] = s[has] / cnt[has]  # a corner of several triangles of one polygon: the mean
            got_any |= cnt > 0
        if not got_any.any():
            lines.append(f'{obj.name}: nothing written' + (f" ({'; '.join(notes)})" if notes else ''))
            continue
        cols[got_any, 3] = 1.0
        target.data.foreach_set('color', cols.ravel())
        me.update()
        corners = int(got_any.sum())
        written += corners
        done_meshes[me.name] = obj.name
        names = ', '.join(FETCH_WORDS[g] for g in groups)
        lines.append(f'{obj.name}: {corners} corners of {target.name} ({names})'
                     + (f', {fb} read from the nearest texel' if fb else '')
                     + (f"; {'; '.join(notes)}" if notes else ''))
    return dict(lines=lines, corners=written, meshes=sorted(done_meshes))
