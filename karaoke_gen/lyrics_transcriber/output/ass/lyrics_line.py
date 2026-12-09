from dataclasses import dataclass
from typing import Optional, Tuple, List
import logging
from datetime import timedelta
from PIL import Image, ImageDraw, ImageFont
import os
import re

from karaoke_gen.lyrics_transcriber.types import LyricsSegment
from karaoke_gen.lyrics_transcriber.output.ass.event import Event
from karaoke_gen.lyrics_transcriber.output.ass.style import Style
from karaoke_gen.lyrics_transcriber.output.ass.config import LineState, ScreenConfig
from karaoke_gen.lyrics_transcriber.output.ass.phonetic_syllables import phonetic_syllables


_HYPHENATORS = {}

# Pyphen dictionary per track language (KARAOKE_LANG, an ISO code). Macedonian has none;
# Serbian Cyrillic breaks it the same way.
_PYPHEN_LANG = {"en": "en_US", "ru": "ru_RU", "uk": "uk_UA", "be": "be_BY", "bg": "bg_BG",
                "sr": "sr", "mk": "sr", "pl": "pl_PL", "cs": "cs_CZ", "de": "de_DE",
                "fr": "fr", "es": "es", "it": "it_IT"}
_CYRILLIC = {"ru", "uk", "be", "bg", "sr", "mk"}


_CMU = None
_VOWELS_CYR = set("аеёиоуыэюяіїєѣ")
_VOWELS_LAT = set("aeiouyäöüàáâèéêìíîòóôùúûåæø")


def _word_lang(core: str) -> str:
    """The track language when its script matches the word's, otherwise English for
    Latin words and Russian for Cyrillic ones - a Russian song still has the odd English
    word, and the other way round."""
    cyr = any("Ѐ" <= c <= "ӿ" for c in core)
    lang = os.environ.get("KARAOKE_LANG", "").strip().lower()[:2]
    if (lang in _CYRILLIC) != cyr or lang not in _PYPHEN_LANG:
        lang = "ru" if cyr else "en"
    return lang


def _hyphenators(lang: str) -> list:
    # left/right = 1: a karaoke syllable may be a single letter ("a-gain", "о-стать-ся"),
    # which line-break hyphenation forbids by default. English gets both dictionaries:
    # they disagree, and the one with the right count wins.
    codes = ["en_US", "en_GB"] if lang == "en" else [_PYPHEN_LANG[lang]]
    out = []
    for code in codes:
        if code not in _HYPHENATORS:
            try:
                import pyphen

                _HYPHENATORS[code] = pyphen.Pyphen(lang=code, left=1, right=1)
            except Exception:
                _HYPHENATORS[code] = False
        if _HYPHENATORS[code]:
            out.append(_HYPHENATORS[code])
    return out


def _syllable_count(low: str, lang: str):
    """How many syllables the word is sung in: Cyrillic - one per vowel letter; English -
    the CMU pronouncing dictionary (vowel phonemes carry a stress digit); else unknown."""
    if lang in _CYRILLIC:
        return sum(c in _VOWELS_CYR for c in low) or None
    if lang != "en":
        return None
    global _CMU
    if _CMU is None:
        try:
            import cmudict

            _CMU = cmudict.dict()
        except Exception:
            _CMU = {}
    prons = _CMU.get(low.replace("’", "'"))
    return sum(ph[-1].isdigit() for ph in prons[0]) if prons else None


def _vowel_split(low: str, lang: str) -> list:
    """Cut between vowel groups: one consonant goes to the next syllable (o-ver), of two
    or more the first stays (dir-ty); й/ь/ъ stay with the syllable before, and an English
    consonant + final "le" keeps together (peo-ple)."""
    vowels = _VOWELS_CYR if lang in _CYRILLIC else _VOWELS_LAT
    is_v = [c in vowels and not (c == "y" and i == 0) for i, c in enumerate(low)]
    groups, i = [], 0
    while i < len(low):
        if is_v[i]:
            j = i
            while j < len(low) and is_v[j]:
                j += 1
            groups.append((i, j))
            i = j
        else:
            i += 1
    cuts = []
    for (_, a_end), (b_start, _) in zip(groups, groups[1:]):
        cluster = low[a_end:b_start]
        k = a_end + (1 if len(cluster) >= 2 else 0)
        while k < b_start and low[k] in "йьъ'’":
            k += 1
        if lang == "en" and low[b_start:] == "e" and len(cluster) >= 2 and cluster.endswith("l"):
            k = b_start - 2
        cuts.append(k)
    parts, at = [], 0
    for k in cuts:
        if k > at:
            parts.append(low[at:k])
            at = k
    parts.append(low[at:])
    return [p for p in parts if p]


