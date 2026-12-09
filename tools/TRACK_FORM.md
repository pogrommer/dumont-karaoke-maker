# Shared track materials form

2026-12-08: `viewNew(container, existing=null)` in webapp/static/app.js is the single create/edit implementation. PANES.start delegates to it. New mode creates a folder; existing mode keeps the folder identity and saves changed audio/lyrics/cover plus display metadata. No-op save does not rewrite the sheet or corrections. Existing audio and cover are shown as current assets, not pending replacements.

The compact identity row has artist, title, language and one search button. Lyrics use one parallel search table for USDB, LRCLIB, LyricDown. Each provider updates independently, including errors and empty results. Text-only and timing picks are explicit. Fetching/selecting a text does not persist it until Save. The timing pane uses the same search renderer. Separate obsolete USDB/LRCLIB renderers and the duplicate Start form were removed.

LyricDown adapter: tools/lyricdown.py. Search resolves artist catalogs, because the site's combined artist/title query returned no results for a known catalog entry. Detail retrieval prefers LRC, falls back to plain text, accepts only restricted LyricDown paths, and never fetches unrelated URLs. The ordinary LRC alignment pipeline handles selected line times. USDB has a text-only endpoint using the existing UltraStar parser.

Apple picker is one compact merged list: local file and Store candidate are one row. Downloaded files offer Use; others offer Buy/download at Apple, with one Refresh button for detecting the downloaded file. Country settings are collapsed; duplicate query inputs are hidden in the shared form. It does not purchase or directly download through the catalog API.

Compact layout: horizontal workspace tabs on Start, no duplicate language control, no job sidebar on this materials page, bounded scrolling result tables, folded cover and text cleanup controls. Other workflow panes retain their job sidebar.

Validation: browser tested existing Lost In Sleep (search yielded USDB 0, LRCLIB 1, LyricDown 1), LyricDown selection loaded 39 lines into the unsaved editor, both Create and Save modes render correctly, no-op save on Prom Queen retained all lyric/timing SHA-256 hashes. Three LyricDown regression tests and six existing Apple/Qwen tests pass; Python/JS syntax passes. Before-change files: backups/unified-track-20261208/. No media rendering or alignment was launched by these checks.


## Import layout update (2026-12-08)

Start is now labelled Import (Импорт). The original vertical workflow menu is restored on the left. Text editing and its compact auto-fix toolbar now live only in Import, alongside the lyric search. The timing pane contains model alignment and manual timing correction; its duplicate sheet renderer was removed. Old /sheet links resolve to Import. Qwen/Whisper draft links and saved LRC preview are available in Import; existing line-preview shift/scale controls are preserved and passed when applying selected LRC timings. UI verified Import layout and absence of text controls in Timing; JS syntax passes. Before-change files: backups/import-text-20261208/.
