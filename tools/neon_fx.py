"""Neon crosses on black, lit and made to flicker by the music.

The shape is the double-barred cross from the stage set: one upright, two crossbars low
on it. It is drawn as a tube of light rather than as a filled figure - what the eye reads
as neon is not the glass but the falloff around it, so the whole image is built out of
one number per pixel, the distance to the nearest piece of tube.

    core    everything within the tube radius: white, and it clips to white
    glow    the near halo, a couple of tube widths out: yellow
    bloom   the wide wash, dozens of widths out: amber, dim, and mostly invisible until
            something loud happens, at which point the room lights up

Those three fields never change - the crosses do not move - so they are computed once and
the music only decides how much of each is added this frame. That is why this renders in
seconds rather than minutes despite the glow being physically wide.

Flicker is three things layered, and the order matters:

    level     the tube answers the band it was given, instantly on the way up and slowly
              on the way down, because gas keeps glowing after the hit
    buzz      a small unsteadiness that never stops, so a held note does not freeze
    restrike  the failing-tube stutter: dark, a flash, dark, a flash, alight. Scheduled on
              onsets rather than at random, so the fault lands on the beat and reads as
              part of the arrangement instead of as a bug

Both crosses read the top of the spectrum, from about 2 kHz up - snare, cymbals, the edge
of the guitar. They can be split instead, one on the lows and one on the highs, but split
they answer different instruments and stop reading as a matched pair on one stage; on the
highs together they snap at the same instant and only their buzz keeps them from being one
object drawn twice. The middle of the frame is deliberately left dark: that is where
lyrics go.
"""
import argparse
import os
import subprocess

import numpy as np
import torch

W, H = 1920, 1080
FPS = 30


def spectrogram(audio, start, duration, bands, fps=FPS, percussive=False):
    """Band energies per video frame, one column per band, normalised to 0..1.

    With `percussive` the signal is split into its struck and its sustained halves first
    and only the struck half is measured. Drums are broadband and short; guitars and voice
    are narrow and long. Separating on that difference tracks the kit itself, whereas
    picking a frequency band only ever tracks whatever else happens to share it.
    """
    import librosa

    y, sr = librosa.load(audio, sr=22050, offset=start, duration=duration, mono=True)
    if percussive:
        y = librosa.effects.percussive(y, margin=3.0)
    hop = int(round(sr / fps))
    spec = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop))
    mel = librosa.feature.melspectrogram(S=spec ** 2, sr=sr, n_mels=bands)
    db = librosa.power_to_db(mel, ref=np.max)
    level = np.clip((db + 60.0) / 60.0, 0.0, 1.0).T
    onset = librosa.onset.onset_strength(S=librosa.power_to_db(mel), sr=sr, hop_length=hop)
    onset = onset / (onset.max() + 1e-9)
    return level, onset[:len(level)]


def rod_distance(gx, gy, cx, cy, hx, hy):
    """Distance from every pixel to one piece of glass, negative inside it.

    A rectangle, not a capsule. Distance to a line segment rounds the ends automatically -
    every rod finishes in a dome - and a real tube is cut square. The difference is a few
    pixels at four places in the frame and it is most of what made the first version look
    drawn rather than photographed.
    """
    qx = np.abs(gx - cx) - hx
    qy = np.abs(gy - cy) - hy
    return (np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0))
            + np.minimum(np.maximum(qx, qy), 0.0))


