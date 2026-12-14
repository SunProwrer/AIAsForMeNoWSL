"""Векторные иконки интерфейса, отрисованные средствами Pillow.

Иконки рисуются на прозрачном холсте с суперсемплингом (SS), затем
уменьшаются фильтром LANCZOS — это даёт сглаженные края на любых размерах.

Все иконки — штриховая графика на сетке 24x24. Функция :func:`render_icon`
возвращает ``PIL.Image.Image``; преобразование в ``tk.PhotoImage`` выполняется
в :mod:`src.gui.widgets`.
"""

from __future__ import annotations

import math

from PIL import Image, ImageDraw

# Коэффициент суперсемплинга: рисуем в 3 раза крупнее, затем уменьшаем.
SS = 3


def _scale(size: int) -> float:
    """Множитель сетки 24x24 -> пиксели суперсемплинга для данного размера."""
    return size * SS / 24.0


def _sw(s: float) -> int:
    """Толщина штриха в пикселях суперсемплинга."""
    return max(2, round(1.8 * s))


def _canvas(size: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """Создать прозрачный холст и объект рисования."""
    img = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def _finish(img: Image.Image, size: int) -> Image.Image:
    """Уменьшить суперсемплированное изображение до целевого размера."""
    return img.resize((size, size), Image.LANCZOS)


# --- Отрисовка отдельных иконок (сетка 24x24) --------------------------------

def _icon_upload(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.line([(12 * g, 18 * g), (12 * g, 9 * g)], fill=c, width=w, joint="curve")
    d.line([(8 * g, 12 * g), (12 * g, 8 * g)], fill=c, width=w, joint="curve")
    d.line([(16 * g, 12 * g), (12 * g, 8 * g)], fill=c, width=w, joint="curve")
    d.line([(4 * g, 20 * g), (20 * g, 20 * g)], fill=c, width=w, joint="curve")


def _icon_arrow_up(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.line([(12 * g, 19 * g), (12 * g, 6 * g)], fill=c, width=w, joint="curve")
    d.line([(6 * g, 11 * g), (12 * g, 5 * g)], fill=c, width=w, joint="curve")
    d.line([(18 * g, 11 * g), (12 * g, 5 * g)], fill=c, width=w, joint="curve")


def _icon_arrow_down(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.line([(12 * g, 5 * g), (12 * g, 18 * g)], fill=c, width=w, joint="curve")
    d.line([(6 * g, 13 * g), (12 * g, 19 * g)], fill=c, width=w, joint="curve")
    d.line([(18 * g, 13 * g), (12 * g, 19 * g)], fill=c, width=w, joint="curve")


def _icon_file(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.rounded_rectangle(
        [4 * g, 3 * g, 19 * g, 21 * g], radius=2 * g, outline=c, width=w
    )
    d.line([(14 * g, 3 * g), (14 * g, 8 * g), (19 * g, 8 * g)],
           fill=c, width=w, joint="curve")
    d.line([(7 * g, 12 * g), (16 * g, 12 * g)], fill=c, width=w, joint="curve")
    d.line([(7 * g, 16 * g), (16 * g, 16 * g)], fill=c, width=w, joint="curve")


def _icon_page(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.rounded_rectangle(
        [5 * g, 3 * g, 19 * g, 21 * g], radius=2 * g, outline=c, width=w
    )
    d.line([(8 * g, 11 * g), (16 * g, 11 * g)], fill=c, width=w, joint="curve")
    d.line([(8 * g, 15 * g), (16 * g, 15 * g)], fill=c, width=w, joint="curve")
    d.line([(8 * g, 18 * g), (13 * g, 18 * g)], fill=c, width=w, joint="curve")


def _icon_scan(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    for (x0, y0, x1, y1) in [(4, 4, 9, 4), (4, 4, 4, 9),
                             (20, 4, 15, 4), (20, 4, 20, 9),
                             (4, 20, 9, 20), (4, 20, 4, 15),
                             (20, 20, 15, 20), (20, 20, 20, 15)]:
        d.line([(x0 * g, y0 * g), (x1 * g, y1 * g)], fill=c, width=w, joint="curve")
    d.line([(4 * g, 12 * g), (20 * g, 12 * g)], fill=c, width=w)
    d.ellipse([10 * g, 10 * g, 14 * g, 14 * g], fill=c)


def _icon_text(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    for (x1, y) in [(4, 7), (4, 12), (4, 17)]:
        x2 = 20 if y != 17 else 14
        d.line([(x1 * g, y * g), (x2 * g, y * g)], fill=c, width=w, joint="curve")


def _icon_image(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.rounded_rectangle(
        [4 * g, 4 * g, 20 * g, 20 * g], radius=2 * g, outline=c, width=w
    )
    d.ellipse([15 * g, 6 * g, 18 * g, 9 * g], outline=c, width=w)
    d.line([(5 * g, 17 * g), (10 * g, 11 * g), (13 * g, 15 * g),
            (16 * g, 10 * g), (20 * g, 17 * g)],
           fill=c, width=w, joint="curve")


def _icon_sparkle(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    pts = [
        (12 * g, 3 * g), (14 * g, 10 * g), (21 * g, 12 * g),
        (14 * g, 14 * g), (12 * g, 21 * g), (10 * g, 14 * g),
        (3 * g, 12 * g), (10 * g, 10 * g),
    ]
    d.polygon(pts, fill=c)


def _icon_sparkles(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    pts_big = [
        (12 * g, 2 * g), (13.8 * g, 9.5 * g), (21 * g, 11 * g),
        (13.8 * g, 12.5 * g), (12 * g, 20 * g), (10.2 * g, 12.5 * g),
        (3 * g, 11 * g), (10.2 * g, 9.5 * g),
    ]
    d.polygon(pts_big, fill=c)
    pts_small = [
        (18 * g, 3 * g), (19.2 * g, 8 * g), (23 * g, 9 * g),
        (19.2 * g, 10 * g), (18 * g, 15 * g), (16.8 * g, 10 * g),
        (13 * g, 9 * g), (16.8 * g, 8 * g),
    ]
    d.polygon(pts_small, fill=c)


def _icon_settings(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    cx = cy = 12 * g
    r_out = 9 * g
    r_in = 5.5 * g
    d.ellipse([cx - r_in, cy - r_in, cx + r_in, cy + r_in], outline=c, width=w)
    for i in range(8):
        a = math.radians(i * 45)
        x1 = cx + math.cos(a) * r_in
        y1 = cy + math.sin(a) * r_in
        x2 = cx + math.cos(a) * r_out
        y2 = cy + math.sin(a) * r_out
        d.line([(x1, y1), (x2, y2)], fill=c, width=w, joint="curve")


def _icon_copy(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.rounded_rectangle(
        [9 * g, 9 * g, 20 * g, 20 * g], radius=2 * g, outline=c, width=w
    )
    d.rounded_rectangle(
        [4 * g, 4 * g, 15 * g, 15 * g], radius=2 * g, outline=c, width=w
    )


def _icon_save(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.line([(12 * g, 4 * g), (12 * g, 15 * g)], fill=c, width=w, joint="curve")
    d.line([(7 * g, 11 * g), (12 * g, 16 * g)], fill=c, width=w, joint="curve")
    d.line([(17 * g, 11 * g), (12 * g, 16 * g)], fill=c, width=w, joint="curve")
    d.line([(4 * g, 20 * g), (20 * g, 20 * g)], fill=c, width=w, joint="curve")


def _icon_trash(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.line([(5 * g, 7 * g), (19 * g, 7 * g)], fill=c, width=w, joint="curve")
    d.line([(9.5 * g, 7 * g), (9.5 * g, 5 * g)], fill=c, width=w, joint="curve")
    d.line([(14.5 * g, 7 * g), (14.5 * g, 5 * g)], fill=c, width=w, joint="curve")
    d.rounded_rectangle(
        [8 * g, 9 * g, 17 * g, 20 * g], radius=1.5 * g, outline=c, width=w
    )
    d.line([(11 * g, 12 * g), (11 * g, 17 * g)], fill=c, width=w, joint="curve")
    d.line([(14 * g, 12 * g), (14 * g, 17 * g)], fill=c, width=w, joint="curve")


def _icon_check(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.line([(5 * g, 12 * g), (10 * g, 17 * g), (19 * g, 7 * g)],
           fill=c, width=w, joint="curve")


def _icon_error(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.line([(7 * g, 7 * g), (17 * g, 17 * g)], fill=c, width=w, joint="curve")
    d.line([(17 * g, 7 * g), (7 * g, 17 * g)], fill=c, width=w, joint="curve")


def _icon_close(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.line([(7 * g, 7 * g), (17 * g, 17 * g)], fill=c, width=w, joint="curve")
    d.line([(17 * g, 7 * g), (7 * g, 17 * g)], fill=c, width=w, joint="curve")


def _icon_warning(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.polygon([(12 * g, 4 * g), (21 * g, 19 * g), (3 * g, 19 * g)],
              outline=c, width=w)
    d.line([(12 * g, 9 * g), (12 * g, 14 * g)], fill=c, width=w, joint="curve")
    d.ellipse([11 * g, 16 * g, 13 * g, 18 * g], fill=c)


def _icon_info(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.ellipse([4 * g, 4 * g, 20 * g, 20 * g], outline=c, width=w)
    d.ellipse([11 * g, 10 * g, 13 * g, 12 * g], fill=c)
    d.line([(12 * g, 14 * g), (12 * g, 17 * g)], fill=c, width=w, joint="curve")


def _icon_folder(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.polygon([
        (3 * g, 6 * g), (10 * g, 6 * g), (12 * g, 8.5 * g),
        (21 * g, 8.5 * g), (21 * g, 19 * g), (3 * g, 19 * g),
    ], outline=c, width=w)


def _icon_language(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.ellipse([4 * g, 4 * g, 20 * g, 20 * g], outline=c, width=w)
    d.ellipse([7.5 * g, 4 * g, 16.5 * g, 20 * g], outline=c, width=w)
    d.line([(4 * g, 12 * g), (20 * g, 12 * g)], fill=c, width=w, joint="curve")


def _icon_chevron_left(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.line([(14 * g, 5 * g), (7 * g, 12 * g), (14 * g, 19 * g)],
           fill=c, width=w, joint="curve")


def _icon_chevron_right(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.line([(10 * g, 5 * g), (17 * g, 12 * g), (10 * g, 19 * g)],
           fill=c, width=w, joint="curve")


def _icon_documents(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.rounded_rectangle(
        [7 * g, 3 * g, 19 * g, 16 * g], radius=2 * g, outline=c, width=w
    )
    d.rounded_rectangle(
        [4 * g, 7 * g, 16 * g, 20 * g], radius=2 * g, outline=c, width=w
    )
    d.line([(7 * g, 12 * g), (13 * g, 12 * g)], fill=c, width=w, joint="curve")
    d.line([(7 * g, 15 * g), (13 * g, 15 * g)], fill=c, width=w, joint="curve")


def _icon_history(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.ellipse([4 * g, 4 * g, 20 * g, 20 * g], outline=c, width=w)
    d.line([(12 * g, 8 * g), (12 * g, 12 * g), (15.5 * g, 14 * g)],
           fill=c, width=w, joint="curve")


def _icon_ocr(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.rounded_rectangle(
        [4 * g, 3 * g, 20 * g, 21 * g], radius=2 * g, outline=c, width=w
    )
    d.line([(7 * g, 8 * g), (12 * g, 8 * g)], fill=c, width=w, joint="curve")
    d.line([(7 * g, 12 * g), (17 * g, 12 * g)], fill=c, width=w, joint="curve")
    d.line([(7 * g, 16 * g), (14 * g, 16 * g)], fill=c, width=w, joint="curve")


def _icon_search(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.ellipse([4 * g, 4 * g, 16 * g, 16 * g], outline=c, width=w)
    d.line([(15 * g, 15 * g), (20 * g, 20 * g)], fill=c, width=w, joint="curve")


def _icon_eye(d: ImageDraw.ImageDraw, g: float, c: str) -> None:
    w = _sw(g)
    d.ellipse([3 * g, 8 * g, 21 * g, 16 * g], outline=c, width=w)
    d.ellipse([10 * g, 10 * g, 14 * g, 14 * g], fill=c)


# --- Реестр иконок -----------------------------------------------------------

_ICONS = {
    "upload": _icon_upload,
    "arrow_up": _icon_arrow_up,
    "arrow_down": _icon_arrow_down,
    "file": _icon_file,
    "page": _icon_page,
    "scan": _icon_scan,
    "text": _icon_text,
    "image": _icon_image,
    "sparkle": _icon_sparkle,
    "sparkles": _icon_sparkles,
    "settings": _icon_settings,
    "copy": _icon_copy,
    "save": _icon_save,
    "trash": _icon_trash,
    "check": _icon_check,
    "error": _icon_error,
    "close": _icon_close,
    "warning": _icon_warning,
    "info": _icon_info,
    "folder": _icon_folder,
    "language": _icon_language,
    "chevron_left": _icon_chevron_left,
    "chevron_right": _icon_chevron_right,
    "documents": _icon_documents,
    "history": _icon_history,
    "ocr": _icon_ocr,
    "search": _icon_search,
    "eye": _icon_eye,
}


def render_icon(name: str, size: int = 20, color: str = "#FFFFFF") -> Image.Image:
    """Отрисовать иконку по имени и вернуть ``PIL.Image.Image``."""
    if name not in _ICONS:
        raise ValueError(f"Неизвестная иконка: {name!r}")
    img, d = _canvas(size)
    _ICONS[name](d, _scale(size), color)
    return _finish(img, size)


def render_logo(size: int = 48) -> Image.Image:
    """Эмблема приложения: скруглённый градиентный квадрат + документ + искра."""
    px = size * SS
    g = _scale(size)
    top = (92, 98, 255)
    bottom = (128, 76, 255)

    base = Image.new("RGB", (px, px))
    bd = ImageDraw.Draw(base)
    for y in range(px):
        t = y / (px - 1)
        color = tuple(
            round(top[i] + (bottom[i] - top[i]) * t) for i in range(3)
        )
        bd.line([(0, y), (px, y)], fill=color)

    mask = Image.new("L", (px, px), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, px - 1, px - 1], radius=round(px * 0.28), fill=255
    )

    img = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    img.paste(base, (0, 0), mask)
    d = ImageDraw.Draw(img)

    w = max(2, round(1.6 * g))
    d.rounded_rectangle(
        [8 * g, 9 * g, 17 * g, 21 * g], radius=2 * g,
        outline=(255, 255, 255, 255), width=w,
    )
    d.line([(10.5 * g, 13 * g), (14.5 * g, 13 * g)],
           fill=(255, 255, 255, 255), width=w)
    d.line([(10.5 * g, 16 * g), (14.5 * g, 16 * g)],
           fill=(255, 255, 255, 255), width=w)

    cyan = (76, 201, 240, 255)
    pts = [
        (16 * g, 5 * g), (17.2 * g, 9 * g), (21 * g, 10 * g),
        (17.2 * g, 11 * g), (16 * g, 15 * g), (14.8 * g, 11 * g),
        (11 * g, 10 * g), (14.8 * g, 9 * g),
    ]
    d.polygon(pts, fill=cyan)

    return img.resize((size, size), Image.LANCZOS)
