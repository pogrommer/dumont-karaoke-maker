"""Cut white lettering off a sleeve into an alpha mask (white = ink), for reuse on a card.

Ink is what is both bright and colourless: min(R,G,B) high, max-min small. The wall and
skin behind the letters are bright too but coloured, so the chroma term drops them.
Specks are removed by keeping only connected blobs above --min-area, and the mask is
cropped to its ink. Usage:
  cut_lettering.py <cover> <x0,y0,x1,y1> <out.png> [--lo 150 --hi 215 --chroma 70]
"""
import argparse

import numpy as np
from PIL import Image
from scipy import ndimage

ap = argparse.ArgumentParser()
ap.add_argument("cover"); ap.add_argument("box"); ap.add_argument("out")
ap.add_argument("--lo", type=float, default=150)
ap.add_argument("--hi", type=float, default=215)
ap.add_argument("--chroma", type=float, default=70)
ap.add_argument("--min-area", type=int, default=12)
a = ap.parse_args()

x0, y0, x1, y1 = (int(v) for v in a.box.split(","))
rgb = np.asarray(Image.open(a.cover).convert("RGB").crop((x0, y0, x1, y1))).astype(np.float32)
mn, mx = rgb.min(2), rgb.max(2)
bright = np.clip((mn - a.lo) / (a.hi - a.lo), 0, 1)
grey = np.clip(1 - (mx - mn - a.chroma / 2) / (a.chroma / 2), 0, 1)
alpha = bright * grey

lab, n = ndimage.label(alpha > 0.35)
sizes = ndimage.sum(np.ones_like(alpha), lab, range(1, n + 1))
keep = np.isin(lab, 1 + np.flatnonzero(sizes >= a.min_area))
keep = ndimage.binary_dilation(keep, iterations=1)
alpha = alpha * keep

ys, xs = np.nonzero(alpha > 0.1)
alpha = alpha[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
Image.fromarray((alpha * 255).astype(np.uint8), "L").save(a.out)
print(f"{a.out}: {alpha.shape[1]}x{alpha.shape[0]}, blobs kept {int(np.sum(sizes >= a.min_area))} of {n}")
