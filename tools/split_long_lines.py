"""Break the few over-wide lines where the grammar allows, with a measured boundary.

A line-timed source gives one span per line and nothing inside it, so a line cannot be
split without inventing a moment - unless that moment is measured. Here the words of the
over-wide line alone are force-aligned inside the line's own span, which costs one pass
over the vocal and gives a real time for whichever word the split lands on.

Where to split is rewrap_syntax's question, and its answer is reused rather than
re-derived: cheapest cut by the dependency arcs it severs, with a conjunction never left
at the end of a line. Only lines that do not fit are touched; the rest keep exactly the
timings they had.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import uuid

import numpy as np
import torch
import torchaudio
from PIL import ImageFont

sys.path.insert(0, os.path.expanduser("~/karaoke-gen/tools"))
import rewrap_syntax as rw

SR = 16000
CHUNK = 60
FONT = (('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts/Merriweather-96pt-Bold.ttf').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen")))


def token_for(word):
    return re.sub(r"[^a-z']", "", word.lower().replace("’", "'")).strip("'")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--font-size", type=int, required=True)
    ap.add_argument("--limit", type=int, required=True)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    path = os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json")
    data = json.load(open(path, encoding="utf-8"))
    segs = data["corrected_segments"]
    font = ImageFont.truetype(FONT, args.font_size)

    over = [s for s in segs if rw.width_of(s["text"], font) > args.limit]
    print(f"строк шире {args.limit}px при кегле {args.font_size}: {len(over)} из {len(segs)}")
    if not over:
        return

    stems = os.path.join(track, "stems")
    name = next(n for n in sorted(os.listdir(stems)) if "Vocals" in n)
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", os.path.join(stems, name),
         "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    wav = torch.from_numpy(np.frombuffer(raw, dtype=np.float32).copy()).unsqueeze(0)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=False).to(device).eval()
    tokenizer, aligner = bundle.get_tokenizer(), bundle.get_aligner()
    parts = []
    with torch.inference_mode():
        for start in range(0, wav.shape[1], CHUNK * SR):
            emission, _ = model(wav[:, start:start + CHUNK * SR].to(device))
            parts.append(emission.cpu())
    emission = torch.cat(parts, dim=1)
    spf = (wav.shape[1] / SR) / emission.shape[1]

    import spacy
    nlp = spacy.load("en_core_web_sm")

    out = []
    for seg in segs:
        if rw.width_of(seg["text"], font) <= args.limit:
            out.append(seg)
            continue

        words = seg["text"].split()
        lo, hi = seg["start_time"], seg["end_time"]
        usable = [(i, token_for(w)) for i, w in enumerate(words)]
        usable = [(i, t) for i, t in usable if t]
        tokenised = tokenizer([t for _, t in usable])
        need = (sum(len(t) for t in tokenised) + 4) * spf
        if hi - lo < need:
            mid = (lo + hi) / 2
            lo, hi = max(0, mid - need / 2), min(wav.shape[1] / SR, mid + need / 2)
        f0 = max(0, int(lo / spf))
        f1 = min(emission.shape[1], int(hi / spf) + 1)
        spans = aligner(emission[0, f0:f1], tokenised)

        times, prev = {}, seg["start_time"]
        for (i, _), span in zip(usable, spans):
            a = max(seg["start_time"], min(lo + span[0].start * spf, seg["end_time"]))
            b = max(a, min(lo + span[-1].end * spf, seg["end_time"]))
            times[i] = (max(a, prev), max(b, max(a, prev)))
            prev = times[i][1]

        doc = rw.parse(nlp, words)
        cut, key = rw.choose_cut(words, doc, font, args.limit)
        if cut is None:
            print(f"  ! не делится в две: {seg['text'][:50]}")
            out.append(seg)
            continue

        boundary = times.get(cut, (seg["start_time"], seg["end_time"]))[0]
        pieces = [(" ".join(words[:cut]), seg["start_time"], boundary),
                  (" ".join(words[cut:]), boundary, seg["end_time"])]
        print(f"  {seg['start_time']:7.2f}-{seg['end_time']:7.2f}  цена разреза {key[0]}")
        for text, a, b in pieces:
            print(f"      {a:7.2f}-{b:7.2f}  {rw.width_of(text, font):>5}px  {text}")
            word = {"id": uuid.uuid4().hex, "text": text,
                    "start_time": round(a, 3), "end_time": round(b, 3),
                    "confidence": None, "created_during_correction": True,
                    "singer": seg.get("singer")}
            out.append({"id": uuid.uuid4().hex, "text": text, "words": [word],
                        "start_time": round(a, 3), "end_time": round(b, 3),
                        "singer": seg.get("singer")})

    print(f"\n{len(segs)} строк -> {len(out)}")
    if not args.apply:
        print("не применено; --apply чтобы записать")
        return
    shutil.copy2(path, path + ".bak-before-long-split")
    data["corrected_segments"] = out
    data["resized_segments"] = json.loads(json.dumps(out))
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    print("записано")


if __name__ == "__main__":
    main()
