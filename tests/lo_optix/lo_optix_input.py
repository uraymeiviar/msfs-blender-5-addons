"""The input of the FSS OptiX LO prototype (lo-proto.exe in F:\\glider, src/apps/lo-proto) for CCD_L, made by the
add-on's own code (journal 20261202.optix-lo-baker.md, Session 1's step 1).

    cpucap.exe 50 blender.exe -b --factory-startup tests/_work/lo_optix/COCKPIT.blend
        --python tests/lo_optix/lo_optix_input.py -- run=seedA

The add-on's runner (fss_blender_tools/ao_bake_runner.py) is loaded without its main() and given the job of a Cycles
run (tests/_work/lo_optix/<run>/job.json, written by lo_optix_cycles.py); its LO code (ao_bake_lo.py) then builds the
LO scene (lo_scene) and the LO layout (lo_layout, kept from the Cycles bake: the same master) and shows the item's view
(show_view), as the Cycles bake does. Written into tests/_work/lo_optix/input.bin (read by lo-proto.exe):

- the triangles of every object the view shows, in the LO scene's space (world moved by its shift; the target's
  first triangle and count in input.json, for lo-proto.exe's --target; a mirrored object's corners in the other
  order, as Cycles flips its geometric normal), with corner
  normals, a kind (Light Portal 1, decal 2) and an alpha: the constant Alpha of the Principled BSDF the LO surface
  takes (lo_material); a linked Alpha (a texture) is written as 1 and counted (the prototype skips textured alpha);
- the master's pieces: the core triangles and the skirt slivers as lo_item places them (positions + delta), their
  corner normals, the scene triangle each lies on (the target's triangle: the rays skip it), and the change of their
  barycentrics per master pixel;
- one item per filled master pixel, as the bake fills it: the core's owner (rasterize_ids), else the skirt's owner
  inside an island rectangle (bake_tile's rule), with the barycentrics at the pixel centre.

input.json beside it: the counts, the textured-alpha triangles, the checks and the export's time; input_items.npz: the
items' pixels and streams for the comparison.

Phase 2 (Session 3's step 1): colour=1 writes an FSSLOIN2 input (out=input_colour, work=p2: into
tests/_work/lo_optix/p2/): the above, then each surface's colour and alpha from its material (lo_optix_colour.py: what
feeds the Principled BSDF's Base Color before the MSFS .Apply AO Group and its Alpha, as programs; the UV maps' and the
colour attributes' corners of every triangle, from the LO scene's own meshes; the images as linear half floats).
input_colour.json lists every material with its kind, its triangles and the images' sizes and memory.

    cpucap.exe 50 blender.exe -b --factory-startup tests/_work/lo_optix/p2/COCKPIT.blend
        --python tests/lo_optix/lo_optix_input.py -- work=p2 run=colourA colour=1 out=input_colour

Speed phase (Session 5's step 6): nodecals=1 leaves the decals out of the LO scene (the job's LO items list no
decals: neither shown nor in the scene), as lo_optix_variant.py's nodecals=1 does for Cycles.
"""

import json
import sys
import time
import types
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
ADDON = REPO_ROOT / 'fss_blender_tools'
WORK = REPO_ROOT / 'tests' / '_work' / 'lo_optix'
TARGET = 'CCD_L'
FLAG_PORTAL, FLAG_DECAL = 1, 2


def args():
    a = dict(run='seedA', out='input', work='', colour='0', nodecals='0')
    for x in sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []:
        k, v = x.split('=', 1)
        a[k] = v
    return a


def log(msg):
    print(f'[lo_optix_input {time.strftime("%H:%M:%S")}] {msg}', flush=True)


def load_runner(job_path):
    """The add-on's runner module without its last statement (the try: main() that bakes the job)."""
    path = ADDON / 'ao_bake_runner.py'
    src = path.read_text(encoding='utf-8')
    cut = src.rindex('\ntry:\n    main()')
    mod = types.ModuleType('_fss_ao_bake_runner')
    mod.__file__ = str(path)
    argv = sys.argv
    sys.argv = [argv[0], '--', str(job_path)]
    try:
        exec(compile(src[:cut], str(path), 'exec'), mod.__dict__)
    finally:
        sys.argv = argv
    mod.log = log  # not into the bake folder's bake.log
    return mod


