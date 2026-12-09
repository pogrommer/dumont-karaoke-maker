"""Find where a repeated section recurs, by matching the music rather than the words.

A chorus is the same music every time, so its harmonic fingerprint repeats even where
the vocal is buried or the words are hard to hear. This takes one occurrence as a
query - by default the first chorus, located from the aligned lines - and slides it
over the whole track, reporting every place the music matches.

The point is to give timings that were measured, not guessed, so that fixing a chorus
by hand starts from real boundaries.
"""
import argparse
import json
import os

import librosa
import numpy as np


def load_chroma(path, sr=22050, hop=512):
    y, sr = librosa.load(path, sr=sr, mono=True)
    c = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop)
    c = c / (np.linalg.norm(c, axis=0, keepdims=True) + 1e-9)
    return c, sr, hop, len(y) / sr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--query-lines", default="5-10",
                    help="segment index range of the known occurrence, inclusive")
    ap.add_argument("--peaks", type=int, default=10)
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    mix = os.path.join(track, f"{args.base} (Original).wav")
    corrections = os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json")
    segs = json.load(open(corrections, encoding="utf-8"))["corrected_segments"]

    lo, hi = (int(v) for v in args.query_lines.split("-"))
    q_start, q_end = segs[lo]["start_time"], segs[hi]["end_time"]
    print(f"query taken from lines {lo}..{hi}: {q_start:.2f}..{q_end:.2f}s "
          f"({q_end - q_start:.2f}s)")

    chroma, sr, hop, dur = load_chroma(mix)
    fps = sr / hop
    qs, qe = int(q_start * fps), int(q_end * fps)
    query = chroma[:, qs:qe]
    n = query.shape[1]
    if n < 4:
        raise SystemExit("query too short")

    # Cosine similarity of the query against every position, as a single dot product
    # per offset. Frames are already unit-norm, so the mean dot product is the score.
    total = chroma.shape[1] - n
    scores = np.empty(total, dtype=np.float32)
    for i in range(total):
        scores[i] = float(np.einsum("ij,ij->", chroma[:, i:i + n], query) / n)

    # Peak pick, keeping matches at least three quarters of a query apart.
    guard = int(n * 0.75)
    order = np.argsort(-scores)
    chosen = []
    for idx in order:
        if all(abs(idx - c) > guard for c in chosen):
            chosen.append(int(idx))
        if len(chosen) >= args.peaks:
            break
    chosen.sort()

    baseline = float(np.median(scores))
    print(f"track {dur:.1f}s, {total} positions, median similarity {baseline:.3f}\n")
    print(f"{'#':>2} {'starts':>8} {'ends':>8} {'score':>6}  nearest aligned line")
    for i, idx in enumerate(chosen, 1):
        t0 = idx / fps
        t1 = t0 + n / fps
        near = min(range(len(segs)), key=lambda j: abs(segs[j]["start_time"] - t0))
        delta = segs[near]["start_time"] - t0
        print(f"{i:>2} {t0:>8.2f} {t1:>8.2f} {scores[idx]:>6.3f}  "
              f"line {near} at {segs[near]['start_time']:.2f} ({delta:+.2f}s)")

    strong = [c for c in chosen if scores[c] > baseline + 0.5 * (scores[chosen[0]] - baseline)]
    print(f"\nlikely occurrences ({len(strong)}): "
          + ", ".join(f"{c/fps:.2f}s" for c in strong))


if __name__ == "__main__":
    main()
