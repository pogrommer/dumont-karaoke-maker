"""Title card on plain black: a centred block of lines, lit like the sung text.

Each --line is text:font:colour[:size]. Without a size the line is scaled to --width,
so every line of the block reads as one column; with a size it is set at that size.
--gap1 is the gap after the first line as a fraction of the second line's cap height
(the artist stands off from the title); --gap is the gap between the rest, in px.
--note is the small tracked caption under the block.
"""
import argparse, os
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops

W, H = 1920, 1080


def rgb(s):
    return tuple(int(v) for v in s.split(","))


def fit(font_path, text, width):
    lo, hi = 10, 400
    while hi - lo > 1:
        mid = (lo + hi) // 2
        f = ImageFont.truetype(font_path, mid)
        bb = f.getbbox(text)
        if bb[2] - bb[0] <= width:
            lo = mid
        else:
            hi = mid
    return ImageFont.truetype(font_path, lo), lo


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--line", action="append", required=True)
    ap.add_argument("--width", type=int, default=720)
    ap.add_argument("--gap", type=int, default=36)
    ap.add_argument("--gap1", type=float, default=0.5)
    ap.add_argument("--glow", default="255,230,140")
    ap.add_argument("--glow-first", help="halo colour of the first line, if different")
    ap.add_argument("--sigma", type=float, default=8)
    ap.add_argument("--gain", type=float, default=1.2)
    ap.add_argument("--note")
    ap.add_argument("--note-font")
    ap.add_argument("--note-size", type=int, default=40)
    ap.add_argument("--note-gap", type=int, default=90)
    ap.add_argument("--note-tracking", type=float, default=10)
    ap.add_argument("--note-colour", default="255,230,140")
    ap.add_argument("--note-glow", help="halo colour for the caption; none = no halo")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    lines = []
    for spec in args.line:
        parts = spec.split(":")
        text, font_path, colour = parts[0], os.path.expanduser(parts[1]), rgb(parts[2])
        # fourth field: a size, or "xN" = fit the width, then stretch the height N times
        stretch = 1.0
        if len(parts) > 3 and parts[3].startswith("x"):
            stretch = float(parts[3][1:])
            font, size = fit(font_path, text, args.width)
        elif len(parts) > 3:
            size = int(parts[3]); font = ImageFont.truetype(font_path, size)
        else:
            font, size = fit(font_path, text, args.width)
        bb = font.getbbox(text)
        lines.append((text, font, colour, bb, stretch))
        print(f"  {text}: {size}px, width {bb[2] - bb[0]}, cap {round((bb[3] - bb[1]) * stretch)}"
              + (f" (stretched x{stretch})" if stretch != 1 else ""))

    heights = [round((bb[3] - bb[1]) * st) for _, _, _, bb, st in lines]
    gaps = [round(args.gap1 * heights[1])] + [args.gap] * (len(lines) - 2) if len(lines) > 1 else []
    block = sum(heights) + sum(gaps)
    note_font = None
    if args.note:
        note_font = ImageFont.truetype(os.path.expanduser(args.note_font), args.note_size)
        nb = note_font.getbbox(args.note)
        block += args.note_gap + (nb[3] - nb[1])

    base = Image.new("RGB", (W, H), (0, 0, 0))
    halo = Image.new("RGB", (W, H), (0, 0, 0))
    pb, ph = ImageDraw.Draw(base), ImageDraw.Draw(halo)
    y = (H - block) // 2
    for i, ((text, font, colour, bb, st), h) in enumerate(zip(lines, heights)):
        glow = rgb(args.glow_first) if (i == 0 and args.glow_first) else rgb(args.glow)
        w0, h0 = bb[2] - bb[0], bb[3] - bb[1]
        x = round(960 - w0 / 2)
        if st == 1.0:
            pb.text((x - bb[0], y - bb[1]), text, font=font, fill=colour)
            ph.text((x - bb[0], y - bb[1]), text, font=font, fill=glow)
        else:
            # draw the glyphs as a mask, then stretch the mask vertically
            mask = Image.new("L", (w0, h0), 0)
            ImageDraw.Draw(mask).text((-bb[0], -bb[1]), text, font=font, fill=255)
            mask = mask.resize((w0, h), Image.LANCZOS)
            base.paste(Image.new("RGB", mask.size, colour), (x, y), mask)
            halo.paste(Image.new("RGB", mask.size, glow), (x, y), mask)
        y += h + (gaps[i] if i < len(gaps) else 0)
    if args.note:
        y += args.note_gap
        widths = [note_font.getlength(c) for c in args.note]
        total = sum(widths) + args.note_tracking * (len(args.note) - 1)
        x = 960 - total / 2
        nb = note_font.getbbox(args.note)
        for c, w in zip(args.note, widths):
            pb.text((x, y - nb[1]), c, font=note_font, fill=rgb(args.note_colour))
            if args.note_glow:
                ph.text((x, y - nb[1]), c, font=note_font, fill=rgb(args.note_glow))
            x += w + args.note_tracking

    halo = halo.filter(ImageFilter.GaussianBlur(args.sigma))
    halo = halo.point(lambda v: min(255, int(v * args.gain)))
    ImageChops.screen(base, halo).save(os.path.expanduser(args.out))
    print("written", args.out)


if __name__ == "__main__":
    main()
