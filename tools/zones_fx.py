"""Iridescent zones crawling in from the edges of the frame, driven by the music.

A zone runs the whole height of the frame. Its inner boundary is one smooth curve down
all 1080 rows - no steps, no corners, nothing that reads as a bar - and how far that
curve stands out from the edge is what the music moves. Half a dozen of them lie one over
another on each side, and because each one reads a different slice of the spectrum they
rise and fall at different moments: the bass zone swells and covers the rest, the cymbal
zone flicks out past it a beat later. Which zone is in front changes constantly, and that
crossing over is the whole motion of the strip.

Three decisions carry the look.

Smoothness is enforced rather than hoped for. Band energies land on a handful of control
points down the height, get interpolated, and then the whole curve is run through a wide
gaussian - a blur of some forty pixels leaves nothing sharp enough to read as an angle,
whatever the audio does. On top of that sits a resting wander of a few long sines, so a
zone still breathes when its band goes quiet.

The colour comes from a cosine palette, walked through as the zone is crossed from the
edge out to its boundary. One zone therefore holds a whole sweep - pink into gold into
cyan - instead of a single hue, and each starts at its own place in the sweep. It is
pulled toward white before use, because the interesting part of this look is pastel;
fully saturated it turns into a toy rainbow.

Zones are piled on with screen. Where they overlap the light adds and washes toward
white, so the deep water near the edge glows and the crossings show up as brighter seams
rather than as edges. Each zone is dim through its body and bright along its own
boundary, which is what keeps six stacked zones from turning the strip into a slab.

Written frame by frame in numpy: an ffmpeg filter chain cannot do this, because the
filters that make interference parse their options once and can never follow the audio.
"""
import argparse
import math
import os
import subprocess

import numpy as np

W, H = 1920, 1080
FPS = 30


def spectrogram(audio, start, duration, bands, fps=FPS):
    """Band energies per video frame, one column per band, normalised to 0..1."""
    import librosa

    y, sr = librosa.load(audio, sr=22050, offset=start, duration=duration, mono=True)
    hop = int(round(sr / fps))
    spec = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop))
    mel = librosa.feature.melspectrogram(S=spec ** 2, sr=sr, n_mels=bands)
    db = librosa.power_to_db(mel, ref=np.max)
    # -60 dB is silence for this purpose; above that, scale linearly into 0..1.
    return np.clip((db + 60.0) / 60.0, 0.0, 1.0).T          # frames x bands


def hard_mask(spans, frames, fps=FPS):
    """1.0 inside the loud spans, 0.0 outside.

    A span is (start, full_until, release_end). Between the second and the third the
    mask slides down to zero instead of snapping: the chorus does not stop being a chorus
    at one instant, and a quarter-second ramp there read as the effect being switched off.
    Given no release, the old short ramp closes the span.
    """
    mask = np.zeros(frames)
    ramp = int(0.25 * fps)
    for a, b, rel in spans:
        # A span may start before the window or end after it - rendering a snippet from
        # the middle of a chorus is the ordinary case. Clip it, and ramp only at an edge
        # that actually falls inside: an unclipped negative start used to index from the
        # end of the array and put the fade in the wrong place entirely.
        begin, finish = int(a * fps), int(b * fps)
        i0, i1 = max(0, begin), min(frames, finish)
        if i1 > i0:
            mask[i0:i1] = 1.0
            for k in range(min(ramp, i1 - i0)):
                if begin >= 0:
                    mask[i0 + k] = min(mask[i0 + k], k / ramp)
                if rel is None and finish <= frames:
                    mask[i1 - 1 - k] = min(mask[i1 - 1 - k], k / ramp)
        if rel is not None:
            j0, j1 = max(0, finish), min(frames, int(rel * fps))
            if j1 > j0:
                mask[j0:j1] = np.maximum(mask[j0:j1], np.linspace(1.0, 0.0, j1 - j0))
    return mask


def palette(sat, size=1024):
    """A closed loop through the spectrum, softened toward white.

    Three cosines a third of a turn apart give a hue circle that never lands on a hard
    primary and never has a seam to hide - phase 0.99 sits next to phase 0.01. Whitening
    happens here rather than at paint time so that everything downstream can treat the
    table as the final colour.
    """
    t = np.arange(size) / size
    thirds = np.array([0.0, 1.0 / 3.0, 2.0 / 3.0])
    loop = 0.5 + 0.5 * np.cos(2 * math.pi * (t[:, None] + thirds))
    return 1.0 - (1.0 - loop) * sat


