"""Turn hyphenated compounds into separate words, keeping the hyphen on the first.

A hyphen is a word break: "шиком-блеском" is two words to whoever is singing it, so it
has to be two tokens with their own timings - not one token that happens to light up in
stages. The earlier `parts` mechanism kept a single word and staged its highlight, which
looks the same on screen but is not the same thing: the review tool still shows one
token, and nothing downstream can treat the halves as words.

Timings come from `parts` when they are already there (measured against the vocal by
split_compounds.py) and are otherwise shared out by letter count, which is only a
fallback - a measured boundary is always preferred.

The hyphen stays attached to the first half, so the spelling on screen is unchanged; the
renderer omits the space after any token ending in one.
"""
import argparse
import json
import os
import re
import shutil
import uuid
from datetime import datetime


def share(word, pieces):
    """Split a word's span across its pieces in proportion to their length."""
    start, end = word["start_time"], word["end_time"]
    total = sum(len(p) for p in pieces) or 1
    out, cursor = [], start
    for i, piece in enumerate(pieces):
        width = (end - start) * len(piece) / total
        stop = end if i == len(pieces) - 1 else cursor + width
        out.append((piece, round(cursor, 3), round(stop, 3)))
        cursor = stop
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    path = os.path.expanduser(
        f"~/karaoke-gen/output/{args.base}/lyrics/{args.base} (Lyrics Corrections).json")
    data = json.load(open(path, encoding="utf-8"))

    split_count = 0
    for segment in data["corrected_segments"]:
        rebuilt = []
        for word in segment["words"]:
            text = word["text"]
            # Keep each hyphen with the piece it follows.
            pieces = [p for p in re.split(r"(?<=-)", text) if p]
            if len(pieces) < 2:
                rebuilt.append(word)
                continue

            measured = word.get("parts")
            if measured and len(measured) == len(pieces):
                spans = [(p["text"], p["start_time"], p["end_time"]) for p in measured]
                source = "измерено"
            else:
                spans = share(word, pieces)
                source = "по длине"

            print(f"  {text!r} -> {[s[0] for s in spans]}  ({source})")
            for piece_text, start, end in spans:
                rebuilt.append({
                    "id": uuid.uuid4().hex,
                    "text": piece_text,
                    "start_time": start,
                    "end_time": end,
                    "confidence": word.get("confidence"),
                    "created_during_correction": True,
                    "singer": word.get("singer"),
                })
            split_count += 1
        segment["words"] = rebuilt

    total_words = sum(len(s["words"]) for s in data["corrected_segments"])
    print(f"\nсоставных слов разбито: {split_count}, слов теперь: {total_words}")

    if not args.apply:
        print("не применено; --apply чтобы записать")
        return

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    shutil.copy2(path, f"{path}.bak-{stamp}")
    # The other two lists are kept in step so nothing downstream reads the old shape.
    data["original_segments"] = json.loads(json.dumps(data["corrected_segments"]))
    data["resized_segments"] = json.loads(json.dumps(data["corrected_segments"]))
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    print("записано")


if __name__ == "__main__":
    main()
