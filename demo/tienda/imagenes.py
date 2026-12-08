"""Genera las fotos de muestra de los productos (PNG 800x800) a partir de productos.json.

Uso: python demo/tienda/imagenes.py  →  dist/imagenes/<slug>.png
"""

import json
import re
import unicodedata
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
OUT = HERE.parent.parent / "dist" / "imagenes"
FONT_BOLD = "C:/Windows/Fonts/georgiab.ttf"
FONT_SMALL = "C:/Windows/Fonts/segoeuib.ttf"
SIZE = 800


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            lines.append(line)
            line = word
    return lines + [line]


def render(product: dict) -> Image.Image:
    img = Image.new("RGB", (SIZE, SIZE), product["color"])
    draw = ImageDraw.Draw(img)
    accent = product["accent"]
    # Un círculo grande y una franja: algo de forma sin pretender ser una foto.
    draw.ellipse((SIZE * 0.42, -SIZE * 0.18, SIZE * 1.22, SIZE * 0.62), fill=accent)
    draw.rectangle((0, SIZE * 0.86, SIZE, SIZE), fill=accent)

    title = ImageFont.truetype(FONT_BOLD, 74)
    small = ImageFont.truetype(FONT_SMALL, 30)
    lines = wrap(draw, product["name"], title, int(SIZE * 0.8))
    y = SIZE * 0.80 - len(lines) * 86
    for line in lines:
        draw.text((SIZE * 0.08, y), line, font=title, fill="#ffffff")
        y += 86
    draw.text((SIZE * 0.08, SIZE * 0.895), product["category"].upper(), font=small, fill=product["color"])
    return img


OUT.mkdir(parents=True, exist_ok=True)
for product in json.loads((HERE / "productos.json").read_text(encoding="utf-8")):
    path = OUT / f"{slug(product['name'])}.png"
    render(product).save(path, optimize=True)
    print(path.name)