def column(share, feather=0.30):
    """The столб: how much of the frame the zones are allowed to occupy, top to bottom.

    Cutting the столб short is not the same as cropping it: a hard end would put a
    horizontal edge across every zone at once, which is the one straight line this effect
    must never draw. The band is therefore tapered - the outer part of it eases the
    высота down to nothing over a raised cosine, so the zones simply run out of frame to
    grow into and the ends read as the strip thinning rather than as a cut.
    """
    if share >= 1.0:
        return np.ones(H)
    span = share * H
    y = np.arange(H) - (H - span) / 2.0
    into = np.clip(np.minimum(y, span - y) / max(1.0, feather * span / 2.0), 0.0, 1.0)
    return 0.5 - 0.5 * np.cos(math.pi * into)


def blur_kernel(sigma):
    """A gaussian wide enough that no control point can leave a corner behind."""
    half = max(1, int(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-half, half + 1) / sigma) ** 2)
    return k / k.sum()


def smooth(curve, kernel):
    """Blur down the height, holding the ends steady instead of fading them to nothing."""
    pad = len(kernel) // 2
    padded = np.concatenate([np.full(pad, curve[0]), curve, np.full(pad, curve[-1])])
    return np.convolve(padded, kernel, mode="valid")


class Zone:
    """One full-height body of light reaching in from the edge.

    Terms, fixed so they mean one thing throughout:

      зона     the body itself - it runs the whole 1080, top edge to bottom edge
      высота   how far the zone reaches in from the edge toward the centre of the frame,
               at a given row; this is what the audio drives, and what grows on the
               choruses. Not the vertical size of anything - the user means the distance
               from the edge inward, and that reading wins.
      столб    the vertical run the zones are given, top to bottom
      кривая   the inner boundary down the столб - one smooth curve, by construction

    The curve is built from control points, not from pixels. Each point reads one band out
    of the slice of the spectrum this zone was given, so the whole zone answers the bass,
    or the cymbals, and moves as one thing rather than as a thousand rows twitching
    independently. Between the points the curve is interpolated and then blurred hard:
    whatever the interpolation left behind, the blur takes out.

    Underneath that lies a resting wander - a few sines of different lengths sliding down
    the height at different speeds. It never stops, so a zone whose band has gone quiet
    still moves, and two zones never sit exactly on top of one another.
    """

    def __init__(self, rng, bands, lo, hi, points, sigma, spread=1.0, share=1.0):
        # Everything that differs from one zone to the next, and from one control point
        # to the next, is written as a mean plus a deviation that `spread` scales. At 1
        # they all go their own way; at 0 they are identical and the side moves as one
        # piece. Anywhere in between is a judgement about how much disagreement the strip
        # should show, and that judgement is worth having on a single knob.
        def vary(mean, dev, n=None):
            r = rng.random(n) if n else rng.random()
            return mean + spread * dev * (2.0 * r - 1.0)

        # Control points down the height. Few of them: the fewer there are, the longer
        # the curve travels between decisions and the more it reads as a swell.
        self.pos = np.linspace(0, H - 1, points)
        self.band = np.clip(np.linspace(hi, lo, points).astype(int), 0, bands - 1)
        self.gain = vary(1.00, 0.25, points)
        self.floor = vary(0.14, 0.09, points)
        self.decay = vary(0.84, 0.12, points)
        self.cur = np.zeros(points)
        self.kernel = blur_kernel(sigma)
        self.rows = np.arange(H)
        self.column = column(share)

        # The resting wander: three sines, each with its own length down the height and
        # its own speed. The lengths are kept long - a short one reads as ripple.
        self.waves = [(self.rows / H * 2 * math.pi * int(n), float(ph), float(sp))
                      for n, ph, sp in zip(rng.integers(1, 4, 3), rng.random(3),
                                           rng.uniform(-0.004, 0.004, 3) * spread)]

        # How much of the высота this zone gets. Without a spread here every zone answers
        # its band from the same distance and they stay bunched; with it one zone owns the
        # deep water near the edge while another rides out past the rest.
        self.scale = vary(0.78, 0.22)
        self.phase = rng.random()                   # where in the sweep this zone starts
        self.cycles = 0.55 + 0.70 * rng.random()    # how much of the sweep it crosses
        self.tilt = 0.30 * (rng.random() - 0.5)     # and how much that shifts down it
        self.lit = vary(0.92, 0.08)                 # how bright this zone burns

    def curve(self, level_all, idx, gain, bed, wave):
        """The высота at every row, 0..1, smooth by construction."""
        raw = np.clip((level_all[idx, self.band] - self.floor) / (1.0 - self.floor), 0, 1)
        self.cur = np.maximum(raw * self.gain, self.cur * self.decay)
        shape = smooth(np.interp(self.rows, self.pos, self.cur), self.kernel)
        wander = sum(np.sin(base + 2 * math.pi * (ph + sp * idx))
                     for base, ph, sp in self.waves) / 3.0
        body = bed + (1.0 - bed) * shape
        return np.clip(gain * self.scale * self.column * body
                       * (1.0 + wave * wander), 0.0, 1.0)

    def paint(self, acc, pal, level_all, idx, gain, reach, drift, bed, wave):
        """Screen this zone into the running panel."""
        out = self.curve(level_all, idx, gain, bed, wave)[:, None] * reach
        # Nothing past the furthest the curve got this frame is worth touching, and a zone
        # living near the edge is most of the panel cheaper for it.
        wide = min(reach, int(out.max()) + 2)
        if wide < 1:
            return
        x = np.arange(wide)[None, :]
        # A soft cutoff rather than a test: the last pixel of the boundary fades out over
        # its own width, so the curve keeps its shape instead of climbing a staircase.
        alpha = np.clip(out - x, 0.0, 1.0)

        back = np.maximum(out - x, 0.0)                         # px back from the boundary
        along = np.clip(x / np.maximum(out, 1.0), 0.0, 1.0)     # 0 at the edge, 1 at the tip
        # Lit through the body and brighter along the boundary. Six of these lie on top of
        # one another, so the body cannot be solid white - what should read as one zone
        # crossing in front of another would read as nothing at all.
        val = 0.34 + 0.26 * along + 0.60 * np.exp(-back / 9.0)
        val = np.clip(val * self.lit * alpha, 0.0, 1.0)

        phase = (self.phase + self.cycles * along + drift
                 + self.tilt * (self.rows / H)[:, None])
        colour = pal[(phase * len(pal)).astype(np.int32) % len(pal)] * val[:, :, None]
        # Screen: light piles up toward white where zones overlap, and no zone can ever
        # darken what another has already laid down.
        band = acc[:, :wide]
        band += colour - band * colour


