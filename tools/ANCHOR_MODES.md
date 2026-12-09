# Explicit timing modes

2026-12-08. Timing → Auto timing offers two modes: use imported line times as anchors, or ignore them and align the current sheet from scratch. Importing an LRC stores the original anchor data in source/ and state without invoking alignment. Fresh alignment retains that imported data. Import selections requesting timing keep any nonempty current text; explicitly selecting text can still replace the editor contents.

The line preview with playback, shift and time scale is back in Timing. The selected shift/scale are passed to the anchored worker. There is one Run action. Text editing remains in Import. With no anchors, anchored mode is unavailable and the reason is shown.

`step_align` routes anchored mode to lrc_align.py with --sheet pointing to the current lyric sheet. `tools/line_anchors.py` maps imported anchor boundaries onto edited words using sequence matching, then the measured words are regrouped into the current sheet lines. The sheet, spelling and blank-line page layout remain byte-identical. Unrelated or unmappable text is rejected before active files are changed. Imported LRC is independently retained, never replaced by fresh alignment. Applying new word timings keeps prior corrections backups and resets verification.

USDB timing picks on a nonempty editor are converted to line anchors; the original UltraStar chart is also kept in source/. Empty-text USDB picks retain their existing chart-import workflow. Existing raw LRCLIB runs default to keeping an existing sheet, too.

Validation: four anchor tests pass (current text / boundaries, reflow, import-only storage without queue work, both routing modes / no writes on mismatches); nine existing LyricDown/Apple/Qwen tests pass. Real CUDA test on a temporary copy of Immigrant Song: 22 imported anchors, 36 current text lines, 167 words, zero fallback lines. Original user track was not modified; current text/pages and imported LRC were hash/byte checked. UI verified restored preview, anchored mode enabled with differing line counts, fresh mode hides the preview and retains anchors, no console errors. Timing quality still requires listening; this test verifies pipeline behavior.

Backups and real-check script/log: backups/anchor-modes-20261208/. No video rendering.
