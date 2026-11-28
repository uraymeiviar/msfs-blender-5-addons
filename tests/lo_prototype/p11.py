"""LO/GI prototype, P11 (journal 20261128.light-occlusion-gi-bake.md, Session 4 hand-off, steps 4 and 5): the
enclosure and fill variants against the baseline, from the .npy bakes of lo_bake.py. Plain Python with numpy:

    python tests/lo_prototype/p11.py <out folder> baseline=<folder> tight=<folder> loose=<folder> fill0.01=<folder> ...

The variants in the order given; the first is the baseline. Each folder holds D, D_s2, Bgrey, Breal and Breal_s2 of the
five targets (the baseline also AO). Per target and variant, over the texels baked in the baseline (all its passes,
as analyze.py) and in the variant:
- the means of D, B grey, LO grey (with its 5th and 95th percentile) and LO real;
- the mean bounce share and the mean tint saturation, over the lit texels (as analyze.py);
- the noise of LO real (analyze.py): the RMS of LO real seed 1 minus seed 2 over the texels lit in both, also relative
  to its mean; the RMS of D seed 1 minus seed 2 likewise.
Also the ratio (a)/(b) in LO grey, and finish line 1 for the box variants: |mean D - the baseline's mean D| against
3 x the baseline's RMS of D seed 1 minus seed 2 (Session 2's noise of two seeds); for information, also against
3 x the baseline's difference of the two seeds' mean D.
Images p11_<t>.png (8-bit), one tile per variant, left to right in the order given; row 1: LO grey with the sRGB
transfer (as the contact sheets of analyze.py); row 2: LO grey x 100, clipped to 1, then the sRGB transfer. Unbaked
texels are dark blue. Writes p11.json.
"""

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze as an  # noqa: E402
import lo_common as lc  # noqa: E402

KEYS = ('a', 'b', 'c', 'd', 'e')
PASSES = ('D', 'D_s2', 'Bgrey', 'Breal', 'Breal_s2')
EXPOSURE = 100.0


def load_all(folder, k, names):
    out = {}
    for n in names:
        x = an.load(folder, k, n)
        if x is None:
            raise FileNotFoundError(os.path.join(folder, f'{k}_{n}.npy'))
        out[n] = x
    return out


def measure(p, mask):
    D, D2, Bg = p['D'][..., 0], p['D_s2'][..., 0], p['Bgrey'][..., 0]
    Br, Br2 = p['Breal'], p['Breal_s2']
    lo_g, lo_r, tint, share, lE = an.derive(D, Bg, Br)
    m = mask & (lE > an.LIT)
    _g2, lo_r2, _t2, _s2, lE2 = an.derive(D2, Bg, Br2)
    mm = m & (lE2 > an.LIT)
    d_lo = (lo_r - lo_r2)[mm]
    sat = an.saturation(tint)
    r = dict(texels=int(mask.sum()), texels_lit=int(m.sum()),
             D=float(D[mask].mean()), D_s2=float(D2[mask].mean()), B_grey=float(Bg[mask].mean()),
             LO_grey=an.pct(lo_g[mask]), LO_real=float(lo_r[mask].mean()),
             share_mean=float(share[m].mean()), sat_mean=float(sat[m].mean()),
             noise_LO_real=float(np.sqrt((d_lo ** 2).mean())),
             noise_LO_real_rel=float(np.sqrt((d_lo ** 2).mean()) / lo_r[mm].mean()),
             noise_D=float(np.sqrt(((D - D2)[mm] ** 2).mean())))
    return r, lo_g


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    variants = []
    for a in sys.argv[2:]:
        name, folder = a.split('=', 1)
        variants.append((name, folder))
    base_name, base_folder = variants[0]
    res = dict(variants=[n for n, _f in variants], folders=dict(variants), targets={})
    for k in KEYS:
        b = load_all(base_folder, k, PASSES + ('AO',))
        base_mask = np.ones(b['D'].shape[:2], dtype=bool)
        for x in b.values():
            base_mask &= x[..., 0] >= 0
        rk, tiles = {}, []
        for name, folder in variants:
            p = b if name == base_name else load_all(folder, k, PASSES)
            mask = base_mask.copy()
            for n in PASSES:
                mask &= p[n][..., 0] >= 0
            r, lo_g = measure(p, mask)
            rk[name] = r
            tiles.append((lo_g, mask))
        base = rk[base_name]
        for name, _f in variants:
            r = rk[name]
            r['D_diff'] = r['D'] - base['D']
            r['D_limit_3_noise'] = 3 * base['noise_D']
            r['D_within'] = abs(r['D_diff']) <= r['D_limit_3_noise']
            r['D_limit_3_seed_mean_diff'] = 3 * abs(base['D'] - base['D_s2'])
            r['D_within_seed_mean_diff'] = abs(r['D_diff']) <= r['D_limit_3_seed_mean_diff']
            r['LO_grey_vs_baseline'] = r['LO_grey']['mean'] / base['LO_grey']['mean']
        res['targets'][k] = rk
        rows = []
        for f in (1.0, EXPOSURE):
            row = [an.tile(an.srgb(lo_g * f), mask) for lo_g, mask in tiles]
            h = row[0].shape[0]
            gap = np.ones((h, 4, 3))
            rows.append(np.concatenate(sum(([t, gap] for t in row), [])[:-1], axis=1))
        sheet = np.concatenate([rows[1], np.ones((4, rows[0].shape[1], 3)), rows[0]], axis=0)  # row 0 = bottom
        lc.write_png(os.path.join(out, f'p11_{k}.png'), sheet, bits=8)
    res['ratio_a_b_LO_grey'] = {n: res['targets']['a'][n]['LO_grey']['mean'] / res['targets']['b'][n]['LO_grey']['mean']
                                for n, _f in variants}
    with open(os.path.join(out, 'p11.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, indent=1)
    print('ratio a/b LO grey', json.dumps(res['ratio_a_b_LO_grey']))
    for k in KEYS:
        print(f'--- {k}')
        print(f"{'variant':10} {'texels':>7} {'D':>10} {'B grey':>10} {'LO grey':>10} {'p5':>10} {'p95':>10} "
              f"{'LO real':>10} {'share':>6} {'sat':>6} {'noise':>9} {'rel':>6} {'D diff':>10} {'3 noise D':>10} ok")
        for name, _f in variants:
            r = res['targets'][k][name]
            print(f"{name:10} {r['texels']:7d} {r['D']:10.4g} {r['B_grey']:10.4g} {r['LO_grey']['mean']:10.4g} "
                  f"{r['LO_grey']['p5']:10.4g} {r['LO_grey']['p95']:10.4g} {r['LO_real']:10.4g} "
                  f"{r['share_mean']:6.3f} {r['sat_mean']:6.3f} {r['noise_LO_real']:9.3g} "
                  f"{r['noise_LO_real_rel']:6.3f} {r['D_diff']:10.3g} {r['D_limit_3_noise']:10.3g} {r['D_within']}")


if __name__ == '__main__':
    main()
