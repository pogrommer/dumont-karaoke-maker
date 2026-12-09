"""Assemble the final videos by laying the cards over the song, not in place of it.

An earlier version of this script cut the song into three pieces and concatenated title,
middle and closing card. That silenced the music: the card clips carry an `anullsrc`
track, so concatenation replaced the intro and the run-out with digital silence - measured
at -91 dB where the source has -23 dB. The set's other videos do not do this; the music
plays under both cards.

So the song is now burned once, end to end, and the cards are composited on top of it.
The audio stream is never rebuilt, only copied, which makes silence impossible by
construction rather than by care.

Layout of the finished video, all of it inside the song's own length:

    0        5s                                               end-5s      end
    |- title -|<------------- karaoke ------------------------->|- promo -|

House rule: neither card holds the screen for more than five seconds, and its fade is
counted inside that five, not added to it. The cards bookend the video - the title goes
first and hands over to the song's own count-in, the closing card lands last so the video
finishes on it. Everything between them is the karaoke, which after the final line is
simply black while the outro plays.
"""
import argparse
import datetime
import json
import logging
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from glow_fx import glow_subtitles


def label_for(scale):
    """How the delivered size should read in a filename."""
    if not scale:
        return "1080p"
    height = scale.lower().split("x")[-1]
    return f"{height}p"


def has_nvenc():
    """Is there a working hardware encoder, not merely one compiled in?"""
    probe = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", "color=black:s=320x240:r=30", "-frames:v", "3",
         "-c:v", "h264_nvenc", "-f", "null", "-"],
        capture_output=True, text=True)
    return probe.returncode == 0


def _now():
    return datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")


