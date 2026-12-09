"""Build and verify the complete 1080p Comfortable Place karaoke video."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

from simins_countdown import make_overlay
from simins_preview import AUDIO, COMPACT_STYLE, FPS, NAME, ROOT, TIMING, TRACK, generate_ass, render


def probe(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path),
    ]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--prepare", action="store_true", help="prepare the countdown and subtitles")
    args = parser.parse_args()
    style = json.loads(COMPACT_STYLE.read_text())
    cache = TRACK / "_build_cache" / "simins_full_1080p"
    cache.mkdir(parents=True, exist_ok=True)
    duration = float(probe(AUDIO)["format"]["duration"])
    last_word = json.loads(TIMING.read_text())["corrected_segments"][-1]["end_time"]
    ass, pauses = generate_ass(cache, style)
    title_end = float(style["build"]["title_seconds"])
    overlay = cache / f"countdown_{title_end:g}s.mkv"
    if not overlay.exists():
        assets = ROOT / "assets/candies/cut"
        temporary = overlay.with_suffix(".partial.mkv")
        make_overlay(temporary, 0, duration, pauses, assets / "lishchina_unwrapped_simins_v1.png",
                     assets / "coffee_lux.png", intro_start=title_end)
        temporary.replace(overlay)
    if args.prepare:
        print("Countdown and subtitles ready", flush=True)
        return

    background = cache / "candy_full_settle_1080p.mp4"
    if not background.exists():
        temporary = background.with_suffix(".partial.mp4")
        subprocess.run([
            sys.executable, str(ROOT / "tools/candy_bounce.py"), "--audio", str(AUDIO),
            "--start", "0", "--duration", str(duration), "--settle-from", str(last_word),
            "--settle-hold", str(style["build"]["candy_settle_hold_seconds"]),
            "--out", str(temporary),
        ], check=True)
        assert int(probe(temporary)["streams"][0]["nb_frames"]) == round(duration * FPS)
        temporary.replace(background)

    filename = f"{NAME} (Karaoke with backing 1080p).mp4"
    master = TRACK / filename
    delivery = args.output_dir / filename
    if master.exists() or delivery.exists():
        raise FileExistsError(f"Output already exists: {master} or {delivery}")
    pending = cache / "comfortable_place_master_partial.mp4"
    fonts = Path(style["karaoke"]["font_path"]).parent
    print("Compositing and encoding the 1080p master", flush=True)
    render(cache, ass, fonts, 0, duration, background, pending, pauses, style,
           overlay=overlay, title=Path(style["intro"]["existing_image"]),
           fade_from=last_word, full_quality=True)
    metadata = probe(pending)
    video = next(stream for stream in metadata["streams"] if stream["codec_type"] == "video")
    sound = next(stream for stream in metadata["streams"] if stream["codec_type"] == "audio")
    assert (video["width"], video["height"], video["codec_name"]) == (1920, 1080, "h264")
    assert int(video["nb_frames"]) == round(duration * FPS)
    assert abs(float(sound["duration"]) - duration) < 1 / FPS
    pending.rename(master)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(master, delivery)
    print(f"Master: {master}\nDelivery: {delivery}", flush=True)


if __name__ == "__main__":
    main()
