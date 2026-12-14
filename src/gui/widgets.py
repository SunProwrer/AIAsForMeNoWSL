"""Набор кастомных виджетов интерфейса поверх стандартного Tkinter.

Содержит кнопки со скруглёнными углами, бейджи-статусы, переключатели,
переключаемые «чипы», панели-карточки, прогресс-бар, прокручиваемую область
и кэш иконок.
"""

from __future__ import annotations

import math
import tkinter as tk
import tkinter.font as tkfont
from typing import Callable, Optional

from PIL import ImageTk

from .icons import render_icon, render_logo
from .theme import COLORS, FONTS, RADIUS


# --- Кэш иконок --------------------------------------------------------------

class Icons:
    """Преобразует PIL-иконки в ``tk.PhotoImage`` и кэширует их.

    Ссылки на PhotoImage сохраняются, иначе Tkinter удалит их сборщиком мусора
    и иконки пропадут с экрана.
    """

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        self._cache: dict[tuple, ImageTk.PhotoImage] = {}

    def photo(self, name: str, size: int = 20,
              color: str = COLORS["text"]) -> ImageTk.PhotoImage:
        key = (name, size, color)
        if key not in self._cache:
            self._cache[key] = ImageTk.PhotoImage(render_icon(name, size, color))
        return self._cache[key]

    def logo(self, size: int = 40) -> ImageTk.PhotoImage:
        key = ("__logo__", size)
        if key not in self._cache:
            self._cache[key] = ImageTk.PhotoImage(render_logo(size))
        return self._cache[key]


# --- Вспомогательные функции -------------------------------------------------

def _round_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
                r: float, **kw):
    """Нарисовать скруглённый прямоугольник точным многоугольником.

    Скругления строятся из дуг (без ``smooth=True``, который даёт артефакты
    на углах у форм-«таблеток»). Отступ на половину толщины обводки (+1 px)
    резервируется, чтобы обводка не обрезалась у краёв канвы.
    """
    pad = kw.get("width", 1) / 2.0 + 1.0
    x1 += pad
    y1 += pad
    x2 -= pad
    y2 -= pad
    r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)

    steps = max(4, min(24, int(round(r))))
    pts: list[float] = []
    for cx, cy, a0, a1 in [
        (x2 - r, y1 + r, -90.0, 0.0),
        (x2 - r, y2 - r, 0.0, 90.0),
        (x1 + r, y2 - r, 90.0, 180.0),
        (x1 + r, y1 + r, 180.0, 270.0),
    ]:
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            pts.append(cx + r * math.cos(a))
            pts.append(cy + r * math.sin(a))
    return canvas.create_polygon(pts, **kw)


def _text_metrics(text: str, font) -> tuple[int, int]:
    f = tkfont.Font(font=font)
    return f.measure(text), f.metrics("linespace")


# --- Кнопка со скруглёнными углами -------------------------------------------

