"""Full-frame backdrop from a square sleeve: the sleeve fitted to the frame height in the
middle with a light blur, the strips either side filled with the same sleeve blown up to
cover the frame and blurred hard - the look every streaming player gives a square cover.

Both parts are darkened so the words stay legible over the picture; the middle less than
the sides, since the sleeve is what the room should still recognise.

Writes a PNG, and with --duration also a silent static MP4 of that length for
build_final.py --fx (the burn takes a video there, not a still). First used on Bob Dylan /
Girl from the North Country, 21.09.2026.
"""
import argparse
import subprocess

from PIL import Image, ImageEnhance, ImageFilter


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cover")
    ap.add_argument("out_png")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--blur", type=float, default=3.0, help="gaussian radius on the sleeve")
    ap.add_argument("--edge-blur", type=float, default=60.0, help="radius on the side fill")
    ap.add_argument("--dim", type=float, default=0.55, help="brightness left on the sleeve")
    ap.add_argument("--edge-dim", type=float, default=0.35, help="brightness left on the sides")
    ap.add_argument("--duration", type=float, help="also write a static mp4 this long")
    ap.add_argument("--mp4", help="path of that mp4 (default: out_png with .mp4)")
    args = ap.parse_args()

    w, h = (int(v) for v in args.size.lower().split("x"))
    cover = Image.open(args.cover).convert("RGB")

    # Sides: the sleeve scaled so it covers the whole frame, cropped to it, blurred hard.
    scale = max(w / cover.width, h / cover.height)
    big = cover.resize((round(cover.width * scale), round(cover.height * scale)), Image.LANCZOS)
    left, top = (big.width - w) // 2, (big.height - h) // 2
    edge = big.crop((left, top, left + w, top + h))
    edge = edge.filter(ImageFilter.GaussianBlur(args.edge_blur))
    edge = ImageEnhance.Brightness(edge).enhance(args.edge_dim)

    # Middle: the sleeve at frame height, lightly blurred, centred.
    side = h
    mid = cover.resize((round(cover.width * side / cover.height), side), Image.LANCZOS)
    mid = mid.filter(ImageFilter.GaussianBlur(args.blur))
    mid = ImageEnhance.Brightness(mid).enhance(args.dim)
    edge.paste(mid, ((w - mid.width) // 2, 0))
    edge.save(args.out_png)
    print(f"backdrop -> {args.out_png}")

    if args.duration:
        mp4 = args.mp4 or args.out_png.rsplit(".", 1)[0] + ".mp4"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-loop", "1", "-framerate", "30", "-i", args.out_png,
                        "-t", f"{args.duration:.3f}", "-c:v", "h264_nvenc", "-preset", "p4",
                        "-b:v", "2M", "-pix_fmt", "yuv420p", "-an", mp4], check=True)
        print(f"static video {args.duration:.2f}s -> {mp4}")


if __name__ == "__main__":
    main()
