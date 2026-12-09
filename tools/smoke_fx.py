"""A column of smoke rising off a fire and dissolving into the dark, as raw RGBA frames on
stdout for ffmpeg (-f rawvideo -pix_fmt rgba -s WxH -r FPS -i -).

Made for a looped clip whose own smoke is cut off by the crop (Piroman 17, 29.10.2026:
"дым сможем дорисовать сами, должен растворяться во тьме"). The density is two tileable
noise fields scrolling upward at different speeds, one bending the other, inside a plume
that widens and leans with height and thins out to nothing at the top - so it never
repeats visibly however long it runs. Warm at the base where the fire lights it, grey above.

    python tools/smoke_fx.py --w 330 --h 450 --seconds 40 --ox 131 --oy 270 | ffmpeg ...
"""
import argparse
import sys

import numpy as np


def tileable_noise(h, w, scales, rng):
    """Fractal noise that wraps in both directions (filtered in the frequency domain)."""
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.fftfreq(w)[None, :]
    out = np.zeros((h, w))
    for s, amp in scales:
        white = rng.standard_normal((h, w))
        g = np.exp(-((fx * s) ** 2 + (fy * s) ** 2) * 2 * np.pi ** 2)
        layer = np.real(np.fft.ifft2(np.fft.fft2(white) * g))
        out += amp * layer / (layer.std() + 1e-9)
    out = (out - out.min()) / (out.max() - out.min())
    return out


def sample(tex, x, y):
    """Bilinear lookup with wrap-around."""
    h, w = tex.shape
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    x0 %= w; y0 %= h
    x1, y1 = (x0 + 1) % w, (y0 + 1) % h
    a = tex[y0, x0] * (1 - fx) + tex[y0, x1] * fx
    b = tex[y1, x0] * (1 - fx) + tex[y1, x1] * fx
    return a * (1 - fy) + b * fy


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--w", type=int, default=330)
    ap.add_argument("--h", type=int, default=450)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--seconds", type=float, default=40)
    ap.add_argument("--ox", type=float, required=True, help="plume origin x (top of the flame)")
    ap.add_argument("--oy", type=float, required=True, help="plume origin y")
    ap.add_argument("--rise", type=float, default=38, help="px/s upward")
    ap.add_argument("--lean", type=float, default=0.35, help="sideways drift per px of height")
    ap.add_argument("--opacity", type=float, default=0.95)
    ap.add_argument("--seed", type=int, default=17)
    a = ap.parse_args()

    rng = np.random.default_rng(a.seed)
    th, tw = 1024, 256
    big = tileable_noise(th, tw, [(40, 1.0), (18, 0.55), (8, 0.3)], rng)
    warp = tileable_noise(th, tw, [(60, 1.0), (25, 0.4)], rng)

    ys, xs = np.mgrid[0:a.h, 0:a.w].astype(float)
    height = np.clip((a.oy - ys) / a.oy, 0, None)          # 0 at the flame, 1 at the top edge
    above = np.clip((a.oy - ys) / 25.0, 0, 1)              # starts just over the flame
    fade_top = np.clip(1 - height, 0, 1) ** 1.3            # thins to nothing upward
    warm = np.clip(1 - height / 0.3, 0, 1)                 # lit by the fire low down
    col = (np.stack([205, 112, 52])[:, None, None] * warm
           + np.stack([104, 100, 100])[:, None, None] * (1 - warm))
    col = np.transpose(col, (1, 2, 0))

    out = sys.stdout.buffer
    frames = int(round(a.seconds * a.fps))
    for f in range(frames):
        t = f / a.fps
        sway = 6 * np.sin(t * 0.7) + 3 * np.sin(t * 1.9 + 1)
        cx = a.ox + a.lean * (a.oy - ys) * (0.6 + 0.4 * height) + sway * height
        width = 24 + 0.7 * (a.oy - ys).clip(0)
        env = np.exp(-((xs - cx) / width) ** 2) * above * fade_top
        wx = (sample(warp, xs * 0.6, ys * 0.6 + t * a.rise * 0.45) - 0.5) * 40
        d1 = sample(big, xs + wx, ys + t * a.rise)
        d2 = sample(big, xs * 0.7 + 90, ys * 0.7 + t * a.rise * 0.6)
        dens = np.clip((0.65 * d1 + 0.35 * d2 - 0.3) / 0.4, 0, 1) ** 1.1
        alpha = np.clip(dens * env * a.opacity, 0, 1)
        rgba = np.empty((a.h, a.w, 4), np.uint8)
        rgba[..., :3] = np.clip(col, 0, 255).astype(np.uint8)
        rgba[..., 3] = (alpha * 255).astype(np.uint8)
        out.write(rgba.tobytes())


if __name__ == "__main__":
    main()
