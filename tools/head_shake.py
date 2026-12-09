"""The sleeve head, shaken on the beat and worn like tape, as a full-frame background.

The 2026-08 build put the whole sleeve in a panel with credits under it; this version keeps
only the face, cut from the pupil to the cheek, blown up to most of the frame's height and
pinned to the top-left corner. The lyrics are centred on the frame and never touch it, so
the layer goes under the burn (`build_final.py --fx-under`).

Everything time-based comes from the expressions `beat_shake.py` / `tear_from_shake.py`
write into assets/: the vertical ring on every beat (`shake_boosted`), and the tear gate
that opens just after the hard hits of a chorus (`tear_on`, `tear_x`, `tear_y`). Those
expressions are in song time, so the black base is timestamped to song time before the
overlays and reset afterwards - the same trick as rendering a still through libass.

Wear is layered in the order a deck would produce it: a fixed chroma misregistration on the
picture, a couple of frames averaged so the ring smears, then scanlines, then the tear -
a band of the picture thrown sideways - because a tracking fault shifts the already
degraded image, not a clean one.

  head_shake.py "<base>" --cover assets/x.png --out "output/<base>/head shake.mp4"
  head_shake.py "<base>" --cover assets/x.png --start 20 --duration 43 --out snippet_bg.mp4
"""
import argparse
import os
import re
import subprocess

import numpy as np
from PIL import Image, ImageDraw

W, H = 1920, 1080
FPS = 30


def head_layer(cover, left, right, height_frac, fade, out_png, crush=0, logo_box=None):
    """Cut the face out of the sleeve and fade its right edge into the black.

    The sleeve's black is not the frame's black - a few levels above it, and once the
    scanlines and the chroma shift sit on top the cut edge reads as a rectangle. Crushing
    everything below `crush` to zero makes the two blacks one, so the edge disappears
    without dimming the face the way a wide fade did.
    """
    im = Image.open(cover).convert("RGB")
    if logo_box:
        # the band logo sits on black that the face's halo never reaches, so painting the
        # box out leaves no edge; measured: at x=283 the halo is already 0.3 levels
        ImageDraw.Draw(im).rectangle(logo_box, fill=(0, 0, 0))
    im = im.crop((left, 0, right, im.height))
    if crush:
        im = im.point(lambda v: 0 if v <= crush else int((v - crush) * 255 / (255 - crush)))
    hh = int(round(H * height_frac))
    im = im.resize((int(round(im.width * hh / im.height)), hh), Image.LANCZOS)
    alpha = Image.new("L", im.size, 255)
    d = ImageDraw.Draw(alpha)
    for i in range(fade):
        d.line([(im.width - fade + i, 0), (im.width - fade + i, hh)],
               fill=int(255 * (1 - i / fade)))
    im.putalpha(alpha)
    im.save(out_png)
    return im.size


def scanlines(size, out_png, every=3, alpha=62):
    w, h = size
    a = np.zeros((h, w, 4), dtype=np.uint8)
    a[::every, :, 3] = alpha
    Image.fromarray(a, "RGBA").save(out_png)


