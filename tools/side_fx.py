"""Side panels made of noise, shaped by the spectrum and driven by the music.

Written frame by frame in numpy rather than as an ffmpeg filter chain, because the
filters that make interference - `noise`, `rgbashift` - take static options only. Their
parameters are parsed once, so nothing they do can follow the audio; asking them for an
expression is rejected outright. Anything genuinely reactive has to be drawn.

The panel is not a spectrum with noise laid over it. It *is* noise, and the spectrum
decides where the noise is allowed to appear: each row of the panel stands for a
frequency band, and how much of that row lights up follows that band's energy in the
current frame. Loud lows fill the bottom, cymbals speckle the top.

Two extra characters on top of that:

  digital   hard-edged blocks that snap on and off, quantised to a coarse grid
  vhs       horizontal streaks that smear sideways, with the picture rolling slightly

Intensity is not uniform through the song. Spans given as `--hard` (the choruses) get the
full treatment; everywhere else it is scaled down by `--soft`, so the verses stay legible
and the choruses hit.
"""
import argparse
import json
import os
import subprocess

import numpy as np

W, H = 1920, 1080
FPS = 30


def spectrogram(audio, start, duration, rows, fps=FPS):
    """Band energies per video frame, one row per band, already normalised to 0..1."""
    import librosa

    y, sr = librosa.load(audio, sr=22050, offset=start, duration=duration, mono=True)
    hop = int(round(sr / fps))
    spec = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop))
    mel = librosa.feature.melspectrogram(S=spec ** 2, sr=sr, n_mels=rows)
    db = librosa.power_to_db(mel, ref=np.max)
    # -60 dB is silence for this purpose; above that, scale linearly into 0..1.
    level = np.clip((db + 60.0) / 60.0, 0.0, 1.0)
    return level.T                      # frames x rows


def hard_mask(spans, frames, fps=FPS):
    """1.0 inside the loud spans, 0.0 outside, with a short ramp so it does not snap."""
    mask = np.zeros(frames)
    ramp = int(0.25 * fps)
    for a, b in spans:
        # A span may start before the window or end after it - rendering a snippet from
        # the middle of a chorus is the ordinary case. Clip it, and ramp only at an edge
        # that actually falls inside: an unclipped negative start used to index from the
        # end of the array and put the fade in the wrong place entirely.
        begin, finish = int(a * fps), int(b * fps)
        i0, i1 = max(0, begin), min(frames, finish)
        if i1 <= i0:
            continue
        mask[i0:i1] = 1.0
        for k in range(min(ramp, i1 - i0)):
            if begin >= 0:
                mask[i0 + k] = min(mask[i0 + k], k / ramp)
            if finish <= frames:
                mask[i1 - 1 - k] = min(mask[i1 - 1 - k], k / ramp)
    return mask


