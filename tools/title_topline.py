"""Title card with KARAOKE across the top, the agreed thumbnail layout (30.09.2026).

KARAOKE spans the frame between the safe margins: the letters are drawn at a fraction
(--karaoke-fill, 0.75) of the largest size that would fit, and the rest of the width goes
into letter spacing. Under it the sleeve on the left and the text column on the right -
artist, then the song title, the title the largest - with the pair centred in the frame.
No small captions. Margins default to the thumbnail rules: 8% across, 10% down.

Every colour and font is an argument, so the recipe lives in the track's style file.
"""
import argparse
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1920, 1080


def rgb(s):
    return tuple(int(v) for v in s.split(","))


def ink_box(font, text, tracking=0):
    """Ink bounds of text drawn with extra tracking, relative to the pen origin."""
    x, x0, x1, y0, y1 = 0, None, None, None, None
    for i, ch in enumerate(text):
        b = font.getbbox(ch)
        if ch != " ":
            x0 = x + b[0] if x0 is None else min(x0, x + b[0])
            x1 = x + b[2] if x1 is None else max(x1, x + b[2])
            y0 = b[1] if y0 is None else min(y0, b[1])
            y1 = b[3] if y1 is None else max(y1, b[3])
        x += font.getlength(ch) + (tracking if i < len(text) - 1 else 0)
    return x0, y0, x1, y1


def draw_tracked(d, xy, text, font, fill, tracking=0, stroke=0):
    x, y = xy
    for ch in text:
        d.text((x, y), ch, font=font, fill=fill, stroke_width=stroke, stroke_fill=fill)
        x += font.getlength(ch) + tracking


