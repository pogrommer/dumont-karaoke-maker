"""Build Comfortable Place review excerpts against the saved lyrics JSON."""
import argparse
from bisect import bisect_right
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from karaoke_gen.lyrics_transcriber.output.ass import lyrics_line
from karaoke_gen.lyrics_transcriber.output.ass.section_screen import SectionScreen
from karaoke_gen.lyrics_transcriber.output.subtitles import SubtitlesGenerator
from karaoke_gen.lyrics_transcriber.types import LyricsSegment
from simins_countdown import LEAD, coffee_start

ROOT = Path(__file__).resolve().parents[1]
NAME = "Russell Simins - Comfortable Place"
TRACK = ROOT / "output" / NAME
STYLE = ROOT / "styles" / "simins_comfortable_place_scroll.json"
COMPACT_STYLE = ROOT / "styles" / "simins_comfortable_place_compact.json"
TIMING = TRACK / "lyrics" / f"{NAME} (Lyrics Corrections).json"
AUDIO = TRACK / f"{NAME} (Instrumental with backing).flac"
FPS = 30


def seconds(s):
    hours, minutes, sec = s.split(":")
    return 3600 * int(hours) + 60 * int(minutes) + float(sec)


def generate_ass(cache, style):
    data = json.loads(TIMING.read_text())
    # Display edit only. Keep the saved lyric timings and word boundaries intact.
    for segment in data["corrected_segments"]:
        segment["text"] = re.sub(r"\b(oh),(?=\s+no\b)", r"\1", segment["text"], flags=re.I)
        words = segment["words"]
        for word, following in zip(words, words[1:]):
            if word["text"].lower() == "oh," and following["text"].lower().rstrip(",.!?") == "no":
                word["text"] = word["text"][:-1]
    rows = [LyricsSegment.from_dict(s) for s in data["corrected_segments"]]
    pauses = [(0, rows[0].start_time)]
    pauses.extend(
        (a.end_time, b.start_time) for a, b in zip(rows, rows[1:])
        if b.start_time - a.end_time >= 5
    )
    os.environ.update(KARAOKE_LAYOUT="scroll", KARAOKE_HIGHLIGHT="syllable",
                      KARAOKE_FILL="wipe", KARAOKE_LANG="en")
    # Keep the measured syllables. Fall back to the approved word timing when absent.
    lyrics_line._syllables = lambda text: [text]
    k = style["karaoke"]
    gen = SubtitlesGenerator(
        output_dir=str(cache), video_resolution=(1920, 1080),
        font_size=k["font_size"], line_height=k["font_size"] + k["line_spacing"],
        styles=style, logger=logging.getLogger(__name__),
    )

    def sections(segments, song_duration, audio_filepath=None):
        result = []
        for start, entry in pauses:
            # Give the existing scrolling renderer a real section boundary. The two
            # artwork overlays replace the default ASS bar and dots in this recipe.
            section = SectionScreen("INSTRUMENTAL", start, coffee_start(start, entry),
                                    (1920, 1080), gen.config.line_height,
                                    config=gen.config)
            section.as_ass_events = lambda **kwargs: ([], [])
            result.append(section)
        return result

    gen._create_section_screens = sections
    ass = Path(gen.generate_ass(rows, NAME, str(TRACK / f"{NAME} (Original).wav")))
    first = rows[0].start_time
    entry = first - LEAD
    fmt = next(line for line in ass.read_text(encoding="utf-8-sig").splitlines()
               if line.startswith("Format:") and "Text" in line)
    fields = [s.strip() for s in fmt[7:].split(",")]
    start_col, end_col, text_col = (fields.index(k) for k in ("Start", "End", "Text"))

    scale = re.compile(r"\\fscx(\d+(?:\.\d+)?)\\fscy(\d+(?:\.\d+)?)")
    changed = 0
    lines = ass.read_text(encoding="utf-8-sig").splitlines()
    for i, line in enumerate(lines):
        if not line.startswith("Dialogue:"):
            continue
        fields_ = line.split(",", len(fields) - 1)
        t0, t1 = seconds(fields_[start_col]), seconds(fields_[end_col])
        if abs(t0 - entry) > 0.03 or t1 <= first:
            continue
        m = scale.search(fields_[text_col])
        if not m or float(m[1]) <= 100:
            continue
        delay = round((first - t0) * 1000)
        fields_[text_col] = scale.sub(
            lambda m: rf"\fscx100\fscy100\t({delay},{delay + 300},{m[0]})",
            fields_[text_col], count=1,
        )
        lines[i] = ",".join(fields_)
        changed += 1
    if changed != 1:
        raise RuntimeError(f"Expected exactly one first line to resize, got {changed}")
    ass.write_text("\n".join(lines) + "\n", encoding="utf-8")
    subprocess.run(
        [sys.executable, str(ROOT / "tools/intro_drift.py"), str(ass),
         "--from", str(entry), "--until", str(first), "--px", "120"],
        check=True,
    )
    return ass, pauses


