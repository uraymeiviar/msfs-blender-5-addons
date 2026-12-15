# Agent Guide: MSFS Blender Add-ons (FSS)

Onboarding for AI agents and developers working in this repository. User-facing documentation is in
[docs/user/](docs/user/) (artist guide) and [README.md](README.md); the FSS add-on's design is in [fss_blender_tools/README.md](fss_blender_tools/README.md).

## What This Repository Is

Blender 5.2 add-ons used by Flight Sim Studio (FSS) to author and export MSFS 2020 and MSFS 2024 aircraft. The
add-ons ship inside the portable Blender of each FSS aircraft repository (`tools/blender`), and artists may also
install them into their own Blender.

| Folder | Owner | Role |
| :--- | :--- | :--- |
| `io_scene_gltf2_msfs_fss` | Asobo, forked by FSS | The glTF exporter for MSFS 2024 and 2020 (unified). Asobo code plus FSS changes in FSS-owned modules |
| `_addons_common` | Asobo | Shared helpers of the Asobo add-ons |
| `lod_tools_msfs_2024`, `max_bridge_msfs_2024` | Asobo | Asobo tools, unchanged |
| `wipermask_generator_msfs_2024` | Asobo | Asobo tool with one FSS change: the mask is baked into a float image and saved as 16-bit PNG (`# FSS:` in `wipermaskgen_utils.py`); keep it when taking a new Asobo release |
| `fss_blender_tools` | FSS | FSS authoring tools in two sidebar tabs. FSS MSFS Tools: Zones & Merge Tree, Materials, Tags, Object LOD (LOD marks), Viewport LOD (preview), LOD Settings (the table at this view, Hints, Export Settings), UV Auto Seam, UV Auto Packing (UV marks, UV Align marks, Pack and Check All per texture set with the FSS packer in C++, Visibility Scoring), Bake (AO, curvature, albedo, roughness, metal and emissive baked into per-mesh masters from the scene, the material or the vertex colour, applied to the texture sets; Run through the Jobs Queue with Pause and Cancel, Fetch to vertex colour). FSS Tools: General (Add Parent, Origin to Bounding Box, Rename Meshes), Empty Bounds, Heatmap, Checks (Name Check, Fix Broken Bone Parents, Find Faces Without Area, Find Faces Without UV Area, Find Bent N-gons, Find Animations Not 0 to 100). UV Auto Packing also in the UV editor's sidebar; Zones & Merge Tree, Materials, Scan Names and LOD counts refresh when a file opens |
| `tests` | FSS | Differential test harness ([tests/README.md](tests/README.md)) |
| `tools` | FSS | `deploy.ps1` / `deploy.bat` |

## Working Model

- **The maintainer decides.** Before a significant change (a new feature, a changed behaviour, a changed file or data format), propose it with the options and a recommendation, and wait for an answer. Small fixes follow an approved direction.
- **Decisions are numbered in the task journal** (for the UV work: `docs/journal/20261019.automated-uv-unwrap.md`, decisions 1 to 123 so far, the index of those in force in Session 102, later ones in the sessions after it; for the bake: `docs/journal/20261112.auto-bake-ao-curvature.md`, decisions 1 to 109; for the FSS UV packer: `docs/journal/20261116.native-uv-packer.md`). Record only what the maintainer decided; an agent's own choices are proposals until answered. Where to start per area: [Where to Start](#where-to-start).
- **Hand-offs:** moderate or large work is written as a hand-off in the journal (read first, steps, finish line, do-not list) and executed by another agent (Antigravity, a sub-agent), which appends its own session and commits by name without pushing.
- **Review by re-running:** the reviewer re-runs the tests and measurements and inspects images before accepting a session; a claim that was not re-checked is reported as not verified. Findings go into a review session. Earlier agents' reports were wrong often enough (circular tests, criteria passed "with an explanation") that this is the rule, not an option.
- **Finish lines are measurable;** a criterion that is not met is reported as NOT MET with its numbers.
- **Release:** after review, raise the version, commit, push, deploy (below); the maintainer commits the deployed copies in the aircraft repositories.

## Where to Start

The current state of each area, for an agent continuing the work: read the entry point first, then the journal's
latest session.

