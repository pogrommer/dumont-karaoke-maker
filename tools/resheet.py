"""Re-cut the timed lines to a new sheet: lines may be split, words re-spelled.

A new sheet line must consist of whole tokens of one old line (one old line -> one or
more new lines). Token timings are kept; token spellings follow the new sheet. Compared
letter-by-letter after dropping punctuation, spaces and case, so "притчи́," -> "притчи́"
and "в" -> "В" are the same token.
"""
import json, os, re, shutil, sys, uuid

base, sheet = sys.argv[1], sys.argv[2]
path = os.path.expanduser(f"~/karaoke-gen/output/{base}/lyrics/{base} (Lyrics Corrections).json")
data = json.load(open(path, encoding="utf-8"))
segs = data["corrected_segments"]
lines = [l.strip() for l in open(sheet, encoding="utf-8") if l.strip()]


def norm(s):
    return re.sub(r"[^\w]", "", s.lower().replace("́", ""))


out = []
li = 0
for si, seg in enumerate(segs):
    toks = seg["words"]
    ti = 0
    pieces = []
    while ti < len(toks):
        if li >= len(lines):
            raise SystemExit(f"sheet ran out at old line {si}: {seg['text']}")
        line = lines[li]
        target = norm(line)
        acc, j = "", ti
        while j < len(toks) and len(acc) < len(target):
            acc += norm(toks[j]["text"]); j += 1
        if acc != target:
            raise SystemExit(f"mismatch at old line {si} '{seg['text']}' vs new '{line}'"
                             f" ({acc!r} != {target!r})")
        chunk = toks[ti:j]
        # spell the tokens as the new line does: split the line into as many pieces
        new_words = line.split()
        if len(new_words) != len(chunk):
            # a token with a space inside ("в век"): re-group by matching letters
            regroup, k = [], 0
            for t in chunk:
                want = norm(t["text"]); got, parts = "", []
                while got != want:
                    parts.append(new_words[k]); got += norm(new_words[k]); k += 1
                regroup.append(" ".join(parts))
            new_words = regroup
        for t, w in zip(chunk, new_words):
            t["text"] = w
        pieces.append({"id": uuid.uuid4().hex if pieces else seg["id"], "text": line,
                       "words": chunk, "start_time": chunk[0]["start_time"],
                       "end_time": chunk[-1]["end_time"], "singer": seg.get("singer")})
        ti = j; li += 1
    if len(pieces) > 1:
        print(f"{si:>2} разрезана на {len(pieces)}: " + " | ".join(p["text"] for p in pieces))
    out.extend(pieces)
if li != len(lines):
    raise SystemExit(f"sheet has {len(lines) - li} lines left over")

shutil.copy2(path, path + ".bak-before-resheet")
data["corrected_segments"] = out
data["resized_segments"] = json.loads(json.dumps(out))
json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
print(f"{len(segs)} -> {len(out)} строк; written {path}")
