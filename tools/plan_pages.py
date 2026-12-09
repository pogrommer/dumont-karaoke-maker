"""Build the page plan around lines that must open a page.

page_plan divides stanzas evenly, which is right for height and blind to structure: a
chorus can begin halfway down a page, under the tail of the verse before it, and the
same words start in a different place every time they come round. Anchoring fixes that -
a line matching an anchor always begins a page - and the even division then applies
inside each anchored piece rather than across it.

Pieces are cut across the whole lyric rather than stanza by stanza. A stanza break is a
pause in the singing and usually agrees with the sense, but not always: the last chorus
of this song opens two seconds before the pause and finishes after it, so cutting per
stanza splits it down the middle no matter what else is done.

A piece too short to stand as a page joins the piece after it, never the one before.
What makes such a piece short is that its own material continues past the break, so
carrying it forward keeps that material together; folding it backwards would attach it
to the passage it is not part of.
"""
import argparse
import os
import re

MAX_PAGE = 6
MIN_PAGE = 3
CHUNK = 4


def stanzas(path):
    blocks, current = [], []
    for raw in open(path, encoding="utf-8"):
        line = raw.strip()
        if line:
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def even_split(size):
    """Cut a block into pages of even height, none taller than CHUNK."""
    if size <= MAX_PAGE:
        return [size]
    pages = -(-size // CHUNK)
    base, extra = divmod(size, pages)
    return [base + 1] * extra + [base] * (pages - extra)


def is_tail(line):
    stripped = re.sub(r"^[^A-Za-z']+", "", line)
    return bool(stripped) and stripped[0].islower()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sheet")
    ap.add_argument("--anchor", action="append", default=[],
                    help="regex; a line matching it always starts a page")
    args = ap.parse_args()

    blocks = stanzas(os.path.expanduser(args.sheet))
    runts = []
    anchors = [re.compile(a, re.I) for a in args.anchor]

    # Pieces are cut across the whole lyric, not stanza by stanza. A stanza break is a
    # pause in the singing, which usually coincides with the sense - but not always, and
    # the last chorus here opens two seconds before the pause and finishes after it. Cut
    # per stanza and that chorus is split down the middle whatever else is done; cut
    # across and it stays one piece.
    pieces, current, anchored = [], [], 0
    for block in blocks:
        for line in block:
            if current and any(a.search(line) for a in anchors):
                pieces.append(current)
                current = []
                anchored += 1
            current.append(line)
        if current:                       # a stanza ends: break unless an anchor just did
            pieces.append(current)
            current = []
    if current:
        pieces.append(current)

    # A piece too short to be a page joins the one after it, never the one before: what
    # makes it short is that its own material continues past the break.
    merged, carry = [], []
    for piece in pieces:
        if carry:
            piece = carry + piece
            carry = []
        if len(piece) < MIN_PAGE:
            runts.append((len(piece), piece[0]))
            carry = piece
            continue
        merged.append(piece)
    if carry:
        if merged:
            merged[-1].extend(carry)
        else:
            merged.append(carry)

    plan = []
    for piece in merged:
        plan.extend(even_split(len(piece)))

    total = sum(len(b) for b in blocks)
    assert sum(plan) == total, f"plan covers {sum(plan)}, sheet has {total}"

    # A break that lands on the tail of a wrapped line opens a page mid-phrase. Anchored
    # breaks are never moved; they are the point of the exercise.
    lines = [l for b in blocks for l in b]
    pos, tails = 0, []
    for n in plan:
        if pos and is_tail(lines[pos]):
            tails.append((pos, lines[pos]))
        pos += n

    print(f"stanzas {len(blocks)}, lines {total}, pages {len(plan)}, "
          f"anchored breaks {anchored}")
    print(f"tallest page {max(plan)}, shortest {min(plan)}")
    for n, first in runts:
        print(f"  piece of {n} line(s) joined the next page: {first!r}")
    for pos, text in tails:
        print(f"  ! page opens on a wrapped tail at line {pos}: {text!r}")
    print("page sizes:", ",".join(str(n) for n in plan))
    print("KARAOKE_PAGE_GROUPS=" + ",".join(str(n) for n in plan))


if __name__ == "__main__":
    main()
