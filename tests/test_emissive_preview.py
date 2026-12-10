"""Emissive Preview (fss_blender_tools/emissive_preview.py): with Preview on, Brightness x each material's own slider
changes only the Emissive Scale node of the emissive materials (emissive texture or colour), never an MSFS property;
Preview off shows the real values; the list shows only the emissive materials; the material's own slider is saved and
never reaches the glTF extras; an export writes the same glTF with the
preview on as with it off; a saved file holds the real values; opening a file resets the slider and the nodes.

To run:
G:\\e-jets-e2\\tools\\blender\\blender.exe -b --factory-startup --python tests/test_emissive_preview.py
"""

import json
import math
import shutil
import struct
import sys
import zlib
from pathlib import Path
from types import SimpleNamespace

import addon_utils
import bpy

REPO_ROOT = Path(__file__).resolve().parents[1]
ADDONS = ('io_scene_gltf2_msfs_fss', 'fss_blender_tools')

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
import fss_blender_tools  # noqa: E402,F401
from fss_blender_tools import emissive_preview as ep  # noqa: E402

for name in ADDONS:
    addon_utils.enable(name, default_set=True)
    assert Path(sys.modules[name].__file__).resolve().is_relative_to(REPO_ROOT), sys.modules[name].__file__

WORK = REPO_ROOT / 'tests' / '_work' / 'emissive_preview_scratch'


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print('PASS:', message)


def write_png(path):
    raw = b''.join(b'\x00' + bytes([200] * 24) for _y in range(8))

    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 8, 8, 8, 2, 0, 0, 0))
                           + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def material(name, texture=None, color=None, scale=None):
    mat = bpy.data.materials.new(name)
    mat.msfs_material_type = 'msfs_standard'
    if texture:
        mat.msfs_emissive_texture = bpy.data.images.load(str(texture))
    if color:
        mat.msfs_emissive_factor = color
    if scale is not None:
        mat.msfs_emissive_scale = scale
    return mat


def plane(name, mat, x):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(x, 0, 0), (x + 1, 0, 0), (x + 1, 1, 0), (x, 1, 0)], [], [(0, 1, 2, 3)])
    mesh.uv_layers.new()
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)


def node(mat):
    return mat.node_tree.nodes[ep.SCALE_NODE].outputs[0].default_value


def props(mat):
    return tuple(mat.msfs_emissive_factor), mat.msfs_emissive_scale


def export(path):
    bpy.ops.export_scene.gltf(filepath=str(path), export_format='GLTF_SEPARATE', export_extras=True)
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    return sorted(json.dumps(m, sort_keys=True) for m in data.get('materials', []))


