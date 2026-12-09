"""Build a corrections file from the reference lyric sheet plus forced alignment.

The usual path patches Whisper's transcript against the reference: it anchors where
the two already agree and tries to mend the gaps between anchors, so wherever the
transcript is far off there is no anchor and the reference words never land. That is
what leaves work for a human reviewer.

Here the sheet is taken as the text outright and only the timing comes from audio:
every reference word is force-aligned against the isolated vocal, then the words are
regrouped into the sheet's own lines. The result has exactly as many lines as the
sheet, spelled as written.

Usage:
  align_reference.py "<track base name>" [--sheet PATH] [--out PATH] [--dry-run]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import uuid

import numpy as np
import torch
import torchaudio

SAMPLE_RATE = 16000
CHUNK_SECONDS = 60


def sheet_lines(path):
    lines = []
    for raw in open(path, encoding="utf-8"):
        text = raw.strip()
        if text:
            lines.append(text)
    return lines


# MMS_FA spells in a-z only, so Cyrillic has to be romanized before it can be aligned;
# the sheet keeps its own spelling and only this shadow copy is transliterated. Values
# are phonetic rather than any official standard - the aligner is matching sounds.
TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    # Macedonian letters, kept so earlier tracks still align the same way.
    "ѓ": "gj", "ѕ": "dz", "ј": "j", "љ": "lj", "њ": "nj", "ќ": "kj", "џ": "dj",
}


def token_for(word):
    """Reduce a display word to the MMS alphabet (a-z, apostrophe). '' if nothing left."""
    t = word.lower().replace("’", "'")
    t = "".join(TRANSLIT.get(ch, ch) for ch in t)
    t = re.sub(r"[^a-z']", "", t)
    return t.strip("'")


def load_vocals(track_dir):
    stems = os.path.join(track_dir, "stems")
    name = next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n)
    path = os.path.join(stems, name)
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1",
         "-ar", str(SAMPLE_RATE), "-"],
        check=True, stdout=subprocess.PIPE,
    ).stdout
    wav = torch.from_numpy(np.frombuffer(raw, dtype=np.float32).copy()).unsqueeze(0)
    return path, wav


def align(wav, tokens, device, ignore=()):
    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=False).to(device).eval()
    tokenizer = bundle.get_tokenizer()
    aligner = bundle.get_aligner()

    total = wav.shape[1]
    chunk = CHUNK_SECONDS * SAMPLE_RATE
    parts = []
    with torch.inference_mode():
        for start in range(0, total, chunk):
            emission, _ = model(wav[:, start:start + chunk].to(device))
            parts.append(emission.cpu())
    emission = torch.cat(parts, dim=1)
    ratio = total / emission.shape[1]

    # Telling the aligner to ignore a stretch, rather than cutting it out of the audio.
    # CTC walks its path through a blank symbol wherever nothing is being spelled, so
    # pinning blank to certainty across those frames forces the path to cross them
    # without spending a word. The emission itself was computed on the intact signal,
    # so the model keeps its context either side - which cutting the waveform destroys -
    # and every timestamp stays on the original clock, with no offsets to undo.
    if ignore:
        frames_per_second = emission.shape[1] / (total / SAMPLE_RATE)
        blanked = 0
        for a, b in ignore:
            f0 = max(0, int(a * frames_per_second))
            f1 = min(emission.shape[1], int(b * frames_per_second) + 1)
            if f1 <= f0:
                continue
            emission[0, f0:f1, :] = -30.0   # log-prob floor for every real symbol
            emission[0, f0:f1, 0] = 0.0     # blank held at certainty
            blanked += f1 - f0
        print(f"ignored {len(ignore)} stretches, {blanked} frames "
              f"({blanked / frames_per_second:.2f}s) forced to blank")

    with torch.inference_mode():
        spans = aligner(emission[0], tokenizer(tokens))
    return spans, ratio


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--sheet")
    ap.add_argument("--out")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--ignore", default="",
                    help="stretches to pass over, e.g. 52.4-53.8,61.6-62.9")
    args = ap.parse_args()

    track_dir = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    lyrics_dir = os.path.join(track_dir, "lyrics")
    sheet = args.sheet or os.path.join(lyrics_dir, f"{args.base} (Lyrics File).txt")
    template = os.path.join(lyrics_dir, f"{args.base} (Lyrics Corrections).json")
    out = args.out or template

    lines = sheet_lines(os.path.expanduser(sheet))
    print(f"reference sheet: {len(lines)} lines")

    # Flatten to words, remembering the line each belongs to, and which ones have no
    # sound of their own to align (bare punctuation).
    flat = []
    for li, line in enumerate(lines):
        for word in line.split():
            flat.append({"line": li, "text": word, "token": token_for(word)})
    alignable = [w for w in flat if w["token"]]
    print(f"words: {len(flat)} total, {len(alignable)} alignable")
    skipped = [w["text"] for w in flat if not w["token"]]
    if skipped:
        print(f"  no-sound tokens carried through: {skipped}")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    vocals, wav = load_vocals(track_dir)
    print(f"vocals: {os.path.basename(vocals)}  {wav.shape[1] / SAMPLE_RATE:.2f}s  device={device}")

    ignore = []
    for part in args.ignore.split(","):
        part = part.strip()
        if part:
            a, b = (float(v) for v in part.split("-"))
            ignore.append((a, b))
    spans, ratio = align(wav, [w["token"] for w in alignable], device, ignore)
    assert len(spans) == len(alignable), f"{len(spans)} spans for {len(alignable)} words"

    for w, span in zip(alignable, spans):
        w["start"] = ratio * span[0].start / SAMPLE_RATE
        w["end"] = ratio * span[-1].end / SAMPLE_RATE
        w["score"] = float(np.mean([s.score for s in span]))

    # Punctuation-only tokens sit at the previous word's end.
    last_end = 0.0
    for w in flat:
        if "start" in w:
            last_end = w["end"]
        else:
            w["start"] = w["end"] = last_end
            w["score"] = 0.0

    segments = []
    for li, line in enumerate(lines):
        words = [w for w in flat if w["line"] == li]
        seg_words = [
            {
                "id": uuid.uuid4().hex,
                "text": w["text"],
                "start_time": round(w["start"], 3),
                "end_time": round(w["end"], 3),
                "confidence": round(w["score"], 4),
                "created_during_correction": True,
                "singer": None,
            }
            for w in words
        ]
        segments.append(
            {
                "id": uuid.uuid4().hex,
                "text": line,
                "words": seg_words,
                "start_time": seg_words[0]["start_time"],
                "end_time": seg_words[-1]["end_time"],
                "singer": None,
            }
        )

    print(f"\n{'#':>3} {'start':>8} {'end':>8} {'dur':>6} {'score':>6}  words")
    for i, s in enumerate(segments):
        dur = s["end_time"] - s["start_time"]
        score = np.mean([w["confidence"] for w in s["words"]])
        print(f"{i:>3} {s['start_time']:>8.2f} {s['end_time']:>8.2f} {dur:>6.2f} {score:>6.2f}  {len(s['words'])}")

    if args.dry_run:
        print("\ndry run, nothing written")
        return

    if os.path.exists(template):
        with open(template, encoding="utf-8") as fh:
            data = json.load(fh)
    else:
        # A track that has never been through the stock pipeline has no corrections file
        # to borrow a shape from. Nothing in it is needed except the envelope, so build
        # the envelope: requiring a previous run would mean transcribing a song whose
        # words are already known.
        print("no existing corrections file — starting a fresh one")
        data = {
            "corrections": [], "corrections_made": 0, "confidence": 1.0,
            "reference_lyrics": {}, "anchor_sequences": [], "gap_sequences": [],
            "metadata": {}, "correction_steps": [],
            "word_id_map": {}, "segment_id_map": {},
        }
    data["original_segments"] = json.loads(json.dumps(segments))
    data["corrected_segments"] = segments
    data["resized_segments"] = json.loads(json.dumps(segments))
    data["corrections"] = []
    data["corrections_made"] = 0
    data["confidence"] = 1.0
    md = data.setdefault("metadata", {})
    md["correction_type"] = "reference_forced_alignment"
    md["reason"] = "reference sheet taken as text, timings force-aligned to the vocal stem"
    md["total_words"] = len(flat)
    md["reference_sheet_lines"] = len(lines)

    with open(out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    print(f"\nwritten: {out}")


if __name__ == "__main__":
    main()
