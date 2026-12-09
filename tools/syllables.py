"""Syllable times measured inside each word, for syllable-by-syllable highlight.

Where a word sits is the aligner's business and is settled before this runs - by
lrc_align.py, align_words.py, USDB or the timing editor. Inside the word the aligner
knows more than it reports: MMS is a character model, so it hears where each letter
starts, and a syllable boundary is just the start of the syllable's first letter. Here
each word's letters are aligned again inside the word's own span (padded a little, so
a clipped first consonant can still be found), and the word is cut there. Nothing is
shared out by letter count unless the model has nothing to go on (a span too short
for its letters, a word with no letters it knows), and those words are counted.

Syllables timed by hand - a USDB chart, the timing editor - are left alone unless
--force. A word's syllables live on the word: "syllables" [{text, start_time,
end_time}] and "syllables_from" ("mms" | "usdb" | "hand").

Usage:
  syllables.py "<track>" [--force] [--dry-run]
"""
import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime

import torch
import torchaudio

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from align_reference import TRANSLIT  # noqa: E402
from karaoke_gen.lyrics_transcriber.output.ass.lyrics_line import _syllables  # noqa: E402

ROOT = os.path.expanduser("~/karaoke-gen/output")
PAD = 0.06          # seconds searched either side of the word's own span
MIN_SYL = 0.03      # no syllable shorter than this
HAND = ("usdb", "hand")


def char_tokens(c):
    """What one display character becomes in the MMS alphabet: letters only here -
    an apostrophe is a boundary nobody sings."""
    c = c.lower()
    return re.sub(r"[^a-z]", "", TRANSLIT.get(c, c))


def split(text):
    """The word's syllables as display text (punctuation stays attached). [] = one."""
    parts = _syllables(text)
    return parts if len(parts) > 1 and "".join(parts) == text else []


def even(parts, start, end):
    """Fallback only: share the span by letter count."""
    weights = [max(1, sum(c.isalpha() for c in p)) for p in parts]
    total, t, out = sum(weights), start, []
    for p, w in zip(parts, weights):
        d = (end - start) * w / total
        out.append({"text": p, "start_time": round(t, 3), "end_time": round(t + d, 3)})
        t += d
    out[-1]["end_time"] = round(end, 3)
    return out


def rescale(word, start, end):
    """The word moved or stretched by hand: carry its syllables along in proportion."""
    syl = word.get("syllables")
    if not syl:
        return
    a0, b0 = syl[0]["start_time"], syl[-1]["end_time"]
    k = (end - start) / (b0 - a0) if b0 > a0 else 0
    for s in syl:
        s["start_time"] = round(start + (s["start_time"] - a0) * k, 3)
        s["end_time"] = round(start + (s["end_time"] - a0) * k, 3)
    syl[0]["start_time"], syl[-1]["end_time"] = round(start, 3), round(end, 3)


def valid(word):
    """Syllables that no longer spell the word (the word was retyped) are dropped."""
    syl = word.get("syllables")
    if syl and "".join(s["text"] for s in syl) != word["text"]:
        word.pop("syllables", None)
        word.pop("syllables_from", None)
    return bool(word.get("syllables"))


class Measurer:
    def __init__(self, emission, spf):
        """emission: [frames, vocab] for the whole vocal; spf: seconds per frame."""
        bundle = torchaudio.pipelines.MMS_FA
        self.emission, self.spf = emission, spf
        self.tokenizer, self.aligner = bundle.get_tokenizer(), bundle.get_aligner()

    def word(self, text, start, end):
        """[{text, start_time, end_time}] measured, or even-shared with measured=False,
        or None for a one-syllable word. Returns (syllables, measured)."""
        parts = split(text)
        if not parts:
            return None, False
        letters = [char_tokens(c) for c in text]
        tokens = "".join(letters)
        firsts, at = [], 0
        for p in parts:
            n = sum(len(char_tokens(c)) for c in p)
            firsts.append(at if n else None)
            at += n
        need = len(tokens) + sum(a == b for a, b in zip(tokens, tokens[1:]))
        f0 = max(0, int((start - PAD) / self.spf))
        f1 = min(self.emission.shape[0], int((end + PAD) / self.spf) + 1)
        if not tokens or f1 - f0 < need + 1:
            return even(parts, start, end), False
        try:
            with torch.inference_mode():
                spans = self.aligner(self.emission[f0:f1], self.tokenizer([tokens]))[0]
        except Exception:
            return even(parts, start, end), False
        heard = [(f0 + s.start) * self.spf for s in spans]
        cuts = [start]
        for k in range(1, len(parts)):
            cuts.append(heard[firsts[k]] if firsts[k] is not None else None)
        cuts.append(end)
        # a syllable with no letters the model knows sits halfway between its neighbours
        for k in range(1, len(cuts) - 1):
            if cuts[k] is None:
                nxt = next(c for c in cuts[k + 1:] if c is not None)
                cuts[k] = (cuts[k - 1] + nxt) / 2
        # inside the word, in order, none shorter than MIN_SYL (as far as the word allows)
        n = len(parts)
        floor = min(MIN_SYL, (end - start) / n)
        for k in range(1, n):
            lo, hi = cuts[k - 1] + floor, end - floor * (n - k)
            cuts[k] = min(max(cuts[k], lo), hi)
        return [{"text": p, "start_time": round(a, 3), "end_time": round(b, 3)}
                for p, a, b in zip(parts, cuts, cuts[1:])], True

    def segments(self, segments, force=False, only=None):
        """Measure every word (or the lines whose index is in `only`). Counts back."""
        done = fallback = kept = 0
        for i, seg in enumerate(segments):
            if only is not None and i not in only:
                continue
            for w in seg.get("words") or []:
                if w.get("syllables_from") in HAND and valid(w) and not force:
                    kept += 1
                    continue
                syl, measured = self.word(w["text"], w["start_time"], w["end_time"])
                if syl is None:
                    w.pop("syllables", None)
                    w.pop("syllables_from", None)
                    continue
                w["syllables"], w["syllables_from"] = syl, "mms"
                done += measured
                fallback += not measured
        return {"measured": done, "shared": fallback, "kept": kept}


def emissions(wav, device, chunk_s=60, sr=16000):
    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=False).to(device).eval()
    parts = []
    with torch.inference_mode():
        for start in range(0, wav.shape[1], chunk_s * sr):
            e, _ = model(wav[:, start:start + chunk_s * sr].to(device))
            parts.append(e.cpu())
    emission = torch.cat(parts, dim=1)[0]
    return emission, wav.shape[1] / emission.shape[0] / sr


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base")
    ap.add_argument("--force", action="store_true", help="re-measure hand-timed syllables too")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    from align_reference import load_vocals

    track = os.path.join(ROOT, args.base)
    path = os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json")
    data = json.load(open(path, encoding="utf-8"))
    device = "cuda" if torch.cuda.is_available() else "cpu"
    _, wav = load_vocals(track)
    emission, spf = emissions(wav, device)
    counts = Measurer(emission, spf).segments(data["corrected_segments"], force=args.force)
    print(f"слоги: замерено слов {counts['measured']}, поделено по буквам {counts['shared']}, "
          f"ручные оставлены {counts['kept']}")
    if args.dry_run:
        for seg in data["corrected_segments"][:4]:
            print(" ".join("/".join(s["text"] for s in w["syllables"]) if w.get("syllables") else w["text"]
                           for w in seg["words"]))
        return
    data["resized_segments"] = json.loads(json.dumps(data["corrected_segments"]))
    shutil.copy2(path, f"{path}.bak-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    print("записано:", os.path.basename(path))


if __name__ == "__main__":
    main()
