import os
import logging
from typing import List, Optional, Tuple, Union
import subprocess
import json

from karaoke_gen.lyrics_transcriber.output.ass.section_screen import SectionScreen
from karaoke_gen.lyrics_transcriber.types import LyricsSegment, Word
from karaoke_gen.lyrics_transcriber.output.ass import LyricsScreen, LyricsLine
from karaoke_gen.lyrics_transcriber.output.ass.ass import ASS
from karaoke_gen.lyrics_transcriber.output.ass.style import Style
from karaoke_gen.lyrics_transcriber.output.ass.constants import ALIGN_TOP_CENTER
from karaoke_gen.lyrics_transcriber.output.ass import LyricsScreen
from karaoke_gen.lyrics_transcriber.output.ass.section_detector import SectionDetector
from karaoke_gen.lyrics_transcriber.output.ass.config import ScreenConfig


class SubtitlesGenerator:
    """Handles generation of subtitle files in various formats."""

    def __init__(
        self,
        output_dir: str,
        video_resolution: Tuple[int, int],
        font_size: int,
        line_height: int,
        styles: dict,
        subtitle_offset_ms: int = 0,
        logger: Optional[logging.Logger] = None,
        is_duet: bool = False,
    ):
        """Initialize SubtitleGenerator.

        Args:
            output_dir: Directory where output files will be written
            video_resolution: Tuple of (width, height) for video resolution
            font_size: Font size for subtitles
            line_height: Line height for subtitle positioning
            styles: Dictionary of style configurations
            subtitle_offset_ms: Offset for subtitle timing in milliseconds
            logger: Optional logger instance
        """
        self.output_dir = output_dir
        self.video_resolution = video_resolution
        self.font_size = font_size
        self.styles = styles
        self.is_duet = is_duet
        self.subtitle_offset_ms = subtitle_offset_ms
        
        # Create ScreenConfig with potential overrides from styles
        karaoke_styles = styles.get("karaoke", {})
        config_params = {
            "line_height": line_height,
            "video_width": video_resolution[0],
            "video_height": video_resolution[1]
        }
        
        # Add any overrides from styles
        screen_config_props = [
            "max_visible_lines",
            "top_padding",
            "screen_gap_threshold",
            "post_roll_time",
            "fade_in_ms",
            "fade_out_ms",
            "lead_in_color",
            "text_case_transform",
            "text_center_x",
            "text_center_y",
            "pixel_indicators",
            "text_max_width",
            "word_gap",
            "text_align",
            # New lead-in indicator configuration options
            "lead_in_enabled",
            "lead_in_width_percent",
            "lead_in_height_percent",
            "lead_in_opacity_percent",
            "lead_in_outline_thickness",
            "lead_in_outline_color",
            "lead_in_gap_threshold",
            "lead_in_horiz_offset_percent",
            "lead_in_vert_offset_percent",
        ]
        
        for prop in screen_config_props:
            if prop in karaoke_styles:
                config_params[prop] = karaoke_styles[prop]
        
        self.config = ScreenConfig(**config_params)
        # how a sung line steps back; ScreenConfig has no parameters for these
        self.config.sung_blur = karaoke_styles.get("sung_blur") or 0
        # lead-in made of emoji instead of dots (Piroman 29.10.2026): the character, its
        # size in px and the face; libass draws outlines only, so the face is monochrome
        self.config.lead_in_emoji = karaoke_styles.get("lead_in_emoji") or ""
        self.config.lead_in_emoji_size = int(karaoke_styles.get("lead_in_emoji_size") or 64)
        self.config.lead_in_emoji_font = karaoke_styles.get("lead_in_emoji_font") or "Noto Emoji"
        # centre of the row relative to the line's top; None = just above it. In the scroll
        # layout the line is drawn larger and lower than its box, and the row has to sit in
        # the gap under the line above, not on it (Piroman 172 s)
        self.config.lead_in_emoji_dy = karaoke_styles.get("lead_in_emoji_dy")
        self.config.sung_dim = karaoke_styles.get("sung_dim") or 0
        self.config.sung_outline = karaoke_styles.get("outline") or 0
        self.config.scroll_above = karaoke_styles.get("scroll_above")
        self.config.active_scale = karaoke_styles.get("active_scale") or 1
        self.config.scroll_fill = bool(karaoke_styles.get("scroll_fill"))
        self.config.fire_text = bool(karaoke_styles.get("fire_text"))
        self.config.sung_dark = karaoke_styles.get("sung_dark") or 0
        self.config.sung_blur_steps = karaoke_styles.get("sung_blur_steps")
        self.config.sung_dark_steps = karaoke_styles.get("sung_dark_steps")
        self.config.active_gap = karaoke_styles.get("active_gap", 0.15)
        self.logger = logger or logging.getLogger(__name__)

    def _get_output_path(self, output_prefix: str, extension: str) -> str:
        """Generate full output path for a file."""
        return os.path.join(self.output_dir, f"{output_prefix}.{extension}")

    def _get_audio_duration(self, audio_filepath: str, segments: Optional[List[LyricsSegment]] = None) -> float:
        """Get audio duration using ffprobe."""
        try:
            probe_cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", audio_filepath]
            probe_output = subprocess.check_output(probe_cmd, universal_newlines=True)
            probe_data = json.loads(probe_output)
            duration = float(probe_data["format"]["duration"])
            self.logger.debug(f"Detected audio duration: {duration:.2f}s")
            return duration
        except (subprocess.CalledProcessError, json.JSONDecodeError, KeyError) as e:
            self.logger.error(f"Failed to get audio duration: {e}")
            # Fallback to last segment end time plus buffer
            if segments:
                duration = segments[-1].end_time + 30.0
                self.logger.warning(f"Using fallback duration: {duration:.2f}s")
                return duration
            return 0.0

    def _detect_singers_in_use(self, segments: List[LyricsSegment], is_duet: bool) -> List[int]:
        """Scan segments + words for singer ids. Returns a sorted list with 1 always first.

        When is_duet is False, always returns [1] (solo path).
        """
        if not is_duet:
            return [1]

        found = {1}  # Singer 1 is always present as the default
        for seg in segments:
            if seg.singer is not None:
                found.add(seg.singer)
            for w in seg.words:
                if w.singer is not None:
                    found.add(w.singer)
        # Sort with 1 first, then 2, then 0 (Both) for stable output
        order = [1, 2, 0]
        return [sid for sid in order if sid in found]

    def generate_ass(self, segments: List[LyricsSegment], output_prefix: str, audio_filepath: str) -> str:
        self.logger.info("Generating ASS format subtitles")
        output_path = self._get_output_path(f"{output_prefix} (Karaoke)", "ass")

        try:
            self.logger.debug(f"Processing {len(segments)} segments")
            song_duration = self._get_audio_duration(audio_filepath, segments)

            screens = self._create_screens(segments, song_duration, audio_filepath)
            self.logger.debug(f"Created {len(screens)} initial screens")

            lyric_subtitles_ass = self._create_styled_subtitles(
                screens, self.video_resolution, self.font_size, segments=segments
            )
            self.logger.debug("Created styled subtitles")

            lyric_subtitles_ass.write(output_path)
            self.logger.info(f"ASS file generated: {output_path}")
            return output_path

        except Exception as e:
            self.logger.error(f"Failed to generate ASS file: {str(e)}", exc_info=True)
            raise

    def _wrap_wide(self, segments: List[LyricsSegment]) -> List[LyricsSegment]:
        """A line wider than the column is drawn as two (or more) screen lines, cut at the
        word boundary that leaves the halves most even - after a comma or before a bracket
        if one is near. Word timings are kept as they are; only the line they sit in is
        new. Scrolling and line-by-line only: the page plan counts segments, and cutting
        one would shift every page after it (29.10.2026, rap lines of Piroman 17)."""
        k = self.styles.get("karaoke", {})
        path = k.get("font_path") or ""
        if not path or not os.path.exists(path):
            return segments
        from PIL import ImageFont
        try:
            # libass sizes a font by its ascent + descent, not by its em
            from fontTools.ttLib import TTFont
            tt = TTFont(path, lazy=True)
            em = self.font_size * tt["head"].unitsPerEm / max(1, tt["hhea"].ascent - tt["hhea"].descent)
        except Exception:
            em = self.font_size * 0.7
        font = ImageFont.truetype(path, max(1, int(round(em))))
        scale = float(k.get("scale_x") or 100) / 100
        spacing = float(k.get("spacing") or 0)
        gap = int(k.get("word_gap") or 1)
        case = k.get("text_case_transform", "none")
        limit = self.config.text_max_width or self.video_resolution[0] - 120

        def shown(t):
            return t.upper() if case == "uppercase" else t.lower() if case == "lowercase" else t

        def width(ws):
            text = (" " * gap).join(shown(w.text.strip()) for w in ws if w.text.strip())
            return font.getlength(text) * scale + spacing * len(text)

        def piece(seg, ws, n):
            return LyricsSegment(id=f"{seg.id}.{n}", text=" ".join(w.text.strip() for w in ws if w.text.strip()),
                                 words=ws, start_time=ws[0].start_time, end_time=ws[-1].end_time, singer=seg.singer)

        def cut(seg):
            ws = list(seg.words)
            if len([w for w in ws if w.text.strip()]) < 2 or width(ws) <= limit:
                return [seg]
            best = None
            for i in range(1, len(ws)):
                cost = max(width(ws[:i]), width(ws[i:]))
                before, after = ws[i - 1].text.strip(), ws[i].text.strip()
                if before[-1:] in ",.!?:;)" or after[:1] in "(«\"":
                    cost *= 0.85
                if best is None or cost < best[0]:
                    best = (cost, i)
            i = best[1]
            return cut(piece(seg, ws[:i], 1)) + cut(piece(seg, ws[i:], 2))

        out = []
        for seg in segments:
            parts = cut(seg)
            if len(parts) > 1:
                self.logger.info(f"Wrapped into {len(parts)}: {seg.text[:60]}")
            out.extend(parts)
        return out

    def _create_screens(self, segments: List[LyricsSegment], song_duration: float, audio_filepath: str = None) -> List[LyricsScreen]:
        """Create screens from segments with detailed logging."""
        if os.environ.get("KARAOKE_LAYOUT", "page").strip().lower() in ("scroll", "line"):
            segments = self._wrap_wide(segments)
        self.logger.debug("Creating screens from segments")

        # Apply timing offset to segments if needed
        if self.subtitle_offset_ms != 0:
            self.logger.info(f"Subtitle offset: {self.subtitle_offset_ms}ms")

            offset_seconds = self.subtitle_offset_ms / 1000.0
            segments = [
                LyricsSegment(
                    id=seg.id,  # Preserve original segment ID
                    text=seg.text,
                    words=[
                        Word(
                            id=word.id,  # Preserve original word ID
                            text=word.text,
                            start_time=max(0, word.start_time + offset_seconds),
                            end_time=word.end_time + offset_seconds,
                            confidence=word.confidence,
                            created_during_correction=getattr(word, "created_during_correction", False),  # Preserve correction flag
                            singer=word.singer,  # Preserve word-level singer override
                        )
                        for word in seg.words
                    ],
                    start_time=max(0, seg.start_time + offset_seconds),
                    end_time=seg.end_time + offset_seconds,
                    singer=seg.singer,  # Preserve segment-level singer
                )
                for seg in segments
            ]
            self.logger.info(f"Applied {self.subtitle_offset_ms}ms offset to segment timings")

        # Create section screens and get instrumental boundaries
        section_screens = self._create_section_screens(segments, song_duration, audio_filepath)
        instrumental_times = self._get_instrumental_times(section_screens)

        # Create regular lyric screens
        lyric_screens = self._create_lyric_screens(segments, instrumental_times)

        # Merge and process all screens
        all_screens = self._merge_and_process_screens(section_screens, lyric_screens)

        # Log final results
        self._log_final_screens(all_screens)

        return all_screens

    def _create_section_screens(self, segments: List[LyricsSegment], song_duration: float, audio_filepath: str = None) -> List[SectionScreen]:
        """Create section screens using SectionDetector."""
        section_detector = SectionDetector(logger=self.logger, config=self.config)
        # Judge silence from the full vocal if the pipeline exposed it: the stem that
        # gets transcribed may be the lead only, which drops out under harmonies and
        # would make a sung passage look like an instrumental break.
        vocals_path = os.environ.get("KARAOKE_VOCALS_FOR_SECTIONS") or audio_filepath
        return section_detector.process_segments(segments, self.video_resolution, self.config.line_height, song_duration, vocals_path=vocals_path)

    def _get_instrumental_times(self, section_screens: List[SectionScreen]) -> List[Tuple[float, float]]:
        """Extract instrumental section time boundaries."""
        instrumental_times = [
            (s.start_time, s.end_time) for s in section_screens if isinstance(s, SectionScreen) and s.section_type == "INSTRUMENTAL"
        ]

        self.logger.debug(f"Found {len(instrumental_times)} instrumental sections:")
        for start, end in instrumental_times:
            self.logger.debug(f"  {start:.2f}s - {end:.2f}s")

        return instrumental_times

    def _create_lyric_screens(self, segments: List[LyricsSegment], instrumental_times: List[Tuple[float, float]]) -> List[LyricsScreen]:
        """Create regular lyric screens, handling instrumental boundaries."""
        screens: List[LyricsScreen] = []
        current_screen: Optional[LyricsScreen] = None

        # An explicit page plan, e.g. "4,6,6,4" - sizes of consecutive pages. Songs
        # group by sense, not by a fixed count, and this track's own sheet has pages of
        # four and six. When set it overrides max_visible_lines entirely.
        forced_breaks = []
        # Scrolling and line-by-line have no pages: a screen is the whole run of lines
        # between instrumental breaks, and the screen moves the lines itself.
        flow = os.environ.get("KARAOKE_LAYOUT", "page").strip().lower() in ("scroll", "line")
        plan = "" if flow else os.environ.get("KARAOKE_PAGE_GROUPS", "").strip()
        if plan:
            try:
                pos = 0
                for size in [int(n) for n in plan.split(",") if n.strip()]:
                    forced_breaks.append(pos)
                    pos += size
                self.logger.info(f"Page plan in use: {plan} (breaks before segments {forced_breaks})")
            except ValueError:
                self.logger.warning(f"Ignoring malformed KARAOKE_PAGE_GROUPS={plan!r}")
                forced_breaks = []

        # The plan is indexed by segment, so walk it with a pointer rather than by
        # counting placed lines: if a segment is ever skipped the two would drift apart
        # and a break would be missed, letting a page grow past the positions available.
        brk = 0

        for i, segment in enumerate(segments):
            self.logger.debug(f"Processing segment {i}: {segment.start_time:.2f}s - {segment.end_time:.2f}s")

            # Skip segments in instrumental sections
            if self._is_in_instrumental_section(segment, instrumental_times):
                continue

            # Check if we need a new screen
            if forced_breaks:
                needs_new = brk < len(forced_breaks) and i >= forced_breaks[brk]
                if needs_new:
                    brk += 1
            else:
                needs_new = self._should_start_new_screen(current_screen, segment, instrumental_times, flow)

            # Safety net: a page can never hold more lines than there are positions.
            if not flow and current_screen is not None and len(current_screen.lines) >= self.config.max_visible_lines:
                needs_new = True

            if needs_new or current_screen is None:
                # fmt: off
                current_screen = LyricsScreen(
                    video_size=self.video_resolution,
                    line_height=self.config.line_height,
                    config=self.config,
                    logger=self.logger
                )
                # fmt: on
                screens.append(current_screen)
                self.logger.debug("  Created new screen")

            # Add line to current screen
            line = LyricsLine(logger=self.logger, segment=segment, screen_config=self.config)
            current_screen.lines.append(line)
            self.logger.debug(f"  Added line to screen (now has {len(current_screen.lines)} lines)")

        return screens

    def _is_in_instrumental_section(self, segment: LyricsSegment, instrumental_times: List[Tuple[float, float]]) -> bool:
        """Check if a segment falls within any instrumental section."""
        for inst_start, inst_end in instrumental_times:
            if segment.start_time >= inst_start and segment.start_time < inst_end:
                self.logger.debug(f"  Skipping segment - falls within instrumental {inst_start:.2f}s - {inst_end:.2f}s")
                return True
        return False

    def _should_start_new_screen(
        self, current_screen: Optional[LyricsScreen], segment: LyricsSegment, instrumental_times: List[Tuple[float, float]],
        flow: bool = False,
    ) -> bool:
        """Determine if a new screen should be started."""
        if current_screen is None:
            return True

        if not flow and len(current_screen.lines) >= self.config.max_visible_lines:
            return True

        # Check if this segment is first after any instrumental section
        if current_screen.lines:
            prev_segment = current_screen.lines[-1].segment
            for inst_start, inst_end in instrumental_times:
                if prev_segment.end_time <= inst_start and segment.start_time >= inst_end:
                    self.logger.debug(f"  Forcing new screen - first segment after instrumental {inst_start:.2f}s - {inst_end:.2f}s")
                    return True

        return False

    def _merge_and_process_screens(
        self, section_screens: List[SectionScreen], lyric_screens: List[LyricsScreen]
    ) -> List[Union[SectionScreen, LyricsScreen]]:
        """Merge section and lyric screens in chronological order."""
        # Sort all screens by start time
        return sorted(section_screens + lyric_screens, key=lambda s: s.start_ts)

    def _log_final_screens(self, screens: List[Union[SectionScreen, LyricsScreen]]) -> None:
        """Log details of all final screens."""
        self.logger.debug("Final screens created:")
        for i, screen in enumerate(screens):
            self.logger.debug(f"Screen {i + 1}:")
            if isinstance(screen, SectionScreen):
                self.logger.debug(f"  Section: {screen.section_type}")
                self.logger.debug(f"  Text: {screen.text}")
                self.logger.debug(f"  Time: {screen.start_time:.2f}s - {screen.end_time:.2f}s")
            else:
                self.logger.debug(f"  Number of lines: {len(screen.lines)}")
                for j, line in enumerate(screen.lines):
                    self.logger.debug(f"    Line {j + 1} ({line.segment.start_time:.2f}s - {line.segment.end_time:.2f}s): {line}")

    def _create_styled_ass_instance(self, resolution, fontsize, segments=None):
        from karaoke_gen.lyrics_transcriber.output.ass.style import build_karaoke_styles

        a = ASS()
        a.set_resolution(resolution)

        a.styles_format = [
            "Name",
            "Fontname",
            "Fontpath",
            "Fontsize",
            "PrimaryColour",
            "SecondaryColour",
            "OutlineColour",
            "BackColour",
            "Bold",
            "Italic",
            "Underline",
            "StrikeOut",
            "ScaleX",
            "ScaleY",
            "Spacing",
            "Angle",
            "BorderStyle",
            "Outline",
            "Shadow",
            "Alignment",
            "MarginL",
            "MarginR",
            "MarginV",
            "Encoding",
        ]

        karaoke_styles = self.styles.get("karaoke", {})
        singers_in_use = self._detect_singers_in_use(segments or [], self.is_duet)
        solo = not self.is_duet or singers_in_use == [1]

        # Build styles (one for solo, N for duet).
        style_list = build_karaoke_styles(karaoke_styles, singers=singers_in_use, solo=solo)

        # All styles share the same alignment and fontsize (the fontsize param is authoritative —
        # it can be overridden by preview_mode in the caller)
        for s in style_list:
            s.Fontsize = fontsize
            s.Alignment = ALIGN_TOP_CENTER
            a.add_style(s)

        # Build the singer→Style map (used for duet path; None for solo)
        styles_by_singer = None
        if not solo:
            name_to_singer = {"Karaoke.Singer1": 1, "Karaoke.Singer2": 2, "Karaoke.Both": 0}
            styles_by_singer = {name_to_singer[s.Name]: s for s in style_list}

        a.events_format = ["Layer", "Style", "Start", "End", "MarginV", "Text"]
        # Primary (fallback) style is the first one (singer 1 for duet, ass_name for solo)
        primary_style = style_list[0]
        return a, primary_style, styles_by_singer

    def _create_styled_subtitles(
        self,
        screens: List[Union[SectionScreen, LyricsScreen]],
        resolution: Tuple[int, int],
        fontsize: int,
        segments: Optional[List[LyricsSegment]] = None,
    ) -> ASS:
        """Create styled ASS subtitles from all screens."""
        ass_file, style, styles_by_singer = self._create_styled_ass_instance(resolution, fontsize, segments=segments)

        active_lines = []
        previous_instrumental_end = None

        for index, screen in enumerate(screens):
            if isinstance(screen, SectionScreen):
                section_events, _ = screen.as_ass_events(style=style)
                for event in section_events:
                    ass_file.add(event)

                previous_instrumental_end = screen.end_time
                active_lines = []
                self.logger.debug(f"Found instrumental section ending at {screen.end_time:.2f}s")
                continue

            # When the next page's first line starts being sung, that page has to be
            # on screen already - so this page's hold is capped by it. An instrumental
            # section in between resets the chain, so stop looking at one.
            next_screen_start = None
            for later in screens[index + 1:]:
                if isinstance(later, SectionScreen):
                    break
                if getattr(later, "lines", None):
                    next_screen_start = min(line.segment.start_time for line in later.lines)
                break

            self.logger.debug(f"Processing screen with instrumental_end={previous_instrumental_end}")
            events, active_lines = screen.as_ass_events(
                style=style,
                previous_active_lines=active_lines,
                previous_instrumental_end=previous_instrumental_end,
                styles_by_singer=styles_by_singer,
                next_screen_start=next_screen_start,
            )

            if previous_instrumental_end is not None:
                self.logger.debug("Clearing instrumental end time after processing post-instrumental screen")
                previous_instrumental_end = None

            for event in events:
                ass_file.add(event)

        return ass_file
