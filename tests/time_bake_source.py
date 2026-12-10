"""Hand-off 3c of the bake panel journal (20261209.bake-panel-redesign.md), finish line 3: the time of a To Master
from a 4096 px texture file into the largest master of the AO suite's scene (test_ao_bake.build_scene).

Every object of the scene first gets its AO To Master from a small texture (its master's layout), then the object of
the largest master (W x H) gets three To Masters of its AO from a 16-bit RGBA texture of 4096 x 4096 texels through
Texture File, each through the panel's Enqueue and the queue in a hidden second Blender, into its kept layout. Printed:
the item's time as the runner records it (status.json total_s) and its log line (the values' and the composition's
seconds). Run once with this repository and once with a copy of 0.192.0 (its tests folder holding this file) to
compare the Python texel work with the C++. No target.

    C:\\Users\\uray\\.claude\\tools\\cpucap\\cpucap.exe 50 G:\\e-jets-e2\\tools\\blender\\blender.exe -b
        --factory-startup --python tests\\time_bake_source.py
"""
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_ao_bake as tb  # noqa: E402  (the deployed add-ons purged, this repository's enabled)
from test_ao_bake import bpy, np, store  # noqa: E402
import test_bake_paths as tp  # noqa: E402  (run_tab)

N = 4096
RUNS = 3


def main():
    t0 = time.time()
    tp.queue.reset()
    tb.build_scene()
    small = tb.WORK / 'small.png'
    big = tb.WORK / 'big4096.png'
    x = (np.arange(64) + 0.5) / 64
    U, V = np.meshgrid(x, x)
    tb.write_png(small, np.round(np.stack([U, V, U * V, 1 - U], -1) * 65535).astype(np.int64))
    x = (np.arange(N) + 0.5) / N
    U, V = np.meshgrid(x, x)
    ramp = np.stack([U, V, 0.5 + 0.5 * np.sin(40 * U) * np.cos(40 * V), 1 - 0.5 * U], -1)
    tb.write_png(big, np.round(ramp * 65535).astype(np.int64))
    del U, V, ramp
    state = tb.refresh()
    names = sorted(it['name'] for it in state['items'].values()
                   if bpy.data.objects.get(it['name']) is not None and bpy.data.objects[it['name']].type == 'MESH')
    for n in names:
        o = bpy.data.objects[n].fss_ao_bake
        o.v_ao_source, o.v_ao_comp, o.tex_file_ao = 'TEXTURE_FILE', 'R', str(small)
    tp.run_tab(names, 'AO')
    masters = store.read_index(str(tb.FOLDER), use_cache=False).get('masters') or {}
    sizes = sorted(((int(e.get('W') or 0) * int(e.get('H') or 0), e.get('W'), e.get('H'), e.get('object'))
                    for e in masters.values() if e.get('object') in names), reverse=True)
    _area, W, H, name = sizes[0]
    print(f'largest master: {name} {W} x {H} px (of {len(sizes)} masters)')
    bpy.data.objects[name].fss_ao_bake.tex_file_ao = str(big)
    rows = []
    for r in range(RUNS):
        t = time.time()
        tp.run_tab([name], 'AO')
        wall = time.time() - t
        res = [x for x in (store.read_status(str(tb.FOLDER)) or {}).get('results') or [] if x.get('name') == name]
        log = (tb.FOLDER / 'bake.log').read_text(encoding='utf-8').splitlines()
        line = [ln for ln in log if f'{name}: To Master in' in ln][-1]
        m = re.search(r'To Master in ([\d.]+) s \(values ([\d.]+) s, composed ([\d.]+) s\)', line)
        rows.append(dict(run=r + 1, total_s=res[-1].get('total_s') if res else None, item_s=float(m.group(1)),
                         values_s=float(m.group(2)), composed_s=float(m.group(3)), job_wall_s=round(wall, 2)))
        print(f'  run {r + 1}: {rows[-1]}')
    print('TIMES: ' + json.dumps(dict(object=name, W=W, H=H, texture=f'{N} x {N} RGBA 16 bits', runs=rows)))
    print(f'TIMING DONE ({time.time() - t0:.1f} s)')


if __name__ == '__main__':
    main()
