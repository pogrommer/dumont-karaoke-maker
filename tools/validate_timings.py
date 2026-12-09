"""Sanity-check word and segment timings before a render.

Catches the failure modes that only show up as a highlight jumping to the wrong
word once the video is watched: impossibly short words, segments that overlap,
and words whose order got scrambled.
"""
import json
import sys

# A flat minimum flags every short function word ("во", "на", "и") and hides the
# real faults. What matters is duration relative to how much word there is to sing:
# a six-letter word taking 0.13s is a mis-snapped onset, two letters taking 0.14s
# is just fast delivery.
SECONDS_PER_CHAR = 0.045
FLOOR_SECONDS = 0.05
MIN_SEGMENT_GAP = 0.0


def min_plausible(text):
    letters = sum(1 for c in text if c.isalpha())
    return max(FLOOR_SECONDS, SECONDS_PER_CHAR * letters)


def check(path, label):
    with open(path, encoding="utf-8") as fh:
        segs = json.load(fh)["corrected_segments"]

    short, overlaps, disordered, negative = [], [], [], []

    for i, s in enumerate(segs):
        words = [w for w in (s.get("words") or []) if w["text"].strip(" -–—,.!?")]
        prev_end = None
        for w in words:
            d = w["end_time"] - w["start_time"]
            if d < 0:
                negative.append((i, w["text"], d))
            elif d < min_plausible(w["text"]):
                short.append((i, w["start_time"], d, w["text"], s["text"]))
            if prev_end is not None and w["start_time"] < prev_end - 1e-6:
                disordered.append((i, w["text"], prev_end, w["start_time"]))
            prev_end = w["end_time"]

    for i in range(len(segs) - 1):
        gap = segs[i + 1]["start_time"] - segs[i]["end_time"]
        if gap < MIN_SEGMENT_GAP:
            overlaps.append((i, segs[i]["end_time"], segs[i + 1]["start_time"], gap))

    print(f"=== {label}")
    print(f"  segments {len(segs)}")
    print(f"  implausibly short words         : {len(short)}")
    for i, t, d, w, text in short:
        print(f"      seg {i:>2} at {t:>7.2f}  {d:.2f}s  '{w}'  in '{text[:28]}'")
    print(f"  overlapping segments            : {len(overlaps)}")
    for i, e, s2, g in overlaps:
        print(f"      seg {i:>2} ends {e:.2f}, seg {i+1:>2} starts {s2:.2f}  ({g:+.2f})")
    print(f"  out-of-order words              : {len(disordered)}")
    for i, w, pe, ws in disordered:
        print(f"      seg {i:>2} '{w}' starts {ws:.2f} before previous ends {pe:.2f}")
    print(f"  negative-length words           : {len(negative)}")
    for i, w, d in negative:
        print(f"      seg {i:>2} '{w}' {d:.2f}s")
    print()
    return len(short) + len(overlaps) + len(disordered) + len(negative)


if __name__ == "__main__":
    total = 0
    for arg in sys.argv[1:]:
        path, _, label = arg.partition("=")
        total += check(path, label or path)
    print(f"total issues: {total}")
