"""Dither alpha mode in the export: a Dither material is written with a valid core alphaMode (OPAQUE, as Asobo's SDK
samples and 3ds Max exporter do) plus ASOBO_material_alphamode_dither (FSS patch over Asobo 8.4.2,
`gltf_exporter_patches.msfs_dither_to_extension`), checked through the multi-exporter (MSFS 2024; a plain File > Export
for MSFS 2024 writes no MSFS extensions) and File > Export for MSFS 2020; Mask and Blend are unchanged; with the patch
off, both simulators write "DITHER" (the bug).

To run:
G:\\e-jets-e2\\tools\\blender\\blender.exe -b --factory-startup --python tests/test_alpha_dither.py
"""

import json
import shutil
import sys
from pathlib import Path

import addon_utils
import bpy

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

from io_scene_gltf2_msfs_fss.io.com.extensions.material.asobo_material_alphamode_dither import (  # noqa: E402
    AsoboAlphaModeDither,
)
from io_scene_gltf2_msfs_fss._msfs2020.com.msfs_material_props import (  # noqa: E402
    AsoboAlphaModeDither as Dither2020,
)
from io_scene_gltf2_msfs_fss.io.exp import export_settings, gltf_exporter_patches  # noqa: E402

SCRATCH_DIR = REPO_ROOT / 'tests' / '_work' / 'alpha_dither_scratch'
DITHER_EXT = 'ASOBO_material_alphamode_dither'
VALID = {'OPAQUE', 'MASK', 'BLEND'}

# material name, material type, alpha mode
MATERIALS = (('Fur', 'msfs_hair', 'DITHER'), ('Std', 'msfs_standard', 'DITHER'),
             ('Masked', 'msfs_hair', 'MASK'), ('Blended', 'msfs_hair', 'BLEND'))


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print('PASS:', message)


def image(name, pixel, colorspace):
    path = SCRATCH_DIR / 'tex' / f'{name}.png'
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        im = bpy.data.images.new(name, 8, 8, alpha=True)
        im.pixels = list(pixel) * 64
        im.filepath_raw = str(path)
        im.file_format = 'PNG'
        im.save()
        bpy.data.images.remove(im)
    im = bpy.data.images.load(str(path), check_existing=True)
    im.colorspace_settings.name = colorspace
    return im


def build(target):
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.context.scene.msfs_fss_export_target = target
    objects = []
    for i, (name, material_type, alpha) in enumerate(MATERIALS):
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=2, y_subdivisions=2, size=1, location=(i * 2, 0, 0))
        obj = bpy.context.active_object
        obj.name = name.upper()
        material = bpy.data.materials.new(name)
        material.msfs_material_type = material_type
        material.msfs_base_color_texture = image('albd', (0.4, 0.4, 0.4, 0.5), 'sRGB')
        material.msfs_alpha_mode = alpha
        obj.data.materials.append(material)
        objects.append(obj)
    return objects


def read_materials(path):
    gltf = json.loads(path.read_text(encoding='utf8'))
    return {m['name']: m for m in gltf['materials']}


def export_multi(out_dir):
    objects = build('MSFS2024')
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
    collection = bpy.data.collections.new('FSS_EXPORT_MSFS2024')
    for obj in objects:
        collection.objects.link(obj)
    scene.collection.children.link(collection)
    for existing in scene.msfs_multi_exporter_presets:
        existing.enabled = False
    preset = scene.msfs_multi_exporter_presets.add()
    preset.preset_name = 'dither'
    preset.folder_path = str(out_dir)
    preset.enabled = True
    layer = preset.layers.add()
    layer.collection = collection
    layer.enabled = True
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True)
    bpy.ops.msfs2024.multi_export_gltf(export_mode='PRESETS')
    return read_materials(next(out_dir.glob('*.gltf')))


def export_plain(out_dir, target):
    build(target)
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True)
    bpy.ops.export_scene.gltf(filepath=str(out_dir / 'dither.gltf'), export_format='GLTF_SEPARATE', use_visible=True,
                              export_image_format='AUTO')
    return read_materials(out_dir / 'dither.gltf')


def check_materials(materials, label):
    modes = {name: materials[name].get('alphaMode', 'OPAQUE') for name, _type, _alpha in MATERIALS}
    print(label, 'alphaMode:', modes, 'dither ext:',
          {name: DITHER_EXT in materials[name].get('extensions', {}) for name, _t, _a in MATERIALS})
    check(all(mode in VALID for mode in modes.values()), f'{label}: every core alphaMode is a glTF value {modes}')
    for name, _type, alpha in MATERIALS:
        ext = materials[name].get('extensions', {}).get(DITHER_EXT)
        if alpha == 'DITHER':
            check(modes[name] == 'OPAQUE', f'{label}: {name} (Dither) has core alphaMode OPAQUE')
            check(ext == {'enabled': True}, f'{label}: {name} (Dither) carries {DITHER_EXT}')
        else:
            check(modes[name] == alpha, f'{label}: {name} keeps alphaMode {alpha}')
            check(ext is None, f'{label}: {name} has no dither extension')
    check(materials['Masked'].get('alphaCutoff', 0.5) == 0.5, f'{label}: Mask keeps its alphaCutoff 0.5')


def test_patch_installed():
    check(gltf_exporter_patches._original_dither_to_extension is not None
          and AsoboAlphaModeDither.to_extension is gltf_exporter_patches.msfs_dither_to_extension,
          'the dither patch is installed at register')
    check(gltf_exporter_patches._original_dither_to_extension_2020 is not None
          and Dither2020.to_extension is gltf_exporter_patches.msfs2020_dither_to_extension,
          'the MSFS 2020 dither patch is installed at register')


def test_multi_exporter():
    check_materials(export_multi(SCRATCH_DIR / 'multi'), 'multi-exporter')


def test_plain_export_2020():
    check_materials(export_plain(SCRATCH_DIR / 'plain2020', 'MSFS2020'), 'File > Export MSFS 2020')


def test_without_patch_shows_bug():
    patched = AsoboAlphaModeDither.to_extension
    AsoboAlphaModeDither.to_extension = staticmethod(gltf_exporter_patches._original_dither_to_extension)
    try:
        materials = export_multi(SCRATCH_DIR / 'multi_unpatched')
    finally:
        AsoboAlphaModeDither.to_extension = staticmethod(patched)
    found = materials['Fur'].get('alphaMode')
    check(found == 'DITHER', f'without the patch the multi-exporter writes alphaMode {found!r} (the bug)')
    patched = Dither2020.to_extension
    Dither2020.to_extension = staticmethod(gltf_exporter_patches._original_dither_to_extension_2020)
    try:
        materials = export_plain(SCRATCH_DIR / 'plain2020_unpatched', 'MSFS2020')
    finally:
        Dither2020.to_extension = staticmethod(patched)
    found = materials['Fur'].get('alphaMode')
    check(found == 'DITHER', f'without the patch the MSFS 2020 export writes alphaMode {found!r} (the bug)')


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
            print('FAIL:', test.__name__)
    print(f'{len(tests) - failed} passed, {failed} failed')
    sys.exit(1 if failed else 0)


main()
