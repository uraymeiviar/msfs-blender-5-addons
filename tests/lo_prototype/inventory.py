"""LO/GI prototype, step 1 (journal 20261128.light-occlusion-gi-bake.md, Session 1 hand-off): inventory of the
cockpit copy. Opened read-only: nothing is saved.

    cpucap.exe 50 blender.exe -b --factory-startup tests/_work/ia/COCKPIT.blend --python tests/lo_prototype/inventory.py
        -- <out.json>

Writes a JSON with every mesh object (name, data, users, polygons, materials and their class, tags, LOD mark,
hidden flags, world bounds), the scene's bake settings and tag marks.
"""

import json
import sys

import bpy
import numpy as np

sys.path.insert(0, __file__.rsplit('\\', 1)[0].rsplit('/', 1)[0])
import lo_common as lc  # noqa: E402


def main():
    out = sys.argv[sys.argv.index('--') + 1]
    scene = bpy.context.scene
    sp = scene.bl_system_properties_get()
    bake = {}
    if sp is not None and 'fss_ao_bake' in sp:
        b = sp['fss_ao_bake']
        bake = {k: (b[k] if isinstance(b[k], (int, float, str)) else str(b[k])) for k in b.keys()}
    marks = {p: lc.scene_marks(scene, p) for p in lc.MARK_PROPS}
    objs = []
    for o in scene.objects:
        rec = dict(name=o.name, type=o.type, parent=o.parent.name if o.parent else '',
                   hide_render=o.hide_render, hide_viewport=o.hide_viewport, hidden=o.hide_get(),
                   visible=o.visible_get(),
                   tags=lc.get_tags(o), lod=lc.lod_mark(o), colls=[c.name for c in o.users_collection])
        if o.type == 'MESH' and o.data is not None:
            me = o.data
            m = np.array(o.matrix_world)
            bb = np.array([tuple(v) for v in o.bound_box])
            w = (m[:3, :3] @ bb.T).T + m[:3, 3]
            rec.update(data=me.name, users=me.users, polys=len(me.polygons),
                       uv=[u.name for u in me.uv_layers],
                       mats=[(s.material.name if s.material else '', lc.material_class(s.material))
                             for s in o.material_slots],
                       bmin=w.min(0).tolist(), bmax=w.max(0).tolist(),
                       mods=[md.type for md in o.modifiers],
                       animated=lc.has_animation(o))
        objs.append(rec)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(dict(file=bpy.data.filepath, bake=bake, marks=marks, unit=scene.unit_settings.scale_length,
                       objects=objs), f, indent=1)
    print('inventory written', out, len(objs))


main()
