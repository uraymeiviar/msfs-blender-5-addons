# fss_ao_copy

The per-pixel work of AO Bake's Apply copy in C++: `fss_blender_tools/ao_bake_core.py`, `copy_master`, its inside
pixels (the L x L sub-samples, the raster of their owners, the master reads, the mean) and its padding pixels (the
reads of the hinged or own triangle, the mean). The add-on loads the DLL with ctypes (`fss_blender_tools/ao_bake_copy.py`).
Since interface version 2 it also opens a master for Apply (`open_master`): the JPEG XL image decoded by libjxl with
its thread runner and the `.ao.map` inflated by zlib, into the two tiled page files. Since interface version 3 it
writes and reads PNG files (`png_writer`, `read_png`): the writer compresses on several threads, so its files have
the former Python writer's pixels but other bytes (decision 4); the reader reads every filter. Since interface
version 4 it also does Apply's per-pixel work around the copy: the raster of triangle owners (`rasterize_ids`,
`raster_window`), the dilation into the padding (`dilate_ids`), the UV islands (`uv_islands`, and with the raster and
the dilation `island_labels`) and Soften Sharp Edges (reading the master as the copy does). Since interface version 5
it also does the bake's post-processing: the composition of a master's window (`compose_block`: the corner rule, the
nearest fill inside the island rectangles, the face map of the core and the skirt, the counts) and the `.ao.map`
writer (compressed on a thread beside the composition). Since interface version 6 it also does Refresh's scene-rule
geometry (`ao_bake_store`'s `near`: the world-box and own-box gaps of every occluder, the keep test, for every object
of a pass in one call; the test of two placements moving against each other) and the mesh hash (`mesh_hash`'s SHA-1,
with the CPU's SHA instructions where it has them). Since interface version 10 it also combines Apply's AO and
LO per texel for Apply AO's Occlusion (`fss_ao_occlusion`, light-occlusion journal Session 34). Since interface
version 11 it also does the Python that ran per master around those calls (light-occlusion journal decision 46,
Sessions 45 on): `copy_master`'s body for a window (`fss_ao_copy_window`), a master's bands of Apply and the Preview in
one call (`fss_ao_copy_run`), `soften_context` (`fss_ao_soften_build`), `copy_context`'s neighbours and the cover of a
window; the padding's hinge and Soften's candidate edges by default in C++ too (`ao_bake_core.COPY_FIT` and
`SOFTEN_KD`), whose last bits differ from numpy's `lstsq` and mathutils' KD-tree. Since interface version 12 it
also does the Bake Preview's passes over every texel (the images' scale and RGBA, the stored copies' grey to RGB and
owner bits; performance-pass journal). Since interface version 13 the copy fills every texel a face touches
(auto-bake decision 118, the rule's `touch`): a texel whose centre no face covers is padding step 1 with the value of
the touching face nearest its centre, the padding grows from it too, and `fss_ao_copy_run`'s padding steps are
priority keys between masters. Since interface version 14 (bake panel journal, hand-off B) a master of interlocked
islands gives each island's territory as row runs (`runs` of `fss_ao_master` and `fss_ao_compose_layout`): the
composition's island map, the copy's read test and, with `skirt_island`, the skirt's faces use them in place of the
rectangles, and the nearest fill and the face map grow only within a territory; a master without runs is composed and
read as before, bit for bit. Since interface version 15 (bake panel journal, hand-off 3c) it also does To Master's
texel work from a source (`fss_ao_source.cpp`): a window's texels from their sources (the barycentric weights, the
skirt's through its source triangle, the corners interpolated, a texture read bilinearly with Repeat, the component
picked, a vertex colour's sRGB encode, quantized) and Blend with Master's four methods. Since interface version 16
(bake panel journal, hand-off 6) it also does the Normal layer's image work (`fss_ao_normal.cpp`): the master's
object-space normals from a source (a normal map in tangent space, MikkTSpace frames handed in, or object space; the
mesh's normals), a Cycles tile's normals placed and grown, the float32 RGB master as a lossless JPEG XL written and
read, and From Master's copy into a texture (the owner of each texel, the padding, the master read bilinearly, tangent
or object space, DirectX, quantized to the file's depth). Since interface version 17
(occlusion-dither journal, hand-off 2) it also does Apply's optional Dither of the occlusion (`fss_ao_dither.cpp`,
below). Since interface version 18 (bake panel journal, hand-off 7: every layer in its own layout) it also opens a
Normal master into a page file of tiles for From Master (`fss_ao_normal_open`, the master never held whole) and
resamples a master's values into another layout of the same triangles (`fss_ao_resample`: the AO's denoise guided by a
curvature in its own layout). Each part up to interface 15 was bit-identical to
the Python code it replaced
(byte-identical files); decision 6 removed that code: the DLL and libjxl are required (without them the AO Bake panel
says why, its operators and Apply refuse, a job fails with the reason), and the tests compare the DLL with the values
the Python code gave, recorded before it was removed (`tests/data/ao_native_reference.json`,
`tests/data/ao_scene_rule_reference.json`; for interface version 15 the masters of `tests/test_bake_paths.py`,
`tests/data/bake_paths_reference.json`). Design and measurements: the journals
[20261114.apply-native-copy.md](../../docs/journal/20261114.apply-native-copy.md) and
[20261116.bake-post-native.md](../../docs/journal/20261116.bake-post-native.md).

