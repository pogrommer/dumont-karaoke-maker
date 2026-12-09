"""Re-cut an existing title card: KARAOKE across the top, the small caption gone (27.10.2026).

The old card is the source, not the style: the sleeve and the text block are lifted off it
as pixels, so the fonts, colours and the composition the operator approved stay exactly as
they were. Only these things change:

- the spaced "karaoke" caption (a text row lower than --small; --drop picks which, other small
  lines such as VINYL VERSION stay) goes, the gaps between the other rows stay as they were;
- the big rows (artist, title lines) end flush on the right, like KARAOKE: a row narrower than
  the widest is scaled up to it (Saturnalia's name was short of the title). Rows of one colour
  are one title broken over lines and scale together, the widest of them flush (Death Cult);
- the text block is scaled as ONE unit until it is as tall as the sleeve or reaches the side
  margin, and centred on the sleeve. The lines of a card are set to one width and read as a
  square - scaling one of them breaks it (rejected on GosT);
- the sleeve + block go down and KARAOKE (Archivo Black, --cap px of ink) is set above them,
  spanning exactly from the sleeve's left edge to the block's right edge, rest of the width
  as letter spacing.

A card without a sleeve (text only) keeps its text block at its size, KARAOKE spans the block.

Colour of KARAOKE: always exactly the artist line's colour, even a dim one (operator's rule,
27.10.2026; lifting Saturnalia's 150,26,52 to 4.5:1 was rejected). --colour overrides.
Side margin 200 px: 154 (8%) looked tight.
"""
import argparse
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from title_topline import draw_tracked, ink_box  # noqa: E402

W, H = 1920, 1080
FONT = (('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts/ArchivoBlack-Regular.ttf').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen")))


def contrast(c):
    lin = [(v / 255) / 12.92 if v / 255 <= 0.03928 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in c]
    return (0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2] + 0.05) / 0.05


