"""Cut the candy photos out of their studio background, for candy_bounce.py.

The photos sit on a flat near-white sweep, and several wrappers are white or silver too, so a
plain colour key eats into them. The background is taken as only what is connected to the
border of the picture, then the holes are filled: a white wrapper inside the outline survives.

Edge pixels still carry the white of the sweep and glow on black, so colour near the edge is
replaced by the colour of the nearest pixel well inside the outline.

Bars (`rect` in candies.json) are turned square to the frame and cropped to their own
rectangle, so they meet the frame flat, the way a DVD logo does.
"""
import argparse
import json
import os

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "candies")


def silhouette(rgb, thr):
    border = np.concatenate([rgb[:8].reshape(-1, 3), rgb[-8:].reshape(-1, 3),
                             rgb[:, :8].reshape(-1, 3), rgb[:, -8:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    near = np.abs(rgb - bg).max(axis=2) < thr
    lab, _ = ndi.label(near)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    outside = np.isin(lab, edge[edge > 0])
    fg = ndi.binary_fill_holes(~outside)
    fg = ndi.binary_opening(fg, iterations=2)
    lab, n = ndi.label(fg)
    if n > 1:
        fg = lab == (1 + np.argmax(ndi.sum(fg, lab, range(1, n + 1))))
    return ndi.binary_fill_holes(fg), bg


def cut(path, thr, inset, soft):
    rgb = np.asarray(Image.open(path).convert("RGB"), dtype=np.float32)
    fg, bg = silhouette(rgb, thr)
    core = ndi.binary_erosion(fg, iterations=inset + 2)
    idx = ndi.distance_transform_edt(~core, return_distances=False, return_indices=True)
    clean = rgb[idx[0], idx[1]]
    alpha = ndi.gaussian_filter(ndi.binary_erosion(fg, iterations=inset).astype(np.float32), soft)
    return np.dstack([clean, alpha * 255.0]), bg


def tight(rgba):
    ys, xs = np.nonzero(rgba[..., 3] > 8)
    return rgba[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def square_up(rgba):
    """Turn a bar so its long side is level: the angle that makes its bounding box smallest."""
    ys, xs = np.nonzero(rgba[..., 3] > 128)
    pts = np.stack([xs, ys], 1).astype(np.float64)[::7]
    pts -= pts.mean(0)
    _, _, vt = np.linalg.svd(pts, full_matrices=False)
    start = np.degrees(np.arctan2(vt[0, 1], vt[0, 0]))
    start = (start + 90) % 180 - 90
    best, ang = None, start
    for d in np.arange(start - 4, start + 4, 0.05):
        c, s = np.cos(np.radians(d)), np.sin(np.radians(d))
        x = pts[:, 0] * c + pts[:, 1] * s
        y = -pts[:, 0] * s + pts[:, 1] * c
        area = np.ptp(x) * np.ptp(y)
        if best is None or area < best:
            best, ang = area, d
    img = Image.fromarray(np.clip(rgba, 0, 255).astype(np.uint8), "RGBA")
    # Premultiplied, so the turn does not drag transparent colour into the edge.
    out = img.convert("RGBa").rotate(ang, resample=Image.BICUBIC, expand=True).convert("RGBA")
    out = np.asarray(out, dtype=np.float32)
    # Crop to the rectangle itself: rows and columns that are mostly bar.
    m = out[..., 3] > 128
    rows = np.nonzero(m.mean(1) > 0.5 * m.mean(1).max())[0]
    cols = np.nonzero(m.mean(0) > 0.5 * m.mean(0).max())[0]
    return out[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1], ang


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--thr", type=float, default=7)
    ap.add_argument("--inset", type=int, default=1)
    ap.add_argument("--soft", type=float, default=0.8)
    a = ap.parse_args()
    table = json.load(open(os.path.join(ROOT, "candies.json"), encoding="utf-8"))
    os.makedirs(os.path.join(ROOT, "cut"), exist_ok=True)
    for c in table:
        rgba, bg = cut(os.path.join(ROOT, "src", c["file"]), a.thr, a.inset, a.soft)
        rgba = tight(rgba)
        note = ""
        if c.get("rect"):
            rgba, ang = square_up(rgba)
            note = f"turned {ang:.1f} deg"
        out = os.path.join(ROOT, "cut", c["name"] + ".png")
        Image.fromarray(np.clip(rgba, 0, 255).astype(np.uint8), "RGBA").save(out)
        print(c["name"].ljust(18), "bg", bg.astype(int), "->",
              f"{rgba.shape[1]}x{rgba.shape[0]}", note)


if __name__ == "__main__":
    main()
