"""A black Chevelle on a two-lane desert highway, and the song's own progress bar.

The strip lives in the bottom quarter of the frame and is authored the way a Megadrive
would have held it: 240 pixels wide, 34 tall, scaled by exactly eight to reach 1920x272.
Eight is an integer, so no pixel is ever resampled. Every colour is quantised to the
console's 9-bit ladder, three bits a channel, eight rungs - that ladder is most of why
the palette reads as hardware rather than as a filter.

Position and motion are deliberately separate things here.

    A progress bar wants the car's absolute position to mean something - rear bumper at
    the left edge when the song starts, nose at the right edge when it ends. Over five
    minutes that is well under a pixel a second. A car crawling at that rate with its
    wheels locked looks broken, not slow.

    So the car creeps across the frame at the rate the song advances, while the road
    runs past underneath at driving speed and the wheels turn at whatever rate that
    implies. The scroll sells the drive; the creep is the bar. The near kerb line does
    not scroll, which leaves one fixed rule against which the creep can be read.

    `--scroll 0` pins the road instead. Then the wheels lock too, because a spinning
    wheel over stationary tarmac is a burnout, and that reads as a bug.

Wheel spin is derived from the scroll, not chosen separately: the tyre has a known
circumference in pixels, so the ground travelling under it fixes how far it has turned.

Painting a black car on a black background is the other problem this file solves. The
layer is screened on, so anything at true black is simply not there. The body is drawn
one rung up from black and carries all its shape in what sits on top of it: an ink
outline, a lit top edge along roof and bonnet, a specular streak down the flank, and
chrome at the bumpers and wheels. Take those away and the car disappears into the frame.

The car is a 1970 Chevelle SS traced from a reference sprite: a short roof set behind
the middle of the car, a C-pillar that falls fast into a short deck, a lip kicked up at
the tail, a bonnet longer than the deck and a row lower than it, and wheels more than
half the car's height. Those five proportions are what make it that car; everything
else is trim.

The output is a silent full-frame video on black, which is the shape `build_final.py`
wants for `--fx`. Pass `--fx-under` when building: lyrics reaching down into the bottom
quarter then draw over the car instead of under it.
"""
import argparse
import math
import os
import subprocess

import numpy as np
from PIL import Image, ImageDraw

W, H = 1920, 1080
FPS = 30
SCALE = 8                       # 1920 / 240 exactly
NW, NH = W // SCALE, 36         # the strip as native pixels: 240 x 36
STRIP_Y = H - NH * SCALE        # 792: the strip takes a little more than a quarter
FH = H // SCALE                 # 135: the whole frame in native rows - the sky is drawn too
STRIP_TOP = FH - NH             # 99: where the strip starts inside the full frame

# Where the world sits inside those 34 rows. Two lanes, and the car takes the near one.
HORIZON = 17                    # dunes and cacti stand here, on the far sand
ASPHALT_TOP = 19                # far kerb line
CENTRE_ROW = 24                 # the dashed line, one row
ASPHALT_BOT = 30                # near kerb line
CAR_GROUND = 27                 # tyres in the middle of the near lane
FOREGROUND = 32                 # near dunes rise from here to the bottom edge

LADDER = (0, 36, 73, 109, 146, 182, 219, 255)


def md(r, g, b):
    """Quantise to the Megadrive 9-bit ladder."""
    return tuple(LADDER[int(round(v / 255 * 7))] for v in (r, g, b)) + (255,)


# The car. Black here means one rung above black plus everything that sits on it.
INK = md(0, 0, 0)
BODY_C = md(40, 40, 45)
BODY_HI = md(105, 105, 115)     # lit top edge: roof, bonnet, deck
BODY_SHEEN = md(180, 185, 195)  # the specular streak down the flank
CHROME = md(225, 230, 235)
CHROME_DK = md(140, 150, 160)
GLASS = md(95, 120, 140)
GLASS_HI = md(170, 200, 220)
RED = md(255, 40, 40)
AMBER = md(255, 220, 120)

CACTUS = md(60, 150, 80)
CACTUS_DK = md(25, 100, 55)
CACTUS_LT = md(120, 195, 105)
SPINE = md(210, 230, 170)

SAND = md(220, 185, 115)
SAND_DK = md(180, 145, 80)
SAND_LT = md(245, 215, 155)
DUNE = md(120, 95, 60)
DUNE_LT = md(165, 130, 85)
NEAR_DUNE = md(150, 115, 70)
NEAR_DUNE_LT = md(200, 160, 100)
# These two have to land on different rungs of the ladder or the lanes merge: the
# obvious-looking 80 and 60 both quantise to 73 and the road comes out one flat band.
ROAD = md(100, 100, 105)
ROAD_DK = md(45, 45, 50)
KERB = md(235, 235, 225)
LINE = md(240, 200, 70)
DUSK = md(70, 40, 60)
STONE = md(120, 100, 80)

