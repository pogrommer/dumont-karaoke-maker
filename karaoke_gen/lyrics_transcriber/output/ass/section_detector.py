from typing import List, Optional, Tuple
import logging
import os
import subprocess

from karaoke_gen.lyrics_transcriber.types import LyricsSegment
from karaoke_gen.lyrics_transcriber.output.ass import LyricsScreen, SectionScreen


def _vocal_activity(vocals_path: str, frame: float = 0.05):
    """Where the vocal stem is actually making sound.

    Returns (frame_seconds, boolean array). The threshold is keyed off the stem's own
    quiet level rather than an absolute one, because source separation leaves a noise
    floor that varies from track to track.
    """
    import numpy as np

    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", vocals_path, "-ar", "16000", "-ac", "1", "-f", "s16le", "-"],
        capture_output=True,
    ).stdout
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    n = int(16000 * frame)
    if n <= 0 or len(x) < n:
        return frame, np.zeros(0, dtype=bool)
    frames = x[: len(x) // n * n].reshape(-1, n)
    rms = np.sqrt((frames ** 2).mean(axis=1))
    floor = np.percentile(rms, 40)
    peak = np.percentile(rms, 99)
    return frame, rms > (floor + 0.06 * (peak - floor))


class SectionDetector:
    """Detects and creates section screens between lyrics."""

    def __init__(self, gap_threshold: float = 10.0, logger: Optional[logging.Logger] = None, config=None):
        self.gap_threshold = gap_threshold
        self.logger = logger or logging.getLogger(__name__)
        # Without this the section screens fell back to a default ScreenConfig and
        # ignored the styles - fade timings in particular.
        self.config = config
        self.intro_padding = 0.0  # No padding for intro
        self.outro_padding = 5.0  # End 5s before song ends
        self.instrumental_start_padding = 1.0  # Start 1s after previous segment
        self.instrumental_end_padding = 5.0  # End 5s before next segment

    @staticmethod
    def _forced_spans():
        """Spans the operator has declared instrumental, as "a-b,c-d" seconds."""
        raw = os.environ.get("KARAOKE_FORCE_INSTRUMENTAL", "").strip()
        spans = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                a, b = (float(v) for v in part.split("-"))
                spans.append((a, b))
            except ValueError:
                continue
        return spans

    def _keep_as_instrumental(self, start: float, end: float) -> bool:
        """True only if the vocal stem really is quiet across this window.

        A gap between transcribed lines is not evidence of an instrumental break - it
        is just as likely to be a stretch the recogniser failed on, and putting a
        countdown over singing is worse than showing nothing.

        The stem cannot always be trusted either: a loud guitar bleeding into it reads
        as vocal activity, so a span named in KARAOKE_FORCE_INSTRUMENTAL is taken at the
        operator's word and skips the check entirely.
        """
        for a, b in self._forced_spans():
            if start >= a - 0.5 and end <= b + 0.5:
                self.logger.info(
                    f"Taking {start:.1f}-{end:.1f}s as instrumental: declared by "
                    f"KARAOKE_FORCE_INSTRUMENTAL"
                )
                return True
        if self._activity is None or len(self._activity[1]) == 0:
            return True  # no stem to check against; behave as before
        frame, active = self._activity
        i0, i1 = int(start / frame), min(int(end / frame), len(active))
        if i1 <= i0:
            return True
        share = float(active[i0:i1].mean())
        if share > 0.15:
            self.logger.info(
                f"Not marking {start:.1f}-{end:.1f}s as instrumental: vocal stem is "
                f"active {share * 100:.0f}% of it (transcription gap, not a break)"
            )
            return False
        return True

    def process_segments(
        self,
        segments: List[LyricsSegment],
        video_size: Tuple[int, int],
        line_height: int,
        song_duration: float,
        vocals_path: Optional[str] = None,
    ) -> List[LyricsScreen]:
        """Process segments and insert section screens where appropriate.

        Args:
            segments: List of lyric segments
            video_size: Tuple of (width, height) for video resolution
            line_height: Height of each line in pixels
            song_duration: Total duration of the song in seconds
        """
        if not segments:
            return []

        # Measure the vocal stem once, so each candidate section can be checked against
        # what is actually audible rather than against holes in the transcription.
        self._activity = None
        if vocals_path:
            try:
                self._activity = _vocal_activity(vocals_path)
                self.logger.info(f"Vocal activity measured from {vocals_path} for section detection")
            except Exception as e:
                self.logger.warning(f"Could not measure vocal activity ({e}); falling back to gap-based sections")

        screens: List[LyricsScreen] = []

        # Check for intro
        if segments[0].start_time >= self.gap_threshold and self._keep_as_instrumental(0.0, segments[0].start_time):
            self.logger.debug(f"Detected intro section: 0.0 - {segments[0].start_time:.2f}s")
            screens.append(
                SectionScreen(
                    section_type="INTRO",
                    start_time=0.0,
                    end_time=segments[0].start_time - self.intro_padding,
                    video_size=video_size,
                    line_height=line_height,
                    logger=self.logger,
                    config=self.config,
                )
            )

        # Check for instrumental sections between segments
        for i in range(len(segments) - 1):
            gap = segments[i + 1].start_time - segments[i].end_time
            if gap >= self.gap_threshold:
                instrumental_start = segments[i].end_time + self.instrumental_start_padding
                instrumental_end = segments[i + 1].start_time - self.instrumental_end_padding

                # Only create section if there's meaningful duration after padding, and
                # only if the stem confirms nobody is singing through it.
                if instrumental_end > instrumental_start and self._keep_as_instrumental(instrumental_start, instrumental_end):
                    self.logger.debug(f"Detected instrumental section: {instrumental_start:.2f} - {instrumental_end:.2f}s")
                    screens.append(
                        SectionScreen(
                            section_type="INSTRUMENTAL",
                            start_time=instrumental_start,
                            end_time=instrumental_end,
                            video_size=video_size,
                            line_height=line_height,
                            logger=self.logger,
                            config=self.config,
                        )
                    )

        # Check for outro
        if segments:  # Only add outro if there are segments
            last_segment = segments[-1]
            outro_duration = song_duration - last_segment.end_time
            outro_start = last_segment.end_time + self.instrumental_start_padding
            outro_end = song_duration - self.outro_padding  # End 5s before song ends
            if outro_duration >= self.gap_threshold and self._keep_as_instrumental(outro_start, outro_end):
                self.logger.debug(f"Detected outro section: {outro_start:.2f}s - {outro_end:.2f}s")
                screens.append(
                    SectionScreen(
                        section_type="OUTRO",
                        start_time=outro_start,
                        end_time=outro_end,
                        video_size=video_size,
                        line_height=line_height,
                        logger=self.logger,
                        config=self.config,
                    )
                )

        return screens