def runs(mask):
    out, s = [], None
    for i, v in enumerate(list(mask) + [False]):
        if v and s is None:
            s = i
        if not v and s is not None:
            out.append((s, i)); s = None
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("old"); ap.add_argument("out")
    ap.add_argument("--colour", help="r,g,b of KARAOKE; default = accent colour of the card")
    ap.add_argument("--cap", type=int, default=100, help="ink height of KARAOKE, px")
    ap.add_argument("--gap-top", type=int, default=90, help="KARAOKE to the sleeve / text block")
    ap.add_argument("--art", type=int, default=0, help="sleeve side; 0 = as on the old card")
    ap.add_argument("--gap", type=int, default=0, help="sleeve to text; 0 = as on the old card")
    ap.add_argument("--small", type=int, default=45, help="text rows lower than this are captions")
    ap.add_argument("--drop", type=int, nargs="*", default=[0],
                    help="which small rows (0 = first from the top) are the karaoke caption; others stay")
    ap.add_argument("--split-artist", action="store_true",
                    help="artist on two lines, the wider word as wide as the block (Saturnalia)")
    ap.add_argument("--split-gap", type=float, default=0.12, help="line gap as a share of the line height")
    ap.add_argument("--artist-scale", type=float, default=1.0,
                    help="with --split-artist: letter size as a share of the full-width size; the width is kept by letter spacing")
    ap.add_argument("--artist-font", help="with --split-artist: set the name again in this face (needed for "
                                          "--artist-scale < 1 when letters touch)")
    ap.add_argument("--artist-height", type=float, default=1.0,
                    help="with --split-artist: squeeze the name lines vertically, width kept")
    ap.add_argument("--title-gap", type=float, default=1.0,
                    help="with --split-artist: name-to-title gap in MARILYN->MANSON steps")
    ap.add_argument("--title-fill", action="store_true",
                    help="stretch the song title vertically so the block fills the sleeve height at full width")
    ap.add_argument("--artist-match", type=int,
                    help="with --split-artist: every name line as wide as this title line (0 = first)")
    ap.add_argument("--artist-to-letter", type=int, default=0,
                    help="with --artist-match: name lines end where the Nth letter of that line's last word ends")
    ap.add_argument("--overhang", type=int, default=0,
                    help="px the text block may run past the right margin (KARAOKE stays within)")
    ap.add_argument("--artist-keep", action="store_true",
                    help="with --split-artist: the name keeps its size from the old card (not widened to the block)")
    ap.add_argument("--entity-gap", type=float, default=0,
                    help="gap between artist and title = this x the widest line gap inside either (0 = as on the card)")
    ap.add_argument("--entity-gap-px", type=float, default=0,
                    help="gap between artist and title in px of the old card, for cards with one-line names and titles "
                         "where --entity-gap has nothing to measure (Deep Six: 98, as on the caption-less cards)")
    ap.add_argument("--artist-top", action="store_true",
                    help="block shorter than the sleeve: the artist rises to the sleeve top edge, the title stays "
                         "where centring put it (Vampires, 28.10.2026)")
    ap.add_argument("--artist-fill", type=float, default=0,
                    help="with --artist-top: stretch the artist in height (width kept) until its gap to the title "
                         "is this x the title's own line gap (Lana: 2)")
    ap.add_argument("--artist-face", help="with --artist-fill: set the artist again in this font (the sleeve's "
                                          "lettering or the nearest face), same width and height as the stretched row")
    ap.add_argument("--artist-text", help="with --artist-face: the words to set")
    ap.add_argument("--artist-gold", help="with --artist-face: left,right colours of a metallic fill as r,g,b:r,g,b "
                                          "(sampled off the sleeve letters), darkening 15%% to the bottom")
    ap.add_argument("--karaoke-gold", help="KARAOKE in the same metallic fill as --artist-gold (r,g,b:r,g,b), "
                                           "font unchanged (Lana, 28.10.2026)")
    ap.add_argument("--gold-shared", action="store_true",
                    help="KARAOKE and the artist gold lit by one light: the ramp runs across the whole frame "
                         "(composition's left edge dark -> right edge light, top -> bottom 15%% darker), so the name, "
                         "starting further right, starts lighter than KARAOKE (Lana, 28.10.2026)")
    ap.add_argument("--artist-stretch", type=float, default=1.0,
                    help="stretch the artist row(s) vertically by this factor, width kept (KILL4ME: 1.2)")
    ap.add_argument("--block-up", type=float, default=0,
                    help="raise the whole text block from centred on the sleeve (0) towards the sleeve top edge (1); "
                         "Departure: 0.5")
    ap.add_argument("--artist-bold", type=int, default=0,
                    help="thicken the artist strokes: max filter of this odd size on the old card's pixels "
                         "(Kirkorov's hairline face: 3 or 5)")
    ap.add_argument("--accent-gap", type=int, default=12,
                    help="a small run this close above a big row is its accent (Č), not a caption")
    ap.add_argument("--karaoke-bold", type=int, default=0,
                    help="thicken KARAOKE: max filter of this odd size on the set word, inside the tracking fit "
                         "so the span stays exact (Dylan's Rye)")
    ap.add_argument("--karaoke-squash", type=float, default=1.0,
                    help="squash KARAOKE vertically by this factor, width and weight of the strokes across kept "
                         "(Use Your Fist: 0.7, like the old card's 0.8-squashed caption)")
    ap.add_argument("--title-line-gap", type=float, default=1.0,
                    help="line gap inside the song title as a share of the card's own")
    ap.add_argument("--title-stretch", type=float, default=1.0,
                    help="stretch the song title vertically by this factor (instead of --title-fill)")
    ap.add_argument("--pad", type=int, default=40, help="text-only cards: px kept around the rows (glow)")
    ap.add_argument("--karaoke-font", default=FONT)
    ap.add_argument("--karaoke-word", default="KARAOKE")
    ap.add_argument("--karaoke-at", choices=["top", "bottom"], default="top",
                    help="bottom: the word under the title instead of above (Batushka)")
    ap.add_argument("--glow", type=float, nargs=2, metavar=("SIGMA", "GAIN"),
                    help="halo around KARAOKE matching a glowing card")
    ap.add_argument("--glow-colour", help="r,g,b of the halo; default = KARAOKE colour")
    ap.add_argument("--artist-colour", help="r,g,b to repaint the artist line(s); KARAOKE keeps the card's original artist colour")
    ap.add_argument("--title-colour", help="r,g,b to repaint the title lines (rows after the artist's colour group)")
    ap.add_argument("--sleeve", help="x,y,w,h of the sleeve on the old card when it cannot be found (dark covers)")
    ap.add_argument("--break-last", action="store_true",
                    help="move the last word of the last title line to a new line (HALF-WAY: FORWARD)")
    ap.add_argument("--top-ratio", type=float, default=0.8, help="top edge margin as a share of the bottom one")
    ap.add_argument("--artist-words", nargs="+", default=["MARILYN", "MANSON"])
    ap.add_argument("--small-scale", type=float, default=1.0,
                    help="scale of the small lines that stay (VINYL VERSION), before the block scaling")
    ap.add_argument("--margin", type=int, default=200, help="side margin the text may not cross (10.4%; 154 = 8% felt tight)")
    ap.add_argument("--thr", type=int, default=40, help="ink threshold on the old card")
    a = ap.parse_args()

    old = Image.open(a.old).convert("RGB").resize((W, H), Image.LANCZOS)
    px = np.asarray(old).astype(int)
    lum = px.max(2)

    # sleeve: the widest run of non-black columns from the left is the picture, the next is text
    cols = runs((lum > a.thr).any(0))
    sx0 = cols[0][0]
    # the sleeve may hold dark columns of its own: merge runs until a gap wider than 60 px
    sx1 = cols[0][1]
    for c in cols[1:]:
        if c[0] - sx1 > 60:
            break
        sx1 = c[1]
    sl = lum[:, sx0:sx1] > 8
    rows = np.where(sl.any(1))[0]
    sy0, sy1 = rows.min(), rows.max() + 1
    # a picture fills its box; a text-only card (no sleeve) leaves most of it black
    if sl[sy0:sy1].mean() < 0.7:
        sx0 = sx1 = sy0 = sy1 = 0
    if a.sleeve:
        # a dark sleeve melts into the black frame and the scan above misreads it
        # (HALF-WAY: We Are Chaos); make_title.py cards keep it at 191,262 585x588
        x, y_, w_, h_ = (int(v) for v in a.sleeve.split(","))
        sx0, sy0, sx1, sy1 = x, y_, x + w_, y_ + h_
    sleeve = old.crop((sx0, sy0, sx1, sy1)) if sx1 else None

    if a.break_last:
        # last title line too long (ONE STEP FORWARD): its last word goes down to a line of its own,
        # left-aligned, one line gap lower, before anything else is measured
        rs = [r for r in runs((lum[:, sx1:] > a.thr).any(1)) if r[1] - r[0] >= a.small]
        r, prev = rs[-1], rs[-2]
        ink = (lum[r[0]:r[1], sx1:] > a.thr).any(0)
        xs = np.where(ink)[0]
        gaps_ = [g for g in runs(~ink[xs.min():xs.max()]) if g[1] - g[0] > 0.15 * (r[1] - r[0])]
        cut = sx1 + xs.min() + gaps_[-1][1]
        word_ = old.crop((cut, r[0], sx1 + xs.max() + 1, r[1]))
        ImageDraw.Draw(old).rectangle((cut, r[0], W, r[1]), fill=(0, 0, 0))
        big_h = H + r[1] - prev[0]
        canvas = Image.new("RGB", (W, big_h)); canvas.paste(old, (0, 0))
        canvas.paste(word_, (sx1 + xs.min(), r[1] + (r[0] - prev[1])))
        old = canvas
        px = np.asarray(old).astype(int); lum = px.max(2)

    text = lum[:, sx1:] > a.thr
    tcols = np.where(text.any(0))[0]
    tx0, tx1 = sx1 + tcols.min(), sx1 + tcols.max() + 1
    trs = runs((lum[:, tx0:tx1] > a.thr).any(1))
    # accents standing apart from their letters (the caron of POČESNA) are no rows of their own:
    # a short run sitting right on top of a big row belongs to it
    merged = []
    for r in trs:
        if merged and merged[-1][1] - merged[-1][0] < a.small and r[1] - r[0] >= a.small \
                and r[0] - merged[-1][1] <= a.accent_gap:
            merged[-1] = (merged[-1][0], r[1])
        else:
            merged.append(r)
    trs = merged
    small = [r for r in trs if r[1] - r[0] < a.small]
    drop = [small[i] for i in a.drop if i < len(small)]
    keep = [r for r in trs if r not in drop]
    # the caption may stick out of the block (spaced letters): width from the kept rows only
    kc = np.where(np.concatenate([lum[r[0]:r[1], tx0:tx1] > a.thr for r in keep]).any(0))[0]
    tx0, tx1 = tx0 + kc.min(), tx0 + kc.max() + 1
    big = [r for r in keep if r[1] - r[0] >= a.small]
    # KARAOKE is always the artist's colour (operator, 27.10.2026): the first big row's ink
    if a.colour:
        colour = tuple(int(v) for v in a.colour.split(","))
    else:
        r = big[0]
        ink = px[r[0]:r[1], tx0:tx1][lum[r[0]:r[1], tx0:tx1] > 0.8 * lum[r[0]:r[1], tx0:tx1].max()]
        colour = tuple(int(v) for v in np.median(ink, 0))

    def row_img(r):
        xs = np.where((lum[r[0]:r[1], tx0:tx1] > a.thr).any(0))[0]
        return old.crop((tx0 + xs.min(), r[0], tx0 + xs.max() + 1, r[1]))

    if sleeve is not None:
        # with a sleeve the big rows are flush left AND right, like KARAOKE above them: each is
        # scaled to the widest one (on GosT they already were; on Saturnalia the name was short);
        # small lines (VINYL VERSION) stay as they are. Gaps between rows as on the old card,
        # a dropped caption's place included.
        bw = max(row_img(r).width for r in big)

        # rows of one colour are one line broken in two (BE MY / DEATH CULT): they scale together,
        # the widest of them to the block width; a group of one row is simply justified
        def core(r):
            sub = px[r[0]:r[1], tx0:tx1]
            return np.median(sub[lum[r[0]:r[1], tx0:tx1] > 0.8 * lum[r[0]:r[1], tx0:tx1].max()], 0)
        group, gid = {}, 0
        for n, r in enumerate(big):
            if n and np.abs(core(r) - core(big[n - 1])).max() > 40:
                gid += 1
            group[r] = gid
        gscale = {g: bw / max(row_img(r).width for r in big if group[r] == g) for g in set(group.values())}
        parts, y = [], 0
        for i, r in enumerate(keep):
            im = row_img(r)
            if a.split_artist and r == big[0]:
                # name on two lines (MARILYN / MANSON): cut at the widest word gap, both halves at
                # one scale, the wider half flush to the block width, the other left-aligned
                ink = (np.asarray(im.convert("L")) > a.thr).any(0)
                best, run = (0, 0), 0
                for x in range(im.width // 4, 3 * im.width // 4):
                    run = 0 if ink[x] else run + 1
                    if run > best[0]:
                        best = (run, x - run + 1)
                halves = [im.crop((0, 0, best[1], im.height)), im.crop((best[1] + best[0], 0, im.width, im.height))]
                halves = [h.crop((h.getbbox()[0], 0, h.getbbox()[2], h.height)) for h in halves]
                if a.artist_match is not None:
                    # each word as wide as a title line (HALF-WAY: MARILYN = MANSON = "HALF-WAY AND"),
                    # the title keeping its full size; words scaled separately, so MANSON comes out taller
                    tr_ = [r_ for r_ in big if group[r_] > 0][a.artist_match]
                    tw = row_img(tr_).width
                    if a.artist_to_letter:
                        # up to the end of the Nth letter of the line's last word ("HALF-WAY AN|D" = 2)
                        ink_ = (np.asarray(row_img(tr_).convert("L")) > a.thr).any(0)
                        ws = [g for g in runs(~ink_) if g[1] - g[0] > 0.15 * row_img(tr_).height]
                        tw = [c for c in runs(ink_) if c[0] >= ws[-1][1]][a.artist_to_letter - 1][1]
                    tw = round(tw * gscale[group[tr_]])
                    halves = [h.resize((tw, round(h.height * tw / h.width)), Image.LANCZOS) for h in halves]
                f = 1.0 if (a.artist_keep or a.artist_match is not None) else a.artist_scale * bw / max(h.width for h in halves)
                halves = [h.resize((round(h.width * f), round(h.height * f)), Image.LANCZOS) for h in halves]
                if a.artist_font:
                    # typeset again: blackletter letters touch, so the bitmap cannot be spaced out
                    # (tried on Saturnalia - MARILY|N, MAN|S|O); the colour is the artist's own
                    words = a.artist_words
                    sz = 10
                    while ink_box(ImageFont.truetype(a.artist_font, sz + 1), max(words, key=len))[2] - \
                            ink_box(ImageFont.truetype(a.artist_font, sz + 1), max(words, key=len))[0] <= bw:
                        sz += 1
                    fa = ImageFont.truetype(a.artist_font, round(sz * a.artist_scale))
                    boxes = [ink_box(fa, w) for w in words]
                    wide = max(range(len(words)), key=lambda j: boxes[j][2] - boxes[j][0])
                    tr = (bw - (boxes[wide][2] - boxes[wide][0])) / max(1, len(words[wide]) - 1)
                    y0 = min(b[1] for b in boxes); y1 = max(b[3] for b in boxes)
                    halves = []
                    for w in words:
                        b = ink_box(fa, w, tr)
                        h = Image.new("RGB", (bw, y1 - y0))
                        draw_tracked(ImageDraw.Draw(h), (-b[0], -y0), w, fa, colour, tr)
                        halves.append(h)
                elif a.artist_scale < 1:
                    # smaller letters, same width: the freed width goes into letter spacing, letters
                    # being the runs of inked columns; the other word gets the same spacing
                    def letters(h):
                        return runs((np.asarray(h.convert("L")) > a.thr).any(0))

                    wide = max(halves, key=lambda h: h.width)
                    tr = (bw - wide.width) / max(1, len(letters(wide)) - 1)

                    def spread(h):
                        ls = letters(h)
                        out = Image.new("RGB", (round(h.width + tr * (len(ls) - 1)), h.height))
                        for j, (c0, c1) in enumerate(ls):
                            out.paste(h.crop((c0, 0, c1, h.height)), (round(c0 + tr * j), 0))
                        return out
                    halves = [spread(h) for h in halves]
                if a.artist_height != 1:
                    # letters only lower, width untouched (Saturnalia: 0.8 frees room for the title)
                    halves = [h.resize((h.width, round(h.height * a.artist_height)), Image.LANCZOS) for h in halves]
                lg = round(min(h.height for h in halves) * a.split_gap)
                im = Image.new("RGB", (bw, halves[0].height + lg + halves[1].height))
                im.paste(halves[0], (0, 0)); im.paste(halves[1], (0, halves[0].height + lg))
            elif r in big and gscale[group[r]] != 1:
                f = gscale[group[r]]
                im = im.resize((round(im.width * f), round(im.height * f)), Image.LANCZOS)
            elif r not in big and a.small_scale != 1:
                im = im.resize((round(im.width * a.small_scale), round(im.height * a.small_scale)), Image.LANCZOS)
            paint = a.title_colour if group.get(r, -1) > 0 else a.artist_colour if group.get(r, -1) == 0 else None
            if paint and r in big:
                # repaint the title lines (Death Cult: the girl's purple off the sleeve); anti-aliasing kept
                v = np.asarray(im.convert("L")).astype(float) / max(1, np.asarray(im.convert("L")).max())
                tc = np.array([int(c) for c in paint.split(",")], float)
                im = Image.fromarray((v[..., None] * tc).clip(0, 255).astype(np.uint8))
            if a.artist_bold and r in big and group[r] == 0:
                # room for the thicker strokes first (the row is cropped to its ink), then back to
                # the row size so the block width does not change
                pad_ = a.artist_bold
                big_ = Image.new("RGB", (im.width + 2 * pad_, im.height + 2 * pad_)); big_.paste(im, (pad_, pad_))
                big_ = big_.filter(ImageFilter.MaxFilter(a.artist_bold))
                im = big_.crop(big_.getbbox()).resize(im.size, Image.LANCZOS)
            parts.append((im, y))
            g = keep[i + 1][0] - r[1] if i + 1 < len(keep) else 0
            if a.title_line_gap != 1 and r in big and i + 1 < len(keep) and keep[i + 1] in big                     and group[r] == group[keep[i + 1]] and group[r] > 0:
                # tighter leading inside the song title (HALF-WAY: half); the artist-title gap is
                # still measured against the card's own leading
                g = round(g * gscale[group[r]] * a.title_line_gap)
            if a.split_artist and r == big[0] and i + 1 < len(keep):
                g = round(lg * a.title_gap)  # the title right under the name, in steps of MARILYN -> MANSON
            if a.entity_gap and r in big and i + 1 < len(keep) and keep[i + 1] in big and group[keep[i + 1]] != group[r]:
                # artist and track are two things: the gap between them is --entity-gap times the
                # widest line gap inside either of them (operator, 27.10.2026)
                inner = [round((keep[n + 1][0] - keep[n][1]) * gscale[group[keep[n]]]) for n in range(len(keep) - 1)
                         if keep[n] in big and keep[n + 1] in big and group[keep[n]] == group[keep[n + 1]]]
                if a.split_artist:
                    inner.append(lg)
                g = round(a.entity_gap * max(inner)) if inner else g
            if a.entity_gap_px and r in big and i + 1 < len(keep) and keep[i + 1] in big and group[keep[i + 1]] != group[r]:
                g = round(a.entity_gap_px * gscale[group[r]])
            y += im.height + g
        if a.artist_stretch != 1:
            for j in [n for n in range(len(parts)) if keep[n] in big and group[keep[n]] == 0]:
                im, yy = parts[j]
                extra = round(im.height * (a.artist_stretch - 1))
                parts[j] = (im.resize((im.width, im.height + extra), Image.LANCZOS), yy)
                parts = [(p, q + extra if n > j else q) for n, (p, q) in enumerate(parts)]
                y += extra
        if a.title_stretch != 1:
            # every song-title line stretched in height by a fixed factor (Saturnalia: 1.2, one line;
            # HALF-WAY: 1.2 on both lines)
            last = max(group[r_] for r_ in big)
            for j in [n for n in range(len(parts)) if keep[n] in big and group[keep[n]] == last]:
                im, yy = parts[j]
                extra = round(im.height * (a.title_stretch - 1))
                parts[j] = (im.resize((im.width, im.height + extra), Image.LANCZOS), yy)
                parts = [(p, q + extra if n > j else q) for n, (p, q) in enumerate(parts)]
                y += extra
        elif a.title_fill:
            # the block goes as wide as the margins allow; the last big row (the song title) is
            # stretched in height alone until the block is as tall as the sleeve
            art_, gap_ = a.art or (sy1 - sy0), a.gap or (tx0 - sx1)
            ah_ = round((sy1 - sy0) * art_ / (sx1 - sx0))
            extra = round(ah_ * bw / (W - 2 * a.margin - art_ - gap_)) - y
            j = max(n for n, (im, _) in enumerate(parts) if keep[n] in big)
            if extra > 0:
                im, yy = parts[j]
                parts[j] = (im.resize((im.width, im.height + extra), Image.LANCZOS), yy)
                parts = [(p, q + extra if n > j else q) for n, (p, q) in enumerate(parts)]
                y += extra
        split = None
        if a.artist_top and not a.split_artist:
            # cut halfway down the artist-title gap: at the title's top edge its anti-aliasing leaks
            # into the upper piece as a hairline
            j = next(n for n in range(len(parts)) if keep[n] in big and group[keep[n]] > 0)
            split = (parts[j - 1][1] + parts[j - 1][0].height + parts[j][1]) // 2
        block = Image.new("RGB", (bw, y))
        for im, yy in parts:
            block.paste(im, (0, yy))
    else:
        # text only: rows keep their places (centred lines stay centred)
        # (padded by --pad so a glow around the letters is not cut off)
        split = None
        P = a.pad
        by0, by1 = keep[0][0] - P, keep[-1][1] + P
        block = old.crop((tx0 - P, by0, tx1 + P, by1))
        for d in drop:
            if by0 < d[0] < by1:
                ImageDraw.Draw(block).rectangle((0, d[0] - P - by0, block.width, d[1] + P - by0), fill=(0, 0, 0))
    bh = block.height

    if sleeve is not None:
        art = a.art or (sy1 - sy0)
        gap = a.gap or (tx0 - sx1)
        sleeve = sleeve.resize((art, round(sleeve.height * art / sleeve.width)), Image.LANCZOS)
        ah = sleeve.height
    else:
        art = gap = 0
        ah = block.height
    pad = 0 if sleeve is not None else a.pad
    # as tall as the sleeve, but never past the side margins
    if a.overhang:
        # the title may run past the right margin (by up to --overhang px); KARAOKE and the sleeve
        # keep the margins, the block fills the sleeve height
        k = min(ah / block.height, (W - 2 * a.margin + a.overhang - art - gap) / block.width)
    else:
        k = min(ah / block.height, (W - 2 * a.margin - art - gap) / block.width)
    block = block.resize((round(block.width * k), round(block.height * k)), Image.LANCZOS)
    if k > 1:
        block = block.filter(ImageFilter.UnsharpMask(1.2, 60, 2))
    pad = round(pad * k)
    total = art + gap + block.width - 2 * pad
    if a.overhang and total > W - 2 * a.margin:
        total = W - 2 * a.margin
    ah = ah if sleeve is not None else block.height - 2 * pad
    left = (W - total) // 2

    s = 10
    while True:
        b = ink_box(ImageFont.truetype(a.karaoke_font, s + 1), a.karaoke_word)
        if b[3] - b[1] > a.cap:
            break
        s += 1
    fk = ImageFont.truetype(a.karaoke_font, s)
    n = len(a.karaoke_word) - 1
    # KARAOKE is placed by its measured ink, not by font boxes: ink_box missed the edges by
    # 11 px on the left and 8 on the right (Saturnalia), visible against the sleeve edge
    def word(tr):
        c = Image.new("L", (W * 2, s * 2))
        draw_tracked(ImageDraw.Draw(c), (s, s // 2), a.karaoke_word, fk, 255, tr)
        if a.karaoke_bold == 1:
            # +1: half the step of +3, done at twice the size (a 3 px max filter there = 1 px here)
            c2 = c.resize((c.width * 2, c.height * 2), Image.LANCZOS).filter(ImageFilter.MaxFilter(3))
            c = c2.resize(c.size, Image.LANCZOS)
        elif a.karaoke_bold:
            c = c.filter(ImageFilter.MaxFilter(a.karaoke_bold))
        return c, c.getbbox()

    x0, y0, x1, y1 = word(0)[1]
    tr = (total - (x1 - x0)) / n
    for _ in range(3):
        x0, y0, x1, y1 = word(tr)[1]
        tr += (total - (x1 - x0)) / n
    mask, (x0, y0, x1, y1) = word(tr)
    if a.karaoke_squash != 1:
        sq = mask.crop((x0, y0, x1, y1))
        sq = sq.resize((sq.width, round(sq.height * a.karaoke_squash)), Image.LANCZOS)
        mask = Image.new("L", mask.size); mask.paste(sq, (x0, y0))
        y1 = y0 + sq.height
    # edge margins: top = --top-ratio x bottom. The sleeve's hard edge reads sharper than the
    # letters, so equal margins looked unequal (operator, 27.10.2026: top 0.8)
    top = round((H - ((y1 - y0) + a.gap_top + ah)) * a.top_ratio / (1 + a.top_ratio))

    kh = y1 - y0
    if a.karaoke_at == "bottom":
        # the card's own small caption grown to the block width, in its place under the title
        st, ky = top, top + ah + a.gap_top
    else:
        st, ky = top + kh + a.gap_top, top

    img = Image.new("RGB", (W, H))
    if sleeve is not None:
        img.paste(sleeve, (left, st))
    by = st + round((ah - block.height) / 2 * (1 - a.block_up))
    if split is not None and a.artist_top and sleeve is not None:
        sp = round(split * block.height / bh)
        upper = block.crop((0, 0, block.width, sp))
        if a.artist_fill:
            # ink rows of the title piece give its leading and its top
            low = runs((np.asarray(block.crop((0, sp, block.width, block.height)).convert("L")) > a.thr).any(1))
            lead = low[1][0] - low[0][1] if len(low) > 1 else 0
            ink = upper.getbbox()
            want = (by + sp + low[0][0]) - round(a.artist_fill * lead) - st
            upper = upper.crop((0, 0, block.width, ink[3]))
            upper = upper.resize((upper.width, want), Image.LANCZOS)
            if a.artist_face:
                # the name in the sleeve's face: ink set at a large size, cropped to the ink and
                # squeezed / stretched to the row the old lettering took (Lana: Bebas Neue for the
                # Born to Die condensed grotesque)
                ink_w = upper.getbbox()
                fnt = ImageFont.truetype(a.artist_face, 400)
                c = Image.new("L", (4000, 600))
                ImageDraw.Draw(c).text((50, 50), a.artist_text, font=fnt, fill=255)
                c = c.crop(c.getbbox()).resize((ink_w[2] - ink_w[0], ink_w[3] - ink_w[1]), Image.LANCZOS)
                if a.artist_gold:
                    lo, hi = (np.array([int(v) for v in t.split(",")], float) for t in a.artist_gold.split(":"))
                    if a.gold_shared:
                        fx = left + art + gap - pad + ink_w[0]
                        gx = ((np.arange(c.width) + fx - left) / total)[None, :, None]
                        gy = (1 - 0.15 * (np.arange(c.height) + st + ink_w[1] - top) / (st + ah - top))[:, None, None]
                    else:
                        gx = np.linspace(0, 1, c.width)[None, :, None]
                        gy = np.linspace(1, 0.85, c.height)[:, None, None]
                    fill = Image.fromarray(((lo + (hi - lo) * gx) * gy).clip(0, 255).astype(np.uint8))
                else:
                    fill = Image.new("RGB", c.size, colour)
                upper = Image.new("RGB", upper.size)
                upper.paste(fill, ink_w[:2], c)
        img.paste(upper, (left + art + gap - pad, st))
        img.paste(block.crop((0, sp, block.width, block.height)), (left + art + gap - pad, by + sp))
    else:
        img.paste(block, (left + art + gap - pad, by))
    if a.karaoke_gold:
        lo, hi = (np.array([int(v) for v in t.split(",")], float) for t in a.karaoke_gold.split(":"))
        if a.gold_shared:
            gx = (np.arange(x1 - x0) / total)[None, :, None]
            gy = (1 - 0.15 * (np.arange(kh) + ky - top) / (st + ah - top))[:, None, None]
        else:
            gx = np.linspace(0, 1, x1 - x0)[None, :, None]
            gy = np.linspace(1, 0.85, kh)[:, None, None]
        kfill = Image.fromarray(((lo + (hi - lo) * gx) * gy).clip(0, 255).astype(np.uint8))
    else:
        kfill = Image.new("RGB", (x1 - x0, kh), colour)
    img.paste(kfill, (left, ky), mask.crop((x0, y0, x1, y1)))
    if a.glow:
        # halo like the card's own lettering: blurred mask in the glow colour, kept under the ink
        sig, gain = a.glow
        m = Image.new("L", (W, H)); m.paste(mask.crop((x0, y0, x1, y1)), (left, ky))
        halo = np.asarray(m.filter(ImageFilter.GaussianBlur(sig))).astype(float) / 255 * gain
        gc = np.array(colour if not a.glow_colour else [int(v) for v in a.glow_colour.split(",")], float)
        base = np.asarray(img).astype(float)
        img = Image.fromarray(np.clip(np.maximum(base, halo[..., None] * gc), 0, 255).astype(np.uint8))
    img.save(a.out)
    print(f"sleeve {sx1 - sx0}x{sy1 - sy0} at {sx0},{sy0}; text {tx1 - tx0}x{bh}, rows kept {len(keep)}, "
          f"captions dropped {[(d[0], d[1] - d[0]) for d in drop]} of {[(r[0], r[1] - r[0]) for r in small]}; scale {k:.3f}; KARAOKE {s}px "
          f"colour {colour} ({contrast(colour):.1f}:1); frame x {left}..{left + total}, y {top}..{max(st + ah, ky + kh)}")


if __name__ == "__main__":
    main()