def duration_of(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
        capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def run(cmd, logger, what):
    logger.info(what)
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        logger.error(result.stderr.strip()[-2000:])
        raise RuntimeError(f"{what} — ffmpeg вернул {result.returncode}")


def overlay_cards(source, title_png, promo_png, out, spans, logger,
                  scale=None, target_mb=None, audio_kbps=320, two_pass=False, end_fade=None):
    """Composite the two cards onto the finished karaoke video.

    Both stills are fed as looping inputs, so their timestamps run on the same clock as
    the song; a fade written at an absolute time therefore lands where it is meant to,
    with no need to shift either input.

    Every junction is a dip through black rather than a cut or a cross-dissolve: the
    title fades down before the karaoke fades up, and the karaoke fades down before the
    closing card fades up. Black is the common ground both sides meet on, so no join
    shows an abrupt change of brightness.
    """
    title_end, lyrics_end, promo_in, fade, total, pad = spans
    title_fade = max(0.0, title_end - fade)
    # end_fade (no closing card): picture and sound go down together, from the end of the
    # lyrics to the end of the video, instead of the picture dropping to black in a second
    # while the music runs on (Piroman 29.10.2026, "в конце плавное затухание").
    out_fade = max(fade, total - lyrics_end) if end_fade and not promo_png else fade
    afade = (f"afade=t=out:st={lyrics_end:.3f}:d={out_fade:.3f},"
             if end_fade and not promo_png else "")
    # Both cards are scaled to the frame first. Overlay does not resize what it is
    # given: the promo sleeve is authored at 2560x1440, and dropped in as-is it sat at
    # its own size with the right-hand third of the sign hanging outside the picture.
    fit = "scale=1920:1080,setsar=1,format=rgba"
    # The song's own picture: up out of black once the title has gone, down into black
    # once the last line has.
    # When the last line runs to the edge of the song there is no room inside it for a
    # second of black and a five-second card, so the picture is held past the music
    # rather than the card being cut short or the lyrics rushed.
    hold = f"tpad=stop_mode=add:stop_duration={pad:.3f}:color=black," if pad > 0 else ""
    # The title may be a short video rather than a still - a card with its own
    # animation. Its last frame is held so that a clip shorter than the card is not
    # followed by nothing.
    animated = title_png.lower().endswith((".mp4", ".mkv", ".mov"))
    title_in = (f"[1:v]{fit},tpad=stop_mode=clone:stop_duration={title_end + 1:.3f},"
                if animated else f"[1:v]{fit},")
    steps = [
        f"[0:v]{hold}fade=t=in:st={title_end:.3f}:d={fade},"
        f"fade=t=out:st={lyrics_end:.3f}:d={out_fade:.3f}[base]",
        f"{title_in}fade=t=out:st={title_fade:.3f}:d={fade}:alpha=1[title]",
    ]
    inputs = ["-i", source] + (["-i", title_png] if animated else ["-loop", "1", "-i", title_png])

    if promo_png:
        steps.append(f"[base][title]overlay=enable='lt(t,{title_end:.3f})'[withtitle]")
        steps.append(f"[2:v]{fit},fade=t=in:st={promo_in:.3f}:d={fade}:alpha=1[promo]")
        steps.append(f"[withtitle][promo]overlay=enable='gte(t,{promo_in:.3f})'[v]")
        inputs += ["-loop", "1", "-i", promo_png]
    else:
        # Russian-language releases carry no closing card; the video simply ends on the
        # black the karaoke faded down into.
        steps.append(f"[base][title]overlay=enable='lt(t,{title_end:.3f})'[v]")

    if scale:
        w, h = scale.lower().split("x")
        steps[-1] = steps[-1].replace("[v]", "[full]")
        steps.append(f"[full]scale={w}:{h}[v]")

    common = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
              *inputs,
              "-filter_complex", ";".join(steps),
              "-map", "[v]", "-map", "0:a"]

    if target_mb:
        # The soundtrack is not negotiable, so it is taken out of the budget first and
        # whatever remains is handed to the picture. Two passes because a target size is
        # a bitrate question, and a quality setting can only be aimed at one by trial.
        video_kbps = int(target_mb * 1024 * 1024 * 8 / 1000 / total - audio_kbps)
        logger.info(f"цель {target_mb:g} МБ: звук {audio_kbps} кбит/с, "
                    f"видео {video_kbps} кбит/с")
        log = os.path.join(os.path.dirname(out), "_pass")
        base = common + ["-c:v", "libx264", "-preset", "medium",
                         "-b:v", f"{video_kbps}k",
                         "-profile:v", "main", "-bf", "0", "-g", "60", "-keyint_min", "60",
                         "-sc_threshold", "0", "-pix_fmt", "yuv420p", "-t", f"{total:.3f}"]
        # The picture outlives the song by a few seconds so the closing card has room;
        # without this the audio stream simply stops there, and some players stall on a
        # file whose streams end at different times.
        tail = ["-af", f"{afade}apad",
                "-c:a", "aac", "-b:a", f"{audio_kbps}k", "-ar", "48000",
                "-movflags", "+faststart", out]
        if two_pass:
            run(base + ["-passlogfile", log, "-pass", "1", "-an", "-f", "mp4", "/dev/null"],
                logger, f"первый проход -> {os.path.basename(out)}")
            run(base + ["-passlogfile", log, "-pass", "2"] + tail,
                logger, f"второй проход -> {os.path.basename(out)}")
            for leftover in (f"{log}-0.log", f"{log}-0.log.mbtree"):
                if os.path.exists(leftover):
                    os.remove(leftover)
        else:
            # One pass at an average bitrate, with a ceiling so a busy stretch cannot
            # spike past what a weak player will swallow. Lands within a few percent of
            # the target rather than exactly on it.
            run(base + ["-maxrate", f"{int(video_kbps * 1.6)}k",
                        "-bufsize", f"{int(video_kbps * 3)}k"] + tail,
                logger, f"один проход -> {os.path.basename(out)}")
        return

    run(common + [
         # The audio is padded with silence rather than simply running out: a stream that
         # ends before the picture leaves the tail of the file without sound at all in
         # some players.
         "-af", f"{afade}apad",
         "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
         # The audio is only ever copied through from the burn, never rebuilt.
         "-c:a", "aac", "-b:a", "320k", "-ar", "48000",
         "-movflags", "+faststart", out],
        logger, f"накладываю карточки -> {os.path.basename(out)}")


