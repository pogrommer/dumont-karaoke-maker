"""Write a track's style: face, colours, column, and the largest size that still fits.

A tool rather than a throwaway command, because the same three steps happen for every
track and doing them inline through two shells has repeatedly broken on quoting.

The size is measured, not chosen: it is the largest at which no line of this song exceeds
the column in this face. A narrow face therefore buys a larger size, which usually matters
more than the shape of the letters.
"""
import argparse
import json
import os
import shutil
import sys

from PIL import ImageFont

sys.path.insert(0, os.path.expanduser("~/karaoke-gen/tools"))
import rewrap_syntax as rw

PIPELINE_FONTS = os.path.expanduser(
    "~/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/"
    "lyrics_transcriber/output/fonts")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--out", required=True, help="style json to write")
    ap.add_argument("--from-style", default="~/karaoke-gen/styles/heaven.json")
    ap.add_argument("--font-file", help="ttf to install and use")
    ap.add_argument("--font-name", help="family name for the ASS style")
    ap.add_argument("--unsung", required=True)
    ap.add_argument("--sung", required=True)
    ap.add_argument("--margin", type=int, default=160)
    ap.add_argument("--max-size", type=int, default=200)
    args = ap.parse_args()

    src = os.path.expanduser(
        f"~/karaoke-gen/output/{args.base}/lyrics/{args.base} (Lyrics Corrections).json")
    texts = [s["text"] for s in json.load(open(src, encoding="utf-8"))["corrected_segments"]]
    column = 1920 - 2 * args.margin

    if args.font_file:
        installed = os.path.join(PIPELINE_FONTS, os.path.basename(args.font_file))
        if os.path.abspath(args.font_file) != os.path.abspath(installed):
            shutil.copy2(args.font_file, installed)
        font_path = installed
    else:
        style_seed = json.load(open(os.path.expanduser(args.from_style), encoding="utf-8"))
        font_path = style_seed["karaoke"]["font_path"]

    size = 40
    while size < args.max_size:
        trial = ImageFont.truetype(font_path, size + 1)
        if max(rw.width_of(t, trial) for t in texts) > column:
            break
        size += 1
    font = ImageFont.truetype(font_path, size)
    widest = max(texts, key=lambda t: rw.width_of(t, font))
    print(f"колонка {column} (поля {args.margin}), кегль без переносов: {size}")
    print(f"мерка {rw.width_of(widest, font)}px, слов в ней {len(widest.split())}")

    style = json.load(open(os.path.expanduser(args.from_style), encoding="utf-8"))
    k = style["karaoke"]
    k["font_path"] = font_path
    if args.font_name:
        k["font"] = args.font_name
    k["font_size"] = size
    k["text_center_x"] = 960
    k["text_max_width"] = column
    k["top_padding"] = 210
    k["max_line_length"] = 200
    k["primary_color"] = f"{args.sung}, 255"
    k["secondary_color"] = f"{args.unsung}, 255"
    for name, section in style.items():
        if name != "karaoke" and isinstance(section, dict) and "font" in section:
            section["font"] = font_path

    out = os.path.expanduser(args.out)
    json.dump(style, open(out, "w", encoding="utf-8"), indent=2)
    print(f"спетый {k['primary_color']}, неспетый {k['secondary_color']}")
    print(f"тема записана: {out}")


if __name__ == "__main__":
    main()
