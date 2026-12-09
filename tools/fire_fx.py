"""Low fire along the bottom of a black frame, and sparks carried off it by the wind.

Built for the dark-background karaoke cuts: the flames are meant to be barely there, a
line of heat under the lyrics, not a wall of fire. Everything is computed on the GPU.

The flame is the usual noise-field fire, done carefully:

    heat      fractal noise scrolling upward, stretched tall so it breaks into tongues,
              warped by a second, slower noise so the tongues curl instead of sliding,
              minus height - whatever is left above zero burns
    colour    heat through a black-body ramp: black, deep red, orange, yellow. White is
              kept out on purpose; a hot white base reads as a gas burner
    bloom     a wide, faint wash of the same light, so the flame lights the dark above it

The music moves it through two envelopes. The lows (kick, bass) set the height and the
brightness of the flames, instantly up and slowly down, the way a fire answers a gust of
air. The onsets throw sparks: a trickle all the time, a burst on every hit that stands
out from its neighbours.

Sparks are particles. Each rises on its own heat, cools, slows and dies; the air moves
them through a curl-noise field, which is divergence-free and so turns into eddies rather
than into streams that converge on a point. A steady breeze carries the whole lot across,
and the lows add a gust on top, so the wind visibly swells on the beat. Each spark is
drawn as a short streak along its last frame of motion - motion blur is most of what
makes a dot read as an ember.
"""
import argparse
import math
import os
import subprocess
import sys

import numpy as np
import torch
import torch.nn.functional as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from neon_fx import spectrogram  # noqa: E402

W, H = 1920, 1080
FPS = 30
N_TEX = 256

PALETTES = {
    # heat 0..1 -> colour. Kept short of white at the top: the hottest part of a wood fire
    # is yellow, and a white base reads as gas.
    "amber": [(0.00, (0.00, 0.00, 0.00)), (0.18, (0.20, 0.01, 0.00)),
              (0.40, (0.70, 0.12, 0.01)), (0.65, (1.00, 0.42, 0.05)),
              (0.85, (1.00, 0.68, 0.18)), (1.00, (1.00, 0.86, 0.45))],
    "red":   [(0.00, (0.00, 0.00, 0.00)), (0.22, (0.16, 0.00, 0.00)),
              (0.50, (0.62, 0.04, 0.01)), (0.75, (0.95, 0.20, 0.03)),
              (1.00, (1.00, 0.50, 0.12))],
}


def lut(name, dev, n=512):
    pts = PALETTES[name]
    xs = np.array([p[0] for p in pts])
    cs = np.array([p[1] for p in pts])
    t = np.linspace(0, 1, n)
    table = np.stack([np.interp(t, xs, cs[:, c]) for c in range(3)], axis=1)
    return torch.tensor(table, dtype=torch.float32, device=dev)


def shade(table, heat):
    idx = (heat.clamp(0, 1) * (table.shape[0] - 1)).long()
    return table[idx]


def periodic_noise(gen, dev, sigma=6.0):
    """Smooth noise that tiles, unit deviation. Filtered in frequency so it wraps exactly."""
    white = torch.randn((N_TEX, N_TEX), generator=gen, device=dev)
    f = torch.fft.fftfreq(N_TEX, device=dev)
    fy, fx = torch.meshgrid(f, f, indexing="ij")
    keep = torch.exp(-2 * math.pi ** 2 * sigma ** 2 * (fx ** 2 + fy ** 2))
    tex = torch.fft.ifft2(torch.fft.fft2(white) * keep).real
    return (tex - tex.mean()) / tex.std()


def sample(tex, u, v):
    """Bilinear lookup with wrap-around, coordinates in texels."""
    x0, y0 = torch.floor(u), torch.floor(v)
    fx, fy = u - x0, v - y0
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    x0, y0 = x0.long() % N_TEX, y0.long() % N_TEX
    x1, y1 = (x0 + 1) % N_TEX, (y0 + 1) % N_TEX
    a, b, c, d = tex[y0, x0], tex[y0, x1], tex[y1, x0], tex[y1, x1]
    return a + (b - a) * fx + (c - a) * fy + (a - b - c + d) * fx * fy


