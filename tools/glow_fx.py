"""Make the sung words glow, without touching the words that are still to come.

There is no way to say "glow only where the karaoke has already swept" inside the
subtitle file. The karaoke tags swap the primary colour for the secondary one as the
sweep passes, and that is all they touch: outline, blur and shadow belong to the style and
apply to the whole line at once. Asking for a blurred outline gives every word a halo, sung
or not, which is exactly what is not wanted.

So the glow is built as a second copy of the picture instead. The subtitles are burned
twice: once as they are, and once through a modified file where the *unsung* colour is
fully transparent. In that second burn the only thing on screen is the part the sweep has
already covered - it grows word by word exactly like the fill does, because it is the fill.
Blur that, screen it under the ordinary burn, and the halo follows the singing for free.

Two knobs decide the look:

  sigma   how far the halo spreads, in pixels
  gain    how bright it is before it is screened on

Both blends happen in RGB. Screen applied to YUV takes neutral chroma 128 up to about 191
and washes the whole frame violet - measured, not guessed.
"""
import argparse
import io
import os
import re
import subprocess

W, H = 1920, 1080
FPS = 30

# An inline fill colour: "{\c&HBBGGRR&}" or "{\1c&HBBGGRR&}". Deliberately does not match
# "{\3c...}", which is the border and follows its fill. Both widths are allowed because
# this generator writes the dots with a leading alpha byte and the bar without one;
# matching only six digits left every dot untouched, so the unlit ones glowed.
INLINE = re.compile(r"\{\\(1?c)&H([0-9A-Fa-f]{6,8})&\}")
BORDER = re.compile(r"\{\\(3c)&H([0-9A-Fa-f]{6,8})&\}")


