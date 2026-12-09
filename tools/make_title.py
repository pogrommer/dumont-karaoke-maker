"""Compose a title card matching the layout used across the set.

Geometry was measured off an existing card rather than guessed: sleeve 585x588 at
(191, 262); artist left-aligned at x=898 with a 50px cap height starting y=360; two
title lines at x=900 with ~69px caps at y=508 and y=644. Both title lines share one
size so a long second line cannot silently end up in a smaller face than the first.

Colours and the face are arguments, so a card can follow its own sleeve instead of
inheriting the previous release's palette - and so the card and the lyrics it introduces
are always set in the same face.
"""
import argparse
import os

from PIL import Image, ImageDraw, ImageFont

FONT = ('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts/Merriweather-96pt-Bold.ttf').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen"))

W, H = 1920, 1080
ART_BOX = (191, 262, 585, 588)
ARTIST = {"x": 898, "top": 360, "cap": 50}
TITLE_LINES = [{"x": 900, "top": 508, "cap": 69}, {"x": 900, "top": 644, "cap": 70}]
RIGHT_LIMIT = 1870


def cap_metrics(font, text):
    probe = Image.new("L", (2400, 400), 0)
    ImageDraw.Draw(probe).text((20, 40), text, font=font, fill=255)
    box = probe.getbbox()
    if not box:
        return 0, 0, 0
    x0, y0, x1, y1 = box
    return x1 - x0, y1 - y0, y0 - 40


def fit_font(text, target_cap, max_width, path=None):
    """Largest size of `path` whose capitals measure target_cap and still fit the width.

    Sizes are found by measuring rather than assumed, because the three elements of a
    card can be set in three different faces: the same nominal size gives a different
    cap height in each, so matching them by number would leave the lines visibly unequal.
    """
    path = path or FONT

    # Start from a measurement, not a guess. Cap height per point differs wildly between
    # faces - and a font stretched 1.8x vertically breaks any fixed assumption entirely -
    # so the old `target * 1.45` start could sit 85 steps away from the answer and a
    # one-per-iteration walk simply ran out of iterations, returning a size that did not
    # fit. One proportional jump lands within a step or two of the target.
    probe_size = 100
    probe_w, probe_cap, _ = cap_metrics(ImageFont.truetype(path, probe_size), text)
    if probe_cap == 0 or probe_w == 0:
        return ImageFont.truetype(path, target_cap)

    # Both constraints are solved directly instead of walked towards. Glyphs scale
    # linearly with point size, so the size that hits the cap and the size that fills the
    # column are each one division away; the answer is the smaller of the two. Stepping
    # one point at a time kept running out of iterations on faces whose cap-per-point is
    # far from the assumed ratio, and the loop then returned a size that overflowed - the
    # card came back with the surname cut off at the frame edge twice that way.
    size_for_cap = probe_size * target_cap / probe_cap
    size_for_width = probe_size * max_width / probe_w
    size = max(8, int(min(size_for_cap, size_for_width)))

    # One or two corrective steps absorb hinting and rounding at the chosen size.
    for _ in range(6):
        font = ImageFont.truetype(path, size)
        w, cap, _ = cap_metrics(font, text)
        if w > max_width or cap > target_cap + 1:
            size -= 1
            if size < 8:
                break
            continue
        nxt = ImageFont.truetype(path, size + 1)
        w2, cap2, _ = cap_metrics(nxt, text)
        if w2 <= max_width and cap2 <= target_cap + 1:
            size += 1
            continue
        break

    font = ImageFont.truetype(path, max(8, size))
    w, cap, _ = cap_metrics(font, text)
    if cap < target_cap - 1:
        print(f"    высота прописных {target_cap} недостижима для {text!r}: "
              f"по ширине колонки влезает только {cap} (кегль {font.size})")
    return font


def advance(text, font, tracking=0, word_gap=1.0):
    """Width the pen will actually travel - drawn letter by letter when tracked."""
    pen = ImageDraw.Draw(Image.new("L", (1, 1)))
    if not tracking and word_gap == 1.0:
        return pen.textlength(text, font=font)
    space = pen.textlength(" ", font=font) * word_gap
    words = text.split(" ")
    total = space * (len(words) - 1)
    for word in words:
        if tracking:
            total += sum(pen.textlength(ch, font=font) + tracking for ch in word) - tracking
        else:
            total += pen.textlength(word, font=font)
    return total


