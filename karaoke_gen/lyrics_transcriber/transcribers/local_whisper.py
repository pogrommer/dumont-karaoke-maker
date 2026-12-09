"""Local Whisper transcription service using whisper-timestamped for word-level timestamps."""

from dataclasses import dataclass
import os
import logging
from typing import Optional, Dict, Any, Union
from pathlib import Path

from karaoke_gen.lyrics_transcriber.types import TranscriptionData, LyricsSegment, Word
from karaoke_gen.lyrics_transcriber.transcribers.base_transcriber import BaseTranscriber, TranscriptionError
from karaoke_gen.lyrics_transcriber.utils.word_utils import WordUtils


@dataclass
class LocalWhisperConfig:
    """Configuration for local Whisper transcription service."""

    model_size: str = "medium"  # tiny, base, small, medium, large, large-v2, large-v3
    device: Optional[str] = None  # None for auto-detect, or "cpu", "cuda", "mps"
    cache_dir: Optional[str] = None  # Directory for model downloads (~/.cache/whisper by default)
    language: Optional[str] = None  # Language code for transcription, None for auto-detect
    compute_type: str = "auto"  # float16, float32, int8, auto


class LocalWhisperTranscriber(BaseTranscriber):
    """
    Transcription service using local Whisper inference via whisper-timestamped.

    This transcriber runs Whisper models locally on your machine, supporting
    CPU, CUDA GPU, and Apple Silicon MPS acceleration. It uses the
    whisper-timestamped library to get accurate word-level timestamps.

    Requirements:
        pip install karaoke-gen[local-whisper]

    Configuration:
        Set environment variables to customize behavior:
        - WHISPER_MODEL_SIZE: Model size (tiny, base, small, medium, large)
        - WHISPER_DEVICE: Device to use (cpu, cuda, mps, or auto)
        - WHISPER_CACHE_DIR: Directory for model downloads
        - WHISPER_LANGUAGE: Language code (en, es, fr, etc.) or auto-detect
    """

    def __init__(
        self,
        cache_dir: Union[str, Path],
        config: Optional[LocalWhisperConfig] = None,
        logger: Optional[logging.Logger] = None,
    ):
        """
        Initialize local Whisper transcriber.

        Args:
            cache_dir: Directory for caching transcription results
            config: Configuration options for the transcriber
            logger: Logger instance to use
        """
        super().__init__(cache_dir=cache_dir, logger=logger)

        # Initialize configuration from env vars or defaults
        self.config = config or LocalWhisperConfig(
            model_size=os.getenv("WHISPER_MODEL_SIZE", "medium"),
            device=os.getenv("WHISPER_DEVICE"),  # None for auto-detect
            cache_dir=os.getenv("WHISPER_CACHE_DIR"),
            language=os.getenv("WHISPER_LANGUAGE"),  # None for auto-detect
        )

        # Lazy-loaded model instance (loaded on first use)
        self._model = None
        self._whisper_module = None

        self.logger.debug(
            f"LocalWhisperTranscriber initialized with model_size={self.config.model_size}, "
            f"device={self.config.device or 'auto'}, language={self.config.language or 'auto-detect'}"
        )

    def get_name(self) -> str:
        """Return the name of this transcription service."""
        return "LocalWhisper"

    def _check_dependencies(self) -> None:
        """Check that required dependencies are installed."""
        try:
            import whisper_timestamped  # noqa: F401
        except ImportError:
            raise TranscriptionError(
                "whisper-timestamped is not installed. "
                "Install it with: pip install karaoke-gen[local-whisper] "
                "or: pip install whisper-timestamped"
            )

    def _get_device(self) -> str:
        """Determine the best device to use for inference."""
        if self.config.device:
            return self.config.device

        # Auto-detect best available device
        try:
            import torch

            if torch.cuda.is_available():
                self.logger.info("Using CUDA GPU for Whisper inference")
                return "cuda"
            elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
                self.logger.info("Using Apple Silicon MPS for Whisper inference")
                return "cpu"  # whisper-timestamped works better with CPU on MPS
            else:
                self.logger.info("Using CPU for Whisper inference (no GPU detected)")
                return "cpu"
        except ImportError:
            self.logger.warning("PyTorch not available, defaulting to CPU")
            return "cpu"

    def _load_model(self):
        """Load the Whisper model (lazy loading on first use)."""
        if self._model is not None:
            return self._model

        self._check_dependencies()
        import whisper_timestamped as whisper

        self._whisper_module = whisper

        device = self._get_device()
        self.logger.info(f"Loading Whisper model '{self.config.model_size}' on device '{device}'...")

        try:
            # Load model with optional custom cache directory
            download_root = self.config.cache_dir
            self._model = whisper.load_model(
                self.config.model_size,
                device=device,
                download_root=download_root,
            )
            self.logger.info(f"Whisper model '{self.config.model_size}' loaded successfully")
            return self._model
        except RuntimeError as e:
            if "out of memory" in str(e).lower() or "CUDA" in str(e):
                raise TranscriptionError(
                    f"GPU out of memory loading model '{self.config.model_size}'. "
                    "Try using a smaller model (set WHISPER_MODEL_SIZE=small or tiny) "
                    "or force CPU mode (set WHISPER_DEVICE=cpu)"
                ) from e
            raise TranscriptionError(f"Failed to load Whisper model: {e}") from e
        except Exception as e:
            raise TranscriptionError(f"Failed to load Whisper model: {e}") from e

    def _perform_transcription(self, audio_filepath: str) -> Dict[str, Any]:
        """
        Perform local Whisper transcription with word-level timestamps.

        If WHISPER_CHUNKED=1, the audio is split into overlapping windows and
        each window is transcribed independently, then merged. This avoids the
        long-form decoder occasionally treating a quiet/soft vocal entry after
        an instrumental gap as continued silence and skipping it entirely.

        Args:
            audio_filepath: Path to the audio file to transcribe

        Returns:
            Raw transcription result dictionary
        """
        import os as _os

        if _os.getenv("WHISPER_CHUNKED") == "1":
            return self._perform_chunked_transcription(audio_filepath)

        second = _os.getenv("WHISPER_SECOND_STEM")
        if second and _os.path.isfile(second) and second != audio_filepath:
            return self._transcribe_two_stems(audio_filepath, second)

        self.logger.info(f"Starting local Whisper transcription for {audio_filepath}")

        # Load model if not already loaded
        model = self._load_model()

        try:
            transcribe_kwargs = self._build_transcribe_kwargs()
            self.logger.debug(f"Transcribing with options: {transcribe_kwargs}")
            result = self._whisper_module.transcribe_timestamped(
                model,
                audio_filepath,
                **transcribe_kwargs,
            )

            self.logger.info("Local Whisper transcription completed successfully")
            return result

        except RuntimeError as e:
            if "out of memory" in str(e).lower():
                raise TranscriptionError(
                    f"GPU out of memory during transcription. "
                    "Try using a smaller model (WHISPER_MODEL_SIZE=small) "
                    "or force CPU mode (WHISPER_DEVICE=cpu)"
                ) from e
            raise TranscriptionError(f"Transcription failed: {e}") from e
        except Exception as e:
            raise TranscriptionError(f"Transcription failed: {e}") from e

    def _build_transcribe_kwargs(self) -> Dict[str, Any]:
        # Keep Whisper's default anti-hallucination/anti-repetition guards
        # (logprob_threshold=-1.0, compression_ratio_threshold=2.4). Loosening
        # them previously let repetition loops and prompt-leakage through.
        # Only no_speech_threshold is nudged down, to reduce (not eliminate)
        # missed quiet vocal entries after instrumental gaps.
        transcribe_kwargs = {
            "verbose": False,
            "condition_on_previous_text": False,
            "no_speech_threshold": 0.4,
            # whisper-timestamped defaults temperature to a bare 0.0, unlike upstream
            # Whisper which uses a fallback ladder. With a scalar there is no hotter
            # retry when a decode trips compression_ratio_threshold (i.e. when it has
            # looped), so repetition loops are emitted verbatim at high confidence.
            "temperature": (0.0, 0.2, 0.4, 0.6, 0.8, 1.0),
            # Beam search over greedy: worth the extra time on sung vocals in a
            # low-resource language like Macedonian.
            "beam_size": 5,
            "best_of": 5,
        }
        if self.config.language:
            transcribe_kwargs["language"] = self.config.language
        # NOTE: initial_prompt intentionally NOT used anymore - it was leaking
        # into the transcript verbatim on low-signal chunks instead of just
        # biasing the script/alphabet as intended.
        return transcribe_kwargs


    def _transcribe_two_stems(self, primary_path: str, secondary_path: str) -> Dict[str, Any]:
        """Transcribe lead and backing stems separately, then merge by time.

        Neither stem covers the whole song on its own: the lead carries most of it but
        goes quiet where the harmonies take over, and those stretches live entirely in
        the backing stem. Each stem holds a single voice, which is the case Whisper
        handles - the mixed vocal, with both at once, is the case it fails on.
        """
        model = self._load_model()
        kwargs = self._build_transcribe_kwargs()

        def run(path, label):
            self.logger.info(f"Transcribing {label} stem: {path}")
            result = self._whisper_module.transcribe_timestamped(model, path, **kwargs)
            segs = [s for s in result.get("segments", []) if s.get("words")]
            self.logger.info(f"  {label}: {len(segs)} segments")
            return segs

        primary = run(primary_path, "lead")
        secondary = run(secondary_path, "backing")

        # The lead wins any overlap; the backing only fills what the lead left empty,
        # so doubled lines never appear twice.
        merged = list(primary)
        added = 0
        for seg in secondary:
            s, e = seg["start"], seg["end"]
            span = max(e - s, 1e-6)
            covered = sum(
                max(0.0, min(e, p["end"]) - max(s, p["start"])) for p in primary
            )
            if covered / span < 0.35:
                merged.append(seg)
                added += 1

        merged.sort(key=lambda s: s["start"])
        merged = self._collapse_repetition_loops(merged)
        self.logger.info(
            f"Merged stems: {len(primary)} from lead + {added} of {len(secondary)} "
            f"from backing = {len(merged)} segments"
        )
        return {
            "text": " ".join(s.get("text", "").strip() for s in merged),
            "segments": merged,
            "language": self.config.language or "unknown",
        }

    def _collapse_repetition_loops(self, segments):
        """Drop segments that are a hallucinated repetition loop: the exact
        same word (case-insensitive) repeated 3+ times in a row with no other
        content, keeping only the first occurrence.
        """
        cleaned = []
        dropped = 0
        for seg in segments:
            words = seg.get("words", [])
            texts = [w["text"].strip().lower() for w in words]
            if len(texts) >= 3 and len(set(texts)) == 1:
                # entire segment is one word repeated - keep just first instance
                seg = dict(seg)
                seg["words"] = words[:1]
                seg["text"] = words[0]["text"]
                seg["end"] = words[0]["end"]
                dropped += len(words) - 1
            cleaned.append(seg)
        if dropped:
            self.logger.warning(f"Collapsed {dropped} repeated words from hallucination loops")
        return cleaned

    def _perform_chunked_transcription(self, audio_filepath: str) -> Dict[str, Any]:
        import os as _os
        import subprocess as _subprocess
        import tempfile as _tempfile

        model = self._load_model()
        transcribe_kwargs = self._build_transcribe_kwargs()

        CHUNK_DURATION = 30.0
        OVERLAP = 6.0
        STRIDE = CHUNK_DURATION - OVERLAP

        probe = _subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries", "format=duration", "-of", "csv=p=0", audio_filepath],
            capture_output=True, text=True,
        )
        total_duration = float(probe.stdout.strip())
        self.logger.info(f"Chunked transcription: total duration {total_duration:.1f}s, chunk={CHUNK_DURATION}s overlap={OVERLAP}s")

        chunk_starts = []
        t = 0.0
        while t < total_duration:
            chunk_starts.append(t)
            t += STRIDE

        merged_segments = []
        tmp_dir = _tempfile.mkdtemp(prefix="whisper_chunks_")

        for i, chunk_start in enumerate(chunk_starts):
            is_first = i == 0
            is_last = i == len(chunk_starts) - 1
            clip_path = _os.path.join(tmp_dir, f"chunk_{i}.wav")
            _subprocess.run(
                ["ffmpeg", "-y", "-ss", str(chunk_start), "-i", audio_filepath, "-t", str(CHUNK_DURATION),
                 "-ar", "16000", "-ac", "1", clip_path],
                capture_output=True,
            )
            if not _os.path.exists(clip_path):
                continue

            self.logger.info(f"Chunk {i+1}/{len(chunk_starts)}: transcribing [{chunk_start:.1f}s - {chunk_start+CHUNK_DURATION:.1f}s]")
            try:
                chunk_result = self._whisper_module.transcribe_timestamped(model, clip_path, **transcribe_kwargs)
            except Exception as e:
                self.logger.warning(f"Chunk {i} transcription failed: {e}")
                continue

            valid_start_local = 0.0 if is_first else OVERLAP / 2
            valid_end_local = CHUNK_DURATION if is_last else CHUNK_DURATION - OVERLAP / 2

            for seg in chunk_result.get("segments", []):
                kept_words = []
                for w in seg.get("words", []):
                    w_start = w.get("start", 0.0)
                    if valid_start_local <= w_start < valid_end_local:
                        kept_words.append({
                            "text": w.get("text", ""),
                            "start": w_start + chunk_start,
                            "end": w.get("end", w_start) + chunk_start,
                            "confidence": w.get("confidence"),
                        })
                if kept_words:
                    merged_segments.append({
                        "text": " ".join(w["text"] for w in kept_words),
                        "start": kept_words[0]["start"],
                        "end": kept_words[-1]["end"],
                        "words": kept_words,
                    })

            if _os.path.exists(clip_path):
                _os.remove(clip_path)

        try:
            _os.rmdir(tmp_dir)
        except OSError:
            pass

        merged_segments.sort(key=lambda s: s["start"])
        merged_segments = self._collapse_repetition_loops(merged_segments)
        full_text = " ".join(s["text"] for s in merged_segments)

        self.logger.info(f"Chunked transcription complete: {len(merged_segments)} segments merged")

        return {
            "text": full_text,
            "segments": merged_segments,
            "language": self.config.language or "unknown",
        }

    def _convert_result_format(self, raw_data: Dict[str, Any]) -> TranscriptionData:
        """
        Convert whisper-timestamped output to standard TranscriptionData format.

        The whisper-timestamped library returns results in this format:
        {
            "text": "Full transcription text",
            "segments": [
                {
                    "id": 0,
                    "text": "Segment text",
                    "start": 0.0,
                    "end": 2.5,
                    "words": [
                        {"text": "word", "start": 0.0, "end": 0.5, "confidence": 0.95},
                        ...
                    ]
                },
                ...
            ],
            "language": "en"
        }

        Args:
            raw_data: Raw output from whisper_timestamped.transcribe_timestamped()

        Returns:
            TranscriptionData with segments, words, and metadata
        """
        segments = []
        all_words = []

        for seg in raw_data.get("segments", []):
            segment_words = []

            for word_data in seg.get("words", []):
                word = Word(
                    id=WordUtils.generate_id(),
                    text=word_data.get("text", "").strip(),
                    start_time=word_data.get("start", 0.0),
                    end_time=word_data.get("end", 0.0),
                    confidence=word_data.get("confidence"),
                )
                segment_words.append(word)
                all_words.append(word)

            # Create segment with its words
            segment = LyricsSegment(
                id=WordUtils.generate_id(),
                text=seg.get("text", "").strip(),
                words=segment_words,
                start_time=seg.get("start", 0.0),
                end_time=seg.get("end", 0.0),
            )
            segments.append(segment)

        return TranscriptionData(
            segments=segments,
            words=all_words,
            text=raw_data.get("text", "").strip(),
            source=self.get_name(),
            metadata={
                "model_size": self.config.model_size,
                "detected_language": raw_data.get("language", "unknown"),
                "device": self._get_device(),
            },
        )
