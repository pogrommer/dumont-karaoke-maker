"""Build a complete Manson theme.

get_intro_format/get_end_format/get_karaoke_format reject partial sections outright —
"Themes must be complete - no defaults are provided" — so start from the loader's own
defaults and layer the measured Manson values on top. That way a new key added upstream
shows up here instead of failing at run time.
"""
import copy
import json
import os
import sys

from karaoke_gen.style_loader import (
    DEFAULT_INTRO_STYLE,
    DEFAULT_END_STYLE,
    DEFAULT_KARAOKE_STYLE,
    DEFAULT_CDG_STYLE,
)

FONT = ('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts/Merriweather-96pt-Bold.ttf').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen"))

# Measured off "HALF-WAY AND ONE STEP FORWARD": the lyric column sits right of centre,
# the pink is the pre-sung colour, the near-white is what a sung line turns into.
KARAOKE = {
    "background_color": "#000000",
    "background_image": None,
    "font": "Merriweather 96pt",
    "font_path": FONT,
    "ass_name": "Default",
    "primary_color": "238, 228, 234, 255",
    "secondary_color": "196, 84, 126, 255",
    "outline_color": "58, 12, 34, 255",
    "back_color": "0, 0, 0, 0",
    "singers": {
        "1": {
            "primary_color": "238, 228, 234, 255",
            "secondary_color": "196, 84, 126, 255",
            "outline_color": "58, 12, 34, 255",
        },
        "2": {
            "primary_color": "226, 238, 236, 255",
            "secondary_color": "94, 152, 148, 255",
            "outline_color": "16, 48, 48, 255",
        },
    },
    "border_style": 1,
    "outline": 2,
    "shadow": 0,
    "max_line_length": 40,
    "max_visible_lines": 9,  # a page plan may ask for more than six; the previous Manson track ran a 9-line page
    "font_size": 74,
    "line_spacing": 25,
    "text_case_transform": "none",
    "text_center_x": 1380,
    "text_max_width": 960,
    "post_roll_time": 0,
    "fade_in_ms": 0,
    "fade_out_ms": 0,
    "lead_in_color": "196, 84, 126",
}

INTRO = {
    "video_duration": 3,
    "background_color": "#000000",
    "font": FONT,
    "artist_color": "#C4547E",
    "title_color": "#EEE4EA",
}

END = {
    "video_duration": 6,
    "background_color": "#000000",
    "font": FONT,
    "artist_color": "#C4547E",
    "title_color": "#EEE4EA",
    "extra_text": None,
}


def section(defaults, overrides):
    out = copy.deepcopy(defaults)
    out.update(overrides)
    return out


def main():
    out_path = os.path.expanduser(sys.argv[1])
    intro_image = os.path.expanduser(sys.argv[2]) if len(sys.argv) > 2 else None
    end_image = os.path.expanduser(sys.argv[3]) if len(sys.argv) > 3 else None

    theme = {
        "intro": section(DEFAULT_INTRO_STYLE, INTRO),
        "end": section(DEFAULT_END_STYLE, END),
        "karaoke": section(DEFAULT_KARAOKE_STYLE, KARAOKE),
        # CDG output is off, but the validator still insists the section is whole.
        "cdg": section(DEFAULT_CDG_STYLE, {"font_path": FONT}),
    }
    if intro_image:
        theme["intro"]["existing_image"] = intro_image
    if end_image:
        theme["end"]["existing_image"] = end_image

    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(theme, fh, indent=2, ensure_ascii=False)

    for name in ("intro", "end", "karaoke"):
        print(f"{name}: {len(theme[name])} keys")
    print("intro image:", theme["intro"]["existing_image"])
    print("end image  :", theme["end"]["existing_image"])
    print("written:", out_path)


if __name__ == "__main__":
    main()
