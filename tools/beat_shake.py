"""Build ffmpeg expressions that make the picture ring on every beat.

A single large displacement per beat reads as a jump cut. What reads as a struck
object is a damped oscillation: hit hard, ring fast, die quickly. So each beat starts
a decaying sine rather than a slide, which keeps the travel small while the picture
looks violently shaken - the eye reads the rate of change, not the distance.

The ring is fast enough that averaging frames afterwards smears it, which is where
the blur comes from. In the chorus a fine per-frame tremor rides on top so the
picture never settles between hits.

One periodic expression cannot carry a whole song - the beat is steady locally but
drifts against a fixed grid - so the beats are cut into stretches that a constant
tempo fits, and the expression switches between them.

Writes two files: the vertical offset, and a chorus test other filters can reuse.
"""
import argparse
import os

import librosa
import numpy as np


def steady_stretches(beats, tolerance=0.06, min_beats=8):
    out, start = [], 0
    for i in range(2, len(beats)):
        n = i - start
        spacing = (beats[i] - beats[start]) / n
        grid = beats[start] + np.arange(n + 1) * spacing
        if np.abs(beats[start:i + 1] - grid).max() > tolerance and n >= min_beats:
            out.append((start, i - 1))
            start = i - 1
    out.append((start, len(beats) - 1))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--chorus", default="")
    ap.add_argument("--base-amp", type=float, default=9, help="ring amplitude, verses")
    ap.add_argument("--chorus-amp", type=float, default=22, help="ring amplitude, chorus")
    ap.add_argument("--ring-hz", type=float, default=19, help="how fast it judders")
    ap.add_argument("--decay", type=float, default=13, help="how fast the ring dies")
    ap.add_argument("--tremor", type=float, default=3.0, help="per-frame jitter in the chorus")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    y, sr = librosa.load(os.path.join(track, f"{args.base} (Original).wav"), sr=22050, mono=True)
    _, beats = librosa.beat.beat_track(y=y, sr=sr, units="time")
    beats = np.asarray(beats)

    stretches = steady_stretches(beats)
    print(f"{len(beats)} beats -> {len(stretches)} stretches of steady tempo")

    terms = []
    for a, b in stretches:
        t0, t1 = float(beats[a]), float(beats[b])
        n = max(1, b - a)
        period = (t1 - t0) / n
        end = t1 + period
        print(f"  {t0:7.2f}..{end:7.2f}s  {60/period:6.1f} BPM")
        # seconds since the last beat in this stretch
        since = f"mod(t-{t0:.3f},{period:.5f})"
        ring = (f"exp(-{args.decay:g}*{since})"
                f"*sin(2*PI*{args.ring_hz:g}*{since})")
        terms.append(f"between(t,{t0:.3f},{end:.3f})*({ring})")

    chorus = "+".join(
        f"between(t,{p.split('-')[0]},{p.split('-')[1]})"
        for p in args.chorus.split(",") if p.strip()) or "0"

    amp = f"({args.base_amp:g}+{args.chorus_amp - args.base_amp:g}*({chorus}))"
    tremor = f"{args.tremor:g}*(random(1)-0.5)*2*({chorus})"
    shake = f"{amp}*({'+'.join(terms)})+{tremor}"

    assets = os.path.expanduser("~/karaoke-gen/assets")
    shake_path = os.path.join(assets, f"{args.base} shake.txt")
    chorus_path = os.path.join(assets, f"{args.base} chorus.txt")
    open(shake_path, "w", encoding="utf-8").write(shake)
    open(chorus_path, "w", encoding="utf-8").write(chorus)

    print(f"\nring {args.ring_hz:g} Hz, decay {args.decay:g}, "
          f"amplitude {args.base_amp:g} verse / {args.chorus_amp:g} chorus, "
          f"tremor {args.tremor:g} in chorus")
    print(f"shake expression {len(shake)} chars -> {os.path.basename(shake_path)}")
    print(f"chorus test {len(chorus)} chars -> {os.path.basename(chorus_path)}")


if __name__ == "__main__":
    main()
