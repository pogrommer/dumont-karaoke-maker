"""Find every place a short vocal phrase recurs, using one occurrence as the template.

Written for the backing shouts. They are the same utterance each time, delivered the
same way, so matching them by timbre in the isolated vocal is a far stronger signal
than matching a chorus by harmony - which is why the earlier chorus search came out
mushy and this does not.

MFCCs describe timbre and ignore pitch drift, and a short hop keeps the time
resolution fine enough to cut on. Scores are reported against the track's own
background so a weak match cannot masquerade as a find.
"""
import argparse
import json
import os
import re
import subprocess

import librosa
import numpy as np

SR = 22050
HOP = 256


def load(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def features(y):
    m = librosa.feature.mfcc(y=y, sr=SR, n_mfcc=20, hop_length=HOP)
    m = (m - m.mean(axis=1, keepdims=True)) / (m.std(axis=1, keepdims=True) + 1e-9)
    return m / (np.linalg.norm(m, axis=0, keepdims=True) + 1e-9)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--corrections", help="used to locate a template occurrence")
    ap.add_argument("--query", help="explicit template span, e.g. 46.0-48.4")
    ap.add_argument("--peaks", type=int, default=16)
    ap.add_argument("--min-score", type=float, default=None)
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    stems = os.path.join(track, "stems")
    vocals = os.path.join(stems, next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n))

    if args.query:
        q0, q1 = (float(v) for v in args.query.split("-"))
        label = "given span"
    else:
        corrections = os.path.expanduser(
            args.corrections or os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json"))
        segs = json.load(open(corrections, encoding="utf-8"))["corrected_segments"]
        bracketed = [s for s in segs if re.fullmatch(r"\(.*\)", s["text"].strip())]
        if not bracketed:
            raise SystemExit("no bracketed line to use as a template; pass --query")
        q0, q1 = bracketed[0]["start_time"], bracketed[0]["end_time"]
        label = f"first bracketed line of {len(bracketed)} in the sheet"

    print(f"template {q0:.2f}..{q1:.2f}s ({q1-q0:.2f}s) — {label}")

    y = load(vocals)
    feats = features(y)
    qs, qe = int(q0 * SR / HOP), int(q1 * SR / HOP)
    query = feats[:, qs:qe]
    n = query.shape[1]
    if n < 8:
        raise SystemExit("template too short")

    total = feats.shape[1] - n
    scores = np.empty(total, dtype=np.float32)
    for i in range(total):
        scores[i] = float(np.einsum("ij,ij->", feats[:, i:i + n], query) / n)

    med = float(np.median(scores))
    sd = float(scores.std())
    peak = float(scores.max())
    print(f"background {med:+.3f} ± {sd:.3f}, best {peak:+.3f} "
          f"({(peak-med)/sd:.1f} sigma above background)")

    cutoff = args.min_score if args.min_score is not None else med + 4 * sd
    guard = int(n * 0.8)
    order = np.argsort(-scores)
    chosen = []
    for idx in order:
        if scores[idx] < cutoff:
            break
        if all(abs(idx - c) > guard for c in chosen):
            chosen.append(int(idx))
        if len(chosen) >= args.peaks:
            break
    chosen.sort()

    print(f"\ncutoff {cutoff:+.3f} ({(cutoff-med)/sd:.1f} sigma) — {len(chosen)} occurrences\n")
    print(f"{'#':>2} {'from':>8} {'to':>8} {'score':>7} {'sigma':>6}")
    spans = []
    for i, idx in enumerate(chosen, 1):
        t0, t1 = idx * HOP / SR, (idx + n) * HOP / SR
        spans.append((round(t0, 2), round(t1, 2)))
        print(f"{i:>2} {t0:>8.2f} {t1:>8.2f} {scores[idx]:>7.3f} {(scores[idx]-med)/sd:>6.1f}")

    print("\nspans: " + " ".join(f"{a}-{b}" for a, b in spans))


if __name__ == "__main__":
    main()