def main():
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    write_png(WORK / 'emit.png')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for name in ADDONS:
        addon_utils.enable(name, default_set=True)
    wm = bpy.context.window_manager

    tex = material('TEX', texture=WORK / 'emit.png', scale=500.0)
    col = material('COL', color=(1.0, 0.5, 0.0), scale=2000.0)
    off = material('OFF')
    for i, mat in enumerate((tex, col, off)):
        plane(mat.name, mat, i * 2)
    check(ep.is_emissive(tex) and ep.is_emissive(col) and not ep.is_emissive(off),
          'emissive: a texture or a colour; neither is not')
    real = {m.name: node(m) for m in (tex, col, off)}
    check(math.isclose(real['TEX'], math.log(500 * 0.005 + 1), rel_tol=1e-6),
          f'node_value mirrors the exporter add-on ({real["TEX"]})')
    before_props = {m.name: props(m) for m in (tex, col, off)}
    baseline = export(WORK / 'baseline.gltf')
    check(len(baseline) == 3, 'baseline export has three materials')

    wm.fss_emissive_preview = 4.0
    check(node(tex) == real['TEX'], 'Brightness alone shows nothing while Preview is off')
    wm.fss_emissive_preview_on = True
    check(math.isclose(node(tex), real['TEX'] * 4, rel_tol=1e-6) and math.isclose(node(col), real['COL'] * 4,
                                                                                   rel_tol=1e-6),
          'Preview on: Brightness multiplies the node of both emissive materials')
    check(node(off) == real['OFF'], 'a material that is not emissive is untouched')
    check(ep._state['materials'] == 2, 'two materials previewed')
    col.fss_emissive_preview = 0.5
    check(math.isclose(node(col), real['COL'] * 2, rel_tol=1e-6) and math.isclose(node(tex), real['TEX'] * 4,
                                                                                  rel_tol=1e-6),
          "the material's own slider multiplies Brightness for that material only")
    check({m.name: props(m) for m in (tex, col, off)} == before_props, 'no MSFS material property changes')
    ul = SimpleNamespace(filter_name='', use_filter_invert=False, use_filter_sort_alpha=False,
                         bitflag_filter_item=1 << 30)
    flags, _order = ep.FSS_UL_EmissivePreview.filter_items(ul, bpy.context, bpy.data, 'materials')
    listed = {m.name for m, f in zip(bpy.data.materials, flags) if f}
    check(listed == {'TEX', 'COL'}, f'the list shows only the emissive materials {listed}')
    wm.fss_emissive_preview_on = False
    check(node(tex) == real['TEX'] and node(col) == real['COL'], 'Preview off: the real values')
    wm.fss_emissive_preview_on = True

    previewed = export(WORK / 'previewed.gltf')
    check(previewed == baseline, 'the export with the preview on writes the same materials as without it')
    check(node(tex) == real['TEX'], 'the export put the real values back (no timer in a background Blender)')
    ep._after_export()
    check(math.isclose(node(tex), real['TEX'] * 4, rel_tol=1e-6), 'after the export the preview returns')
    # Not circular: the plain glTF export reads the emission strength from the node, so without the guard the
    # preview would reach the file
    guard = ep.before_export
    ep.before_export = lambda: None
    try:
        unguarded = export(WORK / 'unguarded.gltf')
    finally:
        ep.before_export = guard
    check(unguarded != baseline, 'without the export guard the preview would reach the glTF')
    check('fss_emissive_preview' not in (WORK / 'previewed.gltf').read_text(encoding='utf-8'),
          "the material's own slider is not written to the glTF extras")

    blend = WORK / 'scene.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))
    check(math.isclose(node(tex), real['TEX'] * 4, rel_tol=1e-6), 'after saving the preview is still shown')
    bpy.app.handlers.load_post.remove(ep._load_post)
    try:
        bpy.ops.wm.open_mainfile(filepath=str(blend))
        saved = bpy.data.materials['TEX']
        check(math.isclose(node(saved), real['TEX'], rel_tol=1e-6), 'the saved file holds the real value')
        saved.node_tree.nodes[ep.SCALE_NODE].outputs[0].default_value = 9.0  # as a file saved with a preview
    finally:
        bpy.app.handlers.load_post.append(ep._load_post)
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))
    bpy.context.window_manager.fss_emissive_preview = 3.0
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    check(bpy.context.window_manager.fss_emissive_preview == 1.0 and not bpy.context.window_manager.fss_emissive_preview_on,
          'opening a file: Preview off, Brightness 1')
    check(math.isclose(bpy.data.materials['COL'].fss_emissive_preview, 0.5),
          "the material's own slider is saved with the file")
    check(math.isclose(node(bpy.data.materials['TEX']), real['TEX'], rel_tol=1e-6),
          'opening a file puts the real values on the nodes')

    bpy.context.window_manager.fss_emissive_preview_on = True
    bpy.context.window_manager.fss_emissive_preview = 2.0
    check(math.isclose(node(bpy.data.materials['COL']), real['COL'], rel_tol=1e-6),
          'Brightness 2 x the saved 0.5 of COL: its real value')
    check(bpy.ops.fss.emissive_preview_reset() == {'FINISHED'}, 'Reset runs')
    check(math.isclose(node(bpy.data.materials['TEX']), real['TEX'], rel_tol=1e-6)
          and bpy.context.window_manager.fss_emissive_preview == 1.0
          and bpy.data.materials['COL'].fss_emissive_preview == 1.0,
          'Reset sets Brightness and every material slider to 1')

    # Bloom
    scene = bpy.context.scene
    own = bpy.data.node_groups.new('Artist Compositor', 'CompositorNodeTree')
    scene.compositing_node_group = own
    check(bpy.ops.fss.bloom() == {'FINISHED'}, 'Bloom on runs')
    glare = ep.glare_node(scene)
    check(glare is not None and glare.inputs['Type'].default_value == 'Bloom', 'Bloom on: a Glare node of type Bloom')
    group = scene.compositing_node_group
    links = {(l.from_node.bl_idname, l.to_node.bl_idname) for l in group.links}
    check(links == {('CompositorNodeRLayers', 'CompositorNodeGlare'), ('CompositorNodeGlare', 'NodeGroupOutput')},
          f'Render Layers > Glare > Group Output {links}')
    check(scene[ep.PREVIOUS_KEY] == 'Artist Compositor', 'the previous compositor is remembered')
    bloomed = export(WORK / 'bloom.gltf')
    data = json.loads((WORK / 'bloom.gltf').read_text(encoding='utf-8'))
    check(bloomed == baseline and 'fss_bloom_previous' not in json.dumps(data.get('scenes', [])),
          'the export with Bloom on writes the same materials and no fss_ scene extra')
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    check(ep.glare_node(scene) is not None, 'Bloom is saved with the file')
    check(bpy.ops.fss.bloom() == {'FINISHED'}, 'Bloom off runs')
    check(ep.glare_node(scene) is None and scene.compositing_node_group is not None
          and scene.compositing_node_group.name == 'Artist Compositor' and ep.PREVIOUS_KEY not in scene,
          'Bloom off puts the previous compositor back')
    check(not scene.compositing_node_group.use_fake_user and 'fss_bloom_fake_user' not in scene.compositing_node_group,
          'the fake user of the previous compositor is removed again')
    bpy.ops.fss.bloom()
    count = sum(1 for g in bpy.data.node_groups if g.get('fss_bloom'))
    check(ep.glare_node(scene) is not None and count == 1, f'Bloom on again reuses its group ({count})')
    print('ALL PASSED')


main()
