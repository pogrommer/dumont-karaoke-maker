"""Judge two alignments against the words a human confirmed.

The reviewer's greens are the only ground truth available, so the useful question is
which alignment puts those same words closer to where they were confirmed. Marks were
made on the sheet without the backing shouts; the other alignment has them, which
shifts line numbering, so lines are matched by their text in order.
"""
import json
import os
import re
import sys

import numpy as np


def norm(s):
    return re.sub(r"[^a-z ]", "", s.lower()).strip()


def load(path):
    return json.load(open(os.path.expanduser(path), encoding="utf-8"))["corrected_segments"]


def map_lines(reviewed, other):
    """Line index in `reviewed` -> line index in `other`, matching text in order."""
    out, j = {}, 0
    for i, s in enumerate(reviewed):
        target = norm(s["text"])
        k = j
        while k < len(other) and norm(other[k]["text"]) != target:
            k += 1
        if k < len(other):
            out[i] = k
            j = k + 1
    return out


def main():
    base = sys.argv[1]
    marks_path = sys.argv[2]
    reviewed_path = os.path.expanduser(
        f"~/karaoke-gen/output/{base}/lyrics/{base} (Lyrics Corrections).json")
    other_path = sys.argv[3]

    reviewed = load(reviewed_path)
    other = load(other_path)
    marks = json.load(open(os.path.expanduser(marks_path), encoding="utf-8"))["marks"]

    good = []
    for key, value in marks.items():
        if key.startswith("W") and value == "hit":
            li, wi = (int(v) for v in key[1:].split("."))
            good.append((li, wi))
    print(f"reviewed sheet: {len(reviewed)} lines; other: {len(other)} lines")
    print(f"confirmed words: {len(good)}")

    mapping = map_lines(reviewed, other)
    print(f"lines matched by text: {len(mapping)} of {len(reviewed)}")

    diffs, missing = [], 0
    for li, wi in good:
        if li not in mapping:
            missing += 1
            continue
        a = reviewed[li]["words"]
        b = other[mapping[li]]["words"]
        if wi >= len(a) or wi >= len(b):
            missing += 1
            continue
        if norm(a[wi]["text"]) != norm(b[wi]["text"]):
            missing += 1
            continue
        diffs.append(abs(a[wi]["start_time"] - b[wi]["start_time"]))

    if not diffs:
        print("no comparable words")
        return
    d = np.array(diffs)
    print(f"\ncompared {len(d)} confirmed words ({missing} could not be matched)")
    print(f"  median difference : {np.median(d):.3f}s")
    print(f"  mean              : {d.mean():.3f}s")
    for t in (0.05, 0.10, 0.20, 0.50, 1.0):
        print(f"  within {t:>4.2f}s      : {100*(d <= t).mean():5.1f}%")
    print(f"  worst             : {d.max():.2f}s")


if __name__ == "__main__":
    main()
