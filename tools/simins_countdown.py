"""Render the two Comfortable Place countdown overlays, with alpha."""
import math
import subprocess

import numpy as np
from PIL import Image, ImageChops


FPS = 30
W, H = 1040, 330
COFFEE_Y = 70
LISHCHINA_Y = 210
LEAD = 3.0
BITE_STAGES = (0.0, 0.07, 0.16, 0.23, 0.32, 0.41, 0.49,
               0.57, 0.66, 0.75, 0.83, 0.91, 1.0)


def coffee_start(pause_start, entry):
    return pause_start if entry - pause_start < 10 else entry - LEAD


def sprite(path, width):
    with Image.open(path) as src:
        image = src.convert("RGBA")
    image = image.crop(image.getbbox())
    height = round(width * image.height / image.width)
    return image.resize((width, height), Image.Resampling.LANCZOS)


def candy_length(elapsed, duration):
    bites = len(BITE_STAGES) - 1
    interval = duration / bites
    bite = min(bites - 1, int(elapsed / interval))
    into_bite = elapsed - bite * interval
    close_time = min(0.16, interval / 3)
    phase = min(1.0, max(0.0, (into_bite - interval + close_time) / close_time))
    phase = phase * phase * (3 - 2 * phase)
    return 1 - (BITE_STAGES[bite] * (1 - phase) + BITE_STAGES[bite + 1] * phase)


def candy_stage(source, bite_end, fraction):
    """Keep the original body and advance only the bitten edge from the right."""
    full_width, height = source.size
    width = round(full_width * fraction)
    if not width:
        return Image.new("RGBA", (1, height))
    if width == full_width:
        return source
    cap_width = min(bite_end.width, max(1, round(width * 0.65)))
    cap = bite_end.crop((bite_end.width - cap_width, 0, bite_end.width, height))
    overlap = min(30, cap_width // 3)
    join = width - cap_width
    coat = source.crop((join, 0, width, height))
    silhouette = ImageChops.multiply(coat.getchannel("A"), cap.getchannel("A"))
    # Keep the original glaze all the way to the bite. Only the pale exposed
    # filling crosses over from the other asset.
    pixels = np.asarray(cap, dtype=np.float32)
    green, blue = pixels[:, :, 1], pixels[:, :, 2]
    filling_weight = np.clip((green - 104) / 39, 0, 1)
    filling_weight *= np.clip((green - blue - 12) / 20, 0, 1)
    cap.putalpha(Image.fromarray(np.uint8(pixels[:, :, 3] * filling_weight)))
    coat.alpha_composite(cap)
    coat.putalpha(silhouette)
    body = source.crop((0, 0, join + overlap, height))
    candy = Image.new("RGBA", (width, height))
    candy.alpha_composite(body)
    fade = Image.new("L", coat.size)
    if overlap:
        fade.paste(Image.linear_gradient("L").rotate(90).resize((overlap, height)), (0, 0))
    fade.paste(255, (overlap, 0, cap_width, height))
    candy.paste(coat, (join, 0), fade)
    return candy


def coffee_motion(coffee, elapsed, index):
    # Pad once so all rotation angles share the same pivot and canvas.
    rest = (-2, 1, -1, 3, 0)[index]
    amplitude = (4.4, 5.2, 4.7, 5.5, 4.8)[index]
    phase = elapsed * math.tau * (0.78 + index * 0.025) + index * 0.66
    return coffee.rotate(rest + amplitude * math.sin(phase), Image.Resampling.BICUBIC)


def render_frame(t, pauses, lishchina, bite_end, coffee, intro_start):
    frame = Image.new("RGBA", (W, H))
    for pause_start, entry in pauses:
        start = max(intro_start, pause_start)
        lead_start = coffee_start(pause_start, entry)
        if start <= t < lead_start:
            image = candy_stage(lishchina, bite_end, candy_length(t - start, lead_start - start))
            left = (W - lishchina.width) // 2
            top = LISHCHINA_Y - lishchina.height // 2
            frame.alpha_composite(image, (left, top))
            break
        if lead_start <= t < entry:
            for i in range(5):
                remaining = lead_start + (5 - i) * (entry - lead_start) / 5 - t
                if remaining <= 0:
                    continue
                elapsed = t - lead_start
                image = coffee_motion(coffee, elapsed, i)
                opacity = min(1, remaining / 0.13, elapsed / 0.10)
                image.putalpha(image.getchannel("A").point(lambda a: round(a * opacity)))
                x = round(W / 2 + (i - 2) * 127 - image.width / 2)
                y = COFFEE_Y - image.height // 2
                frame.alpha_composite(image, (x, y))
            break
    return frame


def lishchina_sprite(path):
    return sprite(path, 930)


def lishchina_bite(path, height):
    image = sprite(path, 930)
    width = round(image.width * height / image.height)
    image = image.resize((width, height), Image.Resampling.LANCZOS)
    cap = image.crop((width - round(height * 0.42), 0, width, height))
    return cap.resize((round(cap.width * 0.8), height), Image.Resampling.LANCZOS)


def make_overlay(out, start, duration, pauses, lishchina_path, coffee_path, *, intro_start=3.0):
    lishchina = lishchina_sprite(lishchina_path)
    bite_end = lishchina_bite(lishchina_path.with_name("lishchina_bite_simins_v2.png"),
                             lishchina.height)
    coffee_image = sprite(coffee_path, 105)
    side = math.ceil(math.hypot(*coffee_image.size)) + 2
    coffee = Image.new("RGBA", (side, side))
    coffee.alpha_composite(coffee_image, ((side - coffee_image.width) // 2,
                                         (side - coffee_image.height) // 2))
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-pixel_format", "rgba", "-video_size", f"{W}x{H}",
            "-framerate", str(FPS), "-i", "-", "-an", "-c:v", "ffv1", "-pix_fmt", "bgra", str(out)]
    with subprocess.Popen(args, stdin=subprocess.PIPE) as encoder:
        for i in range(round(duration * FPS)):
            frame = render_frame(start + i / FPS, pauses, lishchina, bite_end, coffee, intro_start)
            encoder.stdin.write(frame.tobytes())
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError("Could not encode countdown overlay")