def fit_size(path, text, width, height=None, tracking=0):
    lo, hi = 8, 1000
    while lo < hi:
        m = (lo + hi + 1) // 2
        f = ImageFont.truetype(path, m)
        x0, y0, x1, y1 = ink_box(f, text, tracking)
        if x1 - x0 <= width and (height is None or y1 - y0 <= height):
            lo = m
        else:
            hi = m - 1
    return lo


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cover"); ap.add_argument("out")
    ap.add_argument("--artist", required=True)
    ap.add_argument("--title", nargs="+", required=True, help="one or two lines")
    ap.add_argument("--font-karaoke", required=True)
    ap.add_argument("--font-artist", required=True)
    ap.add_argument("--font-title", required=True)
    ap.add_argument("--karaoke-colour", required=True)
    ap.add_argument("--artist-colour", required=True)
    ap.add_argument("--title-colour", required=True)
    ap.add_argument("--karaoke-fill", type=float, default=0.75)
    ap.add_argument("--margin-x", type=int, default=154)
    ap.add_argument("--margin-y", type=int, default=108)
    ap.add_argument("--gap-top", type=int, default=90, help="KARAOKE to the cover")
    ap.add_argument("--gap-art", type=int, default=64, help="cover to the text column")
    ap.add_argument("--art", type=int, default=0, help="sleeve side; 0 = fill the height left")
    ap.add_argument("--artist-h", type=int, default=74, help="ink height of the artist line")
    ap.add_argument("--title-tracking", type=int, default=4)
    ap.add_argument("--line-gap", type=int, default=34)
    ap.add_argument("--artist-gap", type=int, default=56)
    ap.add_argument("--artist-at-top", action="store_true",
                    help="artist flush with the top edge of the sleeve; the title keeps its place")
    ap.add_argument("--artist-image", help="alpha mask of lettering (white = ink, e.g. cut off the sleeve "
                                           "by cut_lettering.py) drawn in --artist-colour instead of the typed name")
    ap.add_argument("--artist-image-weight", type=int, default=1, help="px added to the strokes")
    ap.add_argument("--artist-image-blur", type=float, default=1.4)
    ap.add_argument("--artist-split", action="store_true",
                    help="cut the lettering at its widest word gap and set the halves on two lines, same scale")
    ap.add_argument("--artist-line-gap", type=int, default=24)
    ap.add_argument("--title-stroke", type=int, default=0, help="px of weight added to thin title faces")
    ap.add_argument("--title-scale", type=float, default=1.0, help="title size as a share of the size that fills the column")
    ap.add_argument("--artist-image-width", default="title",
                    help="'title' = as wide as the widest title line, or px")
    a = ap.parse_args()

    img = Image.new("RGB", (W, H), (0, 0, 0))
    d = ImageDraw.Draw(img)
    span = W - 2 * a.margin_x

    # KARAOKE: fraction of the size that fits flush, rest of the width as tracking
    word = "KARAOKE"
    full = fit_size(a.font_karaoke, word, span)
    fk = ImageFont.truetype(a.font_karaoke, int(full * a.karaoke_fill))
    x0, y0, x1, y1 = ink_box(fk, word)
    tracking = (span - (x1 - x0)) / (len(word) - 1)
    x0, y0, x1, y1 = ink_box(fk, word, tracking)
    draw_tracked(d, (a.margin_x - x0, a.margin_y - y0), word, fk, rgb(a.karaoke_colour), tracking)
    k_bottom = a.margin_y + (y1 - y0)

    # Sleeve + column under it
    top = int(k_bottom + a.gap_top)
    art = a.art or (H - a.margin_y - top)
    col_w = span - art - a.gap_art

    fa_size = fit_size(a.font_artist, a.artist, col_w, a.artist_h)
    fa = ImageFont.truetype(a.font_artist, fa_size)
    ft_size = int(a.title_scale * min(fit_size(a.font_title, t, col_w, tracking=a.title_tracking) for t in a.title))
    ft = ImageFont.truetype(a.font_title, ft_size)

    ab = ink_box(fa, a.artist)
    tbs = [ink_box(ft, t, a.title_tracking) for t in a.title]
    lettering = None
    if a.artist_image:
        m = Image.open(a.artist_image).convert("L")
        if a.artist_split:
            # the widest run of empty columns in the middle half is the word space
            import numpy as np
            ink = np.asarray(m).max(0) > 40
            lo, hi = m.width // 4, 3 * m.width // 4
            best, run, start = (0, 0), 0, 0
            for x in range(lo, hi):
                if not ink[x]:
                    run, start = run + 1, (start if run else x)
                    if run > best[0]:
                        best = (run, start)
                else:
                    run = 0
            cut = best[1] + best[0] // 2
            halves = [m.crop((0, 0, cut, m.height)), m.crop((cut, 0, m.width, m.height))]
            halves = [h.crop(h.getbbox()) for h in halves]
            wmax = max(h.width for h in halves)
            stack = Image.new("L", (wmax, sum(h.height for h in halves) + a.artist_line_gap * len(halves)), 0)
            yy = 0
            for h in halves:
                stack.paste(h, (0, yy)); yy += h.height + a.artist_line_gap
            m = stack.crop((0, 0, wmax, yy - a.artist_line_gap))
        lw = int(max(b[2] - b[0] for b in tbs) if a.artist_image_width == "title"
                 else col_w if a.artist_image_width == "column" else int(a.artist_image_width))
        lh = round(m.height * lw / m.width)
        # a small sleeve scan blown up: smooth first (bicubic + a little blur) so the jpeg
        # steps do not turn into jaggies, add --artist-image-weight px of stroke (thin
        # lettering vanishes at thumbnail size), then firm the edge up again
        m = m.resize((lw, lh), Image.BICUBIC).filter(ImageFilter.GaussianBlur(a.artist_image_blur))
        if a.artist_image_weight:
            m = m.filter(ImageFilter.MaxFilter(2 * a.artist_image_weight + 1))
        m = m.point(lambda v: max(0, min(255, int((v - 45) * 255 / 90))))
        lettering = m
        ab = (0, 0, lw, lh)
    cap = max(b[3] - b[1] for b in tbs)
    block_h = (ab[3] - ab[1]) + a.artist_gap + len(a.title) * cap + (len(a.title) - 1) * a.line_gap
    block_w = max([ab[2] - ab[0]] + [b[2] - b[0] for b in tbs])

    # the pair (sleeve + widest text line) centred across the frame
    total = art + a.gap_art + block_w
    ax = int((W - total) // 2)
    tx = int(ax + art + a.gap_art)
    sleeve = Image.open(a.cover).convert("RGB").resize((art, art), Image.LANCZOS)
    img.paste(sleeve, (ax, top))

    y = top + (art - block_h) // 2
    ay = top if a.artist_at_top else y
    if lettering is not None:
        img.paste(Image.new("RGB", lettering.size, rgb(a.artist_colour)), (tx, ay), lettering)
    else:
        d.text((tx - ab[0], ay - ab[1]), a.artist, font=fa, fill=rgb(a.artist_colour))
    y += (ab[3] - ab[1]) + a.artist_gap
    if a.artist_at_top:
        # name on the sleeve's top edge, title sitting on its bottom edge
        y = top + art - (len(a.title) * cap + (len(a.title) - 1) * a.line_gap)
    for t, b in zip(a.title, tbs):
        draw_tracked(d, (tx - b[0], y - b[1] + (cap - (b[3] - b[1]))), t, ft, rgb(a.title_colour), a.title_tracking, a.title_stroke)
        y += cap + a.line_gap

    img.save(a.out)
    print(f"KARAOKE {fk.size}px (flush {full}), tracking {tracking:.1f}; sleeve {art} at {ax},{top}; "
          f"artist {fa_size}px, title {ft_size}px; text block {block_w}x{block_h} at x {tx}; "
          f"right edge {tx + block_w}, bottom {y - a.line_gap}")


if __name__ == "__main__":
    main()
