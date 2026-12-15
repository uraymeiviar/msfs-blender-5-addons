"""Textures packed in the .blend (bake-panel redesign journal 20261209.bake-panel-redesign.md, decision 63): a texture
slot's texture is the one Blender shows, packed or a file. The same jobs on the same textures, once as files and once
packed, must give the same bytes:

1. To Master from Texture Slot of every layer with a slot (AO, Albedo, Roughness, Metal, Emissive, Normal), on objects
   of two texture sets: every master image byte for byte, with another texture lying at one packed texture's path and
   no file at the other's;
2. From Master into the Texture Set of the same layers: the packed PNG byte for byte the file's, the file at its path
   untouched, the image's pixels the new ones, the backup the texture before, no working file left;
3. the packed texture after Save and reopening;
4. refused with the reason: a packed image with unsaved painting; a file that is missing (not packed) as before;
5. the panel's row names the packed texture.

test_bake_paths' scene in tests/_work/packed_textures/.

    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b
        --factory-startup --python tests\\test_packed_textures.py
"""
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_bake_paths as bp  # noqa: E402  (the deployed add-ons purged, this repository's enabled)
import test_bake_panel as tp  # noqa: E402  (tab_draw)
from test_bake_paths import bpy, np, store, tb  # noqa: E402

ao_bake = sys.modules['fss_blender_tools.ao_bake']
apply_mod = sys.modules['fss_blender_tools.ao_bake_apply']
bp.WORK = tb.REPO_ROOT / 'tests' / '_work' / 'packed_textures'
bp.BLEND, bp.FOLDER, bp.OUT = bp.WORK / 'packed.blend', bp.WORK / 'packed.bake', bp.WORK / 'out'
LAYERS = {'AO': 'ao', 'ALBEDO': 'albedo', 'ROUGH': 'rough', 'METAL': 'metal', 'EMIS': 'emis', 'NORMAL': 'normal'}
NAMES = list('ABC')  # A has a face of SET_B (T2)


SLOTS = {'orm': 'msfs_occlusion_metallic_roughness_texture', 'albd': 'msfs_base_color_texture',
         'emis': 'msfs_emissive_texture', 'norm': 'msfs_normal_texture'}
SETS = {'SET_A': 'T1', 'SET_B': 'T2'}


def image_of(mat='SET_A', slot='orm'):
    return getattr(bpy.data.materials[mat], SLOTS[slot])


def file_of(mat, slot):
    """Each slot its own texture, as an artist's sets have."""
    return bp.WORK / f'{mat}_{slot}.png'


def pixels(image):
    px = np.empty(image.size[0] * image.size[1] * 4, np.float32)
    image.pixels.foreach_get(px)
    return px


def masters():
    stems = {bp.stem_of(n) for n in NAMES}
    return {p.name: p.read_bytes() for p in sorted(bp.FOLDER.iterdir())
            if p.suffix in ('.jxl', '.map') and any(p.name.startswith(s + '.') for s in stems)}


