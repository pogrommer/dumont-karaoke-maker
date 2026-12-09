"""One track out of an album rip: a whole-album FLAC (or WAV/APE...) plus its CUE sheet.

    cue_track.py list ALBUM_DIR             -> JSON: album performer/title and the tracks
    cue_track.py cut  ALBUM_DIR N OUT.flac  -> track N, cut losslessly

ALBUM_DIR holds the .cue and the audio file(s) it names. A track runs from its INDEX 01 to
the next track's INDEX 01 in the same file (the pregap goes with the track before it, the
way most splitters do it), the last track in a file to the end of that file. CUE times
are MM:SS:FF with 75 frames a second.

Rips name their audio loosely: the sheet says "Album.wav" next to "Album.flac", or the
case differs. A FILE is matched exactly, then ignoring case, then by stem with any audio
extension, then - for a one-file sheet - to the only audio file in the folder.
"""
import argparse
import json
import os
import re
import subprocess
import sys

AUDIO = (".flac", ".wav", ".ape", ".wv", ".tta", ".m4a", ".alac", ".mp3", ".ogg", ".opus", ".aiff", ".aif")


def decode(raw):
    """CUE files from Russian rips are usually Windows-1251, Western ones Windows-1252."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    text = raw.decode("cp1251", errors="replace")
    # 1252 accents read as 1251 turn into Cyrillic inside Latin words ("Beyoncй")
    mixed = re.search(r"[A-Za-z][А-Яа-яЁё]|[А-Яа-яЁё][A-Za-z]", text)
    return raw.decode("cp1252", errors="replace") if mixed else text


def stamp(s):
    m, sec, fr = (int(x) for x in s.split(":"))
    return m * 60 + sec + fr / 75


def unquote(rest):
    rest = rest.strip()
    if rest.startswith('"'):
        end = rest.find('"', 1)
        return rest[1:end] if end > 0 else rest[1:]
    return rest.split()[0] if rest else ""


def parse(text):
    album = {"performer": "", "title": "", "tracks": []}
    file, track = None, None
    for line in text.splitlines():
        parts = line.strip().split(None, 1)
        if not parts:
            continue
        key, rest = parts[0].upper(), parts[1] if len(parts) > 1 else ""
        if key == "FILE":
            # the type word (WAVE, FLAC, MP3) follows the name; the name may hold spaces
            file = unquote(rest) if rest.lstrip().startswith('"') else rest.rsplit(None, 1)[0]
        elif key == "TRACK":
            track = {"n": int(rest.split()[0]), "title": "", "performer": "", "file": file,
                     "start": None, "end": None, "audio": "AUDIO" in rest.upper()}
            album["tracks"].append(track)
        elif key in ("TITLE", "PERFORMER"):
            (track if track else album)[key.lower()] = unquote(rest)
        elif key == "INDEX" and track:
            num, at = rest.split()[:2]
            if int(num) == 1:
                track["start"] = stamp(at)
    album["tracks"] = [t for t in album["tracks"] if t["audio"] and t["start"] is not None]
    for t in album["tracks"]:
        del t["audio"]
    return album


def find_audio(folder, name, single):
    names = os.listdir(folder)
    if name in names:
        return name
    low = {n.lower(): n for n in names}
    if name.lower() in low:
        return low[name.lower()]
    stem = os.path.splitext(name)[0].lower()
    for n in names:
        if os.path.splitext(n)[0].lower() == stem and n.lower().endswith(AUDIO):
            return n
    audio = [n for n in names if n.lower().endswith(AUDIO)]
    if single and len(audio) == 1:
        return audio[0]
    return None


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", path], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


def load(folder):
    cues = [n for n in os.listdir(folder) if n.lower().endswith(".cue")]
    if len(cues) != 1:
        sys.exit(f"нужен ровно один .cue в папке, найдено: {len(cues)}")
    with open(os.path.join(folder, cues[0]), "rb") as fh:
        album = parse(decode(fh.read()))
    if not album["tracks"]:
        sys.exit("в CUE нет аудиотреков")
    files = {t["file"] for t in album["tracks"]}
    missing = []
    for name in files:
        real = find_audio(folder, name or "", len(files) == 1)
        if not real:
            missing.append(name)
        for t in album["tracks"]:
            if t["file"] == name:
                t["file"] = real
    if missing:
        sys.exit("нет аудиофайла для CUE: " + ", ".join(f"«{m}»" for m in missing))
    lengths = {f: duration(os.path.join(folder, f)) for f in {t["file"] for t in album["tracks"]}}
    tr = album["tracks"]
    for i, t in enumerate(tr):
        nxt = tr[i + 1] if i + 1 < len(tr) else None
        t["end"] = nxt["start"] if nxt and nxt["file"] == t["file"] else lengths[t["file"]]
        t["performer"] = t["performer"] or album["performer"]
        t["title"] = t["title"] or f"Track {t['n']:02d}"
    return album


def cut(folder, n, out):
    album = load(folder)
    t = next((t for t in album["tracks"] if t["n"] == n), None)
    if not t:
        sys.exit(f"в CUE нет трека {n}")
    # -ss after -i: decoded up to the cut, so it is sample-accurate, not packet-aligned
    argv = ["ffmpeg", "-v", "error", "-y", "-i", os.path.join(folder, t["file"]),
            "-ss", f"{t['start']:.6f}"]
    if t["end"]:
        argv += ["-to", f"{t['end']:.6f}"]
    argv += ["-map", "0:a:0", "-c:a", "flac", "-map_metadata", "-1",
             "-metadata", f"title={t['title']}", "-metadata", f"artist={t['performer']}",
             "-metadata", f"album={album['title']}", "-metadata", f"track={n}", out]
    r = subprocess.run(argv, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"ffmpeg: {r.stderr[-300:]}")
    print(json.dumps(t, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").add_argument("folder")
    c = sub.add_parser("cut")
    c.add_argument("folder")
    c.add_argument("n", type=int)
    c.add_argument("out")
    args = ap.parse_args()
    folder = os.path.expanduser(args.folder)
    if args.cmd == "list":
        print(json.dumps(load(folder), ensure_ascii=False))
    else:
        cut(folder, args.n, os.path.expanduser(args.out))


if __name__ == "__main__":
    main()