def glow_subtitles(src, dst, colour=None):
    """Write a copy of the subtitles in which only the already-sung text is visible.

    Alpha lives in the top byte of an ASS colour, so the unsung colour is turned
    transparent by rewriting that byte rather than by changing the colour itself - any
    inline tag that later sets the same colour will not bring the transparency back.

    The outline has to go as well. It is drawn around every glyph whether that glyph has
    been sung or not, so leaving it visible here puts a blurred ring around the whole
    line - which reads as an unexplained smudge over words that have not been reached
    yet. Fields are located through the Format line rather than counted, because this
    generator inserts a Fontpath column that standard ASS does not have.
    """
    s = io.open(src, encoding="utf-8").read()

    # The halo need not be the colour of the letters. Neon is white in the glass and
    # yellow in the air around it; matching that means painting this layer in the halo
    # colour while the ordinary burn keeps the warm white of the tube itself.
    # One colour for every style, or "R,G,B;StyleName=R,G,B;..." when a second voice
    # (the choir, drawn in its own style) wants a halo of its own colour. The unnamed
    # entry is the default; a named one applies to that style and its lines only.
    tints = {}
    if colour:
        for part in colour.split(";"):
            part = part.strip()
            if not part:
                continue
            name, _, value = part.rpartition("=")
            r, g, b = (int(v) for v in value.split(","))
            tints[name or None] = f"&H00{b:02X}{g:02X}{r:02X}"

    def tint_for(style_name):
        return tints.get(style_name, tints.get(None))

    tint = tint_for(None)

    styles, hidden, kept = 0, 0, 0
    fields = []
    unsung = None
    out = []
    for line in s.splitlines():
        if line.startswith("Format:") and not fields:
            fields = [f.strip() for f in line.split(":", 1)[1].split(",")]
        if line.startswith("Style:"):
            parts = line.split(",")
            idx = {name: i for i, name in enumerate(fields)}
            sec = idx.get("SecondaryColour", 5)
            pri = idx.get("PrimaryColour", 4)
            out_col = idx.get("OutlineColour", 6)
            bord = idx.get("Outline", 17)
            if len(parts) > sec and parts[sec].startswith("&H"):
                unsung = parts[sec][-6:].upper()
                parts[sec] = "&HFF" + parts[sec][-6:]
                style_tint = tint_for(parts[0].split(":", 1)[1].strip())
                if style_tint:
                    parts[pri] = style_tint
                if len(parts) > out_col and parts[out_col].startswith("&H"):
                    parts[out_col] = "&HFF" + parts[out_col][-6:]
                if len(parts) > bord:
                    parts[bord] = "0"
                styles += 1
            line = ",".join(parts)
        elif line.startswith("Dialogue:") and INLINE.search(line):
            # The waiting indicators - the row of dots and the countdown bar - name their
            # colour inline, so the style's transparent secondary does not reach them and
            # they have to be sorted out one at a time. They are sorted out by the same
            # rule the words follow: what is drawn in the sung colour glows, what is drawn
            # in the unsung colour does not. Hiding every drawing, as this did before, left
            # the countdown as the one lit thing on screen with no halo at all.
            found = INLINE.search(line).group(2).upper()[-6:]
            if unsung and found == unsung:
                line = re.sub(r"\{\\1?c&H[0-9A-Fa-f]+&\}(\{\\3c&H[0-9A-Fa-f]+&\})?",
                              r"{\\alpha&HFF&}", line, count=1)
                hidden += 1
            else:
                line_tint = tint_for(line.split(",")[1].strip())
                if line_tint:
                    # Inline colours carry no alpha byte, so only the six digits move
                    # across; pasting the style's eight-digit form here silently drops
                    # the tag and the halo comes back in the text's own colour.
                    six = line_tint[-6:]

                    def repaint(m):
                        lead = "00" if len(m.group(2)) == 8 else ""
                        return "{\\" + m.group(1) + "&H" + lead + six + "&}"

                    line = INLINE.sub(repaint, line)
                    # The border goes with its fill: a dot drawn in the halo colour but
                    # ringed in the text colour blurs into two colours at once.
                    line = BORDER.sub(repaint, line)
                kept += 1
        out.append(line)
    io.open(dst, "w", encoding="utf-8").write("\n".join(out) + "\n")
    print(f"слой свечения: стилей затронуто {styles}, тусклых фигур скрыто {hidden}, светящихся {kept}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ass", required=True)
    ap.add_argument("--audio", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--duration", type=float, default=16.0)
    ap.add_argument("--sigma", type=float, default=14.0,
                    help="how far the halo spreads, in pixels")
    ap.add_argument("--gain", type=float, default=1.0,
                    help="how bright the halo is before it is screened on")
    ap.add_argument("--glow-colour", help="paint the halo this RGB instead of the text "
                                          "colour, e.g. 255,230,140")
    ap.add_argument("--fx", help="optional silent panels video to screen on as well")
    ap.add_argument("--fonts", default=('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen")))
    args = ap.parse_args()

    glow_ass = os.path.join(os.path.dirname(os.path.abspath(args.out)), "glow.ass")
    glow_subtitles(os.path.expanduser(args.ass), glow_ass, args.glow_colour)

    shift = (f"setpts=PTS+{args.start}/TB,ass={{}}:fontsdir={args.fonts},"
             f"setpts=PTS-STARTPTS,format=gbrp")
    steps = [
        f"[1:v]{shift.format(args.ass)}[base]",
        f"[2:v]{shift.format(glow_ass)},"
        f"gblur=sigma={args.sigma}:steps=3,"
        f"colorchannelmixer=rr={args.gain}:gg={args.gain}:bb={args.gain}[glow]",
        "[base][glow]blend=all_mode=screen[lit]",
    ]
    inputs = ["-ss", str(args.start), "-t", str(args.duration), "-i", args.audio]
    for _ in range(2):
        inputs += ["-f", "lavfi", "-t", str(args.duration),
                   "-i", f"color=black:s={W}x{H}:r={FPS}"]

    if args.fx:
        inputs += ["-i", args.fx]
        steps.append("[3:v]format=gbrp[zones]")
        steps.append("[lit][zones]blend=all_mode=screen,format=yuv420p[v]")
    else:
        steps.append("[lit]format=yuv420p[v]")

    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs,
         "-filter_complex", ";".join(steps), "-map", "[v]", "-map", "0:a",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", args.out],
        check=True)
    print(f"собрано: {args.out}  (размытие {args.sigma:g} px, яркость {args.gain:g})")


if __name__ == "__main__":
    main()
