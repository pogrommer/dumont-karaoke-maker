"""Candies drifting and bouncing off the frame, the way the DVD logo does, as a karaoke backdrop.

Each candy is on its own: they pass through each other and only the frame turns them back.
Everything comes from assets/candies/candies.json, cut out by candy_cut.py:

    speed  = --speed / weight   so a 7 g toffee crosses the frame six times faster than a bar
    spin   = --spin  / weight   same rule; `rect` candies do not spin at all
    size   = length_mm * --scale, so the candies keep their real sizes against each other

A candy bounces when its real outline touches the frame, not a box around it: the outline is
the convex hull of the cut-out, turned with the candy, so a wrapper tail hits the edge and the
body does not. A spinning tail can also strike the frame while the candy is moving away from
it. The spin then reverses, which turns the tail away. Both speed and spin only ever change
sign, and nothing leaves the frame by a pixel.

With --audio the motion follows the song, in three ways, none of them a jolt:

    swell    all candies share one clock that runs fast on the beat and slow between beats
             (--pulse), so the whole field breathes and the weight rule still holds
    breath   every candy grows a little on the beat (--breathe)
    bounces  each candy's own clock is stretched by a few percent between bounces, so that a
             bounce lands exactly on a beat (--snap is the most stretch allowed)

The beat tracker finds the fast grid; every --every-th beat is used, and of the possible
offsets the one with the most bass is taken, because a tracker lands on either kick or snare.

Frame 0 is second --start of the song. The clip is deterministic for a given set of keys.
"""
import argparse
import json
import math
import os
import subprocess

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from scipy.spatial import ConvexHull

W, H = 1920, 1080
FPS = 30
SUB = 16            # physics steps per frame
LEAD = 2.0          # seconds of free flight before frame 0, so a first bounce can move either way
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "candies")


def find_beats(audio, every):
    """Beat times of the whole song, thinned to every Nth, on the offset with the most bass."""
    import librosa

    y, sr = librosa.load(audio, sr=22050, mono=True)
    hop = 256
    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    tempo, beats = librosa.beat.beat_track(onset_envelope=env, sr=sr, hop_length=hop,
                                           units="time", start_bpm=160)
    spec = np.abs(librosa.stft(y, n_fft=1024, hop_length=hop)) ** 2
    bins = librosa.fft_frequencies(sr=sr, n_fft=1024) < 150
    low = np.log1p(spec[bins].sum(0) * 100)
    flux = np.maximum(np.diff(low, prepend=low[0]), 0)
    at = np.clip((beats * sr / hop).astype(int), 2, len(flux) - 3)
    strength = np.max([flux[at + d] for d in range(-2, 3)], axis=0)
    score = [strength[o::every].mean() for o in range(every)]
    best = int(np.argmax(score))
    print(f"tracker {float(np.atleast_1d(tempo)[0]):.1f} bpm, using every {every}, "
          f"offset {best}, bass by offset {np.round(score, 2)}")
    return beats[best::every]


class Clock:
    """Song time -> shared clock, and how strongly the beat is felt at a given moment."""

    def __init__(self, beats, start, duration, amount):
        self.duration = duration
        if beats is None:
            self.beats = None
            return
        b = beats - start
        step = float(np.median(np.diff(b)))
        pre = b[0] - step * np.arange(int((b[0] + LEAD) / step) + 3, 0, -1)
        post = b[-1] + step * np.arange(1, int((duration - b[-1]) / step + 4) + 1) \
            if b[-1] < duration + step else np.array([])
        self.beats = np.concatenate([pre, b, post])
        self.index = np.arange(len(self.beats), dtype=np.float64)
        self.step = step
        t = np.arange(0, duration + 1.0, 1.0 / (FPS * 8))
        rate = 1 + amount * np.cos(2 * np.pi * self.phase(t))
        self.t = t
        self.tau = np.concatenate([[0], np.cumsum((rate[1:] + rate[:-1]) / 2) / (FPS * 8)])

    def phase(self, t):
        return np.interp(t, self.beats, self.index)

    def to_tau(self, t):
        return t if self.beats is None else np.interp(t, self.t, self.tau)

    def grid(self):
        """The beats inside the clip, on the shared clock."""
        keep = (self.beats >= 0) & (self.beats <= self.t[-1])
        return self.to_tau(self.beats[keep])

    def felt(self, t):
        """0..1, peaks on the beat and falls smoothly away from it."""
        if self.beats is None:
            return 0.0
        return float((0.5 + 0.5 * math.cos(2 * math.pi * self.phase(t))) ** 2)


