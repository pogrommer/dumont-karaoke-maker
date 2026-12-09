"""Build the page plan from the lines that will actually be displayed.

The sheet is the author's view; the renderer's view differs, because a line longer
than max_line_length gets split in two before it reaches the screen. A plan counted
off the sheet therefore drifts against the segments it is indexed by. This counts the
plan after the split, while keeping each stanza's lines together on their own page.
"""
import json
import logging
import os
import sys

from karaoke_gen.lyrics_transcriber.types import CorrectionResult
from karaoke_gen.lyrics_transcriber.output.generator import OutputGenerator
from karaoke_gen.lyrics_transcriber.core.config import OutputConfig

base = sys.argv[1]
styles = os.path.expanduser(sys.argv[2])
sheet = os.path.expanduser(sys.argv[3])

track = os.path.expanduser(f"~/karaoke-gen/output/{base}")
corrections = os.path.join(track, "lyrics", f"{base} (Lyrics Corrections).json")

# stanza sizes from the sheet
stanzas, cur = [], 0
for raw in open(sheet, encoding="utf-8"):
    if raw.strip():
        cur += 1
    elif cur:
        stanzas.append(cur)
        cur = 0
if cur:
    stanzas.append(cur)

logging.basicConfig(level=logging.ERROR)
config = OutputConfig(
    output_styles_json=styles, output_dir="/tmp", cache_dir="/tmp",
    render_video=True, generate_cdg=False, generate_plain_text=False,
    generate_lrc=False, fetch_lyrics=False, run_transcription=False,
    run_correction=False, video_resolution="1080p",
)
gen = OutputGenerator(config=config, logger=logging.getLogger("plan"))

with open(corrections, encoding="utf-8") as fh:
    result = CorrectionResult.from_dict(json.load(fh))
original = result.corrected_segments
resized = gen.segment_resizer.resize_segments(original)
print(f"sheet lines {len(original)} -> displayed lines {len(resized)}")

# Walk both in order: each original line yields one or more displayed lines, and the
# displayed ones cover it in time.
counts, oi = [], 0
per_original = [0] * len(original)
for seg in resized:
    while oi + 1 < len(original) and seg.start_time >= original[oi + 1].start_time - 1e-6:
        oi += 1
    per_original[oi] += 1
for i, n in enumerate(per_original):
    if n == 0:
        print(f"  ! sheet line {i} produced no displayed line")

plan, at = [], 0
for size in stanzas:
    total = sum(per_original[at:at + size])
    plan.append(total)
    at += size

print(f"stanzas {len(stanzas)}: sheet {stanzas}")
print(f"           displayed {plan}")
print(f"sum {sum(plan)} (displayed lines {len(resized)})")
print()
print("KARAOKE_PAGE_GROUPS=" + ",".join(str(n) for n in plan))
