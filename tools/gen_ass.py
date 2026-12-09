"""Render the subtitle file for a track from its style, without running the pipeline.

The full generator wants to separate audio, fetch lyrics and encode video; all that is
already done by the time the look is being tweaked, and re-running it to see a colour
change is absurd. This calls the subtitle stage directly.

Lives with the other tools rather than in a scratch directory: the scratch copy has been
cleared twice mid-session, and each time the loss was only noticed when a build failed.

Reads the same environment switches the pipeline does - KARAOKE_HIGHLIGHT,
KARAOKE_PAGE_GROUPS, KARAOKE_FORCE_INSTRUMENTAL, KARAOKE_VOCALS_FOR_SECTIONS - so what is
produced here is what a real build produces.
"""
import argparse
import json
import logging
import os
import sys

from karaoke_gen.lyrics_transcriber.output.subtitles import SubtitlesGenerator
from karaoke_gen.lyrics_transcriber.types import LyricsSegment


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("style")
    ap.add_argument("out_dir")
    ap.add_argument("--resolution", default="1920x1080")
    # Two voices are how a second colour reaches the screen: a word tagged with singer 2
    # is drawn in that singer's palette. Nothing here is a duet in the musical sense -
    # the mechanism is just the only per-word colour override the renderer has.
    ap.add_argument("--voices", action="store_true",
                    help="build a style per singer so tagged words get their own colour")
    args = ap.parse_args()

    logging.basicConfig(level=logging.WARNING,
                        format="%(levelname)s - %(module)s - %(message)s")
    logger = logging.getLogger("gen_ass")

    track = os.path.expanduser(f"~/karaoke-gen/output/{args.base}")
    corrections = os.path.join(track, "lyrics", f"{args.base} (Lyrics Corrections).json")
    data = json.load(open(corrections, encoding="utf-8"))
    segments = [LyricsSegment.from_dict(s) for s in data["corrected_segments"]]

    styles = json.load(open(os.path.expanduser(args.style), encoding="utf-8"))
    karaoke = styles.get("karaoke", {})
    font_size = int(karaoke.get("font_size", 70))
    line_height = font_size + int(karaoke.get("line_spacing", 26))

    width, height = (int(v) for v in args.resolution.lower().split("x"))
    os.makedirs(os.path.expanduser(args.out_dir), exist_ok=True)

    generator = SubtitlesGenerator(
        output_dir=os.path.expanduser(args.out_dir),
        video_resolution=(width, height),
        font_size=font_size,
        line_height=line_height,
        styles=styles,
        is_duet=args.voices,
        logger=logger,
    )

    audio = os.path.join(track, f"{args.base} (Original).wav")
    if not os.path.exists(audio):
        audio = next((os.path.join(track, n) for n in sorted(os.listdir(track))
                      if n.endswith((".wav", ".flac"))), None)

    path = generator.generate_ass(segments, args.base, audio)
    print(f"ASS written to: {path}")


if __name__ == "__main__":
    sys.exit(main())
