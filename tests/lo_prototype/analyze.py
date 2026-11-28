"""LO/GI prototype, steps 6 to 8 (journal 20261128.light-occlusion-gi-bake.md): the derived layers, the contact
sheets and the measurements, from the .npy bakes of lo_bake.py. Plain Python with numpy (no Blender):

    python tests/lo_prototype/analyze.py <bake folder> [targets=a,b,c,d,e]

Layers (lum = 0.2126 R + 0.7152 G + 0.0722 B, linear):
    LO grey = D + B grey; LO real = D + lum(B real); E = D + B real (colour); tint = E / lum(E);
    bounce share = lum(B real) / (D + lum(B real)).
Contact sheet per target (sheet_<t>.png, 8-bit), left to right:
    AO | LO grey | LO real | LO grey x AO | tint (saturation x 10) | bounce share.
The first four are linear values shown with the sRGB transfer; the tint is 0.5 x (1 + 10 x (tint - 1)), so a neutral
tint is mid grey; the share is shown as its value (0 black, 1 white). Unbaked texels are dark blue; in the tint and
share, unlit texels (no light at all: their tint is defined as neutral) too.
Also writes the 16-bit linear PNGs of the derived layers, noise_<t>_D.png and noise_<t>_Breal.png (|seed 1 - seed 2| x
10, 16-bit) and analysis.json.
"""

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lo_common as lc  # noqa: E402

UNBAKED = np.array([0.0, 0.0, 0.25])
LIT = 1e-9  # below: no light reached the texel in any sample (E = 0), its tint is defined as neutral


def load(folder, k, name):
    p = os.path.join(folder, f'{k}_{name}.npy')
    return np.load(p).astype(np.float64) if os.path.exists(p) else None


def srgb(x):
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def tile(v, mask, rgb=False):
    t = np.empty(mask.shape + (3,))
    t[:] = UNBAKED
    t[mask] = v[mask] if rgb else np.repeat(v[mask][:, None], 3, axis=1)
    return t


def pct(v):
    return dict(mean=float(v.mean()), p5=float(np.percentile(v, 5)), p95=float(np.percentile(v, 95)))


def saturation(t):
    mx = t.max(axis=-1)
    mn = t.min(axis=-1)
    return np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-12), 0.0)


def derive(D, Bg, Br):
    lo_g = D + Bg
    lb = lc.lum(Br)
    lo_r = D + lb
    E = D[..., None] + Br
    lE = lc.lum(E)
    lit = lE > LIT
    tint = np.where(lit[..., None], E / np.where(lit, lE, 1.0)[..., None], 1.0)  # unlit: neutral, 0 / 0 otherwise
    share = np.where(lit, lb / np.where(lit, D + lb, 1.0), 0.0)
    return lo_g, lo_r, tint, share, lE


