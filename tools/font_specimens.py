"""Set one line of the song in several faces, at the size it will really be used.

A font list tells you nothing: what matters is how the actual words look at karaoke size,
in the actual colours, from across a room. So each candidate gets the same line, the same
size band and the same background, stacked for comparison.

Each specimen also reports the width of the song's widest line in that face, because the
face decides how large the type can be: a narrow face fits more and can therefore be set
bigger, which often matters more than the shape.
"""
import argparse
import json
import os

from PIL import Image, ImageDraw, ImageFont

W, SPACING = 1920, 40
ROW_H = 150


def rgb(text):
    return tuple(int(v) for v in text.split(","))


def width_of(text, font):
    probe = Image.new("L", (8000, 400), 0)
    ImageDraw.Draw(probe).text((20, 60), text, font=font, fill=255)
    box = probe.getbbox()
    return (box[2] - box[0]) if box else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--font", action="append", required=True, help="NAME:/path/to.ttf")
    ap.add_argument("--sample-line", type=int, default=8)
    ap.add_argument("--size", type=int, default=78)
    ap.add_argument("--column", type=int, default=1600)
    ap.add_argument("--unsung", default="90,150,150")
    ap.add_argument("--sung", default="248,232,187")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    src = os.path.expanduser(
        f"~/karaoke-gen/output/{args.base}/lyrics/{args.base} (Lyrics Corrections).json")
    texts = [s["text"] for s in json.load(open(src, encoding="utf-8"))["corrected_segments"]]
    sample = texts[args.sample_line]
    unsung, sung = rgb(args.unsung), rgb(args.sung)

    rows = []
    for spec in args.font:
        name, path = spec.split(":", 1)
        if not os.path.exists(path):
            print(f"  {name}: файла нет, пропускаю")
            continue
        try:
            font = ImageFont.truetype(path, args.size)
        except Exception as exc:
            print(f"  {name}: не открывается ({exc})")
            continue

        # How large this face could be set before the widest line stops fitting.
        biggest = 40
        while biggest < 200:
            trial = ImageFont.truetype(path, biggest + 1)
            if max(width_of(t, trial) for t in texts) > args.column:
                break
            biggest += 1
        rows.append((name, font, biggest))
        print(f"  {name}: предельный кегль {biggest}")

    height = ROW_H * len(rows) + SPACING
    canvas = Image.new("RGB", (W, height), (0, 0, 0))
    pen = ImageDraw.Draw(canvas)
    label_font = ImageFont.truetype(
        ('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts/DMSans-VariableFont_opsz,wght.ttf').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen")), 22)

    for i, (name, font, biggest) in enumerate(rows):
        y = SPACING // 2 + i * ROW_H
        pen.text((30, y + 6), f"{name} · до {biggest}", font=label_font, fill=(120, 120, 128))
        box = pen.textbbox((0, 0), sample, font=font)
        cut = max(1, len(sample) // 2)
        pen.text((30, y + 40), sample[:cut], font=font, fill=sung)
        pen.text((30 + pen.textlength(sample[:cut], font=font), y + 40),
                 sample[cut:], font=font, fill=unsung)

    canvas.save(os.path.expanduser(args.out))
    print(f"образцы: {args.out} ({W}x{height})")


if __name__ == "__main__":
    main()
