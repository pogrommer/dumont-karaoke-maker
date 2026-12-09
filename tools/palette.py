"""Pull a karaoke palette out of the cover art.

Three colours are needed and they have different jobs:
  unsung   - must read clearly against black but stay quieter than the sung text,
             so: the most saturated colour on the sleeve
  sung      - the line the singer is on; brightest, near-white, tinted toward the art
  outline   - a dark relative of the unsung colour, so edges separate from the
              background without drawing attention

Sampling ignores near-black pixels: on a sleeve that is mostly black they would
dominate every cluster and hand back grey.
"""
import colorsys
import os
import sys

import numpy as np
from PIL import Image


def load(path, cap=200_000):
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).reshape(-1, 3).astype(float)
    if len(a) > cap:
        idx = np.random.default_rng(0).choice(len(a), cap, replace=False)
        a = a[idx]
    return a


def kmeans(x, k=8, iters=40, seed=0):
    rng = np.random.default_rng(seed)
    c = x[rng.choice(len(x), k, replace=False)]
    for _ in range(iters):
        d = ((x[:, None, :] - c[None, :, :]) ** 2).sum(axis=2)
        lab = d.argmin(axis=1)
        for i in range(k):
            m = lab == i
            if m.any():
                c[i] = x[m].mean(axis=0)
    d = ((x[:, None, :] - c[None, :, :]) ** 2).sum(axis=2)
    lab = d.argmin(axis=1)
    share = np.bincount(lab, minlength=k) / len(x)
    return c, share


def hsv(rgb):
    return colorsys.rgb_to_hsv(*(v / 255 for v in rgb))


def fmt(rgb):
    r, g, b = (int(round(v)) for v in rgb)
    return f"{r}, {g}, {b}"


def main():
    path = os.path.expanduser(sys.argv[1])
    px = load(path)
    lum = px.max(axis=1)
    lit = px[lum > 40]  # drop the black field
    print(f"{len(px)} sampled pixels, {len(lit)} above the black field "
          f"({100*len(lit)/len(px):.0f}%)")

    centres, share = kmeans(lit, k=8)
    order = np.argsort(-share)
    print(f"\n{'share':>6} {'rgb':>16} {'hue':>5} {'sat':>5} {'val':>5}")
    entries = []
    for i in order:
        c = centres[i]
        h, s, v = hsv(c)
        entries.append((share[i], c, h, s, v))
        print(f"{share[i]*100:>5.1f}% {fmt(c):>16} {h*360:>5.0f} {s:>5.2f} {v:>5.2f}")

    # unsung: most saturated cluster with a real share and enough brightness
    cand = [e for e in entries if e[0] > 0.02 and e[4] > 0.25]
    # Accent over frequency: the commonest colour on a sleeve is usually its
    # background wash, which makes dim, muddy text. Saturation is what reads.
    unsung = max(cand, key=lambda e: e[3])[1]

    # sung: brightest cluster, pushed toward white but keeping its tint
    bright = max(entries, key=lambda e: e[4])[1]
    sung = bright + (np.array([255.0, 255, 255]) - bright) * 0.72

    # outline: the unsung hue taken down dark
    h, s, v = hsv(unsung)
    outline = np.array(colorsys.hsv_to_rgb(h, min(1.0, s * 1.05), max(0.06, v * 0.22))) * 255

    print("\nproposed palette")
    print(f"  unsung  (pre-sung text) : {fmt(unsung)}")
    print(f"  sung    (after the beat): {fmt(sung)}")
    print(f"  outline                 : {fmt(outline)}")
    print("\njson fragment")
    print(f'  "primary_color":   "{fmt(sung)}, 255",')
    print(f'  "secondary_color": "{fmt(unsung)}, 255",')
    print(f'  "outline_color":   "{fmt(outline)}, 255",')
    print(f'  "lead_in_color":   "{fmt(unsung)}"')


if __name__ == "__main__":
    main()
