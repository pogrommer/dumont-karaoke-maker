"""Align a block of known text across one stretch of the track, in one pass.

Re-aligning line by line cannot recover a passage where the line boundaries themselves
are wrong: each call is told where to look, so a line that landed in the wrong place
stays there. Handing the whole stretch and the whole text to the aligner at once lets it
decide the boundaries, which is the only way a missing repeat can be put back.

Unlabelled singing inside the stretch - the shouted "come on"s here - needs no special
handling. CTC has a blank symbol for exactly this: audio that belongs to no target
character costs nothing as long as the surrounding characters still line up. What broke
earlier attempts was not the shouting but a text that did not match the audio, so the
aligner had to stretch or crush real words to fit.

Nothing is written unless --apply is given, and the report is deliberately blunt about
pace and confidence, because a plausible-looking failure here is worse than an obvious
one.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import uuid

import numpy as np
import torch
import torchaudio

SR = 16000
CHUNK = 60


# The alphabet reduction, Macedonian table and all, lives in align_reference: one
# copy for both tools, so a letter added there cannot silently go missing here.
# Without it Cyrillic reduced to nothing and the aligner got an empty target.
from align_reference import token_for  # noqa: E402


def load_vocals(track):
    stems = os.path.join(track, "stems")
    name = next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n)
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", os.path.join(stems, name),
         "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    return torch.from_numpy(np.frombuffer(raw, dtype=np.float32).copy()).unsqueeze(0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--from", dest="t0", type=float, required=True)
    ap.add_argument("--to", dest="t1", type=float, required=True)
    ap.add_argument("--text", required=True, help="file with one display line per row")
    ap.add_argument("--repeat", type=int, default=1, help="how many times the block runs")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    path = os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json")
    data = json.load(open(path, encoding="utf-8"))
    segs = data["corrected_segments"]

    block = [l.strip() for l in open(os.path.expanduser(args.text), encoding="utf-8")
             if l.strip()]
    lines = block * args.repeat
    words = [w for line in lines for w in line.split()]
    print(f"target: {len(lines)} lines, {len(words)} words over "
          f"{args.t1 - args.t0:.1f}s ({(args.t1 - args.t0) / len(words):.2f}s per word)")

    wav = load_vocals(track)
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

    usable = [(i, token_for(w)) for i, w in enumerate(words)]
    usable = [(i, t) for i, t in usable if t]
    tokenised = tokenizer([t for _, t in usable])
    need = (sum(len(t) for t in tokenised) + 4) * spf
    if args.t1 - args.t0 < need:
        raise SystemExit(f"span too short: needs {need:.1f}s for this much text")

    f0 = max(0, int(args.t0 / spf))
    f1 = min(emission.shape[1], int(args.t1 / spf) + 1)
    spans = aligner(emission[0, f0:f1], tokenised)

    times, prev = {}, args.t0
    for (i, _), span in zip(usable, spans):
        a = max(args.t0, min(args.t0 + span[0].start * spf, args.t1))
        b = max(a, min(args.t0 + span[-1].end * spf, args.t1))
        a = max(a, prev)
        times[i] = (a, max(b, a), float(np.mean([s.score for s in span])))
        prev = times[i][1]

    new, at = [], 0
    for line in lines:
        count = len(line.split())
        entries = []
        for j in range(at, at + count):
            a, b, conf = times.get(j, (prev, prev, 0.0))
            entries.append({"id": uuid.uuid4().hex, "text": words[j],
                            "start_time": round(a, 3), "end_time": round(b, 3),
                            "confidence": round(conf, 4),
                            "created_during_correction": True, "singer": None})
        at += count
        new.append({"id": uuid.uuid4().hex, "text": line, "words": entries,
                    "start_time": entries[0]["start_time"],
                    "end_time": entries[-1]["end_time"], "singer": None})

    print("\nresult:")
    for i, seg in enumerate(new):
        dur = seg["end_time"] - seg["start_time"]
        pace = len(seg["words"]) / dur if dur > 0 else 99
        conf = np.mean([w["confidence"] for w in seg["words"]])
        flag = "  <-- squeezed" if pace > 5 else ""
        print(f"  {i:>2}  {seg['start_time']:7.2f}-{seg['end_time']:7.2f}  "
              f"{pace:4.1f} w/s  conf {conf:.3f}  {seg['text']}{flag}")

    replaced = [s for s in segs if s["end_time"] > args.t0 and s["start_time"] < args.t1]
    print(f"\nwould replace {len(replaced)} existing lines with {len(new)}")
    if not args.apply:
        print("not applied; pass --apply to write")
        return

    keep_before = [s for s in segs if s["end_time"] <= args.t0]
    keep_after = [s for s in segs if s["start_time"] >= args.t1]
    merged = keep_before + new + keep_after
    shutil.copy2(path, path + ".bak-before-span-align")
    data["corrected_segments"] = merged
    data["resized_segments"] = json.loads(json.dumps(merged))
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"written: {len(segs)} lines -> {len(merged)}")


if __name__ == "__main__":
    main()
