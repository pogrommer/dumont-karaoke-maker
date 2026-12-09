"""Fix the words of given lines and drop lines that are not sung at all.

Text edits come first and deletions last, because deleting renumbers everything after
the gap and the indices being fixed were read off the current numbering.

A line whose words change has to be aligned again - the old timings belonged to a
different set of words - so each edited line is re-aligned inside its own span, and
nothing else in the track is touched.
"""
import argparse
import json
import os
import re
import subprocess
import uuid

import numpy as np
import torch
import torchaudio

SR = 16000
CHUNK = 60


def token_for(word):
    return re.sub(r"[^a-z']", "", word.lower().replace("’", "'")).strip("'")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--set", action="append", default=[],
                    help="INDEX=new text of that line")
    ap.add_argument("--drop", default="", help="indices to remove, e.g. 54-57 or 3,9")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    path = os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json")
    data = json.load(open(path, encoding="utf-8"))
    segs = data["corrected_segments"]
    print(f"{len(segs)} lines before")

    edits = []
    for item in args.set:
        idx, _, text = item.partition("=")
        edits.append((int(idx), text.strip()))

    drops = set()
    for part in args.drop.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = (int(v) for v in part.split("-"))
            drops.update(range(a, b + 1))
        else:
            drops.add(int(part))

    if edits:
        stems = os.path.join(track, "stems")
        vocals = os.path.join(stems, next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n))
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", vocals, "-f", "f32le", "-ac", "1",
             "-ar", str(SR), "-"], check=True, stdout=subprocess.PIPE).stdout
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

        for idx, text in edits:
            seg = segs[idx]
            lo, hi = seg["start_time"], seg["end_time"]
            words = text.split()
            usable = [(j, token_for(w)) for j, w in enumerate(words)]
            usable = [(j, t) for j, t in usable if t]
            tokenised = tokenizer([t for _, t in usable])
            need = (sum(len(t) for t in tokenised) + 4) * spf
            if hi - lo < need:                      # give CTC the room it needs
                mid = (lo + hi) / 2
                lo, hi = max(0, mid - need / 2), min(wav.shape[1] / SR, mid + need / 2)
            f0, f1 = max(0, int(lo / spf)), min(emission.shape[1], int(hi / spf) + 1)
            spans = aligner(emission[0, f0:f1], tokenised)

            times, prev = {}, lo
            for (j, _), span in zip(usable, spans):
                a = max(lo, min(lo + span[0].start * spf, hi))
                b = max(a, min(lo + span[-1].end * spf, hi))
                a = max(a, prev)
                times[j] = (a, max(b, a), float(np.mean([s.score for s in span])))
                prev = times[j][1]

            new_words = []
            for j, w in enumerate(words):
                a, b, c = times.get(j, (prev, prev, 0.0))
                new_words.append({"id": uuid.uuid4().hex, "text": w,
                                  "start_time": round(a, 3), "end_time": round(b, 3),
                                  "confidence": round(c, 4),
                                  "created_during_correction": True,
                                  "singer": seg.get("singer")})
            seg["text"] = text
            seg["words"] = new_words
            seg["start_time"] = new_words[0]["start_time"]
            seg["end_time"] = new_words[-1]["end_time"]
            print(f"  line {idx}: {len(words)} words, "
                  f"{seg['start_time']:.2f}..{seg['end_time']:.2f}, "
                  f"mean confidence {np.mean([w['confidence'] for w in new_words]):.3f}")

    if drops:
        keep = [s for i, s in enumerate(segs) if i not in drops]
        removed = sorted(drops)
        span = [(segs[i]["start_time"], segs[i]["end_time"]) for i in removed if i < len(segs)]
        print(f"  removing lines {removed} covering "
              f"{min(a for a, _ in span):.2f}..{max(b for _, b in span):.2f}")
        segs = keep

    data["corrected_segments"] = segs
    data["resized_segments"] = json.loads(json.dumps(segs))
    backup = path + ".bak-before-text-edits"
    if not os.path.exists(backup):
        json.dump(json.load(open(path, encoding="utf-8")), open(backup, "w", encoding="utf-8"),
                  ensure_ascii=False)
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"{len(segs)} lines after; written")


if __name__ == "__main__":
    main()
