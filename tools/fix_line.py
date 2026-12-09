"""Replace the words of one line and re-align just that line.

Used when the reference sheet itself was wrong: the words change, so the timings for
that line have to be found again, but nothing else in the track should move.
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


def norm(text):
    return re.sub(r"[^a-z ]", " ", text.lower()).split()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--match", required=True, help="text of the line to replace")
    ap.add_argument("--to", required=True, help="what it should say")
    ap.add_argument("--sheet", help="also fix the reference sheet")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    path = os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json")
    data = json.load(open(path, encoding="utf-8"))
    segs = data["corrected_segments"]

    want = norm(args.match)
    hits = [i for i, s in enumerate(segs) if norm(s["text"]) == want]
    if not hits:
        raise SystemExit(f"no line reads {args.match!r}")
    print(f"matching lines: {hits}")

    stems = os.path.join(track, "stems")
    vocals = os.path.join(stems, next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n))
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", vocals, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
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

    for i in hits:
        seg = segs[i]
        lo, hi = seg["start_time"], seg["end_time"]
        words = args.to.split()
        tokens = [(j, token_for(w)) for j, w in enumerate(words)]
        usable = [(j, t) for j, t in tokens if t]
        f0, f1 = max(0, int(lo / spf)), min(emission.shape[1], int(hi / spf) + 1)
        spans = aligner(emission[0, f0:f1], tokenizer([t for _, t in usable]))

        new_words, times = [None] * len(words), {}
        prev = lo
        for (j, _), span in zip(usable, spans):
            a = max(lo, min(lo + span[0].start * spf, hi))
            b = max(a, min(lo + span[-1].end * spf, hi))
            a = max(a, prev)
            times[j] = (a, max(b, a), float(np.mean([s.score for s in span])))
            prev = times[j][1]
        for j, text in enumerate(words):
            a, b, c = times.get(j, (prev, prev, 0.0))
            new_words[j] = {
                "id": uuid.uuid4().hex, "text": text,
                "start_time": round(a, 3), "end_time": round(b, 3),
                "confidence": round(c, 4), "created_during_correction": True,
                "singer": seg.get("singer"),
            }
        seg["text"] = args.to
        seg["words"] = new_words
        seg["start_time"] = new_words[0]["start_time"]
        seg["end_time"] = new_words[-1]["end_time"]
        print(f"  line {i}: {len(words)} words, {seg['start_time']:.2f}..{seg['end_time']:.2f}")
        for w in new_words:
            print(f"      {w['start_time']:>7.2f}..{w['end_time']:<7.2f} {w['confidence']:.3f}  {w['text']}")

    data["resized_segments"] = json.loads(json.dumps(segs))
    backup = path + ".bak-before-line-fix"
    if not os.path.exists(backup):
        json.dump(json.load(open(path, encoding="utf-8")), open(backup, "w", encoding="utf-8"),
                  ensure_ascii=False)
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    print("corrections updated")

    if args.sheet:
        sp = os.path.expanduser(args.sheet)
        text = open(sp, encoding="utf-8").read()
        if args.match in text:
            open(sp, "w", encoding="utf-8").write(text.replace(args.match, args.to))
            print("sheet updated:", sp)
        else:
            print("sheet left alone, line not found verbatim")


if __name__ == "__main__":
    main()