def leave_out_decals(R):
    """The job's LO items without decals (Session 5's step 6): lo_scene and views_of then leave them out. The count
    of names taken out."""
    gone = set()
    for it in R.ITEMS:
        if it.get('layer') != 'LO':
            continue
        gone.update(it.get('decals') or ())
        it['decals'] = []
        it['occluders'] = [n for n in it['occluders'] if n not in gone]
        for c in it.get('copies') or ():
            c['occluders'] = [n for n in c['occluders'] if n not in gone]
    return len(gone)


def material_alpha(R, material):
    """(alpha, textured) of an LO surface made from this material (lo_material's reading of its Alpha)."""
    if material is None:
        return 1.0, False
    p, _out = R.principled_of(material)
    if p is None:
        return 1.0, False
    asock = p.inputs['Alpha']
    if R._through_reroutes(asock) is not None:
        return 1.0, True
    return float(asock.default_value), False


def jacobians(uv):
    """(n, 4): dl1/dx, dl1/dy, dl2/dx, dl2/dy of triangles with master UVs uv (n, 3, 2), 0 where degenerate."""
    e1 = uv[:, 1] - uv[:, 0]
    e2 = uv[:, 2] - uv[:, 0]
    det = e1[:, 0] * e2[:, 1] - e2[:, 0] * e1[:, 1]
    ok = np.abs(det) > 1e-20
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    return np.stack([e2[:, 1] * inv, -e2[:, 0] * inv, -e1[:, 1] * inv, e1[:, 0] * inv], axis=1)


MISSING_ATTR = 0.0  # Cycles: a Color Attribute node whose attribute the mesh lacks gives 0 (colour and alpha)
EXTENSIONS = dict(REPEAT=0, EXTEND=1, CLIP=2, MIRROR=3)


def corner_data(recs, ev):
    """Per triangle (in the GAS's order) the corners of every UV map and colour attribute the programs read."""
    n = sum(r['k'] for r in recs)
    K, A = len(ev.uvmaps), len(ev.attrs)
    uvs = np.zeros((n, K, 3, 2), np.float32)
    attrs = np.full((n, A, 3, 4), MISSING_ATTR, np.float32)
    missing = dict(uv={}, attr={})
    at = 0
    for r in recs:
        me, loops, verts, k = r['mesh'], r['loops'], r['verts'], r['k']
        for j, name in enumerate(ev.uvmaps):
            layer = me.uv_layers.get(name) if name else next((x for x in me.uv_layers if x.active_render), None)
            if layer is None:
                missing['uv'][r['name']] = name
                continue
            a_ = np.empty(len(me.loops) * 2, np.float32)
            layer.uv.foreach_get('vector', a_)
            uvs[at:at + k, j] = a_.reshape(-1, 2)[loops]
        for j, name in enumerate(ev.attrs):
            ca = me.color_attributes
            if name:
                attr = ca.get(name)
            else:
                idx = ca.render_color_index
                attr = ca[idx] if 0 <= idx < len(ca) else None
            if attr is None:
                missing['attr'][r['name']] = name
                continue
            m_ = len(attr.data)
            a_ = np.empty(m_ * 4, np.float32)
            attr.data.foreach_get('color', a_)  # scene linear for byte and float colours alike
            a_ = a_.reshape(-1, 4)
            if attr.domain == 'POINT':
                attrs[at:at + k, j] = a_[verts]
            elif attr.domain == 'CORNER':
                attrs[at:at + k, j] = a_[loops]
            else:
                raise SystemExit(f"{r['name']}: colour attribute {attr.name} on {attr.domain}")
        at += k
    return uvs, attrs, missing


