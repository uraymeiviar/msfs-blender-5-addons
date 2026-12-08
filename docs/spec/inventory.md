# Feature Inventory

Input for the specification to be written in `docs/spec/`: every feature of the two FSS add-ons, sorted by status, each with its source. Compiled on 20261027 from the code (fss_blender_tools 0.33.1, commit 188bf24), the artist guide ([../user/](../user/)) and the journals ([../journal/](../journal/README.md)). The specification is now in [README.md](README.md) and its area files (drafted 20261028); the **Spec** column names the requirements of each row, and the rows marked "added 20261028" were found while drafting it. The rows marked "added 20261029" and the panel names follow fss_blender_tools 0.36.9. This file stays the status overview and the list of rejected proposals.

| Status | Meaning |
| :--- | :--- |
| **implemented** | built, released and documented in the artist guide; checked against the code |
| **planned** | decided by the maintainer, not built |
| **wish** | proposed or listed, not decided |
| **rejected** | considered and turned down; listed so it is not proposed again |

Sources: **W***n* = item *n* of the wish-list journal (`20261010.fss-blender-tools-wishlist.md`); **UV** *n*, **LOD** *n* = decision *n* of the UV or LOD journal; other journals by name.

## Principles (maintainer)

- **Two add-ons:** the exporter (`io_scene_gltf2_msfs_fss`, a fork of Asobo's MSFS exporter) stays an exporter that tracks Asobo and stays mergeable; everything else belongs in **fss_blender_tools** (wish-list Session 1).
- **fss_blender_tools does not enforce a workflow:** each tool is independent and optional, an aid alongside the artist's manual work, never a requirement (UV 42).
- **Tools work on any model,** not only MSFS ones: no decisions by MSFS material type where a generic rule exists (UV 100). Exceptions so far: Auto Seam's decal skip by material class (UV 55) and the material classes in Visibility Scoring (UV 77).
- Further working preferences: [../../AGENTS.md](../../AGENTS.md#maintainer-preferences).

## 1. Exporter (`io_scene_gltf2_msfs_fss`)

Based on Asobo's MSFS 2024 exporter 8.4.2 for Blender 5.2; FSS changes live in FSS-owned modules (`instancing.py`, `migration.py`, `legacy_normals.py`, `msfs2020_target.py`, `fss_workflow_ui.py`, `anisotropic_preview.py`, `io/exp/gltf_exporter_patches.py`, marked spots in `io/exp/multi_export.py`). Guide: [../user/exporter.md](../user/exporter.md); journal: `20261002.msfs2024-blender5-exporter-conversion.md`.

| Feature | Status | Source | Spec |
| :--- | :--- | :--- | :--- |
| One `.blend` for both simulators: Export Target MSFS 2024 or MSFS 2020; MSFS 2020 exports build, for the export only, the material setup the MSFS 2020 add-on would have made | implemented | exporter conversion journal; `msfs2020_target.py` | EXP-001, EXP-003 |
| One-time conversion of materials made with the MSFS 2020 add-on (values to MSFS 2024 meaning, emissive to cd/m²), on open, append and before export | implemented | `migration.py` | EXP-004 |
| Restore Blender 3.6 normals for files from Blender 4.0 or older | implemented | `legacy_normals.py` | EXP-007 |
| Target detection on open: a `.blend` without a saved target that holds MSFS 2020 data opens as MSFS 2020; nothing is converted | implemented (added 20261028) | `msfs2020_target.py` | EXP-002 |
| Export For per object and Prepare for MSFS 2024 (MSFS 2024 gizmos and lights next to the legacy ones) | implemented (added 20261028) | `msfs2020_target.py`, `ui/prepare_msfs2024.py` | EXP-005, EXP-006 |
| Emissive reference for MSFS 2020 exports (scene value or add-on preference) | implemented (added 20261028) | `migration.py`, exporter guide | EXP-004 |
| Anisotropic and Hair textures shown in Material Preview and Rendered views, exports unchanged | implemented (added 20261103) | `20261103.anisotropic-preview.md`; `anisotropic_preview.py` | EXP-014 |
| Instancing: a shared mesh exported once, also when its users have only Auto Smooth with the same angle, and on throwaway objects when users with only Weighted Normal or Auto Smooth evaluate identically | implemented | `instancing.py`, `tests/test_instancing.py` | EXP-008 |
| Clean-up on export: NLA tweak mode, Edit and Pose Mode | implemented | exporter guide | EXP-009 |
| No crash on a plain MSFS 2024 export after a multi-export and a new or opened file | implemented (added 20261104) | `msfs2020_target.py`, `tests/test_export_settings_reference.py` | EXP-015 |
| Materials sharing a normal image keep their own Normal Scale (over Asobo 8.4.2) | implemented (added 20261110) | `io/exp/gltf_exporter_patches.py`, `tests/test_normal_scale.py` | EXP-016 |
| MSFS 2024 texture folder: image URIs to the package PNGs and texture XMLs at every export | implemented (added 20261110) | material management journal, Sessions 34, 35; `texture_folder.py` | EXP-017 |
| ForceNoAlpha kept when a texture XML is rewritten (over Asobo's TextureLib) | implemented (added 20261110) | material management journal, Session 35 | EXP-018 |
| Detail normal BitmapSlot corrected (DETAILNORMAL without blend mask, ADD_NORMAL with one; over Asobo's TextureLib) | implemented (added 20261111) | material management journal, Session 36 | EXP-019 |
| Skinned armature below an animated bone exports with matching bind matrices and rest pose (over the Khronos exporter) | implemented (added 20261128) | `io/exp/gltf_exporter_patches.py`, `tests/test_nested_armature_bind.py` | EXP-020 |
| Asobo's export workflow hidden (Multi-Export Hierarchy tab, LOD Tools panel) in favour of the FSS deploy, merge groups and LOD marks | implemented | `fss_workflow_ui.py` | EXP-010 |
| Export speed of the LOD deploy (E2 cockpit 973 s to 67 s) | implemented | `20261017.export-performance.md` | — (a measurement, not a requirement) |
| Hooks used by fss_blender_tools: merge groups, leading `@` stripped, `fss_` keys out of glTF extras | implemented | `fss_blender_tools/merge.py` (runs inside the exporter) | EXP-013, DAT-040, DAT-042 |
| Ghost material ranges (`msfs_ghost_bias`, `msfs_ghost_power`) converted between simulators | wish (known issue) | exporter guide, Known Issue | EXP-012 |
| Five "Mesh is not valid" warnings in the E195 cockpit export | wish (not investigated) | exporter conversion journal, Session 14 | — (an investigation, journal only) |
| Upstream Asobo releases merged per file (three-way) | implemented (process) | `AGENTS.md`, Upstream Policy | — (process, AGENTS.md) |

## 2. fss_blender_tools

### 2.1 General Tools (General, Empty Bounds, Heatmap, Checks; tab FSS Tools)

| Feature | Status | Source | Spec |
| :--- | :--- | :--- | :--- |
| Add Parent (one empty above selected siblings; Manual, Suffix, Prefix, `@MERGE_`, `@NOMERGE_`, `@ZONE_` naming) | implemented | `tools.py` | GEN-001 |
| Origin to Bounding Box (tightest box, corners, faces, edges) | implemented | `tools.py` | GEN-002 |
| Rename Meshes (`MESH_<object>`, `MESH_SHARED_<first object>`) | implemented | `tools.py`; tags-and-merge journal Session 12 | GEN-014 |
| Empty Bounds: boxes of empties' subtrees, parent highlight, clickable hierarchy text | implemented | W29; `20261011.fss-blender-tools-empty-bounds.md` | GEN-003, GEN-004 |
| Heatmap: Distortion (shear, area, both), Density, Visibility; chart, legend, UV grid with labels | implemented | UV 57 to 63, 66, 84, 89 | GEN-005 to GEN-007 |
| Scan Names: suffix, collision, case, characters, default names, taken, clash; batch rename | implemented | W2 (without the project contract); `20261011.fss-blender-tools-name-check.md`; UV 87 | GEN-008, GEN-009 |
| Fix Broken Bone Parents | implemented | W28 (first rule); tags-and-merge journal Session 6 | GEN-013 |
| Find Faces Without Area (3D) | implemented | UV 117 | GEN-010 |
| Layout corner for Pack, one scene setting in Advanced | implemented; default until the accurate corner is confirmed | UV 123 | UV-PCK-016 |
| Find Faces Without UV Area (needles) | implemented | UV 118 | GEN-011 |
| Find Animations Not 0 to 100 (reports the project rule's breaches, changes nothing) | implemented | maintainer, 20261104 | GEN-014 |
| Find Bent N-gons (n-gons whose split has slivers that bake dark and shade wrong) | implemented | auto-bake 104 | GEN-015 |
| Find Thin UV Faces: any UV triangle under 1 px wide on a 1K texture, size and width as settings, replacing Find Faces Without UV Area | wish (proposed 20261023) | UV journal Session 102, open item 1 | GEN-012 |
| Stupidity check: one report with severity and fixes (duplicate vertices and faces, loose geometry, hierarchy, transforms, bloat, external add-on data) | wish (two rules built: bone parents, faces without area) | W28 | GEN-020 |
| Texture and path check (missing images, absolute paths, `.png.xml`) | wish | W11 | GEN-021 |
| Material consolidation (duplicate materials) | wish | W10 | GEN-022 |
| Instancing candidates and "bake shared modifiers" | wish | W9 | GEN-023 |
| Exported glTF diff against the deployed one | wish (the test harness can compare two glTFs: `tests/harness/compare.py`) | W12 | GEN-024 |
| Draw-call, batch and active-LOD prediction | wish | W7 | GEN-025 |

### 2.1a Materials (FSS MSFS Tools)

| Feature | Status | Source | Spec |
| :--- | :--- | :--- | :--- |
| Two sidebar tabs: FSS MSFS Tools (Zones & Merge Tree, Materials, Tags, Object LOD, Viewport LOD, LOD Settings, UV Auto Seam, UV Auto Packing; UV Auto Packing also in the UV Editor) and FSS Tools (General, Empty Bounds, Heatmap, Checks); no group panels | implemented (added 20261029) | material management journal, decisions 7, 15 (Utilities group dissolved), 16 (replaces 15's one tab), 22, 26 (UV Tools group dissolved) | GEN-040 |
| Refresh on opening a file: Zones & Merge Tree, Materials and Scan Names refresh by themselves (not in a background Blender); LOD Counts and Check All stay manual | implemented (added 20261029) | material management journal, decision 21 | GEN-041 |
| Materials panel: list with never used, shared across zones, transparent and emissive marks; per zone objects and area; size estimate with visibility; Keep UVs and kept sets; Select Objects; Check All; By Texture Need | implemented (added 20261028) | material management journal, decisions 1, 3, 8, 9, 11 to 14 | MTL-001 to MTL-009 |
| Texture Sets: slot roles, channels, bit depth, Check Data Depth | implemented (added 20261106) | material management journal, Session 33 | MTL-010 |
| Texture XML list: slot, flags, XML state per exported texture; Write XMLs; XMLs read once | implemented (added 20261110) | material management journal, Sessions 34, 35 | MTL-011 |
| MSFS material checks (no MSFS material, texture needed, parameters): the 20 rules R1 to R20 | planned (rules decided, not built; on hold while the UI is reworked) | material management journal, Session 1 objectives; Session 17 (rules); decisions 17 to 20 | MTL-020 |
| Split helpers for sets too large for 8192 | planned | material management journal, Session 1 objectives | MTL-021 |
| Emissive texture imbalance, measured after painting | planned | material management journal, decisions 3, 10 | MTL-022 |

### 2.2 Tags

| Feature | Status | Source | Spec |
| :--- | :--- | :--- | :--- |
| Free, multi-valued tags per object (`fss_tags`), independent of collections; add, remove, select, rename, delete | implemented | W5 (as generic tags); tags-and-merge journal | TAG-001 to TAG-004, TAG-007 |
| Tag switches: Don't Merge (merge), Keep (LOD) | implemented | tags-and-merge journal; LOD journal | TAG-005, TAG-006 |
| Tag switches for the AO bake: Non-AO-Occluder, Skip-AO-Bake | implemented; read by the bake's scene rule (2.9) | tags-and-merge journal Session 13; auto-bake journal | TAG-008, TAG-009 |
| Tag attributes: Invisible and Animated (marks), Whole (loose pieces stay), No Texture; Stray counts with selection | implemented; Pack does not read No Texture yet | tags-and-merge journal Session 15 | TAG-012 to TAG-015, MRG-014 |
| Functional roles with meaning (clickspot, screen, light mesh, emitter, debug mesh) inferred from materials and `panel.cfg` | wish (tags were built instead, without inference) | W5 | TAG-010 |
| Conversion of the functional collections into tags or roles | wish | W5 | TAG-011 |

### 2.3 Zones

| Feature | Status | Source | Spec |
| :--- | :--- | :--- | :--- |
| `@ZONE_<NAME>` empties; exported as `ZONE_<NAME>` | implemented | UV 28, 33, 87 | ZON-001 |
| Zones listed in Zones & Merge Tree; warnings for merge groups outside every zone, zones inside merge groups or zones | implemented | UV 34; tags-and-merge journal Session 8 | ZON-002, ZON-004 |
| A zone's density factor = its own density mark, inherited below it | implemented | UV 108 | ZON-003 |
| The zone tool: materials per zone and class (`<SCENE>_<ZONE>_<CLASS>`), created from template materials and assigned automatically, so no material spans zones; texture size from the zone material | planned, on hold (material management decision 6); naming rule withdrawn (decision 2) | UV 22 to 27, 29 to 32 | ZON-010 |
| Mirror across zones handling | planned, on hold (material management decision 6) | UV 27 | ZON-011 |

### 2.4 Merge Tree

| Feature | Status | Source | Spec |
| :--- | :--- | :--- | :--- |
| Export-time merge of each `@MERGE_` group's subtree into one mesh; `@NOMERGE_`, animated, skinned, bone-parented, shape-key, Don't Merge and non-mesh objects stay separate; transparent parts as `<name>_TRANSPARENT` | implemented | W8; tags-and-merge journal | MRG-001 to MRG-007 |
| Only in a deploy or the MSFS 2024 multi-exporter, never in a plain File > Export | implemented | tags-and-merge journal | MRG-008 |
| `@ROOT_` empty: not written, its children go to the glTF root in place (collision meshes Asobo wants at the root) | implemented (added 20261111) | tags-and-merge journal Session 17 | MRG-015 |
| Merge on Export: merging on or off per scene, on by default | implemented (added 20261028) | `merge.py` | MRG-001 |
| New Merge Group, Refresh tree, selecting from a group's details, scene totals, meshes before and after per zone | implemented (selection, totals and counts added 20261103; they replace Print Details) | `merge.py`; tags-and-merge journal Session 9 | MRG-010 to MRG-013 |
| Decal merge per zone, decal material and Draw Order | wish (today decals, as blended surfaces, merge into their group's `<name>_TRANSPARENT` mesh, without grouping by Draw Order) | W14 | MRG-020 |
| Merged animation names keep a `@MERGE_` marker when the action is named after the root | implemented (action names are exported as authored; accepted behaviour) | tags-and-merge journal, Known Issues | DAT-044 |

### 2.5 LOD

| Feature | Status | Source | Spec |
| :--- | :--- | :--- | :--- |
| LOD marks: Auto, Keep, Hidden from, Visible from, set in the Object LOD panel (selection line, mixed marks, the Visible in row); per-LOD export | implemented | LOD journal stage 1; material management journal, decisions 22, 23 | LOD-001 to LOD-005, DAT-008 |
| Automatic size culling of whole parts and of loose pieces inside a mesh, before merging (no geometry is cut) | implemented | LOD 18; [../user/lod.md](../user/lod.md) | LOD-006, LOD-007, LOD-009 |
| LOD Settings: Refresh LOD Counts, also on opening a file; the table at this view with MSFS Quality (LOD, Vert/Obj, Used, ToReduce, Reduced); Hints with Per LOD Vertex Contributors, near cut-off and loose-piece lists | implemented | LOD journal Session 7 and decisions 39 to 42, 45; material management journal, decisions 22, 25 | LOD-010 to LOD-012 |
| Viewport LOD panel: a level or Auto (as MSFS would pick); excluded objects Hidden or Bounds, the choice shown only while a preview is on | implemented | LOD journal Session 8; LOD 36; material management journal, decision 22, Session 25 | LOD-013, LOD-014 |
| LOD sphere padding (Pad LOD Sphere Multiplier, 1 to 10) controlling MSFS's LOD switch; one table per LOD with Hides Under, `minSize` (default 7 to 1) and Shows From, the same for every model; Print LOD Settings / XML | implemented | LOD journal, decisions 37, 38, 43, 46, 47; [../user/lod.md](../user/lod.md) | LOD-008, LOD-009, LOD-015 to LOD-018 |
| Children of a hidden reference empty (for example the `LIGHTPOS_*` nodes MSFS lights refer to) stay exported at the glTF root | implemented (the exporter's behaviour, accepted) | LOD 33 | LOD-019 |
| Automated LOD generator with decimation (flow-lod, meshoptimizer), render comparison | wish (research only) | W27; LOD journal | LOD-030 |
| Cockpit LOD1 from window visibility | wish | W21 | LOD-031 |
| Silhouette check across LODs | wish | W23 | LOD-032 |

### 2.6 UV

| Feature | Status | Source | Spec |
| :--- | :--- | :--- | :--- |
| Auto Seam (panel UV Auto Seam): Propose (C1, around the artist's seams, no diagonal cuts), Accept, Accept + Unwrap (Angle Based), Discard, Clear Current, Select; Distortion Limit; progress; report | implemented | UV 35 to 54, 64, 65, 88, 90 to 94; material management journal, decision 26 (panel) | UV-SEAM-001 to UV-SEAM-006, UV-SEAM-009 |
| Skip Auto Seam mark; decal-only objects skipped | implemented | UV 55, 56 | UV-SEAM-007, UV-SEAM-008 |
| Unwrap: Blender's Angle Based (through Accept + Unwrap) | implemented | UV 90, 91 | UV-UNW-001 |
| Visibility Scoring: artist cameras, Look Around or Fixed View, 2 to 10 animation steps, `.visibility` file, per-face sums, seen-face island values, floor 0.1 | implemented | UV 67, 72 to 74, 77 to 80, 82, 83, 86, 111 | UV-VIS-001 to UV-VIS-008 |
| Density: scene target (px/cm), density freedom, multiplying density marks with presets, the chain shown live | implemented | UV 105, 106, 108, 109 | UV-DEN-001 to UV-DEN-005 |
| Packing per texture set (panel UV Auto Packing; Blender's Pack Islands with our scaling): density first, spill and needed size, one common position, square sizes 256 to 8192, margin in px, direction marks, Keep UVs, Check All, texture set list, also in the UV Editor | implemented | UV 100, 107, 110, 112 to 116, 119 to 121; material management journal, decision 26 (panel) | UV-PCK-001 to UV-PCK-015 |
| Minimum density from the thinnest face (visibility never makes a face thinner than 1 texel, at most x1.00) and islands moved by less than a texel onto texel centres | implemented (0.183.0) | UV 160, 161 | UV-DEN-004, UV-PCK-017 |
| Packing picked per material directly instead of through the object selection | wish (waits for artists' feedback) | UV journal Session 102, open item 2 | UV-PCK-020 |
| Add to Layout: pack new islands into free space with the rest pinned | wish | UV journal Session 99 | UV-PCK-021 |
| Ignore short needles in the checks | wish (waits for artists' feedback) | UV journal Session 100 | UV-PCK-022 |
| Visibility Scoring of an exterior (the artist's own exterior cameras) | implemented for any artist camera (UV 80); the exterior camera set is a wish, never tried on an exterior model | UV 80; UV journal Session 102, open item 5 | UV-VIS-001, UV-VIS-010 |
| Stacking units (shared meshes, Mirror, Array) | implemented for shared meshes; Mirror and Array copies share UVs by construction | UV 3 | UV-PCK-010 |

### 2.7 Project Contract and MSFS Project Tools

All need the project contract (what the MSFS project expects from a glTF), to come from `project-tree` in the FSS aircraft repository (wish-list Shared Foundation; maintainer decision 2 of the wish-list: ask project-tree, transport open).

| Feature | Status | Source | Spec |
| :--- | :--- | :--- | :--- |
| Sub-model and attachment preview | wish | W1 | PRJ-002 |
| Name check against the project (names the XML expects) | wish (Scan Names works without it) | W2 | PRJ-003 |
| Missing nodes and animations expected by the project | wish | W3 | PRJ-004 |
| Clickspot and collision mesh generator (Invisible material meshes) | wish | W4 | PRJ-005 |
| MSFS project view (tree of referenced objects, playback) | wish | W6 | PRJ-006 |
| E1-to-E2 name mapping | wish | W13 | PRJ-007 |
| Input normalizer and adaptor-empty collapse | wish | W17 | PRJ-008 |

### 2.8 Other Wishes

| Feature | Status | Source | Spec |
| :--- | :--- | :--- | :--- |
| Legend bake helper; decal text generator (glyph atlas) | wish | W15, W16 | GEN-030, GEN-031 |
| Cockpit bake operator (AO, sky light, flood circuits) | AO implemented as the Bake panel (2.9); sky light and flood circuits (received light) wish, decision 83 of the auto-bake journal | W18 | GEN-032 |
| Dirt, grime and ice shell generator | wish | W19 | GEN-033 |
| Sky portal placer | wish | W20 | GEN-034 |
| Transparency sorting-risk check | wish | W22 | GEN-035 |
| Registration mesh check; exterior light audit; wing-flex joint helper | wish | W24 to W26 | GEN-036 to GEN-038 |
| Tools for passive (AI traffic) aircraft | wish (deferred until a passive E-Jet is planned) | wish-list | GEN-039 |

### 2.9 Bake (FSS MSFS Tools)

Added 20261118 (fss_blender_tools 0.107.0). Requirements are not written yet: the decisions are numbered in the
auto-bake journal (`20261112.auto-bake-ao-curvature.md`, decisions 1 to 95); the current design is in
[../../fss_blender_tools/README.md](../../fss_blender_tools/README.md#bake-current-design); the guide is
[../user/bake.md](../user/bake.md); the bake folder is DAT-048.

| Feature | Status | Source | Spec |
| :--- | :--- | :--- | :--- |
| Masters: per-mesh baked values in a layout of their own that survives UV changes, kept while the mesh is unchanged; Refresh grades them | implemented | auto-bake decisions 9 to 33, 81 | DAT-048 |
| AO traced in a second Blender (Cycles) or by FSS OptiX on the GPU, in tiles and bands under a memory budget; movers in poses; occluders by scene rule, self only or a custom list, the Detected tree | implemented | auto-bake decisions 30 to 36, 47, 60 to 72; OptiX baker journal | |
| Shared meshes: one master, copies combined (Average, Most Lit, Darkest) or One Instance from the selected copy | implemented | auto-bake decisions 47, 77, 87 | |
| Curvature (CM) and the denoise (surface filter or OIDN) | implemented | auto-bake decisions 54 to 56; OptiX baker journal | |
| Material channels Albedo, Roughness, Metal, Emissive baked from the material as it is; stale only after a mesh change | implemented | auto-bake decisions 79 to 87 | |
| Vertex colour sources per channel (AO red, Roughness green, Metal blue, Albedo and Emissive RGB), Overwrite or Multiply, from the second colour attribute | implemented | auto-bake decisions 88 to 92, 95 | |
| Fetch Albedo, Fetch ORM, Fetch Emis: masters into the vertex colour at face corners | implemented | auto-bake decisions 93, 94 | |
| Apply into the texture sets (ORM, base colour and emissive slots in place, or separate 16-bit files), padding, Soften Sharp Edges, per object, applied anyway after a mesh change | implemented | auto-bake decisions 14 to 28, 46, 73, 78, 82, 85, 86 | |
| The Run panel: one grid of Bake and Apply ticks per channel | implemented | auto-bake decisions 75, 76, 84 | |
| Emissive from the light the object receives in the scene | planned | auto-bake decision 83 | |

## 3. Rejected

| Proposal | Why | Source |
| :--- | :--- | :--- |
| Baked normal maps from a high-poly model for the E2 cockpit | not used | UV 1 |
| xatlas packer | ignores the requested margin, does not keep the density | UV journal Session 16 |
| Our own grid packer as the default | no density gain over Blender's Pack Islands; kept as a prototype | UV journal Sessions 16, 97; UV 107 |
| Minimum Stretch (SLIM) for hard-surface parts | does not reproduce the trial results | UV 37 |
| Shape acceptance, fold rule, straightening as switches | C1 adopted, no switches (one slider later) | UV 39 to 41, 45, 88 |
| Never-seen faces as delete candidates | switch states and conditional parts are never seen in some states | UV 74 (replaces 20) |
| Visibility as screen pixels per area with a reference view | depends on resolution and view; replaced by the 0-to-1 visible fraction | UV 70, 72 |
| Tiered island scaling | arbitrary ratios are no problem in Substance Painter | UV 81 |
| Deciding packing by material type or texture presence | tools must work on any model; textures do not exist before texturing | UV 96, 100 |
| Overflow by default into UDIM tiles or a scale-down to fit | density first; fitting is the artist's choice | UV 10, 13, 112 |
| A maximum texture size per material | the artist chooses the size freely | UV 106 |
| Non-square texture sizes | square only | UV 120 |
| Margins as a fraction of the texture | pixels give every set the same protection at one global density | UV 105 |
| Export-time name alias for duplicate names | rename the Blender objects instead | W2, wish-list decision 3 |
| A separate repository for fss_blender_tools | it lives next to the exporter in this repository | wish-list Session 2 |