# The day, as a fraction of the song. Each key is (top of sky, sky at the horizon,
# light on the scene as RGB multipliers). Dawn at the first note, sunset as the car
# leaves, dusk at the last. Between keys everything is lerped, then the whole frame
# is snapped to the ladder - which is why the sky bands the way a console sky did.
DAY = [
    (0.00, (28, 18, 48),   (214, 96, 120),  (0.55, 0.45, 0.62)),
    (0.12, (60, 80, 150),  (240, 190, 150), (0.92, 0.82, 0.78)),
    (0.45, (70, 130, 210), (190, 220, 240), (1.00, 1.00, 1.00)),
    (0.70, (70, 100, 170), (220, 190, 140), (1.00, 0.95, 0.85)),
    (0.88, (60, 30, 80),   (240, 130, 50),  (0.95, 0.72, 0.55)),
    (0.96, (30, 12, 40),   (236, 100, 40),  (0.70, 0.45, 0.40)),
    (0.985, (6, 3, 12),    (50, 16, 24),    (0.22, 0.18, 0.30)),
    (1.00, (0, 0, 0),      (0, 0, 0),       (0.06, 0.06, 0.08)),
]
SUN_RISE_X, SUN_SET_X = 22, 218          # where the sun comes up and goes down
SKY_BANDS = 5                            # steps in the lower-half gradient
SUN_END = 0.96                           # fraction of the song at which it is down
LIGHTS_ON = 0.905                        # headlamps from 4:39, sun on the horizon


def lerp_keys(f):
    """Sky top, sky horizon and scene light at song fraction f."""
    f = min(max(f, 0.0), 1.0)
    for (f0, t0, h0, l0), (f1, t1, h1, l1) in zip(DAY, DAY[1:]):
        if f <= f1:
            k = (f - f0) / (f1 - f0)
            mix = lambda a, b: tuple(a[i] + (b[i] - a[i]) * k for i in range(3))
            return mix(t0, t1), mix(h0, h1), mix(l0, l1)
    return DAY[-1][1:]


def sun_at(f):
    """Sun centre in native full-frame pixels and its elevation 0..1; None when down."""
    if f > SUN_END:
        return None
    k = f / SUN_END
    e = math.sin(math.pi * k)
    x = SUN_RISE_X + (SUN_SET_X - SUN_RISE_X) * k
    horizon = STRIP_TOP + HORIZON
    y = horizon + 1 - e * (horizon - 12)
    return x, y, e


# Ordered dither for the sky. Eight rungs a channel band a gradient into stripes
# forty pixels tall; a 4x4 Bayer threshold pushes each pixel up or down half a rung
# before the snap, which is how the console's own skies were smoothed.
BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]],
                  dtype=float) / 16.0 - 0.5) * 22.0