def main():
    folder = sys.argv[1]
    keys = 'a,b,c,d,e'
    for a in sys.argv[2:]:
        if a.startswith('targets='):
            keys = a.split('=', 1)[1]
    keys = [k for k in keys.split(',') if k]
    res = dict(targets={})
    means = {}
    for k in keys:
        D3, Bg3, Br, AO3 = (load(folder, k, n) for n in ('D', 'Bgrey', 'Breal', 'AO'))
        mask = (D3[..., 0] >= 0) & (Bg3[..., 0] >= 0) & (Br[..., 0] >= 0) & (AO3[..., 0] >= 0)
        D, Bg, AO = D3[..., 0], Bg3[..., 0], AO3[..., 0]
        lo_g, lo_r, tint, share, lE = derive(D, Bg, Br)
        m = mask & (lE > LIT)
        r = dict(texels=int(mask.sum()), texels_unlit=int((mask & ~(lE > LIT)).sum()))
        r['AO'], r['LO_grey'], r['LO_real'] = pct(AO[mask]), pct(lo_g[mask]), pct(lo_r[mask])
        r['LO_grey_x_AO'] = pct((lo_g * AO)[mask])
        r['D'], r['B_grey'], r['B_real_lum'] = pct(D[mask]), pct(Bg[mask]), pct(lc.lum(Br)[mask])
        diff = (lo_r - lo_g)[mask]
        r['P2'] = dict(mean=float(diff.mean()), mean_abs=float(np.abs(diff).mean()), max_abs=float(np.abs(diff).max()),
                       rel_mean=float(diff.mean() / lo_g[mask].mean()))
        sat = saturation(tint)
        r['tint'] = dict(lum_max_err=float(np.abs(lc.lum(tint)[mask] - 1.0).max()), sat_max=float(sat[m].max()),
                         sat_p99=float(np.percentile(sat[m], 99)), sat_mean=float(sat[m].mean()),
                         corr_sat_share=float(np.corrcoef(sat[m], share[m])[0, 1]),
                         mean_rgb=[float(x) for x in tint[m].mean(axis=0)])
        r['share'] = pct(share[m])
        # noise: the second seed
        D2, Br2 = load(folder, k, 'D_s2'), load(folder, k, 'Breal_s2')
        if D2 is not None and Br2 is not None:
            mm = m & (D2[..., 0] >= 0) & (Br2[..., 0] >= 0)
            _g2, lo_r2, tint2, _s2, lE2 = derive(D2[..., 0], Bg, Br2)
            mm &= lE2 > LIT
            d_lo = (lo_r - lo_r2)[mm]
            d_t = (tint - tint2)[mm]
            dark = lo_r[mm] <= np.percentile(lo_r[mm], 10)
            r['noise'] = dict(rms_LO_real=float(np.sqrt((d_lo ** 2).mean())),
                              rms_LO_real_rel=float(np.sqrt((d_lo ** 2).mean()) / lo_r[mm].mean()),
                              rms_D=float(np.sqrt(((D - D2[..., 0])[mm] ** 2).mean())),
                              rms_B_real_lum=float(np.sqrt(((lc.lum(Br) - lc.lum(Br2))[mm] ** 2).mean())),
                              rms_tint=float(np.sqrt((d_t ** 2).sum(axis=1).mean())),
                              rms_tint_darkest10=float(np.sqrt((d_t[dark] ** 2).sum(axis=1).mean())),
                              rms_tint_rest=float(np.sqrt((d_t[~dark] ** 2).sum(axis=1).mean())),
                              sat_darkest10_mean=float(sat[mm][dark].mean()),
                              sat_rest_mean=float(sat[mm][~dark].mean()))
            lc.write_png(os.path.join(folder, f'noise_{k}_D.png'), np.abs(D - D2[..., 0]) * 10 * mask)
            lc.write_png(os.path.join(folder, f'noise_{k}_Breal.png'), np.abs(Br - Br2) * 10 * mask[..., None])
        # bounces (target a)
        bn = {}
        for name, b in (('Bgrey', 4), ('Bgrey8', 8), ('Bgrey16', 16)):
            x = load(folder, k, name)
            if x is not None:
                bn[f'LO_grey_{b}'] = float((D + x[..., 0])[mask].mean())
        for name, b in (('Breal4', 4), ('Breal', 8), ('Breal16', 16)):
            x = load(folder, k, name)
            if x is not None:
                bn[f'LO_real_{b}'] = float((D + lc.lum(x))[mask].mean())
                bn[f'B_real_lum_{b}'] = float(lc.lum(x)[mask].mean())
        if len(bn) > 2:
            for kind in ('grey', 'real'):
                ref = bn.get(f'LO_{kind}_16')
                if ref:
                    for b in (4, 8):
                        if f'LO_{kind}_{b}' in bn:
                            bn[f'LO_{kind}_{b}_vs_16'] = bn[f'LO_{kind}_{b}'] / ref - 1.0
            r['bounces'] = bn
        # the white-world variant
        W = load(folder, k, 'white')
        if W is not None:
            mw = mask & (W[..., 0] >= 0)
            dw = (W[..., 0] - lo_g)[mw]
            r['white'] = dict(mean=float(W[..., 0][mw].mean()), mean_diff=float(dw.mean()),
                              p95_diff=float(np.percentile(dw, 95)), max_diff=float(dw.max()))
            lc.write_png(os.path.join(folder, f'{k}_white_minus_LO_grey.png'), np.clip(W[..., 0] - lo_g, 0, 1) * mw)
        res['targets'][k] = r
        means[k] = dict(AO=r['AO']['mean'], LO_grey=r['LO_grey']['mean'], LO_real=r['LO_real']['mean'],
                        LO_grey_x_AO=r['LO_grey_x_AO']['mean'])
        # images
        for name, v in (('LO_grey', lo_g), ('LO_real', lo_r), ('share', share)):
            lc.write_png(os.path.join(folder, f'{k}_{name}.png'), np.where(mask, v, 0))
        lc.write_png(os.path.join(folder, f'{k}_tint.png'), np.where(m[..., None], np.clip(tint * 0.5, 0, 1), 0))
        tvis = np.clip(0.5 * (1 + 10 * (tint - 1)), 0, 1)
        tiles = [tile(srgb(AO), mask), tile(srgb(lo_g), mask), tile(srgb(lo_r), mask), tile(srgb(lo_g * AO), mask),
                 tile(tvis, m, rgb=True), tile(share, m)]
        h = mask.shape[0]
        gap = np.ones((h, 4, 3))
        sheet = np.concatenate(sum(([t, gap] for t in tiles), [])[:-1], axis=1)
        lc.write_png(os.path.join(folder, f'sheet_{k}.png'), sheet, bits=8)
        print(k, json.dumps({x: r[x] for x in ('AO', 'LO_grey', 'LO_real', 'P2')}))
        print('  tint', r['tint'])
        if 'noise' in r:
            print('  noise', r['noise'])
        if 'bounces' in r:
            print('  bounces', r['bounces'])
        if 'white' in r:
            print('  white', r['white'])
    if 'a' in means and 'b' in means:
        res['ratio_a_b'] = {x: means['a'][x] / means['b'][x] for x in means['a']}
        print('ratio a/b', res['ratio_a_b'])
    res['means'] = means
    with open(os.path.join(folder, 'analysis.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, indent=1)


if __name__ == '__main__':
    main()
