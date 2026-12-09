"""Re-split wrapped lines where the grammar allows, not where the pixels run out.

Splitting on width alone cuts wherever the halves come out even, and that lands inside
phrases: "Put it in your middle / finger and sing along" tears a noun off its own
modifier, and the reader has to hold half a phrase across a line break to make sense of
either half.

Every break severs some dependencies - a line break always does - so the question is
which ones. This scores each candidate cut by the arcs it crosses, weighted by how tight
the relation is: a determiner or a compound bound to its noun is expensive to break, a
subject or an object less so, and a conjunction or a subordinator barely at all, since
those are exactly the seams a clause is built on. The cheapest legal cut wins.

Conjunctions need a rule of their own, because arc counting gets them backwards: the
parser hangs "and" off the clause on its left, so cutting after it severs one arc fewer
than cutting before it and the line ends on a dangling "and". A conjunction belongs to
the clause it introduces - that is what it is for - so ending a line with one is charged
DANGLING, and the break moves to where the new clause actually starts.

Words and their timings are untouched - only which line a word belongs to changes - so
nothing has to be aligned again.
"""
import argparse
import json
import os
import re
import shutil
import uuid

import spacy
from PIL import Image, ImageDraw, ImageFont
from spacy.tokens import Doc

FONT = (('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts/Merriweather-96pt-Bold.ttf').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen")))
MIN_WORDS_PER_PART = 2

# What it costs to cut an arc of each kind. The numbers only matter relative to each
# other: tight bonds inside a phrase must outweigh anything at a clause seam.
TIGHT = 100     # a word and the noun or verb it cannot be read apart from
MEDIUM = 20     # an argument and its predicate: separable, but the line loses sense
LOOSE = 2       # a clause seam, which is what a line break is for
DANGLING = 60   # a conjunction left at the end of a line, pointing at nothing

# Words that introduce the clause after them and must never end a line.
JOINERS = {"CCONJ", "SCONJ"}

WEIGHT = {
    "det": TIGHT, "poss": TIGHT, "case": TIGHT, "amod": TIGHT, "compound": TIGHT,
    "nummod": TIGHT, "aux": TIGHT, "auxpass": TIGHT, "cop": TIGHT, "neg": TIGHT,
    "prt": TIGHT, "predet": TIGHT, "expl": TIGHT, "nmod": TIGHT,
    "nsubj": MEDIUM, "nsubjpass": MEDIUM, "obj": MEDIUM, "dobj": MEDIUM,
    "iobj": MEDIUM, "dative": MEDIUM, "attr": MEDIUM, "acomp": MEDIUM,
    "pobj": MEDIUM, "prep": MEDIUM, "xcomp": MEDIUM, "ccomp": MEDIUM,
    "oprd": MEDIUM, "agent": MEDIUM, "advmod": MEDIUM, "npadvmod": MEDIUM,
    "cc": LOOSE, "conj": LOOSE, "mark": LOOSE, "advcl": LOOSE,
    "parataxis": LOOSE, "discourse": LOOSE, "intj": LOOSE, "punct": LOOSE,
}


def width_of(text, font):
    probe = Image.new("L", (4000, 300), 0)
    ImageDraw.Draw(probe).text((20, 60), text, font=font, fill=255)
    box = probe.getbbox()
    return (box[2] - box[0]) if box else 0


def is_tail(text):
    """A continuation of the line above: the renderer's own wrap, not a real line."""
    stripped = re.sub(r"^[^A-Za-z']+", "", text)
    return bool(stripped) and stripped[0].islower()


def parse(nlp, words):
    """Parse a fixed word list, so the tokens line up with the karaoke words."""
    doc = Doc(nlp.vocab, words=words)
    for _, proc in nlp.pipeline:
        doc = proc(doc)
    return doc


def cut_cost(doc, cut):
    """What the arcs crossing this cut are worth, plus what it leaves dangling."""
    total = 0
    for token in doc:
        head = token.head.i
        if head == token.i:
            continue                                  # the root answers to nobody
        lo, hi = sorted((token.i, head))
        if lo < cut <= hi:
            total += WEIGHT.get(token.dep_, MEDIUM)
    if doc[cut - 1].pos_ in JOINERS:
        total += DANGLING
    return total


def choose_cut(words, doc, font, limit):
    """The cheapest legal cut, or None if the line cannot be split in two."""
    best, best_key = None, None
    for cut in range(MIN_WORDS_PER_PART, len(words) - MIN_WORDS_PER_PART + 1):
        wa = width_of(" ".join(words[:cut]), font)
        wb = width_of(" ".join(words[cut:]), font)
        if max(wa, wb) > limit:
            continue
        # Balance only breaks ties between cuts the grammar rates the same.
        key = (cut_cost(doc, cut), abs(wa - wb))
        if best_key is None or key < best_key:
            best, best_key = cut, key
    return best, best_key


def logical_lines(segs):
    """Group each wrapped line back with its continuations."""
    groups = []
    for seg in segs:
        if groups and is_tail(seg["text"]):
            groups[-1].append(seg)
        else:
            groups.append([seg])
    return groups


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("corrections")
    ap.add_argument("--font-size", type=int, required=True)
    ap.add_argument("--limit", type=int, required=True, help="usable column width in px")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    font = ImageFont.truetype(FONT, args.font_size)
    nlp = spacy.load("en_core_web_sm")
    path = os.path.expanduser(args.corrections)
    data = json.load(open(path, encoding="utf-8"))
    segs = data["corrected_segments"]

    groups = logical_lines(segs)
    print(f"{len(segs)} display lines -> {len(groups)} written lines "
          f"({sum(1 for g in groups if len(g) > 1)} of them wrapped)")

    out, changed = [], 0
    for group in groups:
        words = [w for seg in group for w in seg["words"]]
        texts = [w["text"] for w in words]

        if len(group) == 1 and width_of(" ".join(texts), font) <= args.limit:
            out.append(group[0])
            continue

        doc = parse(nlp, texts)
        cut, key = choose_cut(texts, doc, font, args.limit)
        if cut is None:
            print(f"  ! cannot fit in two: {' '.join(texts)}")
            out.extend(group)
            continue

        was = len(group[0]["words"]) if len(group) > 1 else None
        if was == cut:
            out.extend(group)
            continue

        changed += 1
        print(f"  {' '.join(texts)}")
        if was is not None:
            print(f"      was: {' '.join(texts[:was])} | {' '.join(texts[was:])}"
                  f"   (cost {cut_cost(doc, was)})")
        print(f"      now: {' '.join(texts[:cut])} | {' '.join(texts[cut:])}"
              f"   (cost {key[0]})")

        for part in (words[:cut], words[cut:]):
            out.append({
                "id": uuid.uuid4().hex,
                "text": " ".join(w["text"] for w in part),
                "words": part,
                "start_time": part[0]["start_time"],
                "end_time": part[-1]["end_time"],
                "singer": group[0].get("singer"),
            })

    print(f"\n{changed} line(s) re-split; {len(out)} display lines "
          f"(was {len(segs)})")
    if args.dry_run:
        print("dry run, nothing written")
        return

    shutil.copy2(path, path + ".bak-before-syntax-wrap")
    data["corrected_segments"] = out
    data["resized_segments"] = json.loads(json.dumps(out))
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    print("written")


if __name__ == "__main__":
    main()
