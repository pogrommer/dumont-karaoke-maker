"""Put chosen lines onto stretches of the vocal stem where its energy says a phrase is.

Used where the aligner has nothing to hold on to (whisper, scream around the words):
the words of a line are spread across the window in proportion to their length. A draft
for the timing tool, not a timing.
"""
import json, os, shutil, sys

base = sys.argv[1]
path = os.path.expanduser(f"~/karaoke-gen/output/{base}/lyrics/{base} (Lyrics Corrections).json")
data = json.load(open(path, encoding="utf-8"))
segs = data["corrected_segments"]

windows = {}
for arg in sys.argv[2:]:
    idx, span = arg.split("=")
    a, b = (float(v) for v in span.split("-"))
    windows[int(idx)] = (a, b)

for idx, (a, b) in windows.items():
    seg = segs[idx]
    words = seg["words"]
    weights = [max(1, len(w["text"].strip("(),!:.–"))) for w in words]
    total = sum(weights)
    gap = 0.08 * (len(words) - 1)
    usable = (b - a) - gap
    t = a
    for w, wt in zip(words, weights):
        d = usable * wt / total
        w["start_time"] = round(t, 3)
        w["end_time"] = round(t + d, 3)
        t += d + 0.08
    seg["start_time"] = words[0]["start_time"]
    seg["end_time"] = words[-1]["end_time"]
    print(f"{idx:>2} {a:7.2f}-{b:7.2f}  {seg['text']}")

shutil.copy2(path, path + ".bak-before-place")
data["corrected_segments"] = segs
data["resized_segments"] = json.loads(json.dumps(segs))
json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
print("written", path)