def song_time(expr):
    """The expressions are written for `t`; overlays see the base's timestamps, which are
    shifted into song time, so nothing needs rewriting - kept as a hook for the day it does."""
    return expr.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--cover", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--crop-left", type=int, default=123, help="sleeve x of the pupil's middle")
    ap.add_argument("--crop-right", type=int, default=310,
                    help="sleeve x where the black is pure; the face's halo ends by 300")
    ap.add_argument("--logo-box", default="283,0,496,80",
                    help="sleeve box painted black before the cut, x0,y0,x1,y1; empty for none")
    ap.add_argument("--height", type=float, default=0.9, help="fraction of the frame height")
    ap.add_argument("--fade", type=int, default=0, help="px of the right edge that dissolve")
    ap.add_argument("--crush", type=int, default=8, help="levels of black folded into the frame's black")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--duration", type=float, default=None, help="default: the whole song")
    ap.add_argument("--shift", type=int, default=3, help="chroma misregistration, px")
    ap.add_argument("--smear", type=int, default=2, help="frames averaged into each frame")
    ap.add_argument("--tear-h", type=int, default=60, help="height of the torn band, px")
    ap.add_argument("--tear-axis", choices=("x", "y"), default="y",
                    help="which way the torn band is thrown")
    ap.add_argument("--tear-gain", type=float, default=1.0,
                    help="multiply the sideways throw of the torn band")
    ap.add_argument("--x-tremor", type=float, default=0.0,
                    help="px of per-frame sideways jitter inside the choruses")
    ap.add_argument("--assets", default=os.path.expanduser("~/karaoke-gen/assets"))
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    if args.duration is None:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
             os.path.join(track, f"{args.base} (Original).wav")],
            capture_output=True, text=True, check=True)
        args.duration = float(probe.stdout.strip()) - args.start

    head_png = os.path.join(track, f"{args.base} (head layer).png")
    scan_png = os.path.join(track, f"{args.base} (head scanlines).png")
    logo_box = tuple(int(v) for v in args.logo_box.split(",")) if args.logo_box else None
    hw, hh = head_layer(args.cover, args.crop_left, args.crop_right, args.height, args.fade, head_png,
                        crush=args.crush, logo_box=logo_box)
    scanlines((hw, hh), scan_png)
    print(f"head {hw}x{hh} at (0,0) -> {os.path.basename(head_png)}")

    def expr(name):
        return song_time(open(os.path.join(args.assets, f"{args.base} {name}.txt"), encoding="utf-8").read())

    shake = expr("shake_boosted")
    tear_on, tear_x, tear_y = expr("tear_on"), expr("tear_x"), expr("tear_y")
    # tear_y was written for a 460 px sleeve; scale it to this head's height
    tear_y = f"({tear_y})*{hh / 460:.4f}"
    throw = f"({tear_x})*{args.tear_gain:g}"
    # The band is thrown along one axis only. Along y it goes up from the lower worn line
    # and down from the upper one, so the picture never moves sideways at all (asked for
    # 2026-09-21: nothing on screen may travel in x).
    if args.tear_axis == "y":
        band_x = "0"
        band_dy = f"+(1-2*gt({expr('tear_y')},150))*({throw})"
    else:
        band_x = throw
        band_dy = ""
    # sideways jitter only where the chorus test is 1, so the verse stays on its feet
    chorus = expr("chorus")
    x_pic = f"{args.x_tremor:g}*(random(1)-0.5)*2*({chorus})" if args.x_tremor else "0"

    t0, dur = args.start, args.duration
    graph = "\n".join([
        f"color=c=black:s={W}x{H}:r={FPS}:d={dur},setpts=PTS+{t0}/TB[base];",
        # the picture itself: misregistered chroma, then the ring smeared over frames
        f"[0:v]format=rgba,rgbashift=rh=-{args.shift}:bh={args.shift},setpts=PTS+{t0}/TB,tmix=frames={args.smear}[pic];",
        f"[1:v]format=rgba,setpts=PTS+{t0}/TB[scan];",
        f"[pic][scan]overlay=0:0:format=auto[worn];",
        f"[worn]split[w1][w2];",
        # the torn band: a slice of the worn picture thrown sideways while the gate is open
        f"[w2]crop=w={hw}:h={args.tear_h}:x=0:y='{tear_y}'[band];",
        f"[base][w1]overlay=x='{x_pic}':y='{shake}':format=auto[shaken];",
        f"[shaken][band]overlay=x='{band_x}':y='{tear_y}+({shake}){band_dy}':enable='gt({tear_on},0)':format=auto[out];",
        f"[out]setpts=PTS-{t0}/TB,format=yuv420p[v]",
    ])
    script = os.path.join(track, f"{args.base} (head shake).filter")
    open(script, "w", encoding="utf-8").write(graph)

    cmd = ["ffmpeg", "-y", "-v", "error", "-stats",
           "-loop", "1", "-framerate", str(FPS), "-i", head_png,
           "-loop", "1", "-framerate", str(FPS), "-i", scan_png,
           "-filter_complex_script", script, "-map", "[v]",
           "-t", f"{dur}", "-r", str(FPS),
           "-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19", "-an", args.out]
    print(" ".join(cmd[:8]), "...")
    subprocess.run(cmd, check=True)
    print(f"-> {args.out}")


if __name__ == "__main__":
    main()
