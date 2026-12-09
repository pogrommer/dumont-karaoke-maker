from dataclasses import dataclass
from typing import List, Optional, Tuple
import logging
import os
import re
from datetime import timedelta

from karaoke_gen.lyrics_transcriber.output.ass.style import Style
from karaoke_gen.lyrics_transcriber.output.ass.event import Event
from karaoke_gen.lyrics_transcriber.output.ass.lyrics_line import LyricsLine, sung_tags
from karaoke_gen.lyrics_transcriber.output.ass.config import ScreenConfig, LineTimingInfo, LineState


# How lines come and go (KARAOKE_LAYOUT, operator's request of 29.10.2026):
#   page   - a page of lines appears as a block and leaves as a block (the house default)
#   scroll - lines run bottom to top: a new line enters below, the sung ones move up and out
#   line   - two rows; a sung line is replaced by the next one while its neighbour is sung
LAYOUTS = ("page", "scroll", "line")


def layout_mode() -> str:
    mode = os.environ.get("KARAOKE_LAYOUT", "page").strip().lower()
    return mode if mode in LAYOUTS else "page"


_K_TAG = re.compile(r"\{\\(kf|ko|k|K)(\d+)\}")


def shift_karaoke(text: str, cs: int) -> str:
    """Karaoke tags count from the start of their event. A line that moves is drawn as
    several events; each later one starts cs centiseconds into the line, so that much is
    taken off the front of the tags - what was already sung stays sung."""
    if cs <= 0:
        return text
    left = [cs]

    def take(m):
        d = int(m.group(2))
        used = min(d, left[0])
        left[0] -= used
        return "{\\%s%d}" % (m.group(1), d - used)

    return _K_TAG.sub(take, text)