def fbm(tex, u, v, octaves):
    total, amp, norm = 0.0, 1.0, 0.0
    for o in range(octaves):
        total = total + amp * sample(tex, u * 2 ** o + 31.7 * o, v * 2 ** o + 17.3 * o)
        norm += amp
        amp *= 0.5
    return total / norm


def gauss_blur(img, sigma):
    """Separable blur of an (C,h,w) tensor."""
    r = max(1, int(3 * sigma))
    x = torch.arange(-r, r + 1, device=img.device, dtype=torch.float32)
    k = torch.exp(-x ** 2 / (2 * sigma ** 2))
    k = k / k.sum()
    c = img.shape[0]
    img = img[None]
    img = F.conv2d(F.pad(img, (r, r, 0, 0), mode="replicate"), k.view(1, 1, 1, -1).repeat(c, 1, 1, 1), groups=c)
    img = F.conv2d(F.pad(img, (0, 0, r, r), mode="replicate"), k.view(1, 1, -1, 1).repeat(c, 1, 1, 1), groups=c)
    return img[0]


def bloom(img, down, sigma):
    """Wide soft light: shrink, blur, grow back. Cheap at any radius."""
    small = F.avg_pool2d(img[None], down)[0]
    small = gauss_blur(small, sigma)
    return F.interpolate(small[None], size=img.shape[1:], mode="bilinear", align_corners=False)[0]


def envelope(x, attack=1.0, release=0.85):
    out = np.zeros_like(x)
    cur = 0.0
    for i, v in enumerate(x):
        cur = cur + (v - cur) * attack if v > cur else cur * release + v * (1 - release)
        out[i] = cur
    return out


def stretch(x, lo=5, hi=95):
    a, b = np.percentile(x, lo), np.percentile(x, hi)
    return np.clip((x - a) / (b - a + 1e-9), 0.0, 1.0)


