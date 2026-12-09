"""Hang the tape tear on the hardest hits instead of a clock of its own.

The shake expression is a damped ring restarted on every beat, so on its own no beat is
harder than its neighbours - the picture just vibrates evenly. Two things are built here
from the same beat grid, so the two effects cannot drift apart:

  * a boosted shake, where one beat in EVERY_NTH is thrown much further than the rest,
  * a tear gate that opens twice just after each of those beats, and never elsewhere.

Read in that order it plays as cause and effect: the deck takes a heavy knock and loses
tracking for a moment. A gate built from sines could not do this - it would wander
across the beat grid and land the failure in silence as often as on a hit.

Only beats inside a chorus qualify, since the verse is meant to stay clean.
"""
import argparse
import json
import os
import re

STRETCH = re.compile(
    r"between\(t,([\d.]+),([\d.]+)\)\*\(exp\(-11\*mod\(t-([\d.]+),([\d.]+)\)\)"
)
SPAN = re.compile(r"between\(t,([\d.]+),([\d.]+)\)")

# The ring peaks a hair after the beat; the tear follows once the knock has landed.
FIRST_HIT = (0.07, 0.14)
SECOND_HIT = (0.26, 0.32)
BOOST_HOLD = 0.34          # how long the boosted ring is allowed to run
BOOST_FACTOR = 1.9         # how much further a marked beat throws the picture
MIN_APART = 1.2            # no two failures closer than this, or they run together


def beats_from(shake_src):
    """Every beat the shake restarts on, in order, without the overlap duplicates."""
    out = []
    for lo, hi, origin, period in STRETCH.findall(shake_src):
        lo, hi, origin, period = float(lo), float(hi), float(origin), float(period)
        t = origin
        while t <= hi:
            out.append(t)
            t += period
    out.sort()
    unique = []
    for t in out:
        if not unique or t - unique[-1] > 0.2:
            unique.append(t)
    return unique


def chorus_spans(chorus_src):
    return [(float(a), float(b)) for a, b in SPAN.findall(chorus_src)]


def inside(t, spans):
    return any(a <= t <= b for a, b in spans)


def between_sum(windows):
    """An ffmpeg expression that is 1 inside any of the windows and 0 outside."""
    if not windows:
        return "0"
    return "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in windows)


def word_beats(corrections_path, wanted, beats):
    """The beat nearest each singing of one of the wanted words.

    Some words have to fail the tape whatever the counting says. Snapping to the beat
    rather than using the word's own start keeps cause and effect intact: the tear still
    follows a knock, it is just a knock that was chosen rather than counted.
    """
    data = json.load(open(os.path.expanduser(corrections_path), encoding="utf-8"))
    found = []
    for segment in data["corrected_segments"]:
        for word in segment["words"]:
            token = re.sub(r"[^a-z']", "", word["text"].lower())
            if token in wanted:
                nearest = min(beats, key=lambda b: abs(b - word["start_time"]))
                found.append((word["text"], word["start_time"], nearest))
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("assets")
    ap.add_argument("base")
    ap.add_argument("--every", type=int, default=8, help="one beat in N is a hard hit")
    ap.add_argument("--corrections", help="lyrics JSON, needed by --on-word")
    ap.add_argument("--on-word", action="append", default=[],
                    help="always fail the tape on this word, however the count falls")
    args = ap.parse_args()

    root = os.path.expanduser(args.assets)
    shake_src = open(os.path.join(root, f"{args.base} shake.txt"), encoding="utf-8").read().strip()
    chorus_src = open(os.path.join(root, f"{args.base} chorus.txt"), encoding="utf-8").read().strip()

    spans = chorus_spans(chorus_src)
    beats = beats_from(shake_src)
    in_chorus = [t for t in beats if inside(t, spans)]
    strong = in_chorus[::args.every]

    if args.on_word:
        wanted = {w.lower() for w in args.on_word}
        forced = []
        for text, sung_at, beat in word_beats(args.corrections, wanted, beats):
            print(f"  '{text}' at {sung_at:.2f}s -> beat {beat:.2f}s "
                  f"({'already hard' if beat in strong else 'added'})")
            forced.append(beat)

        # A forced beat can land next to a counted one, and two failures a fraction of a
        # second apart stop reading as two - the pair of tears each fires runs together
        # into a mess. The forced beat is the one that was asked for, so the counted
        # neighbour is the one that goes.
        kept = [t for t in strong
                if all(abs(t - f) > MIN_APART for f in forced)]
        dropped = len(strong) - len(kept)
        if dropped:
            print(f"  dropped {dropped} counted hit(s) within {MIN_APART}s of a forced one")
        strong = sorted(set(kept + forced))

    print(f"beats {len(beats)}, of them in a chorus {len(in_chorus)}, "
          f"marked hard {len(strong)}")
    if len(strong) > 1:
        gaps = [b - a for a, b in zip(strong, strong[1:])]
        print(f"hard hits every {min(gaps):.1f}-{max(gaps):.1f}s")

    boost = [(t, t + BOOST_HOLD) for t in strong]
    first = [(t + FIRST_HIT[0], t + FIRST_HIT[1]) for t in strong]
    second = [(t + SECOND_HIT[0], t + SECOND_HIT[1]) for t in strong]

    # Alternate the worn line the tear happens on, one hard hit to the next.
    high = [w for i, w in enumerate(first + second) if i % 2]

    out = {
        "shake_boosted": f"({shake_src})*(1+{BOOST_FACTOR - 1:.2f}*({between_sum(boost)}))",
        "tear_on": f"({between_sum(first)})+({between_sum(second)})",
        # The second hit of a pair throws further, so a pair reads as one failure
        # getting worse rather than as two identical blips.
        "tear_x": f"20+18*({between_sum(second)})",
        "tear_y": f"96+156*gt({between_sum(high)},0)",
    }
    for name, expr in out.items():
        path = os.path.join(root, f"{args.base} {name}.txt")
        open(path, "w", encoding="utf-8").write(expr + "\n")
        print(f"  {name}: {len(expr)} chars -> {os.path.basename(path)}")


if __name__ == "__main__":
    main()
