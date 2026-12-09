# Qwen3-ASR in Dumont Karaoke Maker

Added 2026-12-08. Recognition pane: select Qwen3-ASR 1.7B or Whisper, device and track language.
Qwen defaults for English; other languages default to Whisper unless a successful engine choice was saved.
Qwen is an alternative, not a proven universal winner for singing. Russian rap can be worse than Whisper.

## Runtime

Run `tools/setup_qwen_asr.sh` from WSL to install/download. Requires the main `.venv` with working CUDA PyTorch, Python 3.12, uv and ffmpeg.
`.venv-qwen-asr` holds Qwen's dependencies (`qwen-asr==0.0.6`, Transformers 4.57.6); a `.pth` file appends the main environment as a dependency fallback.
PyTorch/CUDA are reused read-only from `.venv`; installing Qwen does not change it.
`tools/qwen-runtime-excludes.txt` prevents another torch/torchaudio/torchvision/triton installation.
The audio worker disables Transformers' optional torchvision detection: the existing vision extension is incompatible with torch and is unnecessary for ASR.
Weights: `models/qwen3-asr-1.7b`. The environment and weights are git-ignored.

## Processing and storage

`tools/transcribe_qwen.py` decodes the vocal stem to mono 16 kHz, divides it at quiet boundaries into 20–28 second chunks, and runs batch size 1 with SDPA and BF16 on CUDA (FP32 on CPU).
Qwen3-ForcedAligner-0.6B is loaded alongside ASR from `models/qwen3-forced-aligner-0.6b`. `return_time_stamps=True` adds word timestamps without changing ASR decoding or chunk boundaries. `setup_qwen_asr.sh` downloads both models.

Only near-digital-silence chunks (all samples below -100 dBFS) are skipped. Do not treat quiet instrumental leakage as recognized lyrics without listening.
`lyrics/qwen/<timestamp>-<job-id>.json` contains the complete result and chunk offsets, duration and peak GPU memory.
Each chunk now also includes `words` with absolute `start_time` / `end_time` seconds (the chunk start is added exactly once).
`tools/qwen_timings.py` converts these into `<track> (Qwen Timings).json`, preserving ASR punctuation and grouping lines at sentence ends, long gaps, or eight words. Invalid/mismatched results are rejected; zero-duration words are kept for manual editing and counted in metadata/logs. No confidence score is invented.
For a track without a sheet AND corrections, Qwen timings and a matching sheet become active automatically. Otherwise they stay separate until the user presses Apply Qwen text and timings in Recognition. Applying keeps timestamped backups of BOTH previous files and resets review status (`verified_at=0`, `timings_from=qwen`). The ordinary timing editor consumes the resulting corrections; no additional MMS alignment is needed.
The aligner supports en, ru, zh, yue, de, es, fr, it, pt, ko, ja. Other explicit ASR languages retain text-only drafts. Automatic language selection uses the Qwen timestamp pipeline; select an explicit language for dependable support selection.
The current text is `<track> (Qwen draft).txt`; previous drafts are copied into `lyrics/qwen/` before replacement.
The draft is linked in both Recognition and Lyrics. Failure/empty output retains the previous draft.
Timing drafts are archived alongside previous text drafts. Empty or failed recognition never replaces active manual timings.
The main `whisper` queue step routes according to `engine=qwen|whisper`; old clients without `engine` retain Whisper.
Successful choices are saved in `web_state.json` as `asr_engine`. Both engines share the existing job queue and cancellation/logging.
Explicit Ukrainian/Belarusian/Serbian/Bulgarian are blocked for Qwen in the UI; the CLI validates all supported languages before inference.

## Validation

- Python/JavaScript syntax; UI engine toggling and unsupported-language blocking.
- Stage checks: command parameters, archival, empty output, simulated failure, preservation of lyrics/manual timings/Whisper drafts.
- Real CUDA execution on RTX 5060 Ti 16 GB: English Evidence (319.87 s audio, 20.61 s worker time) and a 35 s Russian Piroman vocal excerpt (13.40 s worker time); peak allocation 4481 MiB.
- All 30 pre-existing top-level lyric files for Evidence kept identical SHA-256 hashes after the UI job.
- Quality checks are small examples, not a representative benchmark. See the accompanying chat for comparison conclusions.

Backups before editing: `backups/qwen-asr-20261208-013222/`.

## Small quality comparison

Against existing approved corrected word lists, after lowercasing, removing punctuation and folding Russian ё to е:

| Example | Qwen WER | Whisper large-v3 WER |
| --- | ---: | ---: |
| Evidence, full 319.87 s vocal stem, 239 reference tokens | 30.1% | 69.0% |
| Piroman 17, 14–49 s vocal excerpt, 71 reference tokens | 67.6% | 57.7% |

These are two examples, not a language benchmark. Both engines used the same audio and explicit language. Whisper used the application's standard CLI defaults. Instrumental intervals remain in the full-song test, so invented words there count as errors. Russian excerpt boundary/reference timing may add boundary errors. Qwen's quieter-boundary chunking differs from Whisper's decoding, so this compares the integrated systems rather than isolated model weights.
Repeated setup was verified: cached weights reused, no extra PyTorch installed. The original environment remained torch 2.11.0+cu128 / Transformers 5.11.0.

## Timestamp validation (2026-12-08)

- Real UI/API queue run on Prom Queen, full 186.21 s vocal stem: 181 word spans, 45 editor lines; 21.69 s worker time, peak allocated VRAM 5857 MiB. Recognized text byte-for-byte identical to its earlier ASR-only JSON. This establishes unchanged text on this track, not timing accuracy on all songs.
- 35 zero-duration word spans are preserved for review. Do not treat these as finished karaoke timings.
- Converter checks: absolute offsets, punctuation/contractions, Unicode casefold offsets, invalid/nonfinite/reversed/out-of-order times, empty and mismatched text. Application checks: old sheet and corrections backups, review reset, invalid import retains active timings.
- Python and JS syntax checked. Timing player generation succeeded (181 words). No video rendered.
- Backups before this change: `backups/qwen-timings-20261208/`.

Second real queue run: 18.82 s; existing active sheet/corrections SHA-256 hashes unchanged; text still identical to the ASR-only result. The log reports all 35 collapsed word spans. UI verified word controls and Save to project. Three regression tests pass.
