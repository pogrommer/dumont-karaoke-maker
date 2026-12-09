r"""Hand a track's word timings to Aegisub and take the edits back.

Our (Karaoke).ass is the finished animation - wipe bars, per-word layers, a
non-standard field list - so Aegisub cannot time anything in it. This writes a
plain script instead: one Dialogue per sheet line, one {\k} per word, the vocal
stem attached as audio, so Aegisub's karaoke mode and spectrogram work on it.

  export  output/<track>/lyrics/<track> (Aegisub).ass
  import  word starts/ends from that file back into (Lyrics Corrections).json,
          after a timestamped .bak of the json, matching words by order and text

A pause between two words is written as an empty {\k} syllable, so word ends
survive the round trip, not only starts.
"""
import argparse
import json
import os
import re
import shutil
import time

ROOT = os.path.expanduser("~/karaoke-gen/output")


def paths(track):
    lyr = os.path.join(ROOT, track, "lyrics")
    return (os.path.join(lyr, f"{track} (Lyrics Corrections).json"),
            os.path.join(lyr, f"{track} (Aegisub).ass"))


def vocal_stem(track):
    stems = os.path.join(ROOT, track, "stems")
    for name in sorted(os.listdir(stems)):
        if "(Vocals" in name:
            return os.path.join(stems, name)
    raise SystemExit("no vocal stem found")


def win_path(p):
    # Aegisub runs on Windows and reaches the WSL disk through the UNC share.
    distro = os.environ.get("WSL_DISTRO_NAME", "Ubuntu")
    return "\\\\wsl.localhost\\" + distro + p.replace("/", "\\")


def ts(t):
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def parse_ts(s):
    h, m, rest = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest)


def spoken(words):
    return [w for w in words if re.search(r"\w", w["text"])]


def export(track):
    src, dst = paths(track)
    segs = json.load(open(src, encoding="utf-8"))["corrected_segments"]
    audio = win_path(vocal_stem(track))
    out = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: 1920", "PlayResY: 1080", "",
           "[Aegisub Project Garbage]", f"Audio File: {audio}", "",
           "[V4+ Styles]",
           "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
           "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
           "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
           "Style: Default,Arial,64,&H00FFFFFF,&H00808080,&H00000000,&H00000000,0,0,0,0,"
           "100,100,0,0,1,2,0,2,20,20,40,1", "",
           "[Events]",
           "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for seg in segs:
        words = spoken(seg.get("words") or [])
        if not words:
            continue
        start, end = words[0]["start_time"], words[-1]["end_time"]
        # Durations from rounded absolute times, so rounding cannot pile up along a line.
        cs = lambda t: round(t * 100)
        parts = []
        for i, w in enumerate(words):
            dur = cs(w["end_time"]) - cs(w["start_time"])
            tail = "" if i == len(words) - 1 else " "
            parts.append("{\\k%d}%s%s" % (dur, w["text"], tail))
            if i + 1 < len(words):
                gap = cs(words[i + 1]["start_time"]) - cs(w["end_time"])
                if gap > 0:
                    parts.append("{\\k%d}" % gap)
        text = "".join(parts)
        out.append(f"Dialogue: 0,{ts(start)},{ts(end)},Default,,0,0,0,karaoke,{text}")
    with open(dst, "w", encoding="utf-8-sig", newline="\r\n") as fh:
        fh.write("\n".join(out) + "\n")
    print(f"written: {dst}\naudio:   {audio}")


def import_(track):
    src, ass = paths(track)
    data = json.load(open(src, encoding="utf-8"))
    segs = [s for s in data["corrected_segments"] if spoken(s.get("words") or [])]
    lines = [l for l in open(ass, encoding="utf-8-sig") if l.startswith("Dialogue:")]
    if len(lines) != len(segs):
        raise SystemExit(f"{len(lines)} lines in Aegisub file, {len(segs)} in the sheet - "
                         "lines were added or removed, not importing")
    changed = 0
    for seg, line in zip(segs, lines):
        f = line.rstrip("\r\n").split(",", 9)
        t = parse_ts(f[1])
        sylls = []
        for dur, text in re.findall(r"\{[^}]*?\\[kK][fo]?(\d+)[^}]*\}([^{]*)", f[9]):
            d = int(dur) / 100
            if text.strip():
                sylls.append((t, t + d, text.strip()))
            t += d
        words = spoken(seg["words"])
        if [s[2] for s in sylls] != [w["text"] for w in words]:
            raise SystemExit(f"word text changed in line: {seg['text']!r} - not importing")
        # Centisecond rounding alone moves a time by up to 5 ms; anything inside that
        # was not edited, so the original millisecond value is kept.
        for (s, e, _), w in zip(sylls, words):
            if abs(w["start_time"] - s) > 0.006 or abs(w["end_time"] - e) > 0.006:
                changed += 1
                w["start_time"], w["end_time"] = round(s, 3), round(e, 3)
        seg["start_time"] = seg["words"][0]["start_time"]
        seg["end_time"] = seg["words"][-1]["end_time"]
    bak = src + time.strftime(".bak-%Y%m%d-%H%M%S")
    shutil.copy2(src, bak)
    with open(src, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    print(f"{changed} words retimed; backup: {os.path.basename(bak)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["export", "import"])
    ap.add_argument("track")
    a = ap.parse_args()
    export(a.track) if a.mode == "export" else import_(a.track)
