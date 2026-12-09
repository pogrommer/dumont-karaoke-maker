"""Re-set the text block of a finished title card in other faces, keeping its geometry (28.10.2026, Deep Six).

The rows of ink right of --x (the sleeve's right edge + gap) are found on the card; every row is
set again in its own face, squeezed / stretched to exactly the old row's box. All rows are as wide
as the widest (the block reads as one square, operator's rule), colour = median of the old ink.

  python tools/title_reset_text.py in.png out.png --x 820 --lines MARILYN MANSON "DEEP SIX" \
      --fonts fonts/BebasNeue-Regular.ttf fonts/BebasNeue-Regular.ttf fonts/Anton-Regular.ttf
"""
import argparse

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def runs(mask):
    out, s = [], None
    for i, v in enumerate(list(mask) + [False]):
        if v and s is None:
            s = i
        if not v and s is not None:
            out.append((s, i)); s = None
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("card"); ap.add_argument("out")
    ap.add_argument("--x", type=int, required=True, help="text block lies right of this x")
    ap.add_argument("--y", type=int, nargs=2, default=[250, 1000], help="vertical range of the block (below KARAOKE)")
    ap.add_argument("--lines", nargs="+", required=True)
    ap.add_argument("--fonts", nargs="+", required=True)
    ap.add_argument("--thr", type=int, default=40)
    a = ap.parse_args()
    im = Image.open(a.card).convert("RGB")
    px = np.asarray(im).astype(int)
    ink = px[a.y[0]:a.y[1], a.x:].max(2) > a.thr
    rows = [(y0 + a.y[0], y1 + a.y[0]) for y0, y1 in runs(ink.any(1))]
    cols = np.where(ink.any(0))[0]
    x0, x1 = a.x + cols.min(), a.x + cols.max() + 1
    assert len(rows) == len(a.lines) == len(a.fonts), (rows, a.lines)
    colours = [tuple(int(v) for v in np.median(px[r0:r1, x0:x1][px[r0:r1, x0:x1].max(2) > a.thr], 0)) for r0, r1 in rows]
    ImageDraw.Draw(im).rectangle((x0 - 2, rows[0][0] - 2, x1 + 2, rows[-1][1] + 2), fill=(0, 0, 0))
    for (r0, r1), text, font, col in zip(rows, a.lines, a.fonts, colours):
        c = Image.new("L", (6000, 800))
        ImageDraw.Draw(c).text((50, 50), text, font=ImageFont.truetype(font, 400), fill=255)
        c = c.crop(c.getbbox()).resize((x1 - x0, r1 - r0), Image.LANCZOS)
        im.paste(Image.new("RGB", c.size, col), (x0, r0), c)
    im.save(a.out)
    print(f"block x {x0}..{x1}; rows {rows}; colours {colours}")


if __name__ == "__main__":
    main()
