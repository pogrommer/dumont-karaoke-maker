"""Let one over-long line stand whole by drawing it smaller than the rest.

Breaking a line and shrinking the whole song are both worse than they need to be when a
single line is the problem. ASS can carry a size override per event, so that line is
drawn at whatever size makes it fit and everything else keeps the chosen one.

Applied to the generated subtitles rather than to the generator: it is a rendering
decision about one line, and the timings and the text it came from are not touched.
"""
import argparse
import os
import re
import shutil

from PIL import Image, ImageDraw, ImageFont

FONT = (('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts/Merriweather-96pt-Bold.ttf').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen")))


def width(text, size):
    font = ImageFont.truetype(FONT, size)
    probe = Image.new("L", (8000, 400), 0)
    ImageDraw.Draw(probe).text((20, 60), text, font=font, fill=255)
    box = probe.getbbox()
    return (box[2] - box[0]) if box else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--size", type=int, required=True, help="the song's own size")
    ap.add_argument("--limit", type=int, required=True, help="usable column width")
    args = ap.parse_args()

    path = os.path.expanduser(
        f"~/karaoke-gen/output/{args.base}/lyrics/{args.base} (Karaoke).ass")
    lines = open(path, encoding="utf-8-sig").read().splitlines(keepends=True)

    out, shrunk = [], []
    for raw in lines:
        if not raw.startswith("Dialogue:"):
            out.append(raw)
            continue
        body = raw[len("Dialogue:"):].split(",", 5)
        text = re.sub(r"\{[^}]*\}", "", body[5]).strip()
        if not text or text.isdigit() or text.startswith("m ") or "\\fs" in body[5]:
            out.append(raw)
            continue
        if width(text, args.size) <= args.limit:
            out.append(raw)
            continue

        size = args.size
        while size > 20 and width(text, size) > args.limit:
            size -= 1
        shrunk.append((text, size, width(text, size)))
        # The override goes in front of everything else on the event, so it applies to
        # the whole line including its karaoke timing tags.
        body[5] = "{\\fs%d}%s" % (size, body[5])
        out.append("Dialogue:" + ",".join(body))

    if not shrunk:
        print("строк шире колонки нет, ничего не менял")
        return

    shutil.copy2(path, path + ".bak-before-shrink")
    open(path, "w", encoding="utf-8-sig").write("".join(out))
    print(f"уменьшено строк: {len(shrunk)} (кегль песни {args.size})")
    for text, size, w in shrunk:
        print(f"  до {size}: {w}px из {args.limit} — {len(text.split())} слов")


if __name__ == "__main__":
    main()
