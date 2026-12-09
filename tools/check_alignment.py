"""Check aligned lines against the audio they claim to describe.

Timing errors are cheap to make and expensive to notice: they only show up as a
highlight sitting on the wrong word while the video plays. These checks look for the
three shapes a bad alignment takes:

  - a line placed where the vocal is silent
  - a line asking for more words than anyone could sing in its span
  - a line stretched far past the pace of its neighbours

It measures the isolated vocal directly, so it is independent of whatever produced
the timings.
"""
import argparse
import json
import os
import subprocess
import sys

import numpy as np

SAMPLE_RATE = 16000
WINDOW = 0.25            # seconds per envelope step
SILENCE_DB = -45.0       # below this the vocal is treated as absent
MAX_WORDS_PER_SEC = 5.0  # above this nobody is articulating, it is a squeeze
SLOW_FACTOR = 3.0        # a line this many times the median seconds-per-word is stretched


def envelope(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1",
         "-ar", str(SAMPLE_RATE), "-"],
        check=True, stdout=subprocess.PIPE,
    ).stdout
    x = np.frombuffer(raw, dtype=np.float32)
    step = int(WINDOW * SAMPLE_RATE)
    n = len(x) // step
    frames = x[: n * step].reshape(n, step)
    rms = np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1) + 1e-12)
    return 20 * np.log10(rms)


def sung_mask(db):
    return db > SILENCE_DB


def regions(mask):
    out, start = [], None
    for i, on in enumerate(mask):
        if on and start is None:
            start = i
        elif not on and start is not None:
            out.append((start * WINDOW, i * WINDOW))
            start = None
    if start is not None:
        out.append((start * WINDOW, len(mask) * WINDOW))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--corrections")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    corrections = args.corrections or os.path.join(
        track, "lyrics", f"{args.base} (Lyrics Corrections).json")
    stems = os.path.join(track, "stems")
    vocals = os.path.join(stems, next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n))

    segs = json.load(open(os.path.expanduser(corrections), encoding="utf-8"))["corrected_segments"]
    db = envelope(vocals)
    mask = sung_mask(db)
    total_sung = mask.sum() * WINDOW
    song = len(db) * WINDOW

    print(f"song {song:.1f}s, vocal present {total_sung:.1f}s across {len(regions(mask))} stretches")
    print(f"lines {len(segs)}, words {sum(len(s['words']) for s in segs)}")

    per_word = [
        (s["end_time"] - s["start_time"]) / max(1, len(s["words"]))
        for s in segs if s["end_time"] > s["start_time"]
    ]
    median = float(np.median(per_word)) if per_word else 0.0
    print(f"median seconds per word: {median:.2f}")

    silent, squeezed, stretched = [], [], []
    for i, s in enumerate(segs):
        a, b = s["start_time"], s["end_time"]
        n = len(s["words"])
        dur = max(b - a, 1e-6)

        lo, hi = int(a / WINDOW), max(int(a / WINDOW) + 1, int(b / WINDOW))
        window = mask[lo:hi]
        voiced = float(window.mean()) if len(window) else 0.0
        if voiced < 0.34:
            silent.append((i, a, b, voiced))

        rate = n / dur
        if rate > MAX_WORDS_PER_SEC:
            squeezed.append((i, a, b, n, rate))

        if median and dur / n > median * SLOW_FACTOR:
            stretched.append((i, a, b, n, dur / n))

    def dump(name, rows, fmt):
        print(f"\n{name}: {len(rows)}")
        for r in rows:
            print("   " + fmt(r))

    dump("lines landing where the vocal is silent", silent,
         lambda r: f"line {r[0]:>3}  {r[1]:>7.2f}..{r[2]:<7.2f}  only {r[3]*100:.0f}% voiced")
    dump(f"lines squeezed past {MAX_WORDS_PER_SEC:.0f} words/sec", squeezed,
         lambda r: f"line {r[0]:>3}  {r[1]:>7.2f}..{r[2]:<7.2f}  {r[3]} words in {r[2]-r[1]:.2f}s = {r[4]:.1f}/s")
    dump(f"lines stretched past {SLOW_FACTOR:.0f}x the median pace", stretched,
         lambda r: f"line {r[0]:>3}  {r[1]:>7.2f}..{r[2]:<7.2f}  {r[3]} words, {r[4]:.2f}s per word")

    issues = len(silent) + len(squeezed) + len(stretched)
    print(f"\ntotal flagged lines: {issues} of {len(segs)}")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
