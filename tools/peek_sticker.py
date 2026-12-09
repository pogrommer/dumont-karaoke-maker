"""Stick a cut-out object into a card corner so it peeks in from off-frame (Simins + Roshen bar, 28.10.2026).

The object photo is on white: the background is taken by flood fill from the photo edges over light,
low-saturation pixels (so a pale shadow goes with it), the edge feathered by 1 px.
"""
import argparse

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage


def cutout_solid(path, dark=175, chroma=0.5):
    im = Image.open(path).convert("RGB")
    alpha = Image.fromarray((cutout_solid_mask(path, dark, chroma) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1))
    out = im.convert("RGBA"); out.putalpha(alpha)
    return out.crop(out.getbbox())


def cutout_solid_mask(path, dark=175, chroma=0.5):
    """The object alone, without the shadow and the reflection it casts on the white (operator,
    28.10.2026): object = dark (chocolate) or strongly coloured (wrapper, foil) pixels; the pale
    pink glow under it is neither. Biggest blob kept, holes inside it (foil highlights) filled."""
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(float)
    mx, mn = a.max(2), a.min(2)
    # gold foil is pale but yellow (G well above B); the pink glow has G ~ B
    gold = (a[..., 1] - a[..., 2] > 35) & (a[..., 0] > 120)
    # the wrapper's red mirrored on the table fades from wrapper red to white, but is never as
    # deep: G/R >= 0.43 there, <= 0.3 on the wrapper itself (and the chocolate stays below `dark`)
    red = (a[..., 1] / np.maximum(a[..., 0], 1) < 0.35) & ((mx - mn) / np.maximum(mx, 1) > chroma)
    solid = (mx < dark) | red | gold
    solid = ndimage.binary_opening(solid, iterations=2)
    lab, n = ndimage.label(solid)
    big = np.argmax(ndimage.sum(solid, lab, range(1, n + 1))) + 1
    obj = ndimage.binary_fill_holes(lab == big)
    obj = ndimage.binary_closing(obj, iterations=3)
    return ndimage.binary_fill_holes(obj)


def cutout_with_ref(path, ref, at, piece_x=480):
    """Operator's clean cut-out of the main object (RGBA, same scale) laid over the photo at `at`
    (Roshen: 16,183) gives the bar's exact edge; whatever else `cutout_solid` finds outside it
    (the broken piece behind) is added as its biggest blob. Shadow and reflection stay out."""
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(float)
    r = Image.open(ref).convert("RGBA")
    bar = np.zeros(a.shape[:2])
    dx, dy = at
    h, w = min(r.height, bar.shape[0] - dy), min(r.width, bar.shape[1] - dx)
    bar[dy:dy + h, dx:dx + w] = np.asarray(r)[:h, :w, 3] / 255
    # the piece: the whole-object mask (holes filled while bar and piece are one blob, so the
    # piece's pale filling survives), only right of `piece_x` where nothing but the piece lies
    full = np.asarray(cutout_solid_mask(path))
    piece = full.copy()
    piece[:, :piece_x] = False
    pa = np.asarray(Image.fromarray((piece * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1))) / 255
    alpha = np.maximum(bar, pa)
    out = im.convert("RGBA"); out.putalpha(Image.fromarray((alpha * 255).astype(np.uint8)))
    return out.crop(out.getbbox())


def cutout(path, light=205, sat=40, shrink=0):
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(int)
    bg_like = (a.min(2) > light) & (a.max(2) - a.min(2) < sat)
    lab, _ = ndimage.label(bg_like)
    edge = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    # white pockets shut in by the object (between the bar and its broken piece) go too
    sizes = ndimage.sum(bg_like, lab, range(1, lab.max() + 1))
    edge |= {i + 1 for i, s in enumerate(sizes) if s > 400}
    bg = np.isin(lab, list(edge))
    # shrink: the photo's white bleeds into the edge pixels and shows as a pale hairline on black
    alpha = Image.fromarray(((~bg) * 255).astype(np.uint8))
    if shrink:
        alpha = alpha.filter(ImageFilter.MinFilter(2 * shrink + 1))
    alpha = alpha.filter(ImageFilter.GaussianBlur(1))
    out = im.convert("RGBA"); out.putalpha(alpha)
    return out.crop(out.getbbox())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("card"); ap.add_argument("obj"); ap.add_argument("out")
    ap.add_argument("--ref", help="clean RGBA cut-out of the main object, same scale as the photo")
    ap.add_argument("--ref-at", default="16,183", help="x,y of --ref on the photo")
    ap.add_argument("--shrink", type=int, default=0, help="pull the edge in by this many px (white fringe)")
    ap.add_argument("--solid", action="store_true", help="drop the shadow and reflection, keep the object only")
    ap.add_argument("--angle", type=float, default=0, help="rotation, degrees counter-clockwise")
    ap.add_argument("--length", type=int, default=500, help="longest side of the rotated object, px")
    ap.add_argument("--at", default="1700,760", help="x,y of the object's top-left on the card (may run off-frame)")
    a = ap.parse_args()
    obj = (cutout_with_ref(a.obj, a.ref, tuple(int(v) for v in a.ref_at.split(","))) if a.ref
           else cutout_solid(a.obj) if a.solid else cutout(a.obj, shrink=a.shrink)).rotate(a.angle, expand=True, resample=Image.BICUBIC)
    obj = obj.crop(obj.getbbox())
    k = a.length / max(obj.size)
    obj = obj.resize((round(obj.width * k), round(obj.height * k)), Image.LANCZOS)
    card = Image.open(a.card).convert("RGBA")
    x, y = (int(v) for v in a.at.split(","))
    card.alpha_composite(obj, (x, y)) if x >= 0 and y >= 0 else None
    card.convert("RGB").save(a.out)
    print(f"object {obj.size} at {x},{y}; visible x {x}..{min(card.width, x + obj.width)}, y {y}..{min(card.height, y + obj.height)}")


if __name__ == "__main__":
    main()
