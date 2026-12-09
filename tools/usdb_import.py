r"""Turn an UltraStar song file (as USDB serves it) into this track's lyrics and timings.

USDB charts are timed by hand, syllable by syllable, which is what forced alignment only
approximates. So when a song is there, alignment and transcription are skipped: the
syllables are joined into words, the words into the chart's own lines, and the result is
written in the shape align_reference.py writes - the timing tool and everything after it
cannot tell the difference.

What does not carry over is the recording. A chart is timed against whatever file its
author had, and #GAP puts beat 0 somewhere in that file; ours may have a longer intro or a
different master. --auto-offset finds the shift by sliding the chart's note-on envelope
over the loudness of our own vocal stem and keeping the best match. It moves everything by
one constant, so a different edit of the song (cut verse, tempo change) still needs the
timing tool - which is where the operator goes next anyway.

UltraStar in brief:  #BPM, #GAP (ms) in the header;  ": beat len pitch text" a note
(also "*" golden, "F" freestyle, "R"/"G" rap);  "- beat" a line break;  "P1"/"P2" duet
parts;  "E" end. Time of a beat = GAP + beat * 60 / (BPM * 4). A syllable that starts
with a space starts a new word; "~" holds the previous syllable.

Usage:
  usdb_import.py "<track>" <song.txt> [--offset S | --auto-offset] [--dry-run]
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import uuid
from datetime import datetime

import numpy as np

ROOT = os.path.expanduser("~/karaoke-gen/output")
PAGE_GAP = 3.0       # a pause this long between lines starts a new page
PAGE_LINES = 4       # ... and so does a page that is already this full
ENV_RATE = 100       # envelope samples per second for --auto-offset
SEARCH = 15.0        # how far, in seconds, --auto-offset looks each way


def read_text(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def parse(text):
    """Header dict and a list of lines; each line is a list of (start, end, text, singer)."""
    head, lines, cur = {}, [], []
    singer = None
    for raw in text.splitlines():
        s = raw.rstrip("\r\n")
        if s.startswith("#") and ":" in s:
            k, v = s[1:].split(":", 1)
            head[k.strip().upper()] = v.strip()
            continue
        if not s.strip():
            continue
        tag = s[0]
        if tag in "P" and s[1:].strip().isdigit():
            if cur:
                lines.append(cur)
                cur = []
            singer = int(s[1:].strip())
            continue
        if tag == "E":
            break
        if tag == "-":
            if cur:
                lines.append(cur)
                cur = []
            continue
        if tag in ":*FRG":
            m = re.match(r"^.\s*(-?\d+)\s+(\d+)\s+(-?\d+)\s?(.*)$", s)
            if not m:
                continue
            beat, length, _pitch, syl = int(m[1]), int(m[2]), m[3], m[4]
            cur.append((beat, beat + length, syl, singer))
    if cur:
        lines.append(cur)
    bpm = float(head.get("BPM", "0").replace(",", "."))
    gap = float(head.get("GAP", "0").replace(",", ".")) / 1000.0
    if bpm <= 0:
        raise SystemExit("в файле нет #BPM")
    beat_s = 60.0 / (bpm * 4)
    timed = [[(gap + b0 * beat_s, gap + b1 * beat_s, syl, sg) for b0, b1, syl, sg in ln]
             for ln in lines]
    timed.sort(key=lambda ln: ln[0][0])   # duet parts come one after another in the file
    return head, timed


def words_of(line):
    """Join syllables into words. A leading space (or the previous trailing one) breaks."""
    words = []
    for start, end, syl, singer in line:
        held = syl.strip() in ("~", "-") or syl.strip().startswith("~")
        text = syl.replace("~", "")
        new_word = (not words or syl.startswith(" ") or words[-1]["trail"]) and not held
        # the chart's own syllables are kept on the word ("syl"): they are hand-timed, and
        # the syllable is the smallest unit the highlight works in; a held "~" note
        # lengthens the syllable before it
        if new_word and text.strip():
            words.append({"text": text.strip(), "start": start, "end": end,
                          "singer": singer, "trail": syl.endswith(" "),
                          "syl": [[text.strip(), start, end]]})
        elif words:
            words[-1]["text"] += text.strip()
            words[-1]["end"] = max(words[-1]["end"], end)
            words[-1]["trail"] = syl.endswith(" ")
            if text.strip():
                words[-1]["syl"].append([text.strip(), start, end])
            else:
                words[-1]["syl"][-1][2] = max(words[-1]["syl"][-1][2], end)
    return [w for w in words if w["text"]]


def syllables_of(w):
    """The word's chart syllables as stored on a Word, butted end to start the way the
    highlight runs; None for a one-note word."""
    syl = w.get("syl") or []
    if len(syl) < 2:
        return None
    out = [{"text": t, "start_time": round(a, 3), "end_time": round(b, 3)} for t, a, b in syl]
    for cur, nxt in zip(out, out[1:]):
        cur["end_time"] = nxt["start_time"]
    out[0]["start_time"], out[-1]["end_time"] = w["start"], w["end"]
    return out


def vocal_envelope(track_dir):
    stems = os.path.join(track_dir, "stems")
    name = next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(stems, name),
                          "-f", "f32le", "-ac", "1", "-ar", "8000", "-"],
                         check=True, stdout=subprocess.PIPE).stdout
    a = np.frombuffer(raw, dtype=np.float32)
    hop = 8000 // ENV_RATE
    a = a[: len(a) // hop * hop].reshape(-1, hop)
    env = np.sqrt((a ** 2).mean(axis=1) + 1e-12)
    return np.log10(env + 1e-4)


def best_offset(words, env):
    """Shift (seconds) that best lines the chart's sung spans up with vocal loudness."""
    chart = np.zeros(len(env) + int(2 * SEARCH * ENV_RATE))
    pad = int(SEARCH * ENV_RATE)
    for w in words:
        a, b = int(w["start"] * ENV_RATE) + pad, int(w["end"] * ENV_RATE) + pad
        chart[max(a, 0):max(b, a + 1)] = 1.0
    e = (env - env.mean()) / (env.std() + 1e-9)
    best, best_score = 0.0, -1e18
    for k in range(-pad, pad + 1):
        seg = chart[pad - k: pad - k + len(e)]
        score = float(np.dot(seg[: len(e)], e[: len(seg)]))
        if score > best_score:
            best, best_score = k / ENV_RATE, score
    return best