class RoundedButton(tk.Canvas):
    """Кнопка-таблетка с иконкой и текстом, со состояниями hover/pressed.

    Виды (``kind``): ``primary``, ``secondary``, ``ghost``, ``danger``.
    """

    _STYLES = {
        "primary": {
            "bg": COLORS["primary"], "fg": COLORS["white"],
            "hover": COLORS["primary_hover"], "pressed": COLORS["primary_2"],
            "border": None,
        },
        "secondary": {
            "bg": COLORS["surface_2"], "fg": COLORS["text"],
            "hover": COLORS["surface_3"], "pressed": COLORS["surface_3"],
            "border": COLORS["border_strong"],
        },
        "ghost": {
            "bg": None, "fg": COLORS["text_dim"],
            "hover": COLORS["surface_2"], "pressed": COLORS["surface_3"],
            "border": None,
        },
        "danger": {
            "bg": COLORS["error"], "fg": COLORS["white"],
            "hover": "#FF7189", "pressed": "#E8486A",
            "border": None,
        },
    }

    def __init__(self, master: tk.Misc, text: str = "",
                 command: Optional[Callable[[], None]] = None,
                 icon: Optional[str] = None, kind: str = "primary",
                 height: int = 36, padx: int = 16, icon_size: int = 17,
                 font=None, parent_bg: Optional[str] = None,
                 **kw) -> None:
        self._text = text
        self._icon = icon
        self._kind = kind
        self._command = command
        self._height = height
        self._padx = padx
        self._icon_size = icon_size
        self._font = font or FONTS["body_bold"]
        self._icons: Optional[Icons] = None
        self._enabled = True
        self._hover = False
        self._pressed = False

        style = self._STYLES[kind]
        # Фон канвы — фон родителя (прозрачные скруглённые углы).
        try:
            base = parent_bg or master.cget("bg")
        except Exception:  # noqa: BLE001
            base = parent_bg or COLORS["bg"]
        self._bg = base

        # Ширина под содержимое (+ запас против обрезки текста из-за DPI).
        text_w, _ = _text_metrics(text, self._font)
        width = padx * 2
        if icon:
            width += icon_size + 8
        width += text_w + 8

        super().__init__(master, width=width, height=height,
                         bg=self._bg, highlightthickness=0, bd=0,
                         cursor="hand2", **kw)
        self._width = width
        self._redraw()
        self._bind_events()

    def set_icons(self, icons: Icons) -> None:
        self._icons = icons
        self._redraw()

    def _bind_events(self) -> None:
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _on_enter(self, _e) -> None:
        if self._enabled:
            self._hover = True
            self._redraw()

    def _on_leave(self, _e) -> None:
        self._hover = False
        self._pressed = False
        self._redraw()

    def _on_press(self, _e) -> None:
        if self._enabled:
            self._pressed = True
            self._redraw()

    def _on_release(self, _e) -> None:
        if self._enabled and self._pressed:
            self._pressed = False
            self._redraw()
            if self._command:
                self._command()

    def _current_style(self):
        style = self._STYLES[self._kind]
        bg = style["bg"] or self._bg
        fg = style["fg"]
        border = style["border"]
        if self._pressed:
            bg = style["pressed"] or bg
        elif self._hover:
            bg = style["hover"] or bg
        if not self._enabled:
            bg = COLORS["surface_2"] if style["bg"] else self._bg
            fg = COLORS["text_faint"]
            border = None
        return bg, fg, border

    def _redraw(self) -> None:
        self.delete("all")
        bg, fg, border = self._current_style()
        r = self._height / 2
        style = self._STYLES[self._kind]
        if style["bg"] is not None or self._hover or self._pressed:
            _round_rect(self, 0.5, 0.5, self._width - 0.5,
                        self._height - 0.5, r, fill=bg, outline=bg)
        if border:
            _round_rect(self, 0.5, 0.5, self._width - 0.5,
                        self._height - 0.5, r, fill=bg, outline=border)

        x = self._padx
        cy = self._height / 2
        if self._icon and self._icons:
            self.create_image(x + self._icon_size / 2, cy,
                              image=self._icons.photo(self._icon,
                                                      self._icon_size, fg))
            x += self._icon_size + 8
        if self._text:
            self.create_text(x, cy, text=self._text, fill=fg,
                             font=self._font, anchor="w")

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._redraw()


# --- Кнопка только с иконкой -------------------------------------------------

class IconButton(RoundedButton):
    """Квадратная кнопка с одной иконкой."""

    def __init__(self, master: tk.Misc, icon: str,
                 command: Optional[Callable[[], None]] = None,
                 kind: str = "ghost", size: int = 34, icon_size: int = 18,
                 parent_bg: Optional[str] = None, **kw) -> None:
        super().__init__(master, text="", icon=icon, command=command,
                         kind=kind, height=size, padx=(size - icon_size) // 2,
                         icon_size=icon_size, parent_bg=parent_bg, **kw)
        self.configure(width=size)
        self._width = size
        self._redraw()


# --- Бейдж-статус ------------------------------------------------------------

