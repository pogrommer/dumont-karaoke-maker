"""A short clip played forward and back on the beat, as raw RGB frames on stdout for ffmpeg
(-f rawvideo -pix_fmt rgb24 -s WxH -r FPS -i -).

One swing (the clip forward, or back) lasts --swing-beats beats, and a swing starts exactly
on --t0 (song time), so the turns land on the beat for the whole song instead of drifting
the way a frame-count loop does when a swing is not a whole number of frames. Each output
frame takes the source frame at its exact time, blended with the next one.
(Piroman 17, 29.10.2026: "можно скорость горения подогнать под темп?")

    python tools/pendulum_loop.py clip.mp4 --start 449.36 --dur 1.22 --crop 960:860:520:102 \\
        --beat 0.39474 --swing-beats 4 --t0 14.396 --from 12 --seconds 40 | ffmpeg ...
"""
import argparse
import subprocess
import sys

import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("--start", type=float, required=True)
    ap.add_argument("--dur", type=float, required=True)
    ap.add_argument("--crop", required=True, help="w:h:x:y")
    ap.add_argument("--vf", default="", help="extra filters after the crop")
    ap.add_argument("--beat", type=float, required=True, help="seconds per beat")
    ap.add_argument("--swing-beats", type=float, default=4)
    ap.add_argument("--t0", type=float, required=True, help="song time a forward swing starts")
    ap.add_argument("--from", dest="frm", type=float, default=0, help="song time of the first frame")
    ap.add_argument("--seconds", type=float, required=True)
    ap.add_argument("--fps", type=int, default=30)
    a = ap.parse_args()

    w, h = (int(v) for v in a.crop.split(":")[:2])
    vf = f"crop={a.crop}" + (f",{a.vf}" if a.vf else "")
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(a.start), "-t", str(a.dur), "-i", a.src,
                          "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         check=True, capture_output=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3).astype(np.float32)
    n = len(frames)
    swing = a.beat * a.swing_beats

    out = sys.stdout.buffer
    for f in range(int(round(a.seconds * a.fps))):
        t = a.frm + f / a.fps
        p = ((t - a.t0) / swing) % 2.0                  # 0..1 forward, 1..2 back
        pos = (p if p < 1 else 2 - p) * (n - 1)
        i = int(pos)
        j = min(i + 1, n - 1)
        k = pos - i
        img = frames[i] * (1 - k) + frames[j] * k
        out.write(img.astype(np.uint8).tobytes())


if __name__ == "__main__":
    main()
