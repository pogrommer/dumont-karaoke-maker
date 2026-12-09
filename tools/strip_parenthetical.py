"""Drop lines that are wholly parenthetical from a reference sheet.

Backing shouts written in brackets are sung underneath the lead rather than instead
of it. Displaying them costs a page line and, worse, forces the aligner to find them
as separate material in the audio - which is exactly where it fails. Removing them
keeps the sheet describing the lead vocal only. Blank-line stanza structure is kept
so the page planner still sees the same blocks.
"""
import os
import re
import sys

src = os.path.expanduser(sys.argv[1])
dst = os.path.expanduser(sys.argv[2])

kept, dropped = [], 0
for raw in open(src, encoding="utf-8"):
    line = raw.rstrip("\n")
    stripped = line.strip()
    if stripped and re.fullmatch(r"\(.*\)", stripped):
        dropped += 1
        continue
    kept.append(line)

# collapse any doubled blank lines left behind
out, prev_blank = [], False
for line in kept:
    blank = not line.strip()
    if blank and prev_blank:
        continue
    out.append(line)
    prev_blank = blank
while out and not out[0].strip():
    out.pop(0)
while out and not out[-1].strip():
    out.pop()

with open(dst, "w", encoding="utf-8") as fh:
    fh.write("\n".join(out) + "\n")

non_blank = sum(1 for l in out if l.strip())
print(f"dropped {dropped} bracketed lines")
print(f"kept {non_blank} lines in {sum(1 for i, l in enumerate(out) if not l.strip()) + 1} stanzas")
print(f"written: {dst}")