## Build

MSVC x64 (Visual Studio 18), ten source files (`fss_ao_copy.cpp`, `fss_ao_open.cpp`, `fss_ao_png.cpp`,
`fss_ao_pixels.cpp`, `fss_ao_compose.cpp`, `fss_ao_scene.cpp`, `fss_ao_master.cpp`, `fss_ao_source.cpp`,
`fss_ao_normal.cpp`, `fss_ao_dither.cpp`) and zlib's inflate and deflate (`native/third_party/zlib`, zlib 1.3.2 with its LICENSE, compiled
first at `/W3`, linked in statically), the static C runtime (`/MT`), no dependency but `KERNEL32.dll` (libjxl is loaded
at run time from the folder Python passes; Soften loads `pow` from the system's `ucrtbase.dll`, see Rules):

```bat
native\ao_copy\build.cmd
```

On the maintainer's PC through the CPU cap (AGENTS.md):

```bat
C:\Users\uray\.claude\tools\cpucap\cpucap.exe 50 cmd /c native\ao_copy\build.cmd
```

Output: `fss_blender_tools/lib/ao_copy/windows-x64/fss_ao_copy.dll` (committed); intermediates in `native/ao_copy/build/`
(git-ignored). Then run the harness and the AO suite (tests/README.md).

## Rules

- **Bit-identical to the numpy copy it replaced** (the recorded values). Float64, the same formulas in the same
  operation order, `/fp:precise`, no `/arch:AVX2` (no FMA contraction). numpy's reductions are reproduced as numpy
  2.3 computes them: `np.add.reduce` over a contiguous axis is the identity 0 plus a pairwise sum (eight partial sums
  up to 128 values, halves above);
  `np.einsum('nk,nkd->nd')` is `(p0 + p1) + p2`; `np.einsum('nd,nd->n')` (the normals' dot) is `(p0 + p2) + p1`.
  The scene rule (Session 5 of the bake-post journal, measured on Blender's numpy 2.3): `matmul` and the einsums
  that reduce a strided axis (`'kmx,kxj->kmj'`) sum in order, `((p0 + p1) + p2) + ...`; the einsums that reduce a
  contiguous axis of both operands (`'kij,nj->kni'`, `'...ij,...j->...i'`, `'kmx,kx->km'`) are `(p0 + p2) + p1`;
  `np.cross`, `np.linalg.norm` and sums of three in order. `np.linalg.inv` stays numpy's (the caller passes it).
  A new numpy in Blender can change these: `tests/test_ao_copy_native.py` checks them first. numpy 2.3's
  `np.maximum` and `np.minimum` on arrays propagate NaN and give the second value when both are equal; `np.clip` keeps
  the value when it equals a bound. `x ** 3` is the C runtime's `pow` of the process (`ucrtbase.dll`), which differs
  from the static runtime's `pow` in the last bit: Soften calls `ucrtbase.dll`'s, loaded from System32 for the call.
- **Two exceptions since interface version 11** (light-occlusion journal decision 46): the padding's hinge
  (`fss_ao_copy_hinge`, one Jacobi rotation in place of numpy's `lstsq`) and Soften's candidate edges (a float64 range
  search in place of mathutils' float32 KD-tree) are not bit-identical to the Python. On the cockpit copy the eight
  copies came out byte for byte the same (Session 46); in the harness the hinged corners differ by at most 6e-14 px.
  `ao_bake_core.COPY_FIT` and `SOFTEN_KD` set to `'PYTHON'` give the Python ones back (the window then calls the
  Python fit through a function pointer, on the calling thread), which the locked reference cases use.
- **The same `.ao.map` bytes as Python's zlib:** zlib 1.3.2's deflate here and Python's zlib 1.3.1 give the same
  stream at level 1 for every map the harness and the bake wrote (compared byte for byte); a new zlib on either side
  can change that, and `tests/test_ao_copy_native.py` checks it.
- **Deterministic for any thread count:** threads take pixels; a pixel's sums never split. A PNG's bytes depend only on
  its pixels: the filtered stream is cut into blocks at fixed byte offsets, whatever the threads and the rows handed in.
- **C interface:** plain functions and structs (`fss_ao_copy.h`), error codes, no exception across the boundary, no
  global state, `fss_ao_copy_version()`. The caller owns every buffer; the DLL frees what it allocates before
  returning, but for the results of `fss_ao_copy_run` and `fss_ao_soften_build`: the caller takes them (`_take`)
  or frees them (`_free`).

## Interface

| Function | Does |
| :--- | :--- |
| `fss_ao_copy_version` | the interface version (18) |
| `fss_ao_copy_window` | `copy_master`'s body for one window and the components of one layout: the raster, the inside pixels' levels and blocks, their reads, Soften's points, the dilation, the padding's sources (its own triangle, or the neighbour hinged across the nearest edge, decision 78's folds), its reads; the hinge by a caller's function (the Python fit) or in C++; bit-identical to the numpy code with the Python fit; with the rule's `touch` (decision 118) the texels a face overlaps whose centre no face covers are step 1, each the touching face nearest its centre (its distance out in `dist`), read flat on it, and the padding grows from them too |
| `fss_ao_copy_run`, `fss_ao_copy_result_take`, `fss_ao_copy_result_free` | one master of `apply_set_steps`: its crop's bands, each copied with its halo by the window's code, LO's mean, AO Strength, the values quantized; out the inside texels (mask and values) and the padding texels (target index, step, values); a flag stops it at the next band or stage of a band (`-9`), its progress written per band, a band's threads from the workers copying now |
| `fss_ao_soften_build`, `fss_ao_soften_take`, `fss_ao_soften_free` | `soften_context`: the folds in `edge_groups`' order (their edges, directions, heights, convexity) and each triangle's width, bit-identical to the numpy code; with `kd` 1 the candidate edges of each triangle (a kd-tree of the edges' points, a range search in float64; mathutils' tree is float32) |
| `fss_ao_copy_neighbours` | `copy_context`'s neighbours (`_neighbours`: `edge_groups`' first other triangle) |
| `fss_ao_copy_cover` | the cover of a window (raster_window's owners >= 0) in bands of rows |
| `fss_ao_copy_hinge` | `_hinged_uv` in C++: the neighbour's far corner rotated about the edge into the triangle's plane, the triangle's affine map by one Jacobi rotation of its two columns (singular values under 3 eps of the largest left out, as numpy's `rcond`) |
| `fss_ao_preview_scale`, `fss_ao_preview_rgba`, `fss_ao_preview_grey3`, `fss_ao_preview_owner` | the Bake Preview's passes over every texel, numpy's float32 operations bit for bit: uint16 rows x a float32 scale, float RGB to RGBA with the alpha 1 or a mask's 0 and 1, grey into R, G and B, a stored copy's owner map split into its owner, missing and White bits; threads take blocks of values |
| `fss_ao_occlusion` | Apply AO's Occlusion: a target's AO and LO (uint16) combined per texel by one of the Preview's two formulas (B x AO + (1 - B) x M, AO x (B + (1 - B) x M), M = min(1, Level x (LO / Pivot) ^ Contrast); `ucrtbase.dll`'s `pow`, as numpy's), the result quantized as Apply quantizes; texels of the mask keep the AO; threads take rows |
| `fss_ao_scene_near` | `near` of many objects (`fss_ao_scene`: every candidate's `bound_box`, its matrix after `motion()` and at each pose, who moves, the occluders' rows): the world boxes' gap (now, or swept over the poses of a moving one), the own boxes' separating-axis gap at the current frame or at each pose (the smallest counting), the keep test at the distance; out each object's occluders (in their order) with their gaps, and how close a gap came to its distance; threads take objects |
| `fss_ao_scene_moves` | `moves_against` of many pairs: one of them moves and the placement of one relative to the other changes by more than `MOTION_TOL` at some pose; the inverses are numpy's (passed in); threads take pairs |
| `fss_ao_mesh_hash` | `mesh_hash`: SHA-1 of the triangles as int32, the positions as float32, the corner normals rounded to 4 decimals as float32 (`rint(x * 10000) / 10000 + 0.0`); the SHA instructions where the CPU has them, else plain C++ (the same digest); threads round the corner normals of large meshes |
| `fss_ao_scene_boxes`, `fss_ao_scene_gaps` | test entry points: the own boxes of bounds placed by matrices; the separating-axis gaps of one own box to others |
| `fss_ao_compose_block` | `compose_block` of one window: the corner rule, the island rectangles (or, with `runs`, the islands' territories: a skirt triangle's face only in its own island's territory, the fill and the face map grown only within a territory), the nearest fill (`FILL` steps of the baked pixels inside their rectangle), the face map (the core triangles' raster, the skirt's inside the rectangles, grown `FILL` steps), the counts; out the values and, when asked, the filled flags, the faces and the `.ao.map` codes, written with a row stride (a strip's columns); a team of threads for the call splits rows, the dilation follows its frontier after the first step |
| `fss_ao_map_open`, `fss_ao_map_write`, `fss_ao_map_close`, `fss_ao_map_abort` | the `.ao.map` writer: its header, then one zlib stream (zlib's deflate at the level given, as `zlib.compressobj`) of the rows from the top, `Z_NO_FLUSH` as they come, finished at close; on a thread beside the caller (2 threads or more; at most 3 writes queued) or in the caller (1); an error or abort removes the file; stats |
| `fss_ao_copy_raster_ids` | `rasterize_ids` (or, selecting the triangles as `tris_in_window` does, `raster_window`): the owner (last covering triangle, or a label per triangle) and the count of every sample of a grid of W x H px at k x k samples per pixel; optionally written only where covered (`island_labels` merges several meshes); threads take rows |
| `fss_ao_copy_dilate` | `dilate_ids`: owners grown into the pixels without one, step by step in its eight directions' order, with an optional mask; out the owners and the steps; threads take rows within a step |
| `fss_ao_copy_uv_islands` | `uv_islands`: the island of each triangle, the same union-find in the same edge order, labelled as `np.unique` ranks the roots; threads compare the UVs of the edge pairs |
| `fss_ao_copy_soften` | Soften Sharp Edges (the former `_soften`): values at points on triangles softened near the folds of `soften_context` (`fss_ao_soften`), the master read as `fss_ao_copy_read` reads it; out the values and the count changed; threads take pixels; a concave fold's slopes need a step of `SOFT_SLOPE_MIN_STEP` (0.1) of the width (auto-bake decision 103) |
| `fss_ao_copy_inside` | the inside pixels: per pixel its target position, owner triangle, level L and the corner of its block's raster grid; out the values and the count of clamped sub-samples |
| `fss_ao_copy_padding` | the padding pixels: per pixel its target position, source triangle, UV triangle and level; out the means and the count of clamped points |
| `fss_ao_copy_open_master` | opening a master: the `.jxl` (libjxl's `jxl.dll` and `jxl_threads.dll` loaded from the folder given, its runner at the threads given less one, the multithreaded image-out callback) and the `.ao.map` (zlib, on the last thread beside the decode) into the page files (uint16 and int32 tiles of 256 px, `FILE_ATTRIBUTE_TEMPORARY`, filled through a mapped view of one row of tiles at a time); on an error a code, a message naming the file, and both files removed; stats (seconds, threads, rows of tiles mapped at most) |
| `fss_ao_png_open`, `fss_ao_png_write`, `fss_ao_png_close`, `fss_ao_png_abort` | the PNG writer: W x H px, 8 or 16 bits, 1 to 4 channels, filter 0 on every row, level 6; rows from the top in any blocks, copied into blocks of 512 KiB of the filtered stream at fixed offsets, each compressed on a worker thread (any count of 1 or more; at most 64 blocks in flight) with the 32 KiB before it as its dictionary and a sync flush (the method of pigz), written in order as IDAT chunks, one zlib stream; an error or abort removes the file; stats (seconds, waits, threads, blocks, bytes) |
| `fss_ao_png_read` | the PNG reader: grey, grey + alpha, RGB, RGBA at 8 or 16 bits, every filter, into the caller's (H, W, C) uint16 array, row 0 at the bottom; the inflate serial, the unfiltering beside it on a second thread; a palette, interlace or another depth gives `-7` (not read here), a truncated or corrupt file `-5` with the file's name |
| `fss_ao_source_window` | To Master from a source (`ao_bake_source.direct_item`'s tiles): every texel of a window a core triangle covers, or where none does and the skirt counts a skirt triangle, takes each source's values at its centre: the core triangle's barycentric weights, the skirt's through its corners' weights in its source triangle (NaN 0, as `np.nan_to_num`); a Custom value, a vertex colour's corners interpolated (a grey layer's component, alpha 1 without one, or the RGB, sRGB-encoded for Albedo and Emissive, else clipped), or the corner UVs interpolated and a texture read bilinearly (texel centres at (i + 0.5) / size, repeated outside 0..1; the C++ PNG reader's uint16 values or Blender's float32 pixels with a channel map; a texture per triangle for a Texture Slot); quantized into the images' band views; threads take rows |
| `fss_ao_source_blend` | Blend with Master (decision 19) per texel the map fills: Most Lit, Darkest, Multiply, Average (its weight), Multiply and Average of Albedo and Emissive in linear (`ucrtbase.dll`'s `pow`, numpy's), quantized; elsewhere the master's value; threads take texels |
| `fss_ao_normal_master`, `fss_ao_normal_tile`, `fss_ao_normal_grow` | the Normal layer's To Master (hand-off 6): every filled texel of the master's map without a value takes the source's object-space normal at its centre on its face (barycentric weights clamped to the face; Mesh: the corner normals interpolated; a normal map read bilinearly with Repeat, tangent space through the corners' MikkTSpace frames as Cycles' Normal Map node, DirectX); a Cycles object-space tile's normals placed (core, else skirt); filled texels without a value grown from their neighbours' mean; threads take rows |
| `fss_ao_normal_write`, `fss_ao_normal_read` | the normal master's file: float32 RGB, lossless JPEG XL (libjxl, its thread runner), rows bottom first in memory; since interface 18 written with libjxl's Select predictor at effort 4 or more (its default predictors overflow on the bits of negative and positive floats and refused many normal masters: encoder error 1) |
| `fss_ao_normal_apply` | From Master of the normal: each texel's owner the last triangle covering its centre, the padding grown ring by ring, the master read bilinearly at the texel's master point, tangent space (the inverse of the corner frames, DirectX) or object space, 0.5 + 0.5 n quantized to the file's depth, the alpha kept; written, missing and owner masks |
| `fss_ao_normal_write_tiles` | interface 18: the normal master's file written in tiles: libjxl's chunked input asks for rectangles, each copied from the caller's rows (a mapped page file) into a buffer of its own, the settings of `fss_ao_normal_write`; `stream` 1 (To Master's): libjxl's buffering 2 with its output written to the file as it comes (seek-based), a few groups in memory, the same pixels as `fss_ao_normal_write` but not the same bytes (its groups' table differs, about 0.001 % larger); `stream` 0: the chunked input alone, the same bytes, libjxl holding the frame's channels whole |
| `fss_ao_normal_open` | the normal master's file decoded by libjxl (its runner, the multithreaded image-out callback) into a page file of float32 RGB tiles of 256 px (12 bytes a texel), filled through a mapped view of one row of tiles at a time; From Master reads it through `fss_ao_normal_part`'s `tile` and `tiles_x` (interface 18); on an error the file is removed |
| `fss_ao_resample` | a master's values (the source, `fss_ao_master`) in another layout of the same triangles: each filled texel of the destination's map, its centre's weights on its face, read on the source's face of the same triangle (`face_map`) as `fss_ao_copy_read` reads (clamped into the island; plain or surface-aware bilinear), quantized; `fill` where no face is; out in the destination's layout (row-major or its tiles); threads take rows |
| `fss_ao_dither` | Apply's Dither of the occlusion (below): the texels of the mask in a band of the model at mip 0, 1 or 2 moved to floor or ceil of their continuous level, coarse to fine by an error diffusion, as their level's middle value; in place, one channel of a texel's values; deterministic (the diffusion on one thread, the band search on the threads); out the texels in the mask, in bands, the values and the levels changed |
| `fss_ao_dither_model` | test and measuring entry point: a dithered texture against its raw one in the model's mips 0 to 2: the longest band, the error of the 8 x 8 local mean, the largest level moved; the values of other channels and outside the mask that differ |
| `fss_ao_copy_read`, `fss_ao_copy_raster`, `fss_ao_copy_sum`, `fss_ao_png_test_limit`, `fss_ao_source_srgb` | test entry points: `read()`, `rasterize_ids`' owners, `np.add.reduce`; a writer that fails as on a full disk after a number of bytes; the sRGB curve of the source functions |

The master (`fss_ao_master`) is the AO (uint16) and the map codes (int32, `(face + 1) * 2 + filled`) either as
open_master's page files (tiles of 256 px, memory-mapped read-only by `PagedArray.address`) or as row-major arrays
(`load_master`), plus the layout's corners, islands and rectangles (or, since interface version 14, the islands'
territories as runs by island, `run_start` where each island's start) and the mesh's triangle normals.

## The Occlusion Dither (Interface Version 17)

Apply's optional Dither ([occlusion-dither journal](../../docs/journal/20261210.occlusion-dither.md), decisions 1 to
5, hand-off 2) answers the soft bands MSFS 2024 shows on the occlusion's gentle gradients. It is driven by the model
of MSFS's conversion that hand-off 1 measured: an occlusion value v becomes the 8-bit level round(255 x sqrt(v /
65535)); mip k is the 2 x 2 box of the 16-bit values, then the same curve. `fss_ao_dither.cpp`:

- **Where:** the texels Apply wrote whose centre a face covers (the padding and texels without a value stay), and
  only those in a band of the model at mip 0, 1 or 2: a run along a row or column of texels at one level whose raw
  values (means at a mip) change. Flat areas and steep gradients stay.
- **How:** such a texel takes floor(c) or ceil(c) of its continuous level c (never more than one level from its
  undithered level), written as its level's middle 16-bit value; a texel already at a level's middle value keeps it.
  The choice runs coarse to fine: the free texels of mip 2 by a serpentine Floyd-Steinberg error diffusion, then each
  2 x 2 group of mip 1 and of mip 0 taking the combination whose mean has the level chosen above it (the least
  squared distance to the wanted levels among those), its error carried to the next groups. So the local mean of the
  levels follows the raw values at mips 0, 1 and 2 (the model has no BC7: what MSFS's BC7 does to it is measured on
  the test package).
- **Deterministic:** no random state; the diffusion runs in one order on one thread, the band search and the passes
  over the texels on the threads in rows or columns: the same bytes at any thread count. 4096 x 4096 texels: 1.2 s on
  one thread, 0.8 s on 12.

The test package for MSFS and the dither measured in the model: `tools/fss_dither_package.cpp`,
`tools/make_dither_package.cmd` (into `tests/_work/dither_package/`, its README from
`tools/dither_package_README.md`) and `tools/measure_package.cmd` (`fss_tex_measure` on the KTX2 files MSFS builds).

## Texture Tools (Not in the DLL)

For the occlusion dither of Apply ([occlusion-dither journal](../../docs/journal/20261210.occlusion-dither.md),
hand-off 1): a KTX2 reader (`fss_ao_ktx2.cpp`) and a BC7 decoder (`fss_ao_bc7.cpp`), not compiled into the DLL yet
(its interface is unchanged), and two measuring tools in `tools/` that compile them in with the DLL's PNG reader:

- `fss_bc7_d3d_check.exe <ktx2> ...`: the BC7 decoder against Direct3D 11's own decode (mips 0 and 1 of each file,
  and random blocks of every mode), byte for byte.
- `fss_tex_measure.exe <out folder> <curve csv> <name> <ORM|ALBEDO> <png> <ktx2> ...`: MSFS 2024's conversion of a
  16-bit PNG measured from the KTX2 its package build made of it: the curve per channel, what BC7 adds, the mip
  filter, the occlusion's bands. Writes `report.txt`, per-pair `<name>_levels.csv` and the curve table.
- `fss_dither_package.exe <out folder> <overhead ORM png>` (hand-off 2): the dither's test package and its
  measurement in the model, with `fss_ao_dither.cpp` and the PNG writer compiled in (see above).

```bat
C:\Users\uray\.claude\tools\cpucap\cpucap.exe 50 cmd /c native\ao_copy\tools\build.cmd
C:\Users\uray\.claude\tools\cpucap\cpucap.exe 50 cmd /c native\ao_copy\tools\measure_e2.cmd
```

`build.cmd` writes the two exes into `native/ao_copy/build/tools/` (git-ignored). `measure_e2.cmd` reads E2's four
pairs read only from its package, writes the report into `tests/_work/texture_measure/` and the curve table into
`tests/data/msfs2024_texture_curve.csv` (a re-run that reproduces it leaves `git diff` empty).
