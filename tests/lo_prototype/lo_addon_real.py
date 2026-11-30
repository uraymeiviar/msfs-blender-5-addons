"""The add-on's LO and GI bakes on the E2 cockpit copy (journal 20261128.light-occlusion-gi-bake.md, Session 10
hand-off, step 3; results in Session 11).

    cpucap.exe 50 blender.exe -b --factory-startup tests/_work/ia/COCKPIT.blend --python tests/lo_prototype/lo_addon_real.py
        -- mode=prepare
    cpucap.exe 50 blender.exe -b --factory-startup tests/_work/lo_gi/addon/cockpit_lo.blend
        --python tests/lo_prototype/lo_addon_real.py -- mode=bake run=<name> [samples=1024] [seed=0] [png=1]
        [targets=a,b,c,d,e] [portal_front=1] [movers=1]
    python tests/lo_prototype/lo_addon_real.py -- mode=compare

prepare: the source file is opened and never saved over; its images are read from the texture folder (read only), the
windshield objects (those the prototype took: shown, rendered, in LOD0, a WNDSHIELD material) get the tag LO_PORTAL,
which the scene marks as Light Portal; the CLICKSPOTS and COLLIDERS collections are hidden; the Bake settings are the
defaults of the LO and GI (LO and GI ticked, Bounce Surfaces Surface Colour, Grey 0.21, Bounces 8, LO Samples 1024,
LO Density 1/4) on the file's device, with the AO, curvature and the channels not ticked. Saved as
tests/_work/lo_gi/addon/cockpit_lo.blend (its bake folder beside it).
bake: the operators' bake (hidden second Blender) of the prototype's five targets (lo_bake.TARGETS) at `samples` with
the seed offset `seed`; each target's LO, stored GI, texel weights (the 3D area of a texel: its triangle's area over
its triangle's UV area in pixels) and world points into <run>/<k>.npz, the index entries' LO records into
<run>/entries.json, and with png=1 the LO (linear, 16-bit) and the GI tint (stored, sRGB 8-bit) as PNGs. Measurements
of where the add-on and the prototype differ: portal_front=1 bakes with the prototype's portal (FSS_LO_BAKE_PORTAL_FRONT:
emission on the front only, black behind, instead of P15's both sides); movers=1 adds to the occluders the movers the
AO's scene rule leaves out because their motion is not sampled (auto-bake decision 59).
compare: the area-weighted mean LO of each target and of each run against the prototype's D + lum(Breal)
(tests/_work/lo_gi/review512/<k>_D.npy, <k>_Breal.npy, texels >= 0, which Smart UV packs at one density); the noise
of each sample count as the RMS of the two seeds' difference (as the prototype's analyze.py); into compare.json.
"""

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO_ROOT / 'tests'))
import numpy as np  # noqa: E402

try:  # compare runs without Blender too
    import bpy
    import lo_common as lc
except ImportError:
    bpy = lc = None

WORK = REPO_ROOT / 'tests' / '_work' / 'lo_gi'
OUT = WORK / 'addon'
COPY = OUT / 'cockpit_lo.blend'
PROTO = WORK / 'review512'
TEXTURES = r'G:\e-jets-e2\assets\visual\texture'
TARGETS = {'a': 'COCKPIT_SHELL_FLOOR_FWD', 'b': 'MAINPANEL_GLARESHIELD_SHELL_TOP', 'c': 'MAINPANEL_SHELL',
           'd': '@MERGE_SIDE_CONSOLE_PILOT', 'e': 'SIDE_WALL_R'}  # lo_bake.TARGETS
HIDE = ('CLICKSPOTS', 'COLLIDERS')
PORTAL_TAG = 'LO_PORTAL'
REC709 = np.array([0.2126, 0.7152, 0.0722])


def args():
    a = dict(mode='bake', run='default', samples='1024', seed='0', png='0', targets='a,b,c,d,e', portal_front='0',
             movers='0')
    for x in sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []:
        k, v = x.split('=', 1)
        a[k] = v
    return a