class Streaks:
    """Horizontal hairlines anchored to the edge of the frame.

    Terms, fixed so they mean one thing throughout:

      thickness  across the line - its vertical size, one pixel by default
      length     along the line - how far it reaches inward from the edge; this is what
                 the audio drives, and what grows on the choruses
      height     the vertical run of the whole column - the full 1080, packed with lines
                 from the top edge to the bottom one with no margin at either end and, by
                 default, no gap between them either: what separates one line from the next
                 is that they reach different distances, not a strip of background

    Rows are laid down by walking the height and taking whatever thickness and gap come
    up, so the column is filled by construction rather than by scattering lines and hoping
    they cover it. Each row reads one frequency band, but with its own gain, its own floor
    and its own decay time, and it is the differing decays that pull them out of step:
    with one shared fall time every line would shorten together and the edge would read as
    a single shape breathing, not as separate streaks.
    """

    def __init__(self, rng, bands, max_gap=0, thick=1):
        y, ys, th = 0, [], []
        while y < H:
            t = int(rng.integers(1, thick + 1))  # thickness, in pixels
            ys.append(y)
            th.append(min(t, H - y))
            y += t + int(rng.integers(0, max_gap + 1))
        self.y = np.array(ys)
        self.th = np.array(th)
        n = len(ys)
        self.count = n
        # Low bands at the bottom, high at the top, as a spectrum is read - but with a
        # few bands of scatter, so two neighbouring rows are rarely reading the same one.
        base = (H - self.y) / H * bands
        self.band = np.clip((base + rng.integers(-6, 7, n)).astype(int), 0, bands - 1)
        self.gain = 0.45 + 1.0 * rng.random(n)    # how strongly this row answers
        self.floor = 0.05 + 0.35 * rng.random(n)  # below this the row stays dark
        self.decay = 0.30 + 0.65 * rng.random(n)  # how slowly it falls back
        # Each row reads the music a little late, by its own amount. Without this the
        # whole column answers the same instant and the rows next to each other move as
        # one piece, which is what makes the edge look like glued-together blocks rather
        # than a thousand separate lines.
        self.delay = rng.integers(0, 10, n)
        self.cur = np.zeros(n)

    def step(self, level_all, idx, gain, reach):
        when = np.maximum(0, idx - self.delay)
        raw = np.clip((level_all[when, self.band] * gain - self.floor) / (1.0 - self.floor),
                      0.0, 1.0)
        raw *= self.gain
        # Rise at once, fall at each row own rate.
        self.cur = np.maximum(raw, self.cur * self.decay)
        length = (self.cur * reach).astype(int)

        panel = np.zeros((H, reach), dtype=bool)
        for i in np.nonzero(length > 0)[0]:
            panel[self.y[i]:self.y[i] + self.th[i], :length[i]] = True
        return np.where(panel, 255, 0).astype(np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True, help="the track that plays under the video")
    # What drives the panels need not be what is heard: the interference is meant to
    # react to the singing, and the voice measured on its own gives a far sharper signal
    # than the same voice buried in a full mix.
    ap.add_argument("--analyse", help="what the panels react to (default: --audio)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--ass")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--duration", type=float, default=13.0)
    ap.add_argument("--panel", type=int, default=220,
                    help="how far a line at full level reaches in from the edge")
    ap.add_argument("--widen", type=float, default=0.5,
                    help="how much further the lines reach on the loud spans, as a fraction")
    ap.add_argument("--rows", type=int, default=256, help="frequency bands shown")
    ap.add_argument("--thick", type=int, default=1,
                    help="largest thickness of a line, in pixels")
    ap.add_argument("--gap", type=int, default=0,
                    help="largest gap left between neighbouring lines, in pixels")
    ap.add_argument("--soft", type=float, default=0.0,
                    help="how far the effect is scaled down outside the loud spans")
    ap.add_argument("--hard", default="", help="loud spans as a,b;c,d in seconds")
    ap.add_argument("--fonts", default=('/home/dimit/karaoke-gen/.venv/lib/python3.12/site-packages/karaoke_gen/lyrics_transcriber/output/fonts').replace("/home/dimit/karaoke-gen", __import__("os").path.expanduser("~/karaoke-gen")))
    args = ap.parse_args()

    source = args.analyse or args.audio
    print(f"панели ведёт: {os.path.basename(source)}")
    level = spectrogram(source, args.start, args.duration, args.rows)
    frames = len(level)
    print(f"кадров {frames}, частотных полос {args.rows}")

    spans = []
    for chunk in filter(None, args.hard.split(";")):
        a, b = (float(v) for v in chunk.split(","))
        spans.append((a - args.start, b - args.start))
    loud = hard_mask(spans, frames)
    print(f"громких участков: {len(spans)}, кадров в них: {int((loud > 0).sum())}")

    rng = np.random.default_rng(7)
    # Each side gets its own pool, so the two edges never move in lockstep.
    left_pool = Streaks(rng, args.rows, args.gap, args.thick)
    right_pool = Streaks(rng, args.rows, args.gap, args.thick)
    print(f"полос слева {left_pool.count}, справа {right_pool.count}")
    raw = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
         "/tmp/side_panels.mp4"],
        stdin=subprocess.PIPE)

    for i in range(frames):
        gain = args.soft + (1.0 - args.soft) * loud[i]
        # The panels also grow on the loud spans: the strip claims more of the frame when
        # the chorus lands, so the change is in territory as well as in brightness.
        reach = int(round(args.panel * (1.0 + args.widen * loud[i])))
        left = left_pool.step(level, i, gain, reach)
        right = right_pool.step(level, i, gain, reach)[:, ::-1]
        canvas = np.zeros((H, W), dtype=np.uint8)
        canvas[:, :reach] = left
        canvas[:, W - reach:] = right
        raw.stdin.write(np.repeat(canvas[:, :, None], 3, axis=2).tobytes())
    raw.stdin.close()
    raw.wait()

    # Lay the panels over the lyrics, lightening rather than covering: interference sits
    # on top of the picture, it does not replace it.
    # Blend in RGB, not YUV. Screen applies its formula to every plane it is given, and
    # on the chroma planes neutral 128 screens up to about 191 - which washed the whole
    # frame violet, panels and background alike.
    burn = (f"[1:v]setpts=PTS+{args.start}/TB,ass={args.ass}:fontsdir={args.fonts},"
            f"setpts=PTS-STARTPTS,format=gbrp[base];"
            f"[2:v]format=gbrp[panels];"
            f"[base][panels]blend=all_mode=screen,format=yuv420p[v]") if args.ass else \
           "[2:v]null[v]"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-ss", str(args.start), "-t", str(args.duration), "-i", args.audio,
         "-f", "lavfi", "-t", str(args.duration), "-i", f"color=black:s={W}x{H}:r={FPS}",
         "-i", "/tmp/side_panels.mp4",
         "-filter_complex", burn, "-map", "[v]", "-map", "0:a",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", args.out],
        check=True)
    print("собрано:", args.out)


if __name__ == "__main__":
    main()
