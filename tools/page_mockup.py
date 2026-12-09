"""Draw one page of the sheet the way the build will light it: sung rows glowing.

The real glow is a blurred second burn screened under the text (glow_fx.py); the same
thing is done here in Pillow so a colour can be judged with its halo, not without it.
Rows are classed by text: lines matching --chorus take the chorus colours.

  page_mockup.py "<base>" --sheet sheet.txt --page 5 --font X.ttf --out page.png
"""
import argparse, os, re
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops

W, H = 1920, 1080


def rgb(s):
    return tuple(int(v) for v in s.split(","))


def stanzas(path):
    blocks, cur = [], []
    for raw in open(path, encoding="utf-8"):
        line = raw.strip()
        if line:
            cur.append(line)
        elif cur:
            blocks.append(cur); cur = []
    if cur:
        blocks.append(cur)
    return blocks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--page", type=int, required=True, help="stanza index, 0-based")
    ap.add_argument("--font", required=True)
    ap.add_argument("--size", type=int, default=64)
    ap.add_argument("--spacing", type=int, default=26)
    ap.add_argument("--sung", type=float, default=2.5,
                    help="rows already sung; a fraction lights part of the next row")
    ap.add_argument("--chorus", default=r"^Господи, помилуй!$")
    ap.add_argument("--unsung", default="102,95,75")
    ap.add_argument("--text", default="255,248,230")
    ap.add_argument("--glow", default="255,230,140")
    ap.add_argument("--chorus-unsung", default="102,95,75")
    ap.add_argument("--chorus-text", default="255,248,230")
    ap.add_argument("--chorus-glow", default="255,160,60")
    ap.add_argument("--sigma", type=float, default=16)
    ap.add_argument("--gain", type=float, default=1.2)
    ap.add_argument("--outline", default="38,6,11")
    ap.add_argument("--outline-width", type=int, default=0)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    rows = stanzas(os.path.expanduser(args.sheet))[args.page]
    font = ImageFont.truetype(os.path.expanduser(args.font), args.size)
    chorus = re.compile(args.chorus)

    base = Image.new("RGB", (W, H), (0, 0, 0))
    halo = Image.new("RGB", (W, H), (0, 0, 0))
    pb, ph = ImageDraw.Draw(base), ImageDraw.Draw(halo)

    asc, desc = font.getmetrics()
    step = args.size + args.spacing
    top = (H - len(rows) * step) // 2
    for i, text in enumerate(rows):
        is_chorus = bool(chorus.match(text))
        unsung = rgb(args.chorus_unsung if is_chorus else args.unsung)
        lit = rgb(args.chorus_text if is_chorus else args.text)
        glow = rgb(args.chorus_glow if is_chorus else args.glow)
        x = 960 - pb.textlength(text, font=font) / 2
        y = top + i * step
        # how much of this row has been sung, in words
        words = text.split()
        if i + 1 <= int(args.sung):
            n_lit = len(words)
        elif i == int(args.sung):
            n_lit = round((args.sung - int(args.sung)) * len(words))
        else:
            n_lit = 0
        cx = x
        for j, w in enumerate(words):
            piece = w + (" " if j < len(words) - 1 else "")
            colour = lit if j < n_lit else unsung
            pb.text((cx, y), piece, font=font, fill=colour,
                    stroke_width=args.outline_width, stroke_fill=rgb(args.outline))
            if j < n_lit:
                ph.text((cx, y), piece, font=font, fill=glow)
            cx += pb.textlength(piece, font=font)

    halo = halo.filter(ImageFilter.GaussianBlur(args.sigma))
    halo = halo.point(lambda v: min(255, int(v * args.gain)))
    out = ImageChops.screen(base, halo)
    out.save(os.path.expanduser(args.out))
    print("written", args.out)


if __name__ == "__main__":
    main()