class Cross:
    """One double-barred cross: its three fields of light, and its own flicker.

    Proportions are taken off the stage set and expressed against the height of the cross
    itself, so a taller cross is the same drawing rather than a fatter one:

        upright    the full height, cut square at both ends
        crossbars  at 0.60 and 0.695 of the way down, a quarter of the height across,
                   and the same length as each other
        tube       0.0035 of the height in half-width - a hairline of glass

    The bars sit low. Put them at the middle, as an ordinary cross has them, and the
    figure stops being this figure.
    """

    def __init__(self, cx, cy, tall, band_lo, band_hi, rng, radius=0.007, halo=1.0):
        gy, gx = np.mgrid[0:H, 0:W]
        gx, gy = gx.astype(np.float32), gy.astype(np.float32)
        top, r = cy - tall / 2.0, radius * tall
        bar = 0.125 * tall          # both crossbars, and they are the same length
        rods = [
            (cx, cy, r, tall / 2.0),                                    # the upright
            (cx, top + 0.600 * tall, bar, r),                           # upper crossbar
            (cx, top + 0.695 * tall, bar, r),                            # lower crossbar
        ]
        dist = np.minimum.reduce([rod_distance(gx, gy, *rod) for rod in rods])
        out = np.maximum(dist, 0.0)                     # distance beyond the glass

        # One field per layer. The core is antialiased against the glass; the other two
        # fall off exponentially, which is what a tube in air actually does and what a
        # stack of gaussian blurs only ever approximates. The falloffs are measured in
        # tube widths. That coupling is deliberate but it is not always wanted: halving
        # the glass halves the halo with it, and when the halo is already where it should
        # be, the coefficients here are doubled to hold it still. `--halo` is the same
        # control by hand.
        self.core = np.clip(0.5 - dist, 0.0, 1.0).astype(np.float32)
        self.glow = np.exp(-out / (4.4 * r * halo)).astype(np.float32)
        self.bloom = np.exp(-out / (13.0 * r * halo)).astype(np.float32)

        self.band = slice(band_lo, band_hi)
        self.cur = 0.0
        self.decay = 0.80 + 0.08 * rng.random()         # afterglow, in gas not in code
        self.buzz_phase = rng.random() * 10.0
        self.buzz_rate = 0.9 + 0.4 * rng.random()
        self.rng = rng
        self.stutter = []                               # frames of restrike still owed

    def schedule(self, strength):
        """Break the tube for a few frames. Called on an onset, not on a coin toss."""
        if self.stutter:
            return
        deep = 0.05 + 0.10 * self.rng.random()
        self.stutter = [deep, 0.85 + 0.15 * strength, deep * 1.6, 0.55, 0.92]
        if self.rng.random() < 0.35:                    # some faults are worse than others
            self.stutter = [deep] * 2 + self.stutter

    def step(self, level_all, idx, floor, swing=1.0):
        raw = float(level_all[idx, self.band].mean())
        self.cur = max(raw, self.cur * self.decay)
        # Where the tube rests and how far it swings are two different things. Turning the
        # level down alone just dims the cross; turning the swing down makes it answer the
        # music more quietly while still sitting at a chosen brightness.
        lit = floor + swing * (1.0 - floor) * self.cur
        # Buzz: small, never still, and slow enough at 30 fps to be seen rather than to
        # turn into noise.
        lit *= 1.0 + 0.05 * np.sin(self.buzz_phase + self.buzz_rate * idx)
        if self.stutter:
            lit *= self.stutter.pop(0)
        return min(lit, 1.0)

    def draw(self, canvas, lit, colours):
        core, glow, bloom = colours
        # The core clips to white early - a lit tube is blown out, that is the look. The
        # halo tracks the level, and the bloom is squared so it stays out of the way until
        # the track actually hits.
        canvas += self.core[:, :, None] * min(1.0, 0.45 + 0.75 * lit) * core
        canvas += self.glow[:, :, None] * (lit ** 1.1) * glow
        canvas += self.bloom[:, :, None] * (lit ** 2.4) * bloom


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--duration", type=float, default=16.0)
    ap.add_argument("--tall", type=int, default=820, help="height of a cross, in px")
    ap.add_argument("--inset", type=float, default=0.22,
                    help="where the crosses stand, as a share of the frame width")
    ap.add_argument("--radius", type=float, default=0.0035,
                    help="half the tube width, as a share of the cross height")
    ap.add_argument("--halo", type=float, default=1.0,
                    help="how far the light carries past the glass; 1 keeps it tight")
    ap.add_argument("--floor", type=float, default=0.10,
                    help="how much the tube glows when its band is silent")
    ap.add_argument("--swing", type=float, default=1.0,
                    help="how far the light moves with the music, above the resting floor")
    ap.add_argument("--fault", type=float, default=0.30,
                    help="share of onsets that break a tube into a restrike")
    ap.add_argument("--grain", type=float, default=1.2,
                    help="dither, in 8-bit steps, that keeps the wide glow from banding")
    ap.add_argument("--drive", choices=("highs", "lows", "split", "drums"), default="highs",
                    help="what the tubes follow: the top of the spectrum, the bottom, one "
                         "each, or the struck part of the mix - the drums themselves")
    ap.add_argument("--pulse", type=int, default=0,
                    help="strike the tubes every N beats instead of following the level; "
                         "4 is once a bar, 2 twice, 1 every beat")
    ap.add_argument("--decay", type=float, default=0.45,
                    help="how much of the gap between pulses the afterglow lasts")
    ap.add_argument("--bpm", type=float, default=0.0,
                    help="override the detected tempo")
    ap.add_argument("--anchor", type=float, default=-1.0,
                    help="override where the first beat falls, in seconds from --start")
    ap.add_argument("--colour", choices=("amber", "red"), default="amber",
                    help="colour of the tube: warm white through yellow, or through red")
    ap.add_argument("--sync", action=argparse.BooleanOptionalAction, default=True,
                    help="both crosses flicker as one tube: same level, same buzz, same "
                         "restrike. Off, each keeps its own afterglow and unsteadiness.")
    ap.add_argument("--bands", type=int, default=64)
    args = ap.parse_args()

    print(f"кресты ведёт: {os.path.basename(args.audio)}")
    level, onset = spectrogram(args.audio, args.start, args.duration, args.bands,
                               percussive=args.drive == "drums")
    frames = len(level)
    print(f"кадров {frames}")

    pulses = None
    if args.pulse:
        import librosa
        y, sr = librosa.load(args.audio, sr=22050, offset=args.start,
                             duration=args.duration, mono=True)
        y = librosa.effects.percussive(y, margin=3.0)
        tempo, beats = librosa.beat.beat_track(y=y, sr=sr, units="time")
        tempo = float(np.atleast_1d(tempo)[0])
        if len(beats) > 2:
            k = np.arange(len(beats))
            period, phase = np.polyfit(k, beats, 1)
            drift = np.abs(beats - (period * k + phase))
            print(f"темп {60 / period:.2f} уд/мин, доля {period:.4f} c, "
                  f"отклонение реальных долей: медиана {np.median(drift) * 1000:.0f} мс")
        else:
            period, phase = 60.0 / (tempo or 120.0), 0.0
            print(f"долей мало, беру темп {tempo:.1f} уд/мин без подгонки сетки")
        if args.bpm:
            period = 60.0 / args.bpm
        if args.anchor >= 0:
            phase = args.anchor
        step = period * args.pulse
        tau = max(0.05, step * args.decay)
        t = np.arange(frames) / FPS
        # Time since the most recent strike, wrapped onto the grid.
        since = np.mod(t - phase, step)
        pulses = np.exp(-since / tau)
        print(f"вспышка каждые {args.pulse} доли — {step:.3f} c, "
              f"затухание {tau:.3f} c, вспышек в куске {int(args.duration / step)}")

    rng = np.random.default_rng(11)
    half = args.bands // 2
    slices = {"highs": ((half, args.bands), (half, args.bands)),
              "lows": ((0, half), (0, half)),
              "split": ((0, half), (half, args.bands)),
              # The drum signal is already isolated, so both tubes read all of it.
              "drums": ((0, args.bands), (0, args.bands))}[args.drive]
    left = Cross(args.inset * W, H / 2, args.tall, *slices[0], rng, args.radius, args.halo)
    right = Cross((1.0 - args.inset) * W, H / 2, args.tall, *slices[1], rng,
                  args.radius, args.halo)
    print(f"крестов 2, ведёт: {args.drive}, цвет: {args.colour}")

    # White in the middle, yellow around it, amber in the wash. Neon is not one colour -
    # the colour is the falloff, and if every layer were the same hue the tube would look
    # like a painted line.
    # The colour of neon is its falloff, not its glass: the core clips to white whatever
    # the gas, and what names the tube is the air around it.
    colours = {
        "amber": (np.array([1.00, 1.00, 0.95]),
                  np.array([1.00, 0.90, 0.55]),
                  np.array([1.00, 0.74, 0.30])),
        "red":   (np.array([1.00, 0.96, 0.94]),
                  np.array([1.00, 0.28, 0.22]),
                  np.array([0.85, 0.10, 0.06])),
    }[args.colour]

    # An onset only counts if it stands out from its neighbours; every frame of a loud
    # chorus is loud, and breaking the tube on all of them is just a strobe.
    lead = np.concatenate([[0.0], onset[:-1]])
    peaks = np.nonzero((onset > 0.45) & (onset > lead * 1.25))[0]
    chosen = peaks[rng.random(len(peaks)) < args.fault]
    print(f"всплесков {len(peaks)}, из них с обрывом {len(chosen)}")
    faults = {int(i): float(onset[i]) for i in chosen}

    def light_box(cross):
        """The rectangle outside which this cross puts nothing on screen.

        Taken from the fields themselves at the threshold where a layer can no longer
        raise a byte, so nothing visible is cut off. Guessing it from the exponent would
        need the level and the colour weights folded in, and getting that wrong shows up
        as a straight edge across the glow.
        """
        strongest = np.maximum(np.maximum(cross.core, cross.glow), cross.bloom)
        ys, xs = np.nonzero(strongest > 1.0 / 512.0)
        return int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    # Both boxes are clipped by the edge of the frame, and the rounding there differs by
    # a pixel between the two sides. That one pixel was enough to stop the pair sharing a
    # composite, so the narrower box is widened inward until the shapes agree.
    raw_boxes = [light_box(c) for c in (left, right)]
    width = max(x1 - x0 for _, _, x0, x1 in raw_boxes)
    boxes = []
    for y0, y1, x0, x1 in raw_boxes:
        if x1 - x0 < width:
            if x0 == 0:
                x1 = min(W, x0 + width)
            else:
                x0 = max(0, x1 - width)
        boxes.append((y0, y1, x0, x1))
    strips = []
    for cross, (y0, y1, x0, x1) in zip((left, right), boxes):
        strips.append(torch.stack([
            torch.from_numpy(np.ascontiguousarray(cross.core[y0:y1, x0:x1])),
            torch.from_numpy(np.ascontiguousarray(cross.glow[y0:y1, x0:x1])),
            torch.from_numpy(np.ascontiguousarray(cross.bloom[y0:y1, x0:x1])),
        ]).to(dev))
    twin = args.sync and strips[0].shape == strips[1].shape
    h, w = strips[0].shape[1], strips[0].shape[2]
    print(f"поле креста {w}x{h} px вместо {W}x{H}, "
          f"{'один расчёт на оба' if twin else 'по одному на каждый'}, счёт на {dev}")

    palette = torch.tensor(np.stack(colours), dtype=torch.float32, device=dev)
    frame = torch.zeros((H, W, 3), dtype=torch.float32, device=dev)
    grain = args.grain / 255.0
    gen = torch.Generator(device=dev).manual_seed(11)

    raw = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p",
         "/tmp/neon.mp4"],
        stdin=subprocess.PIPE)

    def block(strip, lit):
        """One cross's contribution: three layers, each with its own answer to the level."""
        weights = torch.tensor(
            [min(1.0, 0.45 + 0.75 * lit), lit ** 1.1, lit ** 2.4],
            dtype=torch.float32, device=dev)
        return torch.einsum("lhw,l,lc->hwc", strip, weights, palette)

    for i in range(frames):
        if i in faults:
            targets = [left, right] if args.sync else [left if rng.random() < 0.5 else right]
            for t in targets:
                t.schedule(faults[i])
        if pulses is not None:
            lit_right = args.floor + args.swing * (1.0 - args.floor) * float(pulses[i])
            lit_left = lit_right
        else:
            lit_right = right.step(level, i, args.floor, args.swing)
            lit_left = lit_right if args.sync else left.step(level, i, args.floor, args.swing)

        frame.zero_()
        drawn = block(strips[0], lit_left) if twin else None
        for n, (y0, y1, x0, x1) in enumerate(boxes):
            lit = lit_left if n == 0 else lit_right
            # Stamped mirrored on the far side: the figure is symmetric, so the same
            # strip serves both, and mirroring keeps it correct if it ever stops being.
            piece = (torch.flip(drawn, dims=[1]) if n else drawn) if twin \
                else block(strips[n], lit)
            noise = torch.rand((y1 - y0, x1 - x0, 3), generator=gen,
                               dtype=torch.float32, device=dev) * grain
            frame[y0:y1, x0:x1] += piece + noise
        out = (frame.clamp_(0.0, 1.0) * 255.0).to(torch.uint8)
        raw.stdin.write(out.cpu().numpy().tobytes())
    raw.stdin.close()
    raw.wait()

    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-ss", str(args.start), "-t", str(args.duration), "-i", args.audio,
         "-i", "/tmp/neon.mp4", "-map", "1:v", "-map", "0:a",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", args.out],
        check=True)
    print("собрано:", args.out)


if __name__ == "__main__":
    main()
