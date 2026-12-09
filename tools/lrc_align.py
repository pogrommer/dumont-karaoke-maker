"""Word timings from a synced LRC (LRCLIB): line starts from the file, words from the audio.

An LRC gives when each line starts and nothing finer. Whole-track alignment has the words
but no anchors, and that is how it goes wrong: identical lines in a row give it nothing to
hold on to, so it seats the first line on a later repeat and pushes the rest past the end
of the song (CLAUDE.md, "Подряд идущие одинаковые строки"). Here each line is aligned only
inside its own window - from its LRC start to the next line's - so a mistake cannot leave
the line it was made in, and repeats cannot slide.

The LRC was timed against somebody's copy of the song; ours may start earlier or later.
--auto-offset slides the line spans over the loudness of our vocal stem (the same search
usdb_import.py uses) and applies the best constant shift first.

A window too short for its words, or a line the aligner cannot spell (no a-z after
transliteration), falls back to sharing the line's span out by letter count, and the
report says which lines did. Either way this is a draft for the timing editor.

Usage:
  lrc_align.py "<track>" <file.lrc | lrclib.json> [--offset S] [--auto-offset] [--dry-run]
"""
import argparse
import json
import os
import re
import shutil
import sys
import uuid
from datetime import datetime

import numpy as np
import torch
import torchaudio

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from align_reference import SAMPLE_RATE, CHUNK_SECONDS, load_vocals, token_for  # noqa: E402
from line_anchors import with_sheet, regroup_segments
from usdb_import import PAGE_GAP, PAGE_LINES, best_offset, vocal_envelope      # noqa: E402

ROOT = os.path.expanduser("~/karaoke-gen/output")
LEAD = 0.30          # a line may start this much before its LRC mark
LAST_LINE = 8.0      # window for the final line, which has no next mark
SEC_PER_WORD = 0.45  # rough pace, only for the envelope match and the fallback


def read_lrc(path):
    text = open(path, encoding="utf-8").read()
    if path.endswith(".json"):
        text = json.loads(text).get("syncedLyrics") or ""
    entries = []
    for raw in text.splitlines():
        stamps = re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", raw)
        words = re.sub(r"\[[^\]]*\]", "", raw).strip()
        for mm, ss in stamps:              # "[00:12.00][01:40.00]chorus" = the line twice
            entries.append((int(mm) * 60 + float(ss), words))
    entries.sort(key=lambda e: e[0])
    return entries


def emissions(wav, device):
    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=False).to(device).eval()
    parts = []
    with torch.inference_mode():
        for start in range(0, wav.shape[1], CHUNK_SECONDS * SAMPLE_RATE):
            e, _ = model(wav[:, start:start + CHUNK_SECONDS * SAMPLE_RATE].to(device))
            parts.append(e.cpu())
    emission = torch.cat(parts, dim=1)[0]
    return emission, wav.shape[1] / emission.shape[0] / SAMPLE_RATE   # seconds per frame


def align_lines(sung, emission, spf, total_s, tokenizer, aligner):
    """Per line: [(start, end)] per word or None, and the line's mean token score."""
    out = []
    for i, (t, text) in enumerate(sung):
        w0 = max(0.0, t - LEAD)
        w1 = sung[i + 1][0] if i + 1 < len(sung) else min(total_s, t + LAST_LINE)
        f0, f1 = int(w0 / spf), max(int(w0 / spf) + 1, int(w1 / spf))
        toks = [token_for(w) for w in text.split()]
        alignable = [k for k in toks if k]
        if not alignable or f1 - f0 <= 2 * sum(len(k) for k in alignable):
            out.append((None, None))
            continue
        try:
            with torch.inference_mode():
                spans = aligner(emission[f0:f1], tokenizer(alignable))
        except Exception:
            out.append((None, None))
            continue
        it, timed, last = iter(spans), [], w0
        scores = []
        for k in toks:
            if k:
                sp = next(it)
                a, b = w0 + sp[0].start * spf, w0 + sp[-1].end * spf
                scores += [s.score for s in sp]
                timed.append((a, b))
                last = b
            else:
                timed.append((last, last))   # bare punctuation sits on the word before
        out.append((timed, float(np.mean(scores))))
    return out


def fit_offset(sung, emission, spf, total_s, tokenizer, aligner, around):
    """The constant shift at which the words are heard most confidently inside their lines.

    Loudness matching only gets near (lines are long, pauses short); the aligner's own
    confidence is what peaks when every line sits on its singing.
    """
    def score(off):
        moved = [(max(0.0, t + off), s) for t, s in sung]
        vals = [sc for _, sc in align_lines(moved, emission, spf, total_s, tokenizer, aligner)
                if sc is not None]
        return float(np.mean(vals)) if vals else -1e9

    best = max(np.arange(around - 3.0, around + 3.0001, 0.25), key=score)
    return float(max(np.arange(best - 0.25, best + 0.2501, 0.05), key=score))


