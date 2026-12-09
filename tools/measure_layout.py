"""Pick a vivid accent from the sleeve and check the lyric column can hold every line.

Cluster centres are averages, so they always come out duller than the colour you
actually see on a sleeve. For the accent we want the colour at its most vivid, which
means sampling the saturated tail rather than the centre of a cluster.

The width check answers whether the wrap limit can be lifted: if the longest line
fits the column at the chosen size, nothing needs splitting.
"""
import colorsys
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT = ('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts/Merriweather-96pt-Bold.ttf').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen"))


def vivid_accent(path, hue_lo=330, hue_hi=25):
    a = np.asarray(Image.open(path).convert("RGB")).reshape(-1, 3).astype(float)
    lum = a.max(axis=1)
    a = a[lum > 60]
    hsv = np.array([colorsys.rgb_to_hsv(*(p / 255)) for p in a])
    h, s, v = hsv[:, 0] * 360, hsv[:, 1], hsv[:, 2]
    red = ((h >= hue_lo) | (h <= hue_hi)) & (s > 0.45) & (v > 0.35)
    print(f"reds on the sleeve: {red.sum()} pixels ({100*red.mean():.1f}% of the lit area)")
    if red.sum() < 50:
        return None
    sel = a[red]
    sat = hsv[red][:, 1]
    top = sel[sat >= np.percentile(sat, 75)]
    return top.mean(axis=0)


def text_width(text, size):
    font = ImageFont.truetype(FONT, size)
    probe = Image.new("L", (3000, 300), 0)
    ImageDraw.Draw(probe).text((20, 60), text, font=font, fill=255)
    box = probe.getbbox()
    return (box[2] - box[0]) if box else 0


def main():
    cover = os.path.expanduser(sys.argv[1])
    corrections = os.path.expanduser(sys.argv[2])

    accent = vivid_accent(cover)
    if accent is not None:
        r, g, b = (int(round(v)) for v in accent)
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        print(f"vivid accent: {r}, {g}, {b}   hue {h*360:.0f}  sat {s:.2f}  val {v:.2f}")
        boost = colorsys.hsv_to_rgb(h, min(1.0, s * 1.15), min(1.0, v * 1.12))
        br, bg, bb = (int(round(c * 255)) for c in boost)
        print(f"punched up  : {br}, {bg}, {bb}")

    segs = json.load(open(corrections, encoding="utf-8"))["corrected_segments"]
    texts = [s["text"] for s in segs]
    longest = max(texts, key=len)
    print(f"\nlongest line: {len(longest)} characters")
    for size in (74, 70, 66, 62):
        w = text_width(longest, size)
        print(f"  size {size}: {w} px wide")


if __name__ == "__main__":
    main()
