"""Drop subtitle events that begin after the singing has finished.

The section detector treats the run-out after the last line as another instrumental
stretch and gives it a lead-in: a sliding bar and a countdown from eleven, counting
towards a line that never comes. On screen it reads as a fault, and it occupies exactly
the stretch the closing card is supposed to arrive in.

Nothing before the cut is touched, so the intro countdown - which does count into a real
first line - stays as it is.
"""
import argparse
import os
import shutil


def seconds(stamp):
    h, m, s = stamp.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ass")
    ap.add_argument("--after", type=float, required=True,
                    help="drop events starting at or after this time")
    args = ap.parse_args()

    path = os.path.expanduser(args.ass)
    backup = path + ".bak-before-trim"
    if not os.path.exists(backup):
        shutil.copy2(path, backup)

    kept, dropped = [], 0
    for raw in open(path, encoding="utf-8-sig"):
        if raw.startswith("Dialogue:"):
            fields = raw[len("Dialogue:"):].strip().split(",", 5)
            if seconds(fields[2]) >= args.after:
                dropped += 1
                continue
        kept.append(raw)

    with open(path, "w", encoding="utf-8-sig") as fh:
        fh.writelines(kept)
    print(f"убрано событий после {args.after}s: {dropped}")


if __name__ == "__main__":
    main()
