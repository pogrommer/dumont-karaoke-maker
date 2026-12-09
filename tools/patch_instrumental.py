"""Swap a leaky instrumental for a cleaner one, only on the lines marked in the timing tool.

A karaoke separator (becruily, aufr33) takes out the lead and leaves backing and doubled
voices in the instrumental, which is what a track wants most of the time and wrong in a
chorus where the doubles carry the words. A plain separator (BS-Roformer, inst v2) removes
every voice. This keeps the first file everywhere and takes the second inside the marked
lines: the windows are the lines' own timings plus a pad, neighbours closer than
--merge-gap become one window so the sound does not flip back and forth, and the seams are
linear crossfades, because both files carry the same instruments in phase.

Marks come from `timing marks.json` in the track folder ("save marks" in the tool). Any
mark on a line counts, and a word mark outside a marked line counts as that word's span.
Outside the windows the output is bit-identical to --leaky.

--keep-from with --keep takes a third file on the given stretches, over everything else:
a karaoke model that holds a crowd or a choir better than --leaky does. Its level is fitted
to --leaky, since the separator peak-normalises each output.

Run without --apply to see the windows and how well the two files meet at each seam.
"""
import argparse
import json
import os
import subprocess

import numpy as np

SR = 44100


def decode(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    return np.frombuffer(raw, dtype=np.float32).astype(np.float64).reshape(-1, 2)


def rms_db(x):
    return 10 * np.log10(np.mean(x ** 2) + 1e-12)


def windows(segs, marks, before, after, merge_gap):
    spans = []
    for i, seg in enumerate(segs):
        words = seg["words"]
        if f"L{i}" in marks:
            spans.append((words[0]["start_time"], words[-1]["end_time"]))
            continue
        for j, w in enumerate(words):
            if f"W{i}.{j}" in marks:
                spans.append((w["start_time"], w["end_time"]))
    merged = []
    for a, b in sorted(spans):
        if merged and a - merged[-1][1] < merge_gap:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(max(0.0, a - before), b + after) for a, b in merged]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base", help="track name")
    ap.add_argument("--leaky", required=True, help="the instrumental to keep, within the track dir")
    ap.add_argument("--clean", required=True, help="the cleaner one, within the track dir")
    ap.add_argument("--out", help="filename within the track dir")
    ap.add_argument("--marks", default="timing marks.json")
    ap.add_argument("--before", type=float, default=0.15, help="pad before a line, seconds")
    ap.add_argument("--after", type=float, default=0.35, help="pad after a line: the voice's tail")
    ap.add_argument("--fade", type=float, default=0.08, help="crossfade length, seconds")
    ap.add_argument("--merge-gap", type=float, default=1.5)
    ap.add_argument("--keep-from", help="third instrumental, within the track dir")
    ap.add_argument("--keep", help="stretches for --keep-from, e.g. 175.4-177.5,180.25-182.45")
    ap.add_argument("--keep-fit", help="voiceless stretch a-b to fit the level of --keep-from on; "
                                       "needed when that file still holds voices, like the mix")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    marks = json.load(open(os.path.join(track, args.marks), encoding="utf-8"))["marks"]
    segs = json.load(open(os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json"),
                          encoding="utf-8"))["corrected_segments"]
    a = decode(os.path.join(track, args.leaky))
    b = decode(os.path.join(track, args.clean))
    n = min(len(a), len(b))
    if len(a) != len(b):
        print(f"длины разные: {len(a)} и {len(b)}, беру {n}")

    gate = np.zeros(n)
    fade = int(args.fade * SR)
    ramp = np.linspace(0, 1, fade)
    wins = windows(segs, marks, args.before, args.after, args.merge_gap)
    for s, e in wins:
        i, j = int(s * SR), min(n, int(e * SR))
        gate[i:j] = 1
        gate[i:i + fade] = ramp
        gate[j - fade:j] = ramp[::-1]
        side = int(0.25 * SR)
        for name, c in (("вход", i), ("выход", j)):
            outer = slice(c - side, c) if name == "вход" else slice(c, c + side)
            print(f"{s:7.2f}-{e:7.2f} {name:5} разница уровней снаружи шва "
                  f"{rms_db(b[outer]) - rms_db(a[outer]):+5.1f} dB, корреляция "
                  f"{np.corrcoef(a[outer].ravel(), b[outer].ravel())[0, 1]:.3f}")
    keep_gate = np.zeros(n)
    c = None
    if args.keep_from:
        c = decode(os.path.join(track, args.keep_from))[:n]
        fit = slice(None)
        if args.keep_fit:
            s, e = (float(v) for v in args.keep_fit.split("-"))
            fit = slice(int(s * SR), int(e * SR))
        gain = (a[:n][fit] * c[fit]).sum() / (c[fit] ** 2).sum()
        print(f"уровень --keep-from {20 * np.log10(gain):+.2f} dB")
        c = c * gain
        for part in args.keep.split(","):
            s, e = (float(v) for v in part.split("-"))
            i, j = int(s * SR), int(e * SR)
            keep_gate[i:j] = 1
            keep_gate[i:i + fade] = ramp
            keep_gate[j - fade:j] = ramp[::-1]
        gate = gate * (1 - keep_gate)
    print(f"окон {len(wins)}, всего {gate.astype(bool).sum() / SR:.1f} с из {n / SR:.1f}")
    if not args.apply:
        return

    out = a[:n] * (1 - gate[:, None] - keep_gate[:, None]) + b[:n] * gate[:, None]
    if c is not None:
        out = out + c * keep_gate[:, None]
    print(f"пик {np.abs(out).max():.3f}")
    path = os.path.join(track, args.out)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f64le", "-ar", str(SR), "-ac", "2",
                    "-i", "-", "-c:a", "flac", "-sample_fmt", "s16", path],
                   input=np.clip(out, -1, 1).astype("<f8").tobytes(), check=True)
    print("записано:", path)


if __name__ == "__main__":
    main()
