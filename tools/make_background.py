"""Compose the karaoke background: sleeve and credits beside the lyric column.

The lyric column sits right of centre, which leaves the left third of the frame empty
for the whole song. Filling it with the sleeve and the credits gives the eye somewhere
to rest and matches how the other tracks in the set are laid out. A thin rule marks
the boundary so the two halves read as one composition rather than text floating in
the dark.

Everything is placed relative to the divider, so moving the lyric column only means
moving one number.
"""
import argparse
import os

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


def draw_centered(canvas, text, font, cx, top, rgb):
    w, _, off = cap_metrics(font, text)
    ImageDraw.Draw(canvas).text((cx - w // 2, top - off), text, font=font, fill=rgb)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cover")
    ap.add_argument("out")
    ap.add_argument("--artist", required=True)
    ap.add_argument("--title", nargs="+", required=True)
    ap.add_argument("--divider", type=int, default=870)
    ap.add_argument("--accent", default="146,56,80")
    ap.add_argument("--text", default="253,253,254")
    args = ap.parse_args()

    accent = tuple(int(v) for v in args.accent.split(","))
    light = tuple(int(v) for v in args.text.split(","))
    div = args.divider

    canvas = Image.new("RGB", (W, H), (0, 0, 0))
    d = ImageDraw.Draw(canvas)

    art = 520
    cx = div // 2
    ax, ay = cx - art // 2, 168
    cover = Image.open(os.path.expanduser(args.cover)).convert("RGB")
    canvas.paste(cover.resize((art, art), Image.LANCZOS), (ax, ay))
    print(f"sleeve {cover.size[0]}x{cover.size[1]} -> {art}x{art} at ({ax},{ay})")

    y = ay + art + 62
    f_artist = fit(args.artist, 34, div - 120)
    draw_centered(canvas, args.artist, f_artist, cx, y, accent)
    y += 74

    for line in args.title:
        f = fit(line, 30, div - 120)
        draw_centered(canvas, line, f, cx, y, light)
        y += 58

    # Divider: dim, so it separates without competing with the lyrics.
    rule = tuple(int(c * 0.42) for c in accent)
    d.rectangle([div, 120, div + 1, H - 120], fill=rule)
    print(f"divider at x={div}, credits centred on x={cx}")

    canvas.save(os.path.expanduser(args.out))
    print("written:", args.out)


if __name__ == "__main__":
    main()