def source_mix(track_dir, base):
    """The mix with the singing on it, whatever the fetcher named it.

    Conventional name first; otherwise the only audio in the folder that is neither a
    stem nor an instrumental. Raising here beats ffprobe failing three frames later
    with a path nobody recognises.
    """
    for name in (f"{base} (Original).wav", f"{base} (Original).flac"):
        if os.path.exists(os.path.join(track_dir, name)):
            return name
    pool = [n for n in sorted(os.listdir(track_dir))
            if n.lower().endswith((".wav", ".flac", ".mp3", ".m4a"))
            and "instrumental" not in n.lower() and "vocals" not in n.lower()]
    if not pool:
        raise SystemExit(f"нет исходной фонограммы в {track_dir}")
    return pool[0]



def lyrics_sheet_from_ass(ass_path):
    """The words as the video shows them, page by page, without timings.

    Taken from the burned .ass rather than the corrections file, so the case transform,
    the page split and any line edits made on the way to the burn are all reflected:
    lines that share start and end belong to one page; drawings and countdowns are not
    text. Written next to the videos as `<base> (Lyrics).txt` — the room asks for the
    words on paper, and this is the paper that matches the screen.
    """
    pages, cur, prev = [], [], None
    for raw in open(ass_path, encoding="utf-8"):
        if not raw.startswith("Dialogue:"):
            continue
        parts = raw.rstrip("\n").split(",", 5)
        if len(parts) < 6:
            continue
        span, text = (parts[2], parts[3]), parts[5]
        if "\\p1" in text:
            continue
        text = re.sub(r"\{[^}]*\}", "", text).strip()
        text = re.sub(r" {2,}", " ", text)  # word_gap widens spaces on screen only
        if not text or re.fullmatch(r"\d+", text):
            continue
        if prev is not None and span != prev:
            pages.append(cur)
            cur = []
        cur.append(text)
        prev = span
    if cur:
        pages.append(cur)
    return "\n\n".join("\n".join(page) for page in pages) + "\n"