class Sparks:
    def __init__(self, n, dev, gen):
        self.n, self.dev, self.gen = n, dev, gen
        z = lambda: torch.zeros(n, device=dev)
        self.x, self.y, self.vx, self.vy = z(), z(), z(), z()
        self.age, self.life = z(), torch.ones(n, device=dev)
        self.alive = torch.zeros(n, dtype=torch.bool, device=dev)
        self.size = z()
        self.seed = z()
        rng = np.random.default_rng(5)
        # Curl field: a handful of plane waves of a stream function. Velocity is its
        # rotated gradient, so the flow has no sources or sinks - only eddies.
        self.waves = []
        for _ in range(5):
            ang = rng.uniform(0, 2 * math.pi)
            lam = rng.uniform(260, 620)
            k = 2 * math.pi / lam
            self.waves.append((k * math.cos(ang), k * math.sin(ang),
                               rng.uniform(0.2, 0.7), rng.uniform(0, 2 * math.pi), 1.0 / k))
        # Flutter: the same kind of field at a tenth of the scale and several times the
        # speed. Light ash does not just ride the big eddies, it trembles in every small
        # one; being divergence-free and small, it shakes each spark without moving the
        # cloud as a whole, so the drift still follows the flame's wind.
        self.flutter_waves = []
        for _ in range(6):
            ang = rng.uniform(0, 2 * math.pi)
            lam = rng.uniform(50, 130)
            k = 2 * math.pi / lam
            self.flutter_waves.append((k * math.cos(ang), k * math.sin(ang),
                                       rng.uniform(3.0, 7.0), rng.uniform(0, 2 * math.pi), 1.0 / k))
        self.buoy, self.life_scale, self.flutter, self.jitter = 90.0, 1.0, 0.0, 1.0

    def rand(self, m):
        return torch.rand(m, generator=self.gen, device=self.dev)

    def spawn(self, m, source, top, lift, sizing=1.0, launch=1.0, spread=40.0, lift_px=0.0):
        """Throw m sparks out of the flame itself.

        `source` is the flame's heat this frame; a spark is born where it is drawn from,
        weighted to the hot upper half of the tongues, so sparks visibly leave the tips
        and the burst lands where the flame has just jumped.
        """
        if m <= 0:
            return
        free = torch.nonzero(~self.alive).flatten()[:m]
        m = len(free)
        if m == 0:
            return
        weight = source.flatten()
        if float(weight.sum()) <= 0:
            return
        pick = torch.multinomial(weight, m, replacement=True, generator=self.gen)
        self.x[free] = (pick % W).float() + self.rand(m) - 0.5
        self.y[free] = (pick // W).float() + top + self.rand(m) - 0.5 - lift_px * (0.5 + self.rand(m))
        # Launched up out of the tongue; the wind only takes over later. Too fast and too
        # straight reads as a shot from a cannon, so both are knobs: `launch` scales the
        # speed, `spread` is the sideways scatter at birth.
        self.vx[free] = (self.rand(m) - 0.5) * spread
        self.vy[free] = -(160 + self.rand(m) * 220) * lift * launch
        self.age[free] = 0.0
        self.life[free] = (1.0 + self.rand(m) * 2.8) * self.life_scale
        self.size[free] = (0.6 + self.rand(m) ** 3 * 1.8) * sizing
        self.seed[free] = self.rand(m) * 100
        self.alive[free] = True

    def step(self, t, dt, wind, swirl, climb=0.5, drag=1.6):
        x, y = self.x, self.y
        fx = torch.zeros_like(x)
        fy = torch.zeros_like(x)
        for kx, ky, w, p, amp in self.waves:
            c = torch.cos(kx * x + ky * y + w * t + p) * amp
            fx += ky * c          # d(psi)/dy
            fy -= kx * c          # -d(psi)/dx
        speed = 70.0 * swirl
        if self.flutter > 0:
            for kx, ky, w, p, amp in self.flutter_waves:
                c = torch.cos(kx * x + ky * y + w * t + p) * amp * (self.flutter / 70.0 / swirl
                                                                   if swirl > 0 else 0.0)
                fx += ky * c
                fy -= kx * c
        heat = (1.0 - self.age / self.life).clamp(0, 1)
        # A fresh spark flies on its own launch; the air gets hold of it gradually over
        # `climb` seconds, so the path is a straight rise that bends into the eddies.
        air = ((self.age - 0.1) / climb).clamp(0, 1)
        air = air * air * (3 - 2 * air)
        tx = (wind + fx * speed) * air
        # Buoyancy fades as it cools. Heavy embers (the default) lose it in proportion;
        # light ash keeps most of it to the end (square root), so it goes on climbing.
        lift_left = heat if self.buoy <= 90.0 else heat.sqrt()
        ty = -self.buoy * lift_left + fy * speed * air
        k = min(1.0, drag * dt) * (0.15 + 0.85 * air)
        jit = (0.2 + 0.8 * air) * 30 * dt * 10 * self.jitter
        self.vx += (tx - self.vx) * k + (self.rand(self.n) - 0.5) * jit
        self.vy += (ty - self.vy) * k + (self.rand(self.n) - 0.5) * jit
        self.x = x + self.vx * dt
        self.y = y + self.vy * dt
        self.age += dt
        self.alive &= (self.age < self.life) & (self.y > -40) & (self.x > -260) & (self.x < W + 260)

    def draw(self, buf, table, dt, t, brightness, trail=1.4):
        idx = torch.nonzero(self.alive).flatten()
        if len(idx) == 0:
            return
        x, y = self.x[idx], self.y[idx]
        vx, vy = self.vx[idx], self.vy[idx]
        heat = (1.0 - self.age[idx] / self.life[idx]).clamp(0, 1)
        flick = 0.65 + 0.35 * torch.sin(self.seed[idx] + t * (9 + self.seed[idx] % 7))
        # fade in over the first tenth of a second, so sparks do not pop into being
        born = (self.age[idx] / 0.12).clamp(0, 1)
        lum = (heat ** 1.4) * flick * born * self.size[idx] * brightness
        col = shade(table, 0.55 + 0.45 * heat) * lum[:, None]
        # The streak is `trail` frames of motion long. Samples are spaced as densely
        # whatever the length, so a longer streak stays a 1-px line at the same brightness
        # instead of thinning out into dots or being blurred into an oval; and it fades
        # toward the tail, so it has a head.
        steps = max(14, int(round(14 * trail / 1.4)))
        flat = buf.view(3, -1)
        for s in range(steps):
            f = s / steps
            px = x - vx * dt * f * trail
            py = y - vy * dt * f * trail
            fade = 1.0 - 0.6 * f
            x0, y0 = torch.floor(px), torch.floor(py)
            ax, ay = px - x0, py - y0
            x0, y0 = x0.long(), y0.long()
            for ox, oy, wgt in ((0, 0, (1 - ax) * (1 - ay)), (1, 0, ax * (1 - ay)),
                                (0, 1, (1 - ax) * ay), (1, 1, ax * ay)):
                xi, yi = x0 + ox, y0 + oy
                ok = (xi >= 0) & (xi < W) & (yi >= 0) & (yi < H)
                lin = (yi * W + xi)[ok]
                val = (col[ok] * (wgt[ok] * fade * 3.0 / 14)[:, None]).T
                for c in range(3):
                    flat[c].index_add_(0, lin, val[c])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--duration", type=float, default=16.0)
    ap.add_argument("--height", type=float, default=130, help="flame height, px, at rest")
    ap.add_argument("--pump", type=float, default=0.6, help="how much the lows add to the height")
    ap.add_argument("--gain", type=float, default=0.55, help="flame brightness")
    ap.add_argument("--tongue", type=float, default=80, help="width of a tongue, px")
    ap.add_argument("--rise", type=float, default=260, help="how fast the flame climbs, px/s")
    ap.add_argument("--palette", choices=PALETTES, default="amber")
    ap.add_argument("--sparks", type=float, default=10, help="sparks per second, always")
    ap.add_argument("--burst", type=float, default=40, help="sparks thrown on a strong hit")
    ap.add_argument("--spark-gain", type=float, default=5.0)
    ap.add_argument("--spark-size", type=float, default=1.0, help="brightness/size scale of a spark")
    ap.add_argument("--spark-thick", type=float, default=0.0,
                    help="blur radius, px, that fattens each spark beyond a hairline")
    ap.add_argument("--kick", type=float, default=0.04,
                    help="how big a leap of the flame throws a burst; lower = more bursts")
    ap.add_argument("--climb", type=float, default=0.5,
                    help="seconds a spark rises straight before the wind takes it")
    ap.add_argument("--trail", type=float, default=1.4,
                    help="length of a spark's streak, in frames of its motion")
    ap.add_argument("--launch", type=float, default=1.0, help="spark launch speed, scale")
    ap.add_argument("--spread", type=float, default=40.0,
                    help="sideways scatter of a spark at birth, px/s")
    ap.add_argument("--cover", type=float, default=1.0,
                    help="share of the bottom edge that burns; below 1 the wall breaks "
                         "into separate fires")
    ap.add_argument("--roam", type=float, default=0.0,
                    help="fires travel along the bottom at this share of the wind speed")
    ap.add_argument("--morph", type=float, default=0.0,
                    help="how fast the fires change shape, appear and die, texels/s")
    ap.add_argument("--clump", type=float, default=300.0, help="typical width of one fire, px")
    ap.add_argument("--gusty", type=float, default=0.0,
                    help="share of flame leaps that start a gust of wind; 0 keeps the "
                         "smooth bass-driven breeze")
    ap.add_argument("--ease", type=float, default=1.0,
                    help="how slowly gusts build and fade and the flame follows; 2 = twice as soft")
    ap.add_argument("--above", type=float, default=0.0,
                    help="sparks are born this many px (on average) above the tip")
    ap.add_argument("--hide", type=float, default=0.0,
                    help="how much the flame hides sparks in front of it; 1 = fully")
    ap.add_argument("--buoy", type=float, default=90.0,
                    help="how hard a spark climbs, px/s; above 90 it also keeps climbing as "
                         "it cools - light ash rather than heavy embers")
    ap.add_argument("--spark-life", type=float, default=1.0, help="spark lifetime, scale")
    ap.add_argument("--jitter", type=float, default=1.0,
                    help="per-frame random kick to each spark; it swings the streak's tail, "
                         "so long trails want it low")
    ap.add_argument("--flutter", type=float, default=0.0,
                    help="fast small-scale trembling of each spark, px/s")
    ap.add_argument("--react", type=float, default=1.0,
                    help="how strongly the flame follows the music; 0.5 = half the swing")
    ap.add_argument("--settle", type=float, default=0.0,
                    help="seconds over which the flame eases into a change in the music")
    ap.add_argument("--tips", action="store_true",
                    help="sparks are born on the upper edge of each tongue, not inside it")
    ap.add_argument("--spark-lead", type=float, default=0.0,
                    help="with --one-wind: sparks get the wind this many seconds early, to "
                         "cancel their own drag lag; the run reports the lag that remains")
    ap.add_argument("--one-wind", action="store_true",
                    help="sparks follow exactly the wind the flame follows")
    ap.add_argument("--spark-drag", type=float, default=1.6,
                    help="how quickly a spark takes on the wind's speed, 1/s")
    ap.add_argument("--drift", type=float, default=0.25,
                    help="how fast the flame's texture travels downwind, share of the wind")
    ap.add_argument("--wind", type=float, default=60, help="steady breeze, px/s, + is rightward")
    ap.add_argument("--gust", type=float, default=120, help="breeze added by the lows")
    ap.add_argument("--swirl", type=float, default=1.0, help="strength of the eddies")
    ap.add_argument("--lean", type=float, default=0.4, help="how far the wind bends the flames")
    ap.add_argument("--grain", type=float, default=1.2)
    ap.add_argument("--stills", default="", help="comma-separated seconds: save PNGs, no video")
    args = ap.parse_args()

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    level, onset = spectrogram(args.audio, args.start, args.duration, 64)
    frames = len(level)
    lows = envelope(stretch(level[:, :10].mean(1)), 1.0, 0.82)
    body = envelope(stretch(level.mean(1)), 1.0, 0.93)
    gust = envelope(stretch(level[:, :10].mean(1)), 0.25, 0.97)
    # Bursts are thrown when the flame itself jumps - the same lows envelope that sets its
    # height - so every handful of sparks leaves a tongue that has just leapt, instead of
    # answering some other instrument the fire does not show.
    jump = np.diff(lows, prepend=lows[0])
    hits = ((jump > args.kick) & (jump >= np.concatenate([jump[1:], [0.0]]))
            & (jump >= np.concatenate([[0.0], jump[:-1]])))
    print(f"кадров {frames}, рывков пламени {int(hits.sum())}, счёт на {dev}")

    if args.react != 1.0 or args.settle > 0:
        # A calmer answer to the music. The beats are still found on the raw envelope
        # above, so sparks and gusts keep their timing; what changes is how far and how
        # fast the flame moves with it. `--settle` glides the envelopes (two one-pole
        # stages, seconds), so the flame swells into a hit instead of jumping on it;
        # `--react` scales the swing around its own average, so loud and quiet parts
        # differ less.
        def calm(x):
            x = np.array(x, dtype=float)
            if args.settle > 0:
                g = 1.0 - math.exp(-1.0 / (args.settle * FPS))
                for _ in range(2):
                    cur = x[0]
                    for i in range(len(x)):
                        cur += (x[i] - cur) * g
                        x[i] = cur
            m = x.mean()
            return m + args.react * (x - m)

        lows, body = calm(lows), calm(body)

    if args.gusty > 0:
        # Gusty air instead of a breeze that swells with the bass: separate gusts launched
        # on some of the flame's own leaps, varying in strength and length, with calm in
        # between. The first version rose in a sixth of a second and fell on a clean
        # exponential, every gust the same curve: it read as a machine switching on. Air
        # does not do that. So a gust swells over a third to two thirds of a second, eases
        # off over one to two, overlapping gusts add up and saturate instead of one
        # replacing the other, and the whole thing is roughened by turbulence - a few
        # incommensurate slow wobbles, so no two moments of a gust are alike.
        grng = np.random.default_rng(17)
        blow = np.zeros(frames)
        n_gusts = 0
        for i in np.nonzero(hits)[0]:
            if grng.random() >= args.gusty:
                continue
            n_gusts += 1
            amp = 0.4 + 0.6 * grng.random()
            attack = (0.3 + 0.4 * grng.random()) * FPS * args.ease
            tau = (0.7 + 0.9 * grng.random()) * FPS * args.ease
            k = np.arange(frames - i, dtype=float)
            a = np.clip(k / attack, 0, 1)
            swell = a * a * (3 - 2 * a)
            shape = np.where(k < attack, swell, np.exp(-(np.maximum(k - attack, 0) / tau) ** 1.3))
            blow[i:] += amp * shape
        blow = 1.0 - np.exp(-1.3 * blow)            # overlapping gusts saturate
        tt = np.arange(frames) / FPS
        # Slower and gentler as the gusts are eased, or the wobble alone reads as jerks.
        f = 1.0 / args.ease
        turb = f * (0.10 * np.sin(2 * np.pi * 1.7 * f * tt + 0.4)
                    + 0.07 * np.sin(2 * np.pi * 2.9 * f * tt + 2.1)
                    + 0.05 * np.sin(2 * np.pi * 4.3 * f * tt + 4.0))
        gust = np.clip(blow * (1.0 + 2.0 * turb) + 0.08 * gust, 0, 1.2)
        print(f"порывов {n_gusts}")

    # Even between gusts the air breathes: the steady breeze wanders by about a third,
    # slowly, so a calm is never a dead stop.
    tt = np.arange(frames) / FPS
    breathe = 1.0 + 0.3 * (0.6 * np.sin(2 * np.pi * 0.23 * tt + 1.0) + 0.4 * np.sin(2 * np.pi * 0.41 * tt))
    wind_arr = args.wind * breathe + args.gust * gust
    # A flame has inertia: it follows the air a beat late and settles back rather than
    # snapping upright. The lag is two one-pole stages, not one: a single stage still
    # starts moving at full rate the instant the wind changes, and that corner shows as a
    # twitch at the start of every gust; two stages start from rest. Flame ~0.3 s x ease,
    # sparks a lighter ~0.1 s x ease on top of their own drag.
    def ease_in(x, seconds):
        g = 1.0 - math.exp(-1.0 / max(seconds * FPS, 1e-3))
        out = np.array(x, dtype=float)
        for _ in range(2):
            cur = out[0]
            for i in range(len(out)):
                cur += (out[i] - cur) * g
                out[i] = cur
        return out

    flame_wind = ease_in(wind_arr, 0.3 * args.ease)
    wind_arr = ease_in(wind_arr, 0.1 * args.ease)
    if args.one_wind:
        # One air for both. Separately eased, the sparks swung ~0.5 s before the flame
        # and their own drag smeared them later again, so the two looked like different
        # weather. Now the sparks read the flame's own wind curve, and a stiffer drag
        # (`--spark-drag`) lets them actually keep step with it.
        wind_arr = flame_wind
        if args.spark_lead > 0:
            # A spark only reaches the wind's speed some time after the wind changes - its
            # own drag - so even on the same curve the sparks drifted a fifth of a second
            # behind the flame. Hand them the curve that much early and the lag cancels.
            n = int(round(args.spark_lead * FPS))
            wind_arr = np.concatenate([flame_wind[n:], np.full(n, flame_wind[-1])])
    jerk = np.abs(np.diff(flame_wind, 2)).max() * FPS * FPS
    print(f"ветер у пламени: {flame_wind.min():.0f}..{flame_wind.max():.0f} px/s, "
          f"среднее {flame_wind.mean():.0f}, макс. рывок {jerk:.0f} px/s²")

    gen = torch.Generator(device=dev).manual_seed(7)
    tex = periodic_noise(gen, dev)
    warp_tex = periodic_noise(gen, dev, sigma=10.0)
    table = lut(args.palette, dev)
    from statistics import NormalDist
    cut = NormalDist().inv_cdf(1.0 - min(max(args.cover, 0.01), 0.99))

    top = int(max(0, H - args.height * (1 + args.pump) * 1.8))
    rows = H - top
    yy, xx = torch.meshgrid(torch.arange(top, H, device=dev, dtype=torch.float32),
                            torch.arange(W, device=dev, dtype=torch.float32), indexing="ij")
    yb = (H - 1) - yy                   # height above the bottom edge
    tex_per_px_x = 18.0 / args.tongue
    tex_per_px_y = 18.0 / (args.tongue * 2.6)

    sparks = Sparks(6000, dev, gen)
    sparks.buoy, sparks.life_scale, sparks.flutter = args.buoy, args.spark_life, args.flutter
    sparks.jitter = args.jitter
    rng = np.random.default_rng(3)
    stills = [float(s) for s in args.stills.split(",") if s]
    want = {int(round(s * FPS)): s for s in stills}

    enc = None
    if not stills:
        enc = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
             "-ss", str(args.start), "-t", str(args.duration), "-i", args.audio,
             "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", args.out],
            stdin=subprocess.PIPE)

    dt = 1.0 / FPS
    phase = 0.0
    wind_phase = 0.0
    roam_x = 0.0
    drift_log = []
    canvas = torch.zeros((3, H, W), device=dev)
    for i in range(frames):
        t = i * dt
        lo, en = float(lows[i]), float(body[i])
        wind = float(wind_arr[i])
        fwind = float(flame_wind[i])
        phase += args.rise * (0.7 + 0.6 * en) * dt

        # ---- flame
        height = args.height * (1 + args.pump * lo)
        # The wind bends the whole flame, not just its texture: every row is sampled from
        # a point upwind of itself, by an amount that grows with height, so a fire leans
        # over as one body - base planted, tips carried - and swings further on a gust.
        # On top of that the texture travels downwind with the air, so the tongues move
        # through the lean rather than standing in it like a painted slant. Both use the
        # same wind as the sparks, so flame and sparks are visibly in one draught.
        wind_phase += fwind * dt
        roam_x += args.roam * fwind * dt
        rel = (yb / height).clamp(0, 2.5)
        shear = args.lean * fwind * 0.45 * rel ** 1.5
        xs = xx - shear
        col_h = height * (0.65 + 0.7 * (0.5 + 0.5 * sample(warp_tex, xs * 0.012 + t * 0.4,
                                                              torch.full_like(xs, 91.0))).clamp(0, 1))
        mask = None
        if args.cover < 1.0:
            # Separate fires instead of a wall: a slow 1-D noise along the bottom edge,
            # cut at the level that leaves `cover` of the width burning. Height and heat
            # both follow it, so each fire is tallest in its middle and dies out at its
            # sides, and the gaps between them stay black down to the frame edge.
            # The fires are not tied to places: they travel along the bottom with the
            # wind (`--roam`, a share of its speed) and change as they go - the second
            # coordinate walks through the noise (`--morph`), so a fire swells, splits,
            # dies down and a new one catches somewhere else.
            c = sample(warp_tex, (xs - roam_x) * (25.0 / args.clump) + t * 0.08,
                       torch.full_like(xs, 213.0 + t * args.morph))
            # The cut is re-taken every frame from the bottom row itself, so exactly
            # `cover` of the width is burning whatever stretch of noise the fires have
            # wandered into. A fixed cut let the amount of fire drift with the noise:
            # with --morph on, a 16-second clip ended with one fire left in a corner.
            frame_cut = torch.quantile(c[-1], 1.0 - min(max(args.cover, 0.01), 0.99))
            mask = ((c - frame_cut) / 0.7).clamp(0, 1)
            mask = mask * mask * (3 - 2 * mask)
            col_h = col_h * (0.3 + 0.7 * mask)
        hn = yb / col_h
        # The drift is uniform with height on purpose: weighted by height it would shear
        # the texture a little more every frame, and within seconds the flame would smear
        # into horizontal streaks. Height-dependent bending is the shear's job alone.
        u = (xs - args.lean * wind_phase * args.drift) * tex_per_px_x
        v = (yb - phase) * tex_per_px_y
        wu = fbm(warp_tex, u * 0.5 + t * 0.15, v * 0.5, 2)
        wv = fbm(warp_tex, u * 0.5 + 53.0, v * 0.5 - t * 0.2, 2)
        n = fbm(tex, u + 1.6 * wu, v + 1.2 * wv, 5)
        n01 = (0.5 + 0.32 * n).clamp(0, 1)
        heat = (n01 * 1.25 - hn * 0.85).clamp(0, 1)
        heat = heat * (1 - hn * 0.35).clamp(0, 1)
        if mask is not None:
            heat = heat * mask ** 0.6
        flame = shade(table, heat * (0.75 + 0.35 * lo)).permute(2, 0, 1) * args.gain * (0.75 + 0.45 * en)

        canvas.zero_()
        canvas[:, top:, :] += flame
        canvas[:, top:, :] += bloom(flame, 8, 3.0) * 0.6

        # ---- sparks
        m = rng.poisson(args.sparks * dt * (0.4 + 1.2 * en))
        if hits[i]:
            m += rng.poisson(args.burst * min(1.5, 0.4 + 3.0 * float(jump[i]) * args.react))
        if args.tips:
            # Born on the very tips. A tip is where visible flame ends going up: lit here,
            # dark a dozen pixels higher. That finds the upper edge of every tongue,
            # wherever the wind has bent it, and weighting by height keeps it to the
            # points of the tongues rather than the low shoulders between them.
            lit = ((heat - 0.12) / 0.3).clamp(0, 1)
            above = F.pad(lit, (0, 0, 12, 0))[:-12, :]
            source = lit * (1 - above) * (hn.clamp(0, 1.2) ** 2)
        else:
            # Born high up the tongues: hot, and high up its own tongue.
            source = (heat ** 2) * (hn.clamp(0, 1) ** 1.5)
        sparks.spawn(int(m), source, top, 0.8 + 0.6 * lo, args.spark_size,
                     args.launch, args.spread, args.above)
        sparks.step(t, dt, wind, args.swirl * (0.6 + 0.8 * float(gust[i])), args.climb,
                    args.spark_drag)
        flying = sparks.alive & (sparks.age > args.climb + 0.2)
        drift_log.append(float(sparks.vx[flying].mean()) if bool(flying.any()) else float("nan"))
        sbuf = torch.zeros((3, H, W), device=dev)
        sparks.draw(sbuf, table, dt, t, args.spark_gain, args.trail)
        if args.spark_thick > 0:
            # A hairline core inside a fatter body: the sharp streak stays, the blur gives
            # it width, and the clamp at the end turns the overlap into a solid ember.
            sbuf = sbuf * 0.6 + gauss_blur(sbuf, args.spark_thick) * (1.5 + 2.0 * args.spark_thick)
        if args.hide > 0:
            # A spark in front of the flame is lost in it: a dim ember against bright fire
            # has no contrast. So the flame's own brightness masks the sparks out, glow
            # included, and they are seen only once they clear the fire.
            lum = flame.max(0).values / max(args.gain, 1e-3)
            veil = (1 - args.hide * (lum / 0.35).clamp(0, 1))
            sbuf[:, top:, :] *= veil
        canvas += sbuf + bloom(sbuf, 4, 2.0) * 3.0

        noise = torch.rand((3, H, W), generator=gen, device=dev) * (args.grain / 255.0)
        out = ((canvas + noise).clamp(0, 1) * 255).to(torch.uint8).permute(1, 2, 0).contiguous()
        if enc:
            enc.stdin.write(out.cpu().numpy().tobytes())
        elif i in want:
            path = f"{args.out}_{want[i]:05.2f}.png"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
                            "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-i", "-", path],
                           input=out.cpu().numpy().tobytes(), check=True)
            print("кадр:", path)
            if i >= max(want):
                break
    d = np.array(drift_log)
    ok = ~np.isnan(d)
    if ok.sum() > FPS * 3:
        fw = flame_wind[:len(d)]
        best = max(range(-20, 21), key=lambda L: np.corrcoef(
            np.roll(d, -L)[ok][30:-30], fw[ok][30:-30])[0, 1])
        r = np.corrcoef(d[ok], fw[ok])[0, 1]
        print(f"снос искр vs наклон пламени: корреляция {r:.2f}, "
              f"искры отстают на {best / FPS * 1000:.0f} мс")
    if enc:
        enc.stdin.close()
        enc.wait()
        print("собрано:", args.out)


if __name__ == "__main__":
    main()
