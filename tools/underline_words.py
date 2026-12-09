"""Underline the words the operator marked as held.

Some words are leaned on: the singer holds them while the line has already ended on the
page. Nothing in the timing shows that - a long \\kf reads as a long word, not as a held
note - so the operator marks them by ear in the review tool and they are drawn underlined,
which is the one decoration that survives the karaoke wipe unchanged.

The marks arrive as "W<line>.<word>" keys straight from the player, so they are indices
into the corrected segments, not text. Events are matched to those segments in order and
then checked against the words they contain: a silent mismatch would underline whichever
word happened to land in that position, which is worse than not underlining at all.

Run without --apply to see what it would mark.
"""
import argparse
import io
import json
import os
import re

WORD = re.compile(r"\{\\kf?\d+\}")


def plain(chunk):
    return re.sub(r"\{[^}]*\}", "", chunk).strip()


def words_of(text):
    """The word chunks of a lyric event, with the run of tags that introduces each."""
    hits = list(WORD.finditer(text))
    if len(hits) < 2:
        return None
    # The first tag is the lead-in \k, which carries no word of its own. A timed span
    # that holds no word at all is dropped rather than counted: it is a pause the
    # generator gave its own tag, and counting it would shift every index after it.
    out = []
    for n, m in enumerate(hits[1:], 1):
        end = hits[n + 1].start() if n + 1 < len(hits) else len(text)
        chunk = text[m.end():end]
        if plain(chunk):
            out.append((m.end(), end, chunk))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("marks", help="timing marks JSON saved from the review tool")
    ap.add_argument("--ass", help="path to the .ass; default is the track's own")
    ap.add_argument("--out", help="where to write; default is in place")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    ass_path = args.ass or f"{track}/lyrics/{args.base} (Karaoke).ass"
    segs = json.load(open(f"{track}/lyrics/{args.base} (Lyrics Corrections).json",
                          encoding="utf-8"))["corrected_segments"]

    marks = json.load(open(args.marks, encoding="utf-8"))["marks"]
    wanted = {}
    for key, value in marks.items():
        line, word = (int(v) for v in key[1:].split("."))
        wanted.setdefault(line, set()).add(word)

    lines = io.open(ass_path, encoding="utf-8").read().splitlines()
    out, seen, done, skipped = [], 0, 0, []
    for line in lines:
        chunks = words_of(line) if line.startswith("Dialogue:") else None
        if not chunks:
            out.append(line)
            continue

        index = seen
        seen += 1
        if index >= len(segs):
            out.append(line)
            continue
        expect = [w["text"] for w in segs[index]["words"]]
        got = [plain(c[2]) for c in chunks]
        if got != expect:
            skipped.append((index, " ".join(got), " ".join(expect)))
            out.append(line)
            continue

        marked = sorted(wanted.get(index, ()), reverse=True)
        for j in marked:
            if j >= len(chunks):
                continue
            start, end, chunk = chunks[j]
            # The trailing space belongs between words, not under the underline.
            body = chunk.rstrip()
            tail = chunk[len(body):]
            line = line[:start] + "{\\u1}" + body + "{\\u0}" + tail + line[end:]
            done += 1
        out.append(line)

    print(f"событий со словами {seen}, строк в разметке {len(segs)}")
    print(f"отмечено слов {sum(len(v) for v in wanted.values())}, подчёркнуто {done}")
    if skipped:
        print(f"не совпало по тексту ({len(skipped)}), пропущено:")
        for index, got, expect in skipped[:8]:
            print(f"  {index}: событие {got!r} против разметки {expect!r}")

    if not args.apply:
        print("\nне применено; --apply чтобы записать")
        return
    target = args.out or ass_path
    io.open(target, "w", encoding="utf-8").write("\n".join(out) + "\n")
    print(f"\nзаписано: {target}")


if __name__ == "__main__":
    main()
