"""Read the reviewer's verdicts and work out what the timings actually need.

Two things matter for choosing a repair. Where the bad words sit inside a line tells
whether the line's onset is wrong or its interior drifted; and how far apart the
confirmed-good words are tells whether they can be used as anchors to re-align the
spans between them.
"""
import collections
import json
import os
import sys

marks_path = os.path.expanduser(sys.argv[1])
base = sys.argv[2]
corrections = os.path.expanduser(
    f"~/karaoke-gen/output/{base}/lyrics/{base} (Lyrics Corrections).json")

marks = json.load(open(marks_path, encoding="utf-8"))["marks"]
segs = json.load(open(corrections, encoding="utf-8"))["corrected_segments"]

verdict = {}
for key, value in marks.items():
    if not key.startswith("W"):
        continue
    li, wi = (int(v) for v in key[1:].split("."))
    verdict[(li, wi)] = value

print(f"{len(segs)} lines, {sum(len(s['words']) for s in segs)} words, "
      f"{len(verdict)} judged")

# Where do bad words sit inside their line?
pos_bucket = collections.Counter()
for (li, wi), v in verdict.items():
    n = len(segs[li]["words"])
    if v == "hit" or n < 2:
        continue
    frac = wi / (n - 1)
    pos_bucket["first" if wi == 0 else "last" if wi == n - 1 else
                "early" if frac < 0.4 else "late" if frac > 0.6 else "middle"] += 1
print("\nbad words by position in the line:")
for k in ("first", "early", "middle", "late", "last"):
    print(f"  {k:>7}: {pos_bucket[k]}")

first_bad = sum(1 for (li, wi), v in verdict.items() if wi == 0 and v != "hit")
print(f"\nlines whose first word is wrong: {first_bad} of {len(segs)}")

# Per line
print(f"\n{'line':>4} {'start':>8} {'hit':>4} {'part':>5} {'miss':>5}  bad word indexes")
fully_bad = []
for li, s in enumerate(segs):
    n = len(s["words"])
    c = collections.Counter(verdict.get((li, w), "?") for w in range(n))
    bad = [w for w in range(n) if verdict.get((li, w)) in ("part", "miss")]
    if c["miss"] == n:
        fully_bad.append(li)
    if bad:
        print(f"{li:>4} {s['start_time']:>8.2f} {c['hit']:>4} {c['part']:>5} {c['miss']:>5}  {bad}")

print(f"\nlines where every word missed: {fully_bad}")

# Anchors: words confirmed good, in time order
anchors = []
for li, s in enumerate(segs):
    for wi, w in enumerate(s["words"]):
        if verdict.get((li, wi)) == "hit":
            anchors.append((w["start_time"], w["end_time"], li, wi))
anchors.sort()
print(f"\nconfirmed-good anchors: {len(anchors)}")
if anchors:
    gaps = [anchors[i + 1][0] - anchors[i][1] for i in range(len(anchors) - 1)]
    gaps_sorted = sorted(gaps, reverse=True)
    print(f"  largest gaps between them: {[round(g,1) for g in gaps_sorted[:8]]}")
    print(f"  first anchor at {anchors[0][0]:.2f}s, last at {anchors[-1][1]:.2f}s")
    big = [(round(anchors[i][1], 2), round(anchors[i + 1][0], 2))
           for i, g in enumerate(gaps) if g > 8]
    print(f"  stretches longer than 8s with no anchor: {big}")
