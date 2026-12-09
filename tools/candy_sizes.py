"""Real length of each candy, worked out from its weight and its shape in the photo.

The photos are all framed to the same size, so they say nothing about real size, and no shop
lists the size of a single candy. But the shape is in the photo and the weight is in
candies.json: take the body between the two twists, spin its outline round the long axis for
a volume, and find the scale at which that volume at the candy's density has its weight.
Twists are then simply as long as the photo shows them. Bars are not computed.

Prints a table; --write puts the lengths, rounded to 5 mm, into candies.json. These are as good
as their inputs: most weights and all densities are estimates.
"""
import argparse
import json
import os

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter1d

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "candies")
FLAT = 0.8      # the bodies are a little flatter than round


def measure(name):
    a = np.asarray(Image.open(os.path.join(ROOT, "cut", name + ".png")))[..., 3] > 128
    ys, xs = np.nonzero(a)
    p = np.stack([xs, ys], 1).astype(float)
    p -= p.mean(0)
    _, _, vt = np.linalg.svd(p[::11], full_matrices=False)
    t = p @ vt[0]
    h, _ = np.histogram(t, bins=np.arange(t.min(), t.max() + 2, 1.0))
    w = gaussian_filter1d(h.astype(float), len(h) * 0.01)
    mid = len(w) // 4 + int(np.argmax(w[len(w) // 4:3 * len(w) // 4]))
    lo = hi = mid
    while lo > 1 and not (w[lo] < 0.75 * w[mid] and w[lo - 1] >= w[lo]):
        lo -= 1
    while hi < len(w) - 2 and not (w[hi] < 0.75 * w[mid] and w[hi + 1] >= w[hi]):
        hi += 1
    return np.ptp(t), hi - lo, w[mid], (np.pi * (w[lo:hi] / 2) ** 2).sum() * FLAT


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    path = os.path.join(ROOT, "candies.json")
    table = json.load(open(path, encoding="utf-8"))
    for c in table:
        if c.get("rect"):
            continue
        total, body, thick, vol = measure(c["name"])
        s = (c["weight_g"] / c["density"] * 1000 / vol) ** (1 / 3)
        print(f'{c["name"]:14s} {c["weight_g"]:3d} g  total {total * s:4.0f} mm  '
              f'body {body * s:3.0f} x {thick * s:3.0f} mm  was {c["length_mm"]}')
        c["length_mm"] = int(5 * round(total * s / 5))
    if a.write:
        with open(path, "w", encoding="utf-8") as f:
            f.write("[\n" + ",\n".join(" " + json.dumps(c, ensure_ascii=False) for c in table) + "\n]\n")


if __name__ == "__main__":
    main()
