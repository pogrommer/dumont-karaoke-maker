"""Transpose the word timings of one block of lines onto another block of the same shape.

For a repeat the aligner cannot hear: the first, operator-checked block gives the
rhythm; it is shifted and scaled so it fills the window where the repeat sits.
    copy_block.py "<base>" <src_first> <src_last> <dst_first> <t0> <t1>
"""
import json, os, shutil, sys

base = sys.argv[1]
s0, s1, d0 = (int(v) for v in sys.argv[2:5])
t0, t1 = (float(v) for v in sys.argv[5:7])
path = os.path.expanduser(f"~/karaoke-gen/output/{base}/lyrics/{base} (Lyrics Corrections).json")
data = json.load(open(path, encoding="utf-8"))
segs = data["corrected_segments"]

src = segs[s0:s1 + 1]
a, b = src[0]["start_time"], src[-1]["end_time"]
k = (t1 - t0) / (b - a)
print(f"source {a:.2f}-{b:.2f} -> {t0:.2f}-{t1:.2f}, scale {k:.3f}")
for i, s in enumerate(src):
    d = segs[d0 + i]
    if len(d["words"]) == len(s["words"]):
        for dw, sw in zip(d["words"], s["words"]):
            dw["start_time"] = round(t0 + (sw["start_time"] - a) * k, 3)
            dw["end_time"] = round(t0 + (sw["end_time"] - a) * k, 3)
    else:
        # Different wording of the same line: spread the words over the line's span.
        la = t0 + (s["start_time"] - a) * k
        lb = t0 + (s["end_time"] - a) * k
        n = len(d["words"])
        for j, dw in enumerate(d["words"]):
            dw["start_time"] = round(la + (lb - la) * j / n, 3)
            dw["end_time"] = round(la + (lb - la) * (j + 1) / n, 3)
    d["start_time"] = d["words"][0]["start_time"]
    d["end_time"] = d["words"][-1]["end_time"]
    print(f"{d0 + i:>2} {d['start_time']:7.2f}-{d['end_time']:7.2f}  {d['text']}")

shutil.copy2(path, path + ".bak-before-copy-block")
data["corrected_segments"] = segs
data["resized_segments"] = json.loads(json.dumps(segs))
json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
print("written", path)