def _fit(parts: list, n: int) -> list:
    """Too many pieces (a silent e, "ti-me"): join from the end until there are n."""
    parts = list(parts)
    while n and len(parts) > n:
        parts[-2:] = [parts[-2] + parts[-1]]
    return parts


def _silent_tail(low: str, last: str) -> bool:
    """Does the last piece hold only a silent e? a-nyo-ne, sui-ci-de, our-sel-ves cut there,
    and CMU tells: the word ends in more consonants than the piece has letters after its e.
    May-be, fi-re, ro-ses sing that e; a final -le is a syllable of its own (peo-ple)."""
    if not re.fullmatch(r"[^aeiouy'’]+e[sd]?", last) or re.fullmatch(r"[^aeiouy]*le[sd]?", last):
        return False
    prons = _CMU.get(low.replace("’", "'")) if _CMU else None
    if not prons:
        return False
    after = 0
    for ph in reversed(prons[0]):
        if ph[-1].isdigit():
            break
        after += 1
    return after > len(last) - last.index("e") - 1


def _compound_cut(parts: list, lang: str) -> list:
    """Dictionaries cut a compound at its seam and stop (any-one, some-body): each half
    is then cut on its own, so the seam survives (a-ny-one, not a-nyo-ne)."""
    out = []
    for p in parts:
        sub = _vowel_split(p, lang)
        out += sub if _syllable_count(p, lang) == len(sub) else [p]
    return out


def _sung_cut(low: str):
    """English: the cut on the sounds (phonetic_syllables.py), None when CMU has no word."""
    prons = _CMU.get(low.replace("’", "'")) if _CMU else None
    if not prons:
        return None
    seams = set()
    for hyph in _hyphenators("en"):
        at = 0
        for p in hyph.inserted(low).split("-")[:-1]:
            at += len(p)
            seams.add(at)
    return phonetic_syllables(low, prons[0], seams)


def _open_syllables(parts: list) -> list:
    """Sung syllables are open: a lone consonant between two vowels starts the next one.
    Dictionaries cut by spelling and morphology (sat-is-fac-tion, Mar-i-lyn); a singer
    holds the vowel and carries the consonant over (sa-tis-fac-tion, Ma-ri-lyn).
    Clusters stay split (hap-py, fac-tion); w and x keep with the vowel before (pow-er)."""
    parts = list(parts)
    for k in range(len(parts) - 1):
        a, b = parts[k], parts[k + 1]
        if (len(a) >= 2 and a[-1].isalpha() and a[-1] not in _VOWELS_LAT and a[-1] not in "wx"
                and a[-2] in _VOWELS_LAT and b[0] in _VOWELS_LAT and b[0] != "y"):
            parts[k], parts[k + 1] = a[:-1], a[-1] + b
    return parts


def _syllables(word_text: str) -> list:
    """Split a word into syllables, keeping punctuation attached.

    The pieces have to re-join into the original spelling, so they come from spelling:
    the hyphenation dictionaries of the word's language and a vowel-group cut. How many
    pieces the word should have comes from pronunciation where that is known (CMU for
    English, the vowel letters for Cyrillic); the first candidate with that count wins.
    Returns [word_text] when it cannot split.
    """
    if not word_text:
        return [word_text]

    lead = 0
    while lead < len(word_text) and not word_text[lead].isalpha():
        lead += 1
    tail = len(word_text)
    while tail > lead and not word_text[tail - 1].isalpha():
        tail -= 1
    prefix, core, suffix = word_text[:lead], word_text[lead:tail], word_text[tail:]

    if len(core) < 3:
        return [word_text]

    low, lang = core.lower(), _word_lang(core)
    n = _syllable_count(low, lang)
    candidates = []
    for hyph in _hyphenators(lang):
        try:
            candidates.append([p for p in hyph.inserted(low).split("-") if p])
        except Exception:
            pass
    if lang == "en":
        candidates += [_compound_cut(c, lang) for c in candidates if len(c) > 1]
    if "-" not in low:
        candidates.append(_vowel_split(low, lang))
    # A piece with no vowel is not a syllable: en_GB cuts "tiny" as t-iny, which has the
    # right count and so used to win over the correct ti-ny.
    vowels = _VOWELS_CYR if lang in _CYRILLIC else _VOWELS_LAT
    candidates = [c for c in candidates if all(set(p) & vowels for p in c)]
    if lang == "en":
        # a lone final "e" is silent: par-adis-e is a dictionary's cut, not three sung syllables
        candidates = [c for c in candidates if c[-1] != "e" or len(c) == 1]
        # y-ourselves: an initial y is a consonant, so it cannot be a syllable by itself
        candidates = [c for c in candidates if c[0] != "y"]
        # a-lo-ne, pa-ra-di-se: the silent tail belongs to the syllable before it
        candidates = [c[:-2] + [c[-2] + c[-1]] if len(c) > 1 and _silent_tail(low, c[-1]) else c
                      for c in candidates]
    if not candidates:
        return [word_text]
    if n:
        parts = next((c for c in candidates if len(c) == n), None)
        if parts is None:
            # nobody got it right: the cut closest to n from above, joined down to n
            above = [c for c in candidates if len(c) > n]
            parts = _fit(min(above, key=len), n) if above else max(candidates, key=len)
    else:
        parts = candidates[0]
    sung = _sung_cut(low) if lang == "en" else None
    if sung:
        parts = sung
    if len(parts) < 2 or sum(map(len, parts)) != len(low):
        return [word_text]
    if lang not in _CYRILLIC and not sung:
        parts = _open_syllables(parts)

    # Re-cut the original casing by length, so "Marilyn" comes back as Ma/ri/lyn.
    out, at = [], 0
    for p in parts:
        out.append(core[at:at + len(p)])
        at += len(p)
    if at < len(core):
        out[-1] += core[at:]

    out[0] = prefix + out[0]
    out[-1] = out[-1] + suffix
    return out


