"""Refuse to build a track that still has unfinished lines in it.

The tool lets a line exist before its words do - that is the point of creating one from a
selection and typing into it afterwards. What must not happen is that state reaching a
render, where an empty line silently swallows its span or a leftover placeholder burns in
looking like a lyric.

Exit code is non-zero when anything is unfinished, so a build script can simply stop.
"""
import argparse
import json
import os
import re
import sys

PLACEHOLDERS = re.compile(r"^(новая строка|new line|todo|\.\.\.|…)$", re.I)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    args = ap.parse_args()

    path = os.path.expanduser(
        f"~/karaoke-gen/output/{args.base}/lyrics/{args.base} (Lyrics Corrections).json")
    segs = json.load(open(path, encoding="utf-8"))["corrected_segments"]

    empty, placeholder, zero, backwards, mismatched = [], [], [], [], []
    for i, seg in enumerate(segs):
        text = (seg.get("text") or "").strip()
        if not text:
            empty.append(i)
        elif PLACEHOLDERS.match(text):
            placeholder.append(i)
        if seg["end_time"] - seg["start_time"] < 0.05:
            zero.append(i)
        if seg["end_time"] < seg["start_time"]:
            backwards.append(i)
        joined = " ".join((w.get("text") or "").strip() for w in seg["words"]).strip()
        for word in seg["words"]:
            token = (word.get("text") or "").strip()
            if not token:
                empty.append(i)
                break
            if PLACEHOLDERS.match(token):
                placeholder.append(i)
                break
        if text and joined and text != joined:
            mismatched.append(i)

    print(f"строк: {len(segs)}")
    trouble = 0
    for label, rows in (("без текста", empty), ("с текстом-заглушкой", placeholder),
                        ("нулевой длины", zero), ("конец раньше начала", backwards),
                        ("текст строки расходится с токенами", mismatched)):
        if rows:
            trouble += len(rows)
            shown = ", ".join(str(i) for i in sorted(set(rows))[:12])
            print(f"  {label}: {len(set(rows))} — строки {shown}")
    if not trouble:
        print("готово к сборке: пустых, заглушек и нулевых строк нет")
        return 0
    print("\nсобирать нельзя, пока это не поправлено")
    return 1


if __name__ == "__main__":
    sys.exit(main())
