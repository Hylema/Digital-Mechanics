"""Выделение строк на изображении страницы руководства: жёлтая рамка поверх текста.

Сноска знает номера строк очищенного текста страницы (`mechanic.manuals.passages`).
Где эти строки на странице, говорит текстовый слой PDF: у каждого символа есть рамка.
Строки слоя сопоставляются строкам очищенного текста по ключу без пробелов и знаков
(`mechanic.manuals.headings.line_key`), как при поиске заголовков. У страницы,
распознанной с изображения, слоя нет или он испорчен — там выделения не будет, и
сноска покажет место текстом.
"""

import io

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageDraw

from mechanic.manuals.headings import line_key

# Рамка строки в пикселях изображения: слева, сверху, справа, снизу.
Box = tuple[float, float, float, float]

HIGHLIGHT_FILL = (255, 214, 0, 80)
HIGHLIGHT_OUTLINE = (230, 160, 0, 255)
HIGHLIGHT_PADDING = 3


def line_boxes(page: pdfium.PdfPage, scale: float) -> dict[str, Box]:
    """Рамки строк текстового слоя в пикселях изображения, отрисованного с масштабом scale.

    Строки разделяет сам pdfium (\\r\\n); у повторяющейся строки берётся первая.
    """
    textpage = page.get_textpage()
    height = page.get_height()
    boxes: dict[str, Box] = {}
    chars: list[str] = []
    left, top, right, bottom = float("inf"), float("inf"), 0.0, 0.0
    count = textpage.count_chars()
    for index in range(count + 1):
        code = pdfium_c.FPDFText_GetUnicode(textpage.raw, index) if index < count else 0x0A
        char = chr(code) if 0 < code < 0x110000 else ""
        if char in ("\r", "\n"):
            key = line_key("".join(chars))
            if key and right > left:
                boxes.setdefault(key, (left, top, right, bottom))
            chars, left, top, right, bottom = [], float("inf"), float("inf"), 0.0, 0.0
            continue
        chars.append(char)
        if char.strip():
            char_left, char_bottom, char_right, char_top = textpage.get_charbox(index)
            left, right = min(left, char_left * scale), max(right, char_right * scale)
            top, bottom = min(top, (height - char_top) * scale), max(bottom, (height - char_bottom) * scale)
    textpage.close()
    return boxes


def draw_highlights(image: Image.Image, boxes: list[Box]) -> Image.Image:
    """Изображение с полупрозрачными жёлтыми рамками."""
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for left, top, right, bottom in boxes:
        rectangle = (left - HIGHLIGHT_PADDING, top - HIGHLIGHT_PADDING, right + HIGHLIGHT_PADDING, bottom + HIGHLIGHT_PADDING)
        draw.rectangle(rectangle, fill=HIGHLIGHT_FILL, outline=HIGHLIGHT_OUTLINE, width=2)
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


def to_jpeg(image: Image.Image, quality: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()
