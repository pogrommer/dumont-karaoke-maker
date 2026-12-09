"""Burning letters: the sung part of the subtitles is filled with moving fire and glows; the
unsung part stays as libass draws it. Nothing burns outside the letters.

Asked for on Putting Holes in Happiness (26.10.2026): the sung letters themselves burn and
glow, in the colours of our fire effect, and the flicker must later run in step with that
effect. So everything that moves is shared with tools/fire_fx.py rather than re-invented:

    clock     fire_fx's frame rate (30) and the song's own time, so frame n here is
              frame n there for the same --start
    texture   the same seeded periodic noise, scrolling up at fire_fx's --rise
    colour    the same ramp (fire_fx PALETTES, "amber" by default), kept in its hot part
              so the words stay readable
    flicker   the same lows envelope that pumps fire_fx's flame height: on a hit the
              letters flare toward yellow and the glow swells, then settle back

    mask      the sung shapes only - the layer the glow already uses
              (glow_fx.glow_subtitles: unsung shapes hidden), drawn white by libass, so
              the wipe of each syllable is exactly the edge of the fire

Usage:
  fire_text.py --ass <Karaoke.ass> --audio <wav> --out clip.mp4 --start 100 --duration 8
  fire_text.py --ass <Karaoke.ass> --audio <wav> --still 105 --out frame.png
"""
import argparse
import os
import re
import subprocess
import sys

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fire_fx import FPS, lut, shade, periodic_noise, fbm, bloom, envelope, stretch  # noqa: E402
from glow_fx import glow_subtitles, INLINE  # noqa: E402
from neon_fx import spectrogram  # noqa: E402

W, H = 1920, 1080
FONTS = (('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen")))


def reader(ass, start, frames, fonts, fmt, under=None, under_ss=0.0):
    """libass over black - or over a background clip that starts at `start` (frame 0 of the
    clip = song time `start`), so the text lands on it with its own alpha and outline."""
    shift = f"setpts=PTS+{start}/TB,ass={ass}:fontsdir={fonts},setpts=PTS-STARTPTS,format={fmt}"
    src = ((["-ss", f"{under_ss:.4f}"] if under_ss else []) + ["-i", under] if under
           else ["-f", "lavfi", "-i", f"color=black:s={W}x{H}:r={FPS}"])
    return subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", *src, "-frames:v", str(frames),
         "-vf", shift, "-f", "rawvideo", "-pix_fmt", fmt, "-"],
        stdout=subprocess.PIPE)


def set_style(path, dst=None, **fields):
    """Rewrite named Style columns (as named by the [V4+ Styles] Format line) in every style."""
    lines, fmt = open(path, encoding="utf-8").read().split("\n"), None
    for i, line in enumerate(lines):
        if line.startswith("Format:") and "Fontsize" in line:
            fmt = [c.strip() for c in line[7:].split(",")]
        elif line.startswith("Style:") and fmt:
            f = line[6:].split(",")
            for k, v in fields.items():
                f[fmt.index(k)] = v
            lines[i] = "Style:" + ",".join(f)
    open(dst or path, "w", encoding="utf-8").write("\n".join(lines))


def dim_drawings(src, dst):
    """Only the drawings painted in the unsung colour, in white: the draining rectangle of
    the waiting bar and the dots not yet lit. In the fire mask they are hidden (alpha FF)
    while the lit track under them stays, so the fire would cover the whole bar and the
    drain would never show. Subtracting this layer from the mask puts it back."""
    lines, fmt, unsung, out = open(src, encoding="utf-8").read().split("\n"), None, None, []
    for line in lines:
        if line.startswith("Format:") and "Fontsize" in line:
            fmt = [c.strip() for c in line[7:].split(",")]
        if line.startswith("Style:") and fmt:
            unsung = line[6:].split(",")[fmt.index("SecondaryColour")][-6:].upper()
        if line.startswith("Dialogue:"):
            m = INLINE.search(line)
            if not (m and unsung and m.group(2).upper()[-6:] == unsung):
                continue
            line = INLINE.sub(r"{\\1c&HFFFFFF&}", line)
            line = re.sub(r"\{\\3c&H[0-9A-Fa-f]+&\}", "", line)
        out.append(line)
    open(dst, "w", encoding="utf-8").write("\n".join(out))


def no_outline(path):
    """The fire fills the letter only; an outline in the style must not become fire."""
    set_style(path, Outline="0", Shadow="0")


