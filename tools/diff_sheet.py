"""Check the words in the project against the reference sheet, in order.

Lines get re-wrapped for the screen, so line numbers no longer match the sheet. The
word sequence should still be identical - that is the thing worth checking, and a
mismatch here means the pipeline dropped or duplicated something.
"""
import difflib
import json
import os
import re
import sys

base = sys.argv[1]
sheet_path = os.path.expanduser(sys.argv[2])
out_path = os.path.expanduser(sys.argv[3])

track = os.path.expanduser(f"~/karaoke-gen/output/{base}")
corrections = os.path.join(track, "lyrics", f"{base} (Lyrics Corrections).json")
segs = json.load(open(corrections, encoding="utf-8"))["corrected_segments"]


def norm(w):
    return re.sub(r"[^a-z']", "", w.lower().replace("’", "'"))


sheet_lines = [l.strip() for l in open(sheet_path, encoding="utf-8") if l.strip()]
sheet_words = [w for line in sheet_lines for w in line.split()]
proj_words = [w["text"] for s in segs for w in s["words"]]

print(f"sheet   : {len(sheet_lines)} lines, {len(sheet_words)} words")
print(f"project : {len(segs)} display lines, {len(proj_words)} words")

a = [norm(w) for w in sheet_words]
b = [norm(w) for w in proj_words]
sm = difflib.SequenceMatcher(None, a, b, autojunk=False)

problems = 0
for tag, i1, i2, j1, j2 in sm.get_opcodes():
    if tag == "equal":
        continue
    problems += 1
    if tag == "delete":
        print(f"  MISSING from the project at sheet word {i1}: {sheet_words[i1:i2]}")
    elif tag == "insert":
        print(f"  EXTRA in the project at word {j1}: {proj_words[j1:j2]}")
    else:
        print(f"  CHANGED at sheet word {i1}: {sheet_words[i1:i2]} -> {proj_words[j1:j2]}")

print(f"\ndifferences: {problems}")

with open(out_path, "w", encoding="utf-8") as fh:
    fh.write(f"{base}\nwhat the karaoke will show, line by line\n")
    fh.write(f"{len(segs)} lines, {len(proj_words)} words\n\n")
    for i, s in enumerate(segs):
        fh.write(f"{i:>3}  {s['start_time']:>7.2f}..{s['end_time']:<7.2f}  {s['text']}\n")
print("written:", out_path)
