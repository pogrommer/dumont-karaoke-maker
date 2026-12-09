"""Derive a page plan from a reference lyric sheet.

Pages follow the sheet's own stanza breaks, with two adjustments:
  - a stanza of SPLIT_AT lines or more is cut into pages of even height, since that
    many at once is more than the screen holds; six is the tallest page this track
    has been shown at, so seven is where cutting starts
  - a stanza shorter than MIN_PAGE is folded into the stanza that follows it,
    because a page holding one or two lines flashes past with the screen mostly
    empty
"""
import os
import sys

SPLIT_AT = 7
CHUNK = 4
MIN_PAGE = 3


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


def plan_for(size):
    """Cut a long stanza into pages of even height.

    Taking CHUNK lines at a time leaves the remainder on the last page, so a stanza of
    fourteen ends 4,4,4,2 - and a page of two flashes past almost empty, the very thing
    merge_runts exists to prevent. Choosing the page count first and spreading the lines
    across it gives 4,4,3,3 instead: no page over CHUNK, and none left short.
    """
    if size < SPLIT_AT:
        return [size]
    pages = -(-size // CHUNK)
    base, extra = divmod(size, pages)
    return [base + 1] * extra + [base] * (pages - extra)


def merge_runts(sizes):
    """Fold a too-short stanza into the next one; if it is last, into the previous."""
    out, carry, notes = [], 0, []
    for size in sizes:
        combined = size + carry
        if combined < MIN_PAGE:
            carry = combined
            notes.append(f"held {size} back")
            continue
        if carry:
            notes.append(f"merged {carry} into the next {size}")
        out.append(combined)
        carry = 0
    if carry:
        if out:
            out[-1] += carry
            notes.append(f"merged trailing {carry} into the previous page")
        else:
            out.append(carry)
    return out, notes


def main():
    path = os.path.expanduser(sys.argv[1])
    blocks = stanzas(path)
    raw_sizes = [len(b) for b in blocks]
    merged, notes = merge_runts(raw_sizes)
    for n in notes:
        print(f"  note: {n}")
    if notes:
        print()

    plan = []
    print(f"{'stanza':>6} {'lines':>5}  -> pages")
    for i, size in enumerate(merged, 1):
        p = plan_for(size)
        plan.extend(p)
        note = "  (split)" if len(p) > 1 else ""
        print(f"{i:>6} {size:>5}  -> {p}{note}")
    total_lines = sum(raw_sizes)
    print()
    print(f"stanzas: {len(blocks)}, lines: {total_lines}, pages: {len(plan)}")
    assert sum(plan) == total_lines, "plan does not cover every line"
    print("page sizes:", ",".join(str(n) for n in plan))
    print()
    print("KARAOKE_PAGE_GROUPS=" + ",".join(str(n) for n in plan))


if __name__ == "__main__":
    main()
