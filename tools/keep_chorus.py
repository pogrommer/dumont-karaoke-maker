"""Put only the choir back into the instrumental, at a chosen level.

The inverse of keep_vocal_gaps.py: the voice is returned inside the marked lines that
match --pattern (the choral responses), and nowhere else. Windows are the lines' own
timings from the corrections file plus a pad, with short fades so nothing clicks and no
clipped word is left at a seam. Everything outside the windows stays as the separator
left it, so no other vocal survives.

Run without --apply to see the windows.
"""
import argparse, json, os, re, subprocess, sys
import numpy as np

SR = 44100
FADE = 0.08


def decode(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
        check=True, stdout=subprocess.PIPE).stdout
    return np.frombuffer(raw, dtype=np.float32).astype(np.float64).reshape(-1, 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--pattern", default=r"^Господи, помилуй!$")
    ap.add_argument("--pad", type=float, default=0.12)
    ap.add_argument("--level", type=float, default=0.5)
    ap.add_argument("--out", default=None, help="filename within the track dir")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    segs = json.load(open(os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json"),
                          encoding="utf-8"))["corrected_segments"]
    names = os.listdir(track)
    instrumental = next(n for n in sorted(names) if "(Instrumental model_" in n)
    vocals = next(n for n in sorted(os.listdir(os.path.join(track, "stems"))) if "(Vocals" in n)
    pat = re.compile(args.pattern)
    windows = [(s["start_time"] - args.pad, s["end_time"] + args.pad)
               for s in segs if pat.match(s["text"].strip())]
    # merge overlaps
    merged = []
    for a, b in sorted(windows):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    print(f"хор: {len(windows)} строк, {len(merged)} окон, уровень {args.level}")
    for a, b in merged:
        print(f"  {int(a // 60)}:{a % 60:05.2f} - {int(b // 60)}:{b % 60:05.2f}  ({b - a:.2f}s)")
    if not args.apply:
        print("не применено; --apply чтобы записать")
        return

    inst = decode(os.path.join(track, instrumental))
    voc = decode(os.path.join(track, "stems", vocals))
    n = min(len(inst), len(voc))
    inst, voc = inst[:n], voc[:n]
    gate = np.zeros(n)
    f = int(FADE * SR)
    ramp = np.linspace(0, 1, f)
    for a, b in merged:
        i0, i1 = max(0, int(a * SR)), min(n, int(b * SR))
        gate[i0:i1] = 1.0
        gate[i0:i0 + f] = np.minimum(gate[i0:i0 + f], ramp[:min(f, i1 - i0)])
        gate[max(i0, i1 - f):i1] = np.minimum(gate[max(i0, i1 - f):i1], ramp[::-1][-(i1 - max(i0, i1 - f)):])
    mix = inst + voc * gate[:, None] * args.level
    peak = np.abs(mix).max()
    if peak > 0.99:
        print(f"пик {peak:.3f}, нормализую до 0.99")
        mix *= 0.99 / peak
    out = args.out or instrumental.replace("(Instrumental model_", "(Instrumental with choir model_")
    path = os.path.join(track, out)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ac", "2", "-ar", str(SR),
                    "-i", "-", "-c:a", "flac", path],
                   input=mix.astype(np.float32).tobytes(), check=True)
    print("written", path)


if __name__ == "__main__":
    main()