| Area | Entry point | Journal (latest session first) |
| :--- | :--- | :--- |
| The exporter (MSFS 2024 and 2020, unified) | [docs/spec/exporter.md](docs/spec/exporter.md), [Upstream Policy](#upstream-policy-the-exporter) below | `20261002.msfs2024-blender5-exporter-conversion.md`; export speed `20261017.export-performance.md` |
| Bake (AO, curvature, material channels, vertex colour sources, Fetch, the jobs queue) | [fss_blender_tools/README.md, Bake: Current Design](fss_blender_tools/README.md#bake-current-design) | the panel's redesign and the queue `20261209.bake-panel-redesign.md`; `20261112.auto-bake-ao-curvature.md`; FSS OptiX `20261114.optix-baker.md`; the C++ DLL `20261114.apply-native-copy.md`, `20261116.bake-post-native.md` |
| UV: seams, packing marks, visibility | [docs/spec/uv.md](docs/spec/uv.md) | `20261019.automated-uv-unwrap.md` (Session 102 indexes the decisions in force) |
| The FSS UV packer in C++ (turns, Scale to Fill, Object Priority, UV Align) | [native/uv_pack/README.md](native/uv_pack/README.md) | `20261116.native-uv-packer.md` |
| LOD | [docs/spec/lod.md](docs/spec/lod.md) | `20261010.automated-lod-generation.md` |
| Materials, texture sets, ORM levels | [docs/spec/materials.md](docs/spec/materials.md) | `20261028.material-management.md`, `20261114.orm-levels.md` |
| Tags, merge groups, zones | [docs/spec/tags.md](docs/spec/tags.md), [docs/spec/merge-tree.md](docs/spec/merge-tree.md) | `20261014.fss-blender-tools-tags-and-merge.md` |
| The artist guide | [docs/user/README.md](docs/user/README.md) | `20261021.artist-pipeline-guide.md` |

Every journal and its status: [docs/journal/README.md](docs/journal/README.md). The feature inventory (what exists,
what is a wish): [docs/spec/inventory.md](docs/spec/inventory.md).

## Maintainer Preferences

What the maintainer has asked for across the work, beyond single decisions:

- **Independent, optional tools:** fss_blender_tools aids the artist; no tool enforces a workflow or depends on another tool being used (UV journal decision 42).
- **Model-agnostic rules:** prefer generic rules (every face with UVs, marks set by the artist) over MSFS material-type logic (UV decision 100).
- **Accuracy first, convenience second:** the packer meets the texel density exactly and reports what does not fit, rather than squeezing it (UV decision 112); the artist then chooses.
- **Square textures, power-of-two sizes,** Substance Painter is the texturing tool (UV decisions 81, 120).
- **Workflow details wait for the artists:** where the right workflow is unclear (packing per material or per selection, which needles to report), build the functional tool first and adjust after artists' feedback.
- **Plain explanations:** say what something means for the artist and the model before the technical detail; answer the question asked, then propose.
- **Proposals before work, one decision at a time:** list options with a recommendation; ask when a request can be read two ways.
- **Moderate or large work as a hand-off;** small fixes directly after approval; commit and push in this repository, deploy to all targets, never commit in the aircraft repositories.

## Upstream Policy (the exporter)

- Asobo's releases are tracked in the per-simulator fork repositories (`msfs2024-blender-5.2.x-addons`, branch
  `upstream` holds the releases as published). This unified repository has no `upstream` branch: a new Asobo
  release comes in as a per-file three-way merge of the fork's change (old release to new release), committed as
  `merge: Asobo exporter <version>` with the hand-resolved conflicts listed (see commit ab96b86 for 8.4.1).
- Keep FSS changes in FSS-owned modules so those merges stay small: `instancing.py`, `migration.py`,
  `legacy_normals.py`, `msfs2020_target.py`, `fss_workflow_ui.py`, `anisotropic_preview.py`, `io/exp/gltf_exporter_patches.py`, and marked spots in
  `io/exp/multi_export.py`.
- Line endings differ between Asobo's files and checkouts with `core.autocrlf`; normalize before merging, or a merge
  shows whole files as conflicts.
- New features that are not exporter fixes belong in `fss_blender_tools`, not in the exporter.

## How Export Works (what FSS code relies on)

- The Khronos glTF exporter instantiates `glTF2ExportUserExtension` from every enabled add-on and calls its hooks in
  the order the add-ons are enabled. `pre_export_hook` runs before the exporter collects the objects; changes made
  there are exported. `post_export_hook` is not called when the export raises, so never depend on it for restoring
  the user's scene.
- The MSFS 2024 multi-exporter duplicates the objects, exports the selection, and after each preset purges every data
  block created during the export (`purge_new_data`). Hooks therefore see throwaway copies. Duplicates carry the
  custom property `msfs_original_name` (written as the glTF node name); export copies of materials carry
  `msfs_original_data` (the artist's material).
- The FSS deploy script (`scripts/export-blend-to-gltf.py` in the aircraft repository) exports MSFS 2024 through the
  multi-exporter and MSFS 2020 through the plain glTF exporter, both in a background Blender that quits without
  saving.
- A shared mesh is exported once only when none of its users has a modifier; `instancing.py` rescues users whose only
  modifier is Auto Smooth with the same angle.

## Testing

- Run Blender in background only (`blender -b ... --python ...`). Build synthetic scenes in the script, or open a
  copy of a production `.blend`.
- Write exports to a scratch folder. Never export into an aircraft repository's `msfs24-projects` or `msfs-projects`:
  people work there live, and the simulator reads from there.
- Compare glTFs, not screenshots: node names and hierarchy, world matrices, triangle and vertex counts, primitives and
  materials, animation channels. Test an unchanged export as the baseline.
- A portable Blender loads add-ons from its own `5.2/scripts/addons_core` before a `BLENDER_USER_SCRIPTS` folder: a
  test then silently runs the deployed copy, not the code under test. Deploy first, or use `--factory-startup` with
  a Blender that has no copy.
- `tests/run_tests.py` diffs exports between two add-on sides; see [tests/README.md](tests/README.md).
- **Unit suites of `fss_blender_tools`** (each a background-Blender script that purges the deployed copy and imports this repository's): listed with the command in [tests/README.md](tests/README.md#unit-suites-of-fss_blender_tools). **Before a commit run `python tests/precommit.py`:** it picks the suites by the changed files and stops after 10 minutes at most (bake panel journal decision 83). Whole suites are for a review or the maintainer's request. After a failure run only what failed again. One Blender at a time (`tasklist | grep -i blender`).

## Cleaning Up Temporary Work

Whoever makes a temporary file, copy or worktree removes it before the task ends. A leftover has no owner: nobody
knows later whether it is still needed. On 20261211 the left-overs of earlier tasks were 65 GB in `tests/_work/`
(production `.blend` copies of 130 MB each, one per experiment), 10 GB of Blender autosaves in the temp folder and
8 GB of finished worktrees.

- **Production copies** (`COCKPIT.blend` and its `.bake` folder): reuse a copy a test already names (for example
  `tests/_work/ao_baker_cycles/COCKPIT.blend`) instead of making another. A task that needs its own copy deletes it
  at the end of its session.
- **`tests/_work/`:** a folder that no test, script or document in this repository names is temporary. Name it
  after its task (`tests/_work/<journal topic>-s<session>/`), so its owner is known, and delete it at the end of the
  session that made it. A test's own output folder (named in the test) may stay; the test rewrites it.
- **Worktrees:** the reviewer removes a hand-off's worktree after merging it (`git worktree remove`; the branch
  stays). A review copy is removed when the review ends.
- **Blender autosaves:** background runs write none. A run with a window (screenshots) deletes its
  `<name>_<pid>_autosave.blend` from the temp folder afterwards. Start it with `TEMP` and `TMP` set to a folder of its
  own: a normal quit writes `quit.blend` there, and in the shared temp folder that overwrites the maintainer's Recover
  Last Session.
- **Hand-off briefs** repeat this rule. The review checks `git worktree list` and `tests/_work/` for leftovers, and
  reports what it removed.

## Deploying

Targets are machine-specific, so they live in `deploy.local.json` (git-ignored). Copy
[deploy.local.json.example](deploy.local.json.example) and list the machine's installs:

| Type | Path | What deploy does |
| :--- | :--- | :--- |
| `portable` | `<aircraft repository>/tools/blender` | copies into `5.2/scripts/addons_core`, updates the commit and `fss_blender_tools` version in `FSS-ADDONS-VERSION.txt`, notes add-ons missing from `5.2/scripts/startup/fss_enable_addons.py` |
| `user` | a Blender user add-on folder, on Windows `%APPDATA%\Blender Foundation\Blender\5.2\scripts\addons` | copies the add-ons |

```bat
tools\deploy.bat -DryRun
tools\deploy.bat
tools\deploy.bat -Addons fss_blender_tools
```

- Deploy refuses uncommitted add-on changes and target files that are newer than the repository's (edited in place)
  unless `-Force`. It never deletes files in a target.
- A running Blender keeps the add-on version it started with; restart it.
- The copies in an aircraft repository are files of that repository: commit them there, following its own rules
  (FSS: `codes/wasm/AGENTS.md`, journals in `codes/wasm/doc/journal/`).
- Raise `bl_info["version"]` of `fss_blender_tools` with each functional change, so deployed copies can be told apart.

## Tools and Data Outside This Repository

| What | Where | Used for |
| :--- | :--- | :--- |
| Portable Blender 5.2 for tests | `G:\e-jets-e2\tools\blender\blender.exe` (E2) or `F:\new-fss-aircraft-ejet\tools\blender\blender.exe` (E1) | background test runs; it holds a deployed add-on copy, so tests purge it |
| Markdown linter | `F:\new-fss-aircraft-ejet\tools\mdlint.exe <file>` | every changed `.md` passes with 0 errors before a commit |
| MSFS Authoring Guide | `F:\new-fss-aircraft-ejet\doc\msfs-authoring\` (E1) | the MSFS rules the artist guide refers to (draw calls, LOD, materials, textures) |
| MSFS SDK documentation | `G:\e-jets-e2\doc\msfs-sdk\` (E2, MSFS 2024 SDK 1.8.2; E1's copy is older) | SDK facts (texture sizes, LOD selection) |
| Native DLLs of the add-on | `native/ao_copy/build.cmd` (`fss_ao_copy.dll`), `native/uv_pack/build.cmd` (`fss_uv_pack.dll`), into `fss_blender_tools/lib/` | required by Bake and UV Auto Packing; build only under the CPU rule of the maintainer's global instructions (`cpucap.exe 50`, at most 12 compiler threads) |
| FSS OptiX baker | built in `F:\glider` (`src/modules/ao-baker`), copied into `fss_blender_tools/lib/ao_baker/` by `tools/update-ao-baker.ps1`, binaries in Git LFS | the optional GPU AO baker (OptiX baker journal) |
| Production test scene | `G:\e-jets-e2\assets\visual\cockpit\COCKPIT.blend` (E2 cockpit, read-only) | real-data checks on copies in `tests/_work/` (git-ignored); how to rebuild them: Session 102 of the UV journal |

## Git

- Conventional commit messages (`feat(fss-blender-tools): ...`, `fix(...)`), one topic per commit.
- This repository is not under the FSS aircraft repository's agent rules; pushing `main` is allowed. Never force-push.

## Pitfalls Learned

- **Evaluated datablocks:** materials read from an evaluated object (`obj.evaluated_get(...).material_slots`) are
  evaluated copies. Assigning them to a real mesh crashes Blender on the next depsgraph update; use `.original`.
- **Parent bones:** setting `obj.parent` keeps `parent_type` and `parent_bone`. Moving a bone-parented object under
  an empty leaves an invalid parent type and "Failed to add relation Bone Parent" on every depsgraph build. Reset
  `parent_type = 'OBJECT'` and `parent_bone = ""` (Blender's Ctrl+P does).
- **Names:** Blender appends `.001` when a name is taken; in the multi-exporter, names come from
  `msfs_original_name`, in the plain exporter from the object names.
- **Garbled home folder:** Blender creates `.thumbnails/` under its home folder. Started with a broken environment
  (a `HOME` / `USERPROFILE` value in the wrong encoding, or one set relative to the current folder), it creates
  folders with garbage names in the current folder, here the repository root (seen on 20261017: 23 of them). Start
  Blender with the normal user environment, or from a scratch folder; after a test run, check that `ls` of the
  repository root shows only the known folders, and remove leftover empty ones.
- **GPU in background Blender:** offscreen rendering works after `gpu.init()`; create GPU resources (textures, batches) before binding an offscreen, or they draw into the wrong buffer.
- **Timers and handlers have no selection:** `bpy.context.selected_objects` is empty in a timer; read each window's view layer (`window.view_layer`).
- **Panels must not write data while drawing** (Blender refuses it): schedule the write after the draw (see `visibility.schedule_camera_sync`) or use an operator.
- **Registered properties reach glTF extras:** Blender 5.2's exporter writes registered (system) properties as extras when Include Extras is on. `merge._strip_fss_extras` drops every `fss_` key from nodes, meshes, materials and the scene; name new properties `fss_...`. Their values stay readable through `id.bl_system_properties_get()` after the property is unregistered, which migrations use.
- **Pack Islands margins:** with `scale=False`, `margin_method` ADD and FRACTION put the margin around each island, so the gap between two islands is twice the margin; concave margins are not exact (AABB is). UV triangles without area (needles) inflate the concave hull and push islands far out.
- **The bake's second Blender** opens a snapshot of the artist's file and quits without saving: what it changes (a UV
  map made active, a material rerouted) never reaches the artist's file, so nothing there needs reverting.
- **Cycles bakes into the active UV map;** Image Texture nodes without a UV Map node read the render UV map. A bake
  into another layout sets the target map active and leaves the render map alone.
- **Colour attributes:** the active one (highlighted, painted by Vertex Paint) and the render one (camera icon, read by
  a Color Attribute node without a name) can differ. The MSFS 2024 export writes the render one; the merge's
  preparation and the MSFS 2020 export write the active one. A Color Attribute node gives linear values for byte and
  float attributes alike.
- **No undo in a background Blender:** `bpy.ops.ed.undo()` fails its poll there; undo is checked by hand.
- **Locked reference values:** `tests/data/*reference*.json` were recorded from code that no longer exists and cannot
  be recorded again. A deliberate change of behaviour runs those cases under the old rule (a module constant set in
  the test, as for `PADDING_FOLD_COS`) and tests the new rule in a test of its own.
- **Batch files:** on machines with `NoDefaultCurrentDirectoryInExePath` set, run `.bat` files by full path, or with
  `cmd /c "set NoDefaultCurrentDirectoryInExePath=&& ..."`.

## Where Documentation and Decisions Live

This repository is the single source of truth for the add-ons and their documentation.

| What | Where | Audience |
| :--- | :--- | :--- |
| Artist guide (how to use the panels and the exporter) | [docs/user/](docs/user/) | artists; deployed with the add-ons into each portable target's `docs` folder |
| Specification (requirements with IDs, decisions and tests; data formats) and the feature inventory (status overview, rejected proposals) | [docs/spec/](docs/spec/README.md) | developers and agents |
| Task journals (design, decisions, progress, hand-offs) | [docs/journal/](docs/journal/), index in [docs/journal/README.md](docs/journal/README.md) | developers and agents |
| Design of the FSS tools | [fss_blender_tools/README.md](fss_blender_tools/README.md) | developers and agents |
| Working rules | this file | developers and agents |

- **Journals:** `docs/journal/<yyyymmdd>.<topic>.md`. Journals are append-only: add `## Session <N>: <Title>` at the bottom and never rewrite an earlier, committed session. Read only the journal of your task, latest session first. Record decisions, runtime behaviour and what was verified, not machine-local files. Commit journal updates together with the work.
- **Artist guide:** when a change alters what an artist sees or does (a panel, a button, a mark, an export behaviour), update `docs/user/` in the same commit. Describe only what exists; design and rationale belong in the journals.
- The journals on the exporter conversion, the wish-list, Empty Bounds, Name Check, and Tags and Merge were started in the FSS aircraft repository (`codes/wasm/doc/journal/`) and moved here on 20261019; the copies there end with a pointer session. That repository keeps its own authoring guide (`doc/msfs-authoring/`) for aircraft-specific workflow.

Testing in an aircraft repository happens on the E2 repository (`G:\e-jets-e2`, under git; the maintainer commits there,
agents do not; back up a file into its `codes/wasm/.cache/backup/` before editing it). The earlier testbed `D:\fss-e2` is
deprecated. The FSS aircraft repository (E1) receives add-on updates only when the
maintainer asks.
