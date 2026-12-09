from dataclasses import dataclass
from typing import List, Optional, Literal, Tuple
import logging
from datetime import timedelta

from karaoke_gen.lyrics_transcriber.output.ass.style import Style
from karaoke_gen.lyrics_transcriber.output.ass.event import Event
from karaoke_gen.lyrics_transcriber.output.ass.lyrics_screen import ScreenConfig


@dataclass
class SectionScreen:
    """Special screen for instrumental sections."""

    section_type: Literal["INTRO", "OUTRO", "INSTRUMENTAL"]
    start_time: float
    end_time: float
    video_size: Tuple[int, int]
    line_height: int
    logger: Optional[logging.Logger] = None
    config: Optional[ScreenConfig] = None

    def __post_init__(self):
        self._initialize_logger_and_config()
        self._calculate_duration()
        self._adjust_timing()
        self._create_text()

    def _initialize_logger_and_config(self):
        """Initialize logger and config with defaults if not provided."""
        if self.logger is None:
            self.logger = logging.getLogger(__name__)
        if self.config is None:
            self.config = ScreenConfig(line_height=self.line_height)
        
        self.config.video_width = self.video_size[0]
        self.config.video_height = self.video_size[1]

    def _calculate_duration(self):
        """Calculate duration before any timing adjustments."""
        self.original_duration = round(self.end_time - self.start_time)

    def _adjust_timing(self):
        """Apply timing adjustments based on section type."""
        if self.section_type == "INTRO":
            self.start_time = 1.0  # Start after 1 second
            self.end_time = self.end_time - 5.0  # End 5 seconds before next section

    def _create_text(self):
        """Create the section label. The remaining seconds are shown by the countdown
        bar instead of being baked into this string."""
        self.text = f"♪ {self.section_type} ♪"

    def _calculate_start_time(self, previous_active_lines: Optional[List[Tuple[float, int, str]]] = None) -> float:
        """Calculate start time accounting for previous lines."""
        start_time = self.start_time
        if previous_active_lines:
            latest_end = max(end + (self.config.fade_out_ms / 1000) for end, _, _ in previous_active_lines)
            start_time = max(start_time, latest_end)
        return start_time

    def _calculate_vertical_position(self) -> int:
        """Calculate vertical position for centered text."""
        return (self.video_size[1] - self.line_height) // 2

    # Countdown bar geometry, as fractions of the frame where sensible.
    BAR_WIDTH_FRAC = 0.42
    BAR_HEIGHT = 14
    BAR_RISE = 34        # bar sits above centre so bar+count read as a centred pair
    NUMBER_OFFSET = 58   # remaining-seconds readout this far below centre
    NUMBER_SIZE = 115    # bigger than the body text; it is the thing being read

    @staticmethod
    def _bgr(colour) -> str:
        """ASS wants &HBBGGRR&. Styles carry colours as RGBA tuples."""
        try:
            r, g, b = colour[:3]
            return f"{int(b):02X}{int(g):02X}{int(r):02X}"
        except (TypeError, ValueError, IndexError):
            return "FFFFFF"

    def _new_event(self, style: Style, start: float, end: float, text: str) -> Event:
        event = Event()
        event.type = "Dialogue"
        event.Layer = 0
        event.Style = style
        event.Start = start
        event.End = end
        event.MarginV = 0
        event.Text = text
        return event

    def _countdown_events(self, style: Style, start_time: float) -> List[Event]:
        """Build a draining progress bar with a seconds readout.

        The bar is two events, not one per frame: a lit track, and a full-width
        rectangle in the unsung colour clipped to the track and slid in from the right
        with \\move, so the lit part shrinks towards the left as time runs out. Only
        the numeric readout needs an event per second.
        """
        # Follow the lyric column: if the text has moved aside for a video panel, the
        # countdown belongs beside it too, not stranded under the picture.
        cx = getattr(self.config, "text_center_x", None) or (self.video_size[0] // 2)
        cy = getattr(self.config, "text_center_y", None) or (self.video_size[1] // 2)
        column = getattr(self.config, "text_max_width", None) or self.video_size[0]
        bar_w = int(column * 0.72)
        bar_h = self.BAR_HEIGHT
        x0 = cx - bar_w // 2
        y0 = cy - bar_h // 2 - self.BAR_RISE

        duration = max(0.1, self.end_time - start_time)
        fade = f"{{\\fad({self.config.fade_in_ms},{self.config.fade_out_ms})}}"
        rect = f"m 0 0 l {bar_w} 0 l {bar_w} {bar_h} l 0 {bar_h}"

        # The bar borrows the two colours the words use. It stands fully lit (the sung
        # colour) and the unsung colour takes it over from the right end towards the
        # left as the wait runs out, so what is left of the wait is the lit part that
        # remains - a timer draining, not a word being sung. That is the operator's
        # rule of 21.09.2026 (evening), replacing the morning's "dim to bright" fill;
        # the lead-in dots go the other way (sung captures unsung, left to right).
        # The count stays lit so it is readable on a projector.
        lit = self._bgr(getattr(style, "PrimaryColour", None))
        spent = self._bgr(getattr(style, "SecondaryColour", None))

        events = []

        # No label and no note glyphs during the wait - just the bar and the count.

        if getattr(self.config, "pixel_indicators", False):
            # A row of blocks that go out one at a time from the right, instead of a
            # bar sliding smoothly: nothing on a pixel-art track moves by a fraction
            # of a pixel, and the count of blocks left is readable the way the dots
            # above a line are.
            block, gap = 24, 8
            n = max(4, bar_w // (block + gap))
            row_w = n * block + (n - 1) * gap
            bx0 = cx - row_w // 2
            by0 = cy - block // 2 - self.BAR_RISE
            sq = f"m 0 0 l {block} 0 l {block} {block} l 0 {block}"
            for i in range(n):
                bx = bx0 + i * (block + gap)
                events.append(self._new_event(
                    style, start_time, self.end_time,
                    f"{fade}{{\\an7}}{{\\pos({bx},{by0})}}{{\\bord0}}{{\\shad0}}"
                    f"{{\\1c&H{lit}&}}{{\\p1}}{sq}{{\\p0}}",
                ))
                # Blocks go out one at a time from the right as the wait is spent:
                # the rightmost first, the leftmost as the line arrives.
                off_at = start_time + duration * ((n - 1 - i) / n)
                events.append(self._new_event(
                    style, max(start_time, off_at), self.end_time,
                    f"{{\\fad(0,{self.config.fade_out_ms})}}{{\\an7}}{{\\pos({bx},{by0})}}"
                    f"{{\\bord0}}{{\\shad0}}{{\\1c&H{spent}&}}{{\\p1}}{sq}{{\\p0}}",
                ))
        else:
            # The track: the full span lit, in the sung colour.
            events.append(self._new_event(
                style, start_time, self.end_time,
                f"{fade}{{\\an7}}{{\\pos({x0},{y0})}}{{\\bord0}}{{\\shad0}}"
                f"{{\\1c&H{lit}&}}{{\\p1}}{rect}{{\\p0}}",
            ))

            # Draining sweep: the unsung colour slides in from the right inside a clip
            # fixed to the track, so the lit part shrinks towards the left edge.
            events.append(self._new_event(
                style, start_time, self.end_time,
                f"{fade}{{\\an7}}{{\\move({x0 + bar_w},{y0},{x0},{y0})}}"
                f"{{\\clip({x0},{y0},{x0 + bar_w},{y0 + bar_h})}}{{\\bord0}}{{\\shad0}}"
                f"{{\\1c&H{spent}&}}{{\\p1}}{rect}{{\\p0}}",
            ))

        # Seconds remaining, one event per second.
        total = int(duration)
        for i in range(total):
            seg_start = start_time + i
            remaining = total - i
            events.append(self._new_event(
                style, seg_start, min(seg_start + 1, self.end_time),
                f"{{\\an5}}{{\\pos({cx},{cy + self.NUMBER_OFFSET})}}"
                f"{{\\fs{self.NUMBER_SIZE}}}{{\\bord3}}{{\\1c&H{lit}&}}{remaining}",
            ))

        return events

    def as_ass_events(
        self,
        style: Style,
        previous_active_lines: Optional[List[Tuple[float, int, str]]] = None,
        previous_instrumental_end: Optional[float] = None,
    ) -> Tuple[List[Event], List[Tuple[float, int, str]]]:
        """Create ASS events for section markers with a countdown bar."""
        self.logger.debug(f"Creating section countdown for {self.section_type}")

        start_time = self._calculate_start_time(previous_active_lines)
        events = self._countdown_events(style, start_time)

        self.logger.debug(
            f"Created {len(events)} section events for {self.section_type} "
            f"({start_time:.2f}s - {self.end_time:.2f}s)"
        )
        return events, []  # No active lines to track for sections

    @property
    def start_ts(self) -> timedelta:
        """Get start timestamp."""
        return timedelta(seconds=self.start_time)

    @property
    def end_ts(self) -> timedelta:
        """Get end timestamp."""
        return timedelta(seconds=self.end_time)

    def __str__(self):
        return f"{self.section_type} {self.start_ts} - {self.end_ts}"