class Side:
    """One edge of the frame - a stack of zones, each on its own slice of the spectrum."""

    def __init__(self, rng, bands, count, points, sigma, spread=1.0, share=1.0):
        self.zones = []
        for k in range(count):
            lo = int(bands * k / count)
            hi = max(lo + 1, int(bands * (k + 1) / count) - 1)
            self.zones.append(Zone(rng, bands, lo, hi, points, sigma, spread, share))

    def render(self, pal, level_all, idx, gain, reach, drift, bed, wave):
        acc = np.zeros((H, reach, 3))
        for zone in self.zones:
            zone.paint(acc, pal, level_all, idx, gain, reach, drift, bed, wave)
        return (np.clip(acc, 0.0, 1.0) * 255.0).astype(np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True, help="the track that plays under the video")
    # What drives the zones need not be what is heard: they are meant to answer the
    # singing, and the original recording gives a far sharper signal than the backing.
    ap.add_argument("--analyse", help="what the zones react to (default: --audio)")
    ap.add_argument("--out", help="the finished clip; not needed with --panels-out")
    ap.add_argument("--ass")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--duration", type=float, default=16.0)
    ap.add_argument("--height", type=int, default=224,
                    help="высота: how far a zone at full level reaches in from the edge, "
                         "in px")
    ap.add_argument("--widen", type=float, default=0.5,
                    help="how much further they reach on the loud spans, as a fraction")
    ap.add_argument("--bands", type=int, default=64, help="frequency bands read")
    ap.add_argument("--zones", type=int, default=6,
                    help="how many zones lie over one another on each side")
    ap.add_argument("--points", type=int, default=15,
                    help="control points down a curve; fewer means longer swells")
    ap.add_argument("--sigma", type=float, default=24.0,
                    help="how hard the curve is blurred, in px - this is what kills corners")
    ap.add_argument("--column", type=float, default=1.0,
                    help="столб: what share of the frame the zones may occupy top to "
                         "bottom, tapered at both ends; 1 is the full 1080")
    ap.add_argument("--spread", type=float, default=0.6,
                    help="how far the zones are allowed to disagree with each other; "
                         "0 moves the whole side as one piece")
    ap.add_argument("--wave", type=float, default=0.30,
                    help="how much the resting wander moves a zone when its band is quiet")
    ap.add_argument("--bed", type=float, default=0.24,
                    help="how far the zones stand out before the audio adds anything")
    ap.add_argument("--sat", type=float, default=0.50,
                    help="how far the colour is let away from white")
    ap.add_argument("--drift", type=float, default=0.0035,
                    help="how fast the sheen slides through the palette, per frame")
    ap.add_argument("--soft", type=float, default=0.0,
                    help="how far the effect is scaled down outside the loud spans")
    ap.add_argument("--hard", default="",
                    help="loud spans in seconds, separated by ';'. Each is start,end or "
                         "start,end,release - with a release the level slides down to the "
                         "quiet one across that stretch instead of snapping back.")
    ap.add_argument("--panels-out",
                    help="write just the zones here and stop - no lyrics, no audio. The "
                         "full build needs one picture shared by two audio versions, so "
                         "the panels are made once and blended in later.")
    ap.add_argument("--fonts", default=('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen")))
    args = ap.parse_args()
    if not args.out and not args.panels_out:
        ap.error("нужен либо --out, либо --panels-out")

    source = args.analyse or args.audio
    print(f"зоны ведёт: {os.path.basename(source)}")
    level = spectrogram(source, args.start, args.duration, args.bands)
    frames = len(level)
    print(f"кадров {frames}, частотных полос {args.bands}")

    spans = []
    for chunk in filter(None, args.hard.split(";")):
        parts = [float(v) for v in chunk.split(",")]
        a, b = parts[0], parts[1]
        rel = parts[2] - args.start if len(parts) > 2 else None
        spans.append((a - args.start, b - args.start, rel))
    loud = hard_mask(spans, frames)
    print(f"громких участков: {len(spans)}, кадров в них: {int((loud > 0).sum())}")

    pal = palette(args.sat)
    rng = np.random.default_rng(7)
    # Each side gets its own stack, so the two edges never move in lockstep.
    left = Side(rng, args.bands, args.zones, args.points, args.sigma,
                args.spread, args.column)
    right = Side(rng, args.bands, args.zones, args.points, args.sigma,
                 args.spread, args.column)
    print(f"зон на сторону {args.zones}, точек в кривой {args.points}, "
          f"размытие {args.sigma:g} px, разнобой {args.spread:g}, "
          f"высота {args.height} px, столб {round(args.column * H)} px")

    raw = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
         args.panels_out or "/tmp/zones.mp4"],
        stdin=subprocess.PIPE)

    for i in range(frames):
        gain = args.soft + (1.0 - args.soft) * loud[i]
        # The zones also grow on the loud spans: the strip claims more of the frame when
        # the chorus lands, so the change is in territory as well as in brightness.
        reach = int(round(args.height * (1.0 + args.widen * loud[i])))
        drift = i * args.drift
        canvas = np.zeros((H, W, 3), dtype=np.uint8)
        canvas[:, :reach] = left.render(pal, level, i, gain, reach, drift,
                                        args.bed, args.wave)
        canvas[:, W - reach:] = right.render(pal, level, i, gain, reach, drift,
                                             args.bed, args.wave)[:, ::-1]
        raw.stdin.write(canvas.tobytes())
    raw.stdin.close()
    raw.wait()

    if args.panels_out:
        print("полосы собраны:", args.panels_out)
        return

    # Lay the zones over the lyrics, lightening rather than covering.
    # Blend in RGB, not YUV. Screen applies its formula to every plane it is given, and
    # on the chroma planes neutral 128 screens up to about 191 - which washed the whole
    # frame violet, zones and background alike.
    burn = (f"[1:v]setpts=PTS+{args.start}/TB,ass={args.ass}:fontsdir={args.fonts},"
            f"setpts=PTS-STARTPTS,format=gbrp[base];"
            f"[2:v]format=gbrp[zones];"
            f"[base][zones]blend=all_mode=screen,format=yuv420p[v]") if args.ass else \
           "[2:v]null[v]"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-ss", str(args.start), "-t", str(args.duration), "-i", args.audio,
         "-f", "lavfi", "-t", str(args.duration), "-i", f"color=black:s={W}x{H}:r={FPS}",
         "-i", "/tmp/zones.mp4",
         "-filter_complex", burn, "-map", "[v]", "-map", "0:a",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", args.out],
        check=True)
    print("собрано:", args.out)


if __name__ == "__main__":
    main()
