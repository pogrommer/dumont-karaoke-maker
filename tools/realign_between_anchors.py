"""Re-align only the words the reviewer rejected, held between the ones they confirmed.

Whole-track alignment fails the same way every time: it must consume every word in
order, so one bad passage forces the words after it to catch up, and the damage
spreads. Confirmed words break that chain. Each run of rejected words is re-aligned
inside the window bounded by the nearest confirmed word on either side, using only
its own tokens, so a mistake cannot leave its window.

Words marked good keep their timings untouched - they are the evidence, not material
to be re-derived.
"""
import argparse
import json
import os
import re
import subprocess

import numpy as np
import torch
import torchaudio

SR = 16000
CHUNK = 60


def token_for(word):
    return re.sub(r"[^a-z']", "", word.lower().replace("’", "'")).strip("'")


def load_vocals(track):
    stems = os.path.join(track, "stems")
    path = os.path.join(stems, next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n))
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    return torch.from_numpy(np.frombuffer(raw, dtype=np.float32).copy()).unsqueeze(0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--marks", required=True)
    ap.add_argument("--corrections", help="file to repair; defaults to the project one")
    ap.add_argument("--reviewed", help="file the marks were made against, if different")
    ap.add_argument("--out")
    ap.add_argument("--min-word", type=float, default=0.05)
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    corrections = os.path.expanduser(
        args.corrections or os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json"))
    out = os.path.expanduser(args.out or corrections)

    data = json.load(open(corrections, encoding="utf-8"))
    segs = data["corrected_segments"]
    marks = json.load(open(os.path.expanduser(args.marks), encoding="utf-8"))["marks"]

    raw = {}
    for key, value in marks.items():
        if key.startswith("W"):
            li, wi = (int(v) for v in key[1:].split("."))
            raw[(li, wi)] = value

    # Marks may have been made against a different line set - one without the backing
    # shouts, say. Their text is a subsequence of this one, so line numbers are
    # recovered by matching text in order rather than by index.
    if args.reviewed:
        def norm(s):
            return re.sub(r"[^a-z ]", "", s.lower()).strip()
        reviewed = json.load(open(os.path.expanduser(args.reviewed), encoding="utf-8"))["corrected_segments"]
        line_map, j = {}, 0
        for i, s in enumerate(reviewed):
            target, k = norm(s["text"]), j
            while k < len(segs) and norm(segs[k]["text"]) != target:
                k += 1
            if k < len(segs):
                line_map[i] = k
                j = k + 1
        verdict = {}
        for (li, wi), v in raw.items():
            if li in line_map:
                verdict[(line_map[li], wi)] = v
        print(f"marks mapped across line sets: {len(line_map)} of {len(reviewed)} lines matched, "
              f"{len(verdict)} of {len(raw)} verdicts carried over")

        # A word was confirmed at the time it had in the file the reviewer listened to.
        # Anchoring on this file's own value for it would pin the run to a number nobody
        # approved, so bring the confirmed times across before anchoring on them.
        moved = 0
        for (li, wi), v in raw.items():
            if v != "hit" or li not in line_map:
                continue
            src = reviewed[li]["words"]
            dst = segs[line_map[li]]["words"]
            if wi < len(src) and wi < len(dst):
                if abs(dst[wi]["start_time"] - src[wi]["start_time"]) > 1e-6:
                    moved += 1
                dst[wi]["start_time"] = src[wi]["start_time"]
                dst[wi]["end_time"] = src[wi]["end_time"]
        print(f"confirmed times copied onto {len(verdict)} words ({moved} differed and were corrected)")
    else:
        verdict = raw

    flat = []
    for li, s in enumerate(segs):
        for wi, w in enumerate(s["words"]):
            flat.append({"li": li, "wi": wi, "w": w, "tok": token_for(w["text"]),
                         "ok": verdict.get((li, wi)) == "hit"})
    anchors = sum(1 for f in flat if f["ok"])
    print(f"{len(flat)} words, {anchors} confirmed, {len(flat)-anchors} to re-align")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    wav = load_vocals(track)
    total = wav.shape[1]
    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=False).to(device).eval()
    tokenizer, aligner = bundle.get_tokenizer(), bundle.get_aligner()

    parts = []
    with torch.inference_mode():
        for start in range(0, total, CHUNK * SR):
            emission, _ = model(wav[:, start:start + CHUNK * SR].to(device))
            parts.append(emission.cpu())
    emission = torch.cat(parts, dim=1)
    frames = emission.shape[1]
    sec_per_frame = (total / SR) / frames
    print(f"emission {frames} frames, {sec_per_frame*1000:.1f} ms each")

    # Runs of rejected words, bounded by the confirmed ones around them.
    runs, cur = [], []
    for i, f in enumerate(flat):
        if f["ok"]:
            if cur:
                runs.append(cur)
                cur = []
        else:
            cur.append(i)
    if cur:
        runs.append(cur)
    print(f"{len(runs)} runs to repair\n")

    repaired = skipped = 0
    for run in runs:
        first, last = run[0], run[-1]
        lo = flat[first - 1]["w"]["end_time"] if first > 0 else 0.0
        hi = flat[last + 1]["w"]["start_time"] if last + 1 < len(flat) else total / SR
        tokens = [flat[i]["tok"] for i in run if flat[i]["tok"]]
        if not tokens or hi - lo <= 0:
            skipped += 1
            continue
        need = len(tokens) * args.min_word
        if hi - lo < need:
            print(f"  span {lo:7.2f}..{hi:<7.2f} holds {len(tokens)} words in "
                  f"{hi-lo:.2f}s — too tight, left as is")
            skipped += 1
            continue

        f0, f1 = int(lo / sec_per_frame), min(frames, int(hi / sec_per_frame) + 1)
        try:
            spans = aligner(emission[0, f0:f1], tokenizer(tokens))
        except Exception as e:
            print(f"  span {lo:7.2f}..{hi:<7.2f} failed ({e}), left as is")
            skipped += 1
            continue

        it = iter(spans)
        prev_end = lo
        for i in run:
            f = flat[i]
            if not f["tok"]:
                f["w"]["start_time"] = f["w"]["end_time"] = round(prev_end, 3)
                continue
            sp = next(it)
            s = lo + sp[0].start * sec_per_frame
            e = lo + sp[-1].end * sec_per_frame
            s, e = max(lo, min(s, hi)), max(lo, min(e, hi))
            if s < prev_end:
                s = prev_end
            if e < s:
                e = s
            f["w"]["start_time"], f["w"]["end_time"] = round(s, 3), round(e, 3)
            prev_end = e
        repaired += 1

    for s in segs:
        if s["words"]:
            s["start_time"] = s["words"][0]["start_time"]
            s["end_time"] = s["words"][-1]["end_time"]
    for i in range(len(segs) - 1):
        if segs[i]["end_time"] > segs[i + 1]["start_time"]:
            segs[i]["end_time"] = segs[i + 1]["start_time"]

    data["corrected_segments"] = segs
    data["resized_segments"] = json.loads(json.dumps(segs))
    data.setdefault("metadata", {})["correction_type"] = "reference_alignment_anchored_by_review"
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    print(f"\nrepaired {repaired} runs, left {skipped} alone")
    print("written:", out)


if __name__ == "__main__":
    main()
