"""Carry a re-worded sheet into the corrections file without touching the timings.

Line count must match. Where a line keeps its word count the words are renamed in
place; where it does not, the new words are spread over the old line's span in
proportion to their length. Reports every line that changed.
"""
import json, os, shutil, sys

base, sheet = sys.argv[1], sys.argv[2]
path = os.path.expanduser(f"~/karaoke-gen/output/{base}/lyrics/{base} (Lyrics Corrections).json")
data = json.load(open(path, encoding="utf-8"))
segs = data["corrected_segments"]
lines = [l.strip() for l in open(sheet, encoding="utf-8") if l.strip()]
assert len(lines) == len(segs), f"sheet {len(lines)} lines, timings {len(segs)}"

changed = 0
for i, (seg, line) in enumerate(zip(segs, lines)):
    if seg["text"] == line:
        continue
    new = line.split()
    old = [w["text"] for w in seg["words"]]
    if len(new) == len(old):
        for w, t in zip(seg["words"], new):
            w["text"] = t
        how = "слова переименованы"
    else:
        a, b = seg["start_time"], seg["end_time"]
        weights = [max(1, len(t.strip("(),!:.–"))) for t in new]
        total = sum(weights)
        gap = 0.06 * (len(new) - 1)
        usable = (b - a) - gap
        t0 = a
        words = []
        for t, wt in zip(new, weights):
            d = usable * wt / total
            words.append({**seg["words"][0], "text": t,
                          "start_time": round(t0, 3), "end_time": round(t0 + d, 3)})
            words[-1]["id"] = os.urandom(16).hex()
            t0 += d + 0.06
        seg["words"] = words
        how = f"{len(old)} -> {len(new)} слов, время строки разложено заново"
    seg["text"] = line
    changed += 1
    print(f"{i:>2} {seg['start_time']:7.2f}  {' '.join(old)!s}  ->  {line}   [{how}]")

shutil.copy2(path, path + ".bak-before-retext")
data["corrected_segments"] = segs
data["resized_segments"] = json.loads(json.dumps(segs))
json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
print(f"изменено строк: {changed}; written {path}")
