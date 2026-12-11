"""AO Bake: the per-pixel work in C++ (apply-native-copy journal, decisions 1 to 6; bake-post-native journal).

lib/ao_copy/windows-x64/fss_ao_copy.dll (source in the repository's native/ao_copy/), loaded with ctypes as the JPEG
XL library is, does the AO Bake's per-pixel work. Decision 6: it is required, with libjxl (its opening of a master
needs it); there is no Python version of its parts. unavailable() says why the AO Bake cannot run (the DLL or libjxl
not loaded): the AO Bake panel shows it, its operators refuse, and the bake's runner fails the job with it.

- Apply's copy (interface version 1): the inside pixels' L x L sub-samples with the raster of their owners and their
  master reads, the padding pixels' reads (inside, padding). The DLL reads the master where ao_bake_core.copy_master
  reads it: a master paged by open_master through its scratch page files, memory-mapped read-only
  (PagedArray.address); a master held whole (load_master, tests) from contiguous arrays, its filled mask and face map
  packed into the .ao.map codes once per master. The caller owns every buffer.
- The opening of a master (interface version 2, apply-native-copy journal Session 4): open_pages() decodes its JPEG XL
  with libjxl's thread runner (the add-on's lib/jxl DLLs, loaded by the DLL from their folder) and inflates its .ao.map,
  into the two tiled page files of ao_bake_core.open_master.
- PNG files (interface version 3, Session 7, decision 4): PngWriter compresses the filtered rows in blocks at fixed byte
  offsets on several threads (the method of pigz), the same bytes for any thread count and any blocking of the rows;
  read_png() reads grey, grey + alpha, RGB and RGBA at 8 or 16 bits with every filter.
- Apply's per-pixel work around the copy (interface version 4, Sessions 10 and 11): the raster of owners (raster_ids:
  ao_bake_core.rasterize_ids and raster_window), the dilation (dilate: dilate_ids), the UV islands (uv_islands) and
  Soften Sharp Edges (soften, with the C++ read).
- The bake's post-processing (interface version 5, bake-post-native journal): compose() is ao_bake_core.compose_block
  for one window (the corner rule, the nearest fill inside the island rectangles, the face map of the core and the
  skirt, the counts) on a team of threads_of(threads) threads; MapWriter writes the .ao.map (zlib's deflate,
  compressed on a thread beside the composition).
- Refresh's scene rule (interface version 6, bake-post-native journal Sessions 4 and 5): SceneRule holds one pass's
  candidates (their bound_box corners, their matrices now and at each pose, who moves, the occluders' rows);
  SceneRule.near() is ao_bake_store's near (the world-box and own-box gaps, the keep test) for many objects in one
  call, SceneRule.moves() its test of motion against an occluder (decision 59) for many pairs; mesh_hash() is
  ao_bake_core.mesh_hash's SHA-1.
- Apply's Occlusion (interface version 10, light-occlusion journal decisions 38 and 39): occlusion() combines a
  target's AO and LO per texel by one of the Preview's two formulas (B x AO + (1 - B) x LO*M, AO x (B + (1 - B) x
  LO*M), M = min(1, Level x (LO / Pivot) ^ Contrast)), the Preview nodes' arithmetic in float64 on the 16-bit values,
  rows split over the threads; texels without an LO value keep the AO.
- To Master from a source (interface version 15, bake panel journal hand-off 3c): Texture() holds a texture file's
  stored values (the PNG reader's uint16 or Blender's float32 pixels), Source() a layer's source (a Custom value, a
  vertex colour's or a UV map's corners, its textures); source_window() writes a window's texels of a master from its
  sources (the barycentric weights, the skirt's through its source triangle, the corners interpolated, the bilinear
  read with Repeat, the component picked, the sRGB encode of a vertex colour, quantized); source_blend() is Blend with
  Master's four methods (decision 19) on rows of 16-bit values.
- The Normal layer (interface version 16, bake panel journal hand-off 6, decisions 42, 43 and 61): NormalSource() is
  a normal layer's source (the corner normals, or a normal map with its UVs and, in tangent space, the corners'
  tangent frames); normal_master() writes every texel of a master's map from it, normal_grow() grows a Cycles bake's
  texels into the rest of the map; normal_write() and normal_read() are the master's float32 RGB lossless JPEG XL;
  normal_apply() writes a texture set's target from its objects' masters in tangent or object space.
- The occlusion dither (interface version 17, occlusion-dither journal hand-off 2): dither() is Apply's Dither of the
  occlusion (the texels of a band of the model of MSFS's conversion moved to the level below or above, an error
  diffusion coarse to fine over the model's mips 0 to 2); dither_model() compares a dithered texture with its raw one
  in that model (tests, the test package).

Each part gives the same result at any thread count; the tests compare them with the values recorded from the Python
code they replaced (tests/data/ao_native_reference.json), so the masters already baked stay valid.
"""

import ctypes
import importlib.util
import os
import sys
from ctypes import POINTER, Structure, byref, c_char_p, c_double, c_float, c_int32, c_int64, c_uint16, c_void_p, c_wchar_p

import numpy as np

LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lib', 'ao_copy', 'windows-x64')
DLL = 'fss_ao_copy.dll'
VERSION = 18  # the interface this module expects (fss_ao_copy_version)
CPUS = os.cpu_count() or 2  # the PC's logical processors
THREADS = max(2, CPUS // 2)  # Threads 0, Auto (apply-native-copy decision 5): half the logical processors, at least 2
MAX_LEVEL = 64  # sub-samples per pixel axis the DLL takes at most (copy_master's kmax is 16)
PAD_KEY = 1 << 20  # FSS_AO_COPY_PAD_KEY: a padding texel's priority key is step x PAD_KEY + sub (decision 118)
ERRORS = {-1: 'bad arguments', -2: 'out of memory', -3: 'internal error', -4: 'file error', -5: 'bad file',
          -6: 'JPEG XL library not loaded', -7: 'a PNG not read by the C++ reader', -8: 'an output buffer too small',
          -9: 'stopped'}
E_UNSUPPORTED = -7
E_SPACE = -8
E_STOPPED = -9
MESSAGE_BYTES = 2048


class MasterStruct(Structure):
    """fss_ao_master (native/ao_copy/fss_ao_copy.h): every field 8 bytes."""
    _fields_ = [('W', c_int64), ('H', c_int64), ('tile', c_int64), ('tiles_x', c_int64), ('image', c_void_p),
                ('code', c_void_p), ('muv', c_void_p), ('island', c_void_p), ('rects', c_void_p),
                ('n_rects', c_int64), ('tri_normal', c_void_p), ('n_tris', c_int64), ('surface_cos', c_double),
                ('surface', c_int64), ('runs', c_void_p), ('run_start', c_void_p), ('n_run_islands', c_int64)]


class SoftenStruct(Structure):
    """fss_ao_soften: the folds of ao_bake_core.soften_context, every field 8 bytes."""
    _fields_ = [('n_edges', c_int64), ('E', c_void_p), ('A', c_void_p), ('B', c_void_p), ('mX', c_void_p),
                ('mY', c_void_p), ('hX', c_void_p), ('hY', c_void_p), ('convex', c_void_p), ('n_tris', c_int64),
                ('start', c_void_p), ('cand', c_void_p), ('Wt', c_void_p), ('n_verts', c_int64), ('pos', c_void_p),
                ('tris', c_void_p), ('surface_cos', c_double)]


# interface version 11 (light-occlusion journal decision 46): the copy of a master in C++ (fss_ao_master.cpp)
HINGE_FN = ctypes.CFUNCTYPE(c_int32, c_void_p, c_int64, c_int64, c_int64, POINTER(c_double))


class CopyMesh(Structure):
    """fss_ao_copy_mesh: a copy's mesh (copy_master's arguments and copy_context), every field 8 bytes."""
    _fields_ = [('n_tris', c_int64), ('uvpx', c_void_p), ('n_verts', c_int64), ('pos', c_void_p), ('tris', c_void_p),
                ('wt', c_void_p), ('nb', c_void_p), ('tri_normal', c_void_p), ('kt', c_void_p), ('kt_raw', c_void_p)]


class CopyRule(Structure):
    """fss_ao_copy_rule: copy_master's rule, every field 8 bytes."""
    _fields_ = [('padding', c_int64), ('kmax', c_int64), ('blend', c_int64), ('blend_min', c_int64),
                ('filter', c_int64), ('fold_cos', c_double), ('chunk', c_int64), ('soft_cos', c_double),
                ('soften', c_void_p), ('hinge', HINGE_FN), ('hinge_user', c_void_p), ('touch', c_int64)]


class CopyJob(Structure):
    """fss_ao_copy_job: one master of apply_set_steps, every field 8 bytes."""
    _fields_ = [('W', c_int64), ('H', c_int64), ('x0', c_int64), ('y0', c_int64), ('w', c_int64), ('h', c_int64),
                ('band_rows', c_int64), ('halo', c_int64), ('flat', c_double), ('strength', c_double),
                ('n_q', c_int64), ('stop', c_void_p), ('progress', c_void_p), ('running', c_void_p),
                ('threads_all', c_int64), ('threads_min', c_int64), ('threads_fixed', c_int64)]


class SoftenIn(Structure):
    """fss_ao_soften_in: soften_context's inputs, every field 8 bytes."""
    _fields_ = [('n_tris', c_int64), ('n_verts', c_int64), ('pos', c_void_p), ('tris', c_void_p), ('wt', c_void_p),
                ('tri_normal', c_void_p), ('uvpx', c_void_p), ('use', c_void_p), ('cn', c_void_p),
                ('sharp_cos', c_double), ('width', c_double), ('max_samples', c_int64), ('kd', c_int64)]


class ComposeLayout(Structure):
    """fss_ao_compose_layout: a master's layout as compose_block reads it, every field 8 bytes."""
    _fields_ = [('fill', c_int64), ('corner_excess', c_int64), ('rects', c_void_p), ('n_rects', c_int64),
                ('core_uv', c_void_p), ('core_face', c_void_p), ('n_core', c_int64), ('skirt_uv', c_void_p),
                ('skirt_face', c_void_p), ('n_skirt', c_int64), ('corner', c_void_p), ('n_corner', c_int64),
                ('runs', c_void_p), ('n_runs', c_int64), ('skirt_island', c_void_p)]


class TextureStruct(Structure):
    """fss_ao_texture: a texture file's stored values, every field 8 bytes."""
    _fields_ = [('pixels', c_void_p), ('type', c_int64), ('W', c_int64), ('H', c_int64), ('stride', c_int64),
                ('C', c_int64), ('map', c_int64 * 4), ('divisor', c_double)]


class SourceStruct(Structure):
    """fss_ao_source: a layer's source, every field 8 bytes."""
    _fields_ = [('kind', c_int64), ('n_out', c_int64), ('comp', c_int64), ('srgb', c_int64), ('value', c_void_p),
                ('corners', c_void_p), ('D', c_int64), ('n_tris', c_int64), ('tex', c_void_p), ('n_tex', c_int64),
                ('tex_of', c_void_p)]


class NormalSourceStruct(Structure):
    """fss_ao_normal_source: a normal layer's source, every field 8 bytes."""
    _fields_ = [('kind', c_int64), ('space', c_int64), ('n_tris', c_int64), ('normal', c_void_p), ('tangent', c_void_p),
                ('sign', c_void_p), ('uv', c_void_p), ('tex', c_void_p), ('n_tex', c_int64), ('tex_of', c_void_p)]


class NormalTargetStruct(Structure):
    """fss_ao_normal_target: From Master's target of the normal, every field 8 bytes."""
    _fields_ = [('W', c_int64), ('H', c_int64), ('C', c_int64), ('pixels', c_void_p), ('maxv', c_int64),
                ('padding', c_int64), ('space', c_int64), ('written', c_void_p), ('missing', c_void_p),
                ('owner', c_void_p)]


class NormalPartStruct(Structure):
    """fss_ao_normal_part: one object's triangles of a texture set, every field 8 bytes."""
    _fields_ = [('n_tris', c_int64), ('uv', c_void_p), ('normal', c_void_p), ('tangent', c_void_p), ('sign', c_void_p),
                ('muv', c_void_p), ('master', c_void_p), ('mW', c_int64), ('mH', c_int64), ('write', c_int64),
                ('label', c_int64), ('tile', c_int64), ('tiles_x', c_int64)]  # interface 18: the master paged


class MapStats(Structure):
    """fss_ao_map_stats: what a map writer did."""
    _fields_ = [('seconds', c_double), ('wait_seconds', c_double), ('deflate_seconds', c_double),
                ('threads', c_int64), ('raw_bytes', c_int64), ('file_bytes', c_int64)]

    def as_dict(self):
        return dict(seconds=round(self.seconds, 3), wait_seconds=round(self.wait_seconds, 3),
                    deflate_seconds=round(self.deflate_seconds, 3), threads=int(self.threads),
                    raw_bytes=int(self.raw_bytes), file_bytes=int(self.file_bytes))


class SceneStruct(Structure):
    """fss_ao_scene: one Refresh pass's candidates, every field 8 bytes."""
    _fields_ = [('n_rows', c_int64), ('n_poses', c_int64), ('M', c_void_p), ('moving', c_void_p), ('now', c_void_p),
                ('corners', c_void_p), ('n_occ', c_int64), ('occ_rows', c_void_p), ('ortho_tol', c_double),
                ('motion_tol', c_double)]


class NearStats(Structure):
    """fss_ao_near_stats: how close the scene rule's gaps came to the distances."""
    _fields_ = [('closest_world', c_double), ('closest_own', c_double), ('within', c_int64),
                ('world_tests', c_int64), ('own_tests', c_int64)]


class OpenStats(Structure):
    """fss_ao_open_stats: what fss_ao_copy_open_master did."""
    _fields_ = [('seconds', c_double), ('image_seconds', c_double), ('map_seconds', c_double),
                ('decode_threads', c_int64), ('threads', c_int64), ('most_open_tile_rows', c_int64)]


class PngStats(Structure):
    """fss_ao_png_stats: what a PNG writer or reader did."""
    _fields_ = [('seconds', c_double), ('wait_seconds', c_double), ('threads', c_int64), ('blocks', c_int64),
                ('most_in_flight', c_int64), ('raw_bytes', c_int64), ('file_bytes', c_int64)]

    def as_dict(self):
        return dict(seconds=round(self.seconds, 3), wait_seconds=round(self.wait_seconds, 3), threads=int(self.threads),
                    blocks=int(self.blocks), most_in_flight=int(self.most_in_flight), raw_bytes=int(self.raw_bytes),
                    file_bytes=int(self.file_bytes))


_lib = dict(tried=False, dll=None, error=None, version=None)


def load():
    """The DLL as a ctypes library, or None when it cannot be loaded (the reason in error())."""
    if _lib['tried']:
        return _lib['dll']
    _lib['tried'] = True
    try:
        if sys.platform != 'win32' or ctypes.sizeof(c_void_p) != 8:
            raise OSError(f'no C++ copy for {sys.platform} ({8 * ctypes.sizeof(c_void_p)}-bit) in the add-on')
        path = os.path.join(LIB_DIR, DLL)
        if not os.path.isfile(path):
            raise OSError(f'{path} missing')
        dll = ctypes.CDLL(path)
        dll.fss_ao_copy_version.restype, dll.fss_ao_copy_version.argtypes = c_int32, []
        v = int(dll.fss_ao_copy_version())
        if v != VERSION:
            raise OSError(f'{path}: version {v}, the add-on expects {VERSION}')
        p, i64 = c_void_p, c_int64
        sig = {
            'fss_ao_copy_inside': (c_int32, [POINTER(MasterStruct), p, i64, p, p, p, p, i64, p, POINTER(c_int64)]),
            'fss_ao_copy_inside_blend': (c_int32, [POINTER(MasterStruct), p, i64, p, p, p, p, i64, p,
                                                   POINTER(c_int64)]),
            'fss_ao_copy_inside_filter': (c_int32, [POINTER(MasterStruct), p, i64, p, p, p, p, i64, i64, p,
                                                    POINTER(c_int64)]),
            'fss_ao_copy_padding': (c_int32, [POINTER(MasterStruct), i64, p, p, p, p, i64, p, POINTER(c_int64)]),
            'fss_ao_copy_read': (c_int32, [POINTER(MasterStruct), i64, p, p, p, p]),
            'fss_ao_copy_raster': (c_int32, [p, i64, i64, i64, i64, i64, i64, p]),
            'fss_ao_copy_sum': (c_double, [p, i64]),
            'fss_ao_copy_open_master': (c_int32, [c_wchar_p, c_wchar_p, c_wchar_p, c_wchar_p, c_wchar_p, i64, i64, i64,
                                                  i64, POINTER(OpenStats), c_char_p, i64]),
            'fss_ao_png_open': (c_int32, [c_wchar_p, i64, i64, i64, i64, i64, POINTER(c_void_p), c_char_p, i64]),
            'fss_ao_png_write': (c_int32, [p, p, i64, c_char_p, i64]),
            'fss_ao_png_close': (c_int32, [p, POINTER(PngStats), c_char_p, i64]),
            'fss_ao_png_abort': (None, [p]),
            'fss_ao_png_test_limit': (c_int32, [p, i64]),
            'fss_ao_png_read': (c_int32, [c_wchar_p, i64, i64, i64, i64, p, i64, POINTER(PngStats), c_char_p, i64]),
            'fss_ao_copy_raster_ids': (c_int32, [p, i64, i64, i64, i64, i64, i64, c_double, i64, p, i64, i64, p, p]),
            'fss_ao_copy_dilate': (c_int32, [p, i64, i64, i64, p, i64, p, p]),
            'fss_ao_copy_uv_islands': (c_int32, [p, p, i64, c_double, i64, p]),
            'fss_ao_copy_soften': (c_int32, [POINTER(MasterStruct), POINTER(SoftenStruct), i64, p, p, p, i64, p,
                                             POINTER(c_int64)]),
            'fss_ao_compose_block': (c_int32, [POINTER(ComposeLayout), p, i64, p, i64, i64, i64, i64, i64, i64, i64,
                                               i64, i64, i64, p, p, p, p, i64, p]),
            'fss_ao_map_open': (c_int32, [c_wchar_p, i64, i64, i64, i64, POINTER(c_void_p), c_char_p, i64]),
            'fss_ao_map_write': (c_int32, [p, p, i64, i64, c_char_p, i64]),
            'fss_ao_map_close': (c_int32, [p, POINTER(MapStats), c_char_p, i64]),
            'fss_ao_map_abort': (None, [p]),
            'fss_ao_scene_near': (c_int32, [POINTER(SceneStruct), i64, p, p, p, p, i64, p, p, p, i64,
                                            POINTER(NearStats)]),
            'fss_ao_scene_moves': (c_int32, [POINTER(SceneStruct), i64, p, p, i64, p, POINTER(c_double)]),
            'fss_ao_scene_boxes': (c_int32, [i64, p, p, p, c_double, p, p, p, p]),
            'fss_ao_scene_gaps': (c_int32, [p, p, p, i64, p, p, p, p]),
            'fss_ao_mesh_hash': (c_int32, [p, i64, p, i64, p, i64, i64, i64, p]),
            'fss_ao_occlusion': (c_int32, [p, p, p, i64, i64, i64, c_double, c_double, c_double, c_double, i64, p]),
            'fss_ao_copy_window': (c_int32, [p, i64, POINTER(CopyMesh), POINTER(CopyRule), i64, i64, i64, i64, i64,
                                             p, p, p, p, p, p, p]),
            'fss_ao_copy_run': (c_int32, [p, i64, POINTER(CopyMesh), POINTER(CopyRule), POINTER(CopyJob),
                                          POINTER(c_void_p), p]),
            'fss_ao_copy_result_take': (c_int32, [p, p, p, p, p, p]),
            'fss_ao_copy_result_free': (None, [p]),
            'fss_ao_soften_build': (c_int32, [POINTER(SoftenIn), i64, POINTER(c_void_p), p]),
            'fss_ao_soften_take': (c_int32, [p, p, p, p, p, p, p, p, p, p, p, p]),
            'fss_ao_soften_free': (None, [p]),
            'fss_ao_copy_neighbours': (c_int32, [p, i64, p]),
            'fss_ao_copy_cover': (c_int32, [p, i64, i64, i64, i64, i64, i64, i64, p]),
            'fss_ao_copy_hinge': (c_int32, [POINTER(CopyMesh), i64, i64, i64, p]),
            'fss_ao_preview_scale': (c_int32, [p, i64, c_float, i64, p]),
            'fss_ao_preview_rgba': (c_int32, [p, i64, p, i64, p]),
            'fss_ao_preview_grey3': (c_int32, [p, i64, i64, p]),
            'fss_ao_preview_owner': (c_int32, [p, i64, c_uint16, c_uint16, c_uint16, i64, p, p, p]),
            'fss_ao_source_window': (c_int32, [p, i64, i64, i64, i64, i64, p, p, p, p, i64, p, p, p, p, p, i64, p, p,
                                               p, i64, i64, p]),
            'fss_ao_source_blend': (c_int32, [p, p, p, i64, i64, c_double, i64, i64, p]),
            'fss_ao_source_srgb': (c_int32, [p, i64, i64, p]),
            'fss_ao_normal_master': (c_int32, [POINTER(NormalSourceStruct), p, p, i64, i64, p, i64, p, p]),
            'fss_ao_normal_grow': (c_int32, [p, i64, i64, p, p, i64, i64, p]),
            'fss_ao_normal_tile': (c_int32, [p, p, p, i64, i64, i64, i64, i64, i64, p, p, p, i64, i64, p]),
            'fss_ao_normal_write': (c_int32, [c_wchar_p, c_wchar_p, i64, i64, p, i64, i64, POINTER(c_int64), c_char_p,
                                              i64]),
            'fss_ao_normal_read': (c_int32, [c_wchar_p, c_wchar_p, POINTER(c_int64), POINTER(c_int64), p, i64, i64,
                                             c_char_p, i64]),
            'fss_ao_normal_write_tiles': (c_int32, [c_wchar_p, c_wchar_p, i64, i64, p, i64, i64, i64,
                                                    POINTER(c_int64), POINTER(c_int64), c_char_p, i64]),  # iface 18
            'fss_ao_normal_apply': (c_int32, [POINTER(NormalTargetStruct), p, i64, i64, p]),
            'fss_ao_dither': (c_int32, [p, i64, i64, i64, p, i64, i64, p]),
            'fss_ao_dither_model': (c_int32, [p, p, i64, i64, i64, i64, p, i64, i64, p]),
            'fss_ao_normal_open': (c_int32, [c_wchar_p, c_wchar_p, c_wchar_p, i64, i64, i64, i64, POINTER(OpenStats),
                                             c_char_p, i64]),
            'fss_ao_resample': (c_int32, [POINTER(MasterStruct), POINTER(MasterStruct), p, i64, c_uint16, i64, p,
                                          p]),
        }
        for name, (res, args) in sig.items():
            fn = getattr(dll, name)
            fn.restype, fn.argtypes = res, args
        _lib.update(dll=dll, version=v, error=None)
        return dll
    except (OSError, AttributeError) as exc:
        _lib.update(dll=None, version=None, error=f'{type(exc).__name__}: {exc}')
        return None


def reset():
    """Forget the load attempt (tests move the DLL away and back); a loaded DLL stays in the process."""
    _lib.update(tried=False, dll=None, error=None, version=None)


def error():
    load()
    return _lib['error']


_jxl_module = []


def _jxl():
    """ao_bake_jxl (libjxl), imported from the package or, when this file was loaded by its path (the second Blender,
    the tests), under the name ao_bake_core.jxl() gives it, so both use one module."""
    if not _jxl_module:
        try:
            from . import ao_bake_jxl as mod
        except ImportError:
            name = '_fss_ao_bake_jxl'
            mod = sys.modules.get(name)
            if mod is None:
                spec = importlib.util.spec_from_file_location(
                    name, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ao_bake_jxl.py'))
                mod = importlib.util.module_from_spec(spec)
                sys.modules[name] = mod
                spec.loader.exec_module(mod)
        _jxl_module.append(mod)
    return _jxl_module[0]


def unavailable():
    """Decision 6: None when the AO Bake can run here, else why not, on one line: fss_ao_copy.dll not loaded (missing,
    failed, another interface version) or libjxl not loaded (the DLL's opening of a master needs it)."""
    if load() is None:
        return f'{DLL} could not be loaded ({_lib["error"]})'
    lib = _jxl()
    if not lib.available():
        return f'the JPEG XL library (libjxl) could not be loaded ({lib.error()})'
    return None


def require():
    """Raises CopyError with unavailable()'s reason when the AO Bake cannot run here."""
    why = unavailable()
    if why:
        raise CopyError(f'AO Bake not available: {why}')


def loaded():
    """The DLL, or CopyError with the reason it could not be loaded (each call into it goes through here)."""
    dll = load()
    if dll is None:
        raise CopyError(f'AO Bake not available: {DLL} could not be loaded ({_lib["error"]})')
    return dll


def threads_of(threads):
    """The threads of a job: 0 or None Auto (THREADS), else the number asked, at most the PC's logical processors."""
    n = int(threads or 0)
    return THREADS if n <= 0 else max(1, min(n, max(CPUS, THREADS)))


class CopyError(OSError):
    """The DLL returned an error (an OSError, so Apply reports it per texture set)."""


class OpenError(CopyError):
    """fss_ao_copy_open_master failed: a file truncated, corrupt, of another size, not readable or not writable (its
    path in the message); the DLL removed the page files it had created."""


def open_pages(jxl_dir, image, map_path, page_image, page_map, W, H, tile, threads):
    """fss_ao_copy_open_master: the master's JPEG XL image and .ao.map into the page files page_image (uint16) and
    page_map (int32), tiles of `tile` px (ao_bake_core.PagedArray's layout). Returns the stats (seconds of the
    call, of the image and of the map, the decoder's threads, the threads in all, the image's rows of tiles mapped at
    most); raises OpenError."""
    dll = loaded()
    st = OpenStats()
    msg = ctypes.create_string_buffer(MESSAGE_BYTES)
    rc = dll.fss_ao_copy_open_master(str(jxl_dir), str(image), str(map_path), str(page_image), str(page_map), int(W),
                                     int(H), int(tile), threads_of(threads), ctypes.byref(st), msg, MESSAGE_BYTES)
    if rc != 0:
        text = msg.value.decode('utf-8', 'replace') or ERRORS.get(rc, str(rc))
        raise OpenError(f'opening the master: {text}')
    return dict(seconds=round(st.seconds, 3), image_seconds=round(st.image_seconds, 3),
                map_seconds=round(st.map_seconds, 3), decode_threads=int(st.decode_threads), threads=int(st.threads),
                most_open_tile_rows=int(st.most_open_tile_rows))


class PngError(CopyError):
    """A PNG not written (a folder missing, a full disk, the rows not all handed in) or not read (truncated, a corrupt
    zlib stream): the file's path in the message. The writer removed its file."""


class PngUnsupported(PngError):
    """A PNG the C++ reader does not read (a palette, interlace, another depth): read it another way."""


def _png_text(rc, msg):
    return msg.value.decode('utf-8', 'replace') or ERRORS.get(rc, str(rc))


class PngWriter:
    """A PNG written row by row (fss_ao_png_open, _write, _close, _abort): blocks of rows in file
    order (the top first), (n, w) or (n, w, C) integers in the file's depth; filter 0, zlib level 6, compressed on
    threads_of(threads) threads. close() raises PngError (the file removed) when not every row was written or a write
    failed; abort() removes the file. by: 'C++ (n threads)'; png_stats: what close() reported."""

    def __init__(self, path, w, h, bits=16, channels=1, threads=None):
        self.path, self.w, self.h, self.bits, self.ch = str(path), int(w), int(h), int(bits), int(channels)
        self.threads = threads_of(threads)
        self.dtype = np.uint16 if self.bits == 16 else np.uint8
        self.by = f"C++ ({self.threads} thread{'s' if self.threads != 1 else ''})"
        self.png_stats = {}  # not `stats`: MasterWriter keeps a writer's `stats` in the master's index
        self._dll = loaded()
        self._h = None
        self._msg = ctypes.create_string_buffer(MESSAGE_BYTES)
        h = c_void_p()
        rc = self._dll.fss_ao_png_open(self.path, self.w, self.h, self.bits, self.ch, self.threads, byref(h),
                                       self._msg, MESSAGE_BYTES)
        if rc != 0:
            raise PngError(f'writing the PNG: {_png_text(rc, self._msg)}')
        self._h = h

    def write(self, block):
        block = np.asarray(block)
        if not block.shape[0]:
            return
        if block.shape[1:] not in ((self.w,), (self.w, self.ch)) or (block.ndim == 2 and self.ch != 1):
            raise ValueError(f'{self.path}: rows of shape {block.shape[1:]}, the file has {self.w} x {self.ch}')
        if self._h is None:
            raise PngError(f'writing the PNG: {self.path}: the writer is closed')
        rows = np.ascontiguousarray(block.astype(self.dtype, copy=False))
        rc = self._dll.fss_ao_png_write(self._h, rows.ctypes.data, int(rows.shape[0]), self._msg, MESSAGE_BYTES)
        if rc != 0:
            raise PngError(f'writing the PNG: {_png_text(rc, self._msg)}')

    def close(self):
        if self._h is None:
            raise PngError(f'writing the PNG: {self.path}: the writer is closed')
        st = PngStats()
        h, self._h = self._h, None
        rc = self._dll.fss_ao_png_close(h, byref(st), self._msg, MESSAGE_BYTES)
        self.png_stats = st.as_dict()
        if rc != 0:
            raise PngError(f'writing the PNG: {_png_text(rc, self._msg)}')

    def abort(self):
        h, self._h = self._h, None
        if h:
            self._dll.fss_ao_png_abort(h)

    def test_limit(self, nbytes):
        """Tests: the writer fails as on a full disk once the file would exceed nbytes."""
        self._dll.fss_ao_png_test_limit(self._h, int(nbytes))

    def __del__(self):
        try:
            self.abort()
        except Exception:
            pass


def read_png(path, w, h, channels, bits, threads=None):
    """fss_ao_png_read: ((h, w, channels) uint16 in the file's depth, row 0 at the bottom; the stats). w, h, channels
    and bits: the file's header (ao_bake_core.png_info). Raises PngUnsupported (a palette, interlace, another depth)
    or PngError (not readable, truncated, corrupt), the file's path in the message."""
    dll = loaded()
    out = np.empty((int(h), int(w), int(channels)), np.uint16)
    st = PngStats()
    msg = ctypes.create_string_buffer(MESSAGE_BYTES)
    rc = dll.fss_ao_png_read(str(path), int(w), int(h), int(channels), int(bits), out.ctypes.data, threads_of(threads),
                             byref(st), msg, MESSAGE_BYTES)
    if rc == E_UNSUPPORTED:
        raise PngUnsupported(f'reading the PNG: {_png_text(rc, msg)}')
    if rc != 0:
        raise PngError(f'reading the PNG: {_png_text(rc, msg)}')
    return out, st.as_dict()


def _check(rc, what):
    if rc != 0:
        raise CopyError(f'fss_ao_copy_{what}: {ERRORS.get(rc, rc)}')


def _addr(a):
    return a.ctypes.data


def preview_scale(rows, scale, threads=None):
    """fss_ao_preview_scale (performance-pass journal): float32 rows x scale of uint16 rows, numpy's `rows * scale`
    for a float32 scale, on the threads."""
    dll = loaded()
    a = np.ascontiguousarray(rows, np.uint16)
    out = np.empty(a.shape, np.float32)
    if a.size:
        _check(dll.fss_ao_preview_scale(_addr(a), a.size, float(np.float32(scale)), threads_of(threads), _addr(out)),
               'preview_scale')
    return out


def preview_rgba(rgb, alpha=None, threads=None):
    """fss_ao_preview_rgba (performance-pass journal): float32 (H, W, 4) of float32 (H, W, 3) values with the alpha
    1, or (alpha a bool (H, W)) 1 where it is set and 0 elsewhere."""
    dll = loaded()
    v = np.ascontiguousarray(rgb, np.float32)
    if v.ndim != 3 or v.shape[2] != 3:
        raise ValueError('preview_rgba: values of shape (H, W, 3)')
    H, W = v.shape[:2]
    m = None if alpha is None else np.ascontiguousarray(np.broadcast_to(alpha, (H, W)), np.bool_).view(np.uint8)
    out = np.empty((H, W, 4), np.float32)
    if v.size:
        _check(dll.fss_ao_preview_rgba(_addr(v), H * W, None if m is None else _addr(m), threads_of(threads),
                                       _addr(out)), 'preview_rgba')
    return out


def preview_grey3(grey, threads=None):
    """fss_ao_preview_grey3: uint16 (H, W, 3) of uint16 (H, W) or (H, W, 1) values in R, G and B (np.repeat's)."""
    dll = loaded()
    g = np.ascontiguousarray(grey, np.uint16)
    H, W = g.shape[:2]
    out = np.empty((H, W, 3), np.uint16)
    if g.size:
        _check(dll.fss_ao_preview_grey3(_addr(g), H * W, threads_of(threads), _addr(out)), 'preview_grey3')
    return out


def preview_owner(own, low_mask, missing_bit, white_bit, threads=None):
    """fss_ao_preview_owner: (own & low_mask, (own & missing_bit) != 0, (own & white_bit) != 0) of uint16 values."""
    dll = loaded()
    o = np.ascontiguousarray(own, np.uint16)
    owner = np.empty(o.shape, np.uint16)
    missing = np.empty(o.shape, np.bool_)
    white = np.empty(o.shape, np.bool_)
    if o.size:
        _check(dll.fss_ao_preview_owner(_addr(o), o.size, int(low_mask), int(missing_bit), int(white_bit),
                                        threads_of(threads), _addr(owner), _addr(missing), _addr(white)),
               'preview_owner')
    return owner, missing, white


class Prepared:
    """A master as the DLL reads it (made once per master dict, kept in master['_native']): its image and map codes
    (memory-mapped page files, or contiguous arrays), the layout's arrays; None from prepare() when the master cannot
    be read by the DLL (ao_bake_core.copy_master refuses it: re-bake needed)."""

    def __init__(self, W, H, tile, tiles_x, image_addr, code_addr, muv, island, rects, keep=(), runs=None):
        self.W, self.H, self.tile, self.tiles_x = W, H, tile, tiles_x
        self.image_addr, self.code_addr = image_addr, code_addr
        self.muv = np.ascontiguousarray(muv, np.float64)
        self.island = np.ascontiguousarray(island, np.int64)
        r = np.ascontiguousarray(np.asarray(rects, np.int64).reshape(-1, 4))
        self.n_rects = len(r)
        self.rects = r if len(r) else np.zeros((1, 4), np.int64)
        self.runs = self.run_start = None
        if runs is not None:  # hand-off B: the territories by island, then y and x0
            ru = np.asarray(runs, np.int32).reshape(-1, 4)
            ru = np.ascontiguousarray(ru[np.lexsort((ru[:, 2], ru[:, 1], ru[:, 0]))])
            n = max(self.n_rects, int(ru[:, 0].max()) + 1 if len(ru) else 0)
            self.run_start = np.ascontiguousarray(np.searchsorted(ru[:, 0], np.arange(n + 1)).astype(np.int64))
            self.runs = ru if len(ru) else np.zeros((1, 4), np.int32)
        self.keep = keep  # the arrays the addresses point into

    def struct(self, tri_normal, surface_cos, surface):
        tn = np.ascontiguousarray(tri_normal, np.float64)
        s = MasterStruct(W=self.W, H=self.H, tile=self.tile, tiles_x=self.tiles_x, image=self.image_addr,
                         code=self.code_addr, muv=_addr(self.muv), island=_addr(self.island),
                         rects=_addr(self.rects), n_rects=self.n_rects, tri_normal=_addr(tn), n_tris=len(self.muv),
                         surface_cos=float(surface_cos if surface_cos is not None else 2.0), surface=int(surface),
                         runs=None if self.runs is None else _addr(self.runs),
                         run_start=None if self.runs is None else _addr(self.run_start),
                         n_run_islands=0 if self.runs is None else len(self.run_start) - 1)
        return s, tn


def prepare(master, paged_types):
    """The master's Prepared (cached in the dict), or None when the DLL cannot read it: an image that is not uint16,
    a per-pixel rect_id, or arrays of another kind. paged_types: (PagedArray, _PagedView) of ao_bake_core."""
    got = master.get('_native')
    if got is not None:
        return got if got != 'no' else None
    PagedArray, PagedView = paged_types
    M, filled, face = master['image'], master['filled'], master.get('face_map')
    prep = None
    if master.get('rect_id') is None and M.dtype == np.uint16 and master['muv'].ndim == 3:
        H, W = M.shape
        if (isinstance(M, PagedArray) and isinstance(filled, PagedView)
                and (face is None or (isinstance(face, PagedView) and face.base is filled.base))):
            code = filled.base
            if code.dtype == np.int32 and code.shape == M.shape and code.T == M.T and M.ntx == code.ntx:
                prep = Prepared(W, H, M.T, M.ntx, M.address(), code.address(), master['muv'], master['island'],
                                master['rects'], runs=master.get('runs'))
        elif isinstance(M, np.ndarray) and isinstance(filled, np.ndarray) and (face is None
                                                                                or isinstance(face, np.ndarray)):
            if filled.shape == M.shape and (face is None or (face.shape == M.shape
                                                             and np.issubdtype(face.dtype, np.integer))):
                img = np.ascontiguousarray(M)
                f = (np.zeros(M.shape, np.int64) - 1) if face is None else face.astype(np.int64)
                if f.min(initial=-1) >= -1 and f.max(initial=-1) < (1 << 30):
                    code = np.ascontiguousarray(((f + 1) * 2 + (np.asarray(filled) != 0)).astype(np.int32))
                    prep = Prepared(W, H, 0, 0, _addr(img), _addr(code), master['muv'], master['island'],
                                    master['rects'], keep=(img, code), runs=master.get('runs'))
    master['_native'] = prep if prep is not None else 'no'
    return prep


def inside(prep, tri_normal, surface_cos, surface, uvpx, X, Y, owner, level, gx, gy, threads, blend=False,
           edge_filter=0):
    """fss_ao_copy_inside (blend: fss_ao_copy_inside_blend, auto-bake decision 108; with edge_filter 1, adaptive,
    or 2, wide: fss_ao_copy_inside_filter, decision 109 and light-occlusion journal decision 29): (values, clamped
    sub-samples) of the inside pixels."""
    dll = loaded()
    n = len(X)
    out = np.empty(n, np.float64)
    if not n:
        return out, 0
    s, tn = prep.struct(tri_normal, surface_cos, surface)
    uv = np.ascontiguousarray(uvpx, np.float64)
    px = np.ascontiguousarray(np.stack([X, Y], axis=1), np.int64)
    org = np.ascontiguousarray(np.stack([gx, gy], axis=1), np.int64)
    own = np.ascontiguousarray(owner, np.int64)
    lvl = np.ascontiguousarray(level, np.int64)
    cl = c_int64(0)
    if blend and edge_filter:
        _check(dll.fss_ao_copy_inside_filter(ctypes.byref(s), _addr(uv), n, _addr(px), _addr(own), _addr(lvl),
                                             _addr(org), threads_of(threads), int(edge_filter), _addr(out),
                                             ctypes.byref(cl)), 'inside')
    else:
        fn = dll.fss_ao_copy_inside_blend if blend else dll.fss_ao_copy_inside
        _check(fn(ctypes.byref(s), _addr(uv), n, _addr(px), _addr(own), _addr(lvl), _addr(org), threads_of(threads),
                  _addr(out), ctypes.byref(cl)), 'inside')
    del tn
    return out, int(cl.value)


def padding(prep, tri_normal, surface_cos, surface, X, Y, src, tri_uv, level, threads):
    """fss_ao_copy_padding: (values, clamped points) of the padding pixels."""
    dll = loaded()
    n = len(X)
    out = np.empty(n, np.float64)
    if not n:
        return out, 0
    s, tn = prep.struct(tri_normal, surface_cos, surface)
    px = np.ascontiguousarray(np.stack([X, Y], axis=1), np.int64)
    sr = np.ascontiguousarray(src, np.int64)
    tuv = np.ascontiguousarray(tri_uv, np.float64)
    lvl = np.ascontiguousarray(level, np.int64)
    cl = c_int64(0)
    _check(dll.fss_ao_copy_padding(ctypes.byref(s), n, _addr(px), _addr(sr), _addr(tuv), _addr(lvl),
                                   threads_of(threads), _addr(out), ctypes.byref(cl)), 'padding')
    del tn
    return out, int(cl.value)


# ---------------------------------------------------------------------------------------------------------------------
# Apply's per-pixel work around the copy (interface version 4, apply-native-copy journal Sessions 10 and 11): the raster
# of owners, the dilation, the UV islands, Soften Sharp Edges, for ao_bake_core's rasterize_ids, raster_window,
# dilate_ids, uv_islands, island_labels and copy_master
# ---------------------------------------------------------------------------------------------------------------------

def raster_ids(uvpx, W, H, k=1, x0=0, y0=0, eps=1e-9, select=True, threads=None, label=None, owner=None,
               count=True):
    """fss_ao_copy_raster_ids: (owner (H*k, W*k) int64, count (H*k, W*k) int32 or None) as rasterize_ids (select
    False) or raster_window (select True) gives them. label: owners as label[t]; owner: an int64 array written into
    where covered (keep), else a new one of -1. uvpx must be float64 (N, 3, 2)."""
    dll = loaded()
    W, H, k = int(W), int(H), int(k)
    uv = np.ascontiguousarray(uvpx, np.float64).reshape(-1, 3, 2)
    keep = owner is not None
    if owner is None:
        owner = np.empty((H * k, W * k), np.int64)
    elif owner.dtype != np.int64 or not owner.flags.c_contiguous or owner.shape != (H * k, W * k):
        raise ValueError('raster_ids: owner must be a contiguous int64 array of the grid')
    cnt = np.empty((H * k, W * k), np.int32) if count else None
    if cnt is not None and keep:
        cnt[:] = 0
    lab = None if label is None else np.ascontiguousarray(label, np.int64)
    if lab is not None and len(lab) < len(uv):
        raise ValueError('raster_ids: a label per triangle')
    _check(dll.fss_ao_copy_raster_ids(_addr(uv) if len(uv) else None, len(uv), int(x0), int(y0), W, H, k, float(eps),
                                      int(bool(select)), None if lab is None else _addr(lab), int(keep),
                                      threads_of(threads), _addr(owner), None if cnt is None else _addr(cnt)),
           'raster_ids')
    return owner, cnt


def dilate(owner, iterations, mask_allowed=None, threads=None):
    """fss_ao_copy_dilate: (owner, steps) as dilate_ids gives them (int64; the caller casts back)."""
    dll = loaded()
    own = np.ascontiguousarray(owner, np.int64)
    H, W = own.shape
    out = np.empty((H, W), np.int64)
    steps = np.empty((H, W), np.int64)
    m = None if mask_allowed is None else np.ascontiguousarray(np.broadcast_to(mask_allowed, (H, W)), np.uint8)
    _check(dll.fss_ao_copy_dilate(_addr(own), W, H, int(iterations), None if m is None else _addr(m),
                                  threads_of(threads), _addr(out), _addr(steps)), 'dilate')
    return out, steps


def uv_islands(wtris, uv, tol=1e-6, threads=None):
    """fss_ao_copy_uv_islands: the island label (int64) per triangle, as ao_bake_core.uv_islands gives it."""
    dll = loaded()
    wt = np.ascontiguousarray(wtris, np.int64).reshape(-1, 3)
    u = np.ascontiguousarray(uv, np.float64).reshape(-1, 3, 2)
    out = np.empty(len(wt), np.int64)
    if not len(wt):
        return out
    _check(dll.fss_ao_copy_uv_islands(_addr(wt), _addr(u), len(wt), float(tol), threads_of(threads), _addr(out)),
           'uv_islands')
    return out


def soften_struct(sc, surface_cos):
    """The fss_ao_soften of a soften_context (made once per context, kept in sc['_native'] with its arrays)."""
    got = sc.get('_native')
    if got is not None and got[0] == surface_cos:
        return got[1]
    T = len(sc['tris'])
    arrs = dict(E=np.ascontiguousarray(sc['E'], np.int64).reshape(-1, 6),
                A=np.ascontiguousarray(sc['A'], np.float64), B=np.ascontiguousarray(sc['B'], np.float64),
                mX=np.ascontiguousarray(sc['mX'], np.float64), mY=np.ascontiguousarray(sc['mY'], np.float64),
                hX=np.ascontiguousarray(sc['hX'], np.float64), hY=np.ascontiguousarray(sc['hY'], np.float64),
                convex=np.ascontiguousarray(sc['convex'], np.uint8),
                start=np.ascontiguousarray(sc['start'], np.int64), cand=np.ascontiguousarray(sc['cand'], np.int64),
                Wt=np.ascontiguousarray(sc['Wt'], np.float64), pos=np.ascontiguousarray(sc['pos'], np.float64),
                tris=np.ascontiguousarray(sc['tris'], np.int64))
    s = SoftenStruct(n_edges=len(arrs['E']), n_tris=T, n_verts=len(arrs['pos']), surface_cos=float(surface_cos),
                     **{k: (_addr(v) if v.size else None) for k, v in arrs.items()})
    sc['_native'] = (surface_cos, (s, arrs))
    return s, arrs


def soften(prep, tri_normal, surface_cos, surface, sc, soft_cos, tri_ids, P3, vals, threads):
    """fss_ao_copy_soften: (values, points changed) of Soften Sharp Edges (decisions 46 and 58) at points P3 on the
    triangles tri_ids, read with copy_master's read; surface_cos and surface: the copy's read, soft_cos: the angle of
    the folds' faces."""
    dll = loaded()
    n = len(tri_ids)
    vals = np.ascontiguousarray(vals, np.float64)
    if not n:
        return vals.copy(), 0
    out = np.empty(n, np.float64)
    s, tn = prep.struct(tri_normal, surface_cos, surface)
    ss, _arrs = soften_struct(sc, soft_cos)
    t = np.ascontiguousarray(tri_ids, np.int64)
    p3 = np.ascontiguousarray(P3, np.float64)
    ch = c_int64(0)
    rc = dll.fss_ao_copy_soften(ctypes.byref(s), ctypes.byref(ss), n, _addr(t), _addr(p3), _addr(vals),
                                threads_of(threads), _addr(out), ctypes.byref(ch))
    if rc == -6:
        raise CopyError('fss_ao_copy_soften: pow of ucrtbase.dll (the C runtime numpy uses) not found')
    _check(rc, 'soften')
    del tn
    return out, int(ch.value)


# ---------------------------------------------------------------------------------------------------------------------
# The copy of a master (interface version 11, light-occlusion journal decision 46): copy_master's body (window), a
# master's bands of apply_set_steps (run), soften_context (soften_build), copy_context's neighbours, the cover of a
# window, the hinge in C++
# ---------------------------------------------------------------------------------------------------------------------

class StopCopy(Exception):
    """fss_ao_copy_run stopped by its flag (Cancel)."""


def _i64(a, shape=None):
    a = np.ascontiguousarray(a, np.int64)
    return a.reshape(shape) if shape is not None else a


def _f64(a, shape=None):
    a = np.ascontiguousarray(a, np.float64)
    return a.reshape(shape) if shape is not None else a


def mesh_struct(pos, tris, uvpx, ctx):
    """(fss_ao_copy_mesh, the arrays its addresses point into) of a copy: copy_master's pos, tris, uvpx and its
    copy_context."""
    arrs = dict(uvpx=_f64(uvpx, (-1, 3, 2)), pos=_f64(pos, (-1, 3)), tris=_i64(tris, (-1, 3)), wt=_i64(ctx['wt'], (-1, 3)),
                nb=_i64(ctx['nb'], (-1, 3)), tri_normal=_f64(ctx['tri_normal'], (-1, 3)), kt=_i64(ctx['kt']),
                kt_raw=_i64(ctx['kt_raw']))
    T = len(arrs['tris'])
    if not (len(arrs['uvpx']) == len(arrs['wt']) == len(arrs['nb']) == len(arrs['tri_normal']) == len(arrs['kt']) == T):
        raise ValueError('mesh_struct: one entry per triangle in uvpx and the copy_context')
    s = CopyMesh(n_tris=T, n_verts=len(arrs['pos']),
                 **{k: (_addr(v) if v.size else None) for k, v in arrs.items()})
    return s, arrs


def rule_struct(padding, kmax, blend, blend_min, edge_filter, fold_cos, chunk, soften_struct_=None, hinge=None,
                touch=False):
    """fss_ao_copy_rule; hinge: a HINGE_FN (the Python fit) or None (the C++ fit); touch: auto-bake decision 118
    (every texel a face touches filled, as padding step 1)."""
    return CopyRule(padding=int(padding), kmax=int(kmax), blend=int(bool(blend)), blend_min=int(blend_min),
                    filter=int(edge_filter), fold_cos=float(fold_cos), chunk=int(chunk), soft_cos=0.0,
                    soften=ctypes.addressof(soften_struct_) if soften_struct_ is not None else None,
                    hinge=hinge if hinge is not None else HINGE_FN(), hinge_user=None, touch=int(bool(touch)))


def _masters(preps, tri_normal, surface_cos, surface):
    """A ctypes array of fss_ao_master, one per component (the arrays they point into kept with it)."""
    structs, keep = [], []
    for prep, surf in zip(preps, surface):
        s, tn = prep.struct(tri_normal, surface_cos, surf)
        structs.append(s)
        keep.append(tn)
    return (MasterStruct * len(structs))(*structs), keep


class HingeError:
    """The exception a Python hinge raised inside a call (raised again after it)."""

    def __init__(self):
        self.exc = None

    def check(self):
        if self.exc is not None:
            exc, self.exc = self.exc, None
            raise exc


def python_hinge(fit, memo, errors):
    """A HINGE_FN calling fit(t, k, u) (the (3, 2) hinged UV triangle), kept in memo by t * 3 + k; an exception is kept
    in errors (a HingeError) and the call fails."""
    def cb(_user, t, k, u, out):
        try:
            key = int(t) * 3 + int(k)
            got = memo.get(key)
            if got is None:
                got = memo[key] = fit(int(t), int(k), int(u))
            v = np.asarray(got, np.float64).ravel()
            for i in range(6):
                out[i] = float(v[i])
            return 0
        except BaseException as exc:  # noqa: BLE001 (raised again by the caller)
            errors.exc = exc
            return -3
    return HINGE_FN(cb)


def window(preps, tri_normal, surface_cos, surface, mesh, rule, crop, threads, errors=None):
    """fss_ao_copy_window: (out (n_comp, h, w), owner, steps, count, stats (10), levels (65), dist (h, w): a touched
    texel's distance to its face, -1 elsewhere (decision 118)) of copy_master's window crop = (x0, y0, w, h) for the
    components preps (Prepared, one master each; surface: each one's surface-aware read)."""
    dll = loaded()
    x0, y0, w, h = (int(v) for v in crop)
    ms, keep = _masters(preps, tri_normal, surface_cos, surface)
    n = len(preps)
    out = np.empty((n, max(h, 0), max(w, 0)), np.float64)
    owner = np.empty((max(h, 0), max(w, 0)), np.int64)
    steps = np.empty((max(h, 0), max(w, 0)), np.int64)
    count = np.empty((max(h, 0), max(w, 0)), np.int32)
    dist = np.empty((max(h, 0), max(w, 0)), np.float64)
    stats = np.zeros(10, np.int64)
    levels = np.zeros(MAX_LEVEL + 1, np.int64)
    rc = dll.fss_ao_copy_window(ctypes.addressof(ms), n, ctypes.byref(mesh), ctypes.byref(rule), x0, y0, w, h,
                                threads_of(threads), _addr(out), _addr(owner), _addr(steps), _addr(count), _addr(stats),
                                _addr(levels), _addr(dist))
    if errors is not None:
        errors.check()
    if rc == -6:
        raise CopyError('fss_ao_copy_window: pow of ucrtbase.dll (the C runtime numpy uses) not found')
    _check(rc, 'window')
    del keep
    return out, owner, steps, count, stats, levels, dist


def run(preps, tri_normal, surface_cos, surface, mesh, rule, job, errors=None):
    """fss_ao_copy_run: one master's bands (job: a CopyJob). Returns (inside (h, w) bool, vals (min(n_comp, n_q) arrays
    of the inside texels), pend_idx, pend_step, pend_vals (n_comp arrays), counts (inside, padding, stacked_px,
    softened_px)); StopCopy when the job's stop flag was set. pend_step: the step, or with rule.touch its priority key
    (step x PAD_KEY + sub, decision 118)."""
    dll = loaded()
    ms, keep = _masters(preps, tri_normal, surface_cos, surface)
    n = len(preps)
    res = c_void_p()
    counts = np.zeros(4, np.int64)
    rc = dll.fss_ao_copy_run(ctypes.addressof(ms), n, ctypes.byref(mesh), ctypes.byref(rule), ctypes.byref(job),
                             ctypes.byref(res), _addr(counts))
    if errors is not None:
        try:
            errors.check()
        except BaseException:
            if res.value:
                dll.fss_ao_copy_result_free(res)
            raise
    if rc == E_STOPPED:
        raise StopCopy()
    if rc == -6:
        raise CopyError('fss_ao_copy_run: pow of ucrtbase.dll (the C runtime numpy uses) not found')
    _check(rc, 'run')
    del keep
    n_in, n_pend = int(counts[0]), int(counts[1])
    nq = min(n, int(job.n_q))
    inside = np.empty((int(job.h), int(job.w)), np.bool_)
    vals = np.empty((nq, n_in), np.uint16)
    pidx = np.empty(n_pend, np.int64)
    pstep = np.empty(n_pend, np.int32)
    pvals = np.empty((n, n_pend), np.uint16)
    _check(dll.fss_ao_copy_result_take(res, _addr(inside) if inside.size else None, _addr(vals) if vals.size else None,
                                       _addr(pidx) if n_pend else None, _addr(pstep) if n_pend else None,
                                       _addr(pvals) if n_pend else None), 'result_take')
    return inside, list(vals), pidx, pstep, list(pvals), counts


def soften_build(pos, tris, wt, tri_normal, uvpx, use, cn, sharp_cos, width, max_samples, kd, threads=None):
    """fss_ao_soften_build: soften_context's (E, A, B, mX, mY, hX, hY, convex, Wt, start, cand) (start and cand
    empty unless kd), or None without folds."""
    dll = loaded()
    arrs = dict(pos=_f64(pos, (-1, 3)), tris=_i64(tris, (-1, 3)), wt=_i64(wt, (-1, 3)), tri_normal=_f64(tri_normal, (-1, 3)),
                uvpx=_f64(uvpx, (-1, 3, 2)), use=np.ascontiguousarray(use, np.uint8))
    T = len(arrs['tris'])
    cn_a = None if cn is None else _f64(cn, (-1, 3, 3))
    s = SoftenIn(n_tris=T, n_verts=len(arrs['pos']), sharp_cos=float(sharp_cos), width=float(width),
                 max_samples=int(max_samples), kd=int(bool(kd)),
                 cn=_addr(cn_a) if cn_a is not None and cn_a.size else None,
                 **{k: (_addr(v) if v.size else None) for k, v in arrs.items()})
    built = c_void_p()
    counts = np.zeros(2, np.int64)
    _check(dll.fss_ao_soften_build(ctypes.byref(s), threads_of(threads), ctypes.byref(built), _addr(counts)),
           'soften_build')
    ne, nc = int(counts[0]), int(counts[1])
    if not ne:
        dll.fss_ao_soften_free(built)
        return None
    E = np.empty((ne, 6), np.int64)
    A, B, mX, mY = (np.empty((ne, 3), np.float64) for _ in range(4))
    hX, hY = np.empty(ne, np.float64), np.empty(ne, np.float64)
    convex = np.empty(ne, np.uint8)
    Wt = np.empty(T, np.float64)
    start = np.zeros(T + 1, np.int64)
    cand = np.empty(nc, np.int64)
    _check(dll.fss_ao_soften_take(built, _addr(E), _addr(A), _addr(B), _addr(mX), _addr(mY), _addr(hX), _addr(hY),
                                  _addr(convex), _addr(Wt) if T else None, _addr(start), _addr(cand) if nc else None),
           'soften_take')
    return E, A, B, mX, mY, hX, hY, convex.astype(bool), Wt, start, cand


def neighbours(wt):
    """fss_ao_copy_neighbours: ao_bake_core._neighbours(wt)."""
    dll = loaded()
    w = _i64(wt, (-1, 3))
    nb = np.empty((len(w), 3), np.int64)
    if len(w):
        _check(dll.fss_ao_copy_neighbours(_addr(w), len(w), _addr(nb)), 'neighbours')
    return nb


def cover(uvpx, x0, y0, w, h, band_rows, threads=None):
    """fss_ao_copy_cover: (h, w) bool, raster_window's owners >= 0 of the triangles uvpx over the window."""
    dll = loaded()
    uv = _f64(uvpx, (-1, 3, 2))
    mask = np.empty((max(int(h), 0), max(int(w), 0)), np.bool_)
    if mask.size:
        _check(dll.fss_ao_copy_cover(_addr(uv) if len(uv) else None, len(uv), int(x0), int(y0), int(w), int(h),
                                     int(band_rows), threads_of(threads), _addr(mask)), 'cover')
    return mask


def hinge(pos, tris, wt, uvpx, t, k, u):
    """fss_ao_copy_hinge: _hinged_uv's (3, 2) in C++ (decision 46)."""
    dll = loaded()
    arrs = dict(uvpx=_f64(uvpx, (-1, 3, 2)), pos=_f64(pos, (-1, 3)), tris=_i64(tris, (-1, 3)), wt=_i64(wt, (-1, 3)))
    s = CopyMesh(n_tris=len(arrs['tris']), n_verts=len(arrs['pos']), **{k_: _addr(v) for k_, v in arrs.items()})
    out = np.empty((3, 2), np.float64)
    _check(dll.fss_ao_copy_hinge(ctypes.byref(s), int(t), int(k), int(u), _addr(out)), 'hinge')
    return out


# ---------------------------------------------------------------------------------------------------------------------
# The bake's post-processing (interface version 5, bake-post-native journal): the composition of a window, the .ao.map
# writer, for ao_bake_core's compose_block, compose_band and MasterWriter
# ---------------------------------------------------------------------------------------------------------------------

class Layout:
    """A master's layout (ao_bake_core.build_master's dict, with its corner_pairs) as fss_ao_compose_block reads it,
    made once per master (compose_layout)."""

    def __init__(self, m, fill, corner_excess):
        rects = np.ascontiguousarray(np.asarray(m['rects'], np.int64).reshape(-1, 4))
        core = np.ascontiguousarray(np.asarray(m['core_tris'], np.int64).reshape(-1))
        core_uv = np.ascontiguousarray(np.asarray(m['muv'])[core], np.float64).reshape(-1, 3, 2)
        has_skirt = len(m['skirt_pos']) > 0
        skirt_uv = np.ascontiguousarray(m['skirt_uv'], np.float64).reshape(-1, 3, 2) if has_skirt else None
        skirt_face = np.ascontiguousarray(m['skirt_src'], np.int64).reshape(-1) if has_skirt else None
        if has_skirt and len(skirt_face) != len(skirt_uv):
            raise ValueError('compose_layout: a skirt_src per skirt triangle')
        pairs = m.get('corner_pairs')
        corner = None
        if pairs is not None and len(pairs[0]):
            corner = np.ascontiguousarray(np.stack([np.asarray(a, np.int64) for a in pairs], axis=1))
        runs = m.get('runs')  # hand-off B: the territories of interlocked islands, sorted by y and x0
        if runs is not None:
            runs = np.ascontiguousarray(np.asarray(runs, np.int32).reshape(-1, 4)) if len(runs) else None
        skirt_island = None
        if runs is not None and has_skirt:
            skirt_island = np.ascontiguousarray(m['skirt_island'], np.int64).reshape(-1)
            if len(skirt_island) != len(skirt_uv):
                raise ValueError('compose_layout: a skirt_island per skirt triangle')
        self.arrays = (rects, core, core_uv, skirt_uv, skirt_face, corner, runs, skirt_island)  # the addresses' arrays
        n_skirt = len(skirt_uv) if has_skirt else 0
        self.struct = ComposeLayout(
            fill=int(fill), corner_excess=int(corner_excess), rects=_addr(rects) if len(rects) else None,
            n_rects=len(rects), core_uv=_addr(core_uv) if len(core) else None,
            core_face=_addr(core) if len(core) else None, n_core=len(core),
            skirt_uv=_addr(skirt_uv) if n_skirt else None, skirt_face=_addr(skirt_face) if n_skirt else None,
            n_skirt=n_skirt, corner=None if corner is None else _addr(corner),
            n_corner=0 if corner is None else len(corner), runs=None if runs is None else _addr(runs),
            n_runs=0 if runs is None else len(runs), skirt_island=None if skirt_island is None else _addr(skirt_island))


def compose_layout(m, fill, corner_excess):
    """The Layout of a master's dict m (fill: FILL; corner_excess: int(CORNER_EXCESS * 65535))."""
    return Layout(m, fill, corner_excess)


def _rows(a, dtype):
    """(array, row stride in elements) of a 2D array whose rows are contiguous; a copy when they are not."""
    a = np.asarray(a)
    if a.dtype == np.bool_ and dtype == np.uint8:
        a = a.view(np.uint8)
    if a.dtype != dtype or a.ndim != 2 or a.strides[1] != a.itemsize or a.strides[0] % a.itemsize or a.strides[0] < 0:
        a = np.ascontiguousarray(a, dtype)
    return a, (a.strides[0] // a.itemsize) if a.shape[0] > 1 else a.shape[1]


COUNT_KEYS = ('nearest_fill_px', 'rect_px_unfilled', 'rect_px', 'corner_px')  # compose_block's counts, in its order


def compose(layout, M16e, baked_e, ex0, ey0, win, threads=None, out_values=None, out_code=None, parts=True):
    """fss_ao_compose_block: compose_block's (counts, values, filled, face map) of the window win = (x0, y0, w, h)
    of the block M16e (uint16) and baked_e (bool) whose bottom-left pixel is (ex0, ey0), on threads_of(threads)
    threads. out_values and out_code: (h, w) arrays with contiguous rows and one row stride (a strip's columns), written
    instead of new ones; parts False: no filled and face arrays (None returned)."""
    dll = loaded()
    x0, y0, w, h = (int(v) for v in win)
    M, ms = _rows(M16e, np.uint16)
    B, bs = _rows(baked_e, np.uint8)
    eh, ew = M.shape
    if B.shape != (eh, ew):
        raise ValueError('compose: values and baked flags of another shape')
    vals = np.empty((h, w), np.uint16) if out_values is None else out_values
    if vals.dtype != np.uint16 or vals.shape != (h, w) or vals.strides[1] != 2 or vals.strides[0] < 0:
        raise ValueError('compose: out_values must be (h, w) uint16 with contiguous rows')
    stride = vals.strides[0] // 2 if h > 1 else w
    if out_code is not None and (out_code.dtype != np.int32 or out_code.shape != (h, w) or out_code.strides[1] != 4
                                 or (h > 1 and out_code.strides[0] != 4 * stride)):
        raise ValueError("compose: out_code must be (h, w) int32 with the values' row stride")
    filled = face = None
    if parts:
        if stride != w:
            raise ValueError('compose: filled and face need contiguous out_values')
        filled = np.empty((h, w), np.bool_)
        face = np.empty((h, w), np.int32)
    counts = (c_int64 * 4)()
    rc = dll.fss_ao_compose_block(ctypes.byref(layout.struct), _addr(M) if M.size else None, ms,
                                  _addr(B) if B.size else None, bs, int(ex0), int(ey0), ew, eh, x0, y0, w, h,
                                  threads_of(threads), _addr(vals) if vals.size else None,
                                  None if filled is None or not filled.size else _addr(filled),
                                  None if face is None or not face.size else _addr(face),
                                  None if out_code is None or not out_code.size else _addr(out_code), stride, counts)
    _check(rc, 'compose_block')
    return dict(zip(COUNT_KEYS, (int(c) for c in counts))), vals, filled, face


class MapError(CopyError):
    """An .ao.map not written (a folder missing, a full disk, the rows not all handed in): the file's path in the
    message. The writer removed its file."""


class MapWriter:
    """The .ao.map written row by row (fss_ao_map_open, _write, _close, _abort): blocks of int32 rows in
    file order (the top first); the same file byte for byte (zlib's deflate at `level`, as zlib.compressobj(level)),
    compressed on a thread beside the caller when threads_of(threads) is 2 or more, else in write(). close() raises
    MapError (the file removed) when not every row was written or a write failed; abort() removes the file. by: 'C++
    (n threads)'; map_stats: what close() reported."""

    def __init__(self, path, W, H, level=1, threads=None):
        self.path, self.W, self.H = str(path), int(W), int(H)
        self.threads = threads_of(threads)
        self.by = f"C++ ({self.threads} thread{'s' if self.threads != 1 else ''})"
        self.map_stats = {}
        self._dll = loaded()
        self._h = None
        self._msg = ctypes.create_string_buffer(MESSAGE_BYTES)
        h = c_void_p()
        rc = self._dll.fss_ao_map_open(self.path, self.W, self.H, int(level), self.threads, byref(h), self._msg,
                                       MESSAGE_BYTES)
        if rc != 0:
            raise MapError(f'writing the map: {_png_text(rc, self._msg)}')
        self._h = h

    def write(self, block):
        b = np.asarray(block)
        if not b.shape[0]:
            return
        if b.ndim != 2 or b.shape[1] != self.W:
            raise ValueError(f'{self.path}: rows of shape {b.shape[1:]}, the map is {self.W} wide')
        if b.dtype != np.int32 or b.strides[1] != 4 or b.strides[0] % 4:
            b = np.ascontiguousarray(b, '<i4')
        if self._h is None:
            raise MapError(f'writing the map: {self.path}: the writer is closed')
        stride = b.strides[0] // 4 if b.shape[0] > 1 else self.W
        rc = self._dll.fss_ao_map_write(self._h, _addr(b) if b.size else None, int(b.shape[0]), int(stride),
                                        self._msg, MESSAGE_BYTES)
        if rc != 0:
            raise MapError(f'writing the map: {_png_text(rc, self._msg)}')

    def close(self):
        if self._h is None:
            raise MapError(f'writing the map: {self.path}: the writer is closed')
        st = MapStats()
        h, self._h = self._h, None
        rc = self._dll.fss_ao_map_close(h, byref(st), self._msg, MESSAGE_BYTES)
        self.map_stats = st.as_dict()
        if rc != 0:
            raise MapError(f'writing the map: {_png_text(rc, self._msg)}')

    def abort(self):
        h, self._h = self._h, None
        if h:
            self._dll.fss_ao_map_abort(h)

    def __del__(self):
        try:
            self.abort()
        except Exception:
            pass


# ---------------------------------------------------------------------------------------------------------------------
# Refresh's scene rule and mesh hash (interface version 6, bake-post-native journal Sessions 4 and 5), for
# ao_bake_store._rule_tools (near, against) and ao_bake_core.mesh_hash
# ---------------------------------------------------------------------------------------------------------------------

def _p(a):
    return _addr(a) if a.size else None


class SceneRule:
    """One Refresh pass's candidates as fss_ao_scene_near and fss_ao_scene_moves read them: corners (n, 8, 3) their
    bound_box, now (n, 4, 4) their matrix_world after motion(), M (n, poses, 4, 4) and moving (n,) motion()'s,
    occ_rows (k,) the occluders' rows in the order of their names; ortho_tol and motion_tol: ao_bake_store's ORTHO_TOL
    and MOTION_TOL. stats: what the last near() or moves() reported (how close a gap came to its distance)."""

    def __init__(self, corners, now, M, moving, occ_rows, ortho_tol, motion_tol):
        n = len(corners)
        P = int(np.shape(M)[1]) if n else 1
        self.corners = np.ascontiguousarray(np.asarray(corners, np.float64).reshape(n, 8, 3))
        self.now = np.ascontiguousarray(np.asarray(now, np.float64).reshape(n, 4, 4))
        self.M = np.ascontiguousarray(np.asarray(M, np.float64).reshape(n, P, 4, 4))
        self.moving = np.ascontiguousarray(np.asarray(moving, bool).reshape(n)).view(np.uint8)
        self.occ_rows = np.ascontiguousarray(np.asarray(occ_rows, np.int64).reshape(-1))
        self.struct = SceneStruct(n_rows=n, n_poses=P, M=_p(self.M), moving=_p(self.moving), now=_p(self.now),
                                  corners=_p(self.corners), n_occ=len(self.occ_rows), occ_rows=_p(self.occ_rows),
                                  ortho_tol=float(ortho_tol), motion_tol=float(motion_tol))
        self.stats = {}

    def near(self, rows, which, distance, self_occ, threads=None):
        """fss_ao_scene_near: for each object (its row, which 0 'now' or 1 'swept', its distance, its index among the
        occluders or -1) the occluders kept (indices among them, in their order) and their gaps (m)."""
        dll = loaded()
        r = np.ascontiguousarray(rows, np.int64).reshape(-1)
        n = len(r)
        w = np.ascontiguousarray(which, np.int64).reshape(n)
        d = np.ascontiguousarray(distance, np.float64).reshape(n)
        s = np.ascontiguousarray(self_occ, np.int64).reshape(n)
        offsets = np.zeros(n + 1, np.int64)
        cap = max(64, 8 * n)
        while True:
            occ = np.empty(cap, np.int64)
            gap = np.empty(cap, np.float64)
            st = NearStats()
            rc = dll.fss_ao_scene_near(byref(self.struct), n, _p(r), _p(w), _p(d), _p(s), threads_of(threads),
                                       _addr(offsets), _addr(occ), _addr(gap), cap, byref(st))
            if rc == E_SPACE and int(offsets[n]) > cap:
                cap = int(offsets[n])
                continue
            _check(rc, 'scene_near')
            break
        self.stats = dict(closest_world=st.closest_world, closest_own=st.closest_own, within=int(st.within),
                          world_tests=int(st.world_tests), own_tests=int(st.own_tests))
        return [(occ[offsets[q]:offsets[q + 1]], gap[offsets[q]:offsets[q + 1]]) for q in range(n)]

    def moves(self, pairs, threads=None):
        """fss_ao_scene_moves: for each (row a, row b) pair whether b moves against a (decision 59), as a bool array,
        and which pairs could not be told (a's matrix at the current frame singular: np.linalg.inv raises for them, as
        the Python code did). The inverse of each a's matrix is numpy's (np.linalg.inv), for the pairs where one
        moves."""
        dll = loaded()
        pr = np.ascontiguousarray(np.asarray(pairs, np.int64).reshape(-1, 2))
        out = np.zeros(len(pr), np.uint8)
        singular = np.zeros(len(pr), bool)
        if not len(pr):
            return out.astype(bool), singular
        mv = self.moving.view(bool)
        need = np.unique(pr[mv[pr[:, 0]] | mv[pr[:, 1]], 0])
        inv = np.zeros((max(len(self.M), 1), 4, 4), np.float64)
        if len(need):
            try:
                inv[need] = np.linalg.inv(self.M[need, 0])
            except np.linalg.LinAlgError:  # one at a time: the singular ones marked
                bad = []
                for r in need.tolist():
                    try:
                        inv[r] = np.linalg.inv(self.M[r, 0])
                    except np.linalg.LinAlgError:
                        bad.append(r)
                singular = np.isin(pr[:, 0], bad) & (mv[pr[:, 0]] | mv[pr[:, 1]])
        closest = c_double(0.0)
        _check(dll.fss_ao_scene_moves(byref(self.struct), len(pr), _addr(pr), _addr(inv), threads_of(threads),
                                      _addr(out), byref(closest)), 'scene_moves')
        self.stats = dict(closest_motion=closest.value, pairs=len(pr), moving_pairs=int(
            (mv[pr[:, 0]] | mv[pr[:, 1]]).sum()))
        return out.astype(bool) & ~singular, singular


def mesh_hash(tris, co, cn, threads=None, impl=0):
    """fss_ao_mesh_hash: the SHA-1 (40 hex digits) of the triangles as int32, the positions as float32 and the corner
    normals rounded to 4 decimals as float32 (ao_bake_core.mesh_hash's bytes). impl 0: the CPU's SHA instructions when
    it has them; 1: plain C++; 2: the SHA instructions (CopyError without them)."""
    dll = loaded()
    t = np.ascontiguousarray(tris, np.int64)
    c = np.ascontiguousarray(co, np.float64)
    n = np.ascontiguousarray(cn, np.float64)
    out = (ctypes.c_uint8 * 20)()
    _check(dll.fss_ao_mesh_hash(_p(t), t.size, _p(c), c.size, _p(n), n.size, threads_of(threads), int(impl), out),
           'mesh_hash')
    return bytes(out).hex()


def own_boxes(lo, hi, mats, ortho_tol):
    """Tests: fss_ao_scene_boxes, the own boxes (centres, axes, halves, ok) of bounds lo, hi (..., 3) placed by
    mats (..., 4, 4)."""
    dll = loaded()
    mats = np.asarray(mats, np.float64)
    shape = mats.shape[:-2]
    m = np.ascontiguousarray(mats.reshape(-1, 4, 4))
    k = len(m)
    lo = np.ascontiguousarray(np.broadcast_to(np.asarray(lo, np.float64), shape + (3,)).reshape(k, 3))
    hi = np.ascontiguousarray(np.broadcast_to(np.asarray(hi, np.float64), shape + (3,)).reshape(k, 3))
    c, a, h, ok = np.empty((k, 3)), np.empty((k, 3, 3)), np.empty((k, 3)), np.empty(k, np.uint8)
    _check(dll.fss_ao_scene_boxes(k, _p(lo), _p(hi), _p(m), float(ortho_tol), _p(c), _p(a), _p(h), _p(ok)),
           'scene_boxes')
    return c.reshape(shape + (3,)), a.reshape(shape + (3, 3)), h.reshape(shape + (3,)), ok.astype(bool).reshape(shape)


def box_gaps(box, centres, axes, halves):
    """Tests: fss_ao_scene_gaps, the separating-axis gaps of the own box (centre, unit axes as columns, half sizes) to k
    others."""
    dll = loaded()
    c, U, e = (np.ascontiguousarray(x, np.float64) for x in box)
    cs = np.ascontiguousarray(centres, np.float64).reshape(-1, 3)
    k = len(cs)
    ax = np.ascontiguousarray(axes, np.float64).reshape(k, 3, 3)
    hs = np.ascontiguousarray(halves, np.float64).reshape(k, 3)
    out = np.empty(k, np.float64)
    _check(dll.fss_ao_scene_gaps(_addr(c), _addr(U), _addr(e), k, _p(cs), _p(ax), _p(hs), _p(out)), 'scene_gaps')
    return out


# ---------------------------------------------------------------------------------------------------------------------
# Test entry points (tests/test_ao_copy_native.py)
# ---------------------------------------------------------------------------------------------------------------------

def read(prep, tri_normal, surface_cos, surface, tri_ids, bary):
    """copy_master's read() in C++: (values, clamped mask)."""
    dll = loaded()
    n = len(tri_ids)
    out = np.empty(n, np.float64)
    cl = np.zeros(n, np.uint8)
    s, tn = prep.struct(tri_normal, surface_cos, surface)
    t = np.ascontiguousarray(tri_ids, np.int64)
    b = np.ascontiguousarray(bary, np.float64)
    _check(dll.fss_ao_copy_read(ctypes.byref(s), n, _addr(t), _addr(b), _addr(out), _addr(cl)), 'read')
    del tn
    return out, cl.astype(bool)


def raster(uvpx, gw, gh, level, gx, gy):
    """rasterize_ids' owners in C++ (the counts are not computed)."""
    dll = loaded()
    uv = np.ascontiguousarray(uvpx, np.float64)
    own = np.empty((gh * level, gw * level), np.int64)
    _check(dll.fss_ao_copy_raster(_addr(uv), len(uv), int(gx), int(gy), int(gw), int(gh), int(level), _addr(own)),
           'raster')
    return own


def total(a):
    """np.add.reduce of a float64 array as the DLL computes it."""
    a = np.ascontiguousarray(a, np.float64)
    return float(load().fss_ao_copy_sum(_addr(a), len(a)))


# Apply's Occlusion (interface version 10, light-occlusion journal decisions 38 and 39)

OCCLUSION_FORMULAS = {'AO_LO_MIX': 1, 'AO_BASE_LOM': 2}  # fss_ao_occlusion's formula numbers


def occlusion(ao, lo, no_lo, formula, level, contrast, pivot, base, threads=None, out=None):
    """fss_ao_occlusion: the AO and the LO (uint16, the same 2-D shape) combined per texel by `formula` ('AO_LO_MIX':
    base x AO + (1 - base) x M, 'AO_BASE_LOM': AO x (base + (1 - base) x M), M = min(1, level x (LO / pivot) ^
    contrast)), quantized as Apply quantizes (rint of the value clipped to 0..1 x 65535); no_lo (bool, may be None):
    the texels without an LO value, which keep the AO. Returns out (uint16; may be ao itself)."""
    dll = loaded()
    a = np.ascontiguousarray(ao, np.uint16)
    lo_ = np.ascontiguousarray(lo, np.uint16)
    if a.ndim != 2 or lo_.shape != a.shape:
        raise ValueError('occlusion: the AO and the LO of one 2-D shape')
    H, W = a.shape
    m = None if no_lo is None else np.ascontiguousarray(np.broadcast_to(no_lo, (H, W)), np.uint8)
    if out is None:
        out = np.empty((H, W), np.uint16)
    elif out.dtype != np.uint16 or out.shape != (H, W) or not out.flags['C_CONTIGUOUS']:
        raise ValueError('occlusion: out a contiguous uint16 array of the shape of the AO')
    _check(dll.fss_ao_occlusion(_addr(a), _addr(lo_), None if m is None else _addr(m), W, H,
                                OCCLUSION_FORMULAS[formula], float(level), float(contrast), float(pivot), float(base),
                                threads_of(threads), _addr(out)), 'occlusion')
    return out


# ---------------------------------------------------------------------------------------------------------------------
# To Master from a source (interface version 15, bake panel journal hand-off 3c)
# ---------------------------------------------------------------------------------------------------------------------

BLEND_MODES = {'LIGHTEST': 0, 'DARKEST': 1, 'MULTIPLY': 2, 'AVERAGE': 3}


class Texture:
    """A texture file's stored values for fss_ao_source_window, row 0 the bottom (v = 0): pixels (H, W) or (H, W, C)
    uint16 as the C++ PNG reader gives them (bits 8 or 16: a value is pixels / 255 or / 65535), or float32 (H, W, S)
    as Blender gives another format (Non-Color), its components `channels` of the S per texel."""

    def __init__(self, pixels, bits=None, channels=None):
        px = np.ascontiguousarray(pixels)
        if px.ndim == 2:
            px = px[:, :, None]
        if px.ndim != 3:
            raise ValueError('Texture: pixels (H, W) or (H, W, C)')
        H, W, S = px.shape
        if px.dtype == np.uint16:
            if bits not in (8, 16):
                raise ValueError('Texture: uint16 pixels of 8 or 16 bits')
            kind, div = 0, 65535.0 if bits == 16 else 255.0
        elif px.dtype == np.float32:
            kind, div = 1, 1.0
        else:
            raise ValueError('Texture: uint16 or float32 pixels')
        ch = list(range(S)) if channels is None else [int(c) for c in channels]
        if not 1 <= len(ch) <= 4 or any(c < 0 or c >= S for c in ch):
            raise ValueError('Texture: 1 to 4 components of the texel')
        self.pixels, self.C = px, len(ch)
        self.struct = TextureStruct(_addr(px), kind, W, H, S, len(ch), (c_int64 * 4)(*(ch + [0] * (4 - len(ch)))),
                                    div)


class Source:
    """A layer's source for fss_ao_source_window (ao_bake_source.Plan): kind 'CONSTANT' (value: n_out values as
    stored), 'COLOR' (corners (T, 3, D) linear colours; srgb: the RGB sRGB-encoded) or 'TEXTURE' (corners (T, 3, 2)
    UVs, textures [Texture], tex_of (T,) each triangle's); n_out 1 (comp: 0 to 3, a grey layer's component) or 3
    (RGB)."""

    KINDS = {'CONSTANT': 0, 'COLOR': 1, 'TEXTURE': 2}

    def __init__(self, kind, n_out, comp=0, srgb=False, value=None, corners=None, textures=(), tex_of=None):
        self.n_out = int(n_out)
        self._keep = []
        val = cor = tof = tex = None
        D = T = 0
        if kind == 'CONSTANT':
            val = np.ascontiguousarray(np.resize(np.asarray(value, np.float64), self.n_out), np.float64)
        else:
            cor = np.ascontiguousarray(corners, np.float64)
            if cor.ndim != 3 or cor.shape[1] != 3:
                raise ValueError('Source: corners (T, 3, D)')
            T, D = cor.shape[0], cor.shape[2]
        if kind == 'TEXTURE':
            textures = list(textures)
            tex = (TextureStruct * len(textures))(*[t.struct for t in textures])
            tof = np.ascontiguousarray(tex_of, np.int64)
            if tof.shape != (T,):
                raise ValueError('Source: a texture per triangle')
            self._keep += textures
        self._keep += [val, cor, tof, tex]
        self.struct = SourceStruct(self.KINDS[kind], self.n_out, -1 if self.n_out == 3 else int(comp), int(bool(srgb)),
                                   None if val is None else _addr(val), None if cor is None else _addr(cor), D, T,
                                   None if tex is None else ctypes.addressof(tex), len(textures) if tex else 0,
                                   None if tof is None else _addr(tof))


def _rows_view(a, dtype, h, w):
    """A window's view of a band (h, w) with C-ordered rows (a row stride, columns contiguous): its address and the
    row stride in values."""
    if a.dtype != dtype or a.shape != (h, w) or a.strides[1] != a.itemsize or a.strides[0] % a.itemsize:
        raise ValueError(f'source_window: a ({h}, {w}) {np.dtype(dtype).name} view with contiguous columns')
    return a.ctypes.data, a.strides[0] // a.itemsize


def source_window(sources, x0, y0, w, h, values, baked, core=None, skirt=None, threads=None):
    """fss_ao_source_window: the texels of a w x h window at x0, y0 of a master from their sources (Source, in the
    order of the images in values and baked: (h, w) uint16 and bool views of the bands, one row stride). core: (own
    (h, w) int64 from raster_window, sel (n,) the indices it gives into uv and tri, uv (T, 3, 2) master px, tri (T,)
    the master triangles) or None; skirt: (own, sel, uv (S, 3, 2), src (S,), weights (S, 3, 3) of its corners in its
    source triangle, ok (h, w) bool) or None. Returns (core texels, skirt texels) written."""
    dll = loaded()
    w, h = int(w), int(h)
    srcs = list(sources)
    arr = (SourceStruct * len(srcs))(*[s.struct for s in srcs])
    n_out = sum(s.n_out for s in srcs)
    if len(values) != n_out or len(baked) != n_out:
        raise ValueError('source_window: an image per output of the sources')
    v_addr, b_addr, strides = [], [], set()
    for v, b in zip(values, baked):
        a, st = _rows_view(v, np.uint16, h, w)
        v_addr.append(a)
        strides.add(st)
        a, st = _rows_view(b, np.bool_, h, w)
        b_addr.append(a)
        strides.add(st)
    if len(strides) != 1:
        raise ValueError('source_window: the images of one row stride')
    keep = []

    def i64(a):
        a = np.ascontiguousarray(a, np.int64)
        keep.append(a)
        return a

    def f64(a):
        a = np.ascontiguousarray(a, np.float64)
        keep.append(a)
        return a

    c_own = c_sel = c_uv = c_tri = None
    n_core = 0
    if core is not None:
        own, sel, uv, tri = core
        c_own, c_sel, c_uv, c_tri = i64(own), i64(sel), f64(uv), i64(tri)
        if c_own.shape != (h, w):
            raise ValueError('source_window: the core owners of the window')
        n_core = len(c_uv)
    s_own = s_sel = s_uv = s_src = s_w = s_ok = None
    n_skirt = 0
    if skirt is not None:
        own, sel, uv, src, wts, ok = skirt
        s_own, s_sel, s_uv, s_src, s_w = i64(own), i64(sel), f64(uv), i64(src), f64(wts)
        s_ok = np.ascontiguousarray(ok, np.bool_)
        keep.append(s_ok)
        if s_own.shape != (h, w) or s_ok.shape != (h, w):
            raise ValueError('source_window: the skirt owners of the window')
        n_skirt = len(s_uv)
    cnt = np.zeros(2, np.int64)
    pv = (c_void_p * n_out)(*v_addr)
    pb = (c_void_p * n_out)(*b_addr)

    def ad(a):
        return None if a is None or not a.size else _addr(a)

    _check(dll.fss_ao_source_window(ctypes.addressof(arr), len(srcs), int(x0), int(y0), w, h,
                                    None if c_own is None else _addr(c_own), ad(c_sel), ad(c_uv), ad(c_tri), n_core,
                                    None if s_own is None else _addr(s_own), ad(s_sel), ad(s_uv), ad(s_src), ad(s_w),
                                    n_skirt, None if s_ok is None else _addr(s_ok), ctypes.addressof(pv),
                                    ctypes.addressof(pb), strides.pop(), threads_of(threads), _addr(cnt)),
           'source_window')
    return int(cnt[0]), int(cnt[1])


def source_blend(old, src, codes, mode, weight, srgb, threads=None):
    """fss_ao_source_blend: Blend with Master (decision 19) of rows of 16-bit values: where the code's filled bit is
    set, the method's value of old (the master's) and src (the source's), in linear for srgb's Multiply and Average;
    elsewhere old. Returns a new uint16 array of old's shape."""
    dll = loaded()
    o = np.ascontiguousarray(old, np.uint16)
    s = np.ascontiguousarray(src, np.uint16)
    c = np.ascontiguousarray(codes, np.int32)
    if s.shape != o.shape or c.shape != o.shape:
        raise ValueError('source_blend: old, src and codes of one shape')
    out = np.empty(o.shape, np.uint16)
    _check(dll.fss_ao_source_blend(_addr(o), _addr(s), _addr(c), int(o.size), BLEND_MODES[mode], float(weight),
                                   int(bool(srgb)), threads_of(threads), _addr(out)), 'source_blend')
    return out


def source_srgb(values, decode=False):
    """fss_ao_source_srgb (tests): the sRGB curve of the C++ blend and window (ao_bake_core.srgb_encode and
    srgb_decode)."""
    dll = loaded()
    v = np.ascontiguousarray(values, np.float64)
    out = np.empty(v.shape, np.float64)
    _check(dll.fss_ao_source_srgb(_addr(v), int(v.size), int(bool(decode)), _addr(out)), 'source_srgb')
    return out


# ---------------------------------------------------------------------------------------------------------------------
# The Normal layer (interface version 16, bake panel journal hand-off 6)
# ---------------------------------------------------------------------------------------------------------------------

NORMAL_SPACES = {'TANGENT': 0, 'OBJECT': 1}


class NormalSource:
    """A normal layer's source for normal_master: kind 'MESH' (normal: the corner normals (T, 3, 3), object space) or
    'MAP' (also uv (T, 3, 2), textures [Texture] of 3 or 4 components and tex_of (T,); space 'TANGENT' with tangent
    (T, 3, 3) and sign (T, 3), the corners' MikkTSpace frame of that UV map; or 'OBJECT')."""

    def __init__(self, kind, normal, space='TANGENT', uv=None, tangent=None, sign=None, textures=(), tex_of=None):
        nm = np.ascontiguousarray(normal, np.float64)
        if nm.ndim != 3 or nm.shape[1:] != (3, 3):
            raise ValueError('NormalSource: corner normals (T, 3, 3)')
        T = nm.shape[0]
        self._keep = [nm]
        uv_ = tg = sg = tof = tex = None
        n_tex = 0
        if kind == 'MAP':
            uv_ = np.ascontiguousarray(uv, np.float64)
            if uv_.shape != (T, 3, 2):
                raise ValueError('NormalSource: corner UVs (T, 3, 2)')
            if space == 'TANGENT':
                tg = np.ascontiguousarray(tangent, np.float64)
                sg = np.ascontiguousarray(sign, np.float64)
                if tg.shape != (T, 3, 3) or sg.shape != (T, 3):
                    raise ValueError('NormalSource: corner tangents (T, 3, 3) and signs (T, 3)')
            textures = list(textures)
            if not textures or any(t.C < 3 for t in textures):
                raise ValueError('NormalSource: textures of 3 or 4 components')
            tex = (TextureStruct * len(textures))(*[t.struct for t in textures])
            n_tex = len(textures)
            tof = np.ascontiguousarray(tex_of, np.int64)
            if tof.shape != (T,):
                raise ValueError('NormalSource: a texture per triangle')
            self._keep += textures
        elif kind != 'MESH':
            raise ValueError(f'NormalSource: no kind {kind}')
        self._keep += [uv_, tg, sg, tof, tex]
        self.struct = NormalSourceStruct(0 if kind == 'MESH' else 1, NORMAL_SPACES[space], T, _addr(nm),
                                         None if tg is None else _addr(tg), None if sg is None else _addr(sg),
                                         None if uv_ is None else _addr(uv_),
                                         None if tex is None else ctypes.addressof(tex), n_tex,
                                         None if tof is None else _addr(tof))


def normal_master(source, muv, codes, out=None, have=None, threads=None):
    """fss_ao_normal_master: every filled texel of the map (codes (H, W) int32, row 0 the bottom) without a value
    (have None, or have 0) takes the source's normal at its centre on its face (muv (T, 3, 2) master px); out (H, W, 3)
    float32 (made when None), texels the map does not fill 0. Returns (out, counts dict)."""
    dll = loaded()
    c = np.ascontiguousarray(codes, np.int32)
    H, W = c.shape
    mu = np.ascontiguousarray(muv, np.float64)
    if mu.ndim != 3 or mu.shape[1:] != (3, 2) or mu.shape[0] < source.struct.n_tris:
        raise ValueError('normal_master: the master px of every triangle of the source')
    if out is None:
        out = np.zeros((H, W, 3), np.float32)
    if out.dtype != np.float32 or out.shape != (H, W, 3) or not out.flags.c_contiguous:
        raise ValueError('normal_master: out (H, W, 3) float32, contiguous')
    if have is not None and (have.dtype != np.uint8 or have.shape != (H, W) or not have.flags.c_contiguous):
        raise ValueError('normal_master: have (H, W) uint8, contiguous')
    cnt = np.zeros(3, np.int64)
    _check(dll.fss_ao_normal_master(byref(source.struct), _addr(mu), _addr(c), W, H,
                                    None if have is None else _addr(have), threads_of(threads), _addr(out),
                                    _addr(cnt)), 'normal_master')
    return out, dict(filled=int(cnt[0]), written=int(cnt[1]), no_face=int(cnt[2]))


def normal_tile(core, skirt, skirt_ok, x0, y0, vals, have, baked=None, threads=None):
    """fss_ao_normal_tile: a Cycles Normal bake's tile (core and skirt (h, w, 4) float32 RGBA, row 0 the bottom, R < 0
    where nothing was baked; either None) into vals (H, W, 3) float32 and have (H, W) uint8 at x0, y0 (the core's
    texels, else the skirt's where skirt_ok); baked: the tile's (h, w) bool view of a band, set where written.
    Returns (core texels, skirt texels)."""
    dll = loaded()
    a = core if core is not None else skirt
    h, w = a.shape[:2]
    H, W = have.shape
    keep = []

    def f32(x):
        if x is None:
            return None
        x = np.ascontiguousarray(x, np.float32)
        if x.shape != (h, w, 4):
            raise ValueError('normal_tile: core and skirt (h, w, 4) float32')
        keep.append(x)
        return _addr(x)
    ok = None
    if skirt is not None:
        ok = np.ascontiguousarray(skirt_ok)
        ok = ok.view(np.uint8) if ok.dtype == np.bool_ else np.ascontiguousarray(ok, np.uint8)
        keep.append(ok)
    b_addr, b_stride = (None, w) if baked is None else _rows_view(baked, np.bool_, h, w)
    cnt = np.zeros(2, np.int64)
    _check(dll.fss_ao_normal_tile(f32(core), f32(skirt), None if ok is None else _addr(ok), w, h, int(x0), int(y0), W,
                                  H, _addr(vals), _addr(have), b_addr, b_stride, threads_of(threads), _addr(cnt)),
           'normal_tile')
    return int(cnt[0]), int(cnt[1])


def normal_grow(codes, vals, have, steps, threads=None):
    """fss_ao_normal_grow: the map's filled texels without a value (have 0) take their neighbours' normalized mean,
    step by step up to `steps`; vals (H, W, 3) float32 and have (H, W) uint8 in place. Returns (grown, left)."""
    dll = loaded()
    c = np.ascontiguousarray(codes, np.int32)
    H, W = c.shape
    for a, dt, sh in ((vals, np.float32, (H, W, 3)), (have, np.uint8, (H, W))):
        if a.dtype != dt or a.shape != sh or not a.flags.c_contiguous:
            raise ValueError('normal_grow: vals (H, W, 3) float32 and have (H, W) uint8, contiguous')
    cnt = np.zeros(2, np.int64)
    _check(dll.fss_ao_normal_grow(_addr(c), W, H, _addr(vals), _addr(have), int(steps), threads_of(threads),
                                  _addr(cnt)), 'normal_grow')
    return int(cnt[0]), int(cnt[1])


NORMAL_EFFORT = 7  # libjxl's effort for the normal master (as ao_bake_jxl.EFFORT)


def normal_write(path, rgb, effort=NORMAL_EFFORT, threads=None):
    """fss_ao_normal_write: rgb (H, W, 3) float32, row 0 the bottom, as a lossless float32 JPEG XL at path. Returns the
    file's bytes."""
    dll = loaded()
    a = np.ascontiguousarray(rgb, np.float32)
    if a.ndim != 3 or a.shape[2] != 3:
        raise ValueError('normal_write: rgb (H, W, 3)')
    H, W = a.shape[:2]
    msg = ctypes.create_string_buffer(MESSAGE_BYTES)
    n = c_int64(0)
    rc = dll.fss_ao_normal_write(_jxl().LIB_DIR, str(path), W, H, _addr(a), int(effort), threads_of(threads),
                                 byref(n), msg, MESSAGE_BYTES)
    if rc != 0:
        raise CopyError(f"normal_write: {msg.value.decode('utf-8', 'replace') or ERRORS.get(rc, rc)}")
    return int(n.value)


def normal_write_tiles(path, rgb, effort=NORMAL_EFFORT, threads=None, stats=None, stream=True):
    """Interface 18 (bake panel journal Session 30): fss_ao_normal_write_tiles: rgb (H, W, 3) float32, row 0 the
    bottom, any C-contiguous array (a numpy.memmap of a page file: it is read a rectangle at a time), written in
    libjxl's groups with its output streamed to path. Returns the file's bytes; stats (a dict) gets regions and
    most_held (bytes of the rectangles held at once)."""
    dll = loaded()
    if not (isinstance(rgb, np.ndarray) and rgb.dtype == np.float32 and rgb.ndim == 3 and rgb.shape[2] == 3
            and rgb.flags['C_CONTIGUOUS']):
        raise ValueError('normal_write_tiles: rgb (H, W, 3) float32, C-contiguous')
    H, W = rgb.shape[:2]
    msg = ctypes.create_string_buffer(MESSAGE_BYTES)
    n = c_int64(0)
    st = (c_int64 * 2)()
    rc = dll.fss_ao_normal_write_tiles(_jxl().LIB_DIR, str(path), W, H, _addr(rgb), int(effort), threads_of(threads),
                                       1 if stream else 0, byref(n), st, msg, MESSAGE_BYTES)
    if rc != 0:
        raise CopyError(f"normal_write_tiles: {msg.value.decode('utf-8', 'replace') or ERRORS.get(rc, rc)}")
    if stats is not None:
        stats.update(regions=int(st[0]), most_held=int(st[1]))
    return int(n.value)


def normal_read(path, threads=None):
    """fss_ao_normal_read: a normal master's file as (H, W, 3) float32, row 0 the bottom."""
    dll = loaded()
    msg = ctypes.create_string_buffer(MESSAGE_BYTES)
    W, H = c_int64(0), c_int64(0)
    rc = dll.fss_ao_normal_read(_jxl().LIB_DIR, str(path), byref(W), byref(H), None, 0, threads_of(threads), msg,
                                MESSAGE_BYTES)
    if rc != E_SPACE:
        raise CopyError(f"normal_read: {msg.value.decode('utf-8', 'replace') or ERRORS.get(rc, rc)}")
    out = np.empty((H.value, W.value, 3), np.float32)
    rc = dll.fss_ao_normal_read(_jxl().LIB_DIR, str(path), byref(W), byref(H), _addr(out), int(out.size),
                                threads_of(threads), msg, MESSAGE_BYTES)
    if rc != 0:
        raise CopyError(f"normal_read: {msg.value.decode('utf-8', 'replace') or ERRORS.get(rc, rc)}")
    return out


class PagedNormal:
    """Interface 18 (bake panel hand-off 7): a normal master decoded by fss_ao_normal_open into a tiled page file
    (12 bytes a texel, tiles of `tile` px), memory-mapped read-only for normal_apply; close() unmaps it and removes
    the file. Never held whole in memory: the system pages in the tiles From Master reads."""

    def __init__(self, path, page, threads=None, tile=256):
        import mmap
        dll = loaded()
        W, H = normal_size(path)
        st = OpenStats()
        msg = ctypes.create_string_buffer(MESSAGE_BYTES)
        rc = dll.fss_ao_normal_open(_jxl().LIB_DIR, str(path), str(page), int(W), int(H), int(tile),
                                    threads_of(threads), byref(st), msg, MESSAGE_BYTES)
        if rc != 0:
            raise OpenError(f"opening the normal master: {msg.value.decode('utf-8', 'replace') or ERRORS.get(rc, rc)}")
        self.path, self.page, self.W, self.H, self.tile = path, page, int(W), int(H), int(tile)
        self.tiles_x = -(-self.W // self.tile)
        self.stats = dict(seconds=round(st.seconds, 3), decode_threads=int(st.decode_threads),
                          most_open_tile_rows=int(st.most_open_tile_rows))
        self._f = open(page, 'rb')
        self._mm = mmap.mmap(self._f.fileno(), 0, access=mmap.ACCESS_READ)
        self._arr = np.frombuffer(self._mm, np.uint8)

    def address(self):
        return self._arr.ctypes.data

    def texel(self, y, x):
        """The master's normal at texel (y, x) (tests)."""
        T = self.tile
        i = ((y // T) * self.tiles_x + x // T) * T * T + (y % T) * T + x % T
        return np.frombuffer(self._mm, np.float32, 3, i * 12).copy()

    def close(self):
        if self._mm is not None:
            self._arr = None
            self._mm.close()
            self._mm = None
            self._f.close()
            try:
                os.remove(self.page)
            except OSError:
                pass


def normal_size(path, threads=None):
    """(W, H) of a normal master's file (fss_ao_normal_read without a buffer: nothing decoded)."""
    dll = loaded()
    msg = ctypes.create_string_buffer(MESSAGE_BYTES)
    W, H = c_int64(0), c_int64(0)
    rc = dll.fss_ao_normal_read(_jxl().LIB_DIR, str(path), byref(W), byref(H), None, 0, threads_of(threads), msg,
                                MESSAGE_BYTES)
    if rc != E_SPACE:
        raise CopyError(f"normal_size: {msg.value.decode('utf-8', 'replace') or ERRORS.get(rc, rc)}")
    return int(W.value), int(H.value)


def resample(src, dst, face_map, fill, out, threads=None):
    """fss_ao_resample (interface 18): src's values (a MasterStruct) read for every filled texel of dst's map (a
    MasterStruct) at its point on face face_map[f] of src, written into out (an address of uint16 in dst's layout:
    its tiles for a paged dst); fill elsewhere. Returns the counts (filled, read, without a source face)."""
    dll = loaded()
    fm = np.ascontiguousarray(face_map, np.int64)
    cnt = np.zeros(3, np.int64)
    _check(dll.fss_ao_resample(byref(src), byref(dst), _addr(fm), len(fm), int(fill), threads_of(threads), out,
                               _addr(cnt)), 'resample')
    return dict(filled=int(cnt[0]), read=int(cnt[1]), no_face=int(cnt[2]))


class NormalPart:
    """One object's triangles of a texture set for normal_apply: uv (T, 3, 2) the target's UV map, normal (T, 3, 3)
    corner normals, tangent (T, 3, 3) and sign (T, 3) of the target's UV map (tangent space), muv (T, 3, 2) master px
    (NaN rows: a face without a master), master (mH, mW, 3) float32 or None; write: its texels written; label: the
    owner value it writes. Interface 18: master a PagedNormal (fss_ao_normal_open's page file, read in its tiles)."""

    def __init__(self, uv, normal, tangent=None, sign=None, muv=None, master=None, write=True, label=0):
        uv_ = np.ascontiguousarray(uv, np.float64)
        T = uv_.shape[0]
        nm = np.ascontiguousarray(normal, np.float64)
        if uv_.shape != (T, 3, 2) or nm.shape != (T, 3, 3):
            raise ValueError('NormalPart: uv (T, 3, 2) and normal (T, 3, 3)')
        tg = None if tangent is None else np.ascontiguousarray(tangent, np.float64)
        sg = None if sign is None else np.ascontiguousarray(sign, np.float64)
        mu = None if muv is None else np.ascontiguousarray(muv, np.float64)
        tile = tiles_x = 0
        if isinstance(master, PagedNormal):
            ms, addr = master, master.address()
            mH, mW, tile, tiles_x = master.H, master.W, master.tile, master.tiles_x
        else:
            ms = None if master is None else np.ascontiguousarray(master, np.float32)
            addr = None if ms is None else _addr(ms)
            mH, mW = (ms.shape[0], ms.shape[1]) if ms is not None else (0, 0)
        self._keep = [uv_, nm, tg, sg, mu, ms]
        self.struct = NormalPartStruct(T, _addr(uv_), _addr(nm), None if tg is None else _addr(tg),
                                       None if sg is None else _addr(sg), None if mu is None else _addr(mu),
                                       addr, mW, mH, int(bool(write)), int(label), int(tile), int(tiles_x))


def normal_apply(pixels, parts, maxv, padding, space, written=None, missing=None, owner=None, threads=None):
    """fss_ao_normal_apply: the parts' masters into pixels ((H, W, 3 or 4) uint16, row 0 the bottom, in place) in the
    tangent space of each part's UV map ('TANGENT', DirectX) or object space ('OBJECT'); written, missing (H, W) uint8
    and owner (H, W) uint16 filled when given. Returns the counts (inside, padding, missing, kept)."""
    dll = loaded()
    if pixels.dtype != np.uint16 or pixels.ndim != 3 or pixels.shape[2] not in (3, 4) or not pixels.flags.c_contiguous:
        raise ValueError('normal_apply: pixels (H, W, 3 or 4) uint16, contiguous')
    H, W, C = pixels.shape
    for a, dt in ((written, np.uint8), (missing, np.uint8), (owner, np.uint16)):
        if a is not None and (a.dtype != dt or a.shape != (H, W) or not a.flags.c_contiguous):
            raise ValueError('normal_apply: written, missing (H, W) uint8 and owner (H, W) uint16, contiguous')
    tgt = NormalTargetStruct(W, H, C, _addr(pixels), int(maxv), int(padding), NORMAL_SPACES[space],
                             None if written is None else _addr(written), None if missing is None else _addr(missing),
                             None if owner is None else _addr(owner))
    parts = list(parts)
    arr = (NormalPartStruct * max(1, len(parts)))(*[q.struct for q in parts])
    cnt = np.zeros(4, np.int64)
    _check(dll.fss_ao_normal_apply(byref(tgt), ctypes.addressof(arr), len(parts), threads_of(threads), _addr(cnt)),
           'normal_apply')
    return dict(inside=int(cnt[0]), padding=int(cnt[1]), missing=int(cnt[2]), kept=int(cnt[3]))
# The occlusion dither (interface version 17, occlusion-dither journal hand-off 2)
# ---------------------------------------------------------------------------------------------------------------------

DITHER_MIPS = 2  # FSS_AO_DITHER_MIPS: the model's mips dithered and compared
DITHER_STATS = ('valid', 'run_raw', 'run_dither', 'error_raw', 'error_dither', 'error_raw_max', 'error_dither_max',
                'most_moved', 'windows', 'moved')  # fss_ao_dither_model's figures per mip, in order


def _dither_args(values, mask, channel, what):
    if (not isinstance(values, np.ndarray) or values.dtype != np.uint16 or values.ndim not in (2, 3)
            or not values.flags['C_CONTIGUOUS']):
        raise ValueError(f'{what}: a C-contiguous uint16 array (H, W) or (H, W, C)')
    H, W = values.shape[:2]
    C = 1 if values.ndim == 2 else int(values.shape[2])
    if not 0 <= int(channel) < C:
        raise ValueError(f'{what}: channel {channel} of {C}')
    m = None if mask is None else np.ascontiguousarray(np.broadcast_to(mask, (H, W)), np.uint8)
    return H, W, C, m


def dither(values, mask=None, channel=0, bottom_up=True, threads=None):
    """fss_ao_dither, in place: the occlusion of values (uint16 (H, W) or (H, W, C), C-contiguous; the occlusion its
    component `channel`) dithered where the mask (bool (H, W), None: every texel) has a value and the model of MSFS's
    conversion shows a band. bottom_up: row 0 is the bottom (Apply's rows). Returns dict(texels in the mask, band
    texels, values changed, levels changed)."""
    dll = loaded()
    H, W, C, m = _dither_args(values, mask, channel, 'dither')
    counts = np.zeros(4, np.int64)
    _check(dll.fss_ao_dither(values.ctypes.data + 2 * int(channel), W, H, C, None if m is None else _addr(m),
                             int(bool(bottom_up)), threads_of(threads), _addr(counts)), 'dither')
    return dict(texels=int(counts[0]), band=int(counts[1]), changed=int(counts[2]), levels=int(counts[3]))


def dither_model(raw, dithered, mask=None, channel=0, bottom_up=True, threads=None):
    """fss_ao_dither_model (tests, the test package): raw and dithered (the same layout as dither's values) compared in
    the model's mips 0 to DITHER_MIPS. Returns (a dict of DITHER_STATS per mip, dict(other channels' values that
    differ, texels outside the mask whose value differs))."""
    dll = loaded()
    H, W, C, m = _dither_args(raw, mask, channel, 'dither_model')
    if not isinstance(dithered, np.ndarray) or dithered.dtype != np.uint16 or dithered.shape != raw.shape or \
            not dithered.flags['C_CONTIGUOUS']:
        raise ValueError("dither_model: dithered a C-contiguous uint16 array of the raw one's shape")
    out = np.zeros((DITHER_MIPS + 1) * len(DITHER_STATS) + 2, np.float64)
    _check(dll.fss_ao_dither_model(_addr(raw), _addr(dithered), W, H, C, int(channel),
                                   None if m is None else _addr(m), int(bool(bottom_up)), threads_of(threads),
                                   _addr(out)), 'dither_model')
    n = len(DITHER_STATS)
    mips = [{k: float(out[i * n + j]) for j, k in enumerate(DITHER_STATS)} for i in range(DITHER_MIPS + 1)]
    return mips, dict(other=int(out[-2]), outside=int(out[-1]))
