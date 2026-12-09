"""Re-group already-aligned words into display lines that never orphan a word.

The renderer splits any line wider than its limit at the last word that fits, which
drops whatever is left onto a line of its own - sometimes a single word, marooned in
the middle of the screen.

Splitting here instead, by measured width rather than character count, lets the break
land where the two halves come out even, and refuses any split that would leave fewer
than two words on either side. The words and their timings are untouched: only the
grouping into lines changes, so nothing has to be re-aligned.

Prints the page plan for the new grouping, since page sizes follow from it.
"""
import argparse
import json
import os
import uuid

from PIL import Image, ImageDraw, ImageFont

FONT = ('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts/Merriweather-96pt-Bold.ttf').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen"))
MIN_WORDS_PER_PART = 2


def width_of(text, font):
    probe = Image.new("L", (4000, 300), 0)
    ImageDraw.Draw(probe).text((20, 60), text, font=font, fill=255)
    box = probe.getbbox()
    return (box[2] - box[0]) if box else 0


def split_words(words, font, limit):
    """Return a list of word-lists, each fitting the limit, none orphaning a word."""
    text = " ".join(w["text"] for w in words)
    if width_of(text, font) <= limit or len(words) < MIN_WORDS_PER_PART * 2:
        return [words]

    best, best_cost = None, None
    for cut in range(MIN_WORDS_PER_PART, len(words) - MIN_WORDS_PER_PART + 1):
        a = " ".join(w["text"] for w in words[:cut])
        b = " ".join(w["text"] for w in words[cut:])
        wa, wb = width_of(a, font), width_of(b, font)
        if max(wa, wb) > limit:
            continue
        cost = abs(wa - wb)          # prefer halves of similar length
        if best_cost is None or cost < best_cost:
            best, best_cost = cut, cost
    if best is None:
        # nothing fits in two; cut as evenly as possible and recurse
        cut = len(words) // 2
        return split_words(words[:cut], font, limit) + split_words(words[cut:], font, limit)
    return [words[:best], words[best:]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("corrections")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--font-size", type=int, required=True)
    ap.add_argument("--limit", type=int, required=True, help="usable column width in px")
    args = ap.parse_args()

    font = ImageFont.truetype(FONT, args.font_size)
    data = json.load(open(os.path.expanduser(args.corrections), encoding="utf-8"))
    segs = data["corrected_segments"]

    stanza_of, idx = [], 0
    for raw in open(os.path.expanduser(args.sheet), encoding="utf-8"):
        if raw.strip():
            stanza_of.append(idx)
        else:
            idx += 1
    if len(stanza_of) != len(segs):
        print(f"  ! sheet has {len(stanza_of)} lines but corrections have {len(segs)}")

    new, origin, split_count = [], [], 0
    for i, s in enumerate(segs):
        parts = split_words(s["words"], font, args.limit)
        if len(parts) > 1:
            split_count += 1
        for part in parts:
            new.append({
                "id": uuid.uuid4().hex,
                "text": " ".join(w["text"] for w in part),
                "words": part,
                "start_time": part[0]["start_time"],
                "end_time": part[-1]["end_time"],
                "singer": s.get("singer"),
            })
            origin.append(stanza_of[i] if i < len(stanza_of) else 0)

    widest = max(width_of(s["text"], font) for s in new)
    orphans = sum(1 for s in new if len(s["words"]) < MIN_WORDS_PER_PART)
    print(f"{len(segs)} sheet lines -> {len(new)} display lines ({split_count} split)")
    print(f"widest rendered line: {widest}px (limit {args.limit})")
    print(f"lines with fewer than {MIN_WORDS_PER_PART} words: {orphans}")

    plan, cur, at = [], 0, origin[0]
    for st in origin:
        if st != at:
            plan.append(cur)
            cur, at = 0, st
        cur += 1
    plan.append(cur)
    print(f"pages {len(plan)}: {plan}")
    print("KARAOKE_PAGE_GROUPS=" + ",".join(str(n) for n in plan))

    data["corrected_segments"] = new
    data["resized_segments"] = json.loads(json.dumps(new))
    with open(os.path.expanduser(args.out), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    print("written:", args.out)


if __name__ == "__main__":
    main()
