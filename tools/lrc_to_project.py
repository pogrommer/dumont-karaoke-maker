"""Start a project from an LRCLIB entry, synced or plain.

Lives here rather than in a scratch directory because the scratch directory has been
cleared twice mid-session, taking the script with it. Anything that will be wanted for
the next track belongs with the other tools.

An LRC gives a start for each line and no end, so the end comes from the vocal stem -
where the singing after that start actually stops - capped by the next line and by a
human pace. Plain lyrics give no times at all, so the lines are spread evenly across the
sung part of the song purely to hand the aligner a list of the right length and order;
the real timings arrive when align_span runs over it.
"""
import argparse
import json
import os
import re
import subprocess
import uuid

import numpy as np

SR = 16000
WIN = 0.05
SILENCE_DB = -32.0
MIN_SILENCE = 0.25
MIN_LINE = 0.6
GAP_BEFORE_NEXT = 0.05
SECONDS_PER_WORD = 0.9
PACE_ALLOWANCE = 1.2


def vocal_runs(track):
    stems = os.path.join(track, "stems")
    name = next((n for n in sorted(os.listdir(stems)) if "Vocals" in n), None)
    if not name:
        return None
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", os.path.join(stems, name),
         "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    wave = np.frombuffer(raw, dtype=np.float32)
    step = int(WIN * SR)
    n = len(wave) // step
    rms = np.sqrt((wave[:n * step].reshape(n, step).astype(np.float64) ** 2).mean(axis=1) + 1e-12)
    loud = 20 * np.log10(rms) > SILENCE_DB

    runs, start, quiet = [], None, 0.0
    for i, is_loud in enumerate(loud):
        t = i * WIN
        if is_loud:
            if start is None:
                start = t
            quiet = 0.0
        else:
            quiet += WIN
            if start is not None and quiet >= MIN_SILENCE:
                runs.append((start, t - quiet))
                start = None
    if start is not None:
        runs.append((start, len(loud) * WIN))
    return runs, len(loud) * WIN


def build(entries, runs, duration):
    segs = []
    for i, (start, text) in enumerate(entries):
        limit = entries[i + 1][0] - GAP_BEFORE_NEXT if i + 1 < len(entries) else None
        end = None
        if runs:
            for a, b in runs:
                if b > start + 0.05:
                    end = b if a <= start + 0.5 else min(b, a + 0.5)
                    break
        if end is None:
            end = start + 2.0
        end = min(end, start + len(text.split()) * SECONDS_PER_WORD + PACE_ALLOWANCE)
        if limit is not None:
            end = min(end, limit)
        end = max(end, start + MIN_LINE)

        word = {"id": uuid.uuid4().hex, "text": text,
                "start_time": round(start, 3), "end_time": round(end, 3),
                "confidence": None, "created_during_correction": False, "singer": None}
        segs.append({"id": uuid.uuid4().hex, "text": text, "words": [word],
                     "start_time": round(start, 3), "end_time": round(end, 3),
                     "singer": None})
    return segs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("lrc_json")
    ap.add_argument("--shift", type=float, default=0.0,
                    help="add this to every mark before anything else")
    ap.add_argument("--lines-out", default="~/karaoke-gen/input/lrc_lines.txt")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    data = json.load(open(os.path.expanduser(args.lrc_json), encoding="utf-8"))
    runs, duration = vocal_runs(track)

    synced = data.get("syncedLyrics") or ""
    entries = []
    for raw in synced.splitlines():
        m = re.match(r"\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)", raw)
        if m and m.group(3).strip():
            entries.append((int(m.group(1)) * 60 + float(m.group(2)) + args.shift,
                            m.group(3).strip()))

    if entries:
        entries.sort()
        print(f"метки времени есть: {len(entries)} строк, сдвиг {args.shift:+.2f}s")
    else:
        lines = [l.strip() for l in (data.get("plainLyrics") or "").splitlines() if l.strip()]
        first = runs[0][0] if runs else 0.0
        last = runs[-1][1] if runs else duration
        span = (last - first) / max(1, len(lines))
        entries = [(first + i * span, text) for i, text in enumerate(lines)]
        print(f"меток нет: {len(entries)} строк разложены ровно по {first:.1f}..{last:.1f}")

    segs = build(entries, runs, duration)
    payload = {
        "original_segments": json.loads(json.dumps(segs)),
        "corrected_segments": segs,
        "resized_segments": json.loads(json.dumps(segs)),
        "corrections": [], "corrections_made": 0, "confidence": 1.0,
        "reference_lyrics": {}, "anchor_sequences": [], "gap_sequences": [],
        "metadata": {"source": "lrclib", "line_level_only": True},
        "correction_steps": [], "word_id_map": {}, "segment_id_map": {},
    }
    out = os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json")
    json.dump(payload, open(out, "w", encoding="utf-8"), ensure_ascii=False)

    lines_path = os.path.expanduser(args.lines_out)
    open(lines_path, "w", encoding="utf-8").write(
        "\n".join(t for _, t in entries) + "\n")
    durs = [s["end_time"] - s["start_time"] for s in segs]
    print(f"записано {len(segs)} строк, медиана длительности "
          f"{sorted(durs)[len(durs) // 2]:.2f}s")
    print(f"текст для выравнивания: {lines_path}")


if __name__ == "__main__":
    main()
