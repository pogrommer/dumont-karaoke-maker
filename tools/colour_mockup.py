"""Draw a page of the real lyric in candidate colour pairs, straight onto a canvas.

Kept with the other tools because the scratch directory keeps being cleared. The point is
to judge a scheme on the song's own words at the size it will really be set in, without
regenerating subtitles for every idea.

Colours are given on the command line as unsung/sung pairs so the caller can propose
whatever the sleeve suggests; nothing is invented here.
"""
import argparse
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.expanduser("~/karaoke-gen/tools"))
import rewrap_syntax as rw

W, H, SPACING = 1920, 1080, 26


def rgb(text):
    return tuple(int(v) for v in text.split(","))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--pair", action="append", required=True,
                    help="NAME:unsung_r,g,b:sung_r,g,b")
    ap.add_argument("--size", type=int, default=90)
    ap.add_argument("--from-line", type=int, default=8)
    ap.add_argument("--count", type=int, default=4)
    ap.add_argument("--sung", type=int, default=2, help="how many rows read as sung")
    ap.add_argument("--background", default="0,0,0")
    ap.add_argument("--font", default=None,
                    help="ttf to set the words in; default is the shared specimen face, "
                         "which is not necessarily the track's own")
    ap.add_argument("--embolden", type=float, default=0.0,
                    help="fake libass synthetic bold by stroking each glyph in its own "
                         "colour, in px; PIL has no bold of its own")
    ap.add_argument("--out-dir", default=".")
    args = ap.parse_args()

    src = os.path.expanduser(
        f"~/karaoke-gen/output/{args.base}/lyrics/{args.base} (Lyrics Corrections).json")
    texts = [s["text"] for s in json.load(open(src, encoding="utf-8"))["corrected_segments"]]
    rows = texts[args.from_line:args.from_line + args.count]

    font = ImageFont.truetype(os.path.expanduser(args.font) if args.font else rw.FONT,
                              args.size)
    background = rgb(args.background)

    for spec in args.pair:
        name, unsung, sung = spec.split(":")
        unsung, sung = rgb(unsung), rgb(sung)
        canvas = Image.new("RGB", (W, H), background)
        pen = ImageDraw.Draw(canvas)
        block = len(rows) * (args.size + SPACING)
        top = (H - block) // 2
        for i, text in enumerate(rows):
            colour = sung if i < args.sung else unsung
            box = pen.textbbox((0, 0), text, font=font)
            pen.text((960 - (box[2] - box[0]) // 2, top + i * (args.size + SPACING)),
                     text, font=font, fill=colour,
                     stroke_width=args.embolden, stroke_fill=colour)
        path = os.path.join(os.path.expanduser(args.out_dir), f"look_{name}.png")
        canvas.save(path)
        print(f"  {name}: неспетый {unsung}, спетый {sung} -> {os.path.basename(path)}")


if __name__ == "__main__":
    main()
