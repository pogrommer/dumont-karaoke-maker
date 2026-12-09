"""Re-deliver a finished video at 720p and a target size, sound untouched.

The soundtrack is copied through, not re-encoded: it is already AAC, and running it
through the encoder a second time would cost quality for nothing. What is left of the
size budget after the sound goes to the picture, in two passes, because a target size is
a bitrate question.

The file being replaced is moved into archive/ first. Nothing here deletes.
"""
import os
import shutil
import subprocess
import sys
from collections import defaultdict

OUT = ('/home/dimit/karaoke-gen/output').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen"))
TARGET_MB = 20
STAMP = '20260822 1080p до пережатия'


def rate_of(path, kind):
    out = subprocess.run(
        ['ffprobe', '-v', 'error', '-select_streams', kind, '-show_packets',
         '-show_entries', 'packet=size', '-of', 'csv=p=0', path],
        capture_output=True, text=True).stdout.split()
    return sum(int(v.rstrip(',')) for v in out if v.rstrip(',').isdigit())


def duration_of(path):
    return float(subprocess.run(
        ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
         '-of', 'csv=p=0', path], capture_output=True, text=True).stdout.strip())


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr.strip()[-1500:])
        raise SystemExit(f'ffmpeg вернул {r.returncode}')


for base in sys.argv[1:]:
    d = os.path.join(OUT, base)
    src = os.path.join(d, f'{base} (Final Karaoke Lossy 1080p).mp4')
    if not os.path.exists(src):
        print(f'{base}: итогового файла нет'); continue

    dur = duration_of(src)
    audio_bytes = rate_of(src, 'a:0')
    audio_kbps = audio_bytes * 8 / 1000 / dur
    budget_kbps = TARGET_MB * 1024 * 1024 * 8 / 1000 / dur
    video_kbps = int(budget_kbps - audio_kbps - 8)      # 8 кбит/с на контейнер

    print(f'=== {base} ===')
    print(f'  длина {dur:.1f} c, звук {audio_kbps:.0f} кбит/с (копируется), '
          f'видео получает {video_kbps} кбит/с')

    archive = os.path.join(d, 'archive', STAMP)
    os.makedirs(archive, exist_ok=True)
    log = os.path.join(d, '_pass')
    common = ['-vf', 'scale=1280:720', '-c:v', 'libx264', '-preset', 'medium',
              '-b:v', f'{video_kbps}k', '-passlogfile', log,
              '-profile:v', 'main', '-bf', '0', '-g', '60', '-keyint_min', '60',
              '-sc_threshold', '0', '-pix_fmt', 'yuv420p']
    tmp = os.path.join(d, '_720.mp4')
    run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', src,
         *common, '-pass', '1', '-an', '-f', 'mp4', '/dev/null'])
    run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', src,
         *common, '-pass', '2', '-c:a', 'copy', '-movflags', '+faststart', tmp])

    shutil.move(src, os.path.join(archive, os.path.basename(src)))
    shutil.move(tmp, src)
    for leftover in (f'{log}-0.log', f'{log}-0.log.mbtree'):
        if os.path.exists(leftover):
            os.remove(leftover)
    size = os.path.getsize(src) / 1048576
    print(f'  готово: {size:.1f} МБ, прежний файл в archive/{STAMP}/')