LANGS = {"english": "en", "german": "de", "deutsch": "de", "russian": "ru", "french": "fr",
         "spanish": "es", "italian": "it", "polish": "pl", "czech": "cs", "ukrainian": "uk",
         "serbian": "sr", "croatian": "hr", "bulgarian": "bg", "macedonian": "mk",
         "portuguese": "pt", "dutch": "nl", "swedish": "sv", "finnish": "fi", "norwegian": "no",
         "danish": "da", "japanese": "ja", "korean": "ko"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("txt")
    ap.add_argument("--offset", type=float, default=0.0, help="add this many seconds")
    ap.add_argument("--auto-offset", action="store_true",
                    help="find the shift against our own vocal stem")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not args.base.strip() or not os.path.isdir(os.path.join(ROOT, args.base)):
        raise SystemExit(f"нет папки трека: output/{args.base!r}")

    track = os.path.join(ROOT, args.base)
    lyr = os.path.join(track, "lyrics")
    os.makedirs(lyr, exist_ok=True)
    head, lines = parse(read_text(args.txt))
    print(f"{head.get('ARTIST', '?')} — {head.get('TITLE', '?')}: строк {len(lines)}, "
          f"BPM {head.get('BPM')}, GAP {head.get('GAP')} мс, язык {head.get('LANGUAGE', '?')}")
    duet = len({n[3] for ln in lines for n in ln if n[3] is not None}) > 1
    per_line = [words_of(ln) for ln in lines]
    per_line = [ws for ws in per_line if ws]
    flat = [w for ws in per_line for w in ws]

    shift = args.offset
    if args.auto_offset:
        found = best_offset(flat, vocal_envelope(track))
        print(f"автосдвиг по вокальному стему: {found:+.2f} с")
        shift += found
    for w in flat:
        w["start"] = round(max(0.0, w["start"] + shift), 3)
        w["end"] = round(max(w["start"], w["end"] + shift), 3)
        for s in w["syl"]:
            s[1], s[2] = max(0.0, s[1] + shift), max(0.0, s[2] + shift)

    # pages: the chart has line breaks but no pages, so cut on long pauses and full pages
    sheet, page = [], 0
    for i, ws in enumerate(per_line):
        if i and (ws[0]["start"] - per_line[i - 1][-1]["end"] >= PAGE_GAP or page >= PAGE_LINES):
            sheet.append("")
            page = 0
        sheet.append(" ".join(w["text"] for w in ws))
        page += 1

    segments = []
    for ws in per_line:
        seg_words = [{"id": uuid.uuid4().hex, "text": w["text"], "start_time": w["start"],
                      "end_time": w["end"], "confidence": 1.0,
                      "created_during_correction": True,
                      "singer": 2 if duet and w["singer"] == 2 else None,
                      **({"syllables": syllables_of(w), "syllables_from": "usdb"}
                         if syllables_of(w) else {})} for w in ws]
        segments.append({"id": uuid.uuid4().hex, "text": " ".join(w["text"] for w in ws),
                         "words": seg_words, "start_time": seg_words[0]["start_time"],
                         "end_time": seg_words[-1]["end_time"],
                         "singer": 2 if duet and ws[0]["singer"] == 2 else None})

    print(f"слов {len(flat)}, страниц {sheet.count('') + 1}, дуэт: {'да' if duet else 'нет'}, "
          f"сдвиг {shift:+.2f} с, первое слово {flat[0]['start']:.2f} с")
    if args.dry_run:
        print("пробный прогон, ничего не записано")
        return

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    sheet_path = os.path.join(lyr, f"{args.base} (Lyrics File).txt")
    corr_path = os.path.join(lyr, f"{args.base} (Lyrics Corrections).json")
    for p in (sheet_path, corr_path):
        if os.path.exists(p):
            shutil.copy2(p, f"{p}.bak-{stamp}")
    with open(sheet_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(sheet) + "\n")
    data = {"corrections": [], "corrections_made": 0, "confidence": 1.0,
            "reference_lyrics": {}, "anchor_sequences": [], "gap_sequences": [],
            "correction_steps": [], "word_id_map": {}, "segment_id_map": {},
            "metadata": {"correction_type": "usdb_import",
                         "reason": "UltraStar chart from USDB, syllables joined into words",
                         "usdb_header": head, "offset_seconds": shift,
                         "total_words": len(flat), "reference_sheet_lines": len(segments)}}
    data["original_segments"] = json.loads(json.dumps(segments))
    data["corrected_segments"] = segments
    data["resized_segments"] = json.loads(json.dumps(segments))
    with open(corr_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    lang = LANGS.get(head.get("LANGUAGE", "").split(",")[0].strip().lower(), "")
    print(f"записано: {os.path.basename(sheet_path)}, {os.path.basename(corr_path)}")
    print(f"LANGUAGE_CODE={lang}")


if __name__ == "__main__":
    main()