def spread(words, t0, t1):
    """Fallback: share [t0, t1] out by letter count."""
    weights = [max(1, len(w)) for w in words]
    total, t, out = sum(weights), t0, []
    for w, k in zip(words, weights):
        d = (t1 - t0) * k / total
        out.append((t, t + d))
        t += d
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("lrc")
    ap.add_argument("--sheet", help="Use current sheet text, keeping imported line times")
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--offset", type=float, default=0.0)
    ap.add_argument("--auto-offset", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not args.base.strip() or not os.path.isdir(os.path.join(ROOT, args.base)):
        raise SystemExit(f"нет папки трека: output/{args.base!r}")

    track = os.path.join(ROOT, args.base)
    entries = read_lrc(args.lrc)
    if args.sheet:
        try:
            entries = with_sheet(entries, open(args.sheet, encoding="utf-8").read())
        except ValueError as e:
            raise SystemExit(str(e))
    sung = [(t * args.scale, s) for t, s in entries if s]
    if not sung:
        raise SystemExit("в LRC нет строк с текстом и временем")
    print(f"LRC: строк с текстом {len(sung)}")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    vocals, wav = load_vocals(track)
    total_s = wav.shape[1] / SAMPLE_RATE
    print(f"вокал: {os.path.basename(vocals)}  {total_s:.2f}s  device={device}")
    if not args.auto_offset and (sung[0][0] + args.offset < -0.0001
                                 or sung[-1][0] + args.offset >= total_s):
        raise SystemExit("Подвиньте якоря: метки строк должны попадать в дорожку")
    emission, spf = emissions(wav, device)
    bundle = torchaudio.pipelines.MMS_FA
    tokenizer, aligner = bundle.get_tokenizer(), bundle.get_aligner()

    shift = args.offset
    if args.auto_offset:
        spans = []
        for i, (t, s) in enumerate(sung):
            nxt = sung[i + 1][0] if i + 1 < len(sung) else t + LAST_LINE
            spans.append({"start": t, "end": min(nxt, t + len(s.split()) * SEC_PER_WORD + 0.3)})
        rough = best_offset(spans, vocal_envelope(track))
        found = fit_offset([(t + shift, s) for t, s in sung], emission, spf, total_s,
                           tokenizer, aligner, rough)
        print(f"автосдвиг: по громкости {rough:+.2f} с, по уверенности выравнивания {found:+.2f} с")
        shift += found
    sung = [(max(0.0, t + shift), s) for t, s in sung]

    segments, fallback = [], []
    for i, ((t, text), (timed, _)) in enumerate(
            zip(sung, align_lines(sung, emission, spf, total_s, tokenizer, aligner))):
        words = text.split()
        if timed is None:
            fallback.append(i)
            nxt = sung[i + 1][0] if i + 1 < len(sung) else t + LAST_LINE
            timed = spread(words, t, min(nxt, t + len(words) * SEC_PER_WORD + 0.3))
        seg_words = [{"id": uuid.uuid4().hex, "text": w, "start_time": round(a, 3),
                      "end_time": round(max(a, b), 3), "confidence": None,
                      "created_during_correction": True, "singer": None}
                     for w, (a, b) in zip(words, timed)]
        segments.append({"id": uuid.uuid4().hex, "text": text, "words": seg_words,
                         "start_time": seg_words[0]["start_time"],
                         "end_time": seg_words[-1]["end_time"], "singer": None})

    print(f"\n{'#':>3} {'LRC':>8} {'start':>8} {'end':>8}  words")
    for i, ((t, _), s) in enumerate(zip(sung, segments)):
        mark = "  поровну" if i in fallback else ""
        print(f"{i:>3} {t:>8.2f} {s['start_time']:>8.2f} {s['end_time']:>8.2f}  {len(s['words'])}{mark}")
    print(f"\nсдвиг {shift:+.2f} с; по звуку выровнено строк {len(segments) - len(fallback)}, "
          f"поровну по буквам {len(fallback)}")
    if args.dry_run:
        print("пробный прогон, ничего не записано")
        return

    sheet, page = [], 0
    for i, s in enumerate(segments):
        if i and (s["start_time"] - segments[i - 1]["end_time"] >= PAGE_GAP or page >= PAGE_LINES):
            sheet.append("")
            page = 0
        sheet.append(s["text"])
        page += 1
    if args.sheet:
        segments = regroup_segments(segments, open(args.sheet, encoding="utf-8").read())
    lyr = os.path.join(track, "lyrics")
    os.makedirs(lyr, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    sheet_path = os.path.join(lyr, f"{args.base} (Lyrics File).txt")
    corr_path = os.path.join(lyr, f"{args.base} (Lyrics Corrections).json")
    for p in (sheet_path, corr_path):
        if os.path.exists(p):
            shutil.copy2(p, f"{p}.bak-{stamp}")
    if not args.sheet:
        with open(sheet_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(sheet) + "\n")
    data = {"corrections": [], "corrections_made": 0, "confidence": 1.0,
            "reference_lyrics": {}, "anchor_sequences": [], "gap_sequences": [],
            "correction_steps": [], "word_id_map": {}, "segment_id_map": {},
            "metadata": {"correction_type": "lrc_anchored_alignment",
                         "reason": "LRC line starts as anchors, words aligned inside each line",
                         "offset_seconds": shift, "time_scale": args.scale, "fallback_lines": fallback,
                         "reference_sheet_lines": len(segments)}}
    data["original_segments"] = json.loads(json.dumps(segments))
    data["corrected_segments"] = segments
    data["resized_segments"] = json.loads(json.dumps(segments))
    with open(corr_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    print(f"записано: {os.path.basename(sheet_path)}, {os.path.basename(corr_path)}")


if __name__ == "__main__":
    main()