def run_case(packed):
    """The jobs of 1 and 2: (the masters' images, the texture written, what was seen)."""
    bp.REF['mode'] = None
    bp.build()
    for name, tex in SETS.items():
        mat = bpy.data.materials[name]
        for slot, prop in SLOTS.items():
            shutil.copy2(bp.PATHS[tex], file_of(name, slot))
            setattr(mat, prop, bpy.data.images.load(str(file_of(name, slot))))
        a = mat.fss_ao_apply
        a.target, a.albedo_target, a.emis_target, a.normal_target = 'ORM', 'SLOT', 'SLOT', 'SLOT'
    st = bpy.context.window_manager.fss_bake_panel
    for layer in LAYERS:
        if hasattr(st, f'into_{layer}'):
            setattr(st, f'into_{layer}', 'TEXTURE')
    new = Path(bp.PATHS['T2']).read_bytes()  # what SET_A's slots hold when From Master writes into them
    stale = bp.WORK / 'stale.png'
    tb.write_png(stale, np.full((32, 32, 3), 12345, np.int64))
    if packed:
        for name in SETS:
            for slot in SLOTS:
                image_of(name, slot).pack()
                assert image_of(name, slot).packed_file is not None
                if name == 'SET_A':
                    shutil.copy2(stale, file_of(name, slot))  # another texture at the packed one's path
                else:
                    file_of(name, slot).unlink()  # no file at all
    for layer, g in LAYERS.items():
        for n in NAMES:
            bp.set_source(n, g, 'TEXTURE_SLOT')
            assert store.source_problem(bpy.context.scene, bpy.data.objects[n], g) == '', (layer, n)
        bp.run_tab(NAMES, layer)
    got = masters()
    assert len(got) >= 2 * len(NAMES), sorted(got)
    if packed:
        _props, labels, _ops = tp.tab_draw('METAL', 'TO', ['A'])
        assert 'SET_A_orm.png (packed), SET_B_orm.png (packed)' in labels, labels
        assert not any('not found' in (t or '') for t in labels), labels
    before = {}
    for slot in SLOTS:
        image = image_of(slot=slot)
        if packed:
            image.pack(data=new, data_len=len(new))
            image.buffers_free()
        else:
            file_of('SET_A', slot).write_bytes(new)
            image.reload()
        before[slot] = pixels(image)
    for layer in LAYERS:
        job = bp.run_tab(NAMES, layer, 'FROM')
        said = [ln for ln in job['lines'] if 'packed in the .blend' in ln]
        assert bool(said) == packed, (layer, job['lines'])
    out, after = {}, {}
    for slot in SLOTS:
        image, path = image_of(slot=slot), file_of('SET_A', slot)
        out[slot] = bytes(image.packed_file.data) if packed else path.read_bytes()
        assert out[slot] != new, slot
        after[slot] = pixels(image)
        assert not np.array_equal(before[slot], after[slot]), (slot, 'the image shows the texture before')
        if packed:
            assert path.read_bytes() == stale.read_bytes() and not file_of('SET_B', slot).exists(), slot
            assert not image.is_dirty and Path(bpy.path.abspath(image.filepath)) == path, image.filepath
    if packed:
        assert (bp.FOLDER / 'orm_backup' / 'SET_A_orm.png').read_bytes() == new
        assert (bp.FOLDER / 'normal_backup' / 'SET_A_norm.png').read_bytes() == new
        assert not (bp.FOLDER / apply_mod.PACKED).exists()
        left = list(bp.FOLDER.glob('packed_*'))
        assert not left, left
    return got, out, after


def test_same_as_files():
    t0 = time.time()
    files, f_out, f_px = run_case(False)
    packed, p_out, p_px = run_case(True)
    assert sorted(files) == sorted(packed), set(files) ^ set(packed)
    bad = [k for k in files if files[k] != packed[k]]
    assert not bad, bad
    assert f_out == p_out, {k: (len(f_out[k]), len(p_out[k])) for k in f_out}
    assert all(np.array_equal(f_px[k], p_px[k]) for k in f_px)
    print(f'PASS: test_same_as_files ({time.time() - t0:.1f} s; {len(files)} master images and the {len(p_out)} '
          f'textures written by {len(LAYERS)} layers the same packed as from files)')
    return p_out


def test_refused():
    mat = bpy.data.materials['SET_A']
    assert ao_bake.target_problems(bpy.context, mat, {'ao', 'albedo', 'normal'}) == []
    image = image_of()
    keep = image.pixels[0]
    image.pixels[0] = 1.0 - keep
    assert image.is_dirty
    why = ao_bake.target_problems(bpy.context, mat, {'metal'})
    assert len(why) == 1 and 'unsaved painting' in why[0], why
    image.buffers_free()
    other = bpy.data.images.load(str(bp.WORK / 'stale.png'))
    other.filepath = str(bp.WORK / 'gone.png')
    mat.msfs_occlusion_metallic_roughness_texture = other
    why = store.source_problem(bpy.context.scene, bpy.data.objects['B'], 'metal')
    assert why == 'gone.png not found', why
    assert 'not found' in ao_bake.target_problems(bpy.context, mat, {'metal'})[0]
    mat.msfs_occlusion_metallic_roughness_texture = image
    print('PASS: test_refused (a packed image with unsaved painting; a missing file that is not packed)')


def test_saved(want):
    bpy.ops.wm.save_mainfile()
    bpy.ops.wm.open_mainfile(filepath=str(bp.BLEND))
    assert {s: bytes(image_of(slot=s).packed_file.data) for s in SLOTS} == want
    print('PASS: test_saved (the packed texture as written after Save and reopening)')


if __name__ == '__main__':
    t_all = time.time()
    written = test_same_as_files()
    test_refused()
    test_saved(written)
    print(f'ALL PACKED TEXTURE TESTS PASSED ({time.time() - t_all:.1f} s)')
