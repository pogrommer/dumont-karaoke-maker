"""Re-colour every subtitle event by the hour of the song it falls in.

A track whose sky goes from dawn to dusk cannot keep one text colour: cream reads on a
purple sunrise and vanishes on a noon sky. The style still holds one set of colours -
the generator needs them - and this pass rewrites the finished .ass so that each line
carries its own, taken from the `day_text` keyframes in the track's style:

    "day_text": [[fraction, sung, unsung, outline], ...]

with colours as "r, g, b". Fraction is of the song's length; between keys the colours
are lerped, and a line keeps the colour of its own start time for its whole life.

Lyric lines get `\\1c \\2c \\3c` prepended: in ASS karaoke `\\1c` is what a word turns
into as it is sung and `\\2c` what it waits in, `\\3c` is the outline. Indicator
events - dots, the wait bar, the count - already carry an explicit `\\1c` in one of the
style's two colours; those are mapped to the same keyframed pair, so the dots above a
line and the words below it always agree.

Contrast is not lerped across the whole day. The keys are set in pairs close together
where the scheme flips from light-on-dark to dark-on-light, so only a line or two lands
in the crossing; anything smoother would hand a whole verse mid-grey text on a mid-grey
sky.
"""
import argparse
import json
import os
import re
import shutil
import subprocess


def rgb(text):
    return tuple(int(v) for v in text.split(",")[:3])


def ass_hex(c):
    """&HBBGGRR& body without the &H..& wrapper."""
    r, g, b = c
    return f"{b:02X}{g:02X}{r:02X}"


def lerp(a, b, k):
    return tuple(int(round(a[i] + (b[i] - a[i]) * k)) for i in range(3))


def colours_at(keys, f):
    f = min(max(f, 0.0), 1.0)
    for (f0, *c0), (f1, *c1) in zip(keys, keys[1:]):
        if f <= f1:
            k = (f - f0) / (f1 - f0) if f1 > f0 else 0.0
            return [lerp(c0[i], c1[i], k) for i in range(3)]
    return list(keys[-1][1:])


def seconds(stamp):
    h, m, s = stamp.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("style")
    ap.add_argument("--duration", type=float, help="song length; probed from the audio if absent")
    args = ap.parse_args()

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    path = os.path.join(track, "lyrics", f"{args.base} (Karaoke).ass")
    style = json.load(open(os.path.expanduser(args.style), encoding="utf-8"))
    karaoke = style["karaoke"]
    keys = [(k[0], rgb(k[1]), rgb(k[2]), rgb(k[3])) for k in style["day_text"]]

    duration = args.duration
    if not duration:
        audio = next(os.path.join(track, n) for n in sorted(os.listdir(track))
                     if n.endswith((".wav", ".flac")) and "stem" not in n.lower())
        duration = float(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", audio], capture_output=True, text=True).stdout.strip())

    base_sung = ass_hex(rgb(karaoke["primary_color"]))
    base_unsung = ass_hex(rgb(karaoke["secondary_color"]))

    out, touched = [], 0
    for line in open(path, encoding="utf-8"):
        if not line.startswith("Dialogue:"):
            out.append(line)
            continue
        # This generator writes six fields: Layer, Style, Start, End, MarginV, Text.
        parts = line.rstrip("\n").split(",", 5)
        start = seconds(parts[2])
        sung, unsung, outline = colours_at(keys, start / duration)
        text = parts[5]
        if "\\p1" in text:
            text = text.replace(f"\\1c&H{base_sung}&", f"\\1c&H{ass_hex(sung)}&")
            text = text.replace(f"\\1c&H{base_unsung}&", f"\\1c&H{ass_hex(unsung)}&")
            text = text.replace(f"\\c&H00{base_sung}&", f"\\c&H00{ass_hex(sung)}&")
            text = text.replace(f"\\c&H00{base_unsung}&", f"\\c&H00{ass_hex(unsung)}&")
            text = text.replace(f"\\3c&H00{base_sung}&", f"\\3c&H00{ass_hex(sung)}&")
            text = text.replace(f"\\3c&H00{base_unsung}&", f"\\3c&H00{ass_hex(unsung)}&")
        elif "\\1c" in text:
            text = re.sub(r"\\1c&H[0-9A-Fa-f]{6}&", f"\\\\1c&H{ass_hex(sung)}&", text)
            text = f"{{\\3c&H{ass_hex(outline)}&}}" + text
        else:
            text = (f"{{\\1c&H{ass_hex(sung)}&\\2c&H{ass_hex(unsung)}&"
                    f"\\3c&H{ass_hex(outline)}&}}") + text
        parts[5] = text
        out.append(",".join(parts) + "\n")
        touched += 1

    shutil.copy2(path, path + ".bak-before-tint")
    open(path, "w", encoding="utf-8").write("".join(out))
    print(f"перекрашено {touched} событий по {len(keys)} ключам, длительность {duration:.1f} с")


if __name__ == "__main__":
    main()