def draw_squashed(canvas, text, font, x, top, rgb, squash, tracking=0):
    """Draw a line at its full width but `squash` of its height: the letters keep their
    weight and spacing and only get shorter, which a smaller size would not do."""
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw_at(layer, text, font, x, top, rgb + (255,), tracking)
    box = layer.getbbox()
    if not box:
        return
    x0, y0, x1, y1 = box
    ink = layer.crop(box)
    ink = ink.resize((x1 - x0, max(1, round((y1 - y0) * squash))), Image.LANCZOS)
    canvas.paste(ink, (x0, y0), ink)


def draw_at(canvas, text, font, x, top, rgb, tracking=0, word_gap=1.0):
    """Draw a line, optionally with extra air between letters or between words."""
    _, _, offset = cap_metrics(font, text)
    pen = ImageDraw.Draw(canvas)
    if not tracking and word_gap == 1.0:
        pen.text((x, top - offset), text, font=font, fill=rgb)
        return

    space = pen.textlength(" ", font=font) * word_gap
    cursor = x
    for i, word in enumerate(text.split(" ")):
        if i:
            cursor += space
        if tracking:
            for ch in word:
                pen.text((cursor, top - offset), ch, font=font, fill=rgb)
                cursor += pen.textlength(ch, font=font) + tracking
        else:
            pen.text((cursor, top - offset), word, font=font, fill=rgb)
            cursor += pen.textlength(word, font=font)


def fit_to_width(text, target_width, path):
    """Size at which this line draws exactly to the given measure.

    Solved by division rather than searched: glyphs scale linearly with point size, so
    one measurement at a probe size gives the answer, and a step or two absorbs rounding.
    """
    probe_size = 100
    probe_w, _, _ = cap_metrics(ImageFont.truetype(path, probe_size), text)
    if probe_w == 0:
        return ImageFont.truetype(path, 100)
    size = max(8, int(probe_size * target_width / probe_w))
    for _ in range(8):
        w, _, _ = cap_metrics(ImageFont.truetype(path, size), text)
        if w > target_width:
            size -= 1
            continue
        w2, _, _ = cap_metrics(ImageFont.truetype(path, size + 1), text)
        if w2 <= target_width:
            size += 1
            continue
        break
    return ImageFont.truetype(path, max(8, size))