class PositionStrategy:
    """Handles calculation of vertical positions for lines."""

    def __init__(self, video_size: Tuple[int, int], config: ScreenConfig):
        self.video_size = video_size
        self.config = config

    def calculate_line_positions(self, count: Optional[int] = None) -> List[int]:
        """Vertical positions, centred on the number of lines the page actually holds.

        Pages no longer all carry the same count - a bracketed aside gets its own line,
        so some run longer. Laying every page out against max_visible_lines would leave
        the short ones hugging the top of the frame.
        """
        if not count:
            return PositionCalculator.calculate_line_positions(self.config)
        block = count * self.config.line_height
        centre = getattr(self.config, "text_center_y", None) or self.config.video_height // 2
        first = max(0, centre - block // 2)
        return [first + i * self.config.line_height for i in range(count)]


class PositionCalculator:
    """Shared position calculation logic."""

    @staticmethod
    def calculate_first_line_position(config: ScreenConfig) -> int:
        """Calculate vertical position of first line."""
        total_height = config.max_visible_lines * config.line_height
        return config.top_padding + (config.video_height - total_height - config.top_padding) // 4

    @staticmethod
    def calculate_line_positions(config: ScreenConfig) -> List[int]:
        """Calculate vertical positions for all possible lines."""
        first_pos = PositionCalculator.calculate_first_line_position(config)
        return [first_pos + (i * config.line_height) for i in range(config.max_visible_lines)]

    @staticmethod
    def position_to_line_index(y_position: int, config: ScreenConfig) -> int:
        """Convert y-position to 0-based line index."""
        first_pos = PositionCalculator.calculate_first_line_position(config)
        return (y_position - first_pos) // config.line_height

    @staticmethod
    def line_index_to_position(index: int, config: ScreenConfig) -> int:
        """Convert 0-based line index to y-position."""
        first_pos = PositionCalculator.calculate_first_line_position(config)
        return first_pos + (index * config.line_height)


class TimingStrategy:
    """Handles calculation of line timings during screen transitions."""

    def __init__(self, config: ScreenConfig, logger: Optional[logging.Logger] = None):
        self.config = config
        self.logger = logger or logging.getLogger(__name__)

    def calculate_line_timings(
        self,
        current_lines: List[LyricsLine],
        previous_active_lines: Optional[List[Tuple[float, int, str]]] = None,
        previous_instrumental_end: Optional[float] = None,
        next_screen_start: Optional[float] = None,
    ) -> List[LineTimingInfo]:
        """Calculate timing information for each line in the screen."""
        previous_active_lines = previous_active_lines or []

        # If no previous lines, determine appropriate start time
        if not previous_active_lines:
            if previous_instrumental_end is not None:
                # For post-instrumental, start right after the instrumental
                return self._calculate_simultaneous_timings(current_lines, fade_in_start=previous_instrumental_end,
                                                            next_screen_start=next_screen_start)
            else:
                # For first screen, start at 0
                return self._calculate_simultaneous_timings(current_lines, fade_in_start=0.0,
                                                            next_screen_start=next_screen_start)

        # All lines of the previous screen must finish (incl. fade-out) before
        # the new screen appears as a block - avoids new lines popping in above
        # while lines below are still playing.
        block_fade_in_time = max(
            (end_time + (self.config.fade_out_ms / 1000) for end_time, _, _ in previous_active_lines),
            default=0,
        )

        # The screen also leaves as a block: every line holds until the last one on the
        # page is done. Per-line ends made already-sung lines disappear one by one.
        block_end_time = max(line.segment.end_time for line in current_lines) + self.config.post_roll_time

        block_end_time = self._clamp_to_next_page(block_end_time, current_lines, next_screen_start)

        # Calculate timings for each line
        timings = []
        positions = PositionCalculator.calculate_line_positions(self.config)
        for i, (line, position) in enumerate(zip(current_lines, positions)):
            # Whole screen fades in together, once the previous screen is fully done
            fade_in_time = block_fade_in_time

            # Calculate remaining timing information
            end_time = block_end_time
            fade_out_time = end_time + (self.config.fade_out_ms / 1000)
            # Clear time is now just the fade out time
            clear_time = fade_out_time

            # fmt: off
            timing = LineTimingInfo(
                fade_in_time=fade_in_time,
                end_time=end_time,
                fade_out_time=fade_out_time,
                clear_time=clear_time
            )
            # fmt: on
            timings.append(timing)

            line_index = PositionCalculator.position_to_line_index(position, self.config)
            self.logger.debug(
                f"    Line {line_index + 1}: '{line.segment.text}' "
                f"fades in at {fade_in_time:.2f}s (block fade-in time)"
            )

        return timings

    def _clamp_to_next_page(self, block_end_time, current_lines, next_screen_start):
        """The rule (operator, 21.09.2026): the moment the next page's first line starts
        being sung, the current page goes - whether or not its own lines have finished.
        A word still being sung when the flip comes loses the rest of its sweep; the
        alternative, holding the page, shifted the next line to the flip and ran it
        over its neighbour (HALF-WAY, first page). The clamp only ever pulls the flip
        earlier. If the next page starts before this page's last line has even begun,
        the timings are out of order and that line will never be seen - said in the
        log, not silently absorbed."""
        if next_screen_start is None:
            return block_end_time
        latest_end = next_screen_start - (self.config.fade_out_ms / 1000)
        if latest_end >= block_end_time:
            return block_end_time
        last_start = max(line.segment.start_time for line in current_lines)
        if latest_end < last_start:
            self.logger.warning(
                f"    Next page starts at {next_screen_start:.2f}s, before this page's "
                f"last line starts ({last_start:.2f}s) - that line will be flipped away "
                f"unsung; check the timings"
            )
        self.logger.debug(
            f"    Page end pulled in from {block_end_time:.2f}s to {latest_end:.2f}s "
            f"so the next page is up by {next_screen_start:.2f}s"
        )
        return latest_end

    def _calculate_simultaneous_timings(self, lines: List[LyricsLine], fade_in_start: float,
                                        next_screen_start: Optional[float] = None) -> List[LineTimingInfo]:
        """Calculate timings for screens where all lines appear together."""
        # One shared end for the whole screen, keyed off its last line. Timing each
        # line to its own end made sung lines wink out one at a time, emptying the
        # page from the top and dragging the remaining block off centre.
        block_end = max(line.segment.end_time for line in lines) + self.config.post_roll_time
        # The first page of the song and every page after a break come through here,
        # and they need the same clamp as the pages that follow another page.
        block_end = self._clamp_to_next_page(block_end, lines, next_screen_start)
        fade_out = block_end + (self.config.fade_out_ms / 1000)
        return [
            LineTimingInfo(
                fade_in_time=fade_in_start,
                end_time=block_end,
                fade_out_time=fade_out,
                clear_time=fade_out,
            )
            for _ in lines
        ]


@dataclass
class LyricsScreen:
    """Represents a screen of lyrics (multiple lines)."""

    video_size: Tuple[int, int]
    line_height: int
    lines: List[LyricsLine] = None  # Make lines optional
    logger: Optional[logging.Logger] = None
    post_instrumental: bool = False
    config: Optional[ScreenConfig] = None

    def __post_init__(self):
        if self.logger is None:
            self.logger = logging.getLogger(__name__)
        if self.config is None:
            self.config = ScreenConfig(line_height=self.line_height)
        else:
            # Ensure line_height is consistent
            self.config.line_height = self.line_height

        # Initialize empty lines list if None
        if self.lines is None:
            self.lines = []

        # Update video height in config
        self.config.video_width = self.video_size[0]
        self.config.video_height = self.video_size[1]

        # Initialize strategies
        self.position_strategy = PositionStrategy(self.video_size, self.config)
        self.timing_strategy = TimingStrategy(self.config, self.logger)

    def as_ass_events(
        self,
        style: Style,
        previous_active_lines: Optional[List[Tuple[float, int, str]]] = None,
        previous_instrumental_end: Optional[float] = None,
        styles_by_singer: Optional[dict] = None,
        next_screen_start: Optional[float] = None,
    ) -> Tuple[List[Event], List[Tuple[float, int, str]]]:
        """Convert screen to ASS events. Returns (events, active_lines)."""
        if layout_mode() != "page":
            return self._flow_events(layout_mode(), style, previous_instrumental_end,
                                     styles_by_singer, next_screen_start)

        events = []
        active_lines = []
        previous_active_lines = previous_active_lines or []

        # Find the latest end time from previous lines
        previous_end_time = None
        if previous_active_lines:
            previous_end_time = max(end_time for end_time, _, _ in previous_active_lines)

        # Log active lines from previous screen
        if previous_active_lines:
            self.logger.debug("  Active lines from previous screen:")
            for end, pos, text in previous_active_lines:
                # Convert y-position back to line index (0-based)
                line_index = PositionCalculator.position_to_line_index(pos, self.config)
                clear_time = end + (self.config.fade_out_ms / 1000)
                self.logger.debug(
                    f"    Line {line_index + 1}: '{text}' "
                    f"(ends {end:.2f}s, fade out {end + (self.config.fade_out_ms / 1000):.2f}s, clear {clear_time:.2f}s)"
                )

        # Calculate positions and timings
        positions = self.position_strategy.calculate_line_positions(len(self.lines))
        # fmt: off
        timings = self.timing_strategy.calculate_line_timings(
            current_lines=self.lines,
            previous_active_lines=previous_active_lines,
            previous_instrumental_end=previous_instrumental_end,
            next_screen_start=next_screen_start
        )
        # fmt: on

        # Create line states and events
        for i, (line, timing) in enumerate(zip(self.lines, timings)):
            y_position = positions[i]

            # Create line state
            line_state = LineState(text=line.segment.text, timing=timing, y_position=y_position)

            # Create ASS events with previous end time info
            # fmt: off
            line_events = line.create_ass_events(
                state=line_state,
                style=style,
                config=self.config,
                previous_end_time=previous_end_time,
                styles_by_singer=styles_by_singer,
            )
            # fmt: on
            events.extend(line_events)

            # Track this line's end time for the next screen
            previous_end_time = timing.end_time
            active_lines.append((timing.end_time, y_position, line.segment.text))

            # Log line placement with index
            self.logger.debug(f"    Line {i + 1}: '{line.segment.text}'")

        return events, active_lines

    GLIDE = 0.25          # seconds a line takes to move one row
    SETTLE = 3.5          # a line is in its place this long before it is sung (the dots need 3)

    def _widths(self, style) -> list:
        """How wide each line is drawn, px, measured the way libass sizes the font."""
        path = getattr(style, "Fontpath", "") or ""
        if not path or not os.path.exists(path):
            return [0] * len(self.lines)
        from PIL import ImageFont
        try:
            from fontTools.ttLib import TTFont
            tt = TTFont(path, lazy=True)
            em = style.Fontsize * tt["head"].unitsPerEm / max(1, tt["hhea"].ascent - tt["hhea"].descent)
        except Exception:
            em = style.Fontsize * 0.7
        font = ImageFont.truetype(path, max(1, int(round(em))))
        sx = float(getattr(style, "ScaleX", 100) or 100) / 100
        out = []
        for line in self.lines:
            text = line._apply_case_transform(" ".join(w.text.strip() for w in line.segment.words if w.text.strip()))
            out.append(font.getlength(text) * sx)
        return out

    def _look(self, d) -> str:
        """Scrolling: the farther a line is from the active one, above or below, the more it
        is blurred and dimmed (operator, 29.10.2026). Its neighbours stay nearly sharp;
        from three rows away the full sung_blur / sung_dim apply."""
        cfg = self.config
        blur = float(getattr(cfg, "sung_blur", 0) or 0)
        dim = min(95.0, float(getattr(cfg, "sung_dim", 0) or 0))
        if not blur and not dim:
            return ""
        # below (to come): the next line nearly sharp, full strength from three away;
        # above (sung): stronger, the line just sung already half way
        # (operator, 29.10.2026, later: "блюр спетого сильнее" - the line just sung is most of the way)
        # (later the same day: "послабее спетые, и градация должна быть видна") - even steps both ways,
        # full strength only four rows out
        f = 0.0 if d == 0 else min(1.0, (d - 0.6) / 3.4) if d > 0 else min(1.0, 0.25 * -d)
        # sung lines darken on their own scale (karaoke.sung_dark, %), stepping up with distance
        dark = min(95.0, float(getattr(cfg, "sung_dark", 0) or 0)) if d < 0 else 0
        a = int(round(255 * max(dim, dark) * f / 100))
        # or exact values per sung line, nearest first (karaoke.sung_blur_steps / sung_dark_steps;
        # operator's table of 29.10.2026: blur 1.40/1.55/1.70/1.85, dark 30/45/70/85 %)
        bsteps, dsteps = getattr(cfg, "sung_blur_steps", None), getattr(cfg, "sung_dark_steps", None)
        if d < 0 and bsteps:
            blur, f = float(bsteps[min(-d, len(bsteps)) - 1]), 1.0
        if d < 0 and dsteps:
            a = int(round(255 * min(95.0, float(dsteps[min(-d, len(dsteps)) - 1])) / 100))
        # libass blurs only the border when there is one, so a blurred line drops it
        bord = 0 if blur and f else (getattr(cfg, "sung_outline", None) or 0)
        look = (f"\\bord{bord:g}\\blur{blur * f:.2f}"
                f"\\1a&H{a:02X}&\\2a&H{a:02X}&\\3a&H{a:02X}&\\4a&H{a:02X}&")
        if getattr(cfg, "fire_text", False):
            if d == 0:
                look += self.FIRE_HOT        # the sung part of the active line is white-hot
            elif d < 0:
                look += self.FIRE_ASH        # burnt out: ash
        return look

    # karaoke.fire_text: colours are &HBBGGRR
    FIRE_HOT = "\\1c&H9CE6FF&"       # sung part of the active line, yellow-white
    FIRE_ASH = "\\1c&H5A6878&"       # sung lines, warm ash grey (charcoal vanished into the dark)
    FIRE_EDGE = ["&H0050FF&", "&H0028E0&", "&H0078FF&", "&H0018C8&"]   # orange to deep red

    def _fire_glow(self, text, place, size_tags, t0, t1, style, rng_seed):
        """The active line burns: a layer under it whose outline shows only for what has been
        sung (\\ko), blurred into a glow and flickering between orange and red."""
        import random
        ko = re.sub(r"\\kf(\d+)", r"\\ko\1", text)
        rnd = random.Random(rng_seed)
        steps, ms, total = [], 0, int((t1 - t0) * 1000)
        while ms < total and len(steps) < 400:
            nxt = ms + rnd.randint(90, 180)
            steps.append("\\t(%d,%d,\\3c%s\\bord%d)" % (ms, nxt, rnd.choice(self.FIRE_EDGE), rnd.randint(5, 9)))
            ms = nxt
        ev = Event()
        ev.type = "Dialogue"
        ev.Layer = 0
        ev.Style = style
        ev.Start = t0
        ev.End = t1
        ev.Text = (place + "{\\fad(150,300)}" + "{" + size_tags + "}"
                   + "{\\1a&HFF&\\2a&HFF&\\3a&H30&\\bord7\\blur7\\3c&H0050FF&" + "".join(steps) + "}" + ko)
        return ev

    def _distance_look(self, d, pd, glide_ms) -> str:
        """The look changes while the line moves, not after it: it starts from where the
        line was and turns over the same glide."""
        now = self._look(d)
        if not now:
            return ""
        was = self._look(pd) if pd is not None else now
        return "{" + was + "}" + ("" if was == now else "{\\t(0,%d,%s)}" % (glide_ms, now))

    def _flow_events(self, mode, style, previous_instrumental_end, styles_by_singer, next_screen_start):
        """Scrolling and line-by-line. Here a screen is a whole run of lines between two
        instrumental breaks, and every line gets its own spans of (from, to, row): it
        enters, may move up, and leaves when its row is wanted or the run is over."""
        cfg, lines = self.config, self.lines
        n = len(lines)
        if not n:
            return [], []
        lh = cfg.line_height
        starts = [l.segment.start_time for l in lines]
        ends = [l.segment.end_time for l in lines]
        run_start = previous_instrumental_end if previous_instrumental_end is not None else 0.0
        run_end = max(ends) + cfg.post_roll_time
        if next_screen_start is not None:
            run_end = max(max(ends), min(run_end, next_screen_start - cfg.fade_out_ms / 1000))

        # spans[i]: [t0, t1, row, from_row]; row -1 = gone above, from_row None = no move
        spans = [[] for _ in range(n)]
        if mode == "line":
            slots = min(2, n)
            pos = self.position_strategy.calculate_line_positions(slots)
            appear = [run_start] * n
            for i in range(n):
                if i + slots < n:
                    # off once sung and held a moment, but the line taking its row must be
                    # readable a second before it is sung
                    leave = min(ends[i] + cfg.post_roll_time, max(ends[i], starts[i + slots] - 1.0))
                    leave = max(appear[i], min(leave, starts[i + slots]))
                    appear[i + slots] = leave
                else:
                    leave = run_end
                spans[i].append([appear[i], leave, i % slots, None, None, None])
        else:
            # as many rows as fit between the top padding and its mirror below; a page
            # style asking for nine would push the top row off the frame
            pad = cfg.top_padding if cfg.top_padding is not None else lh
            fit = max(1, (cfg.video_height - 2 * pad) // lh)
            rows = max(1, min(cfg.max_visible_lines, n, fit))
            # sung lines kept in view above the active one (karaoke.scroll_above, default 2:
            # the operator wants the active line third from the top, 29.10.2026)
            want = getattr(cfg, "scroll_above", None)
            above = min(2 if want is None else int(want), rows - 1)
            if getattr(cfg, "scroll_fill", False):
                # the active line in the middle, as many rows above as below (operator, 29.10.2026)
                above = 2 if want is None else int(want)
                rows = 2 * above + 1
            pos = self.position_strategy.calculate_line_positions(rows)
            # the moment each line becomes the active one: off the previous line, and in its
            # place before the dots start. The window moves at the same moment when it can.
            act = [run_start]
            for i in range(1, n):
                t = min(max(ends[i - 1], starts[i] - self.SETTLE), starts[i])
                act.append(max(t, act[-1] + self.GLIDE))
            # the active line always sits in the singing zone (row `above`): at the start the
            # rows over it stay empty and the text waits below, at the end the rows under it
            # empty out (operator, 29.10.2026: "весь текст изначально под зоной пения")
            top_of = lambda a: a - above
            for a in range(n):
                t0, t1 = act[a], act[a + 1] if a + 1 < n else run_end
                top, ptop = top_of(a), (top_of(a - 1) if a else None)
                for i in range(n):
                    row, was = i - top, (None if ptop is None else i - ptop)
                    seen = was is not None and 0 <= was < rows
                    # signed distance to the active line (negative = sung), now and before
                    d, pd = i - a, (i - a + 1 if seen else None)
                    if 0 <= row < rows:
                        frm = None if was is None else (was if seen else rows)
                        spans[i].append([t0, t1, row, frm, d, pd])
                    elif seen:
                        spans[i].append([t0, t0 + self.GLIDE, -1, was, d, pd])

        # the active line can be drawn larger (karaoke.active_scale, operator 29.10.2026); it grows
        # down from its top, so every row under the singing zone moves down by the growth
        grow = float(getattr(cfg, "active_scale", 1) or 1) if mode == "scroll" else 1.0
        zone = above if mode == "scroll" else -1
        extra = int(round(getattr(style, "Fontsize", lh) * (grow - 1))) if grow > 1 else 0

        def y_of(row):
            y = pos[0] - lh if row < 0 else pos[-1] + lh * (row - len(pos) + 1) if row >= len(pos) else pos[row]
            return y + (extra if row > zone >= 0 else 0)

        if mode == "scroll" and getattr(cfg, "scroll_fill", False):
            # karaoke.scroll_fill: the pitch is worked out so the top and bottom of the frame fall in
            # the middle of a gap, never through a line; karaoke.active_gap (share of the font size)
            # draws the neighbours closer to the active line
            fs = float(getattr(style, "Fontsize", lh))
            pull = round(fs * float(getattr(cfg, "active_gap", 0.15) or 0))
            half = cfg.video_height / 2
            p = (half + fs / 2 - fs * grow / 2 + pull) / (above + 0.5)
            gap, yz = p - fs, half - fs * grow / 2

            def y_of(row):
                if row == zone:
                    y = yz
                elif row < zone:
                    y = yz - (zone - row) * p + pull
                else:
                    y = yz + fs * grow + gap - pull + (row - zone - 1) * p
                return int(round(y))

        # a long line grows only as far as the column allows
        line_grow = [1.0] * n
        if grow > 1:
            limit = cfg.text_max_width or cfg.video_width
            for i, w in enumerate(self._widths(style)):
                line_grow[i] = max(1.0, min(grow, limit / w)) if w else grow
        sx0, sy0 = float(getattr(style, "ScaleX", 100) or 100), float(getattr(style, "ScaleY", 100) or 100)

        def size(i, d):
            g = line_grow[i] if d == 0 else 1.0
            return f"\\fscx{sx0 * g:.1f}\\fscy{sy0 * g:.1f}"

        column_centre = cfg.text_center_x or (cfg.video_width // 2)
        left_aligned = getattr(cfg, "text_align", "center") == "left"
        x = column_centre - (cfg.text_max_width or cfg.video_width) // 2 if left_aligned else column_centre
        glide_ms = int(self.GLIDE * 1000)

        events, active = [], []
        for i, line in enumerate(lines):
            sp = [s for s in spans[i] if min(s[1], run_end + self.GLIDE) > s[0]]
            if not sp:
                continue
            line_style = style
            if styles_by_singer:
                key = line.segment.singer if line.segment.singer is not None else 1
                line_style = styles_by_singer.get(key, style)
            appear = sp[0][0]
            base = line._create_ass_text(timedelta(seconds=appear), styles_by_singer=styles_by_singer)
            for j, (t0, t1, row, frm, d, pd) in enumerate(sp):
                y1 = y_of(row)
                y0 = y_of(frm) if frm is not None else y1
                place = f"{{\\move({x},{y0},{x},{y1},0,{glide_ms})}}" if y0 != y1 else f"{{\\pos({x},{y1})}}"
                first, last = j == 0, j == len(sp) - 1
                fin = (glide_ms if frm is not None and frm >= len(pos) else cfg.fade_in_ms) if first else 0
                fout = glide_ms if row < 0 else (cfg.fade_out_ms if last else 0)
                ev = Event()
                ev.type = "Dialogue"
                ev.Layer = 1 if getattr(cfg, "fire_text", False) else 0
                ev.Style = line_style
                ev.Start = t0
                ev.End = t1
                ev.Text = (f"{{\\an{7 if left_aligned else 8}}}{place}{{\\fad({fin},{fout})}}"
                           + (self._distance_look(d, pd, glide_ms) if d is not None
                              else sung_tags(cfg, ends[i], t0, t1))
                           + ("" if grow <= 1 or d is None else
                              "{" + size(i, pd if pd is not None else d) + "}"
                              + ("" if (pd is None or (pd == 0) == (d == 0)) else
                                 "{\\t(0,%d,%s)}" % (glide_ms, size(i, d))))
                           + shift_karaoke(base, int(round((t0 - appear) * 100))))
                events.append(ev)
                if getattr(cfg, "fire_text", False) and d == 0:
                    events.append(self._fire_glow(
                        shift_karaoke(base, int(round((t0 - appear) * 100))),
                        f"{{\\an{7 if left_aligned else 8}}}{place}",
                        size(i, 0) if grow > 1 else "", t0, t1, line_style, i))
                # the waiting dots belong to the place the line is sung in
                if t0 <= starts[i] < t1 and row >= 0:
                    line.previous_end_time = ends[i - 1] if i else None
                    state = LineState(text=line.segment.text, y_position=y1,
                                      timing=LineTimingInfo(fade_in_time=t0, end_time=t1,
                                                            fade_out_time=t1, clear_time=t1))
                    lead = line._create_lead_in_event(state, line_style, cfg.video_width, cfg)
                    if lead:
                        events.extend(lead)
            active.append((sp[-1][1], y_of(max(0, sp[-1][2])), line.segment.text))
        self.logger.debug(f"  {mode} run of {n} lines, {run_start:.2f}s - {run_end:.2f}s")
        return events, active[-1:]

    @property
    def start_ts(self) -> timedelta:
        """Get screen start timestamp."""
        return timedelta(seconds=min(line.segment.start_time for line in self.lines))

    @property
    def end_ts(self) -> timedelta:
        """Get screen end timestamp."""
        latest_ts = max(line.segment.end_time for line in self.lines)
        return timedelta(seconds=latest_ts + self.config.post_roll_time)

    def __str__(self):
        return "\n".join([f"{self.start_ts} - {self.end_ts}:", *[f"\t{line}" for line in self.lines]])
