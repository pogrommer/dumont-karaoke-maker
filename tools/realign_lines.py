"""Re-align single lines inside a window each, leaving every other line untouched.

The full-track aligner has one failure it cannot see: a line whose words also occur as
unlabelled audio nearby - a spoken sample, a shouted ad-lib, a repeat the sheet does not
carry - lands on the wrong occurrence with a straight face, and a line with nothing left
to sit on is pushed past the end of the song and stretched. The report shows the shift;
the fix is to tell the aligner where to look. `align_span.py` does that for a block, but
it removes whatever *currently* overlaps the window, and a stray that landed forty
seconds away is not in the window - it would survive as a duplicate. Here the line is
named by index, so the stray goes wherever it was.

    python tools/realign_lines.py "<track>" --line 0:28:38.5 --line 23:150:154.5

Windows come from the ASR segment bounds, a few tenths wide on each side. Each line is
aligned alone against its window; the words keep their order and the line keeps its
place in the list. Nothing is written without --apply.
"""
import argparse
import json
import os
import shutil

import numpy as np
import torch
import torchaudio

from align_reference import token_for
from align_span import SR, CHUNK, load_vocals


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--line", action="append", required=True,
                    help="INDEX:FROM:TO - segment index and the window in seconds")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    path = os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json")
    data = json.load(open(path, encoding="utf-8"))
    segs = data["corrected_segments"]

    jobs = []
    for spec in args.line:
        i, t0, t1 = spec.split(":")
        jobs.append((int(i), float(t0), float(t1)))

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

    print(f"{'seg':>3} {'was':>8} {'now':>8}-{'end':<8} {'w/s':>4} {'conf':>5}  text")
    for i, t0, t1 in jobs:
        seg = segs[i]
        words = seg["words"]
        usable = [(j, token_for(w["text"])) for j, w in enumerate(words)]
        usable = [(j, t) for j, t in usable if t]
        tokenised = tokenizer([t for _, t in usable])
        f0, f1 = max(0, int(t0 / spf)), min(emission.shape[1], int(t1 / spf) + 1)
        with torch.inference_mode():
            spans = aligner(emission[0, f0:f1], tokenised)
        prev, confs = t0, []
        for (j, _), span in zip(usable, spans):
            a = max(prev, t0 + span[0].start * spf)
            b = max(a, t0 + span[-1].end * spf)
            words[j]["start_time"], words[j]["end_time"] = round(a, 3), round(b, 3)
            words[j]["confidence"] = round(float(np.mean([s.score for s in span])), 4)
            confs.append(words[j]["confidence"])
            prev = b
        # Untokenisable words (punctuation) collapse onto their neighbour.
        for j, w in enumerate(words):
            if not token_for(w["text"]):
                anchor = words[j - 1]["end_time"] if j else words[j + 1]["start_time"]
                w["start_time"] = w["end_time"] = anchor
        was = seg["start_time"]
        seg["start_time"], seg["end_time"] = words[0]["start_time"], words[-1]["end_time"]
        dur = max(seg["end_time"] - seg["start_time"], 0.01)
        pace = len(words) / dur
        flag = "  <-- squeezed" if pace > 5 else ""
        print(f"{i:>3} {was:8.2f} {seg['start_time']:8.2f}-{seg['end_time']:<8.2f} "
              f"{pace:4.1f} {np.mean(confs):5.2f}  {seg['text'][:40]}{flag}")

    if not args.apply:
        print("not applied; pass --apply to write")
        return
    shutil.copy2(path, path + ".bak-before-realign")
    data["corrected_segments"] = segs
    data["resized_segments"] = json.loads(json.dumps(segs))
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    print("written:", path)


if __name__ == "__main__":
    main()
