"""Turn a raw lyric sheet into the one the karaoke build should use.

Three passes, each with a reason:

  drop bracketed lines   Backing shouts written in brackets sound underneath the lead
                         rather than instead of it. On screen they cost a line; for
                         forced alignment they are material the aligner cannot find
                         separately, which is where it derails.

  drop chosen stanzas    Intro shouts and the like, named explicitly by index so the
                         decision is visible in the command rather than guessed at.

  split doubled stanzas  A stanza whose second half repeats its first is a chorus sung
                         twice. Splitting it at the midpoint turns one crowded page
                         into two that mirror each other.

Blank lines separate stanzas and drive the page planner, so they are preserved.
"""
import argparse
import os
import re


def read_stanzas(path):
    blocks, cur = [], []
    for raw in open(path, encoding="utf-8"):
        line = raw.strip()
        if line:
            cur.append(line)
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)
    return blocks


def norm(s):
    return re.sub(r"[^a-z ]", "", s.lower()).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--drop-stanzas", default="", help="1-based indices, e.g. 1,4")
    ap.add_argument("--keep-brackets", action="store_true")
    ap.add_argument("--no-split-doubles", action="store_true")
    args = ap.parse_args()

    stanzas = read_stanzas(os.path.expanduser(args.src))
    print(f"input: {len(stanzas)} stanzas, {sum(len(s) for s in stanzas)} lines")

    drop = {int(x) for x in args.drop_stanzas.split(",") if x.strip()}

    out = []
    for i, block in enumerate(stanzas, 1):
        if i in drop:
            print(f"  stanza {i}: dropped ({len(block)} lines)")
            continue

        if not args.keep_brackets:
            before = len(block)
            block = [l for l in block if not re.fullmatch(r"\(.*\)", l)]
            if len(block) != before:
                print(f"  stanza {i}: dropped {before - len(block)} bracketed lines")
        if not block:
            continue

        if not args.no_split_doubles and len(block) % 2 == 0:
            half = len(block) // 2
            if [norm(x) for x in block[:half]] == [norm(x) for x in block[half:]]:
                print(f"  stanza {i}: repeats itself, split {half}+{half}")
                out.append(block[:half])
                out.append(block[half:])
                continue

        out.append(block)

    text = "\n\n".join("\n".join(b) for b in out) + "\n"
    with open(os.path.expanduser(args.dst), "w", encoding="utf-8") as fh:
        fh.write(text)

    print(f"\noutput: {len(out)} stanzas, {sum(len(b) for b in out)} lines")
    print("stanza sizes:", ",".join(str(len(b)) for b in out))
    print("written:", args.dst)


if __name__ == "__main__":
    main()