def load(c, scale):
    """Sprite at its size on screen, premultiplied, plus centre of mass and outline."""
    im = Image.open(os.path.join(ROOT, "cut", c["name"] + ".png")).convert("RGBA")
    a = np.asarray(im)[..., 3] > 128
    ys, xs = np.nonzero(a)
    pts = np.stack([xs, ys], 1).astype(np.float64)
    if c.get("rect"):
        long_side = im.width
    else:
        _, _, vt = np.linalg.svd(pts[::11] - pts[::11].mean(0), full_matrices=False)
        long_side = np.ptp(pts @ vt[0])
    k = c["length_mm"] * scale / long_side
    size = (max(1, round(im.width * k)), max(1, round(im.height * k)))
    im = im.convert("RGBa").resize(size, Image.LANCZOS)
    px = np.asarray(im, dtype=np.float32) / 255.0
    a = px[..., 3] > 0.5
    ys, xs = np.nonzero(a)
    pts = np.stack([xs, ys], 1).astype(np.float64)
    if c.get("rect"):
        centre = np.array([(size[0] - 1) / 2, (size[1] - 1) / 2])
        hull = np.array([[0, 0], [size[0] - 1, 0], [size[0] - 1, size[1] - 1], [0, size[1] - 1]],
                        dtype=np.float64) - centre
    else:
        centre = pts.mean(0)
        hull = pts[ConvexHull(pts).vertices] - centre
    return px, centre, hull


def extents(hull, th):
    c, s = math.cos(th), math.sin(th)
    return np.stack([hull[:, 0] * c - hull[:, 1] * s, hull[:, 0] * s + hull[:, 1] * c], 1)


