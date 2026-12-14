"""Сгенерировать демонстрационные PDF в documents/.

Запуск из корня репозитория:
    python scripts/make_sample_pdfs.py
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pymupdf as fitz  # noqa: E402
from src.ocr.render import render_page  # noqa: E402

FONT_CANDIDATES = [
    # macOS
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "/System/Library/Fonts/Arial.ttf",
    # Windows
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\calibri.ttf",
    # Linux
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/msttcorefonts/Arial.ttf",
]


def _find_font() -> str | None:
    """Найти системный шрифт с кириллицей (macOS / Windows / Linux)."""
    for candidate in FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


FONT = _find_font()
TEXT = (
    "Извлечение текста из PDF документов. "
    "OCR распознаёт отсканированные страницы. "
    "Hello world, this is a text layer test."
)
MARKETING = (
    "Маркетинговое исследование начинается с определения целевой аудитории "
    "и её потребностей. Компания должна понимать, какие проблемы решает "
    "продукт и чем он отличается от конкурентов. Для этого проводятся "
    "глубинные интервью, фокус-группы и количественные опросы. Бренд "
    "воспринимается через набор ассоциаций, эмоций и опыта взаимодействия. "
    "Важно измерять знание бренда, готовность к покупке и готовность "
    "рекомендовать продукт. Метрика NPS показывает, насколько клиенты готовы "
    "рекомендовать компанию друзьям и коллегам. Ценовая чувствительность "
    "изучается с помощью методов Ван Вестендорпа и совместного анализа. "
    "Респондентам задают вопросы о приемлемой цене, дорогом и дешёвом уровне. "
    "Это позволяет найти оптимальный диапазон цены и оценить эластичность спроса."
)
SOCIOLOGY = (
    "Социологический опрос требует нейтральных формулировок и сбалансированных "
    "вариантов ответа. Нельзя использовать наводящие вопросы и оценочные "
    "суждения. Двойные формулировки размывают интерпретацию и снижают качество "
    "данных. Качество выборки влияет на достоверность выводов. Нужно учитывать "
    "смещения, отказы и социально одобряемые ответы. Для сенситивных тем важно "
    "обеспечить анонимность и корректную обработку данных. Шкалы Лайкерта "
    "измеряют степень согласия с утверждением и позволяют сравнивать группы. "
    "Открытые вопросы дают респонденту возможность сформулировать ответ своими "
    "словами."
)


def _text_page(doc: fitz.Document, text: str, fontsize: int = 20) -> fitz.Page:
    page = doc.new_page()
    rect = fitz.Rect(72, 72, 523, 770)
    if FONT:
        page.insert_textbox(
            rect, text, fontsize=fontsize, fontfile=FONT,
            fontname="custom_cyrillic",
        )
    else:
        # Fallback: встроенный шрифт (только латиница, без кириллицы).
        page.insert_textbox(rect, text, fontsize=fontsize, fontname="helv")
    return page


def _scan_image(dpi: int = 300):
    source = fitz.open()
    _text_page(source, TEXT)
    image = render_page(source[0], dpi=dpi)
    source.close()
    return image, dpi


def _add_scan_page(doc: fitz.Document, image, dpi: int) -> None:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=85)
    buffer.seek(0)
    page = doc.new_page(
        width=image.width * 72 / dpi, height=image.height * 72 / dpi
    )
    page.insert_image(page.rect, stream=buffer.read())


def _save_text_pdf(path: Path) -> None:
    doc = fitz.open()
    _text_page(doc, TEXT)
    doc.save(path, deflate=True)
    doc.close()


def _save_scan_pdf(path: Path) -> None:
    image, dpi = _scan_image()
    doc = fitz.open()
    _add_scan_page(doc, image, dpi)
    doc.save(path, deflate=True)
    doc.close()


def _save_mixed_pdf(path: Path) -> None:
    image, dpi = _scan_image()
    doc = fitz.open()
    _text_page(doc, TEXT)
    _add_scan_page(doc, image, dpi)
    doc.save(path, deflate=True)
    doc.close()


def _save_repeated_pdf(path: Path, text: str, pages: int = 3) -> None:
    doc = fitz.open()
    for _ in range(pages):
        _text_page(doc, text, fontsize=9)
    doc.save(path, deflate=True)
    doc.close()


def main() -> int:
    output = ROOT / "documents"
    output.mkdir(exist_ok=True)

    _save_text_pdf(output / "text.pdf")
    _save_scan_pdf(output / "scan.pdf")
    _save_mixed_pdf(output / "mixed.pdf")
    _save_repeated_pdf(output / "sample_marketing.pdf", MARKETING)
    _save_repeated_pdf(output / "sample_sociology.pdf", SOCIOLOGY)

    for path in sorted(output.glob("*.pdf")):
        print(f"{path} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
