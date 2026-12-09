"""Cut the backdrop into pieces so the tape damage lands only on the picture.

Earlier the whole frame was treated, which put scanlines and noise across the lyric
column as well - and typography that flickers reads as a broken file rather than a
worn tape. So the sleeve is emitted on its own, tight to its edges, to be shaken and
degraded by itself; the credits come out as a separate transparent layer that is laid
over the result and never moved; and the scanline sheet and head-switching band are
made at the sleeve's size, not the frame's.
"""
import argparse
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
FONT = ('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts/Merriweather-96pt-Bold.ttf').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen"))


def cap_metrics(font, text):
    probe = Image.new("L", (2400, 400), 0)
    ImageDraw.Draw(probe).text((20, 40), text, font=font, fill=255)
    box = probe.getbbox()
    if not box:
        return 0, 0, 0
    x0, y0, x1, y1 = box
    return x1 - x0, y1 - y0, y0 - 40


def fit(text, cap, max_w):
    size = int(cap * 1.45)
    for _ in range(60):
        f = ImageFont.truetype(FONT, size)
        w, c, _ = cap_metrics(f, text)
        if c == 0:
            break
        if abs(c - cap) <= 1 and w <= max_w:
            return f
        size += -1 if (c > cap or w > max_w) else 1
    return ImageFont.truetype(FONT, max(8, size))


def centred(canvas, text, font, cx, top, rgb):
    w, _, off = cap_metrics(font, text)
    ImageDraw.Draw(canvas).text((cx - w // 2, top - off), text, font=font, fill=rgb)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cover")
    ap.add_argument("outdir")
    ap.add_argument("--prefix", default="layer")
    ap.add_argument("--artist", required=True)
    ap.add_argument("--title", nargs="+", required=True)
    ap.add_argument("--art", type=int, default=460)
    ap.add_argument("--art-x", type=int, default=120)
    ap.add_argument("--art-y", type=int, default=168)
    ap.add_argument("--accent", default="178,30,48")
    ap.add_argument("--text", default="253,253,254")
    args = ap.parse_args()

    accent = tuple(int(v) for v in args.accent.split(","))
    light = tuple(int(v) for v in args.text.split(","))
    out = os.path.expanduser(args.outdir)
    os.makedirs(out, exist_ok=True)
    art, ax, ay = args.art, args.art_x, args.art_y
    cx = ax + art // 2

    # sleeve alone, tight to its own edges
    cover = Image.open(os.path.expanduser(args.cover)).convert("RGB")
    p_sleeve = os.path.join(out, f"{args.prefix}_sleeve.png")
    cover.resize((art, art), Image.LANCZOS).save(p_sleeve)

    # type, full frame, transparent, laid over the shaken picture untouched
    static = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    y = ay + art + 62
    centred(static, args.artist, fit(args.artist, 34, art + 160), cx, y, accent + (255,))
    y += 74
    for line in args.title:
        centred(static, line, fit(line, 30, art + 160), cx, y, light + (255,))
        y += 58
    p_static = os.path.join(out, f"{args.prefix}_static.png")
    static.save(p_static)

    # scanlines at the sleeve's size
    scan = Image.new("RGBA", (art, art), (0, 0, 0, 0))
    px = scan.load()
    for row in range(0, art, 3):
        for col in range(art):
            px[col, row] = (0, 0, 0, 62)
    p_scan = os.path.join(out, f"{args.prefix}_scanlines.png")
    scan.save(p_scan)

    # Dropout bands, three thicknesses. Wear is not uniform across a tape: a light
    # scuff shows as a hairline, a worn track as a broad smear. Using one height for
    # all of them was the tell that these were drawn rather than worn.
    rng = np.random.default_rng(7)
    made = []
    for name, height, peak in (("thin", 5, 165), ("mid", 12, 195), ("wide", 22, 215)):
        noise = rng.integers(0, 255, size=(height, art), dtype=np.uint8)
        # fade in from the top edge so the band sits into the picture rather than on it
        ramp = np.linspace(0.25, 1.0, height)
        ramp = np.minimum(ramp, ramp[::-1] * 1.6)
        alpha = (ramp * peak).astype(np.uint8)[:, None].repeat(art, axis=1)
        path = os.path.join(out, f"{args.prefix}_band_{name}.png")
        Image.fromarray(np.dstack([noise, noise, noise, alpha]), "RGBA").save(path)
        made.append((name, height, os.path.basename(path)))

    print(f"sleeve      {art}x{art}, placed at ({ax},{ay}) -> {os.path.basename(p_sleeve)}")
    print(f"credits     centred on x={cx} -> {os.path.basename(p_static)}")
    print(f"scanlines   {art}x{art} -> {os.path.basename(p_scan)}")
    for name, height, filename in made:
        print(f"band {name:<5}  {art}x{height} -> {filename}")


if __name__ == "__main__":
    main()