class Badge(tk.Canvas):
    """Пилюля с цветной точкой и текстом (статус, уверенность, тип вопроса)."""

    _KINDS = {
        "success": (COLORS["success"], COLORS["success_dim"]),
        "warning": (COLORS["warning"], COLORS["warning_dim"]),
        "error": (COLORS["error"], COLORS["error_dim"]),
        "info": (COLORS["info"], COLORS["info_dim"]),
        "accent": (COLORS["primary"], COLORS["primary_dim"]),
        "neutral": (COLORS["text_dim"], COLORS["surface_2"]),
    }

    def __init__(self, master: tk.Misc, text: str, kind: str = "neutral",
                 height: int = 22, dot: bool = True, icon: Optional[str] = None,
                 icons: Optional[Icons] = None, font=None, **kw) -> None:
        self._text = text
        self._kind = kind
        self._height = height
        self._dot = dot
        self._icon = icon
        self._icons = icons
        self._font = font or FONTS["small_bold"]

        fg, bg = self._KINDS.get(kind, self._KINDS["neutral"])
        self._fg = fg
        self._bg = bg

        text_w, _ = _text_metrics(text, self._font)
        pad = height // 2
        width = pad * 2 + text_w
        if icon:
            width += height - 6 + 4
        elif dot:
            width += 6 + 6

        super().__init__(master, width=width, height=height,
                         bg=master.cget("bg"), highlightthickness=0, bd=0, **kw)
        self._width = width
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        _round_rect(self, 0.5, 0.5, self._width - 0.5, self._height - 0.5,
                    self._height / 2, fill=self._bg, outline=self._bg)
        x = self._height // 2
        cy = self._height / 2
        if self._icon and self._icons:
            self.create_image(x + 8, cy, image=self._icons.photo(
                self._icon, self._height - 6, self._fg))
            x += self._height - 6 + 6
        elif self._dot:
            r = 3
            self.create_oval(x - r, cy - r, x + r, cy + r,
                             fill=self._fg, outline=self._fg)
            x += 6 + 6
        self.create_text(x, cy, text=self._text, fill=self._fg,
                         font=self._font, anchor="w")

    def set(self, text: Optional[str] = None, kind: Optional[str] = None) -> None:
        if kind is not None:
            self._kind = kind
            self._fg, self._bg = self._KINDS.get(kind, self._KINDS["neutral"])
        if text is not None:
            self._text = text
        text_w, _ = _text_metrics(self._text, self._font)
        pad = self._height // 2
        extra = 0
        if self._icon:
            extra = self._height - 6 + 4
        elif self._dot:
            extra = 6 + 6
        self._width = pad * 2 + text_w + extra
        self.configure(width=self._width)
        self._redraw()


# --- Переключатель (switch) --------------------------------------------------

class Switch(tk.Canvas):
    """Компактный переключатель вкл/выкл в виде таблетки с ползунком."""

    def __init__(self, master: tk.Misc, value: bool = True,
                 command: Optional[Callable[[bool], None]] = None,
                 width: int = 40, height: int = 22, **kw) -> None:
        self._value = value
        self._command = command
        self._width = width
        self._height = height
        super().__init__(master, width=width, height=height,
                         bg=master.cget("bg"), highlightthickness=0, bd=0,
                         cursor="hand2", **kw)
        self.bind("<Button-1>", self._toggle)
        self._redraw()

    def _toggle(self, _e) -> None:
        self._value = not self._value
        self._redraw()
        if self._command:
            self._command(self._value)

    def _redraw(self) -> None:
        self.delete("all")
        r = self._height / 2
        track = COLORS["primary"] if self._value else COLORS["border"]
        _round_rect(self, 0, 0, self._width, self._height, r,
                    fill=track, outline=track)
        knob_r = r - 3
        cy = self._height / 2
        if self._value:
            cx = self._width - knob_r - 3
        else:
            cx = knob_r + 3
        self.create_oval(cx - knob_r, cy - knob_r, cx + knob_r, cy + knob_r,
                         fill=COLORS["white"], outline=COLORS["white"])

    def get(self) -> bool:
        return self._value

    def set(self, value: bool) -> None:
        self._value = value
        self._redraw()


# --- Переключаемый «чип» -----------------------------------------------------

class ToggleChip(tk.Canvas):
    """Переключаемая пилюля (например, выбор языка или параметра)."""

    def __init__(self, master: tk.Misc, text: str, active: bool = True,
                 command: Optional[Callable[[bool], None]] = None,
                 icon: Optional[str] = None, icons: Optional[Icons] = None,
                 height: int = 30, **kw) -> None:
        self._text = text
        self._active = active
        self._command = command
        self._icon = icon
        self._icons = icons
        self._height = height
        self._font = FONTS["small_bold"]

        text_w, _ = _text_metrics(text, self._font)
        padx = height // 2
        width = padx * 2 + text_w + (height - 4 if icon else 0)

        super().__init__(master, width=width, height=height,
                         bg=master.cget("bg"), highlightthickness=0, bd=0,
                         cursor="hand2", **kw)
        self._width = width
        self.bind("<Button-1>", self._toggle)
        self._redraw()

    def _toggle(self, _e) -> None:
        self._active = not self._active
        self._redraw()
        if self._command:
            self._command(self._active)

    def _redraw(self) -> None:
        self.delete("all")
        if self._active:
            bg = COLORS["primary_dim"]
            fg = COLORS["primary"]
            outline = COLORS["primary"]
        else:
            bg = COLORS["surface_2"]
            fg = COLORS["text_faint"]
            outline = COLORS["border"]
        _round_rect(self, 0.5, 0.5, self._width - 0.5, self._height - 0.5,
                    self._height / 2, fill=bg, outline=outline)
        x = self._height // 2
        cy = self._height / 2
        if self._icon and self._icons:
            self.create_image(x + (self._height - 4) / 2, cy,
                              image=self._icons.photo(self._icon,
                                                      self._height - 6, fg))
            x += self._height - 4
        self.create_text(x, cy, text=self._text, fill=fg,
                         font=self._font, anchor="w")

    def get(self) -> bool:
        return self._active

    def set(self, active: bool) -> None:
        self._active = active
        self._redraw()


