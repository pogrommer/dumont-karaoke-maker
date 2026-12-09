"""A wall of crosses on black, tiled across the whole frame and breathing with the music.

The figure is the plain cross from the GosT sleeve, not the double-barred stage cross of
`neon_fx.py`: a blocky upright with one bar low on it, edges softened rather than drawn
sharp. Proportions were measured off the sleeve rather than guessed - against the height
of the cross, so a bigger cross is the same drawing and not a fatter one:

    stem      0.231 of the height across
    bar       0.846 across, 0.205 thick
    bar sits  0.635 of the way down, which is what puts the long limb above it

Rows alternate upright and inverted, as they do on the sleeve. Every cross in the grid is
the same drawing, so the figure is rasterised once and stamped at each position; only the
flicker differs between them. That is the whole reason a full-frame wall costs about what
two crosses used to.

No cross is ever cut by the frame. The grid is laid out from whole cells that fit inside
the picture, and the leftover is spent on the margins - a stump at the edge reads as a
mistake, where a wide margin just reads as a wall standing in the dark.

This is background: the lyric sits on top of it, so the finished field is multiplied down
(`--dim`) before it is written. Half is the default, which is the same as laying 50% black
over the whole thing.
"""
import argparse
import os
import subprocess

import numpy as np

W, H = 1920, 1080
FPS = 30

# Measured off the sleeve, as shares of one cross's height.
STEM_W = 0.231
BAR_W = 0.846
BAR_H = 0.205
BAR_AT = 0.635          # centre of the bar, from the top of the cross


def spectrogram(audio, start, duration, bands, fps=FPS):
    """Band energies per video frame, one column per band, normalised to 0..1."""
    import librosa

    y, sr = librosa.load(audio, sr=22050, offset=start, duration=duration, mono=True)
    hop = int(round(sr / fps))
    spec = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop))
    mel = librosa.feature.melspectrogram(S=spec ** 2, sr=sr, n_mels=bands)
    db = librosa.power_to_db(mel, ref=np.max)
    level = np.clip((db + 60.0) / 60.0, 0.0, 1.0).T
    onset = librosa.onset.onset_strength(S=librosa.power_to_db(mel), sr=sr, hop_length=hop)
    onset = onset / (onset.max() + 1e-9)
    return level, onset[:len(level)]


def soften(field, sigma):
    """Blur with a separable gaussian. The sleeve's crosses have no hard edge."""
    if sigma <= 0:
        return field
    radius = int(np.ceil(3.0 * sigma))
    x = np.arange(-radius, radius + 1, dtype=np.float32)
    k = np.exp(-(x ** 2) / (2.0 * sigma ** 2))
    k /= k.sum()
    out = np.apply_along_axis(lambda row: np.convolve(row, k, mode="same"), 1, field)
    out = np.apply_along_axis(lambda col: np.convolve(col, k, mode="same"), 0, out)
    return out.astype(np.float32)


def cross_tile(tall, blur, supersample=4):
    """Rasterise one cross, centred in its own tile, with soft edges.

    Drawn at several times the final size and averaged down: the bar is only a few pixels
    thick at wall scale, and rounding its corners to whole pixels is exactly what makes a
    tiled figure look like a font glyph rather than a shape.
    """
    s = supersample
    stem_w, bar_w, bar_h = STEM_W * tall, BAR_W * tall, BAR_H * tall
    tw, th = int(np.ceil(bar_w)) + 2, int(np.ceil(tall)) + 2
    big = np.zeros((th * s, tw * s), dtype=np.float32)

    cx, top = tw * s / 2.0, (th * s - tall * s) / 2.0
    def box(x0, y0, x1, y1):
        big[max(0, int(round(y0))):int(round(y1)),
            max(0, int(round(x0))):int(round(x1))] = 1.0

    box(cx - stem_w * s / 2, top, cx + stem_w * s / 2, top + tall * s)
    bar_mid = top + BAR_AT * tall * s
    box(cx - bar_w * s / 2, bar_mid - bar_h * s / 2,
        cx + bar_w * s / 2, bar_mid + bar_h * s / 2)

    tile = big.reshape(th, s, tw, s).mean(axis=(1, 3))
    return soften(tile, blur * tall)


