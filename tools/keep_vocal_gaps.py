"""Put the voice back into the instrumental wherever no line is marked.

Separation removes every vocal, including the parts nobody sings along to: howls, ad-libs,
muttering between verses. Those belong in a karaoke mix - the room expects to hear them -
but the lines that are meant to be sung must stay clear.

The rule needs nothing marked by hand. A gap between two marked lines is, by definition,
a place with no lyric on screen, so the voice there cannot compete with anything: the
instrumental gets the vocal stem added back across it, with short fades so the seam does
not click.

Run without --apply to see what it would do.
"""
import argparse
import json
import os
import subprocess

import numpy as np

SR = 44100
FADE = 0.06          # seconds, so the gate opens and closes without a click


def decode(path, rate=SR, channels=2):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", str(channels),
         "-ar", str(rate), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    a = np.frombuffer(raw, dtype=np.float32).astype(np.float64)
    return a.reshape(-1, channels) if channels > 1 else a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--instrumental", help="filename within the track dir")
    ap.add_argument("--out", help="filename to write within the track dir")
    ap.add_argument("--pad", type=float, default=0.15,
                    help="keep the voice this long before and after each marked line, so "
                         "a breath taken into the line is not clipped off")
    ap.add_argument("--level", type=float, default=1.0,
                    help="how loud the returned voice is, 1 = as recorded")
    ap.add_argument("--min-gap", type=float, default=0.40,
                    help="ignore gaps shorter than this")
    ap.add_argument("--asr", help="raw transcription JSON: keep only the gaps in which it "
                                  "heard words - phrases come back, stubs do not")
    ap.add_argument("--min-words", type=int, default=2,
                    help="how many recognised words a gap needs with --asr")
    ap.add_argument("--ranges", help="explicit stretches to keep instead of the gaps, "
                                     "e.g. \"49.77-50.63,95.17-96.03\" - backing picked by "
                                     "ear, which may sit anywhere, lines included")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    stems = os.path.join(track, "stems")
    vox_name = next(n for n in sorted(os.listdir(stems)) if "(Vocals" in n)
    vox_path = os.path.join(stems, vox_name)
    inst_name = args.instrumental or next(
        n for n in sorted(os.listdir(track)) if n.startswith(f"{args.base} (Instrumental"))
    inst_path = os.path.join(track, inst_name)

    segs = json.load(open(f"{track}/lyrics/{args.base} (Lyrics Corrections).json",
                          encoding="utf-8"))["corrected_segments"]
    total = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
         inst_path], capture_output=True, text=True).stdout.strip())

    # The complement of the marked lines, padded so a line's own breath stays with it.
    busy = [(s["start_time"] - args.pad, s["end_time"] + args.pad) for s in segs]
    busy.sort()
    merged = []
    for a, b in busy:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    gaps, cursor = [], 0.0
    for a, b in merged:
        if a - cursor >= args.min_gap:
            gaps.append((cursor, a))
        cursor = max(cursor, b)
    if total - cursor >= args.min_gap:
        gaps.append((cursor, total))

    # The rule the operator gave: what is worth keeping is what can be recognised as
    # words. A sample or an ad-libbed phrase transcribes; the tail of a sung word
    # bleeding past its line, a breath, a howl, does not. So with a raw ASR file the
    # gap has to contain a few recognised words, or it stays clean instrumental.
    if args.asr:
        asr = json.load(open(os.path.expanduser(args.asr), encoding="utf-8"))
        words = [w for seg in asr["corrected_segments"] for w in seg.get("words") or []]
        shift = 3.0 if any("3... 2..." in seg["text"] for seg in asr["corrected_segments"]) else 0.0
        kept = []
        for a, b in gaps:
            inside = [w for w in words
                      if w["start_time"] - shift >= a and w["end_time"] - shift <= b
                      and w["text"].strip(".,!?")]
            if len(inside) >= args.min_words:
                kept.append((a, b))
        print(f"по словам ASR оставлено {len(kept)} из {len(gaps)} промежутков")
        gaps = kept

    # Stretches chosen by ear override the rule altogether: the operator has already
    # decided what belongs in the mix, and a backing echo can fall inside a marked line.
    if args.ranges:
        gaps = [tuple(float(x) for x in r.split("-")) for r in args.ranges.split(",")]
        print(f"отрезки заданы вручную: {len(gaps)}")

    # How much voice is actually in each gap, so the report says what will be heard.
    mono = decode(vox_path, 22050, 1)
    hop = 220
    n = len(mono) // hop
    db = 20 * np.log10(np.sqrt(np.array([np.mean(mono[i*hop:(i+1)*hop] ** 2)
                                         for i in range(n)])) + 1e-12)
    floor = np.percentile(db, 95) - 22

    print(f"строк {len(segs)}, промежутков {len(gaps)}, "
          f"порог голоса {floor:.1f} dB")
    heard = 0.0
    for a, b in gaps:
        i0, i1 = int(a * 100), min(n, int(b * 100))
        frac = float((db[i0:i1] > floor).mean()) if i1 > i0 else 0.0
        heard += (b - a) * frac
        flag = "  голос" if frac > 0.15 else ""
        print(f"  {a:7.2f}-{b:7.2f}  {b-a:6.2f} c   озвучено {frac:4.0%}{flag}")
    print(f"всего в промежутках {sum(b - a for a, b in gaps):.1f} c, "
          f"из них с голосом около {heard:.1f} c")

    if not args.apply:
        print("\nне применено; --apply чтобы собрать минусовку")
        return

    inst, vox = decode(inst_path), decode(vox_path)
    n_s = min(len(inst), len(vox))
    inst, vox = inst[:n_s], vox[:n_s]
    gate = np.zeros(n_s)
    fade = int(FADE * SR)
    for a, b in gaps:
        i0, i1 = max(0, int(a * SR) - fade), min(n_s, int(b * SR) + fade)
        if i1 <= i0:
            continue
        window = np.full(i1 - i0, args.level)
        ramp = np.linspace(0, 1, min(fade, len(window) // 2) or 1)
        window[:len(ramp)] *= ramp
        window[-len(ramp):] *= ramp[::-1]
        gate[i0:i1] = np.maximum(gate[i0:i1], window)

    mixed = inst + vox * gate[:, None]
    peak = np.abs(mixed).max()
    if peak > 1.0:
        mixed /= peak
        print(f"пик {peak:.3f} — микс приглушён, чтобы не срезало")

    out_name = args.out or f"{args.base} (Instrumental with gaps).flac"
    out_path = os.path.join(track, out_name)
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-", "-c:a", "flac", out_path],
        input=mixed.astype(np.float32).tobytes(), check=True)
    print(f"\nсобрано: {out_name}")


if __name__ == "__main__":
    main()