def active_top(karaoke):
    font_size = karaoke["font_size"]
    if karaoke["scroll_fill"]:
        return round(540 - font_size * karaoke["active_scale"] / 2)
    line_height = font_size + karaoke["line_spacing"]
    count = karaoke["max_visible_lines"]
    center = karaoke["text_center_y"] or 540
    return max(0, center - count * line_height // 2) + karaoke["scroll_above"] * line_height


def active_widths(ass, style):
    karaoke = style["karaoke"]
    font_path, font_size = karaoke["font_path"], karaoke["font_size"]
    with TTFont(font_path, lazy=True) as metrics:
        em = font_size * metrics["head"].unitsPerEm / (
            metrics["hhea"].ascent - metrics["hhea"].descent
        )
    font = ImageFont.truetype(font_path, round(em))
    center_y = active_top(karaoke)
    lines = ass.read_text(encoding="utf-8-sig").splitlines()
    fmt = next(line for line in lines if line.startswith("Format:") and "Text" in line)
    fields = [field.strip() for field in fmt[7:].split(",")]
    events = []
    for line in lines:
        if not line.startswith("Dialogue:"):
            continue
        event = dict(zip(fields, line.split(",", len(fields) - 1)))
        text = event["Text"]
        position = re.search(r"\\(?:move\(-?\d+,-?\d+,-?\d+,(-?\d+),|pos\(-?\d+,(-?\d+)\))", text)
        if not position or int(position[1] or position[2]) != center_y:
            continue
        scale = re.findall(r"\\fscx([\d.]+)", text)
        plain_text = re.sub(r"\{[^}]*\}", "", text).strip()
        width = font.getlength(plain_text) * (float(scale[-1]) / 100 if scale else 1)
        events.append((seconds(event["Start"]), seconds(event["End"]), width))
    if not events:
        raise RuntimeError("No active subtitle rows found for the glass")
    return sorted(events)


def make_glass_mask(cache, ass, style, start, duration, first_voice):
    events = active_widths(ass, style)
    starts = [event[0] for event in events]
    dest = cache / "glass-mask.mkv"
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-pixel_format", "gray", "-video_size", "960x150",
            "-framerate", str(FPS), "-i", "-", "-c:v", "ffv1", str(dest)]
    with subprocess.Popen(args, stdin=subprocess.PIPE) as encoder:
        for frame in range(round(duration * FPS)):
            now = start + frame / FPS
            index = bisect_right(starts, now) - 1
            mask = Image.new("L", (960, 150))
            if index >= 0 and now >= first_voice:
                t0, t1, width = events[index]
                if now < t1:
                    if index == 0:
                        growth = min(1, (now - first_voice) / 0.30)
                        width *= (1 + growth * (style["karaoke"]["active_scale"] - 1)) / style["karaoke"]["active_scale"]
                    if index > 0 and abs(events[index - 1][1] - t0) < 0.02:
                        progress = min(1, (now - t0) / 0.25)
                        width = events[index - 1][2] * (1 - progress) + width * progress
                    # The active line is centered. Add a cushion beyond the first and last glyph.
                    half_width = min(471, round((width + 150) / 4))
                    fade = min(1, (now - first_voice) / 0.15)
                    ImageDraw.Draw(mask).rounded_rectangle(
                        (480 - half_width, 23, 480 + half_width, 126), radius=40, fill=round(245 * fade)
                    )
                    mask = mask.filter(ImageFilter.GaussianBlur(12))
            encoder.stdin.write(mask.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Could not encode glass mask")


def glass_filter(karaoke):
    optical_center = active_top(karaoke) + round(karaoke["font_size"] * 0.67)
    top = (optical_center - 150) // 2 * 2
    return (
        "[colored]split[scene][glass_source];"
        f"[glass_source]crop=1920:300:0:{top},gblur=sigma=30,"
        "drawbox=color=0x4B303B@0.66:t=fill,format=yuv420p[glass];"
        "movie=glass-mask.mkv,scale=1920:300:flags=bilinear,format=gray[mask];"
        "[glass][mask]alphamerge[glass_alpha];"
        f"[scene][glass_alpha]overlay=0:{top}[readable]"
    )


def quiet_center(cache, strength, color):
    # Keep the wrappers visible near the edges and lower their contrast behind the rows.
    alpha = Image.new("L", (960, 540))
    ImageDraw.Draw(alpha).rounded_rectangle((127, 108, 832, 437), radius=128,
                                           fill=round(255 * strength))
    tint = Image.new("RGBA", alpha.size, (30, 7, 15))
    tint.putalpha(alpha.filter(ImageFilter.GaussianBlur(54)))
    tint.save(cache / "quiet-center.png")
    return (
        f"[0:v]fps={FPS},{color}[tinted];"
        "movie=quiet-center.png,scale=1920:1080:flags=bilinear,format=rgba[veil];"
        "[tinted][veil]overlay[colored];"
    )


def render(cache, ass, fonts, start, duration, background, dest, pauses, style,
           overlay=None, background_offset=0, still=False, title=None, fade_from=None,
           full_quality=False):
    link = cache / "review.ass"
    link.write_bytes(ass.read_bytes())
    # Apply subtitles at song time. Color the real candy footage before burning.
    color = "lutrgb=r='val*0.44+30':g='val*0.39+7':b='val*0.43+15'"
    burn = f"setpts=PTS+{start}/TB,ass=review.ass:fontsdir={fonts},setpts=PTS-STARTPTS"
    center_dim = style["karaoke"].get("background_center_dim", 0)
    graph = (quiet_center(cache, center_dim, color) if center_dim
             else f"[0:v]fps={FPS},{color}[colored];")
    make_glass_mask(cache, ass, style, start, duration, pauses[0][1])
    graph += glass_filter(style["karaoke"])
    graph += f";[readable]{burn}[lyrics]"
    if overlay:
        graph += ";[lyrics][1:v]overlay=x=(W-w)/2:y=330:format=auto[composed]"
    else:
        graph += ";[lyrics]null[composed]"
    if title:
        shutil.copyfile(title, cache / "title.png")
        title_seconds = float(style["build"]["title_seconds"])
        fade_seconds = min(title_seconds, float(style["build"].get("title_fade_seconds", 0.4)))
        title_fade_start = title_seconds - fade_seconds
        graph += (
            f";movie=title.png,scale=1920:1080,loop=loop=-1:size=1:start=0,"
            f"settb=1/{FPS},setpts=N,fade=t=out:st={title_fade_start}:d={fade_seconds}[title];"
            f"[composed]fade=t=in:st={title_seconds}:d={fade_seconds}[karaoke_in];"
            f"[karaoke_in][title]overlay=enable='lt(t,{title_seconds})'[out0]"
        )
    else:
        graph += ";[composed]null[out0]"
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n",
            "-ss", str(background_offset)]
    if still:
        args += ["-loop", "1", "-framerate", str(FPS)]
    args += ["-i", str(background)]
    if overlay:
        args += ["-i", str(overlay)]
    if still:
        args += ["-filter_complex_threads", "2", "-filter_complex",
                 graph + ";[out0]format=rgb24[out]", "-map", "[out]", "-frames:v", "1",
                 "-update", "1", str(dest)]
        subprocess.run(args, cwd=cache, check=True)
        return
    graph += (";[out0]format=yuv420p" if full_quality else
              ";[out0]scale=1280:720:flags=lanczos,format=yuv420p")
    audio_fade = []
    if fade_from is not None:
        fade_start = fade_from - start
        fade_duration = duration - fade_start
        if not 0 <= fade_start < duration:
            raise ValueError("The fade must start inside the rendered interval")
        fade = f"t=out:st={fade_start:.6f}:d={fade_duration:.6f}"
        graph += f",fade={fade}"
        audio_fade = ["-af", f"afade={fade}"]
    graph += "[out]"
    args += ["-ss", str(start), "-i", str(AUDIO), "-filter_complex_threads",
             "4" if full_quality else "2",
             "-filter_complex", graph, "-map", "[out]",
             "-map", f"{2 if overlay else 1}:a", "-t", str(duration),
             "-c:v", "libx264", "-preset", "fast" if full_quality else "veryfast",
             "-crf", "17" if full_quality else "18"]
    if full_quality:
        args += ["-threads:v", "7", "-colorspace", "bt709",
                 "-color_primaries", "bt709", "-color_trc", "bt709",
                 "-progress", str(cache / "encode-progress.txt")]
    args += [*audio_fade, "-c:a", "aac", "-b:a",
             f"{style['build'].get('audio_kbps', 256)}k" if full_quality else "192k",
             "-movflags", "+faststart", str(dest)]
    subprocess.run(args, cwd=cache, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--compact", action="store_true", help="use the three-line style")
    parser.add_argument("--longest-still", action="store_true", help="show the widest rendered line")
    parser.add_argument("--transition", choices=("intro", "break", "lead-in", "title", "ending"))
    parser.add_argument("--lishchina", type=Path,
                        default=ROOT / "assets/candies/cut/lishchina_unwrapped_simins_v1.png")
    args = parser.parse_args()
    style = json.loads((COMPACT_STYLE if args.compact else STYLE).read_text())
    cache = TRACK / "_build_cache" / ("simins_review_compact" if args.compact else "simins_review_v1")
    cache.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)
    ass, pauses = generate_ass(cache, style)
    fonts = Path(style["karaoke"]["font_path"]).parent
    if args.longest_still:
        t0, t1, width = max(active_widths(ass, style), key=lambda event: event[2])
        start = round((t0 + t1) / 2, 2)
        print(f"Widest active line: {width:.0f}px, {t0:.2f}–{t1:.2f}s; frame at {start}s")
        background = cache / f"candy_still_{start}.png"
        if not background.exists():
            subprocess.run([
                sys.executable, str(ROOT / "tools/candy_bounce.py"), "--audio", str(AUDIO),
                "--start", str(start - 4), "--duration", "8", "--still", "4",
                "--out", str(background),
            ], check=True)
        render(cache, ass, fonts, start, 1 / FPS, background,
               args.out / "Comfortable Place — longest line v2 1080p.png",
               pauses, style, still=True)
        return
    if not args.transition:
        background = TRACK / "candy_bounce/candy_bounce steady sizes seed24 1080p 15s from 60s.mp4"
        label = "compact v2" if args.compact else "scroll v4"
        render(cache, ass, fonts, 60, 15, background,
               args.out / f"Comfortable Place — {label} 60-75s 720p.mp4", pauses, style)
        return
    from simins_countdown import make_overlay

    if args.transition == "ending":
        end = float(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "csv=p=0", str(AUDIO),
        ]))
        last_word = json.loads(TIMING.read_text())["corrected_segments"][-1]["end_time"]
        start, duration = 242, end - 242
        hold = float(style["build"].get("candy_settle_hold_seconds", 0.25))
        background = cache / f"candy_ending_{start}_{last_word}_{hold}.mp4"
        if not background.exists():
            subprocess.run([
                sys.executable, str(ROOT / "tools/candy_bounce.py"), "--audio", str(AUDIO),
                "--start", str(start), "--duration", str(duration),
                "--settle-from", str(last_word), "--settle-hold", str(hold),
                "--out", str(background),
            ], check=True)
        render(cache, ass, fonts, start, duration, background,
               args.out / "Comfortable Place — ending with candy slowdown 720p.mp4",
               pauses, style, fade_from=last_word)
        return

    if args.transition == "title":
        start, duration = 0, 20
        background = cache / "candy_title_20s.mp4"
        if not background.exists():
            subprocess.run([
                sys.executable, str(ROOT / "tools/candy_bounce.py"), "--audio", str(AUDIO),
                "--start", str(start), "--duration", str(duration), "--out", str(background),
            ], check=True)
        overlay = cache / "countdown_title_20s.mkv"
        make_overlay(overlay, start, duration, pauses, args.lishchina,
                     ROOT / "assets/candies/cut/coffee_lux.png",
                     intro_start=float(style["build"]["title_seconds"]))
        render(cache, ass, fonts, start, duration, background,
               args.out / "Comfortable Place — title and Lishchina v3 0-20s 720p.mp4",
               pauses, style, overlay=overlay, title=Path(style["intro"]["existing_image"]))
        return

    # The intro checks the first line's growth. The short break includes both countdowns.
    bg_start = 87 if args.transition == "break" else 27
    start, duration = (31.3, 4.5) if args.transition == "lead-in" else (bg_start, 12)
    bg = cache / f"candy_background_{bg_start}s.mp4"
    if not bg.exists():
        subprocess.run([
            sys.executable, str(ROOT / "tools/candy_bounce.py"), "--audio", str(AUDIO),
            "--start", str(bg_start), "--duration", "12", "--out", str(bg),
        ], check=True)
    overlay = cache / f"countdown_v4_{start}s.mkv"
    make_overlay(overlay, start, duration, pauses, args.lishchina,
                 ROOT / "assets/candies/cut/coffee_lux.png",
                 intro_start=float(style["build"]["title_seconds"]))
    label = f"compact {args.transition} v2" if args.compact else f"{args.transition} v4"
    render(cache, ass, fonts, start, duration, bg,
           args.out / f"Comfortable Place — {label} {start:g}-{start+duration:g}s 720p.mp4",
           pauses, style, overlay=overlay, background_offset=start-bg_start)


if __name__ == "__main__":
    main()