def relink():
    done, missing = 0, []
    for im in bpy.data.images:
        if im.source != 'FILE' or im.packed_file or not im.filepath:
            continue
        if os.path.exists(bpy.path.abspath(im.filepath)):
            continue
        alt = os.path.join(TEXTURES, os.path.basename(im.filepath.replace('\\', '/')))
        if os.path.exists(alt):
            im.filepath = alt
            im.reload()
            done += 1
        else:
            missing.append(im.name)
    return done, missing


def prepare(t):
    scene = bpy.context.scene
    src = bpy.data.filepath
    assert Path(src).resolve() != COPY.resolve()
    done, missing = relink()
    lc.log(f'textures: {done} read from {TEXTURES}, missing {missing}')
    portals = []
    for o in scene.objects:
        if o.type == 'MESH' and o.visible_get() and not o.hide_render and lc.in_lod0(o)                 and any(lc.material_class(s.material) == 'WNDSHIELD' for s in o.material_slots):
            tags = t.tags.get_tags(o)
            if PORTAL_TAG not in tags:
                t.tags.set_tags(o, tags + [PORTAL_TAG])
            portals.append(o.name)
    t.tags.set_mark_tags(scene, t.tags.LIGHT_PORTAL_PROP, [PORTAL_TAG])
    hidden = {}
    for name in HIDE:
        c = bpy.data.collections[name]
        c.hide_render = c.hide_viewport = True
        hidden[name] = len(c.all_objects)
    s = scene.fss_ao_bake
    s.bake_ao = s.curvature = False
    for g in t.core.CHANNEL_GROUPS:
        setattr(s, f'bake_{g}', False)
    s.bake_lo = s.bake_gi = True
    for p in ('lo_bounce', 'lo_grey', 'lo_bounces', 'lo_samples', 'lo_density'):
        s.property_unset(p)
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(COPY))
    info = dict(source=src, textures_relinked=done, textures_missing=missing, portals=sorted(portals), hidden=hidden,
                device=s.device, baker=s.baker, lo=t.store.lo_settings(scene))
    (OUT / 'prepare.json').write_text(json.dumps(info, indent=1), encoding='utf-8')
    lc.log(f'prepared: {info}')


def weights(t, name, m, own):
    """The 3D area of each texel (its triangle's area over its UV area in pixels)."""
    muv = np.asarray(m['muv'], np.float64)
    obj = bpy.data.objects[name]
    ev = t.core.evaluated_triangles(obj, bpy.context.evaluated_depsgraph_get())
    pos, _ = t.core.to_world(ev)
    tri = ev['tris'][np.asarray(m['tri_src'], np.int64)]
    p = pos[tri]
    a3 = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    e1, e2 = muv[:, 1] - muv[:, 0], muv[:, 2] - muv[:, 0]
    a2 = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
    per = np.where(a2 > 1e-12, a3 / np.maximum(a2, 1e-12), 0.0)
    w = np.zeros(own.shape)
    sel = own >= 0
    w[sel] = per[own[sel]]
    return w


