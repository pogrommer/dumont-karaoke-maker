"""Make every delivered file's name agree with what is inside it.

A name that says 1080p over a 720p picture is worse than a name with no number: it is
what gets trusted when picking a file to take to a venue. Each file is measured and, if
the name disagrees or says nothing, renamed. Nothing is overwritten and nothing is
deleted; a clash leaves the file alone and says so.

Run without --apply to see what it would do.
"""
import argparse
import os
import re
import subprocess
import time

OUT = os.path.expanduser('~/karaoke-gen/output')
KNOWN = re.compile(r'\b(2160p|1440p|1080p|720p|480p)\b')


def height_of(path):
    out = subprocess.run(
        ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
         '-show_entries', 'stream=height', '-of', 'csv=p=0', path],
        capture_output=True, text=True).stdout.strip()
    return int(out) if out.isdigit() else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args()

    now = time.time()
    for track in sorted(os.listdir(OUT)):
        d = os.path.join(OUT, track)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if not name.endswith('.mp4'):
                continue
            # Working copies carry their own description in brackets; a resolution on top
            # of that makes the name longer without making it clearer.
            if '[' in name:
                continue
            path = os.path.join(d, name)
            # A file still being written has no settled resolution to name it by.
            if now - os.path.getmtime(path) < 120:
                print(f'  пропускаю, ещё пишется: {name}')
                continue
            h = height_of(path)
            if not h:
                continue
            tag = f'{h}p'
            found = KNOWN.search(name)
            if found and found.group(1) == tag:
                continue
            if found:
                new = KNOWN.sub(tag, name)
                why = f'{found.group(1)} -> {tag}'
            else:
                new = name.replace('.mp4', f' {tag}.mp4')
                why = f'без разрешения -> {tag}'
            target = os.path.join(d, new)
            if os.path.exists(target):
                print(f'  занято, не трогаю: {new}')
                continue
            print(f'{track}\n  {name}\n    {why}')
            if args.apply:
                os.rename(path, target)
    if not args.apply:
        print('\nне применено; --apply чтобы переименовать')


if __name__ == '__main__':
    main()
