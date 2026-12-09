"""A face on black, cut down the middle and pushed to the two edges of the frame.

The 2026-08 build of HALF-WAY kept the whole animated head in the left third with the
lyrics beside it. This version splits the head at its own midline and slides the halves
apart to the frame edges and blows them up to the frame height. The halves trade
sides: the left half sits at the right edge and the right half at the left, orientation
kept, so each cut edge lies on a frame edge and the face wraps round the screen with the
words between its cheeks (--inward keeps each half on its own side, cuts facing in).

The cut goes through the nose, not through the middle of the bounding box: the head is
painted turned, so its box midline (499) is a whole cheek away from the nose (537) - the
line is read off a bright frame with a grid, see --split. The lyrics are centred on the frame and
never touch the halves, so the layer goes under the burn (`build_final.py --fx-under`).

The head's extent is measured, not guessed: the source pulses in brightness with a
~30 s period, so a single frame's bounding box is too narrow on a dim beat. Frames are
sampled through the whole clip and the union of their boxes is the head; the split is
its midline unless --split says otherwise.

  split_face.py "<face on black>.mp4" "output/<base>/<base> (Split Face 1080p).mp4"
  split_face.py ... --still probe.png          # one frame, for checking the layout
"""
import argparse
import subprocess

import numpy as np
from PIL import Image

W, H = 1920, 1080


def measure(src, samples=20, thresh=12):
    """Union bounding box of the non-black picture over `samples` frames."""
    probe = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", src,
         "-vf", f"fps=1/{max(1, _duration(src) / samples):.3f}",
         "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        stdout=subprocess.PIPE, check=True).stdout
    frames = np.frombuffer(probe, np.uint8).reshape(-1, H, W)
    mask = (frames > thresh).any(0)
    ys, xs = np.where(mask)
    return int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1


def _duration(src):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", src], stdout=subprocess.PIPE, check=True, text=True)
    return float(out.stdout.strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--box", help="x0,x1,y0,y1 of the head in the source; measured if omitted")
    ap.add_argument("--split", type=int, help="x of the cut in the source; default: box midline")
    ap.add_argument("--face-h", type=int, default=H, help="height the head is scaled to")
    ap.add_argument("--edge-gap", type=int, default=0, help="px between a half and the frame edge")
    ap.add_argument("--inward", action="store_true",
                    help="keep each half on its own side, cut edges facing the words")
    ap.add_argument("--mirror", action="store_true",
                    help="flip each half instead of swapping sides (two outer cheeks)")
    ap.add_argument("--still", help="write one PNG at --at seconds instead of the video")
    ap.add_argument("--at", type=float, default=30.0)
    ap.add_argument("--codec", default="h264_nvenc")
    args = ap.parse_args()

    if args.box:
        x0, x1, y0, y1 = (int(v) for v in args.box.split(","))
    else:
        x0, x1, y0, y1 = measure(args.src)
    split = args.split or (x0 + x1) // 2
    scale = args.face_h / (y1 - y0)
    lw = round((split - x0) * scale)
    rw = round((x1 - split) * scale)
    top = (H - args.face_h) // 2
    print(f"head x {x0}-{x1} y {y0}-{y1}, cut at {split}, scale {scale:.3f}: "
          f"halves {lw}+{rw} px wide, words get {W - lw - rw - 2 * args.edge_gap} px between")

    flip = ",hflip" if args.mirror else ""
    # Where each half lands: swapped by default so the cuts lie on the frame edges;
    # mirrored halves stay on their own sides and are flipped instead.
    swap = not (args.inward or args.mirror)
    left_x, right_x = ((W - lw - args.edge_gap, args.edge_gap) if swap
                       else (args.edge_gap, W - rw - args.edge_gap))
    # The black base is the left half padded out to the frame, not a separate colour
    # source: a generated source runs on its own clock, and overlaying a seeked input
    # on it gave a black still (the first base frame went out before the head arrived).
    graph = (
        f"[0:v]split[a][b];"
        f"[a]crop={split - x0}:{y1 - y0}:{x0}:{y0},scale={lw}:{args.face_h}{flip},"
        f"pad={W}:{H}:{left_x}:{top}:black[base];"
        f"[b]crop={x1 - split}:{y1 - y0}:{split}:{y0},scale={rw}:{args.face_h}{flip}[r];"
        f"[base][r]overlay={right_x}:{top}"
    )
    if args.still:
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{args.at}",
               "-i", args.src, "-filter_complex", graph, "-frames:v", "1", args.still]
    else:
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", args.src,
               "-filter_complex", graph, "-c:v", args.codec, "-preset", "p5", "-b:v", "6M",
               "-pix_fmt", "yuv420p", "-an", args.out]
    subprocess.run(cmd, check=True)
    print("->", args.still or args.out)


if __name__ == "__main__":
    main()