def surfaces(R, recs, lc, grey):
    """Each triangle's material entry, the materials (alpha and colour program offsets), the programs and the
    evaluator (its images, UV maps and colour attributes); and a table of the materials."""
    ev = lc.Evaluator()
    prog = lc.Program()
    entries, table, cache = [], {}, {}
    tri_mat = []

    def add(name, col, alpha, kind, why, k):
        for e in col + [alpha]:
            assert lc.depth(e) <= 16, (name, lc.show(e))
        code = (tuple(map(repr, col)), repr(alpha))
        if code not in cache:
            cache[code] = len(entries)
            entries.append((prog.add([alpha]), prog.add(col)))
        row = table.setdefault(name, dict(kind=kind, why=why, triangles=0, entries=set(),
                                          colour=[lc.show(e) for e in col], alpha=lc.show(alpha)))
        row['triangles'] += k
        row['entries'].add(cache[code])
        return cache[code]
    for r in recs:
        f = np.full(r['k'], 0xFFFFFFFF, np.uint32)
        if not r['portal']:
            ev.obj = r['object']
            slots = r['slots']
            for mi in np.unique(r['mat']).tolist():
                mat = slots[min(int(mi), len(slots) - 1)]
                sel = r['mat'] == mi
                k = int(sel.sum())
                res = lc.surface(R, mat, ev)
                if res is None:  # lo_material's grey surface
                    name = '(no material)' if mat is None else mat.name
                    idx = add(name, [grey] * 3, 1.0, 'fallback grey', 'no Principled BSDF', k)
                else:
                    col, alpha, kind, why = res
                    idx = add(mat.name, col, alpha, kind, why, k)
                    if ev.object_attrs:
                        table[mat.name].setdefault('object_attributes', set()).add(str(ev.object_attrs))
                f[sel] = idx
        tri_mat.append(f)
    for row in table.values():
        row['entries'] = len(row['entries'])
        if 'object_attributes' in row:
            row['object_attributes'] = sorted(row['object_attributes'])
    return np.concatenate(tri_mat), np.array(entries, np.uint32).reshape(-1, 2), prog.array(), ev, table


