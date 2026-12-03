"""Render original, inert website fixture images using a local TrueType font."""

import argparse
import json

from PIL import Image, ImageDraw, ImageFont

from evaluation.dataset import ROOT

SPEC = ROOT / "mock_screens.json"
PALETTES = ("#245a55", "#503472", "#804429", "#273f70", "#912f50")


def transcript(mock, screen):
    return "\n".join([mock["brand"], screen["title"], *[
        row.lstrip("+?~") for row in screen["rows"]
    ]])


def render(mock, screen, screen_number, font_path):
    style = int(mock["example_id"][1:])
    width = 620 if style % 3 == 0 else 980
    height = 720
    accent = PALETTES[style % len(PALETTES)]
    image = Image.new("RGB", (width, height), "#f0f3f5")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(font_path, 21)
    headline = ImageFont.truetype(font_path, 35)
    small = ImageFont.truetype(font_path, 17)

    draw.rectangle((0, 0, width, 84), fill=accent)
    draw.text((32, 27), mock["brand"], font=font, fill="white", stroke_width=1)
    if len(mock["screens"]) > 1:
        draw.text((width - 32, 30), f"{screen_number} / {len(mock['screens'])}",
                  anchor="rt", font=small, fill="white")
    left = 32 if width < 700 else 96
    right = width - left
    draw.rounded_rectangle((left, 120, right, height - 55), radius=18, fill="white", outline="#dce1e5")
    draw.text((left + 27, 150), screen["title"], font=headline, fill="#172234")
    y = 215

    for row in screen["rows"]:
        marker = row[0]
        copy = row.lstrip("+?~")
        face = small if marker in "?~" else font
        color = {"?": "#526175", "~": "#a6abb3", "+": "white"}.get(marker, "#202b39")
        lines = []
        line = ""
        for word in copy.split():
            candidate = f"{line} {word}".strip()
            if line and draw.textlength(candidate, font=face) > right - left - 76:
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line)
        row_height = 45 + 27 * (len(lines) - 1)
        if y + row_height > height - 55:
            raise ValueError(f"Text does not fit {mock['example_id']} screen {screen_number}: {copy}")
        if marker == "+":
            draw.rounded_rectangle((left + 26, y, right - 26, y + row_height), radius=8, fill=accent)
        elif marker not in "?~":
            draw.line((left + 26, y + row_height, right - 26, y + row_height), fill="#e5e9ee")
        for line_number, line in enumerate(lines):
            draw.text((left + 39, y + 9 + 27 * line_number), line, font=face, fill=color)
        y += row_height + 9

    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", default="DejaVuSans.ttf", help="Local TrueType font with ₹ and □ glyphs")
    args = parser.parse_args()
    for mock in json.loads(SPEC.read_text(encoding="utf-8")):
        for number, screen in enumerate(mock["screens"], start=1):
            path = ROOT / "screenshots" / f"{mock['example_id']}-{number:02}.png"
            render(mock, screen, number, args.font).save(path)


if __name__ == "__main__":
    main()
