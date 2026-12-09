"""Work out the page split from the lyric sheet, allowing for edits made since.

The blank lines in the sheet are the page breaks, so the groups are the sizes of its
blocks - until review changes something, after which counting blocks blindly puts every
later page out of step. Lines are therefore matched in order and by resemblance rather
than by exact text: a word dropped from a line during review must not break the chain,
and a line deleted outright should only shorten the page it belonged to.

Prints the value for KARAOKE_PAGE_GROUPS.
"""
import argparse
import difflib
import io
import json
import os
import re


def norm(s):
    return re.sub(r'[^a-z0-9 ]', '', s.lower()).strip()


def close(a, b):
    """Near enough to be the same line after a word was edited."""
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.6


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('base')
    ap.add_argument('--sheet', default=None)
    args = ap.parse_args()

    track = os.path.expanduser(f'~/karaoke-gen/output/{args.base}')
    sheet = args.sheet or f'{track}/lyrics/reference.txt'
    blocks, cur = [], []
    for line in io.open(sheet, encoding='utf-8').read().splitlines():
        if line.strip():
            cur.append(norm(line))
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)

    segs = json.load(open(f'{track}/lyrics/{args.base} (Lyrics Corrections).json',
                          encoding='utf-8'))['corrected_segments']
    marked = [norm(' '.join(w['text'] for w in s['words'])) for s in segs]

    groups, i, dropped = [], 0, []
    for b, block in enumerate(blocks, 1):
        count = 0
        for text in block:
            if i < len(marked) and close(text, marked[i]):
                count += 1
                i += 1
            else:
                dropped.append((b, text[:44]))
        groups.append(count)

    print(f'страниц в листе {len(blocks)}, строк {sum(len(b) for b in blocks)}')
    print(f'строк в разметке {len(segs)}, разложено {i}')
    if dropped:
        print(f'в разметке нет ({len(dropped)}):')
        for b, text in dropped:
            print(f'  страница {b}: {text}')
    if i != len(segs):
        print(f'ВНИМАНИЕ: сопоставлено {i} из {len(segs)}')
    empty = [n for n, g in enumerate(groups, 1) if g == 0]
    if empty:
        print(f'страницы, от которых ничего не осталось: {empty}')
    print()
    print('KARAOKE_PAGE_GROUPS=' + ','.join(str(g) for g in groups if g))


if __name__ == '__main__':
    main()