def dither(img):
    tile = np.tile(BAYER, (img.shape[0] // 4 + 1, img.shape[1] // 4 + 1))
    return img + tile[: img.shape[0], : img.shape[1], None]


def sky(f):
    """The whole frame's sky as float RGB, with the sun and its glow drawn in."""
    top, hor, _ = lerp_keys(f)
    horizon = STRIP_TOP + HORIZON
    # The upper half of the frame is one flat colour - that is where the words sit,
    # and every band behind them is a stripe through a letter. The gradient lives
    # in the lower half only, in SKY_BANDS steps down to the horizon colour.
    flat = FH // 2
    rows = np.arange(FH, dtype=float)
    k = np.clip((rows - flat) / (horizon - flat), 0, 1)
    k[rows < flat] = 0.0
    k = k[:, None, None]
    img = np.array(top)[None, None, :] * (1 - k) + np.array(hor)[None, None, :] * k
    img = np.repeat(img, NW, axis=1)
    sun = sun_at(f)
    if sun:
        sx, sy, e = sun
        yy, xx = np.mgrid[:FH, :NW]
        d = np.sqrt((xx - sx) ** 2 + (yy - sy) ** 2)
        # Glow: warm near the horizon, white overhead, and wider when low.
        glow = np.clip(1 - d / (34 - 14 * e), 0, 1) ** 2
        gc = np.array([255, 150 + 90 * e, 60 + 160 * e])
        img = img + glow[..., None] * gc[None, None, :] * 0.55
        r = 5 - 1.5 * e
        img[d <= r] = [255, 200 + 55 * e, 90 + 150 * e]
    return np.clip(img, 0, 255)

CAR_REF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sprites",
                       "chevelle_ref.png")
CAR_W = 46                      # native width the reference is shrunk to
START_X = 14                    # room behind the car at the start for the exhaust to show
SPIN_PHASES = 12                # wheel positions pre-rendered from the reference


def quantise(arr):
    """Snap an RGB array onto the ladder, nearest rung per channel."""
    rungs = np.array(LADDER, dtype=float)
    idx = np.abs(arr[..., None] - rungs).argmin(-1)
    return rungs[idx].astype(np.uint8)


def cut_out(src):
    """Alpha mask of the car, and the two wheels as (cx, cy, r) in source pixels.

    Growing outward from the garage does not work: the garage is grey, the tyres are
    grey, the shadow under the car is grey, and at any tolerance loose enough to cross
    the floor the fill walks in through the rubber. Growing outward from the paint does.
    The blue is unmistakable, the reference is pixel art with an ink outline, and a
    neighbour tolerance of 12 crosses every gradient inside the body while stopping
    dead at that outline - bumpers and grille included, since they share it. Wheels are
    then added as discs around the chrome, because the rubber is the one part of the
    car the paint never touches.
    """
    from scipy import ndimage

    a = np.asarray(src.convert("RGB")).astype(int)
    hsv = np.asarray(src.convert("HSV")).astype(float) / 255
    h, w = a.shape[:2]
    blue = (hsv[..., 1] > 0.35) & (hsv[..., 0] > 0.5) & (hsv[..., 0] < 0.75)

    tol = 12
    dx = np.abs(np.diff(a, axis=1)).max(-1)
    dy = np.abs(np.diff(a, axis=0)).max(-1)
    passable = np.ones((h, w), bool)
    passable[:, 1:] &= dx <= tol
    passable[:, :-1] &= dx <= tol
    passable[1:, :] &= dy <= tol
    passable[:-1, :] &= dy <= tol
    labels, _ = ndimage.label(passable)
    seeds = set(np.unique(labels[blue]))
    seeds.discard(0)
    car = np.isin(labels, list(seeds)) | blue

    # Chrome low on the car, one cluster a side: that is a rim. The tyre is a ring
    # just outside it, so the wheel is a disc a quarter wider than the chrome.
    ys, xs = np.nonzero(car)
    # The paint never reaches the rims, so look for them under the body's footprint
    # rather than inside it. The garage is too dark to pass this threshold.
    chrome = (hsv[..., 1] < 0.25) & (hsv[..., 2] > 0.55)
    chrome[: (ys.min() + ys.max()) // 2] = False
    chrome[ys.max() + 40:] = False
    chrome[:, : xs.min()] = False
    chrome[:, xs.max():] = False
    mid = (xs.min() + xs.max()) // 2
    wheels = []
    yy, xx = np.mgrid[:h, :w]
    for lo, hi in ((0, mid), (mid, w)):
        side = chrome.copy()
        side[:, :lo] = False
        side[:, hi:] = False
        lab, n = ndimage.label(side)
        sizes = ndimage.sum(side, lab, range(1, n + 1))
        rim = lab == (1 + int(np.argmax(sizes)))
        ry, rx = np.nonzero(rim)
        cx, cy = rx.mean(), ry.mean()
        r = max(rx.max() - cx, cx - rx.min(), ry.max() - cy, cy - ry.min()) * 1.28
        wheels.append((cx, cy, r))
        car |= (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r

    car = ndimage.binary_fill_holes(car)
    lab, n = ndimage.label(car)
    if n > 1:
        sizes = ndimage.sum(car, lab, range(1, n + 1))
        car = lab == (1 + int(np.argmax(sizes)))
    return car, wheels


def paint_black(src, mask):
    """Blue body to black. Non-blue parts - chrome, glass, rubber - are left alone.

    Black is one rung up from nothing on this ladder, so the body's own shading is
    what has to survive: a blue highlight becomes a grey highlight, a blue shadow
    becomes ink. The curve below is that mapping, tuned so the roof lands on the
    third rung and the flank on the first.
    """
    rgb = np.asarray(src.convert("RGB")).astype(float) / 255
    hsv = np.asarray(src.convert("HSV")).astype(float) / 255
    hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    blue = mask & (sat > 0.3) & (hue > 0.5) & (hue < 0.75)
    # The reference's mid-body blue sits at V=0.69, its highlights above 0.85 and its
    # shadows below 0.5. Those three bands become the three greys a black car has.
    grey = np.select([val < 0.8, val < 0.92], [0.0, 73 / 255], default=109 / 255)
    out = rgb.copy()
    out[blue] = grey[blue][:, None]
    # Everything else - rims, glass, rubber - loses its colour too: the reference's
    # chrome carries a blue cast that reads as paint once the paint itself is black.
    rest = mask & ~blue
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    out[rest] = lum[rest][:, None]
    return (out * 255).astype(np.uint8)


def lit_top_edge(sprite):
    """Lift the topmost opaque pixel of every column one rung: the silhouette's upper
    edge against a black sky, which is what stops a black car vanishing into it."""
    arr = np.array(sprite)
    alpha = arr[..., 3] > 0
    for x in range(arr.shape[1]):
        col = np.nonzero(alpha[:, x])[0]
        if len(col):
            y = col[0]
            arr[y, x, :3] = np.maximum(arr[y, x, :3], 109)
    return Image.fromarray(arr, "RGBA")


def build_car(ref=CAR_REF, width=CAR_W, phases=SPIN_PHASES):
    """The car as `phases` native sprites, one per wheel position.

    Spin is done on the reference at full size - the wheel disc is rotated in place
    and pasted back under a circular mask - and only then shrunk. That is what keeps
    the spokes the reference drew rather than ones invented at native scale.
    """
    src = Image.open(ref).convert("RGBA")
    mask, wheels = cut_out(src)
    rgb = paint_black(src, mask)
    ys, xs = np.nonzero(mask)
    box = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
    base = Image.fromarray(np.dstack([rgb, (mask * 255).astype(np.uint8)]), "RGBA")

    scale = width / (box[2] - box[0])
    height = int(round((box[3] - box[1]) * scale))
    sprites = []
    for k in range(phases):
        frame = base.copy()
        angle = -360.0 * k / phases
        for cx, cy, r in wheels:
            r = int(round(r))
            crop = (int(cx) - r, int(cy) - r, int(cx) + r + 1, int(cy) + r + 1)
            disc = frame.crop(crop).rotate(angle, resample=Image.BICUBIC)
            hole = Image.new("L", disc.size, 0)
            ImageDraw.Draw(hole).ellipse([0, 0, disc.size[0] - 1, disc.size[1] - 1],
                                         fill=255)
            frame.paste(disc, crop[:2], hole)
        small = frame.crop(box).resize((width, height), Image.BOX)
        arr = np.asarray(small)
        alpha = arr[..., 3] > 127
        colour = quantise(arr[..., :3].astype(float))
        colour[~alpha] = 0
        # The reference's floor shadow came through the cut-out under the body. The
        # scene draws its own shadow from the sun, so strip this one: dark pixels in
        # the bottom rows that are not inside a wheel go transparent.
        wheel_px = [((w[0] - box[0]) * scale, (w[1] - box[1]) * scale, w[2] * scale)
                    for w in wheels]
        for y in range(height - 3, height):
            for x in range(width):
                if not alpha[y, x] or colour[y, x].max() > 40:
                    continue
                if any((x - cx) ** 2 + (y - cy) ** 2 <= (r + 0.5) ** 2 for cx, cy, r in wheel_px):
                    continue
                alpha[y, x] = False
                colour[y, x] = 0
        sprites.append(lit_top_edge(Image.fromarray(
            np.dstack([colour, (alpha * 255).astype(np.uint8)]), "RGBA")))
    return sprites, wheels[0][2] * scale


CAR_SPRITES, WHEEL_R = build_car()
CAR_H = CAR_SPRITES[0].size[1]


def car_sprite(turn):
    """The car with its wheels rotated `turn` revolutions."""
    return CAR_SPRITES[int(round(turn * SPIN_PHASES)) % SPIN_PHASES]


def saguaro(d, x, base, height, arms, side=1):
    """One cactus, lit from the side the sun is on (+1 right, -1 left)."""
    lo, hi = (CACTUS_DK, CACTUS_LT) if side > 0 else (CACTUS_LT, CACTUS_DK)
    d.rectangle([x, base - height, x + 2, base], fill=CACTUS)
    d.line([(x, base - height), (x, base)], fill=lo)
    d.line([(x + 2, base - height), (x + 2, base)], fill=hi)
    d.point([(x + 1, base - height)], fill=CACTUS_LT)
    for side, at, rise in arms:
        ax = x - 3 if side < 0 else x + 3
        d.rectangle([min(ax, x), base - at, max(ax + 1, x + 2), base - at + 1],
                    fill=CACTUS)
        d.rectangle([ax, base - at - rise, ax + 1, base - at + 1], fill=CACTUS)
        d.line([(ax, base - at - rise), (ax, base - at)],
               fill=lo if (ax < x) else hi)
    for k in range(2, height, 3):
        d.point([(x + 1, base - k)], fill=SPINE)


def world(width, side=1):
    """The scrolling half of the scene, drawn `width` native pixels wide so it can wrap.
    `side` is where the sun is: the lit face of every dune and cactus follows it."""
    im = Image.new("RGBA", (width, NH), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    rng = np.random.default_rng(70)

    # Dunes: humps, not mesas. Drawn as the top half of an ellipse sitting on the
    # horizon, with a smaller lit hump offset into it for the sunward face.
    x = -15
    while x < width:
        w = int(rng.integers(45, 105))
        h = int(rng.integers(3, 8))
        d.pieslice([x, HORIZON - h, x + w, HORIZON + h], 180, 360, fill=DUNE)
        if side > 0:
            lit = [x + w // 3, HORIZON - h + 2, x + w, HORIZON + h - 2]
        else:
            lit = [x, HORIZON - h + 2, x + w - w // 3, HORIZON + h - 2]
        d.pieslice(lit, 180, 360, fill=DUNE_LT)
        # Gaps as often as overlaps, so the ridge is a horizon and not a brown wall.
        x += w - int(rng.integers(-30, 15))

    # Cacti and stones, sparse on purpose: this is a long empty road, and anything
    # denser turns the strip into wallpaper that competes with the lyrics.
    x = int(rng.integers(8, 45))
    while x < width:
        h = int(rng.integers(7, 13))
        arms = []
        if h > 8:
            arms.append((-1, int(h * 0.45), int(h * 0.30)))
        if h > 10 and rng.random() < 0.6:
            arms.append((1, int(h * 0.60), int(h * 0.25)))
        saguaro(d, x, HORIZON, h, arms, side)
        x += int(rng.integers(70, 135))

    x = int(rng.integers(15, 70))
    while x < width:
        w = int(rng.integers(1, 4))
        row = HORIZON - 1 if rng.random() < 0.5 else NH - 1
        d.rectangle([x, row - 1, x + w, row], fill=STONE)
        d.line([(x, row - 1), (x + w, row - 1)], fill=SAND_LT)
        x += int(rng.integers(50, 110))

    # The centre line between the lanes, dashed, one row - paint, not brickwork.
    for sx in range(0, width, 20):
        d.rectangle([sx, CENTRE_ROW, sx + 6, CENTRE_ROW], fill=LINE)
    return im


def foreground(width, side=1):
    """The near dunes below the road. Scrolled faster than the far ones: parallax is
    what puts the road between two banks of sand rather than on top of a picture."""
    im = Image.new("RGBA", (width, NH), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    rng = np.random.default_rng(31)
    x = -30
    while x < width:
        w = int(rng.integers(50, 120))
        # Every fourth dune or so stands tall enough to lap over the near kerb and
        # clip the tyres - the one cue that the road runs between the banks.
        # The hump peaks at NH + 2 - 2h: h=4 reaches row 30, the kerb; h=5 row 28, the
        # near lane, just enough to clip the tyres.
        h = int(rng.integers(4, 6)) if rng.random() < 0.28 else int(rng.integers(2, 4))
        top = NH + 2 - h
        d.pieslice([x, top - h, x + w, top + h], 180, 360, fill=SAND_DK)
        if side > 0:
            lit = [x + w // 4, top - h + 2, x + w - w // 6, top + h - 2]
        else:
            lit = [x + w // 6, top - h + 2, x + w - w // 4, top + h - 2]
        d.pieslice(lit, 180, 360, fill=SAND)
        x += w - int(rng.integers(-25, 15))
    return im


def ground():
    """The half of the scene that never scrolls: sky, sand, both lanes, both kerbs."""
    im = Image.new("RGBA", (NW, NH), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    d.rectangle([0, HORIZON, NW, ASPHALT_TOP - 1], fill=SAND)
    d.line([(0, HORIZON), (NW, HORIZON)], fill=SAND_LT)
    d.rectangle([0, ASPHALT_TOP, NW, ASPHALT_BOT], fill=ROAD)
    d.line([(0, ASPHALT_TOP), (NW, ASPHALT_TOP)], fill=KERB)      # far edge
    d.line([(0, ASPHALT_BOT), (NW, ASPHALT_BOT)], fill=KERB)      # near edge, the fixed rule
    d.rectangle([0, ASPHALT_BOT + 1, NW, NH], fill=SAND_DK)
    d.rectangle([0, FOREGROUND, NW, NH], fill=NEAR_DUNE)


    return im


class Motion:
    """How far the road has travelled by time t, with the launch built in.

    The car does not start already at speed. It sits while the engine is blipped - the
    track itself opens with the revs, so the picture answers them: the body shudders
    and the exhaust puffs on each blip - and then it pulls away and comes up to speed
    over a few seconds. Distance is the integral of that speed curve, and the wheels
    turn from the distance, so nothing is animated that the road does not agree with.
    """

    def __init__(self, speed, rev_from, rev_to, launch, accel, exit_at, duration):
        self.speed, self.launch, self.accel = speed, launch, accel
        self.rev_from, self.rev_to = rev_from, rev_to
        self.exit_at, self.duration = exit_at, duration
        # One puff every 0.3 s for as long as the engine is heard.
        self.blips = list(np.arange(rev_from, rev_to, 0.3)) if rev_to > rev_from else []

    def revving(self, t):
        return self.rev_from <= t < self.rev_to

    def car_x(self, t):
        """Where the car sits: parked until launch, then a steady creep to the right
        part of the frame by `exit_at`, then away off the edge under power."""
        end = NW - CAR_W - 24
        if t <= self.launch:
            return START_X
        if t <= self.exit_at:
            return START_X + (end - START_X) * (t - self.launch) / (self.exit_at - self.launch)
        return end + 6 * (t - self.exit_at) ** 2

    def distance(self, t):
        t1, t2 = self.launch, self.launch + self.accel
        if t < t1:
            return 0.0
        if t < t2:
            return self.speed * (t - t1) ** 2 / (2 * self.accel)
        return self.speed * self.accel / 2 + self.speed * (t - t2)


def exhaust(canvas, t, motion, car_x):
    """Puffs out of the tailpipe, one cloud per blip, drifting back and up."""
    d = ImageDraw.Draw(canvas)
    for b in motion.blips:
        for k in range(4):                          # a few puffs per blip
            age = t - b - k * 0.12
            if age < 0 or age > 0.9:
                continue
            x = car_x - 2 - int(age * 10) - k
            y = CAR_GROUND - 3 - int(age * 6)
            size = 1 if age < 0.3 else 2
            shade = md(130, 130, 135) if age < 0.3 else md(75, 75, 80)
            d.rectangle([x - size, y - size, x, y], fill=shade)


def shadow(canvas, car_x, f):
    """The car's shadow on the tarmac, cast away from the sun. Long and to the right
    at dawn, a stub under the car at noon, long and to the left by evening."""
    sun = sun_at(f)
    e = sun[2] if sun else 0.0
    length = int(4 + 22 * (1 - e) ** 2)
    x0, x1 = car_x + 2, car_x + CAR_W - 3
    if f < 0.5:
        x1 += length
    else:
        x0 -= length
    # One soft shade, starting under the floor pan and lying along the road on the
    # side away from the sun: short at noon, long and low in the morning and evening.
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rectangle([car_x + 3, CAR_GROUND - 3, car_x + CAR_W - 4, CAR_GROUND + 1], fill=(0, 0, 0, 110))
    d.rectangle([x0, CAR_GROUND - 1, x1, CAR_GROUND + 1], fill=(0, 0, 0, 110))
    canvas.alpha_composite(layer)


def headlamps(full, car_x, f):
    """Lamps on and the road ahead lit once the light has gone.

    Not a drawn beam - a solid yellow wedge read as a jet. The lamps themselves are
    two bright pixels at grille height with a small halo, and what the eye takes for
    the beam is the tarmac in front of the car being lifted towards warm white: most
    at the bumper, fading over thirty pixels, widest at the far end. Light on a
    surface, not light in the air.
    """
    if f < LIGHTS_ON:
        return
    y = STRIP_TOP + CAR_GROUND
    fx = car_x + CAR_W - 1
    warm = np.array([255, 250, 220])
    if 0 <= car_x < NW:
        full[y - 6:y - 5, car_x:car_x + 2] = [255, 36, 36]              # tail lamps
    if 0 <= fx < NW:
        full[y - 6:y - 4, max(fx - 1, 0):fx + 1] = [255, 255, 182]       # the lamps
        # A halo one pixel around them, soft.
        for dy, dx in ((-1, 0), (2, 0), (0, 1), (1, 1), (-1, 1), (2, 1)):
            yy, xx = y - 6 + dy, fx + dx
            if 0 <= xx < NW:
                full[yy, xx] = full[yy, xx] * 0.5 + warm * 0.5
    # The lit road: a fan from the bumper, brightest close in.
    for k in range(1, 30):
        xx = fx + k
        if xx >= NW or xx < 0:
            break
        reach = 1 - k / 30
        top = y - 3 + (0 if k < 12 else 1)
        bot = y + 2 + (1 if k > 8 else 0)
        for row in range(top, min(bot, FH)):
            centre = 1 - abs(row - (y - 1)) / 4      # brightest on the near lane row
            a = 0.55 * reach * max(0.35, centre)
            full[row, xx] = full[row, xx] * (1 - a) + warm * a


def compose(layers, tile, t, motion, bob_hz):
    """One native full frame: sky and sun, then the strip lit by the hour, then lamps."""
    f = t / motion.duration
    side = -1 if f < 0.5 else 1
    scroll_layer, near_layer = layers[side]
    fixed = layers["ground"]
    dist = motion.distance(t)
    shift = int(dist % tile)
    near_shift = int((dist * 1.6) % tile)
    car_x = int(round(motion.car_x(t)))
    # Wheels turn for the road passing under them and for the car's own travel over
    # it - the second only matters when it leaves.
    turn = (dist + car_x - START_X) / (2 * math.pi * WHEEL_R)

    canvas = Image.new("RGBA", (NW, NH), (0, 0, 0, 0))
    canvas.alpha_composite(fixed)
    # The world is drawn twice so whatever the wrap cuts off on the right comes back
    # on the left within the same frame.
    canvas.alpha_composite(scroll_layer, dest=(0, 0), source=(shift, 0, tile, NH))
    if shift:
        canvas.alpha_composite(scroll_layer.crop((0, 0, shift, NH)),
                               dest=(tile - shift, 0))

    if motion.revving(t):
        bob = 1 if int(t * 16) % 2 == 0 else 0     # the shudder of a revved engine
    elif t > motion.launch:
        bob = 1 if bob_hz and math.sin(2 * math.pi * bob_hz * t) > 0.6 else 0
    else:
        bob = 0                                    # parked: nothing moves at all
    shadow(canvas, car_x, f)
    exhaust(canvas, t, motion, car_x)
    car_layer = Image.new("RGBA", (NW, NH), (0, 0, 0, 0))
    car_layer.alpha_composite(car_sprite(turn), dest=(car_x, CAR_GROUND - (CAR_H - 1) + bob))
    near = Image.new("RGBA", (NW, NH), (0, 0, 0, 0))
    near.alpha_composite(near_layer, dest=(0, 0), source=(near_shift, 0, tile, NH))
    if near_shift:
        near.alpha_composite(near_layer.crop((0, 0, near_shift, NH)), dest=(tile - near_shift, 0))

    # Light the scene by the hour and set it into the sky. The car takes only a
    # third of the change: it is black and has to stay black, and a car that went
    # purple at dawn and orange at dusk melted into whatever was behind it.
    _, _, light = lerp_keys(f)
    light = np.array(light)[None, None, :]
    car_light = 0.7 + 0.3 * light
    full = sky(f)

    def lay(layer, gain):
        arr = np.asarray(layer).astype(float)
        a = arr[..., 3:4] / 255.0
        full[STRIP_TOP:] = full[STRIP_TOP:] * (1 - a) + arr[..., :3] * gain * a
    # Dither only below the flat half, so the gradient's bands soften but the field
    # behind the words stays one clean colour.
    full[FH // 2:] = dither(full[FH // 2:])
    lay(canvas, light)
    lay(car_layer, car_light)
    lay(near, light)
    headlamps(full, car_x, f)
    return Image.fromarray(quantise(full), "RGB")


TITLE_SECONDS = 5


def title_card(layers, tile, motion, args):
    """The title: the dawn scene with the car parked, and the words coming in the way
    a console title screen brought them in.

    Artist and track first, together, sliding up from below the frame in whole
    eight-pixel steps and stopping dead - no easing, no sub-pixel drift, that is the
    tell of the hardware. Then KARAOKE drops from the top, overshoots by one step,
    settles, and flashes white twice. Everything holds for the rest of the card.
    Written as video when --title-out ends in .mp4, otherwise the final frame as PNG.
    """
    from PIL import ImageFont

    scene = compose(layers, tile, 0.0, motion, args.bob).resize((W, H), Image.NEAREST)
    lines = args.title_lines.split("|")
    sizes = [150, 84, 116][: len(lines)]
    fonts = [ImageFont.truetype(args.title_font, size) for size in sizes]
    cream, red, ink, white = (255, 236, 200), (255, 80, 50), (0, 0, 0), (255, 255, 255)
    total = sum(sizes) + 24 * (len(sizes) - 1)
    y0 = 396 - total // 2
    rows = []
    y = y0
    for size in sizes:
        rows.append(y + size // 2)
        y += size + 24
    step = SCALE                       # one native pixel per frame of travel

    def frame_at(i):
        t = i / FPS
        im = scene.copy()
        d = ImageDraw.Draw(im)
        # Artist and track: from 0.3 s, up from below, 3 native px a frame, stop at row.
        rise = max(0, int((t - 0.3) * FPS)) * step * 3
        for k in (1, 2):
            if k >= len(lines):
                break
            start_y = H + 100 + (rows[k] - rows[1])
            yy = max(rows[k], start_y - rise)
            d.text((W // 2, yy), lines[k], font=fonts[k], anchor="mm",
                   fill=cream, stroke_width=4, stroke_fill=ink)
        # KARAOKE: from 1.4 s, down from above, 4 native px a frame, one step past,
        # back, then two white flashes.
        t2 = t - 1.4
        if t2 >= 0:
            travel = int(t2 * FPS) * step * 4
            start_y = -120
            yy = start_y + travel
            landed = yy >= rows[0]
            if landed:
                over = int(t2 * FPS) - (rows[0] - start_y) // (step * 4)
                yy = rows[0] + (step if over in (0, 1) else 0)
                flash = over in (4, 5, 8, 9)
            else:
                flash = False
            d.text((W // 2, yy), lines[0], font=fonts[0], anchor="mm",
                   fill=white if flash else red, stroke_width=4, stroke_fill=ink)
        return im

    if not args.title_out.lower().endswith(".mp4"):
        frame_at(TITLE_SECONDS * FPS - 1).save(args.title_out)
        print("титул:", args.title_out)
        return
    raw = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
         args.title_out], stdin=subprocess.PIPE)
    for i in range(TITLE_SECONDS * FPS):
        raw.stdin.write(np.asarray(frame_at(i)).tobytes())
    raw.stdin.close()
    raw.wait()
    print("титул:", args.title_out)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--duration", type=float, required=True,
                    help="length of the song section the bar has to span, in seconds")
    ap.add_argument("--out", required=True)
    ap.add_argument("--scroll", type=float, default=100.0,
                    help="native pixels a second the road travels; 0 pins it")
    ap.add_argument("--rev", default="12:15",
                    help="FROM:TO seconds during which the engine is heard revving")
    ap.add_argument("--launch", type=float, default=15.0,
                    help="second at which the car pulls away")
    ap.add_argument("--accel", type=float, default=4.0,
                    help="seconds it takes to come up to full speed after that")
    ap.add_argument("--exit", dest="exit_at", type=float, default=296.0,
                    help="second at which the car pulls away off the right edge")
    ap.add_argument("--bob", type=float, default=0.9,
                    help="times a second the body rocks a pixel on its springs")
    ap.add_argument("--render-seconds", type=float,
                    help="render only N seconds, for looking at a stretch")
    ap.add_argument("--from-seconds", type=float, default=0.0,
                    help="start that stretch here instead of at the top of the song")
    ap.add_argument("--still", type=float,
                    help="write a single PNG at this fraction of the crossing instead "
                         "of a video, for inspecting the art")
    ap.add_argument("--sprite-out",
                    help="also write the cut-out car, phase 0, scaled up, to look at")
    ap.add_argument("--title-out",
                    help="write the title card: the dawn scene with the car parked, "
                         "and the lines from --title-lines set in the track's font")
    ap.add_argument("--title-lines", default="KARAOKE|Institute for the Criminally Insane|Classic Chevrolet",
                    help="lines for the card, separated by |")
    ap.add_argument("--title-font", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                         "..", "fonts", "Jersey10-Regular.ttf"))
    args = ap.parse_args()

    if args.sprite_out:
        s = CAR_SPRITES[0]
        s.resize((s.size[0] * SCALE, s.size[1] * SCALE), Image.NEAREST).save(args.sprite_out)
        print("спрайт:", args.sprite_out, s.size, "колесо r =", round(WHEEL_R, 1))

    tile = NW * 2
    layers = {-1: (world(tile, -1), foreground(tile, -1)),
              1: (world(tile, 1), foreground(tile, 1)),
              "ground": ground()}
    rev_from, rev_to = (float(v) for v in args.rev.split(":"))
    motion = Motion(args.scroll, rev_from, rev_to, args.launch, args.accel,
                    args.exit_at, args.duration)

    if args.title_out:
        title_card(layers, tile, motion, args)
        return

    if args.still is not None:
        frame = compose(layers, tile, args.still * args.duration, motion, args.bob)
        frame.resize((W, H), Image.NEAREST).save(args.out)
        print("кадр:", args.out)
        return

    span = args.render_seconds or args.duration
    first = int(round(args.from_seconds * FPS))
    frames = int(round(span * FPS))

    raw = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
         "-r", str(FPS), "-i", "-",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-pix_fmt", "yuv420p", args.out],
        stdin=subprocess.PIPE)

    for i in range(first, first + frames):
        # Motion runs on real song time even in a squeezed preview, so the launch is
        # shown at the pace it will really have.
        frame = compose(layers, tile, i / FPS, motion, args.bob)
        arr = np.asarray(frame)
        raw.stdin.write(np.repeat(np.repeat(arr, SCALE, 0), SCALE, 1).tobytes())

    raw.stdin.close()
    if raw.wait() != 0:
        raise SystemExit("ffmpeg упал")
    print("шевроле собран:", args.out)


if __name__ == "__main__":
    main()
