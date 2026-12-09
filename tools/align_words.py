"""Recompute word timings by forced alignment of the known-good text to the vocal stem.

Whisper's word timestamps come from cross-attention DTW and drift, badly so after a
long repetitive passage. Here the text is taken as given and only the timings are
derived from the audio, with torchaudio's MMS forced-alignment bundle.
"""
import json
import os
import re
import sys

import torch
import torchaudio

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from align_reference import TRANSLIT as RU_TRANSLIT  # noqa: E402

BASE = sys.argv[1] if len(sys.argv) > 1 else "MIZAR - Grozomora"
TRACK_DIR = os.path.expanduser(f"~/karaoke-gen/output/{BASE}")
CORRECTIONS = os.path.join(TRACK_DIR, "lyrics", f"{BASE} (Lyrics Corrections).json")
OUT = sys.argv[2] if len(sys.argv) > 2 else CORRECTIONS + ".aligned"

SAMPLE_RATE = 16000
CHUNK_SECONDS = 60

# Macedonian Cyrillic -> latin, restricted to the MMS_FA alphabet (a-z ' -).
TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ѓ": "gj", "е": "e",
    "ж": "zh", "з": "z", "ѕ": "dz", "и": "i", "ј": "j", "к": "k", "л": "l",
    "љ": "lj", "м": "m", "н": "n", "њ": "nj", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "ќ": "kj", "у": "u", "ф": "f", "х": "h", "ц": "c",
    "ч": "ch", "џ": "dj", "ш": "sh",
}


def romanize(text):
    out = []
    for ch in text.lower():
        if ch in TRANSLIT:
            out.append(TRANSLIT[ch])
        elif ch in RU_TRANSLIT:
            # Letters the Macedonian table lacks (я, ы, й, ю...) were silently dropped,
            # costing a Russian sheet about one word in two its vowels.
            out.append(RU_TRANSLIT[ch])
        elif "a" <= ch <= "z":
            out.append(ch)
    return "".join(out)


def find_vocals(track_dir):
    override = os.environ.get("ALIGN_VOCALS")
    if override:
        return override
    stems = os.path.join(track_dir, "stems")
    for name in sorted(os.listdir(stems)):
        if "(Vocals" in name:
            return os.path.join(stems, name)
    raise SystemExit("no vocal stem found")


def main():
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"device: {device}")

    with open(CORRECTIONS, encoding="utf-8") as fh:
        data = json.load(fh)
    segments = data["corrected_segments"]

    # Flat word list, remembering which segment each word came from.
    flat = []
    for si, seg in enumerate(segments):
        for wi, w in enumerate(seg.get("words") or []):
            token = romanize(w["text"])
            if not token:
                print(f"  ! skipping untransliterable word {w['text']!r}")
                continue
            flat.append((si, wi, token, w))
    print(f"{len(segments)} segments, {len(flat)} words to align")

    vocals = find_vocals(TRACK_DIR)
    print(f"vocals: {os.path.basename(vocals)}")
    # torchaudio 2.11 routes load() through torchcodec, which isn't installed;
    # decode with ffmpeg instead and read the raw samples.
    import subprocess
    import numpy as np

    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", vocals, "-f", "f32le", "-ac", "1",
         "-ar", str(SAMPLE_RATE), "-"],
        check=True, stdout=subprocess.PIPE,
    ).stdout
    wav = torch.from_numpy(np.frombuffer(raw, dtype=np.float32).copy()).unsqueeze(0)
    total_samples = wav.shape[1]
    print(f"audio: {total_samples / SAMPLE_RATE:.2f}s at {SAMPLE_RATE} Hz")

    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=False).to(device).eval()
    tokenizer = bundle.get_tokenizer()
    aligner = bundle.get_aligner()

    # Emission in chunks so a full-length song doesn't blow up activation memory.
    chunk = CHUNK_SECONDS * SAMPLE_RATE
    parts = []
    with torch.inference_mode():
        for start in range(0, total_samples, chunk):
            piece = wav[:, start:start + chunk].to(device)
            emission, _ = model(piece)
            parts.append(emission.cpu())
            print(f"  emission {start / SAMPLE_RATE:6.1f}s -> {emission.shape[1]} frames")
    emission = torch.cat(parts, dim=1)
    num_frames = emission.shape[1]
    ratio = total_samples / num_frames
    print(f"emission: {num_frames} frames, {ratio / SAMPLE_RATE * 1000:.2f} ms per frame")

    tokens = tokenizer([t for _, _, t, _ in flat])
    with torch.inference_mode():
        spans = aligner(emission[0], tokens)
    assert len(spans) == len(flat), f"{len(spans)} spans for {len(flat)} words"

    new_times = {}
    for (si, wi, token, w), span in zip(flat, spans):
        start = ratio * span[0].start / SAMPLE_RATE
        end = ratio * span[-1].end / SAMPLE_RATE
        score = sum(s.score * (s.end - s.start) for s in span) / max(1, span[-1].end - span[0].start)
        new_times[(si, wi)] = (start, end, score)

    # Report, then write an updated copy.
    print(f"\n{'seg':>3} {'old start':>9} {'new start':>9} {'shift':>7} {'score':>6}  text")
    for si, seg in enumerate(segments):
        words = seg.get("words") or []
        if not words:
            continue
        firsts = [new_times[(si, wi)] for wi in range(len(words)) if (si, wi) in new_times]
        if not firsts:
            continue
        ns = firsts[0][0]
        print(f"{si:>3} {seg['start_time']:>9.2f} {ns:>9.2f} {ns - seg['start_time']:>+7.2f} "
              f"{firsts[0][2]:>6.2f}  {seg['text'][:34]}")

    for si, seg in enumerate(segments):
        words = seg.get("words") or []
        for wi, w in enumerate(words):
            if (si, wi) in new_times:
                s, e, _ = new_times[(si, wi)]
                w["start_time"] = round(s, 3)
                w["end_time"] = round(e, 3)
        # Punctuation-only tokens (a bare dash) have no sound to align to. Left on
        # their old timings they would sit in the middle of the line pointing at the
        # wrong moment, so collapse them onto the previous word's end instead.
        for wi, w in enumerate(words):
            if (si, wi) in new_times:
                continue
            anchor = None
            for back in range(wi - 1, -1, -1):
                if (si, back) in new_times:
                    anchor = words[back]["end_time"]
                    break
            if anchor is None:
                for fwd in range(wi + 1, len(words)):
                    if (si, fwd) in new_times:
                        anchor = words[fwd]["start_time"]
                        break
            if anchor is not None:
                w["start_time"] = anchor
                w["end_time"] = anchor
        if words:
            seg["start_time"] = words[0]["start_time"]
            seg["end_time"] = words[-1]["end_time"]

    data["corrected_segments"] = segments
    # CorrectionResult.from_dict requires this key. The line resizer re-runs over
    # corrected_segments downstream anyway, so seed it with the aligned copy rather
    # than leaving stale pre-alignment timings behind.
    if "resized_segments" in data:
        data["resized_segments"] = json.loads(json.dumps(segments))
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    print(f"\nwritten: {OUT}")


if __name__ == "__main__":
    main()