def run_chunks(a, frames, jobs, lows):
    """Split a long clip into `jobs` runs at frame boundaries, each its own process with
    the shared envelope, then join them losslessly and add the sound once."""
    import tempfile
    work = tempfile.mkdtemp(prefix="fire_text_", dir=os.path.dirname(os.path.abspath(a.out)))
    env = os.path.join(work, "lows.npy")
    np.save(env, np.asarray(lows))
    per = -(-frames // jobs)
    procs, parts = [], []
    for j in range(jobs):
        f0 = j * per
        n = min(per, frames - f0)
        if n <= 0:
            break
        part = os.path.join(work, f"part{j:02d}.mp4")
        parts.append(part)
        argv = [sys.executable, os.path.abspath(__file__), "--ass", a.ass, "--audio", a.audio,
                "--out", part, "--start", f"{a.start + f0 / FPS:.6f}", "--duration", f"{n / FPS:.6f}",
                "--fonts", a.fonts, "--env-file", env, "--chunk-of", f"{a.start:.6f}", "--no-audio",
                "--jobs", "1", "--outline", str(a.outline)]
        for k in ("palette", "rise", "heat", "flicker", "pump", "ease", "tongue_w", "tongue_h",
                  "glow", "glow_pump", "glow_ease", "glow_sigma"):
            argv += ["--" + k.replace("_", "-"), str(getattr(a, k))]
        if a.under:
            argv += ["--under", a.under]
        procs.append(subprocess.Popen(argv, stdout=subprocess.DEVNULL))
    print(f"кусков {len(procs)} по {per} кадров, параллельно")
    if any(p.wait() for p in procs):
        raise SystemExit("кусок упал")
    lst = os.path.join(work, "list.txt")
    open(lst, "w").write("".join(f"file '{q}'\n" for q in parts))
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                    "-i", lst, "-ss", str(a.start), "-t", str(a.duration), "-i", a.mux_audio or a.audio,
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", a.out],
                   check=True)
    import shutil
    shutil.rmtree(work)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ass", required=True)
    ap.add_argument("--audio", required=True, help="the song: the flicker follows its lows")
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--duration", type=float, default=8.0)
    ap.add_argument("--still", type=float, help="one frame at this time, written as png")
    ap.add_argument("--fonts", default=FONTS)
    ap.add_argument("--under", help="background clip (e.g. fire_fx output) whose frame 0 is song time --start")
    ap.add_argument("--jobs", type=int, default=0,
                    help="parallel chunks for a long clip; 0 = one per ~3 cores, at most 6 (one process "
                         "keeps one core busy with the frame loop, the rest of the machine idles)")
    ap.add_argument("--env-file", help=argparse.SUPPRESS)
    ap.add_argument("--chunk-of", type=float, help=argparse.SUPPRESS)   # start of the whole run
    ap.add_argument("--no-audio", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--outline", type=float, default=0, help="black outline, px, on every word (drawn by libass)")
    ap.add_argument("--mux-audio", help="audio to put in the clip, if not --audio (e.g. the full mix for review)")
    ap.add_argument("--palette", default="amber", help="fire_fx palette")
    ap.add_argument("--rise", type=float, default=260.0, help="px/s the texture climbs (fire_fx --rise)")
    ap.add_argument("--heat", type=float, default=0.80, help="ramp position of the letters at rest")
    ap.add_argument("--flicker", type=float, default=0.10, help="how far the flame moves along the ramp")
    ap.add_argument("--pump", type=float, default=0.07, help="how far the lows push toward yellow")
    ap.add_argument("--ease", type=float, default=0.35, help="s, softening of the lows")
    ap.add_argument("--tongue-w", type=float, default=2.6, help="px per noise texel across (a tongue is ~6 texels)")
    ap.add_argument("--tongue-h", type=float, default=9.0, help="px per noise texel upward")
    ap.add_argument("--glow", type=float, default=0.45, help="glow at rest")
    ap.add_argument("--glow-pump", type=float, default=0.7, help="glow added by the lows")
    ap.add_argument("--glow-ease", type=float, default=0.12, help="s, softening of the glow's beat")
    ap.add_argument("--glow-sigma", type=float, default=7.0)
    a = ap.parse_args()

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    gen = torch.Generator(device=dev).manual_seed(7)
    tex = periodic_noise(gen, dev)                       # fire_fx's flame texture
    warp_tex = periodic_noise(gen, dev, sigma=10.0)      # and its warp
    ramp = lut(a.palette, dev)

    # Envelope over a window that starts a few seconds early, so a still or a clip begins
    # with the envelope already settled, exactly as the effect has it at that moment.
    start = a.still if a.still is not None else a.start
    frames = 1 if a.still is not None else int(round(a.duration * FPS))
    if a.env_file:
        # a chunk: the envelope of the whole run, so normalisation and easing match across
        # the seams; frame 0 of the array is the run's own start
        lows = np.load(a.env_file)
        off = int(round((start - a.chunk_of) * FPS))
    else:
        pre = min(4.0, start)
        level, _ = spectrogram(a.audio, start - pre, pre + frames / FPS + 0.5, 64)
        lows = envelope(stretch(level[:, :10].mean(1)), 1.0, 0.82)
        off = int(round(pre * FPS))
        jobs = a.jobs or max(1, min(6, (os.cpu_count() or 4) // 3))
        if a.still is None and jobs > 1 and frames > 60 * FPS:
            run_chunks(a, frames, jobs, lows[off:])
            return
    # the user wants the flicker soft: the same lows, eased through two one-pole stages
    # (~--ease s), so a hit swells the fire instead of switching it
    def ease(x, seconds):
        x = np.array(x, dtype=float)
        g = 1.0 - np.exp(-1.0 / max(seconds * FPS, 1e-3))
        for _ in range(2):
            cur = x[0]
            for j in range(len(x)):
                cur += (x[j] - cur) * g
                x[j] = cur
        return x

    soft = ease(lows, a.ease)
    # the glow keeps the beat (user, 26.10.2026: "glow in rhythm, but softer") - its own,
    # shorter easing, so hits still read as pulses without the raw envelope's jumps
    beat = ease(lows, a.glow_ease)

    mask_ass = os.path.abspath(a.out) + ".mask.ass"
    glow_subtitles(os.path.expanduser(a.ass), mask_ass, "255,255,255")
    no_outline(mask_ass)
    base_ass = a.ass
    if a.outline:
        base_ass = os.path.abspath(a.out) + ".base.ass"
        set_style(os.path.expanduser(a.ass), base_ass, Outline=f"{a.outline:g}", OutlineColour="&H00000000", BorderStyle="1")
    base = reader(base_ass, start, frames, a.fonts, "rgb24", a.under,
                  (start - a.chunk_of) if a.chunk_of is not None else 0.0)
    mask = reader(mask_ass, start, frames, a.fonts, "gray")
    dim_ass = os.path.abspath(a.out) + ".dim.ass"
    dim_drawings(os.path.expanduser(a.ass), dim_ass)
    no_outline(dim_ass)
    dim = reader(dim_ass, start, frames, a.fonts, "gray")

    ys, xs = torch.meshgrid(torch.arange(H, device=dev, dtype=torch.float32),
                            torch.arange(W, device=dev, dtype=torch.float32), indexing="ij")
    enc = None
    if a.still is None:
        enc = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
             *([] if a.no_audio else ["-ss", str(a.start), "-t", str(a.duration), "-i", a.mux_audio or a.audio]),
             "-map", "0:v", *([] if a.no_audio else ["-map", "1:a", "-c:a", "aac", "-b:a", "192k"]),
             "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", a.out],
            stdin=subprocess.PIPE)
    for i in range(frames):
        b = np.frombuffer(base.stdout.read(W * H * 3), np.uint8).reshape(H, W, 3)
        m = np.frombuffer(mask.stdout.read(W * H), np.uint8).reshape(H, W)
        dm = np.frombuffer(dim.stdout.read(W * H), np.uint8).reshape(H, W)
        t = start + i / FPS
        hit = float(soft[min(off + i, len(soft) - 1)])
        pulse = float(beat[min(off + i, len(beat) - 1)])
        img = torch.tensor(b, device=dev, dtype=torch.float32).permute(2, 0, 1) / 255
        mk = (torch.tensor(m, device=dev, dtype=torch.float32)
              - torch.tensor(dm, device=dev, dtype=torch.float32)).clamp(0, 255) / 255

        # One sheet of flame behind the whole page, seen through the letters: tall tongues
        # (narrow across, long up) climbing at fire_fx's speed, curled by the slow warp, so
        # the fill runs through the words as one fire instead of word-sized patches
        warp = fbm(warp_tex, xs / 140.0, (ys + t * a.rise * 0.35) / 140.0, 2)
        n = fbm(tex, xs / a.tongue_w + 2.2 * warp, (ys + t * a.rise) / a.tongue_h, 4)
        heat = a.heat + a.flicker * n + a.pump * hit
        fire = shade(ramp, heat).permute(2, 0, 1) * mk

        out = img * (1 - mk) + fire
        g = (bloom(fire, 4, a.glow_sigma) * (a.glow + a.glow_pump * pulse)).clamp(0, 1)
        out = 1 - (1 - out) * (1 - g)
        frame = (out.clamp(0, 1) * 255).byte().permute(1, 2, 0).contiguous().cpu().numpy()
        if enc is None:
            from PIL import Image
            Image.fromarray(frame).save(a.out)
        else:
            enc.stdin.write(frame.tobytes())
    if enc is not None:
        enc.stdin.close()
        enc.wait()
    print(f"готово: {a.out}  (басы в окне: {lows[off:off + frames].min():.2f}..{lows[off:off + frames].max():.2f})")


if __name__ == "__main__":
    main()
