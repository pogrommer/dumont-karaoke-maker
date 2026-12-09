"""Time the insides of hyphenated compounds, instead of guessing them.

A compound like "blue-collar-white-corrective" is one token to the aligner and four
words to a singer, so in word mode it lights up in a single block four times longer than
anything around it. The hyphens are real word boundaries, so nothing has to be guessed:
the parts are aligned against the vocal inside the word's own span, exactly the way the
words themselves were.

The parts are stored on the word rather than replacing it. Splitting it into four words
would put spaces into the spelling on screen; keeping one word with measured parts lets
the renderer stage the highlight without touching the text.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

import numpy as np
import torch
import torchaudio

SR = 16000
CHUNK = 60


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from align_reference import TRANSLIT  # noqa: E402  (single source for romanization)


def token_for(text):
    t = text.lower().replace("’", "'")
    t = "".join(TRANSLIT.get(ch, ch) for ch in t)
    return re.sub(r"[^a-z']", "", t).strip("'")


def split_parts(text):
    """Cut on hyphens, keeping each hyphen with the part it follows."""
    pieces = [p for p in re.split(r"(?<=-)", text) if p]
    return pieces if len(pieces) > 1 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    path = os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json")
    data = json.load(open(path, encoding="utf-8"))
    segs = data["corrected_segments"]

    targets = []
    for seg in segs:
        for word in seg["words"]:
            parts = split_parts(word["text"])
            if parts and sum(1 for p in parts if token_for(p)) > 1:
                targets.append((word, parts))
    if not targets:
        print("составных слов не найдено")
        return
    print(f"составных слов: {len(targets)}")

    stems = os.path.join(track, "stems")
    name = next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n)
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", os.path.join(stems, name),
         "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    wav = torch.from_numpy(np.frombuffer(raw, dtype=np.float32).copy()).unsqueeze(0)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=False).to(device).eval()
    tokenizer, aligner = bundle.get_tokenizer(), bundle.get_aligner()

    chunks = []
    with torch.inference_mode():
        for start in range(0, wav.shape[1], CHUNK * SR):
            emission, _ = model(wav[:, start:start + CHUNK * SR].to(device))
            chunks.append(emission.cpu())
    emission = torch.cat(chunks, dim=1)
    spf = (wav.shape[1] / SR) / emission.shape[1]

    for word, parts in targets:
        lo, hi = word["start_time"], word["end_time"]
        usable = [(i, token_for(p)) for i, p in enumerate(parts)]
        usable = [(i, t) for i, t in usable if t]
        tokenised = tokenizer([t for _, t in usable])
        need = (sum(len(t) for t in tokenised) + 4) * spf
        if hi - lo < need:                       # give CTC the frames it needs
            mid = (lo + hi) / 2
            lo, hi = max(0, mid - need / 2), min(wav.shape[1] / SR, mid + need / 2)
        f0 = max(0, int(lo / spf))
        f1 = min(emission.shape[1], int(hi / spf) + 1)
        spans = aligner(emission[0, f0:f1], tokenised)

        times, prev = {}, word["start_time"]
        for (i, _), span in zip(usable, spans):
            a = max(word["start_time"], min(lo + span[0].start * spf, word["end_time"]))
            b = max(a, min(lo + span[-1].end * spf, word["end_time"]))
            times[i] = (max(a, prev), max(b, max(a, prev)))
            prev = times[i][1]

        built = []
        for i, piece in enumerate(parts):
            a, b = times.get(i, (prev, prev))
            built.append({"text": piece, "start_time": round(a, 3),
                          "end_time": round(b, 3)})
        # The parts have to cover the word exactly, or the staged highlight would drift
        # away from the word's own boundaries.
        built[0]["start_time"] = word["start_time"]
        built[-1]["end_time"] = word["end_time"]
        word["parts"] = built

        print(f"\n  {word['text']}  {word['start_time']:.2f}-{word['end_time']:.2f} "
              f"({word['end_time'] - word['start_time']:.2f}s)")
        for part in built:
            print(f"      {part['start_time']:7.2f}-{part['end_time']:7.2f}  "
                  f"{part['end_time'] - part['start_time']:.2f}s  {part['text']!r}")

    if not args.apply:
        print("\nне применено; --apply чтобы записать")
        return
    shutil.copy2(path, path + ".bak-before-compound-split")
    data["resized_segments"] = json.loads(json.dumps(segs))
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    print("\nзаписано")


if __name__ == "__main__":
    main()
