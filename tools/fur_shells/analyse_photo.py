"""Measure a top-down fur photo for the fur shell generator: strand orientation and how it varies, clump size, strand
width and brightness range, all in pixels of the photo (the photo has no scale; the generator uses the ratios).

python tools/fur_shells/analyse_photo.py <photo> [<out.json>]
"""
import json
import sys

import cv2
import numpy as np


def autocorr_length(img, axis_angle=None):
    """Distance in px where the autocorrelation of `img` falls to 1/e (along `axis_angle` radians, else averaged)."""
    a = img - img.mean()
    f = np.fft.fft2(a)
    ac = np.real(np.fft.ifft2(f * np.conj(f)))
    ac = np.fft.fftshift(ac / ac.flat[0])
    cy, cx = np.array(ac.shape) // 2
    angles = [axis_angle] if axis_angle is not None else np.linspace(0, np.pi, 16, endpoint=False)
    lengths = []
    for t in angles:
        for r in np.arange(0.5, min(cy, cx) - 1, 0.5):
            y, x = cy + r * np.sin(t), cx + r * np.cos(t)
            if ac[int(round(y)), int(round(x))] < 1 / np.e:
                lengths.append(r)
                break
    return float(np.mean(lengths)) if lengths else float('nan')


def main():
    path = sys.argv[1]
    gray = cv2.imread(path, cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255
    h, w = gray.shape
    # strand-scale detail: high-pass; clump scale: low-pass
    low = cv2.GaussianBlur(gray, (0, 0), 12)
    high = gray - low
    # structure tensor orientation (strand direction is perpendicular to the gradient)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    out = {'size_px': [w, h]}
    for name, sigma in (('local', 4), ('clump', 16)):
        jxx = cv2.GaussianBlur(gx * gx, (0, 0), sigma)
        jyy = cv2.GaussianBlur(gy * gy, (0, 0), sigma)
        jxy = cv2.GaussianBlur(gx * gy, (0, 0), sigma)
        coherence = np.sqrt((jxx - jyy) ** 2 + 4 * jxy ** 2) / (jxx + jyy + 1e-9)
        # doubled-angle orientation of the strands
        theta = 0.5 * np.arctan2(2 * jxy, jxx - jyy) + np.pi / 2
        c2, s2 = np.cos(2 * theta), np.sin(2 * theta)
        mean_res = float(np.hypot(c2.mean(), s2.mean()))
        out[f'coherence_{name}'] = float(np.median(coherence))
        out[f'orientation_order_{name}'] = mean_res  # 1: all strands parallel over the photo, 0: no main direction
        out[f'orientation_mean_deg_{name}'] = float(np.degrees(0.5 * np.arctan2(s2.mean(), c2.mean())))
        if name == 'clump':
            # how far the direction stays similar: autocorrelation length of the doubled-angle field
            out['direction_coherence_length_px'] = (autocorr_length(c2) + autocorr_length(s2)) / 2
            mean_t = 0.5 * np.arctan2(s2.mean(), c2.mean())
    # strand width: autocorrelation of the high-pass across the main direction; strand visible length: along it
    out['strand_width_px'] = autocorr_length(high, mean_t + np.pi / 2)
    out['strand_length_px'] = autocorr_length(high, mean_t)
    out['clump_size_px'] = autocorr_length(low)
    p = np.percentile(gray, [5, 50, 95])
    out['brightness_p5_p50_p95'] = [float(x) for x in p]
    out['clump_brightness_std'] = float(low.std())
    out['strand_brightness_std'] = float(high.std())
    print(json.dumps(out, indent=1))
    if len(sys.argv) > 2:
        open(sys.argv[2], 'w').write(json.dumps(out, indent=1))


main()