def newer_than(target, *sources):
    """True when `target` exists and no source has been touched since it was made."""
    if not os.path.exists(target):
        return False
    made = os.path.getmtime(target)
    return all(not os.path.exists(s) or os.path.getmtime(s) <= made for s in sources)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--style", required=True)
    ap.add_argument("--title-card", help="default: the intro card named by the style")
    ap.add_argument("--end-card", help="omit for Russian-language releases, which carry none")
    ap.add_argument("--no-end-card", action="store_true",
                    help="drop the closing card the style names")
    ap.add_argument("--instrumental", help="filename within the track dir; default: the "
                                           "only (Instrumental...) file there")
    # House rule: five seconds is the ceiling for either card, fade included.
    ap.add_argument("--title-seconds", type=float)
    ap.add_argument("--promo-seconds", type=float)
    ap.add_argument("--lyrics-end", type=float,
                    help="moment the last page has gone; default: a second after the end "
                         "of the last marked line")
    ap.add_argument("--fade", type=float)
    ap.add_argument("--end-fade", action=argparse.BooleanOptionalAction, default=None,
                    help="without a closing card: fade picture and sound out together "
                         "from the end of the lyrics to the end of the video")
    ap.add_argument("--tail-black", type=float,
                    help="how long the screen stays black before the closing card")
    ap.add_argument("--fx", help="silent panels video to screen over the burn")
    ap.add_argument("--fx-under", action=argparse.BooleanOptionalAction,
                    default=None,
                    help="lay the effect under the subtitles instead of over them. Use it "
                         "for a full-frame background: screened on top, every shape that "
                         "crosses a letter lifts it and the type looks transparent")
    ap.add_argument("--glow-sigma", type=float,
                    help="halo around the sung words, in px; omit for no glow")
    ap.add_argument("--glow-gain", type=float)
    ap.add_argument("--glow-colour", help="paint the halo this RGB, e.g. 255,230,140")
    ap.add_argument("--scale", help="deliver at this size instead of 1920x1080, e.g. 1280x720")
    ap.add_argument("--target-mb", type=float,
                    help="aim the finished file at this many MB, two-pass; the sound is "
                         "paid for first and the picture gets what is left")
    ap.add_argument("--audio-kbps", type=int)
    ap.add_argument("--audio-only", action="store_true",
                    help="only the instrumental changed: swap the audio track in the "
                         "finished Final files, no re-encode of the picture")
    ap.add_argument("--gpu-burn", action=argparse.BooleanOptionalAction, default=None,
                    help="encode the intermediate burn on the graphics card; the delivery "
                         "is always encoded by x264, which is better where bits are tight")
    ap.add_argument("--two-pass", action=argparse.BooleanOptionalAction, default=None,
                    help="hit the target size exactly, at the cost of encoding twice")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")
    logger = logging.getLogger("build_final")

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    cache = os.path.join(track, "_build_cache")
    os.makedirs(cache, exist_ok=True)

    ass_path = os.path.join(track, "lyrics", f"{args.base} (Karaoke).ass")
    original = os.path.join(track, source_mix(track, args.base))
    style = json.load(open(os.path.expanduser(args.style), encoding="utf-8"))
    font_dir = os.path.dirname(style["karaoke"]["font_path"])

    # Settings live with the track, not in the shell history. Anything the style's own
    # "build" block names is used unless the command line says otherwise, so re-cutting a
    # release months later needs the style file and nothing that has to be remembered.
    recipe = style.get("build", {})

    def setting(name, fallback):
        given = getattr(args, name)
        return fallback if given is None else given

    for name, fallback in (("title_seconds", 5.0), ("promo_seconds", 5.0), ("fade", 1.0),
                           ("tail_black", 1.0), ("glow_sigma", None), ("glow_gain", 1.2),
                           ("glow_colour", None), ("fx", None),
                           ("fx_under", False), ("scale", None),
                           ("target_mb", None), ("audio_kbps", 320), ("gpu_burn", True),
                           ("two_pass", False), ("instrumental", None),
                           ("lyrics_end", None), ("end_fade", None)):
        setattr(args, name, setting(name, recipe.get(name, fallback)))

    args.title_card = args.title_card or style["intro"]["existing_image"]
    if args.no_end_card:
        args.end_card = None
    else:
        args.end_card = args.end_card or style.get("end", {}).get("existing_image")

    if not args.instrumental:
        found = [n for n in sorted(os.listdir(track))
                 if n.startswith(f"{args.base} (Instrumental")]
        if len(found) != 1:
            raise SystemExit(f"минусовок в папке {len(found)}, назови нужную через "
                             f"--instrumental")
        args.instrumental = found[0]
    instrumental = os.path.join(track, args.instrumental)

    if args.lyrics_end is None:
        # A second past the last word: the page has faded by then, and guessing this
        # from memory is how a card once landed on top of a line.
        segs = json.load(open(os.path.join(track, "lyrics",
                                           f"{args.base} (Lyrics Corrections).json"),
                              encoding="utf-8"))["corrected_segments"]
        args.lyrics_end = round(segs[-1]["end_time"] + 1.0, 2)
        logger.info(f"строки кончаются {args.lyrics_end:.2f}s (взято из разметки)")

    song = duration_of(original)
    title_end = args.title_seconds
    # The closing card needs the fade out, a beat of black and its own five seconds. If
    # the song does not have that much left after the final line, the video is made
    # longer instead of squeezing the card.
    needed = args.lyrics_end + args.fade + args.tail_black + args.promo_seconds
    total = max(song, needed) if args.end_card else song
    pad = max(0.0, total - song)
    promo_in = total - args.promo_seconds
    tail = (f"чёрный {promo_in - (args.lyrics_end + args.fade):.2f}s | "
            f"рекламка {promo_in:.2f}s..конец") if args.end_card else "дальше чёрный, без рекламки"
    black = promo_in - (args.lyrics_end + args.fade) if args.end_card else 0.0
    logger.info(f"песня {song:.3f}s | видео {total:.3f}s (добавлено {pad:.2f}s) | "
                f"титул 0..{title_end:.2f}s | "
                f"строки кончаются {args.lyrics_end:.2f}s | {tail}")
    if black < 0:
        raise SystemExit("строки заходят на рекламку — сдвинь границы")

    # A. One continuous burn against the real mix. Nothing is cut, so the audio that
    # comes out the far end is the audio that went in.
    with_vocals_full = os.path.join(cache, f"{args.base} (with vocals full).mkv")
    if newer_than(with_vocals_full, ass_path, original):
        logger.info("прожиг уже собран и новее субтитров, переиспользую")
    else:
        burn = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-r", "30",
                "-f", "lavfi", "-i", "color=c=black:s=1920x1080:r=30",
                "-i", original, "-c:a", "flac"]
        # Every layer is screened on in RGB. In YUV the same blend takes neutral chroma
        # 128 up to about 191 and washes the whole frame violet.
        steps, tail = [], "[base]"
        under = bool(args.fx and args.fx_under)
        if under:
            burn += ["-i", os.path.expanduser(args.fx)]
            steps.append("[2:v]format=gbrp[fx]")

        def canvas(src):
            """The link the words get drawn onto - bare black, or black with the
            background already screened into it. Only this branch ever sees the
            background: the glow is a blurred copy of whatever it is given, so handing it
            the background would smear that into a soft duplicate and lay it back over the
            type."""
            if not under:
                return src
            steps.append(f"{src}format=gbrp[cv0];[cv0][fx]blend=all_mode=screen[cv]")
            return "[cv]"

        if args.glow_sigma:
            # The glow is a second burn of the same subtitles with the unsung colour made
            # transparent, then blurred. Only what the sweep has already covered is in it,
            # so the halo grows with the singing instead of ringing the whole line.
            glow_ass = os.path.join(cache, "glow.ass")
            glow_subtitles(ass_path, glow_ass, args.glow_colour)
            g = args.glow_gain
            steps.append("[0:v]split=2[b1][b2]")
            steps.append(f"{canvas('[b1]')}ass={ass_path}:fontsdir={font_dir},"
                         f"format=gbrp[base]")
            steps += [
                f"[b2]ass={glow_ass}:fontsdir={font_dir},"
                f"gblur=sigma={args.glow_sigma}:steps=3,"
                f"colorchannelmixer=rr={g}:gg={g}:bb={g},format=gbrp[glow]",
                "[base][glow]blend=all_mode=screen[lit]",
            ]
            tail = "[lit]"
        else:
            steps.append(f"{canvas('[0:v]')}ass={ass_path}:fontsdir={font_dir},"
                         f"format=gbrp[base]")

        if args.fx and not under:
            burn += ["-i", os.path.expanduser(args.fx)]
            steps.append("[2:v]format=gbrp[fx]")
            steps.append(f"{tail}[fx]blend=all_mode=screen,format=yuv420p[v]")
        else:
            steps.append(f"{tail}format=yuv420p[v]")

        burn += ["-filter_complex", ";".join(steps), "-map", "[v]", "-map", "1:a"]
        if args.gpu_burn and has_nvenc():
            # Throwaway quality: this file is re-encoded before anything sees it, so the
            # only thing that matters is that it not lose detail the delivery would have
            # kept. A high-quality NVENC run costs the card a minute and the processor
            # nothing.
            burn += ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
                     "-rc", "vbr", "-cq", "18", "-b:v", "0", "-shortest", with_vocals_full]
        else:
            burn += ["-c:v", "libx264", "-preset", "medium", "-crf", "16",
                     "-shortest", with_vocals_full]
        layers = [x for x in (("эффект под текстом" if args.fx_under else "эффект") if args.fx else None,
                              "свечение" if args.glow_sigma else None) if x]
        run(burn, logger, "прожигаю субтитры на всю длину"
                          + (" вместе с: " + ", ".join(layers) if layers else ""))

    # B. Same picture, instrumental audio.
    karaoke_full = os.path.join(cache, f"{args.base} (karaoke full).mkv")
    if newer_than(karaoke_full, with_vocals_full, instrumental):
        logger.info("минусовая версия уже собрана и новее исходников, переиспользую")
    else:
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-an", "-i", with_vocals_full, "-vn", "-i", instrumental,
             "-c:v", "copy", "-c:a", "flac", karaoke_full],
            logger, "подставляю минусовку")

    tag = label_for(args.scale)
    if args.audio_only:
        # The picture is untouched; the cards and the burn are already in the file.
        # A new instrumental is a mux, not a build - thirty seconds, not ten minutes.
        out = os.path.join(track, f"{args.base} (Final Karaoke {tag}).mp4")
        tmp = out + ".audio-swap.mp4"
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-i", out, "-i", instrumental, "-map", "0:v", "-map", "1:a",
             "-c:v", "copy", "-c:a", "aac", "-b:a", f"{args.audio_kbps}k", tmp],
            logger, f"меняю дорожку в {os.path.basename(out)}")
        os.replace(tmp, out)
        logger.info(f"  {os.path.basename(out)} -> {duration_of(out):.3f}s")
        return
    spans = (title_end, args.lyrics_end, promo_in, args.fade, total, pad)
    finals = [
        (karaoke_full, os.path.join(track, f"{args.base} (Final Karaoke {tag}).mp4")),
        (with_vocals_full, os.path.join(track, f"{args.base} (With Vocals {tag}).mp4")),
    ]
    end_card = os.path.expanduser(args.end_card) if args.end_card else None
    for source, out in finals:
        overlay_cards(source, os.path.expanduser(args.title_card),
                      end_card, out, spans, logger,
                      args.scale, args.target_mb, args.audio_kbps, args.two_pass,
                      args.end_fade)
        logger.info(f"  {os.path.basename(out)} -> {duration_of(out):.3f}s")

    # The card is part of what gets delivered, not just an ingredient: it goes out as a
    # still next to the videos. The stock pipeline wrote it into the track folder; this
    # script reads it from the assets directory, so it has to put a copy there itself.
    shipped = os.path.join(track, f"{args.base} (Title).png")
    card = os.path.expanduser(args.title_card)
    if card.lower().endswith((".mp4", ".mkv", ".mov")):
        # An animated card ships as itself; the still beside it is made by the same
        # tool that made the clip and is already in the folder.
        logger.info(f"  {os.path.basename(card)} (анимированная карточка)")
    elif os.path.exists(shipped) and os.path.samefile(card, shipped):
        logger.info(f"  {os.path.basename(shipped)} (карточка уже на месте)")
    else:
        shutil.copy2(card, shipped)
        logger.info(f"  {os.path.basename(shipped)}")

    # What produced these files, written next to them. Re-cutting a track a month later
    # used to mean reconstructing a dozen flags from a chat log; the environment switches
    # go in too, because a page split or a declared instrumental changes the subtitles
    # and is invisible in the videos themselves.
    passed = {k: v for k, v in vars(args).items()
              if k not in ("base", "no_end_card") and v is not None}
    switches = {k: os.environ[k] for k in sorted(os.environ)
                if k.startswith("KARAOKE_")}
    # One recipe per delivered size: a 720p run must not overwrite the answer to
    # "how was the 1080p made".
    recipe_path = os.path.join(track, f"build {tag}.json")
    json.dump({"base": args.base, "built": _now(), "delivered": [os.path.basename(o)
                                                                 for _, o in finals],
               "args": passed, "env": switches},
              open(recipe_path, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    logger.info(f"  {os.path.basename(recipe_path)} — чем это собрано")

    sheet_path = os.path.join(track, f"{args.base} (Lyrics).txt")
    open(sheet_path, "w", encoding="utf-8").write(lyrics_sheet_from_ass(ass_path))
    logger.info(f"  {os.path.basename(sheet_path)} — слова без таймингов, по страницам")


if __name__ == "__main__":
    main()
