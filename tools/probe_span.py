"""Align one span of the reference sheet in isolation and report its pacing.

The question this answers: when whole-track alignment crushes a run of lines, is that
because the aligner drifted and had to catch up, or because it cannot hear the words
there at all? Aligning the span on its own separates the two. Drift-only shows up as
sane pacing once the span is isolated; deafness shows up as the same mess, just
spread differently.
"""
import argparse
import os
import re
import subprocess

import numpy as np
import torch
import torchaudio

SR = 16000


def token_for(word):
    return re.sub(r"[^a-z']", "", word.lower().replace("’", "'")).strip("'")


def load(path, start, end):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(start), "-to", str(end), "-i", path,
         "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    return torch.from_numpy(np.frombuffer(raw, dtype=np.float32).copy()).unsqueeze(0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("sheet")
    ap.add_argument("--lines", required=True, help="inclusive range, e.g. 37-55")
    ap.add_argument("--from", dest="start", type=float, required=True)
    ap.add_argument("--to", dest="end", type=float, required=True)
    args = ap.parse_args()

    lo, hi = (int(x) for x in args.lines.split("-"))
    all_lines = [l.strip() for l in open(os.path.expanduser(args.sheet), encoding="utf-8") if l.strip()]
    lines = all_lines[lo:hi + 1]

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    stems = os.path.join(track, "stems")
    vocals = os.path.join(stems, next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n))

    flat = []
    for i, line in enumerate(lines):
        for w in line.split():
            t = token_for(w)
            if t:
                flat.append((i, t))
    print(f"span {args.start:.2f}..{args.end:.2f}s ({args.end-args.start:.2f}s), "
          f"lines {lo}..{hi} ({len(lines)}), words {len(flat)}, "
          f"{len(flat)/(args.end-args.start):.2f} words/sec demanded")

    wav = load(vocals, args.start, args.end)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=False).to(device).eval()
    with torch.inference_mode():
        emission, _ = model(wav.to(device))
        emission = emission.cpu()
        spans = bundle.get_aligner()(emission[0], bundle.get_tokenizer()([t for _, t in flat]))
    ratio = wav.shape[1] / emission.shape[1]

    per_line = {}
    for (li, _), sp in zip(flat, spans):
        s = args.start + ratio * sp[0].start / SR
        e = args.start + ratio * sp[-1].end / SR
        sc = float(np.mean([x.score for x in sp]))
        d = per_line.setdefault(li, {"s": s, "e": e, "n": 0, "sc": []})
        d["s"] = min(d["s"], s)
        d["e"] = max(d["e"], e)
        d["n"] += 1
        d["sc"].append(sc)

    print(f"\n{'line':>5} {'start':>8} {'end':>8} {'dur':>6} {'w':>3} {'w/s':>6} {'score':>6}")
    bad = 0
    for li in sorted(per_line):
        d = per_line[li]
        dur = max(d["e"] - d["s"], 1e-6)
        rate = d["n"] / dur
        flag = ""
        if rate > 5.0:
            flag = "  SQUEEZED"
            bad += 1
        print(f"{lo+li:>5} {d['s']:>8.2f} {d['e']:>8.2f} {dur:>6.2f} {d['n']:>3} {rate:>6.2f} "
              f"{np.mean(d['sc']):>6.2f}{flag}")
    print(f"\nsqueezed lines in this span: {bad} of {len(per_line)}")


if __name__ == "__main__":
    main()
