# Bake: Masters, Layers and the Jobs Queue

[Artist Guide](README.md) / **bake.md**
***

The **Bake** panel (sidebar `N` > **FSS MSFS Tools** > **Bake**) makes **masters** of your objects (ambient occlusion, curvature, light occlusion, the material channels and the normal) and writes them into the texture sets' textures. It works in Object Mode, on a saved `.blend`.

## How It Works

- **A master** is the baked data of one mesh, in a layout of its own. It does not depend on your UVs: when you move, scale or repack the UVs, or make the texture larger, the master stays valid and is copied into the UVs the texture set has then. Only a change of the mesh itself makes a master out of date. The exception is a layer in the **Object UV** layout (see [Master Layout](#master-layout)), which follows the UVs it was made in.
- **A master has layers:** AO, Curvature, LO and GI, Albedo, Roughness, Metal, Emissive and Normal. Each layer is made, kept and graded on its own, in a layout of its own: baking one layer never changes another, and no layer needs another one first.
- **Three directions, one tab each:** **Bake Master** makes a layer from the geometry (AO, Curvature, LO and GI). **To Master** writes a layer from a source of the object: a texture, a vertex colour, a value, the material or the mesh. **From Master** writes the layer into the texture set's textures, or into the object's vertex colour.
- **Nothing runs at once** (except painting in Edit Mode): each tab's **Enqueue** adds a job to the [Jobs Queue](#the-jobs-queue), and **Run** there runs the jobs, one after the other. You can keep enqueuing while it runs.
- **The bake folder:** the masters are kept in `<blend name>.bake` beside the `.blend`, never inside it. So the `.blend` must be saved once: until then the panel says **Save the file once: the masters are kept beside it**. The masters are not committed to the aircraft repository; each artist bakes their own.
- **A bake runs in a second Blender,** on a snapshot of the scene as it is when the job starts, unsaved changes included. Your Blender, its scene and the `.blend` on disk are not touched, and you can keep working while it bakes.
- **From Master into a texture set writes files only:** the texture files of the material, or separate files in an output folder. It adds nothing to the `.blend` and changes no material. A texture that Blender has open from such a file is reloaded, unless it has unsaved changes.
- **A mesh shared by several objects** (screws, identical knobs) has one master for all its copies, as it has one place in the texture.

## What Is Baked

- **Baked:** every visible mesh object of `_LOD00` with faces and a UV map, and its faces that have a material (a texture set). An object hidden in the viewport or from rendering, or marked **Visible from** a later LOD in [Object LOD](lod.md#object-lod), gets no master.
- **Local view does not matter:** a bake started in local view (numpad /) bakes, and darkens with, the same objects as outside it. To leave occluders out, use the object's **Custom** occluders.
- **Left out by tags** (see [Tags](#tags)): objects with a tag that has **No Texture**, **Invisible**, **Light Portal** or **Decal** on get no master. Objects with **Skip-AO-Bake** get no AO, LO or GI: their master holds the material channels, the Curvature and the Normal.
- **Excluded** in **Masters** counts the visible meshes that get no master; its button selects them. The reason of each is in the bake's console report: the tag, **no UV map**, or **no face with a texture set (material)**.

## The Panel

The **Bake** panel is one panel. From top to bottom:

- **Masters** (closed at first): **Refresh**, and how many masters are in each state.
- **The selected objects**, one at a time, with a box per layer (see [The Selected Objects](#the-selected-objects)).
- **Default Settings** (closed at first): the values every object at **Default** uses, and the settings of the whole file.
- **Jobs Queue:** the jobs, with **Run**, **Pause** and **Cancel**.
- **Layer** (with an eye): the [Preview](#preview) of a layer on the model.

Click a part's arrow or its name to open or close it. What a part holds is drawn further to the right than its name. Which parts are open is saved with the .blend, per workspace.

Above them, the panel shows **Not available:** and a reason when the add-on could not load its bake libraries (`fss_ao_copy.dll` or the JPEG XL library in its `lib` folder; the buttons then stay greyed until the add-on is installed again in full), and the lines of the last report that need your attention. The whole report of every job goes to the system console (**Window > Toggle System Console**).

## Masters

**Refresh** (in the header of **Masters**) compares every master in the bake folder with the scene and grades each layer. The panel does not follow your changes by itself: press **Refresh** again after you edit the scene. A bake job refreshes by itself before it starts. Until the first Refresh, the panel says **Refresh to see the masters**.

- **Layer:** which layer the counts are for: **All**, or one layer (**Ambient Occlusion**, **Curvature**, **Lights Occlusion**, **GI Lights**, **Albedo**, **Roughness**, **Metal**, **Emissive**, **Normal**). With **All**, an object counts under its worst layer, among the layers its master has.
- **One row per state,** with its count on a button: the button selects those objects (by the last Refresh). **Up to Date**, **Missing** and **Excluded** always show; the other states only when some master is in them.
- A renamed object finds its master again at the next Refresh, when its geometry matches exactly one master whose object is gone.

### The States

| State | What it means for the model | What to do |
| :--- | :--- | :--- |
| **Up to Date** | Nothing has changed since the layer was made. | Nothing. |
| **Missing** | The object has no master of this layer yet. | Bake it (**Bake Master**) or write it from a source (**To Master**). |
| **Surroundings Changed** | The AO's mesh is the same, but what shades it changed: the object moved, a nearby object that darkens it moved, changed or got another tag, or a setting of the shading changed (the distance, the falloff, the occluders, the frames, the shared mesh blending). | The AO still applies; bake the AO again for the right shading. |
| **Settings Changed** | The LO or GI was baked with other LO settings (Bounce Surfaces, the grey or loss, Lights Passthrough, Bounces, LO Samples, the frames). | Bake the LO and GI again. |
| **Shape Changed** | The mesh has the same triangles, but they moved, or their normals or UVs changed. The layer still lands on the right faces, its values made for the old shape. | From Master and the Preview use it as it is; baking again is recommended. A Bake Master with **Blend with Master** refuses it: bake it with **Replace Master** first. |
| **Mesh Changed** | The mesh has other triangles than the layer was made for. | Bake or write the layer again. Until then From Master skips the object in this layer: the texture keeps its pixels under its faces, and the report says so. |
| **Layout Changed** | The layer's own [Master Layout](#master-layout) settings were changed after it was made. The master itself is still valid. | Nothing is needed: From Master uses the master as it is. Bake or write the layer again to lay it out with the new settings. |
| **Curvature Other Width** | The curvature was baked at another **Curvature Width**. | Bake the curvature again. |
| **AO Denoise to Re-run** | The AO's denoise settings changed since its denoise. | Bake the AO again: only the denoise runs again, from the raw bake kept beside the master, without rays. |
| **Flatten LO Changed** | **Flatten LO** was changed and no bake has recorded it yet. | Bake the LO again (with **White**, the bake records it without tracing). |
| **Flatten LO White** | **Flatten LO** is **White**: the LO counts as white and the AO alone decides the occlusion. | Nothing. |
| **Excluded** | A visible mesh that gets no master (see [What Is Baked](#what-is-baked)). | Nothing, unless it should be baked: then check its tags and UV map. |

A layer written **To Master** from a source (a texture, a vertex colour, a value, the material or the mesh) was made outside the bake, so no bake setting makes it out of date: it is graded by its mesh alone, and by its own layout settings (**Layout Changed**).

## The Selected Objects

The selected objects are shown one at a time. Without a selected mesh it says **Select the objects to bake**.

- **`[<] 2/43 [>] [name]`:** the arrows make the previous or next selected mesh the active one; the selection stays. The name button selects that object alone and makes it active. The panel shows the active object when it is a selected mesh, else the first selected mesh by name.
- **`n Copies`** (a shared mesh only): selects every copy of the mesh.
- **The motion,** from the last Refresh: **Static**, **Move Alongside Parent** (a parent moves it), or **Moving Object** (it is animated itself, or its mesh is bent by an animated armature or shape keys); before a Refresh, **Refresh to see the motion**. When something moves against it, a second line says so, for example **Moves against 3 objects, frames 0 to 100** or **Moving nearby: 3 objects, frames 0 to 100**.

### The Layers

Below, each layer has a box of its own (closed at first): its header, and everything the layer holds.

The header shows the layer's state (see [The States](#the-states)). Where the object has no master of a layer, it says **Assigned (No Master)** when its material has a texture for that layer, else **Not Assigned (No Master)**. An object with **Skip-AO-Bake** shows **Not baked (material channels only)** for AO and **No LO (material channels only)**; its Curvature is graded as any object's. Before the first Refresh every header says **Refresh to see the state**.

| Layer | What it holds | Tabs |
| :--- | :--- | :--- |
| **Albedo** | The colour of the surface, before the MSFS AO multiply. | To Master, From Master |
| **Ambient Occlusion** | How much nearby geometry darkens each point (AO). | Bake Master, To Master, From Master |
| **Lights Occlusion and GI** | How much of the light coming in through the windows reaches each point (LO), and the colour the bounced light takes (GI). | Bake Master, To Master, From Master |
| **Curvature** | Convex and concave edges: 50 % grey where flat, lighter on convex edges, darker in concave ones. | Bake Master, To Master, From Master |
| **Roughness** | The roughness of the surface. | To Master, From Master |
| **Metal** | The metallic value of the surface. | To Master, From Master |
| **Emissive** | The emissive colour. | To Master, From Master |
| **Normal** | The surface direction, as a normal map gives it. | To Master, From Master |

The tabs:

- **Bake Master:** the master made from the geometry.
- **To Master:** into the master from the object's source.
- **From Master:** from the master into the texture set, or into the object's vertex colour.

Each tab ends with [Add Job](#add-job), below a line. In **Bake Master** and **To Master**, a **Master Layout** section comes before it (the Normal's is inside its **To Master** tab).

### Values per Object and Default

Every value of a layer belongs to the object, or to its mesh where it shapes the master itself (the layout, the distances, the samples, the denoise, the LO's Advanced values): all copies of a shared mesh then show and edit the same value.

- **Default** is the first choice of each value and names the value it stands for, for example **Default (40.96)**, **Default (On)** or **Default (Fold Unwrap)**. An object at Default uses the value in [Default Settings](#default-settings): change it there, and every object at Default follows.
- **A number** has **Default** or **Manual**; with Manual, its own value shows beside it, starting at the Default Settings' value.
- **A value that differs across the selected objects** has a red label with **(mixed)** and a button (paste icon) beside it: **Set for All Selected** sets the shown object's value on every selected object (a value of the mesh on each selected object's mesh, so on every copy of a shared mesh).
- A job takes each object's values as they are at its **Enqueue** click.
- **Not per object:** the From Master rows belong to the texture set (its targets, files and sizes) or to the whole file (the output folders, the padding, Soften, Strength, the Edge Filter), and a few more rows are for the whole file: **Bake: LO GI**, **Replace Master** or **Blend with Master** and its **Method**, and the preview's values. A Custom value is the object's own, without Default (see [Custom Values and Colours](#custom-values-and-colours)).

### Master Layout

Each layer of each object has its own **Master Layout** section: how that layer's master is laid out and how many pixels it gets. Layers can have different methods and densities.

- **Master UV Layout:**
  - **Fold Unwrap** (default): the master's own unwrap. Islands grow across folds up to the **Fold Angle**, and every face is laid flat with its exact shape, without stretch. Change the UVs or the texture size as you like: From Master copies the master into the new UVs, no bake needed.
  - **Per Face:** every face its own island, laid flat with its exact shape: the smallest master, with the most island borders.
  - **Object UV:** the object's own UV map, 4 x 4 master pixels for each texture pixel. From Master writes each texture pixel the mean of its 16 master pixels: what the rays hit inside that pixel, as if the texture had been baked directly. Use it where your UVs stretch or distort on purpose. It applies to objects whose baked faces all use one texture set; others are laid out by Fold Unwrap. A UV or texture size change needs the layer made again. The section then says **Object UV: the object's own UV map**.
- **Fold Angle** (Fold Unwrap and Per Face, default 30°): an island grows across a fold between two faces up to this angle. Smaller: more, flatter islands.
- **Shape Cut** (Fold Unwrap, default 0.5): an island takes a face only while its faces cover at least this share of the smallest rectangle around it, so long bent strips are cut into compact islands and the master gets smaller. 0 turns it off.
- **Split at Marked Seams** (Fold Unwrap, default on): the islands also split at the edges you marked as seams, where you expect a join in the texture. The master's own cuts come on top.
- **Master Density:** **px/cm** (default 40.96, LO and GI 20.48): master pixels per centimetre of surface, the same on every object whatever its UVs; or **x Texture** (default 4, LO and GI 1): a multiple of the object's texture density (the median over its faces). Twice the value gives four times the pixels, and the bake and From Master take about that much longer.
- **The master's size:** **Master 2048 x 1024 px** once the layer exists, else **Not baked**, and beside it its density as a multiple of the texture's, for example **4.00 x texture**. Below **1.00 x** it is red: the texture then has more detail than the master.

Changing a layout setting leaves the layer as it is and shows it as **Layout Changed**; its next bake or To Master lays it out anew.

### Add Job

The **Add Job** section of each tab (open at first):

- **Replace Master** or **Blend with Master** (in **Bake Master** and **To Master**): Replace writes the layer anew. Blend mixes the new values into the master by **Method**:
  - **Most Lit:** each pixel keeps the lighter of the master and the new value;
  - **Darkest:** each pixel keeps the darker;
  - **Multiply:** the master times the new value;
  - **Average:** the two mixed by **Weight** (0 keeps the master, 1 takes the new value).
  - Without a master of the layer, or after a mesh change, a blend replaces it, and the job's report says so. Albedo and Emissive are blended in linear colour.
  - In **Bake Master**, Blend exists for the AO and LO and GI: it bakes the current frame as one frame (**In frame 12, as one frame**) and mixes it into the master; of a shared mesh, only the selected copies. Curvature's Bake Master and the Normal's To Master have no Blend.
  - A finished blend job shows **Undo Blend** in the Jobs Queue: it takes back the last blend of that job's objects' masters, whatever is selected (one step; not once that layer was made again). It is greyed when none of them has a blend to take back.
- **Enqueue:** its text names what the job does, for example **Enqueue: AO Bake Master on 3 Objects (Replace)**. It adds the job for the selected objects with their values as they are now. When it cannot, it is greyed and the line under it says why, for example **Select the objects**, **Refresh first**, **Tick LO, GI or both**, a source the selected objects lack, or a texture set's problem.

## Ambient Occlusion

### AO Bake Master

The AO traced from the geometry around the object.

- **Frames:** **Default** or **Manual** with a count. Default is **Static Frames** (1) for an object that stands still and **Moving Frames** (5) for one that moves, from [Default Settings > General](#general). An object with something moving against it (it moves, or a part near it does) is baked in this many frames spread over that animation, and the frames are combined. 1 bakes the current frame only. Each frame is a bake of its own.
- **Frame Blending** (shown when the object bakes in 2 or more frames): **Most Lit** (default: each pixel takes its lightest frame, so a surface one frame leaves open stays lit), **Average** (the frames averaged, so a shadow only some frames have shows faintly) or **Darkest** (each pixel takes its darkest frame, so a shadow any frame casts stays). Most Lit and Darkest bake every frame with all the samples.
- **Shared Mesh Blending**, **Bake Copy** and the One Instance lines: see [Shared Meshes](#shared-meshes).
- **Occluders:** what darkens the object: **Default (Scene Rule)**, **Scene Rule** (every visible mesh near the object, within its distance, except objects tagged **Non-AO-Occluder**, **Invisible**, **Light Portal** or **Decal**), **Self Only** (only the object itself) or **Custom** (see [Custom Occluders](#custom-occluders)).
- **The motion line,** after a Refresh: **Moves against 3 objects, frames 0 to 100** (the object moves) or **Moving nearby: 3 objects, frames 0 to 100** (something near it moves).
- **Detected Occluders** (a closed section): see [The Detected List](#the-detected-list).
- **Advanced** (closed): see [AO Distance, Samples and Denoise](#ao-distance-samples-and-denoise).

### Shared Meshes

When the object's mesh is used by several objects, the copies have one master. Each copy is baked in its own surroundings, then the copies are combined by **Shared Mesh Blending** (a value of the mesh: every copy shows the same):

- **Average:** a shadow all copies have (the panel under a knob) shows fully, one copy's neighbour only faintly;
- **Most Lit** (the add-on's default): each pixel takes its lightest copy: only shadows every copy has;
- **Darkest:** each pixel takes its darkest copy: every copy's shadows;
- **One Instance:** only one copy is baked, and all copies use it.

With **One Instance**:

- A bake bakes the copy that is selected. With several copies selected, **Bake Copy** lists them and names the one to bake; without a choice there, the active object, else the first selected by name.
- The master remembers that copy until a bake of another selected copy. A mesh never baked takes its first copy by name.
- **One Instance: baked from NAME** says which copy the master was baked from (**One Instance: NAME (first by name)** before the first bake). **Enqueue bakes NAME** shows when the selection would bake another copy.

The material channels of a shared mesh: **Albedo**, **Roughness** and **Metal** come from one copy (with several copies selected, their **To Master** tab shows **Bake Copy**); **Emissive** is combined over the copies by its own **Shared Mesh Blending**, as the AO is.

### Moving Parts

An object moves when it or a parent has an action, NLA strip or driver, or when its mesh is bent by an animated armature or animated shape keys.

- The motion shows under the object's name, and the AO's **Bake Master** tab says what moves against the object, with the frames.
- Moving parts are baked in their **Frames** and combined by **Frame Blending**; you do not move them away by hand.
- A part that stands still beside a moving one (a wall beside a door) is baked in the current frame only: set its **Frames** to **Manual** and 2 or more when its shading should follow the whole motion.
- When an object is baked in the current frame only, and why, the second motion line says so.

### Custom Occluders

With **Occluders** set to **Custom**:

- **Scene as Occluders:** on, the scene rule darkens the object, minus the list's excluded objects, plus its included ones; off, only the list's included objects.
- **Each row of the list:** **X** removes the row; **+** includes the object (it darkens this object); **-** excludes it (it never darkens this object; the name turns red); the children icon makes the row also cover the object's children at every depth (a row on a child wins).
- **Pick** (eyedropper field): pick an object to add it to the list without changing the selection. **Clear** empties the list. Rows also come from the Detected list's **+** and **-**.
- The list belongs to the object the panel shows. With several selected, the **Occluders** row is marked **(mixed)** when the choice, **Scene as Occluders** or the list differ, and its **Set for All Selected** copies all three, the list with each row's buttons.

### The Detected List

**Detected Occluders** lists the objects the scene rule finds near the object, with their parents, from the last **Refresh** or **Find Occluders**. With several meshes selected, the list joins theirs.

- **Find Occluders** fills the list. It only searches; the master counts stay as the last Refresh left them.
- **Detected by the scene rule: n objects** (or **Detected for 3 selected: n objects**), and **2 selected not found yet** when some of the selection have no search result.
- **Each row:** **+** (lit: it darkens) and **-** (lit red: it never darkens; both unlit: mixed), then a highlight button (draws the object and its children as a bright wire over the viewport; again to clear) and a select button (selects the object and its children and makes it active). A parent row has a fold arrow and the number of detected objects below it. On the right: the gap to the object in mm (on a parent row the smallest in its branch) and, with several selected, how many of them detect it.
- **+** and **-** change the object's **Occluders**: **Self Only** becomes **Custom** with the row added; **Scene Rule** becomes **Custom** with **Scene as Occluders** on and the row excluded.
- **Right-click a row** for **Find Occluders**, **Tree View** or **Flat View**, **Sort by Distance** or **Sort by Name**, **Select All**, **Highlight All** and **Clear Highlight**. The list's filter field finds rows by name.

### AO Distance, Samples and Denoise

The **Advanced** section of the AO's Bake Master tab (values of the mesh):

- **Max Distance** (default 250 mm): how far other geometry darkens a surface. Good values are about the gaps where large parts should still shade each other; in a cockpit, a few cm to 10 cm.
- **Auto Distance** (default on) and **Factor:** a small object bakes with a shorter distance, the factor times the longest side of its own box, at most Max Distance. A small part is then shaded by its own shape and what is close to it. **Distance used: 40 mm** shows the result. The copies of a shared mesh all use the first copy's distance.
- **Distance Falloff** (default on) and **Steps:** an occluder darkens less the farther it is, from full at the surface to nothing at the distance. Cycles bakes about **Steps** times longer; FSS OptiX follows the curve exactly.
- **Falloff Curve** (with Distance Falloff on): how that darkening fades; how much an occluder darkens at half the distance is given in brackets. **Linear** (half), **Sharp** (default: contact shadows stay dark, farther occluders fade quickly: a quarter), **Smooth** (full close to the surface, a soft end: half), **Root** (stays strong far out and drops near the distance: 0.71, a darker AO).
- **Blending Quality** (shown with 2 or more frames, or a shared mesh): **Split Samples** shares the samples among the frames and copies, so the bake takes about as long as one view; **Full Quality** (default) bakes every view with all samples: less noise, as many times slower as there are views.
- **FSS OptiX Samples** (default 4096) and **Cycles Samples** (default 256): the rays per master pixel of each baker; only the one the [Baker](#general) can use is shown, both with **Auto**.
- **Denoise** and **Strength** (1: the filtered value, 0: the bake): the AO is cleaned of noise after its bake. The raw bake is kept beside it, so changing these settings later only re-runs the denoise (**AO Denoise to Re-run**), without baking again.
- **Method:** **OIDN** (Intel Open Image Denoise on each group of islands apart, so islands do not bleed into each other; fast, only **Strength**), or **Surface Filter**, a filter that smooths along the surface and keeps sharp edges, curvature changes and contact shadows. Its **Filter** section: **Radius** (how far a pixel is averaged with others), **Max Levels** (how far the filter can reach at most), **Smoothing** (higher smooths more and can soften contact shadows; lower keeps more detail and more noise), **Sharp Angle Threshold** (faces of an edge sharper than this are never averaged), **Curvature** (**Similar**, **Shrink** or **Off**) with its **Threshold**, and **Noise** (**Measured** on the master, or **From Samples**, which usually smooths more). With Curvature not Off, **Curvature Width** shows too.

**The curvature guide:** the Surface Filter's **Curvature** uses the object's curvature master as a guide when one exists and is up to date, whatever its layout. Without one, the AO is denoised without the guide, and the job's report says **AO denoised without the curvature guide**. An AO bake never writes a curvature: bake the [Curvature](#curvature) first when you want the guide.

### AO To Master

The AO written from a source instead of traced:

- **Source:** **Vertex Color** (default: a component of a colour attribute, **Read** and **Component**, red by default), **Texture Slot** (the red of the ORM texture of the object's texture set), **Texture File** (a file of the object's, **File** and **UV Map**, and the **Component**) or **Custom** (the object's own **AO** value, the same on every face). See [To Master Sources](#to-master-sources).
- An AO replaced from a source is the source's alone: it is not denoised and never goes **Surroundings Changed**.
- With **Blend with Master**, the source is mixed into the traced AO (for example **Multiply** to paint a mask over it).
- In Edit Mode the tab paints the AO value on the selected faces (see [Painting in Edit Mode](#painting-in-edit-mode)).

### AO From Master

Where the AO goes (see [From Master](#from-master) for the rows every layer shares):

- **Target:** **Separate File** (a file of its own in the **Output Folder**) or **Texture Set** (the texture set's ORM texture, the material's ORM slot, in place: the AO into its red; green, blue and alpha stay). **Roughness** and **Metal** share the Target: one ORM texture per texture set, so a line under the row says **Shared with Roughness and Metal**.
- **Occlusion** (shown when an object of the set has an LO master): **AO**, or the AO combined with the LO by one of the Preview's two mixes, with the **M Level**, **M Contrast**, **M Pivot** and **B (Base)** below it. Texels without an LO keep the AO. GI is never written into the occlusion.
- **With Separate File:** **Output Folder** (empty: a folder `<blend name>_ao` beside the `.blend`; shared with Roughness, Metal, LO, GI and Normal, said under it) and **File** (default `<material>_COMP_RGB16.png`; clear it to go back to the default).
- **Advanced:**
  - With Texture Set, the ORM texture's name. With Separate File, **Resolution** (the size of a new file: the ORM texture's size, or 256 to 8192 pixels per side; an existing file keeps its own, shown as **Resolution: 4096 x 4096 (the file's size)**), **Channels** (**Greyscale**: the AO in red, green and blue; **Red (ORM)**: the AO in red) and, with Red (ORM), **Green and Blue**: **White** (MSFS then uses the material's roughness and metallic factors), **From ORM Texture** (the ORM texture's roughness and metallic; at another size, **Another size: roughness and metallic are resampled** and **Sampling**: **Automatic**, **Nearest** or **Bicubic**) or **Custom** (**Roughness**, default 1.0, and **Metal**, default 0.0, which MSFS multiplies the material's factors by). They fill a new file only, and only what a Roughness or Metal From Master does not write.
  - **Padding** (default 8 px): the pixels written around each island; shared with Roughness, Metal, LO and GI (said under it).
  - **Soften Sharp Edges** and **Width:** convex sharp edges (a lip, a rim) are written as slightly rounded: the darker side brightens toward the brighter side at the edge. Inside corners keep their contact shadow.
  - **Strength** (default 1.0): how much of the AO's darkening is written. 0.5 writes half (black becomes 50 % grey), 0.0 white. To fade only the shading from farther parts, use the **Falloff Curve** instead.
  - **Edge Filter:** how a texture pixel that spans several faces (a fold, a hole's rim, a bevel) blends them, in every layer: **Box** (default: each face by its share of the pixel), **Adaptive** (the pixel's centre counts more, the more so the sharper the fold: crisp edges at folds), or **Wide** (each pixel also takes half a pixel of its neighbours: thin contact shadows and rims as smooth lines, the whole texture slightly softer). Object UV layers always average their 16 master pixels evenly.
  - Soften, Strength and the Edge Filter change only what is written: the masters stay, so a new value needs only From Master, no bake.

## Curvature

The curvature is a layer of its own: it is computed from the edges of the mesh alone, in its own layout. It needs no AO master and does not change the AO; an object tagged **Skip-AO-Bake** has its curvature as any other.

- **Bake Master: Curvature Width** (a value of the mesh, default 1 mm): how far from a sharp edge its curvature band reaches, the same on every island. A changed width makes the layer **Curvature Other Width**. The bake takes seconds per object (no rays).
- **To Master: Source:** **Texture File** (default: a curvature map, 0.5 flat, **File**, **UV Map** and **Component**), **Vertex Color** (**Read** and **Component**) or **Custom** (the object's own **Curvature** value, 0.5 flat). Use it for a curvature map made elsewhere: it is graded by its mesh alone.
- **From Master:** always a separate 16-bit grey file: **Output Folder** (empty: the AO's) and **File** (default `<material>_curvature.png`); **Advanced**: **Resolution** and **Padding**. Where an object has no curvature master, the file is flat grey.
- The AO's Surface Filter uses an up-to-date curvature as a guide (see [The curvature guide](#ao-distance-samples-and-denoise)).

## Lights Occlusion and GI

**LO** is how much of the light coming in through the windows reaches each point, with its bounces (grey); **GI** is the colour the bounced light takes from the surfaces it comes from (a tint). One bake makes both. The light comes in through the objects tagged **Light Portal** (see [Tags](#tags)), which shine white from both sides.

### LO Bake Master

- **Bake: LO GI:** which of the two the job bakes (for the whole file).
- **Frames:** **Default** (**Static Frames** or **Moving Frames** of [Default Settings > General](#general), as the AO's) or **Manual** with a count: the LO is baked in this many frames spread over the animation of what moves and blocks light (the object included), and the most lit frame is kept. The copies of a shared mesh share one master: every copy is baked in the highest count among them (**Baked in 5 frames: another copy of its mesh has 5**).
- **Flatten LO:** how the object's LO is used once a bake has recorded the choice: **Off** (as baked), **White** (LO 1: the AO alone decides the occlusion; no LO or GI is traced for it) or **Mean** (one value, the mean of its LO, on every texel). Until a bake records it, a line says what is used (**Used: white until a bake**).
- **Light Occluders: Scene** (a section, open at first): by default every visible mesh at any distance blocks light, except objects tagged **Light Portal**, **Decal**, **Non-AO-Occluder**, **Non-Light-Occluder** or **Invisible**; a moving one where it stands at the frame baked. The list adds objects (they block light where they stand now, even moving) or excludes them, with the same row buttons, **Pick** and **Clear** as the [Custom Occluders](#custom-occluders); the header then says **Light Occluders: Scene + 2 listed**.
- **Advanced** (values of the mesh):
  - **Bounce Surfaces:** **Surface Colour** (the light bounces off each surface's own colour; **Loss Scale**: each surface loses this share of what its colour loses at a bounce, below 100 % the LO gets brighter and flatter, default 25 %; **Fallback Grey** for surfaces without a colour to read) or **Grey** (every surface bounces as one grey, **Lost per Bounce**; the GI still takes the surfaces' colours).
  - **Allow Lights Passthrough** (default on) and **Passthrough** (default 10 %): every surface lets this share of the light pass through it, both sides.
  - **Bounces** (default 32) and **LO Samples** (default 1024).
  - Where FSS OptiX cannot run, **LO and GI bake with Cycles here**.

### LO To Master and From Master

- **To Master:** **Write: LO GI** chooses which; each has its own **Source**: **Texture File** (default: **File** and **UV Map**, the LO's **Component**) or **Vertex Color** (**Read**, the LO's **Component**). Such a layer is graded by its mesh alone; Flatten LO set later takes effect at its next To Master or bake.
- **From Master, Texture Set:** separate files of the texture set in the AO's **Output Folder**: `<material>.lo.png` (grey) and `<material>.gi.png` (colour), white where nothing is written; **Advanced: Padding** (the AO's). A line under the Output Folder and the Padding names the layers sharing them. LO goes into the texture's occlusion only through the AO's **Occlusion** (see [AO From Master](#ao-from-master)).
- **From Master, Vertex Color:** the LO into its **LO Component** of the colour attribute **Read** names, or the GI into its colour: one at a time (**Tick LO or GI: they go into the same colour attribute**).

## Albedo, Roughness, Metal and Emissive

The material channels have no Bake Master: their **To Master** reads them from a source.

### To Master Sources

**Source** of each layer (an object value with Default):

| Source | Albedo | Roughness | Metal | Emissive | What it reads |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Material** | yes | yes | yes | yes | What the object's material gives at the Principled BSDF's Base Color (before the MSFS AO multiply), Roughness, Metallic and Emission Color, baked by Cycles (**Advanced: Samples**, default 64). |
| **Vertex Color** | colour | **Vertex Color Green** | **Vertex Color Blue** | colour | A colour attribute of the mesh (**Read**); the grey layers read a **Component**. |
| **Custom** | colour and **Alpha** | value | value | colour | The object's own value or colour, the same on every face. |
| **Texture Slot** (default) | Base Color | the ORM's green | the ORM's blue | Emissive | The texture in that slot of the object's texture set, as it is, through its UV map (not what the material makes of it). The tab lists the slot's files. A texture packed in the .blend works as a file does (**name.png (packed)**). |
| **Texture File** | yes | yes | yes | yes | A file of the object's (**File**), as it is, through **UV Map** (empty: the texture set's). The grey layers read a **Component**. |

The AO, the Curvature, LO and GI have sources too, listed in their own sections. What every source has in common:

- **A source the object does not have** shows in red under the rows, for example **no ORM texture in MATERIAL**, **choose the texture file**, **file.png not found**, **no UV map UVMap.001** or **no second colour attribute**. Each object without it is skipped by the job, with the reason in its report; when no selected object has it, **Enqueue** is greyed.
- **To Master writes the layer of every selected object,** whatever its state.
- **The material is read at the job's start:** you can bake from a temporary material (a high-resolution texture, a changed colour) and put the real one back afterwards. A layer from a source goes out of date only when the mesh changes, not when the material or the surroundings change.
- **A material without a Principled BSDF** on its Material Output: the Material source skips that texture set, and the report says so.
- **A texture's values go in as they are stored;** the vertex colour's values are linear: a grey painted at 0.5 gives 0.5.

### Custom Values and Colours

**Custom** bakes one value or colour per object, the same on every face, without painting it into the vertex colour.

- **Each object keeps its own,** saved in the `.blend` with the object. Changing the object's material does not change it. It has no Default: the slider is the object's own value (**Albedo** white and **Alpha** 1.0, **Roughness** 1.0, **Metal** 0.0, **Emissive** black at first).
- **A colour bakes as the material's Base Color or Emission Color would:** pick it as you would there.
- When the selected objects have different values, a red line says so: each object bakes its own. To give several objects one value, set it on one and use Blender's right-click **Copy to Selected**.
- **A Custom channel bakes fast:** the value is written straight into the master's pixels, without Cycles.
- A shared mesh takes the value of the copy its channels are baked from (**Bake Copy**); a Custom emissive is not combined over the copies.
- Changing a value does not make the master out of date: write the layer again.

### Vertex Colours

**Read** (an object value) chooses the colour attribute every vertex colour source and Fetch use:

- **Active Attribute** (default): the mesh's active colour attribute (the one Vertex Paint paints).
- **Second Color Attribute:** the second row of the mesh's **Color Attributes** list (**Object Data Properties**), whatever is active or render. An object with fewer than two lacks the source.

**Keep the real vertex colours as the first attribute,** active and render, and paint the bake values into a second one:

- Only one colour attribute is exported per mesh: the render one by the MSFS 2024 export, the active one in a merge group and by the MSFS 2020 export. A painted bake attribute left active can ship as the model's vertex colour.
- Vertex Paint paints the active attribute: make the second one active while you paint and while its job runs, then make the first one active again. With **Read** on **Second Color Attribute**, the bake reads the second attribute whichever is active, so you can make the first one active right after painting.
- A new mesh gets a white `Color` attribute from the MSFS exporter. It is the first attribute, so **Second Color Attribute** never reads it.
- A shared mesh's attribute belongs to the mesh, so every copy has the same values.

To paint a mask over a baked layer, write it **To Master** from the vertex colour with **Blend with Master**, **Method: Multiply**: 1.0 changes nothing, 0.5 halves it.

### Channels From Master

- **Albedo:** **Target** **Separate File** (default: **Output Folder**, empty the AO's, and **File**, default `<material>_ALBD_RGB16.png`) or **Texture Set** (the texture set's Base Color texture, the material's base colour slot, in place: red, green and blue; the alpha only with **Alpha** on). **Advanced:** **Alpha** (the set's albedo has an alpha channel: it is written, and a new file is `<material>_ALBD_RGBA16.png`), the slot's texture or the new file's **Resolution**, **Padding**.
- **Emissive:** **Target** **Separate File** (default: **Output Folder** and **File**, default `<material>.emissive.png`) or **Texture Set** (the texture set's Emissive texture, the emissive slot's, in place: red, green and blue, alpha stays). **Advanced:** the texture or **Resolution**, **Padding**.
- **Roughness** and **Metal:** the AO's **Target** (one setting for the three, **Shared with AO and Metal** under it in the Roughness tab): **Texture Set** writes the ORM texture's green or blue (**Into the ORM texture's green**); **Separate File** writes `<material>.roughness.png` or `<material>.metal.png` beside the AO's file (16-bit grey, at the AO file's Resolution). **Advanced: Padding** (the AO's, shared).
- With the slot texture as target, an 8-bit file is written as 16-bit (**8-bit file: written as 16-bit**), its values kept.

## Normal

The Normal layer holds the surface direction, kept in the object's space, so it can be written into any UV layout.

- **To Master: Source:** **Texture Slot** (default: the texture in the Normal slot of the object's texture set, through its UV map), **Texture File** (a normal map of the object's, **File** and **UV Map**), **Material** (the normal the material gives, its normal map, bump and the mesh, baked by Cycles in object space; costs a Cycles bake of every tile) or **Mesh** (the mesh's own smooth normals: a flat normal map).
- **Space** (with Texture Slot and Texture File): **Tangent** (default: the MSFS kind, in the tangent space of the map's UV map) or **Object** (each texel the normal's X, Y and Z in the object's space, read as stored).
- **The DirectX convention:** tangent-space maps are read and written as MSFS wants them, DirectX (green down). There is no OpenGL choice.
- **Replace only:** a normal is not blended, and it is not painted in Edit Mode (**The normal is not painted: Object Mode**).
- Its **Master Layout** section is inside the To Master tab. A normal from any source is graded by its mesh alone.
- **From Master:** **Target** **Separate File** (default: `<material>.normal.png` in the AO's **Output Folder**, 16-bit RGB, flat where nothing is written) or **Texture Set** (the texture in the material's Normal slot, in place, at its own size and bit depth; alpha stays; a copy of the file is kept in the bake folder before the first write). **Space:** **Tangent** (default: the tangent space of the texture set's UV map, DirectX) or **Object**. **Advanced:** the Normal's own **Resolution** of a new file (per texture set; it started at the AO's when the file was first opened with this version) and **Padding** (default 8 px). The Output Folder is the AO's, shared (said under it).

## From Master

Every layer's **From Master** tab writes its master into the texture set, or into the vertex colour.

- **Write Into** (AO, Albedo, Roughness, Metal, Emissive, LO and GI): **Texture Set** or **Vertex Color** (see [Fetch](#fetch-masters-into-the-vertex-colour)). Curvature and Normal write into the texture set only.
- **Texture Set** (after a Refresh): a drop-down of the shown object's texture sets, to see and change each one's settings. Below it, the set's tick and **NAME: 12 objects write it**: unticked, From Master leaves the set as it is.
- **Write** (a setting of each texture set; **Default** follows Default Settings' **Write** and names it, for example **Default (Selected Objects Only)**):
  - **Selected Objects Only** (the default): the texels of the selected objects (where they lie over another object of the set, the one written on top) and their padding; every other texel of the file stays as it was.
  - **All Objects Sharing the Material:** every object of the texture set.
- **Target:** **Separate File** or the texture set's own texture, in place (see each layer). A layer without a slot in the MSFS material (Curvature, LO, GI) has Separate File only.
- **Enqueue** writes every ticked texture set of the selected objects. Lines with a warning icon name what stops it, for example **No texture in the ORM slot**, **No texture in the base colour slot**, **No texture in the normal slot** or **Output folder cannot be made: …**; Enqueue is then greyed and names it.

### What From Master Writes

| Layer | In place (Target) | Separate File |
| :--- | :--- | :--- |
| AO | red of the ORM slot's texture (**Texture Set**) | `<material>_COMP_RGB16.png` (or its **File**) in the AO's folder |
| Roughness | green of the ORM slot's texture (the AO's Target) | `<material>.roughness.png` in the AO's folder |
| Metal | blue of the ORM slot's texture (the AO's Target) | `<material>.metal.png` in the AO's folder |
| Albedo | the base colour slot's texture (**Texture Set**) | `<material>_ALBD_RGB16.png` (or its **File**) in its folder |
| Emissive | the emissive slot's texture (**Texture Set**) | `<material>.emissive.png` (or its **File**) in its folder |
| Normal | the Normal slot's texture (**Texture Set**) | `<material>.normal.png` in the AO's folder |
| Curvature | (always a separate file) | `<material>_curvature.png` (or its **File**) in its folder |
| LO, GI | (always separate files) | `<material>.lo.png`, `<material>.gi.png` in the AO's folder |

- **In place:** the texture's other channels and its alpha stay byte for byte. A copy of the file is kept in the bake folder before the first write.
- **Packed textures:** a texture packed in the .blend is written back into the .blend, not to disk. **Save the .blend to keep it.** Unsaved painting on a packed texture is refused: use **Image > Pack** in the Image Editor first. A texture packed in a linked .blend can be read, not written.
- **Separate files** are 16-bit. A new file takes its **Resolution**; an existing one keeps its size. Where nothing is written yet, a new AO, albedo, LO or GI file is white, a new emissive, roughness or metal file black, a new curvature file 50 % grey, a new normal file flat.
- **Per object:** only the faces of the objects written and their padding; padding only where no other face of the texture set lies.
- **A layer in a bad state:** **Shape Changed** is copied as it is (listed in the report). **Mesh Changed** is skipped: the texture keeps its pixels under that object's faces, and the report lists it. Where an object has no AO master, its faces are written white; where it has no master of a material channel, they keep their pixels in that channel.
- **The report** counts the faces whose master has less than 4 times their texture's detail.

### Fetch: Masters Into the Vertex Colour

**Write Into: Vertex Color** reads the selected objects' masters at every face corner into the colour attribute **Read** names, so you can paint over them and bake them back.

- **AO, Roughness and Metal** fetch together: red the AO, green the roughness, blue the metal (**AO in red, roughness in green, metal in blue**). A layer without a master keeps that component as it is.
- **Albedo** and **Emissive:** the colour. **LO:** its component; **GI:** the colour.
- They all write into the same attribute, so a Fetch replaces what is painted there.
- It needs a Refresh first, and a master of the layer among the selected objects.
- **The attribute:** with **Second Color Attribute**, a mesh that has only its first attribute gets a second one, `FSS_Bake` (white, not active, not render). A mesh without any colour attribute is skipped: Fetch never makes a first one. An attribute on points or in bytes is converted to a float attribute on face corners, with the same name and its values kept.
- **Skipped,** with the reason in the report: an object whose modifiers change the mesh (Mirror, Subdivision, Bevel), and a layer whose mesh changed since it was made. A shared mesh is written once.

The round trip:

1. **Refresh**, select the objects, and enqueue the layer's **From Master** with **Write Into: Vertex Color**; **Run**.
2. Make the attribute active and paint over it in Vertex Paint.
3. Enqueue the layer's **To Master** with **Source: Vertex Color**, and **Run**; then make the first attribute active again.

One value per face corner: detail between the vertices is lost, so writing a fetched master back with **Replace Master** smooths it. To keep the detail, paint a mask and write it back with **Blend with Master**, **Multiply**.

## Painting in Edit Mode

In Edit Mode, the **To Master** tab of **Ambient Occlusion**, **Albedo**, **Roughness**, **Metal** and **Emissive** paints the object's value on the selected faces of its master:

- The tab shows the object's value: **AO**, **Albedo** with **Alpha**, **Roughness**, **Metal** or **Emissive**.
- The button reads, for example, **Paint Albedo on 24 Faces of 1 Object (Replace)**, and paints at once (not through the queue). **Blend with Master** with **Method: Multiply** multiplies instead.
- Curvature, LO and GI and the Normal are not painted; their tabs, and Bake Master and From Master, ask for Object Mode.

## The Jobs Queue

The **Jobs Queue** runs the jobs in the order of the **Enqueue** clicks. Its first line says how many are pending, and whether the queue runs or is paused.

- **Run** runs the queue from its first pending job, one job after the other. While it runs you can enqueue more jobs and remove pending ones.
- **Pause** (while running) stops after the current tile (From Master: after the current texture set); the second Blender and FSS OptiX quit and free their memory, so you can do heavy work meanwhile. **Resume** continues at the next tile; an object whose mesh or surroundings changed meanwhile starts again.
- **Cancel** stops the running job after its current tile, and the queue: the object being baked keeps its old master, and the pending jobs stay.
- **Clear** (while the queue does not run) removes every job: pending, finished, failed and paused ones.

What the panel shows:

- While it is empty, it shows only **No job: Enqueue adds one**; the buttons come with the first job.
- **The overall bar:** **1 Done, 4 Pending, spent 11:23, left 3:10**.
- **The jobs that ended, in a box,** above the running and the pending ones: a green tick for a finished job, a red cross for a failed one.
- **Each job,** for example **AO Bake Master [4 Objects]** or **Albedo From Master [2 Objects]**, with its state icon and, when it ended, its time. **X** removes any job but the running one (a finished job's masters and textures stay). The fold arrow shows its objects, each with its result; a pending job's objects each have an **X** too.
- **The running job:** its bar, the object, and **Tile 2 of 8** and **Frame 3 of 5** where they apply.
- **A finished job:** its last report lines. A finished blend job has **Undo Blend** (the last blend of that job's objects, whatever is selected).

**A job keeps what it was given:** the selected objects (by name), their meshes, the frame and every value as they were at its click. Changing a value afterwards does not change a queued job.

**A failure stops the queue:** an object renamed or deleted since it was enqueued (**renamed or deleted since enqueued**), a mesh changed since (**mesh changed since enqueued**), or a bake that failed. The job is marked failed with the reason on the object's row, and the jobs after it stay pending, because each job may depend on the ones before it (a bake, then the From Master of what it baked). Fix or remove the failed job, then **Run** again for the rest.

**The queue lives in memory:** it is gone when you open a file or quit Blender.

**Run In** ([Default Settings > General](#general)): **Background** (default: the second Blender has no window) or **Foreground** (with FSS OptiX, its window shows the bake and a preview of the master; with Cycles, the second Blender opens a window).

## Preview

The line with the eye under the Jobs Queue shows a layer on the model in the viewport, as From Master would write it, without writing a file or changing the textures or the export.

- **Layer:** the layer shown, among those that have a master in the last Refresh (**No Masters** without any).
- **Selected** shows it on the selected objects (the other objects of their texture sets keep their material); **All** on every texture set with masters of the layer; **Off** removes it. The pressed button shows what is on.
- Faces without a master of the layer show magenta.
- **The AO and LO together:** the two mixes **B × AO + (1-B) × LO\*M** and **AO × (B + (1-B) × LO\*M)**, with **M Level**, **M Contrast**, **M Pivot** and **B (Base)**; **Albedo + GI** has **GI Strength**. For the AO, the LO and the mixes, **× Albedo** shows the result times the material's albedo, and **Full Material** renders the material itself with the result as its occlusion.
- **Normal: Space:** **Object** (default: each pixel's normal in the object's space, as the master holds it) or **Tangent** (the pixels From Master writes with **Space: Tangent**, the MSFS kind).
- The images' size and depth are **Preview** in [Default Settings > General](#general).

## Default Settings

**Default Settings** holds the value every object at **Default** uses (**Every object at Default uses these values**), and the settings of the whole file. It has the same layer boxes as the selected objects, with the same rows but no Default choice, each with **Reset** in its header (back to the add-on's values); **General** comes first.

### General

- **Reset All** (in its header): every layer's defaults and General back to the add-on's.
- **Baker:** **Auto** (**FSS OptiX** when it can run here, on an NVIDIA GPU, else **Cycles**), **FSS OptiX** (default: the add-on's own baker of AO, LO and GI on the NVIDIA GPU, with its own denoiser; where it cannot run, or fails, Cycles bakes and the report says why; a line says so when it cannot run on this PC) or **Cycles**. A master baked by the other baker is not out of date.
- **Device** (**CPU** or **GPU**, shown unless the Baker is FSS OptiX): where Cycles bakes. Default GPU; without one, the CPU.
- **Threads:** the CPU threads of the bake and of From Master; 0: half of this PC's logical processors.
- **Run In:** see [The Jobs Queue](#the-jobs-queue).
- **Static Frames** (default 1) and **Moving Frames** (default 5): the **Frames** of an object that stands still and of one that moves (itself or with its parent), for the AO and the LO.
- **Preview:** the size of the preview images (**Auto**, each texture set at its own size, or 512 to 4096 px; default 2048) and their depth (default 16-bit).
- **Write:** what **Default** means in each texture set's **Write** row: **Selected Objects Only** (default) or **All Objects Sharing the Material**.

### Files Made Before Version 0.204

Version 0.204 changed the add-on's values, among them the **Master Density** (81.92 px/cm before), the sources (**Material** before), **Auto Distance** and **Distance Falloff** (off before). A file that already has masters keeps the values they were baked with, so nothing goes out of date by opening it. **Reset** and **Reset All** give it the new ones. A file without masters has the new values.

### The Layers' Defaults

Each starts with its **Master Layout** section (the Normal's under its **Advanced**), then its rows, for example: Ambient Occlusion's **Frame Blending**, **Shared Mesh Blending**, **Occluders** and **Source**, and its **Advanced**; Lights Occlusion and GI's **Flatten LO**, **LO Source**, **GI Source** and **Advanced**; Curvature's **Curvature Width** and **Source**; the material channels' **Source** and **Advanced: Samples**; the Normal's **Source**, **Space** and **Advanced: Padding**. A Texture File source chosen here makes each object read its own file.

## Tags

The toggles of each tag in the [Tags](fss-tools.md#tags) panel act in the bake on the objects that carry the tag (not on their children):

- **Non-AO-Occluder:** the object never darkens other objects in the AO, and blocks no light in LO and GI. It still gets a master of its own.
- **Non-Light-Occluder:** the object blocks no light in LO and GI, for moving parts whose shadow would stay where they stood, such as a yoke. The AO still sees it.
- **Skip-AO-Bake:** the object gets no AO, LO or GI; its master holds the material channels, the Curvature (**Bake Master** and **To Master** as for any object) and the Normal. It still darkens other objects.
- With **Non-AO-Occluder** and **Skip-AO-Bake** both on, the object neither darkens nor gets an AO: suits collision meshes, clickspots and helpers.
- **Light Portal:** the openings the light of LO and GI comes in by (the windows): they shine white from both sides, get no master and darken nothing.
- **Decal:** the object gets no master of any layer and casts no AO. In LO and GI its front shows its colour and alpha, its back lets all light through.
- **No Texture:** no master, but it still darkens others. **Invisible:** no master, and it darkens nothing. **No Export** does not change the bake: such an object is baked and darkens as any other.

## The Workflow

1. **Save the `.blend`** once.
2. **Tag** what must not darken or be baked (see [Tags](#tags)).
3. Press **Refresh** in **Masters**.
4. **Select** the objects, or click a state's count in **Masters** (for example **Missing**).
5. Open the layer's box, check its values and its **Master Layout**, and press **Enqueue** in **Bake Master** or **To Master**; then **Enqueue** in **From Master** to write the textures.
6. Press **Run** in the **Jobs Queue**, and read each job's result there and, for details, in the system console.

- **After a new Pack or a larger texture:** select the objects and enqueue only **From Master**: the masters are written into the new UVs.
- **After a mesh edit:** **Refresh** shows **Mesh Changed** or **Shape Changed**; select those objects and make the layer again.

## Limits and What to Watch Out For

- **A master follows the mesh, not the UVs.** A larger texture does not give a master more detail: raise the layer's **Master Density** and make it again. The size line of the **Master Layout** section turns red below **1.00 x texture**.
- **One master per shared mesh:** all copies show the same AO.
- **Dark patches on an n-gon:** an n-gon that is not quite flat splits into thin tilted triangles that bake dark. [Find Bent N-gons](fss-tools.md#find-bent-n-gons) (tab **FSS Tools** > **Checks**) finds them; flatten those faces or cut them into quads and triangles, then bake again.
- **The masters live only in the bake folder.** Deleting or moving `<blend name>.bake` loses them; renaming the `.blend` starts a new, empty bake folder.
- **From Master writes into files on disk** (a packed texture: into the .blend, kept once you save it). With a texture slot as Target it changes your texture files in place; the first version of each is kept in the bake folder.
- **The queue is not saved:** opening a file or quitting Blender loses the pending jobs.
