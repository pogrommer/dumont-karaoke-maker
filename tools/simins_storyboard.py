"""Create a static storyboard from the same artwork as the countdown."""
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont
from simins_countdown import BITE_STAGES, candy_stage, lishchina_bite, lishchina_sprite


assets = Path(__file__).resolve().parents[1] / "assets/candies/cut"
whole = lishchina_sprite(assets / "lishchina_unwrapped_simins_v1.png")
bite = lishchina_bite(assets / "lishchina_bite_simins_v2.png", whole.height)
board = Image.new("RGBA", (1800, 733), "#1E070F")
draw = ImageDraw.Draw(board)
face = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
draw.text((38, 30), "Лещина · 12 укусов", font=ImageFont.truetype(face, 36), fill="#F9E7D5")
small = ImageFont.truetype(face, 19)
for row, indices in enumerate((range(5), range(5, 9), range(9, 13))):
    left = (board.width - len(indices) * 348 + 16) // 2
    for column, index in enumerate(indices):
        x, y = left + 348 * column, 103 + 205 * row
        draw.rounded_rectangle((x, y, x + 332, y + 190), radius=12,
                               fill="#2E111B", outline="#572534")
        label = {0: "00 · Целая", 12: "12 · Съедена"}.get(index, f"{index:02d}")
        draw.text((x + 15, y + 14), label, font=small, fill="#E391A4")
        stage = candy_stage(whole, bite, 1 - BITE_STAGES[index])
        stage = stage.resize((max(1, round(stage.width * 0.30)), round(stage.height * 0.30)),
                             Image.Resampling.LANCZOS)
        board.alpha_composite(stage, (x + 26, y + 93))
board.convert("RGB").save(sys.argv[1])
