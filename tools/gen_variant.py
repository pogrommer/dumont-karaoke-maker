"""gen_ass for a look variant: same segments, but lines wider than the column are cut in two
at a word boundary (in memory only - the track's corrections json is not touched), and the
page groups grow by the lines each page gained."""
import argparse, json, logging, os, sys, copy
from fontTools.ttLib import TTFont
from PIL import ImageFont
from karaoke_gen.lyrics_transcriber.output.subtitles import SubtitlesGenerator
from karaoke_gen.lyrics_transcriber.types import LyricsSegment

ap = argparse.ArgumentParser()
ap.add_argument("base"); ap.add_argument("style"); ap.add_argument("out_dir")
ap.add_argument("--groups", required=True)
ap.add_argument("--width", type=int, required=True)
ap.add_argument("--cut", action="append", default=[],
                help="forced break between two words, 'black/if'; the continuation starts with a capital")
a = ap.parse_args()

track = os.path.expanduser(f"~/karaoke-gen/output/{a.base}")
data = json.load(open(f"{track}/lyrics/{a.base} (Lyrics Corrections).json", encoding="utf-8"))
styles = json.load(open(a.style, encoding="utf-8"))
k = styles["karaoke"]
tt = TTFont(k["font_path"]); os2 = tt["OS/2"]
em = k["font_size"] * tt["head"].unitsPerEm / (os2.usWinAscent + os2.usWinDescent)
font = ImageFont.truetype(k["font_path"], int(round(em)))
upper = k.get("text_case_transform") == "uppercase"
gap = " " * int(k.get("word_gap", 1) or 1)
def width(words):
    t = gap.join(w["text"] for w in words)
    return font.getlength(t.upper() if upper else t)

WEAK_END = {"the", "a", "an", "and", "to", "of", "my", "your", "in", "if", "when", "is", "it", "me"}
def norm(t):
    return t.strip(",.?!").lower()


CUTS = [tuple(c.lower().split("/")) for c in a.cut]


def cap(word):
    w = copy.deepcopy(word)
    w["text"] = w["text"][:1].upper() + w["text"][1:]
    if w.get("syllables"):
        s0 = w["syllables"][0]
        s0["text"] = s0["text"][:1].upper() + s0["text"][1:]
    return w


def forced(seg):
    ws = seg["words"]
    for i in range(1, len(ws)):
        if (norm(ws[i - 1]["text"]), norm(ws[i]["text"])) in CUTS:
            out = []
            for part in (ws[:i], [cap(ws[i])] + ws[i + 1:]):
                s = copy.deepcopy(seg); s["words"] = part
                s["text"] = " ".join(w["text"] for w in part)
                s["start_time"], s["end_time"] = part[0]["start_time"], part[-1]["end_time"]
                out.append(s)
            return [out[0]] + forced(out[1])
    return [seg]


def split(seg):
    parts = forced(seg)
    if len(parts) > 1:
        return [q for p in parts for q in split(p)]
    ws = seg["words"]
    if width(ws) <= a.width or len(ws) < 2:
        return [seg]
    best = None
    for i in range(1, len(ws)):
        l, r = width(ws[:i]), width(ws[i:])
        if max(l, r) > a.width:
            continue
        cost = abs(l - r)
        if ws[i - 1]["text"].strip(",").lower() in WEAK_END: cost += 400
        if ws[i - 1]["text"].endswith(","): cost -= 300
        if best is None or cost < best[0]: best = (cost, i)
    i = best[1] if best else len(ws) // 2
    out = []
    for part in (ws[:i], ws[i:]):
        s = copy.deepcopy(seg); s["words"] = part
        s["text"] = " ".join(w["text"] for w in part)
        s["start_time"], s["end_time"] = part[0]["start_time"], part[-1]["end_time"]
        out.extend(split(s))
    return out

segs, groups, at = [], [], 0
for g in (int(x) for x in a.groups.split(",")):
    n = 0
    for s in data["corrected_segments"][at:at + g]:
        parts = split(s); segs.extend(parts); n += len(parts)
        if len(parts) > 1: print("split:", " / ".join(p["text"] for p in parts))
    groups.append(n); at += g
os.environ["KARAOKE_PAGE_GROUPS"] = ",".join(map(str, groups))
print("KARAOKE_PAGE_GROUPS=" + os.environ["KARAOKE_PAGE_GROUPS"])

logging.basicConfig(level=logging.WARNING)
gen = SubtitlesGenerator(output_dir=a.out_dir, video_resolution=(1920, 1080),
    font_size=int(k["font_size"]), line_height=int(k["font_size"]) + int(k.get("line_spacing", 26)),
    styles=styles, is_duet=False, logger=logging.getLogger("v"))
os.makedirs(a.out_dir, exist_ok=True)
print(gen.generate_ass([LyricsSegment.from_dict(s) for s in segs], a.base, f"{track}/{a.base} (Original).wav"))