def stamp(canvas, art, left, top, value):
    """Add one cross at an arbitrary position, clipped to the frame.

    A moving wall needs this and a standing one does not: the whole point of the drift is
    that crosses leave the picture and come back, so every draw has to survive being half
    outside it.
    """
    th, tw = art.shape
    x0, y0 = int(round(left)), int(round(top))
    sx0, sy0 = max(0, -x0), max(0, -y0)
    dx0, dy0 = max(0, x0), max(0, y0)
    w, h = min(tw - sx0, W - dx0), min(th - sy0, H - dy0)
    if w <= 0 or h <= 0:
        return
    canvas[dy0:dy0 + h, dx0:dx0 + w] += art[sy0:sy0 + h, sx0:sx0 + w] * value


class Tube:
    """One cross on the wall: where it stands, and how it answers its own band."""

    def __init__(self, x, y, flip, band, rng):
        self.x, self.y, self.flip, self.band = x, y, flip, band
        self.cur = 0.0
        self.decay = 0.80 + 0.08 * rng.random()
        self.buzz_phase = rng.random() * 10.0
        self.buzz_rate = 0.9 + 0.4 * rng.random()
        self.rng = rng
        self.stutter = []

    def schedule(self, strength):
        if self.stutter:
            return
        deep = 0.05 + 0.10 * self.rng.random()
        self.stutter = [deep, 0.85 + 0.15 * strength, deep * 1.6, 0.55, 0.92]

    def step(self, level_all, idx, floor, swing):
        raw = float(level_all[idx, self.band].mean())
        self.cur = max(raw, self.cur * self.decay)
        lit = floor + swing * (1.0 - floor) * self.cur
        lit *= 1.0 + 0.05 * np.sin(self.buzz_phase + self.buzz_rate * idx)
        if self.stutter:
            lit *= self.stutter.pop(0)
        return float(min(lit, 1.0))


def load_stamp(path, tall):
    """Take the figure off the sleeve itself and set it to the wanted height.

    The mask is tiny - a cross is 77px on the artwork - so it is blown up to four times
    the target, re-thresholded there, and only then averaged down. Enlarging the grey
    edge directly would carry the sleeve's own JPEG softness into every cross on the
    wall; deciding the outline at high resolution keeps the edge crisp and leaves the
    downsampling to do nothing but antialias it.
    """
    from PIL import Image

    mask = Image.open(os.path.expanduser(path)).convert("L")
    scale = tall / mask.height
    big = mask.resize((max(1, int(round(mask.width * scale * 4))), int(round(tall * 4))),
                      Image.BILINEAR)
    hard = (np.asarray(big, dtype=np.float32) > 127.5).astype(np.float32)
    th, tw = int(round(tall)), hard.shape[1] // 4
    hard = hard[:th * 4, :tw * 4]
    return hard.reshape(th, 4, tw, 4).mean(axis=(1, 3)).astype(np.float32)