def simulate(items, a, span):
    """Free flight on steady time. Returns the path per physics step and each candy's bounces."""
    rng = np.random.default_rng(a.seed)
    n = len(items)
    cells = rng.permutation(16)[:n]
    state = []
    for it, cell in zip(items, cells):
        w = it["weight_g"]
        speed = a.speed / w
        d = math.radians(rng.uniform(25, 65))
        vx = speed * math.cos(d) * rng.choice([-1, 1])
        vy = speed * math.sin(d) * rng.choice([-1, 1])
        om = 0.0 if it.get("rect") else math.radians(a.spin / w) * rng.choice([-1, 1])
        th = 0.0 if it.get("rect") else rng.uniform(0, 2 * math.pi)
        r = extents(it["hull"], th)
        x = (cell % 4 + rng.uniform(0.3, 0.7)) * W / 4
        y = (cell // 4 + rng.uniform(0.3, 0.7)) * H / 4
        x = min(max(x, -r[:, 0].min() + 1), W - 1 - r[:, 0].max())
        y = min(max(y, -r[:, 1].min() + 1), H - 1 - r[:, 1].max())
        state.append([x, y, th, vx, vy, om])
    state = np.array(state)
    dt = 1.0 / (FPS * SUB)
    steps = int(span / dt) + 1
    path = np.zeros((steps, n, 3))
    hits = [[] for _ in range(n)]
    # (axis, sign of the inward normal, limit)
    walls = ((0, 1, 0.0), (0, -1, W - 1.0), (1, 1, 0.0), (1, -1, H - 1.0))
    for k in range(steps):
        path[k] = state[:, :3]
        for i, it in enumerate(items):
            s = state[i]
            s[0] += s[3] * dt
            s[1] += s[4] * dt
            s[2] += s[5] * dt
            r = extents(it["hull"], s[2])
            for axis, sign, limit in walls:
                dist = sign * (s[axis] + r[:, axis] - limit)
                j = int(np.argmin(dist))
                if dist[j] >= 0:
                    continue
                # Inward velocity of the touching point, split into travel and spin.
                arm = -s[5] * r[j, 1] if axis == 0 else s[5] * r[j, 0]
                travel = sign * s[3 + axis]
                turn = sign * arm
                if travel + turn < 0:
                    hits[i].append(k * dt)
                    if travel < 0:
                        s[3 + axis] = -s[3 + axis]
                    if turn < 0:
                        s[5] = -s[5]
                s[axis] += sign * (-dist[j])
    return path, hits, dt


def snap(events, grid, limit):
    """Pairs (clock, free time) that put bounces on beats. Between them the flight is stretched."""
    gs, es = [], []
    if len(grid) < 2:
        return gs, es
    least = 2 * float(np.median(np.diff(grid)))
    for e in events:
        want = (gs[-1] + e - es[-1]) if gs else e - LEAD
        g = float(grid[np.argmin(np.abs(grid - want))])
        if abs(g - want) > least:       # past the end of the clip
            continue
        if gs and (g - gs[-1] < least or abs((e - es[-1]) / (g - gs[-1]) - 1) > limit):
            continue
        gs.append(g)
        es.append(e)
    return gs, es


def free_time(tau, gs, es):
    if not gs:
        return tau + LEAD
    out = np.interp(tau, gs, es)
    out = np.where(tau < gs[0], es[0] + tau - gs[0], out)
    return np.where(tau > gs[-1], es[-1] + tau - gs[-1], out)


def settled_motion_times(times, start, stop):
    """Integrate a smooth drop in speed from one to zero, then hold."""
    duration = stop - start
    if duration <= 0:
        raise ValueError("The candy stop must follow the start of the slowdown")
    u = np.clip((times - start) / duration, 0, 1)
    eased = start + duration * (u - u**3 + 0.5 * u**4)
    return np.where(times < start, times, eased)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--duration", type=float, default=15)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=24)
    ap.add_argument("--speed", type=float, default=750, help="px/s for a 1 g candy")
    ap.add_argument("--spin", type=float, default=180, help="deg/s for a 1 g candy")
    ap.add_argument("--scale", type=float, default=3.4, help="px per mm of real length")
    ap.add_argument("--dim", type=float, default=1.0, help="multiply the finished picture")
    ap.add_argument("--audio", help="song to follow; without it the motion is steady")
    ap.add_argument("--start", type=float, default=0, help="second of the song at frame 0")
    ap.add_argument("--every", type=int, default=2, help="use every Nth tracked beat")
    ap.add_argument("--pulse", type=float, default=0, help="swell of the clock, 0..<1")
    ap.add_argument("--breathe", type=float, default=0, help="growth on the beat")
    ap.add_argument("--snap", type=float, default=0.2, help="most stretch to land on a beat")
    ap.add_argument("--settle-from", type=float, help="song second at which candy starts slowing down")
    ap.add_argument("--settle-hold", type=float, default=0.25, help="seconds motionless at the end")
    ap.add_argument("--mux", action="store_true", help="put the song on the clip, for listening")
    ap.add_argument("--still", type=float, help="write one PNG at this second to --out instead")
    a = ap.parse_args()

    beats = find_beats(a.audio, a.every) if a.audio else None
    clock = Clock(beats, a.start, a.duration, a.pulse)
    grow = a.breathe if a.audio else 0.0

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    items = json.load(open(os.path.join(ROOT, "candies.json"), encoding="utf-8"))
    # Heavy first, so the small quick candies are never lost behind a bar.
    items.sort(key=lambda c: -c["weight_g"])
    for it in items:
        px, it["centre"], hull = load(it, a.scale)
        it["hull"] = hull * (1 + grow)           # the frame is met at full breath
        t = torch.from_numpy(px).permute(2, 0, 1)[None].to(dev)
        it["tex"] = F.pad(t, (2, 2, 2, 2))       # a clear rim, so sampling fades out at the edge
        it["size"] = px.shape[1], px.shape[0]
        it["reach"] = int(np.linalg.norm(it["hull"], axis=1).max()) + 6

    frames = int(round(a.duration * FPS))
    times = np.arange(frames) / FPS
    motion_times = times
    settle_start = None
    if a.settle_from is not None:
        settle_start = a.settle_from - a.start
        if not 0 <= settle_start < a.duration - a.settle_hold or a.settle_hold < 0:
            ap.error("The slowdown and its final hold must fit inside the rendered interval")
        motion_times = settled_motion_times(times, settle_start, a.duration - a.settle_hold)
    tau = clock.to_tau(motion_times)
    span = float(tau[-1]) * (1 + a.snap) + 2 * LEAD + 2
    path, hits, dt = simulate(items, a, span)

    grid = clock.grid() if a.audio else np.array([])
    track = np.zeros((frames, len(items), 3))
    stretch = 0.0
    for i, it in enumerate(items):
        gs, es = snap(hits[i], grid, a.snap)
        for k in range(1, len(gs)):
            stretch = max(stretch, abs((es[k] - es[k - 1]) / (gs[k] - gs[k - 1]) - 1))
        free = free_time(tau, gs, es)
        pos = np.clip(free / dt, 0, len(path) - 1.001)
        k0 = pos.astype(int)
        w = (pos - k0)[:, None]
        track[:, i] = path[k0, i] * (1 - w) + path[k0 + 1, i] * w

    # Everything below is measured on the finished track, not taken from the bookkeeping above.
    turns = []
    for i, it in enumerate(items):
        seen = []
        for c in range(3):
            d = np.diff(track[:, i, c])
            flip = np.nonzero(np.sign(d[1:]) * np.sign(d[:-1]) < 0)[0]
            seen += list((flip + 1) / FPS)
        turns += seen
        print(f'{it["name"]:18s} {it["weight_g"]:3d} g  {a.speed / it["weight_g"]:5.0f} px/s  '
              f'{0 if it.get("rect") else a.spin / it["weight_g"]:5.1f} deg/s  '
              f'{it["size"][0]}x{it["size"][1]}  turns {len(seen)}')
    beat_turns = [t for t in turns if settle_start is None or t < settle_start]
    if a.audio and beat_turns:
        off = np.array([np.abs(clock.beats - t).min() for t in beat_turns]) * 1000
        print(f"turns {len(off)}: on the beat within 40 ms {int((off <= 40).sum())}, "
              f"median {np.median(off):.0f} ms, worst {off.max():.0f} ms, beat "
              f"{clock.step:.3f} s; largest stretch {stretch * 100:.1f}%")
    over = 0.0
    for f in range(frames):
        for i, it in enumerate(items):
            r = extents(it["hull"], track[f, i, 2]) + track[f, i, :2]
            over = max(over, -r[:, 0].min(), -r[:, 1].min(),
                       r[:, 0].max() - (W - 1), r[:, 1].max() - (H - 1))
    print(f"past the frame on shown frames {over:.2f} px")
    bars = [i for i, it in enumerate(items) if it.get("rect")]
    gap = min((np.abs(track[:, i, :2] - track[:, j, :2])
               - [(items[i]["size"][0] + items[j]["size"][0]) / 2,
                  (items[i]["size"][1] + items[j]["size"][1]) / 2]).max(1).min()
              for i in bars for j in bars if i < j)
    print(f"bars never closer than {gap:.0f} px")

    def draw(f):
        frame = torch.zeros(3, H, W, device=dev)
        big = 1 + grow * clock.felt(motion_times[f])
        for i, it in enumerate(items):
            x, y, th = track[f, i]
            R = it["reach"]
            x0, x1 = max(0, int(x) - R), min(W, int(x) + R + 1)
            y0, y1 = max(0, int(y) - R), min(H, int(y) + R + 1)
            gy, gx = torch.meshgrid(torch.arange(y0, y1, device=dev, dtype=torch.float32),
                                    torch.arange(x0, x1, device=dev, dtype=torch.float32),
                                    indexing="ij")
            dx, dy = (gx - x) / big, (gy - y) / big
            c, s = math.cos(th), math.sin(th)
            u = dx * c + dy * s + float(it["centre"][0]) + 2
            v = -dx * s + dy * c + float(it["centre"][1]) + 2
            tw, thh = it["size"][0] + 4, it["size"][1] + 4
            grid_ = torch.stack([(u + 0.5) / tw * 2 - 1, (v + 0.5) / thh * 2 - 1], -1)[None]
            p = F.grid_sample(it["tex"], grid_, mode="bicubic", padding_mode="zeros",
                              align_corners=False)[0].clamp(0, 1)
            frame[:, y0:y1, x0:x1] = p[:3] + frame[:, y0:y1, x0:x1] * (1 - p[3:4])
        frame = frame * a.dim
        return (frame.clamp(0, 1) * 255 + 0.5).to(torch.uint8).permute(1, 2, 0).contiguous()

    if a.still is not None:
        Image.fromarray(draw(int(a.still * FPS)).cpu().numpy()).save(a.out)
        return
    sound = ["-ss", str(a.start), "-t", str(a.duration), "-i", a.audio] if a.mux else []
    route = ["-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k"] if a.mux else ["-an"]
    enc = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         *sound,
         "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
         "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
         *route, "-c:v", "libx264", "-preset", "fast", "-crf", "17", a.out],
        stdin=subprocess.PIPE)
    for f in range(frames):
        enc.stdin.write(draw(f).cpu().numpy().tobytes())
    enc.stdin.close()
    enc.wait()


if __name__ == "__main__":
    main()
