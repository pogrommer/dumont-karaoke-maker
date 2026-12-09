"""Press Gang had a text-only card (no sleeve). Build an "old card" in the usual layout to feed
title_karaoke_top.py (28.10.2026): sleeve In Name and Blood (Cover Art Archive, release
ee70adc5-ad51-4974-b272-bf6282719875, 600x589 is the largest there) 585x585 at 191,262, the name
on two lines and the title in the card's own face (Zurich Cn BT Bold) and colours, every row as
wide as the others.

  python -I pressgang_source.py cover.jpg font.ttf out.png [r,g,b of the name] [caps]

Operator 28.10.2026: all caps, dark red 170,28,32 instead of the card's bright 232,35,42.
"""
import sys

from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
RED, WHITE = (232, 35, 42), (255, 255, 255)


def row(text, font, width):
    c = Image.new("L", (3000, 600))
    ImageDraw.Draw(c).text((50, 50), text, font=ImageFont.truetype(font, 300), fill=255)
    c = c.crop(c.getbbox())
    return c.resize((width, round(c.height * width / c.width)), Image.LANCZOS)


def main(cover, font, out, red=None, caps=None):
    red = tuple(int(v) for v in red.split(",")) if red else RED
    card = Image.new("RGB", (W, H))
    sl = Image.open(cover).convert("RGB")
    s = min(sl.size)
    sl = sl.crop(((sl.width - s) // 2, (sl.height - s) // 2, (sl.width - s) // 2 + s, (sl.height - s) // 2 + s))
    card.paste(sl.resize((585, 585), Image.LANCZOS), (191, 262))
    x, w, y = 876, 640, 300
    for text, col, gap in [("The Murder", red, 18), ("City Devils", red, 40), ("Press Gang", WHITE, 0)]:
        m = row(text.upper() if caps else text, font, w)
        card.paste(Image.new("RGB", m.size, col), (x, y), m)
        y += m.height + gap
    card.save(out)


if __name__ == "__main__":
    main(*sys.argv[1:6])
