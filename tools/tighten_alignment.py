"""Pull over-stretched lines onto the part of their span where the voice actually is.

Forced alignment fills the time it is given. When a line sits between two neighbours
with a long instrumental gap in between, its words get spread across the whole gap,
so the highlight crawls while nothing is being sung. The words themselves are placed
in the right order - only the span is wrong.

This pass measures the isolated vocal inside each over-long line, finds the stretch
where the singing really happens, and rescales that line's words into it. It touches
nothing else: lines within a normal pace are left alone, and a line is never moved
outside its own original span or across a neighbour.
"""
import argparse
import json
import os
import subprocess

import numpy as np

SR = 16000
WINDOW = 0.1
SILENCE_DB = -45.0
SLOW_FACTOR = 3.0
MIN_RUN = 0.4          # ignore voiced flickers shorter than this
DOMINANCE = 0.5        # the chosen run must hold this share of the span's voiced time


def envelope(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1",
         "-ar", str(SR), "-"], check=True, stdout=subprocess.PIPE).stdout
    x = np.frombuffer(raw, dtype=np.float32)
    step = int(WINDOW * SR)
    n = len(x) // step
    rms = np.sqrt((x[: n * step].reshape(n, step).astype(np.float64) ** 2).mean(axis=1) + 1e-12)
    return 20 * np.log10(rms)


def voiced_runs(mask, a, b):
    lo, hi = int(a / WINDOW), int(b / WINDOW)
    runs, start = [], None
    for i in range(lo, min(hi, len(mask))):
        if mask[i] and start is None:
            start = i
        elif not mask[i] and start is not None:
            runs.append((start * WINDOW, i * WINDOW))
            start = None
    if start is not None:
        runs.append((start * WINDOW, min(hi, len(mask)) * WINDOW))
    return [r for r in runs if r[1] - r[0] >= MIN_RUN]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--corrections", required=True)
    ap.add_argument("--out")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    stems = os.path.join(track, "stems")
    vocals = os.path.join(stems, next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n))
    path = os.path.expanduser(args.corrections)
    out = os.path.expanduser(args.out or args.corrections)

    data = json.load(open(path, encoding="utf-8"))
    segs = data["corrected_segments"]
    mask = envelope(vocals) > SILENCE_DB

    spw = [(s["end_time"] - s["start_time"]) / max(1, len(s["words"])) for s in segs]
    median = float(np.median(spw))
    limit = median * SLOW_FACTOR
    print(f"median {median:.2f}s per word; tightening anything past {limit:.2f}")

    changed = 0
    for i, s in enumerate(segs):
        words = s["words"]
        a, b = s["start_time"], s["end_time"]
        if not words or (b - a) / len(words) <= limit:
            continue

        runs = voiced_runs(mask, a, b)
        if not runs:
            print(f"  line {i:>3}: no voiced stretch inside {a:.2f}..{b:.2f}, left alone")
            continue
        total = sum(e - st for st, e in runs)
        st, en = max(runs, key=lambda r: r[1] - r[0])
        if (en - st) < DOMINANCE * total:
            print(f"  line {i:>3}: voice split across {len(runs)} stretches, left alone")
            continue

        # Rescale the words into the voiced stretch, keeping their relative shape.
        old_span = max(b - a, 1e-6)
        new_span = max(en - st, 1e-6)
        prev_end = None
        for w in words:
            for key, target in (("start_time", "start_time"), ("end_time", "end_time")):
                rel = (w[key] - a) / old_span
                w[key] = round(st + rel * new_span, 3)
            if prev_end is not None and w["start_time"] < prev_end:
                w["start_time"] = prev_end
            if w["end_time"] < w["start_time"]:
                w["end_time"] = w["start_time"]
            prev_end = w["end_time"]

        s["start_time"] = words[0]["start_time"]
        s["end_time"] = words[-1]["end_time"]
        print(f"  line {i:>3}: {a:.2f}..{b:.2f} ({old_span:.2f}s) -> "
              f"{s['start_time']:.2f}..{s['end_time']:.2f} ({new_span:.2f}s)")
        changed += 1

    # Never let a tightened line run into the next one.
    for i in range(len(segs) - 1):
        if segs[i]["end_time"] > segs[i + 1]["start_time"]:
            segs[i]["end_time"] = segs[i + 1]["start_time"]
            if segs[i]["words"]:
                segs[i]["words"][-1]["end_time"] = segs[i]["end_time"]

    data["resized_segments"] = json.loads(json.dumps(segs))
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    print(f"\ntightened {changed} lines; written {out}")


if __name__ == "__main__":
    main()