# --- Карточка ----------------------------------------------------------------

class Card(tk.Frame):
    """Панель-карточка с фоном поверхности и внутренними отступами."""

    def __init__(self, master: tk.Misc, padx: int = 16, pady: int = 16,
                 bg: str = COLORS["surface"], **kw) -> None:
        super().__init__(master, bg=bg, highlightthickness=1,
                         highlightbackground=COLORS["border"], bd=0, **kw)
        self.padx = padx
        self.pady = pady

    def inner(self) -> tk.Frame:
        """Вернуть внутренний фрейм с отступами для размещения контента."""
        body = tk.Frame(self, bg=self.cget("bg"))
        body.pack(fill="both", expand=True, padx=self.padx, pady=self.pady)
        return body


# --- Прогресс-бар ------------------------------------------------------------

class ProgressBar(tk.Canvas):
    """Определённый прогресс-бар."""

    def __init__(self, master: tk.Misc, width: int = 240, height: int = 8,
                 bg: str = COLORS["surface_2"], **kw) -> None:
        super().__init__(master, width=width, height=height,
                         bg=master.cget("bg"), highlightthickness=0, bd=0, **kw)
        self._width = width
        self._height = height
        self._track = bg
        self._fraction = 0.0
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        r = self._height / 2
        _round_rect(self, 0, 0, self._width, self._height, r,
                    fill=self._track, outline=self._track)
        fill_w = self._width * self._fraction
        if fill_w > 2:
            _round_rect(self, 0, 0, fill_w, self._height, r,
                        fill=COLORS["primary"], outline=COLORS["primary"])

    def set(self, fraction: float) -> None:
        self._fraction = max(0.0, min(1.0, fraction))
        self._redraw()


# --- Прокручиваемая область --------------------------------------------------

class ScrollableFrame(tk.Frame):
    """Прокручиваемая по вертикали область для списков (вопросы, история).

    Контент размещается во фрейме ``inner``, доступном после создания.
    """

    def __init__(self, master: tk.Misc, bg: str = COLORS["bg"], **kw) -> None:
        super().__init__(master, bg=bg, **kw)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = tk.Scrollbar(self, orient="vertical",
                                      command=self.canvas.yview, relief="flat")
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window((0, 0), window=self.inner,
                                                 anchor="nw")

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        # Прокрутка колесом мыши — глобальная привязка с проверкой позиции.
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel, add="+")

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

    def _on_inner_configure(self, _event) -> None:
        self._update_scrollregion()

    def _update_scrollregion(self) -> None:
        self.update_idletasks()
        width = self.inner.winfo_width()
        height = self.inner.winfo_height()
        self.canvas.configure(scrollregion=(0, 0, width, height))
        # Скрыть скроллбар, если контент помещается целиком.
        if height <= self.canvas.winfo_height():
            if self.scrollbar.winfo_ismapped():
                self.scrollbar.pack_forget()
        elif not self.scrollbar.winfo_ismapped():
            self.scrollbar.pack(side="right", fill="y")

    def _on_canvas_configure(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _on_mousewheel(self, event) -> None:
        """Прокручивать, только если указатель над списком и есть что скроллить."""
        widget = self.winfo_containing(event.x_root, event.y_root)
        while widget is not None:
            if widget is self:
                if self.inner.winfo_height() > self.canvas.winfo_height():
                    self.canvas.yview_scroll(int(-event.delta / 120), "units")
                return
            widget = widget.master

    def refresh(self) -> None:
        """Пересчитать scrollregion и зафиксировать прокрутку в начале."""
        self._update_scrollregion()
        self.canvas.yview_moveto(0)

    def clear(self) -> None:
        """Удалить всё содержимое области и сбросить прокрутку в начало."""
        for child in self.inner.winfo_children():
            child.destroy()
        self.canvas.yview_moveto(0)
        self.canvas.configure(scrollregion=(0, 0, 0, 0))
