"""Let the first screen drift slowly up into place while the intro plays, instead of standing
still or giving way to the waiting bar.

Asked for on Piroman (29.10.2026): "it would be nicer if the text just scrolled up slowly
until the vocal, keeping the lead-in". Every event that is on screen before the first word
and placed with \\pos gets a \\move along one shared straight path: `--px` lower at `--from`,
in its own place at `--until`. An event that appears part way (the lead-in emoji) starts
where the path is at that moment, so the row stays above its line the whole way.

Works on a finished .ass, like underline_words.py and trim_trailing_events.py; run it after
gen_ass.py. The original is kept as .bak-before-drift.

    python tools/intro_drift.py "<track>.ass" --from 5 --until 14.27 --px 120
"""
import argparse
import re
import shutil


def ass_time(s):
    h, m, sec = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(sec)


POS = re.compile(r"\\pos\(\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ass")
    ap.add_argument("--from", dest="t0", type=float, required=True,
                    help="when the drift begins, s (the end of the title card)")
    ap.add_argument("--until", type=float, required=True,
                    help="when everything is in place, s (the first word)")
    ap.add_argument("--px", type=float, default=120, help="how far below its place the text starts")
    args = ap.parse_args()

    span = args.until - args.t0
    if span <= 0:
        raise SystemExit("--until must be after --from")

    def offset(t):
        # how far below its place the text is at time t
        return args.px * min(1.0, max(0.0, (args.until - t) / span))

    lines = open(args.ass, encoding="utf-8-sig").read().split("\n")
    # the generator writes its own field order (Layer, Style, Start, End, MarginV, Text),
    # so the columns are read from the [Events] Format line rather than assumed
    fmt = next(l for l in lines if l.startswith("Format:") and "Text" in l)
    cols = [c.strip() for c in fmt[len("Format:"):].split(",")]
    ci_start, ci_end, ci_text = cols.index("Start"), cols.index("End"), cols.index("Text")
    changed = 0
    for i, line in enumerate(lines):
        if not line.startswith("Dialogue:"):
            continue
        parts = line.split(",", len(cols) - 1)
        start, end = ass_time(parts[ci_start]), ass_time(parts[ci_end])
        if start >= args.until or end <= args.t0:
            continue
        m = POS.search(parts[ci_text])
        if not m:
            continue
        x, y = m.group(1), float(m.group(2))
        # \move times are relative to the event's own start
        t1 = max(0, round((args.t0 - start) * 1000))
        t2 = max(t1 + 1, round((args.until - start) * 1000))
        y0 = y + offset(max(start, args.t0))
        parts[ci_text] = POS.sub(f"\\\\move({x},{y0:.0f},{x},{y:.0f},{t1},{t2})", parts[ci_text], count=1)
        lines[i] = ",".join(parts)
        changed += 1

    shutil.copy2(args.ass, args.ass + ".bak-before-drift")
    open(args.ass, "w", encoding="utf-8").write("\n".join(lines))
    print(f"{changed} events drift {args.px:.0f}px from {args.t0}s to {args.until}s")


if __name__ == "__main__":
    main()