def lay_out(tw, th, gap_x, gap_y, stagger, seamless=False):
    """Positions for whole crosses only, with the leftover spent on the margins.

    Every other column is dropped down by `stagger` of the vertical pitch - that is the
    checker on the sleeve, and it is a vertical offset between neighbouring columns, not
    a horizontal one between rows. The offset is counted into the height the grid needs
    before the rows are chosen, so a staggered column cannot be the one that runs off the
    bottom of the frame: a cross cut by the edge reads as a mistake, a wider margin does
    not.
    """
    pitch_x, pitch_y = tw + gap_x, th + gap_y
    drop = stagger * pitch_y
    cols = int((W + gap_x) // pitch_x)
    rows = int((H + gap_y - drop) // pitch_y)
    if seamless:
        # A drifting wall wraps by whole periods. One period has to carry an even number
        # of columns, or a cross that comes back round lands on the opposite parity and
        # the checker turns itself inside out every step; and it has to cover more than
        # the frame, or the wrap shows up as a bald stripe.
        cols = max(2, cols + (cols % 2))
        rows = max(1, rows + 1)
    span_x = cols * pitch_x - gap_x
    span_y = rows * pitch_y - gap_y + drop
    x0, y0 = (W - span_x) / 2.0, (H - span_y) / 2.0
    spots = []
    for r in range(rows):
        for c in range(cols):
            spots.append((x0 + c * pitch_x, y0 + (drop if c % 2 else 0.0) + r * pitch_y))
    return spots, cols, rows, pitch_x, pitch_y, x0, y0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--duration", type=float, default=16.0)
    ap.add_argument("--tall", type=int, default=150, help="height of one cross, in px")
    ap.add_argument("--gap-x", type=float, default=None,
                    help="black between columns; default 0.5 of a cross height")
    ap.add_argument("--gap-y", type=float, default=None,
                    help="black between rows; default 0.35 of a cross height")
    ap.add_argument("--blur", type=float, default=0.04,
                    help="edge softness, as a share of the cross height")
    ap.add_argument("--dim", type=float, default=0.5,
                    help="what survives of the finished field; 0.5 is 50% black over it")
    ap.add_argument("--floor", type=float, default=0.45,
                    help="how much a cross shows when its band is silent")
    ap.add_argument("--swing", type=float, default=0.55,
                    help="how far the light moves with the music, above the resting floor")
    ap.add_argument("--spread", type=float, default=1.0,
                    help="0: the whole wall pulses as one; 1: every cross its own band")
    ap.add_argument("--fault", type=float, default=0.12,
                    help="share of onsets that break one cross into a restrike")
    ap.add_argument("--grain", type=float, default=1.0,
                    help="dither, in 8-bit steps, against banding in the soft edges")
    ap.add_argument("--tint", default="255,255,255", help="colour of the crosses")
    ap.add_argument("--drive", choices=("highs", "lows", "full"), default="full")
    ap.add_argument("--stamp", default=None,
                    help="mask to use as the figure, e.g. assets/gost_cross.png; without "
                         "it the cross is drawn from the measured proportions")
    ap.add_argument("--steady", action="store_true",
                    help="no flicker at all: every cross burns flat, and only the drift "
                         "moves. Turns off the level, the buzz and the restrike together "
                         "- leaving any one of them in is what makes a still wall look "
                         "like it is faintly breathing")
    ap.add_argument("--drift", type=float, default=0.0,
                    help="px per second the wall travels, top-left to bottom-right; 0 "
                         "leaves it standing. Any drift means crosses are cut by the "
                         "frame edges - that is what entering and leaving looks like")
    ap.add_argument("--stagger", type=float, default=0.5,
                    help="how far every other column drops, as a share of the vertical "
                         "pitch; 0.5 is the checker, 0 lines the columns up")
    ap.add_argument("--alternate", action=argparse.BooleanOptionalAction, default=False,
                    help="stand every other row on its head. Off by default: on the "
                         "sleeve every cross faces the same way, and mixing the two "
                         "reads as two different symbols rather than one repeated")
    ap.add_argument("--bands", type=int, default=64)
    args = ap.parse_args()

    # Both defaults are the sleeve's own spacing: it sets columns 172px apart and rows
    # 151px apart around a cross 77 tall, so the black between them is 1.36 and 0.96 of
    # the cross height. Packing them tighter is what turned the first attempt into a
    # texture instead of a wall of crosses.
    gap_x = args.gap_x if args.gap_x is not None else 1.36 * args.tall
    gap_y = args.gap_y if args.gap_y is not None else 0.96 * args.tall

    print(f"стену ведёт: {os.path.basename(args.audio)}")
    level, onset = spectrogram(args.audio, args.start, args.duration, args.bands)
    frames = len(level)

    tile = (load_stamp(args.stamp, args.tall) if args.stamp
            else cross_tile(args.tall, args.blur))
    th, tw = tile.shape
    spots, cols, rows, pitch_x, pitch_y, gx0, gy0 = lay_out(
        tw, th, gap_x, gap_y, args.stagger, seamless=args.drift != 0)
    period_x, period_y = cols * pitch_x, rows * pitch_y
    source = os.path.basename(args.stamp) if args.stamp else "по пропорциям"
    print(f"крест {tw}x{th}px ({source}), сетка {cols}x{rows} = {len(spots)} крестов, "
          f"сдвиг столбцов {args.stagger:.2f}, кадров {frames}")
    if args.drift:
        print(f"снос {args.drift:.0f} px/с по диагонали, период {period_x:.0f}x"
              f"{period_y:.0f} px — круг за {period_x / args.drift:.1f} с")

    rng = np.random.default_rng(11)
    half = args.bands // 2
    lo, hi = {"highs": (half, args.bands), "lows": (0, half),
              "full": (0, args.bands)}[args.drive]
    n = max(1, len(spots))
    width = max(2, int(round((hi - lo) * (1.0 - args.spread) + (hi - lo) / n * args.spread)))

    tubes = []
    for i, (x, y) in enumerate(spots):
        centre = lo + (hi - lo) * (i + 0.5) / n
        b0 = int(np.clip(centre - width / 2.0, lo, hi - 1))
        b1 = int(np.clip(b0 + width, lo + 1, hi))
        tubes.append(Tube(x, y, False, slice(b0, b1), rng))

    tint = np.array([float(v) for v in args.tint.split(",")], dtype=np.float32) / 255.0

    faults = {}
    if args.steady:
        print("без мерцания: уровень, дрожь и обрывы выключены")
    else:
        lead = np.concatenate([[0.0], onset[:-1]])
        peaks = np.nonzero((onset > 0.45) & (onset > lead * 1.25))[0]
        chosen = peaks[rng.random(len(peaks)) < args.fault]
        faults = {int(i): float(onset[i]) for i in chosen}
        print(f"всплесков {len(peaks)}, из них с обрывом {len(chosen)}")

    # A standing wall is drawn from positions worked out once - doing that per frame would
    # cost more than the drawing. A drifting one has to be placed every frame, so the two
    # cases are kept apart rather than paying the moving price while standing still.
    art_of = {t: (tile[::-1] if t.flip else tile) for t in tubes}
    places = [] if args.drift else [
        (t, int(round(t.y)), int(round(t.y)) + th,
         int(round(t.x)), int(round(t.x)) + tw, art_of[t]) for t in tubes]
    step_x = args.drift / FPS
    step_y = step_x * (pitch_y / pitch_x)   # follow the lattice's own diagonal

    raw = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p",
         args.out + ".silent.mp4"],
        stdin=subprocess.PIPE)

    grey = np.zeros((H, W), dtype=np.float32)
    for i in range(frames):
        if faults and i in faults:
            rng.choice(tubes).schedule(faults[i])
        grey[:] = 0.0
        if places:
            for t, y0, y1, x0, x1, art in places:
                grey[y0:y1, x0:x1] += art * (
                    1.0 if args.steady else t.step(level, i, args.floor, args.swing))
        else:
            for t in tubes:
                lit = 1.0 if args.steady else t.step(level, i, args.floor, args.swing)
                x = gx0 + (t.x - gx0 + i * step_x) % period_x
                y = gy0 + (t.y - gy0 + i * step_y) % period_y
                # A cross straddling the far edge is also visible one period back, which
                # is what makes the wrap seamless instead of a cross vanishing and
                # reappearing somewhere else. Anything fully outside is dropped by the
                # clip inside stamp(), so the extra calls cost almost nothing.
                for ox in (0.0, -period_x):
                    for oy in (0.0, -period_y):
                        stamp(grey, art_of[t], x + ox, y + oy, lit)
        canvas = np.clip(grey, 0.0, 1.0)[:, :, None] * tint * args.dim
        canvas += rng.random((H, W, 3), dtype=np.float32) * (args.grain / 255.0)
        raw.stdin.write((np.clip(canvas, 0.0, 1.0) * 255.0).astype(np.uint8).tobytes())
    raw.stdin.close()
    raw.wait()

    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-ss", str(args.start), "-t", str(args.duration), "-i", args.audio,
         "-i", args.out + ".silent.mp4", "-map", "1:v", "-map", "0:a",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", args.out],
        check=True)
    print("собрано:", args.out)


if __name__ == "__main__":
    main()