def _share_duration(total_cs: int, weights: list) -> list:
    """Split a whole number of centiseconds across parts, keeping the sum exact."""
    if not weights:
        return []
    if len(weights) == 1:
        return [total_cs]
    span = sum(weights) or len(weights)
    raw = [total_cs * w / span for w in weights]
    out, carried = [], 0.0
    for value in raw[:-1]:
        take = int(round(value + carried))
        take = max(0, min(take, total_cs - sum(out)))
        carried += value - take
        out.append(take)
    out.append(max(0, total_cs - sum(out)))
    return out


def sung_tags(config, sung_at: float, t0: float, t1: float) -> str:
    """A sung line steps back (operator's request of 29.10.2026): blurred and dimmed, so
    the eye goes to what is still to come. karaoke.sung_blur is the blur radius, sung_dim
    how much it fades, in %. It turns 0.15 s after the line's last word over 0.4 s; an
    event that starts after that carries the look from its first frame."""
    blur = float(getattr(config, "sung_blur", 0) or 0)
    dim = min(95.0, float(getattr(config, "sung_dim", 0) or 0))
    if not blur and not dim:
        return ""
    look = ""
    if blur:
        # libass blurs the border when there is one and leaves the letters sharp
        look += f"\\bord0\\blur{blur:g}"
    if dim:
        a = int(round(255 * dim / 100))
        look += f"\\1a&H{a:02X}&\\2a&H{a:02X}&\\3a&H{a:02X}&\\4a&H{a:02X}&"
    at = sung_at + 0.15
    if at <= t0:
        return "{" + look + "}"
    if at >= t1:
        return ""
    ms = int(round((at - t0) * 1000))
    return "{\\t(%d,%d,%s)}" % (ms, ms + 400, look)