def bake(t, a):
    scene = bpy.context.scene
    s = scene.fss_ao_bake
    s.lo_samples = int(a['samples'])
    run = OUT / a['run']
    run.mkdir(parents=True, exist_ok=True)
    if a['movers'] == '1':
        rule = t.store.lo_scene_names

        def with_movers(scene_, meshes, occluders):
            return rule(scene_, meshes, [o for o in meshes if t.store.is_occluder(o, scene_)])
        t.store.lo_scene_names = with_movers
    t.tb.refresh()
    keys = a['targets'].split(',')
    names = [TARGETS[k] for k in keys]
    env = {'FSS_AO_BAKE_SEED_OFFSET': a['seed']}
    if a['portal_front'] == '1':
        env['FSS_LO_BAKE_PORTAL_FRONT'] = 1
    t0 = time.time()
    st = t.bake(names, env=env)
    wall = time.time() - t0
    folder = t.store.bake_folder()
    idx = t.store.read_index(folder, use_cache=False)['masters']
    entries = {}
    for k in keys:
        name = TARGETS[k]
        stem = t.store._state['by_object'][name]
        m = t.core.load_master(folder, stem, 'lo')
        own = t.core.rasterize_ids(np.asarray(m['muv'], np.float64), m['W'], m['H'])[0]
        lo = m['image'] / 65535.0
        gi = np.stack([t.core.read_image(p) / 65535.0 for p in t.core.lo_paths(folder, stem, 'gi')], -1)
        w = weights(t, name, m, own)
        np.savez_compressed(run / f'{k}.npz', lo=lo.astype(np.float32), gi=gi.astype(np.float32), inside=own >= 0,
                            w=w.astype(np.float32))
        e = idx[stem]['lo']
        entries[k] = dict(object=name, stem=stem, W=e['W'], H=e['H'], density=e['density'], times=e['times'],
                          peak_working_set_gb=e.get('peak_working_set_gb'), tris=e['tris'], islands=e['islands'],
                          layers={g: {x: v for x, v in L.items() if x != 'settings'} for g, L in e['layers'].items()},
                          mean_lo=float((lo * w).sum() / w.sum()))
        if a['png'] == '1':
            ins = own >= 0
            t.core.write_png_int(str(run / f'{k}_lo.png'), np.round(np.clip(lo[::-1], 0, 1) * 65535).astype(np.int64)
                                 * ins[::-1], 16)
            tint = gi / np.maximum(gi.max(-1, keepdims=True), 1e-30)
            q = np.round(np.clip(tint, 0, 1) ** (1 / 2.2) * 255).astype(np.int64) * ins[..., None]
            t.core.write_png_int(str(run / f'{k}_gi_tint.png'), q[::-1], 8)
    res = dict(samples=int(a['samples']), seed=int(a['seed']), wall_s=round(wall, 1), status=st.get('state'),
               portal_front=a['portal_front'] == '1', movers=a['movers'] == '1',
               occluders=len(t.store._state['lo_scene']['occluders']), entries=entries)
    (run / 'entries.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    lc.log(f'run {a["run"]}: {wall:.1f} s; ' + '; '.join(f'{k} {v["W"]}x{v["H"]} mean LO {v["mean_lo"]:.4g} '
                                                          f'{v["times"]}' for k, v in entries.items()))


def compare():
    out = dict(prototype={}, runs={}, noise={})
    for k in TARGETS:
        D = np.load(PROTO / f'{k}_D.npy')
        B = np.load(PROTO / f'{k}_Breal.npy')
        mm = D[..., 0] >= 0
        lo = D[..., 0] + B @ REC709
        out['prototype'][k] = dict(texels=int(mm.sum()), mean_lo=float(lo[mm].mean()))
    runs = sorted(p.name for p in OUT.iterdir() if (p / 'entries.json').is_file())
    data = {}
    for r in runs:
        data[r] = {k: np.load(OUT / r / f'{k}.npz') for k in TARGETS if (OUT / r / f'{k}.npz').is_file()}
        out['runs'][r] = {}
        for k in data[r]:
            z = data[r][k]
            w, ins = z['w'].astype(np.float64), z['inside']
            mean = float((z['lo'] * w)[ins].sum() / w[ins].sum())
            p = out['prototype'][k]['mean_lo']
            out['runs'][r][k] = dict(texels=int(ins.sum()), mean_lo=mean, texel_mean_lo=float(z['lo'][ins].mean()),
                                     vs_prototype=(mean - p) / p if p > 0 else None)
    for r in runs:
        if r.endswith('_s2') and r[:-3] in data:
            base = r[:-3]
            out['noise'][base] = {}
            for k in sorted(set(data[base]) & set(data[r])):
                z1, z2 = data[base][k], data[r][k]
                ins = z1['inside'] & z2['inside']
                d = (z1['lo'] - z2['lo'])[ins].astype(np.float64)
                rms = float(np.sqrt((d ** 2).mean()))
                mean = float(z1['lo'][ins].mean())
                out['noise'][base][k] = dict(rms=rms, rel=rms / mean if mean > 0 else None,
                                             mean_abs_mean=abs(float(d.mean())))
    (OUT / 'compare.json').write_text(json.dumps(out, indent=1), encoding='utf-8')
    print(json.dumps(out, indent=1))


def main():
    a = args()
    if a['mode'] == 'compare':
        compare()
        return
    import test_lo_gi_bake as t  # the deployed add-ons purged, this repository's enabled
    if a['mode'] == 'prepare':
        prepare(t)
    else:
        assert Path(bpy.data.filepath).resolve() == COPY.resolve(), bpy.data.filepath
        bake(t, a)


main()