def rgb(s):
    return tuple(int(v) for v in s.split(","))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cover")
    ap.add_argument("out")
    ap.add_argument("--artist", nargs="+", required=True,
                    help="one or two lines; a long name can be broken over two")
    ap.add_argument("--artist-gap", type=int, default=22,
                    help="space between the two artist lines")
    # The name is normally the smaller element, but a card can be built the other way
    # round - with the performer dominant and the song underneath.
    ap.add_argument("--artist-cap", type=int, default=ARTIST["cap"])
    ap.add_argument("--artist-top", type=int, default=ARTIST["top"])
    ap.add_argument("--title", nargs="+", required=True)
    ap.add_argument("--accent", default="196,84,126")
    ap.add_argument("--text", default="238,228,234")
    # The margins are arguments because the card has to agree with the karaoke part it
    # introduces; pulling the right limit in shrinks the title face to match.
    ap.add_argument("--art-x", type=int, default=ART_BOX[0])
    ap.add_argument("--art-y", type=int, default=ART_BOX[1])
    ap.add_argument("--art-w", type=int, default=ART_BOX[2])
    ap.add_argument("--art-h", type=int, default=ART_BOX[3])
    ap.add_argument("--text-x", type=int,
                    help="left edge of the text column; pairs with --art-x to balance "
                         "the whole composition in the frame")
    ap.add_argument("--right-limit", type=int, default=RIGHT_LIMIT)
    ap.add_argument("--tracking", type=float, default=0.0,
                    help="extra pixels between letters of the title lines")
    ap.add_argument("--word-gap", type=float, default=1.0,
                    help="multiply the space between words of the title")
    ap.add_argument("--title-top", type=int, default=TITLE_LINES[0]["top"],
                    help="top of the first title line; moves the block as a whole")
    ap.add_argument("--title-gap", type=int,
                    default=TITLE_LINES[1]["top"] - TITLE_LINES[0]["top"],
                    help="distance between the tops of the two title lines")
    ap.add_argument("--note", help="small caption, e.g. KARAOKE")
    ap.add_argument("--note-where", choices=("above", "below", "artist"), default="below",
                    help="above the artist, under the title, or under the artist "
                         "centred on it - all between hairlines")
    ap.add_argument("--note-cap", type=int, default=24)
    ap.add_argument("--note-gap", type=int, default=34,
                    help="space between the name and the caption under it")
    ap.add_argument("--note-tracking", type=float, default=7.0)
    ap.add_argument("--note-squash", type=float, default=1.0,
                    help="vertical scale of the caption, width and weight unchanged")
    ap.add_argument("--note-dim", type=float, default=0.75,
                    help="caption colour as a fraction of the accent; 1 = the accent itself")
    ap.add_argument("--note-align", choices=("left", "centre"), default="centre",
                    help="for --note-where artist: left-aligned on the artist line, "
                         "or centred under it")
    ap.add_argument("--title-width",
                    help="draw the title to this width in px, or 'artist' to make it "
                         "exactly as wide as the name above it")
    ap.add_argument("--tag", help="small caption under the title, e.g. VINYL VERSION")
    ap.add_argument("--tag-cap", type=int, default=20)
    ap.add_argument("--tag-gap", type=int, default=30,
                    help="space between the last title line and the tag")
    ap.add_argument("--tag-tracking", type=float, default=6.0)
    ap.add_argument("--note-rules", dest="note_rules", action="store_true", default=True)
    ap.add_argument("--no-note-rules", dest="note_rules", action="store_false",
                    help="drop the hairlines either side of the caption")
    ap.add_argument("--font", help="ttf for the whole card")
    # Each element can take its own face: a card may want a poster gothic for the name,
    # a book serif for the song and something quieter still for the caption.
    ap.add_argument("--font-artist")
    ap.add_argument("--font-title")
    ap.add_argument("--font-note")
    # Poster setting: every line drawn to the same measure and stacked on one leading,
    # so the block reads as a single justified column instead of four sizes of type.
    ap.add_argument("--equal-width", action="store_true")
    ap.add_argument("--note-spaced", action="store_true",
                    help="space the caption out until it spans the measure, keeping its "
                         "own cap height")
    ap.add_argument("--artist-spaced", action="store_true",
                    help="in --equal-width mode, set the name at --artist-cap and reach "
                         "the measure with letter-spacing rather than by scaling it up")
    ap.add_argument("--measure", type=int,
                    help="width every line is drawn to; defaults to the whole column")
    ap.add_argument("--line-gap", type=int, default=26,
                    help="leading between all lines in --equal-width mode")
    ap.add_argument("--line-gaps",
                    help="per-gap leading, comma separated, e.g. 26,52,26; "
                         "overrides --line-gap where given")
    ap.add_argument("--centre-block", action="store_true",
                    help="centre the whole text block vertically in the frame")
    ap.add_argument("--block-top", type=int, default=300)
    args = ap.parse_args()

    # One constant drives every line of the block, so moving the column is a single
    # assignment - done before anything measures against it.
    if args.text_x is not None:
        ARTIST["x"] = args.text_x
        for spec in TITLE_LINES:
            spec["x"] = args.text_x

    global FONT
    if args.font:
        FONT = args.font
    artist_face = args.font_artist or FONT
    title_face = args.font_title or FONT
    note_face = args.font_note or FONT

    accent, light = rgb(args.accent), rgb(args.text)
    assert 1 <= len(args.title) <= 2, "expected one or two title lines"
    right_limit = args.right_limit
    if len(args.title) == 2:
        title_lines = [dict(TITLE_LINES[0], top=args.title_top),
                       dict(TITLE_LINES[1], top=args.title_top + args.title_gap)]
    else:
        # A single line sits where the pair's centre of gravity would be, so a one-word
        # title does not float above an empty half of the card.
        title_lines = [dict(TITLE_LINES[0], top=args.title_top + args.title_gap // 2)]

    canvas = Image.new("RGB", (W, H), (0, 0, 0))
    cover = Image.open(args.cover).convert("RGB")
    # Fit inside the box rather than filling it: not every release is a square sleeve,
    # and a theatre poster forced into a square comes out visibly squashed.
    scale = min(args.art_w / cover.size[0], args.art_h / cover.size[1])
    w, h = round(cover.size[0] * scale), round(cover.size[1] * scale)
    x, y = args.art_x, args.art_y
    canvas.paste(cover.resize((w, h), Image.LANCZOS), (x, y))
    print(f"sleeve {cover.size[0]}x{cover.size[1]} -> {w}x{h} at ({x},{y})")

    if args.equal_width:
        measure = args.measure or (right_limit - ARTIST["x"])
        block = ([(t, artist_face, accent) for t in args.artist]
                 + [(t, title_face, light) for t in args.title])

        gaps = [args.line_gap] * max(0, len(block) - 1)
        if args.line_gaps:
            given = [int(v) for v in args.line_gaps.split(",")]
            gaps = [given[i] if i < len(given) else given[-1] for i in range(len(gaps))]

        # Measure the whole block before drawing any of it: the top can only be worked
        # out once the total height is known, and the caption belongs to that total.
        laid = []
        for idx, (text, face, colour) in enumerate(block):
            spaced = args.artist_spaced and idx < len(args.artist)
            if spaced:
                # Size comes from the cap height, and the leftover width is shared out
                # between the letters, so the face keeps its own weight.
                font = fit_font(text, args.artist_cap, measure, face)
                natural = advance(text, font)
                track = (measure - natural) / max(1, len(text) - 1)
            else:
                font, track = fit_to_width(text, measure, face), 0
            width, ink, _ = cap_metrics(font, text)
            laid.append((text, font, colour, width, ink, track))
        total = sum(item[4] for item in laid) + sum(gaps)

        note_font = note_ink = None
        if args.note:
            # The caption keeps its own natural width - stretching it to the measure
            # would make it another line of the title rather than an aside.
            note_font = fit_font(args.note, args.note_cap, measure, note_face)
            _, note_ink, _ = cap_metrics(note_font, args.note)
            total += args.note_gap + round(note_ink * args.note_squash)
            note_track = args.note_tracking
            if args.note_spaced:
                slack = measure - advance(args.note, note_font)
                note_track = slack / max(1, len(args.note) - 1)

        top = (H - total) // 2 if args.centre_block else args.block_top
        if args.note and args.note_where == "above":
            draw_at(canvas, args.note, note_font, ARTIST["x"], top,
                    tuple(int(c * args.note_dim) for c in accent), note_track)
            print(f"  подпись сверху {args.note!r}: кегль {note_font.size} "
                  f"[{os.path.basename(note_face)}], верх {top}")
            top += note_ink + args.note_gap

        for i, (text, font, colour, width, ink, track) in enumerate(laid):
            draw_at(canvas, text, font, ARTIST["x"], top, colour, track)
            if track:
                width = round(advance(text, font, track))
            print(f"  {text!r}: ширина {width}, высота {ink}, кегль {font.size} "
                  f"[{os.path.basename(font.path if hasattr(font, 'path') else '')}], "
                  f"верх {top}")
            # Leading measured between the ink boxes, so the gap looks the same whatever
            # cap height each line ended up with.
            top += ink
            # --note-where artist: the caption hangs off the name, inside the block, at
            # --note-gap below it; the line gap then runs from the caption to the title.
            if args.note and args.note_where == "artist" and i == len(args.artist) - 1:
                top += args.note_gap
                colour = tuple(int(c * args.note_dim) for c in accent)
                if args.note_squash != 1.0:
                    draw_squashed(canvas, args.note, note_font, ARTIST["x"], top, colour,
                                  args.note_squash, note_track)
                else:
                    draw_at(canvas, args.note, note_font, ARTIST["x"], top, colour, note_track)
                print(f"  подпись под именем {args.note!r}: кегль {note_font.size} "
                      f"[{os.path.basename(note_face)}], верх {top}, высота "
                      f"{round(note_ink * args.note_squash)}")
                top += round(note_ink * args.note_squash)
            top += gaps[i] if i < len(gaps) else 0

        if args.note and args.note_where == "below":
            top += args.note_gap
            draw_at(canvas, args.note, note_font, ARTIST["x"], top,
                    tuple(int(c * args.note_dim) for c in accent), note_track)
            print(f"  подпись снизу {args.note!r}: кегль {note_font.size} "
                  f"[{os.path.basename(note_face)}], верх {top}")

        print(f"  блок: высота {total}, интервалы {gaps}")
        canvas.save(args.out)
        print("written:", args.out)
        return

    # A long name can be broken over two lines; both are then set at the size of the
    # wider one, so the halves of one name never appear in two different sizes.
    artist_sizes = [fit_font(t, args.artist_cap, right_limit - ARTIST["x"], artist_face).size
                    for t in args.artist]
    artist_font = ImageFont.truetype(artist_face, min(artist_sizes))
    artist_tops = [args.artist_top + i * (args.artist_cap + args.artist_gap)
                   for i in range(len(args.artist))]
    for text, top in zip(args.artist, artist_tops):
        draw_at(canvas, text, artist_font, ARTIST["x"], top, accent)
    print(f"artist size {artist_font.size} (per-line fits {artist_sizes}) "
          f"[{os.path.basename(artist_face)}], tops {artist_tops}")

    if args.title_width:
        if args.title_width == "artist":
            # The ink of the name, not the column it sits in.
            target, _, _ = cap_metrics(artist_font, args.artist[-1])
        else:
            target = int(args.title_width)
        sizes = [fit_to_width(t, target, title_face).size for t in args.title]
        print(f"title set to a measure of {target} px")
    else:
        sizes = [fit_font(t, s["cap"], right_limit - s["x"], title_face).size
                 for t, s in zip(args.title, title_lines)]
    title_font = ImageFont.truetype(title_face, min(sizes))
    print(f"title size {title_font.size} (per-line fits {sizes}), "
          f"line tops {[s['top'] for s in title_lines]}")
    for text, spec in zip(args.title, title_lines):
        draw_at(canvas, text, title_font, spec["x"], spec["top"], light,
                args.tracking, args.word_gap)

    if args.note:
        note_font = fit_font(args.note, args.note_cap, right_limit - ARTIST["x"],
                             note_face)
        # Dimmed accent: a caption that matches the title's weight stops being a caption.
        faint = tuple(int(c * args.note_dim) for c in accent)
        width = advance(args.note, note_font, args.note_tracking)

        if args.note_where == "above":
            top, note_x = args.artist_top - args.note_cap - 26, ARTIST["x"]
        elif args.note_where == "artist":
            # Under the name, clear of it: measured from where the ink of the last line
            # actually ends, not from the requested cap - a stretched face overshoots the
            # cap it was asked for, and the caption ended up sitting inside the letters.
            _, artist_ink, _ = cap_metrics(artist_font, args.artist[-1])
            top = artist_tops[-1] + max(args.artist_cap, artist_ink) + args.note_gap
            if args.note_align == "left":
                note_x = ARTIST["x"]
            else:
                # Centred on the artist line, not on the column: the caption belongs to
                # the name above it, and a left-aligned caption under a shorter name
                # reads as a third title line.
                centre = ARTIST["x"] + advance(args.artist[-1], artist_font) / 2
                note_x = centre - width / 2
        else:
            last = title_lines[-1]
            top, note_x = last["top"] + last["cap"] + 46, last["x"]

        draw_at(canvas, args.note, note_font, note_x, top, faint, args.note_tracking)
        if args.note_where != "above" and args.note_rules:
            # Hairlines either side, set on the caption's own centre line.
            pen = ImageDraw.Draw(canvas)
            rule_y = top + args.note_cap // 2
            pen.line([(note_x - 90, rule_y), (note_x - 24, rule_y)], fill=faint, width=2)
            pen.line([(note_x + width + 24, rule_y), (note_x + width + 90, rule_y)],
                     fill=faint, width=2)
        print(f"caption {args.note!r} {args.note_where}, cap {note_font.size}, "
              f"x {note_x:.0f}..{note_x + width:.0f}")

    if args.tag:
        tag_font = fit_font(args.tag, args.tag_cap, right_limit - ARTIST["x"], note_face)
        # Dimmer than the caption under the name: this one qualifies the release, it is
        # not the release.
        faint = tuple(int(c * 0.62) for c in light)
        last = title_lines[-1]
        _, title_ink, _ = cap_metrics(title_font, args.title[-1])
        top = last["top"] + max(last["cap"], title_ink) + args.tag_gap
        draw_at(canvas, args.tag, tag_font, last["x"], top, faint, args.tag_tracking)
        width = advance(args.tag, tag_font, args.tag_tracking)
        print(f"tag {args.tag!r}: cap {tag_font.size}, "
              f"x {last['x']:.0f}..{last['x'] + width:.0f}, top {top}")

    canvas.save(args.out)
    print("written:", args.out)


if __name__ == "__main__":
    main()