@dataclass
class LyricsLine:
    """Represents a single line of lyrics with timing and karaoke information."""

    segment: LyricsSegment
    screen_config: ScreenConfig
    logger: Optional[logging.Logger] = None
    previous_end_time: Optional[float] = None

    # Lead-in indicator: a row of rings above the line that fill as it approaches.
    LEAD_IN_DOT_COUNT = 5
    LEAD_IN_DOT_RADIUS = 11
    LEAD_IN_DOT_GAP = 46      # centre to centre, so the row spans (COUNT-1)*GAP
    LEAD_IN_DOT_RISE = 18     # clearance between the dots and the top of the text
    LEAD_IN_DOT_HOLD = 0.35   # the full row is lit this long before the line starts

    def __post_init__(self):
        """Ensure logger is initialized"""
        if self.logger is None:
            self.logger = logging.getLogger(__name__)

    @staticmethod
    def _ass_colour(colour) -> str:
        """ASS wants &H00BBGGRR&. Styles carry colours as RGBA tuples."""
        try:
            r, g, b = colour[:3]
            return f"&H00{int(b):02X}{int(g):02X}{int(r):02X}&"
        except (TypeError, ValueError, IndexError):
            return "&H00FFFFFF&"

    @staticmethod
    def _circle_path(radius: int) -> str:
        """A circle as an ASS drawing, centred on its own origin.

        ASS has no ellipse primitive, so the outline is four beziers with handles at
        r*0.5523 - the standard approximation, indistinguishable from a circle at this
        size.
        """
        k = round(radius * 0.5523, 2)
        return (f"m -{radius} 0 b -{radius} -{k} -{k} -{radius} 0 -{radius} "
                f"b {k} -{radius} {radius} -{k} {radius} 0 "
                f"b {radius} {k} {k} {radius} 0 {radius} "
                f"b -{k} {radius} -{radius} {k} -{radius} 0")

    def _get_font(self, style: Style) -> ImageFont.FreeTypeFont:
        """Get the font for text measurements."""
        # ASS renders fonts about 70% of their actual size
        ASS_FONT_SCALE = 0.70

        # Scale down the font size to match ASS rendering
        adjusted_size = int(style.Fontsize * ASS_FONT_SCALE)
        self.logger.debug(f"Adjusting font size from {style.Fontsize} to {adjusted_size} to match ASS rendering")

        try:
            # Use the Fontpath property from Style class
            if style.Fontpath and os.path.exists(style.Fontpath):
                return ImageFont.truetype(style.Fontpath, size=adjusted_size)
            self.logger.warning(f"Could not load font {style.Fontpath}, using default")
            return ImageFont.load_default()
        except (OSError, AttributeError) as e:
            self.logger.warning(f"Font error ({e}), using default")
            return ImageFont.load_default()

    def _get_text_dimensions(self, text: str, font: ImageFont.FreeTypeFont) -> Tuple[int, int]:
        """Get the pixel dimensions of rendered text."""
        # Create an image the same size as the video frame
        img = Image.new("RGB", (self.screen_config.video_width, self.screen_config.video_height), color="black")
        draw = ImageDraw.Draw(img)

        # Get the bounding box
        bbox = draw.textbbox((0, 0), text, font=font)
        width = bbox[2] - bbox[0]
        height = bbox[3] - bbox[1]

        self.logger.debug(f"Text dimensions for '{text}': width={width}px, height={height}px")
        self.logger.debug(f"Video dimensions: {self.screen_config.video_width}x{self.screen_config.video_height}")
        return width, height

    # fmt: off
    def _create_lead_in_text(self, state: LineState) -> Tuple[str, bool]:
        """Create lead-in indicator text if needed.
        
        Returns:
            Tuple of (text, has_lead_in)
        """
        has_lead_in = (self.previous_end_time is None or 
                      self.segment.start_time - self.previous_end_time >= self.screen_config.lead_in_gap_threshold)
        
        if not has_lead_in:
            return "", False
            
        # Add a hyphen with karaoke timing for the last 2 seconds before the line
        lead_in_start = max(state.timing.fade_in_time, self.segment.start_time - 2.0)
        gap_before_highlight = int((lead_in_start - state.timing.fade_in_time) * 100)
        highlight_duration = int((self.segment.start_time - lead_in_start) * 100)
        
        text = ""
        # Add initial gap if needed
        if gap_before_highlight > 0:
            text += f"{{\\k{gap_before_highlight}}}"
        # Add the hyphen with highlight
        text += f"{{\\kf{highlight_duration}}}→ "
        
        return text, True

    def _create_lead_in_event(self, state: LineState, style: Style, video_width: int, config: ScreenConfig) -> Optional[Event]:
        """Create a separate event for the lead-in indicator if needed."""
        # Check if lead-in is enabled
        if not config.lead_in_enabled:
            return None
            
        # Check if there's a sufficient gap to show lead-in
        if not (self.previous_end_time is None or 
                self.segment.start_time - self.previous_end_time >= config.lead_in_gap_threshold):
            return None
            
        self.logger.debug(f"Creating lead-in indicator for line: '{self.segment.text}'")
        
        # Calculate all timing points
        line_start = self.segment.start_time
        appear_time = line_start - 3.0  # Start 3 seconds before line
        fade_in_end = appear_time + 0.8  # 800ms fade in
        fade_out_start = line_start - 0.3  # Start fade 300ms before reaching final position
        fade_out_end = line_start + 0.2  # Complete fade 200ms after line starts (500ms total fade)
        
        self.logger.debug(f"Timing calculations:")
        self.logger.debug(f"  Line starts at: {line_start:.2f}s")
        self.logger.debug(f"  Rectangle appears at: {appear_time:.2f}s")
        self.logger.debug(f"  Fade in completes at: {fade_in_end:.2f}s")
        self.logger.debug(f"  Fade out starts at: {fade_out_start:.2f}s")
        self.logger.debug(f"  Rectangle reaches final position at: {line_start:.2f}s")
        self.logger.debug(f"  Rectangle fully faded out at: {fade_out_end:.2f}s")
        
        # Calculate dimensions and positions using configurable percentages
        font = self._get_font(style)
        # Apply case transformation to match the actual rendered text
        main_text = self._apply_case_transform(self.segment.text)
        gap = int(getattr(self.screen_config, "word_gap", 1) or 1)
        if gap > 1:
            main_text = (" " * gap).join(main_text.split(" "))
        main_width, main_height = self._get_text_dimensions(main_text, font)
        rect_width = int(self.screen_config.video_width * (config.lead_in_width_percent / 100))
        rect_height = int(self.screen_config.video_height * (config.lead_in_height_percent / 100))
        # Where the left edge of the line will be. Follows the lyric column rather than
        # the frame: with a video panel occupying one side, centring on the frame puts
        # the indicator under the picture instead of beside the words.
        column_centre = getattr(config, "text_center_x", None) or (self.screen_config.video_width // 2)
        column_width = getattr(config, "text_max_width", None) or self.screen_config.video_width
        if getattr(config, "text_align", "center") == "left":
            # The line itself starts at the column's left edge now, not at a width-
            # dependent offset from the centre - the indicator has to match it exactly
            # or it drifts from line to line as the text width changes.
            text_left = column_centre - column_width // 2
        else:
            text_left = column_centre - main_width // 2
        # Apply horizontal offset if configured
        horizontal_offset = int(self.screen_config.video_width * (config.lead_in_horiz_offset_percent / 100))
        final_x_position = text_left + horizontal_offset
        # Apply vertical offset if configured
        vertical_offset = int(self.screen_config.video_height * (config.lead_in_vert_offset_percent / 100))
        final_y_position = state.y_position + main_height + vertical_offset

        # Start the slide at the column's left edge so the indicator never crosses the
        # video panel on its way in.
        column_width = getattr(config, "text_max_width", None) or self.screen_config.video_width
        slide_from = max(0, column_centre - column_width // 2)
        
        self.logger.debug(f"Position calculations:")
        self.logger.debug(f"  Video dimensions: {self.screen_config.video_width}x{self.screen_config.video_height}")
        self.logger.debug(f"  Original text: '{self.segment.text}'")
        self.logger.debug(f"  Transformed text: '{main_text}'")
        self.logger.debug(f"  Main text width: {main_width}px")
        self.logger.debug(f"  Main text height: {main_height}px")
        self.logger.debug(f"  Rectangle dimensions: {rect_width}x{rect_height}px (from {config.lead_in_width_percent}% x {config.lead_in_height_percent}%)")
        self.logger.debug(f"  Text left edge: {text_left}px")
        self.logger.debug(f"  Horizontal offset: {horizontal_offset}px ({config.lead_in_horiz_offset_percent}% of screen width)")
        self.logger.debug(f"  Final X position: {final_x_position}px")
        self.logger.debug(f"  Vertical offset: {vertical_offset}px ({config.lead_in_vert_offset_percent}% of screen height)")
        self.logger.debug(f"  Final Y position: {final_y_position}px")
        self.logger.debug(f"  Vertical position: {state.y_position}px")
        
        # A row of dots above the line, changing colour as the entry approaches. A bar
        # sliding towards the words had to be watched to be read - how far along it is
        # only means something next to where it stops. Five dots are countable at a
        # glance: what has not turned yet is the answer, without measuring anything.
        #
        # They turn from the left, so the run of turned dots grows towards the right the
        # way the words below will be sung (operator's rule of 21.09.2026; before that
        # they turned from the right, towards where the eye lands). The instrumental bar
        # goes the opposite way - lit, drained by the unsung colour from the right.
        #
        # Both colours come from the track's own style - unsung for the waiting dots,
        # sung for the turned ones - so the row reads as the same event as the words
        # below it. Taking the waiting colour from the lead-in config instead left this
        # track showing the previous one's red against its own orange.
        # On a pixel-art track the dots are squares: a bezier circle next to a font
        # built on a ten-pixel grid reads as a different medium.
        if getattr(config, "pixel_indicators", False):
            r = self.LEAD_IN_DOT_RADIUS
            circle = f"m -{r} -{r} l {r} -{r} l {r} {r} l -{r} {r}"
        else:
            circle = self._circle_path(self.LEAD_IN_DOT_RADIUS)
        row_width = (self.LEAD_IN_DOT_COUNT - 1) * self.LEAD_IN_DOT_GAP
        first_x = column_centre - row_width // 2
        dots_y = state.y_position - self.LEAD_IN_DOT_RADIUS - self.LEAD_IN_DOT_RISE

        # The last dot turns before the line starts, not with it: landing together would
        # show the finished row for a single frame, and a countdown nobody sees finish is
        # just decoration.
        span = max(0.1, (line_start - appear_time) - self.LEAD_IN_DOT_HOLD)
        accent = self._ass_colour(getattr(style, "SecondaryColour", None))
        sung = self._ass_colour(getattr(style, "PrimaryColour", None))
        bord = 0 if getattr(config, "pixel_indicators", False) else max(2, config.lead_in_outline_thickness)

        events = []
        emoji = getattr(config, "lead_in_emoji", "")
        if emoji:
            # The same row in emoji, each one filling with the sung colour from its left
            # edge, one after another from the left - the dots' rule, only continuous: an
            # empty \k holds the glyph unsung until its turn, \kf then sweeps it over.
            # One event per glyph, so the colours come from the track's own style.
            size = config.lead_in_emoji_size
            gap = int(size * 1.35)
            first_x = column_centre - (self.LEAD_IN_DOT_COUNT - 1) * gap // 2
            dy = getattr(config, "lead_in_emoji_dy", None)
            y = state.y_position + int(dy) if dy is not None else state.y_position - size // 2 - self.LEAD_IN_DOT_RISE
            slot = span / self.LEAD_IN_DOT_COUNT
            for i in range(self.LEAD_IN_DOT_COUNT):
                ev = Event()
                ev.type = "Dialogue"
                ev.Layer = 0
                ev.Style = style
                ev.Start = appear_time
                ev.End = fade_out_end
                wait = int(round(slot * i * 100))
                ev.Text = (
                    f"{{\\an5}}{{\\pos({first_x + i * gap},{y})}}"
                    f"{{\\fad({config.fade_in_ms},{config.fade_out_ms})}}"
                    f"{{\\fn{config.lead_in_emoji_font}}}{{\\fs{size}}}{{\\b0}}{{\\i0}}"
                    f"{{\\1c{sung}}}{{\\2c{accent}}}{{\\3c{accent}}}{{\\bord0}}{{\\shad0}}"
                    + (f"{{\\k{wait}}}" if wait else "")
                    + f"{{\\kf{max(1, int(round(slot * 100)))}}}{emoji}"
                )
                events.append(ev)
            return events

        for i in range(self.LEAD_IN_DOT_COUNT):
            x = first_x + i * self.LEAD_IN_DOT_GAP

            red = Event()
            red.type = "Dialogue"
            red.Layer = 0
            red.Style = style
            red.Start = appear_time
            red.End = fade_out_end
            red.Text = (
                f"{{\\an5}}{{\\pos({x},{dots_y})}}"
                f"{{\\fad({config.fade_in_ms},{config.fade_out_ms})}}"
                f"{{\\c{accent}}}{{\\3c{accent}}}{{\\bord{bord}}}{{\\shad0}}"
                f"{{\\p1}}{circle}{{\\p0}}"
            )
            events.append(red)

            # Leftmost first: dot i is the (i + 1)th to turn.
            white = Event()
            white.type = "Dialogue"
            white.Layer = 0
            white.Style = style
            white.Start = appear_time + span * (i + 1) / self.LEAD_IN_DOT_COUNT
            white.End = fade_out_end
            white.Text = (
                f"{{\\an5}}{{\\pos({x},{dots_y})}}"
                f"{{\\fad(0,{config.fade_out_ms})}}"
                f"{{\\c{sung}}}{{\\3c{sung}}}{{\\bord{bord}}}{{\\shad0}}"
                f"{{\\p1}}{circle}{{\\p0}}"
            )
            events.append(white)

        return events

    def create_ass_events(
        self,
        state: LineState,
        style: Style,
        config: ScreenConfig,
        previous_end_time: Optional[float] = None,
        styles_by_singer: Optional[dict] = None,
    ) -> List[Event]:
        """Create ASS events for this line.

        If styles_by_singer is provided, the main event is tagged with the
        style for self.segment.singer (falling back to singer 1 when
        self.segment.singer is None). Otherwise the fallback `style` is used
        (solo / backward-compat path).
        """
        self.previous_end_time = previous_end_time
        events = []

        # Pick the style for this line
        line_style = style
        if styles_by_singer:
            singer_key = self.segment.singer if self.segment.singer is not None else 1
            line_style = styles_by_singer.get(singer_key, style)

        # Create lead-in event if needed
        lead_in_event = self._create_lead_in_event(state, line_style, config.video_width, config)
        if lead_in_event:
            events.extend(lead_in_event)

        # Create main lyrics event
        main_event = Event()
        main_event.type = "Dialogue"
        main_event.Layer = 0
        main_event.Style = line_style
        main_event.Start = state.timing.fade_in_time
        main_event.End = state.timing.end_time

        # Centre of the lyric column, which is not always the centre of the frame - a
        # video panel can occupy one side.
        column_centre = config.text_center_x or (config.video_width // 2)
        left_aligned = getattr(config, "text_align", "center") == "left"
        if left_aligned:
            # Pin every line's left edge to the column's own left edge rather than the
            # frame's, so left alignment still respects a column pushed aside for art.
            column_width = config.text_max_width or config.video_width
            x_pos = column_centre - column_width // 2
        else:
            x_pos = column_centre

        # Main lyrics text with positioning and fade
        text = (
            f"{{\\an{7 if left_aligned else 8}}}{{\\pos({x_pos},{state.y_position})}}"
            f"{{\\fad({config.fade_in_ms},{config.fade_out_ms})}}"
        )
        text += sung_tags(config, self.segment.end_time, state.timing.fade_in_time, state.timing.end_time)

        # Every line renders at the same size - no per-line scaling. Over-long lines are
        # wrapped upstream instead, where the split can be kept inside its own page.

        # Add the main lyrics text with karaoke timing
        text += self._create_ass_text(
            timedelta(seconds=state.timing.fade_in_time),
            styles_by_singer=styles_by_singer,
        )

        main_event.Text = text
        events.append(main_event)

        return events

    def _apply_case_transform(self, text: str) -> str:
        """Apply case transformation to text based on screen config setting."""
        transform = getattr(self.screen_config, 'text_case_transform', 'none')
        
        if transform == "uppercase":
            return text.upper()
        elif transform == "lowercase":
            return text.lower()
        elif transform == "propercase":
            return text.title()
        else:  # "none" or any other value
            return text

    def _create_ass_text(
        self,
        start_ts: timedelta,
        styles_by_singer: Optional[dict] = None,
    ) -> str:
        """Create the ASS text with karaoke timing tags and word-level singer overrides."""
        # Initial delay before first word
        first_word_time = self.segment.start_time

        # Add initial delay for regular lines
        start_time = max(0, (first_word_time - start_ts.total_seconds()) * 100)
        text = r"{\k" + str(int(round(start_time))) + r"}"

        # Highlight granularity. KARAOKE_HIGHLIGHT is the current switch:
        #   line     - the whole line flips at once (safest when word timings are
        #              shared out arithmetically rather than measured)
        #   word     - each word flips when its turn comes
        #   syllable - each syllable flips, so a long held word advances as it is sung
        # KARAOKE_LINE_HIGHLIGHT is the older boolean and still wins when set, so
        # existing invocations keep working.
        mode = os.environ.get("KARAOKE_HIGHLIGHT", "").strip().lower()
        legacy = os.environ.get("KARAOKE_LINE_HIGHLIGHT")
        if legacy is not None:
            mode = "line" if legacy != "0" else (mode if mode in ("word", "syllable") else "word")
        if mode not in ("line", "word", "syllable"):
            mode = "line"

        # How the sung colour arrives. KARAOKE_FILL:
        #   flip - the unit changes colour all at once when its turn comes (the set's
        #          previous default; safest when timings are shared out arithmetically,
        #          because a wipe makes an approximate boundary look precise)
        #   wipe - the colour sweeps through the unit left to right over its own
        #          duration, the familiar karaoke fill
        # Only the tags that carry text are switched: the initial delay and the gaps
        # between words stay \k, since a wipe with nothing to wipe is just a wait.
        fill = r"{\kf" if os.environ.get("KARAOKE_FILL", "").strip().lower() == "wipe" else r"{\k"

        words = [w for w in self.segment.words if w.text.replace("\n", "").strip()]
        if words and mode == "line":
            # Same rule as the per-word path: no space after a token ending in a hyphen,
            # so a compound split into two tokens still reads as one word.
            line_text = ""
            for i, w in enumerate(words):
                piece = self._apply_case_transform(w.text.replace("\n", "").strip())
                line_text += piece
                if i < len(words) - 1 and not piece.endswith("-"):
                    line_text += " "
            duration = int(round((words[-1].end_time - words[0].start_time) * 100))
            return text + fill + str(duration) + r"}" + line_text

        prev_end_time = first_word_time
        segment_singer = self.segment.singer if self.segment.singer is not None else 1
        word_gap = int(getattr(self.screen_config, "word_gap", 1) or 1)
        current_inline_singer = None  # tracks whether we've emitted a color override

        for word in self.segment.words:
            # Add gap between words if needed
            gap = word.start_time - prev_end_time
            if gap > 0.1:  # Only add gap if significant
                text += r"{\k" + str(int(round(gap * 100))) + r"}"

            # Add the word with its duration
            duration = int(round((word.end_time - word.start_time) * 100))
            # Apply case transformation to the word text
            # Defensive strip: Word.__post_init__ should already handle this,
            # but embedded newlines in ASS dialogue events cause silent word
            # loss so we guard against it at the output boundary too.
            clean_word_text = word.text.replace("\n", "").strip()
            transformed_text = self._apply_case_transform(clean_word_text)

            # Determine whether this word has a singer override
            word_singer = word.singer if word.singer is not None else segment_singer
            needs_override = (
                styles_by_singer is not None
                and word_singer != segment_singer
            )

            if needs_override and current_inline_singer != word_singer:
                override_style = styles_by_singer.get(word_singer)
                if override_style is not None:
                    # ASS inline format: &HBBGGRR&. Override primary (post-sung
                    # tint), secondary (pre-sung signature) and outline so the
                    # word is fully themed to its override singer, not just the
                    # after-sung tint.
                    def _bgr(rgba):
                        r, g, b = rgba[:3]
                        return f"{b:02X}{g:02X}{r:02X}"
                    text += r"{\1c&H" + _bgr(override_style.PrimaryColour) + r"&}"
                    text += r"{\2c&H" + _bgr(override_style.SecondaryColour) + r"&}"
                    text += r"{\3c&H" + _bgr(override_style.OutlineColour) + r"&}"
                    current_inline_singer = word_singer
                elif current_inline_singer is not None:
                    # Missing singer in map — reset to line's base style so the
                    # previous override color doesn't bleed onto this word.
                    text += r"{\r}"
                    current_inline_singer = None
            elif not needs_override and current_inline_singer is not None:
                text += r"{\r}"
                current_inline_singer = None

            # \k, not \kf: the unit flips to the sung colour all at once when its
            # turn comes and holds it for the rest of the line, instead of being
            # wiped through left-to-right.
            # Measured sub-parts win over every mode. A word carrying them has had its
            # insides aligned against the vocal - a hyphenated compound is four words
            # spelled as one - so those boundaries are as real as the word's own, and
            # there is nothing to interpolate. They are emitted without a space between
            # them, which is what keeps the original spelling on screen.
            # A hyphen is a word break that is not a space: "шиком-блеском" is two words
            # to a singer and stays one string on screen. So the halves are separate
            # tokens with their own measured timing, and the token carrying the hyphen
            # is followed by no space - otherwise the spelling breaks apart.
            # An empty token is a pause with a duration and nothing to draw. It still
            # emits its \k so the timing advances, but it must not contribute a space:
            # two real words either side of one would otherwise end up separated by two.
            sep = "" if (not clean_word_text or clean_word_text.endswith("-")) else " " * word_gap

            parts = getattr(word, "parts", None)
            if parts:
                shares = _share_duration(duration, [
                    max(1, int(round((p["end_time"] - p["start_time"]) * 100)))
                    for p in parts])
                for part, share in zip(parts, shares):
                    text += fill + str(share) + r"}" + self._apply_case_transform(part["text"])
                text += sep
            elif mode == "syllable":
                # Measured syllables (tools/syllables.py, a USDB chart, the timing editor)
                # when they still spell the word; otherwise cut by spelling and share the
                # word's time by letter count. The case transform is applied to the whole
                # word and the result cut at the same lengths, so "title" case does not
                # capitalise every syllable.
                syl = getattr(word, "syllables", None) or []
                if syl and "".join(s["text"] for s in syl) == clean_word_text:
                    pieces, at = [], 0
                    for s in syl:
                        pieces.append(transformed_text[at:at + len(s["text"])])
                        at += len(s["text"])
                    pieces[-1] += transformed_text[at:]
                    weights = [max(1, int(round((s["end_time"] - s["start_time"]) * 100))) for s in syl]
                else:
                    pieces = _syllables(transformed_text)
                    weights = [len(p) for p in pieces]
                if len(pieces) > 1:
                    shares = _share_duration(duration, weights)
                    for piece, share in zip(pieces, shares):
                        text += fill + str(share) + r"}" + piece
                    text += sep
                else:
                    text += fill + str(duration) + r"}" + transformed_text + sep
            else:
                text += fill + str(duration) + r"}" + transformed_text + sep

            prev_end_time = word.end_time  # Track the actual end time of the word

        # Close any lingering override
        if current_inline_singer is not None:
            text += r"{\r}"

        return text.rstrip()

    def __str__(self):
        return f"{{{self.segment.text}}}"