def main():
    global WORK
    a = args()
    if a['work']:
        WORK = WORK / a['work']
    colour = a['colour'] == '1'
    t0 = time.time()
    run = WORK / a['run']
    R = load_runner(run / 'job.json')
    decals_left_out = leave_out_decals(R) if a['nodecals'] == '1' else 0
    core = R.core
    lo = R.lo_module()
    item = next(it for it in R.ITEMS if it.get('layer') == 'LO' and it['object'] == TARGET)

    # lo_item's master, up to its layout (the Cycles bake's, kept)
    st = lo.lo_set()
    obj = bpy.data.objects[item['object']]
    key = item['key']
    dg = bpy.context.evaluated_depsgraph_get()
    uv_name = item['uv']
    ev = core.evaluated_triangles(obj, dg, [uv_name])
    mh = core.mesh_hash(ev)
    sizes = item['tex_size']
    skip = set(item['skip_slots'])
    sel = np.array([(m_ not in skip) and (str(int(m_)) in sizes) for m_ in ev['mat'].tolist()], dtype=bool)
    tri_src = np.nonzero(sel)[0]
    pos_w, _ = core.to_world(ev)
    used = np.unique(ev['tris'][tri_src])
    shift_i = (pos_w[used].min(axis=0) + pos_w[used].max(axis=0)) / 2
    pos, cn = core.to_world(ev, shift_i)
    tris, cnm = ev['tris'][tri_src], cn[tri_src]
    old = R._index_entry(key)
    if old and old.get('mesh_hash') == mh and float(old.get('density') or 0) > 0:
        D_ao = float(old['density'])
    else:  # lo_item's rule: no AO master of this mesh (the LO master keyed by its mesh), the density from the UVs
        size = np.array([float(sizes[str(int(m_))]) for m_ in ev['mat'][tri_src]])
        D_ao = core.master_density(pos, tris, ev['uv'][uv_name][tri_src] * size[:, None, None])
    D = D_ao / int(st['density'])
    m, kept = lo.lo_layout(key, mh, tri_src, pos, tris, cnm, D)
    assert kept, 'the LO layout of the Cycles bake was not kept'
    W, H = int(m['W']), int(m['H'])
    S = lo.lo_scene()
    delta = shift_i - S['shift']
    views, notes = lo.views_of(item, obj)
    assert len(views) == 1, (len(views), notes)
    view = views[0]
    M = np.array(view['mat'], dtype=np.float64)
    assert np.allclose(M, np.eye(4), atol=1e-5), M  # a static object: its pieces in place (float32 noise)
    Mn = np.linalg.inv(M[:3, :3]).T

    def place(p3):  # the pieces' placement (make_piece's matrix_world)
        return p3 @ M[:3, :3].T + M[:3, 3]

    def place_n(n3):
        n3 = n3 @ Mn.T
        return n3 / np.maximum(np.linalg.norm(n3, axis=-1, keepdims=True), 1e-30)
    lo.show_view(view)
    log(f'{TARGET}: master {W} x {H}, layout kept; LO scene {len(S["static"])} objects, shift {S["shift"]}')

    # the scene's triangles (the objects the view shows), in the LO scene's space
    t1 = time.time()
    verts, normals, flags, alphas = [], [], [], []
    textured = dict(portal=0, decal=0, other=0)
    constant_alpha = {}
    mirrored = []
    table = []
    mirrored_tris = 0
    base = None
    n = 0
    recs = []
    for name in sorted(S['static']):
        t = S['static'][name]
        if t.hide_render:
            continue
        o = bpy.data.objects[name]
        e = core.evaluated_triangles(o, dg)  # the evaluated mesh lo_scene copied into t, placed at t's matrix
        Mw = np.array(t.matrix_world, dtype=np.float64)
        p = (e['co'].astype(np.float64) @ Mw[:3, :3].T + Mw[:3, 3])[e['tris']]
        nm = np.linalg.inv(Mw[:3, :3]).T
        cw = e['cn'].reshape(-1, 3).astype(np.float64) @ nm.T
        cw /= np.maximum(np.linalg.norm(cw, axis=1, keepdims=True), 1e-30)
        k = len(e['tris'])
        if np.linalg.det(Mw[:3, :3]) < 0:  # mirrored: Cycles flips its geometric normal, so its corners turn here
            p = p[:, [0, 2, 1]]
            cw = cw.reshape(k, 3, 3)[:, [0, 2, 1]].reshape(-1, 3)
            mirrored.append(name)
            mirrored_tris += k
        portal, decal = name in S['portals'], name in S['decals']
        kind = 'portal' if portal else ('decal' if decal else 'other')
        f = np.full(k, (FLAG_PORTAL if portal else 0) | (FLAG_DECAL if decal else 0), np.uint32)
        al = np.ones(k, np.float32)
        if not portal:
            slots = [s.material for s in o.material_slots] or [None]
            for mi in np.unique(e['mat']).tolist():
                mat = slots[min(int(mi), len(slots) - 1)]
                alpha, tex = material_alpha(R, mat)
                sel_m = e['mat'] == mi
                if tex:
                    textured[kind] += int(sel_m.sum())
                elif alpha < 1.0:
                    constant_alpha[mat.name] = alpha
                al[sel_m] = alpha
        if colour:  # the LO scene's own mesh of this object: its corners as the GAS's (a mirrored one turned)
            me = t.data
            me.calc_loop_triangles()
            assert len(me.loop_triangles) == k, (name, len(me.loop_triangles), k)
            lp = np.empty(k * 3, np.int64)
            me.loop_triangles.foreach_get('loops', lp)
            vt = np.empty(k * 3, np.int64)
            me.loop_triangles.foreach_get('vertices', vt)
            mt = np.empty(k, np.int64)
            me.loop_triangles.foreach_get('material_index', mt)
            last = max(len(o.material_slots), 1) - 1  # an index past the slots takes the last (Geometry Nodes)
            assert (np.minimum(mt, last) == np.minimum(e['mat'], last)).all(), name
            assert (vt.reshape(k, 3) == e['tris']).all(), name
            order = [0, 2, 1] if name in mirrored else [0, 1, 2]
            recs.append(dict(name=name, object=t, mesh=me, k=k, loops=lp.reshape(k, 3)[:, order],
                             verts=vt.reshape(k, 3)[:, order], mat=e['mat'], portal=portal,
                             slots=[s.material for s in o.material_slots] or [None]))
        if name == TARGET:
            base, target_count = n, k
            assert name not in mirrored, 'a mirrored target: its pieces would turn too'
            assert np.allclose(p[tri_src], (pos + delta)[tris], atol=2e-5), 'the target triangles differ'
        table.append([name, int(n), int(k), kind])
        verts.append(p.astype(np.float32).reshape(k, 9))
        normals.append(cw.astype(np.float32).reshape(k, 9))
        flags.append(f)
        alphas.append(al)
        n += k
    assert base is not None
    scene_s = time.time() - t1
    log(f'scene: {n} triangles in {scene_s:.1f} s; textured alpha written as 1: {textured}; constant alpha < 1: '
        f'{constant_alpha}')

    # the pieces: core triangles and skirt slivers, each with the scene triangle it lies on
    ct = np.asarray(m['core_tris'], np.int64)
    cuv = np.asarray(m['muv'], np.float64)[ct]
    core_pos = place((pos + delta)[tris[ct]])
    ssrc = np.asarray(m['skirt_src'], np.int64)
    ns = len(ssrc)
    skirt_pos = place(np.asarray(m['skirt_pos'], np.float64).reshape(-1, 3, 3) + delta)
    skirt_uv = np.asarray(m['skirt_uv'], np.float64).reshape(-1, 3, 2)
    piece_dt = np.dtype([('position', '<f4', (9,)), ('normal', '<f4', (9,)), ('jacobian', '<f4', (4,)),
                         ('skip', '<u4'), ('padding', '<u4', (3,))])
    pieces = np.zeros(len(ct) + ns, piece_dt)
    pieces['position'][:len(ct)] = core_pos.reshape(-1, 9)
    pieces['normal'][:len(ct)] = place_n(np.asarray(cnm, np.float64)[ct]).reshape(-1, 9)
    pieces['jacobian'][:len(ct)] = jacobians(cuv)
    pieces['skip'][:len(ct)] = base + tri_src[ct]
    if ns:
        pieces['position'][len(ct):] = skirt_pos.reshape(-1, 9)
        pieces['normal'][len(ct):] = place_n(np.asarray(m['skirt_n'], np.float64).reshape(-1, 3, 3)).reshape(-1, 9)
        pieces['jacobian'][len(ct):] = jacobians(skirt_uv)
        pieces['skip'][len(ct):] = base + tri_src[ssrc]

    # the items: the core's owner, else the skirt's inside an island rectangle (bake_tile)
    own_c = core.rasterize_ids(cuv, W, H)[0]
    own_s = core.rasterize_ids(skirt_uv, W, H)[0] if ns else np.full((H, W), -1, np.int64)
    rect = core.rect_window(m['rects'], 0, 0, W, H) >= 0
    use_s = (own_c < 0) & (own_s >= 0) & rect
    ys, xs = np.nonzero((own_c >= 0) | use_s)
    stream = use_s[ys, xs].astype(np.uint32)
    piece = np.where(stream == 0, own_c[ys, xs], len(ct) + own_s[ys, xs]).astype(np.int64)
    tri_uv = np.concatenate([cuv, skirt_uv])[piece]
    bary = core.barycentric_many(np.stack([xs + 0.5, ys + 0.5], axis=1).astype(np.float64), tri_uv)
    item_dt = np.dtype([('x', '<u4'), ('y', '<u4'), ('piece', '<u4'), ('stream', '<u4'), ('l1', '<f4'), ('l2', '<f4')])
    items = np.zeros(len(xs), item_dt)
    items['x'], items['y'], items['piece'], items['stream'] = xs, ys, piece, stream
    items['l1'], items['l2'] = bary[:, 1], bary[:, 2]

    tri_dt = np.dtype([('normal', '<f4', (9,)), ('alpha', '<f4'), ('flags', '<u4'), ('padding', '<u4')])
    tri_arr = np.zeros(n, tri_dt)
    tri_arr['normal'] = np.concatenate(normals)
    tri_arr['alpha'] = np.concatenate(alphas)
    tri_arr['flags'] = np.concatenate(flags)
    out = WORK / f"{a['out']}.bin"
    extra = {}
    if colour:
        sys.path.insert(0, str(HERE))
        import lo_optix_colour as lc
        tc = time.time()
        tri_mat, entries, code, ev, mtable = surfaces(R, recs, lc, float(st['grey']))
        uvs, attrs, missing = corner_data(recs, ev)
        images = []
        for name, (i, im, interp, ext) in sorted(ev.images.items(), key=lambda x: x[1][0]):
            w_, h_, px, info = lc.image_texels(im)
            if interp not in ('Linear', 'Closest'):
                info['note'] = f'{interp} sampled as Linear'
            info.update(interpolation=interp, extension=ext, bytes=int(w_ * h_ * 8))
            images.append((w_, h_, EXTENSIONS[ext], 1 if interp == 'Closest' else 0, px, info))
        extra = dict(colour_s=round(time.time() - tc, 2), uv_maps=ev.uvmaps, colour_attributes=ev.attrs,
                     missing_corner_data={k_: {o_: v_ for o_, v_ in v.items()} for k_, v in missing.items()},
                     material_entries=int(len(entries)), program_floats=int(len(code)), materials=mtable,
                     images=[x[5] for x in images], image_bytes=int(sum(x[5]['bytes'] for x in images)),
                     triangles_without_material=int((tri_mat == 0xFFFFFFFF).sum()))
    with open(out, 'wb') as fh:
        if colour:
            fh.write(b'FSSLOIN2')
            fh.write(np.array([n, len(pieces), len(items), W, H, uvs.shape[1], attrs.shape[1], len(entries), len(code),
                               len(images)], '<u4').tobytes())
        else:
            fh.write(b'FSSLOIN1')
            fh.write(np.array([n, len(pieces), len(items), W, H], '<u4').tobytes())
        fh.write(np.concatenate(verts).astype('<f4').tobytes())
        fh.write(tri_arr.tobytes())
        fh.write(pieces.tobytes())
        fh.write(items.tobytes())
        if colour:
            fh.write(tri_mat.astype('<u4').tobytes())
            fh.write(uvs.astype('<f4').tobytes())
            fh.write(attrs.astype('<f4').tobytes())
            fh.write(entries.astype('<u4').tobytes())
            fh.write(code.astype('<f4').tobytes())
            for w_, h_, ext_, interp_, px, _info in images:
                fh.write(np.array([w_, h_, ext_, interp_], '<u4').tobytes())
                fh.write(np.ascontiguousarray(px.astype(np.float16)).view('<u2').tobytes())
    np.savez_compressed(WORK / f"{a['out']}_items.npz", x=xs, y=ys, stream=stream, W=W, H=H)
    info = dict(run=a['run'], key=key, W=W, H=H, triangles=int(n), portal_triangles=int((tri_arr['flags'] & 1).sum()),
                decal_triangles=int(((tri_arr['flags'] & 2) > 0).sum()), decals_left_out=decals_left_out, target_first_triangle=int(base), target_triangles=int(target_count),
                core_pieces=int(len(ct)), skirt_pieces=int(ns), items=int(len(items)),
                core_items=int((stream == 0).sum()), skirt_items=int((stream == 1).sum()),
                textured_alpha_triangles=textured, constant_alpha=constant_alpha,
                mirrored_objects=len(mirrored), mirrored_triangles=int(mirrored_tris), settings=st,
                shift=[float(x) for x in S['shift']], objects=table, scene_s=round(scene_s, 2), total_s=round(time.time() - t0, 2),
                bytes=out.stat().st_size, **extra)
    (WORK / f"{a['out']}.json").write_text(json.dumps(info, indent=1), encoding='utf-8')
    log(f'written {out}: {info}')


if __name__ == '__main__':
    main()
