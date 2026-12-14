"""Главное окно приложения: PDF → текст → вопросы и опросы.

Каркас графического интерфейса на Tkinter, связанный с модулями проекта:

- :mod:`src.ocr` — извлечение текста и OCR;
- :mod:`src.analysis` — генерация вопросов, тем и понятий через LLM;
- ``pdf_uploader`` — локальное хранилище документов.

Три раздела: «Документ» (загрузка и распознавание PDF), «Вопросы» (генерация
вопросов по тексту) и «История» (список загруженных документов). Обработка и
генерация выполняются в фоновых потоках, чтобы интерфейс не зависал.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

from PIL import Image, ImageTk

from .theme import COLORS, FONTS, PAD
from .widgets import (Badge, Card, IconButton, Icons, ProgressBar,
                      RoundedButton, ScrollableFrame, Switch, ToggleChip,
                      _round_rect)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DOCUMENTS_DIR = PROJECT_ROOT / "documents"
EXPORTS_DIR = PROJECT_ROOT / "exports"

# Статусы интерфейса (для бейджа и статус-бара)
STATUS_IDLE = ("Готов", "neutral")
STATUS_READY = ("Файл загружен", "accent")
STATUS_PROCESSING = ("Обработка…", "info")
STATUS_DONE = ("Готово", "success")
STATUS_ERROR = ("Ошибка", "error")

# Метки типов вопросов и назначений
TYPE_LABELS = {
    "single_choice": ("Один вариант", "info"),
    "multi_choice": ("Несколько вариантов", "accent"),
    "scale": ("Шкала 1–5", "warning"),
    "open": ("Открытый", "success"),
}
PURPOSE_LABELS = {
    "knowledge_check": ("Проверка знаний", "accent"),
    "survey": ("Опрос", "info"),
}


class App:
    """Основной класс приложения: собирает окно и управляет состоянием."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.icons = Icons(root)

        # --- Состояние ---
        self.file_path: Path | None = None
        self.result = None           # DocumentResult
        self.question_set = None     # QuestionSet
        self.page_index: int = 0
        self.langs = {"rus": True, "eng": True}
        self.ocr_enabled = True
        self.preprocess = {
            "grayscale": True, "denoise": True,
            "binarize": True, "deskew": True,
        }
        # Параметры генерации вопросов
        self.mode: str = "marketing"
        self.purpose: str = "knowledge_check"
        self.q_count: int = 10
        self.language: str = "ru"
        self.use_judge: bool = True

        self._worker: threading.Thread | None = None
        self._queue: queue.Queue = queue.Queue()
        self._q_worker: threading.Thread | None = None
        self._q_queue: queue.Queue = queue.Queue()
        self._db_queue: queue.Queue = queue.Queue()
        self._preview_photo: ImageTk.PhotoImage | None = None
        self._wrap_labels: list = []   # (Label, отступ) для переноса текста

        self._build()
        self._show_empty_state()

    # --- Сборка интерфейса ---------------------------------------------------

    def _build(self) -> None:
        self.root.title("AI As For Me — вопросы и опросы из PDF")
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        width = min(1180, int(sw * 0.92))
        height = min(800, int(sh * 0.90))
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(900, 600)
        self.root.configure(bg=COLORS["bg"])

        self._build_sidebar()
        main = tk.Frame(self.root, bg=COLORS["bg"])
        main.pack(side="left", fill="both", expand=True)
        self.main = main

        self._build_header(main)
        self._build_content(main)
        self._build_statusbar(main)

    def _build_sidebar(self) -> None:
        sidebar = tk.Frame(self.root, bg=COLORS["bg_alt"], width=224)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        brand = tk.Frame(sidebar, bg=COLORS["bg_alt"])
        brand.pack(fill="x", padx=18, pady=(22, 6))
        tk.Label(brand, image=self.icons.logo(38), bg=COLORS["bg_alt"]).pack(
            side="left")
        brand_text = tk.Frame(brand, bg=COLORS["bg_alt"])
        brand_text.pack(side="left", padx=(12, 0))
        tk.Label(brand_text, text="AI As For Me", font=FONTS["h2"],
                 bg=COLORS["bg_alt"], fg=COLORS["text"]).pack(anchor="w")
        tk.Label(brand_text, text="PDF · OCR · Вопросы", font=FONTS["tiny"],
                 bg=COLORS["bg_alt"], fg=COLORS["text_faint"]).pack(anchor="w")

        nav = tk.Frame(sidebar, bg=COLORS["bg_alt"])
        nav.pack(fill="x", padx=12, pady=(18, 0))
        self._nav_buttons: dict[str, tk.Canvas] = {}
        self._nav_icons: dict[str, str] = {}
        self._nav_active = {"Документ": True, "Вопросы": False,
                            "Библиотека": False, "История": False}
        self._build_nav_item(nav, "documents", "Документ")
        self._build_nav_item(nav, "sparkles", "Вопросы")
        self._build_nav_item(nav, "folder", "Библиотека")
        self._build_nav_item(nav, "history", "История")

        footer = tk.Frame(sidebar, bg=COLORS["bg_alt"])
        footer.pack(side="bottom", fill="x", padx=18, pady=18)
        tk.Label(footer, text="AI Project", font=FONTS["tiny"],
                 bg=COLORS["bg_alt"], fg=COLORS["text_faint"]).pack(anchor="w")
        tk.Label(footer, text="v0.4", font=FONTS["tiny"],
                 bg=COLORS["bg_alt"], fg=COLORS["text_faint"]).pack(anchor="w")

    def _build_nav_item(self, parent: tk.Frame, icon: str, label: str) -> None:
        item = tk.Canvas(parent, height=38, bg=COLORS["bg_alt"],
                         highlightthickness=0, bd=0, cursor="hand2")
        item.pack(fill="x", pady=2)
        self._nav_buttons[label] = item
        self._nav_icons[label] = icon
        item.bind("<Enter>", lambda e, l=label, i=item:
                  self._draw_nav_item(i, l, True))
        item.bind("<Leave>", lambda e, l=label, i=item:
                  self._draw_nav_item(i, l, False))
        item.bind("<Button-1>", lambda e, l=label: self._switch_view(l))
        item.bind("<Configure>", lambda e, i=item, l=label:
                  self._draw_nav_item(i, l, False))
        self._draw_nav_item(item, label, False)

    def _draw_nav_item(self, canvas: tk.Canvas, label: str, hover: bool) -> None:
        canvas.delete("all")
        active = self._nav_active.get(label, False)
        w = canvas.winfo_width()
        if w <= 1:
            w = 200
        if active:
            _round_rect(canvas, 0, 0, w, 38, 10,
                        fill=COLORS["primary_dim"], outline=COLORS["primary_dim"])
            fg = COLORS["text"]
        elif hover:
            _round_rect(canvas, 0, 0, w, 38, 10,
                        fill=COLORS["surface_2"], outline=COLORS["surface_2"])
            fg = COLORS["text"]
        else:
            fg = COLORS["text_dim"]
        canvas.create_image(22, 19,
                            image=self.icons.photo(self._nav_icons[label], 18, fg))
        canvas.create_text(44, 19, text=label, anchor="w",
                           font=FONTS["body_bold"], fill=fg)

    def _set_active_nav(self, key: str) -> None:
        self._nav_active = {k: (k == key) for k in self._nav_active}
        for label, canvas in self._nav_buttons.items():
            self._draw_nav_item(canvas, label, False)

    def _switch_view(self, key: str) -> None:
        self._set_active_nav(key)
        self.document_view.pack_forget()
        self.questions_view.pack_forget()
        self.library_view.pack_forget()
        self.history_view.pack_forget()
        if key == "Документ":
            self.document_view.pack(fill="both", expand=True)
        elif key == "Вопросы":
            self.questions_view.pack(fill="both", expand=True)
            self._refresh_questions_view()
        elif key == "Библиотека":
            self.library_view.pack(fill="both", expand=True)
            self._refresh_library()
        elif key == "История":
            self.history_view.pack(fill="both", expand=True)
            self._refresh_history()

    def _build_header(self, parent: tk.Frame) -> None:
        header = tk.Frame(parent, bg=COLORS["bg"], padx=PAD["page"])
        header.pack(fill="x", pady=(18, 0))
        left = tk.Frame(header, bg=COLORS["bg"])
        left.pack(side="left")
        tk.Label(left, text="Распознавание и вопросы", font=FONTS["title"],
                 bg=COLORS["bg"], fg=COLORS["text"]).pack(anchor="w")
        tk.Label(left, text="Извлечение текста, OCR и генерация вопросов",
                 font=FONTS["small"], bg=COLORS["bg"],
                 fg=COLORS["text_dim"]).pack(anchor="w")

        right = tk.Frame(header, bg=COLORS["bg"])
        right.pack(side="right")
        self.status_badge = Badge(right, text="Готов", kind="neutral")
        self.status_badge.pack(side="left", padx=(0, 10))
        self.btn_clear = RoundedButton(right, text="Очистить", icon="trash",
                                       kind="ghost", command=self._clear)
        self.btn_clear.pack(side="left", padx=4)
        self.btn_save = RoundedButton(right, text="Сохранить .txt", icon="save",
                                      kind="secondary", command=self._save_text)
        self.btn_save.pack(side="left", padx=4)
        self._set_icons([self.btn_clear, self.btn_save])
        self.btn_save.set_enabled(False)

    def _set_icons(self, buttons) -> None:
        for b in buttons:
            b.set_icons(self.icons)

    def _build_content(self, parent: tk.Frame) -> None:
        content = tk.Frame(parent, bg=COLORS["bg"])
        content.pack(fill="both", expand=True, padx=PAD["page"], pady=16)
        self.content = content

        # --- Раздел «Документ» ---
        self.document_view = tk.Frame(content, bg=COLORS["bg"])
        self.empty_frame = tk.Frame(self.document_view, bg=COLORS["bg"])
        self._build_dropzone(self.empty_frame)
        self._build_hints(self.empty_frame)

        self.file_card = Card(self.document_view)
        self.options_card = Card(self.document_view)
        self.results_card = Card(self.document_view, pady=12)
        self._build_file_card()
        self._build_options()
        self._build_results()

        # --- Раздел «Вопросы» ---
        self.questions_view = tk.Frame(content, bg=COLORS["bg"])
        self._build_questions_view(self.questions_view)

        # --- Раздел «Библиотека» ---
        self.library_view = tk.Frame(content, bg=COLORS["bg"])
        self._build_library_view(self.library_view)

        # --- Раздел «История» ---
        self.history_view = tk.Frame(content, bg=COLORS["bg"])
        self._build_history_view(self.history_view)

        self.document_view.pack(fill="both", expand=True)

    def _build_dropzone(self, parent: tk.Frame) -> None:
        zone = tk.Canvas(parent, height=210, bg=COLORS["surface"],
                         highlightthickness=0, bd=0, cursor="hand2")
        zone.pack(fill="x", pady=(10, 0))

        def redraw(hover: bool = False) -> None:
            zone.delete("all")
            w = zone.winfo_width()
            h = zone.winfo_height()
            color = COLORS["primary"] if hover else COLORS["border_strong"]
            dash = (8, 6) if not hover else (1, 1)
            _round_rect(zone, 6, 6, w - 6, h - 6, 14, fill="", outline=color,
                        width=2, dash=dash)
            cx = w // 2
            cy = h // 2
            zone.create_image(cx, cy - 26,
                              image=self.icons.photo("upload", 44,
                                                     COLORS["primary"]))
            zone.create_text(cx, cy + 18, text="Перетащите PDF сюда",
                             font=FONTS["h1"], fill=COLORS["text"])
            zone.create_text(cx, cy + 40, text="или нажмите, чтобы выбрать файл",
                             font=FONTS["small"], fill=COLORS["text_dim"])

        zone.bind("<Configure>", lambda e: redraw())
        zone.bind("<Enter>", lambda e: redraw(True))
        zone.bind("<Leave>", lambda e: redraw(False))
        zone.bind("<Button-1>", lambda e: self._choose_file())
        self.dropzone = zone

    def _build_hints(self, parent: tk.Frame) -> None:
        hints = tk.Frame(parent, bg=COLORS["bg"])
        hints.pack(fill="x", pady=18)
        data = [
            ("text", "Текстовый слой", "Извлечение текста из PDF"),
            ("scan", "OCR для сканов", "Распознавание отсканированных страниц"),
            ("sparkles", "Вопросы", "Генерация вопросов и опросов"),
        ]
        for icon, title, sub in data:
            card = Card(hints, padx=14, pady=14)
            card.pack(side="left", fill="both", expand=True, padx=5)
            body = card.inner()
            row = tk.Frame(body, bg=COLORS["surface"])
            row.pack(fill="x")
            tk.Label(row, image=self.icons.photo(icon, 20, COLORS["primary"]),
                     bg=COLORS["surface"]).pack(side="left")
            txt = tk.Frame(row, bg=COLORS["surface"])
            txt.pack(side="left", padx=(10, 0))
            tk.Label(txt, text=title, font=FONTS["small_bold"],
                     bg=COLORS["surface"], fg=COLORS["text"]).pack(anchor="w")
            tk.Label(txt, text=sub, font=FONTS["tiny"],
                     bg=COLORS["surface"], fg=COLORS["text_faint"]).pack(
                anchor="w")

    def _build_file_card(self) -> None:
        body = self.file_card.inner()
        row = tk.Frame(body, bg=COLORS["surface"])
        row.pack(fill="x")
        tk.Label(row, image=self.icons.photo("file", 34, COLORS["primary"]),
                 bg=COLORS["surface"]).pack(side="left")

        info = tk.Frame(row, bg=COLORS["surface"])
        info.pack(side="left", fill="x", expand=True, padx=12)
        self.file_name_label = tk.Label(info, text="", font=FONTS["h1"],
                                        bg=COLORS["surface"], fg=COLORS["text"])
        self.file_name_label.pack(anchor="w")
        self.file_meta_label = tk.Label(info, text="", font=FONTS["small"],
                                        bg=COLORS["surface"],
                                        fg=COLORS["text_dim"])
        self.file_meta_label.pack(anchor="w")
        self.file_badges = tk.Frame(info, bg=COLORS["surface"])
        self.file_badges.pack(anchor="w", pady=(6, 0))

        actions = tk.Frame(row, bg=COLORS["surface"])
        actions.pack(side="right")
        self.btn_process = RoundedButton(actions, text="Распознать",
                                         icon="scan", kind="primary",
                                         command=self._start_processing)
        self.btn_process.pack(side="left", padx=(0, 6))
        self.btn_change = RoundedButton(actions, text="Сменить", icon="folder",
                                        kind="secondary",
                                        command=self._choose_file)
        self.btn_change.pack(side="left")
        self._set_icons([self.btn_process, self.btn_change])

    def _build_options(self) -> None:
        body = self.options_card.inner()
        title_row = tk.Frame(body, bg=COLORS["surface"])
        title_row.pack(fill="x")
        tk.Label(title_row, text="Параметры распознавания", font=FONTS["h2"],
                 bg=COLORS["surface"], fg=COLORS["text"]).pack(side="left")

        lang_row = tk.Frame(body, bg=COLORS["surface"])
        lang_row.pack(fill="x", pady=(12, 0))
        tk.Label(lang_row, text="Язык OCR", font=FONTS["small"],
                 bg=COLORS["surface"], fg=COLORS["text_dim"]).pack(side="left",
                                                                   padx=(0, 12))
        self.chip_rus = ToggleChip(lang_row, text="Русский", active=True,
                                   icons=self.icons,
                                   command=lambda v: self.langs.__setitem__(
                                       "rus", v))
        self.chip_rus.pack(side="left", padx=4)
        self.chip_eng = ToggleChip(lang_row, text="English", active=True,
                                   icons=self.icons,
                                   command=lambda v: self.langs.__setitem__(
                                       "eng", v))
        self.chip_eng.pack(side="left", padx=4)

        ocr_row = tk.Frame(body, bg=COLORS["surface"])
        ocr_row.pack(fill="x", pady=(14, 0))
        left = tk.Frame(ocr_row, bg=COLORS["surface"])
        left.pack(side="left")
        tk.Label(left, text="Распознавать сканы (OCR)", font=FONTS["body"],
                 bg=COLORS["surface"], fg=COLORS["text"]).pack(anchor="w")
        tk.Label(left, text="Требуется Tesseract OCR", font=FONTS["tiny"],
                 bg=COLORS["surface"], fg=COLORS["text_faint"]).pack(anchor="w")
        self.switch_ocr = Switch(ocr_row, value=True,
                                 command=self._on_ocr_toggle)
        self.switch_ocr.pack(side="right")

        self.preproc_frame = tk.Frame(body, bg=COLORS["surface"])
        self.preproc_frame.pack(fill="x", pady=(12, 0))
        tk.Label(self.preproc_frame, text="Предобработка", font=FONTS["small"],
                 bg=COLORS["surface"], fg=COLORS["text_dim"]).pack(
            anchor="w", pady=(0, 6))
        chips = tk.Frame(self.preproc_frame, bg=COLORS["surface"])
        chips.pack(anchor="w")
        pre_options = [
            ("grayscale", "Оттенки серого"),
            ("denoise", "Шумоподавление"),
            ("binarize", "Бинаризация"),
            ("deskew", "Выравнивание"),
        ]
        for key, label in pre_options:
            chip = ToggleChip(chips, text=label, active=True, icons=self.icons,
                              command=lambda v, k=key:
                              self.preprocess.__setitem__(k, v))
            chip.pack(side="left", padx=3)

    def _build_results(self) -> None:
        body = self.results_card.inner()

        stats = tk.Frame(body, bg=COLORS["surface"])
        stats.pack(fill="x", pady=(0, 12))
        self.stat_pages = self._make_stat(stats, "Страниц", "0")
        self.stat_pages.pack(side="left", fill="x", expand=True, padx=4)
        self.stat_chars = self._make_stat(stats, "Символов", "0")
        self.stat_chars.pack(side="left", fill="x", expand=True, padx=4)
        self.stat_text = self._make_stat(stats, "Текстовый слой", "0")
        self.stat_text.pack(side="left", fill="x", expand=True, padx=4)
        self.stat_ocr = self._make_stat(stats, "Сканы (OCR)", "0")
        self.stat_ocr.pack(side="left", fill="x", expand=True, padx=4)

        body_row = tk.Frame(body, bg=COLORS["surface"])
        body_row.pack(fill="both", expand=True)

        preview = tk.Frame(body_row, bg=COLORS["surface_2"], width=300)
        preview.pack(side="left", fill="y", padx=(0, 12))
        preview.pack_propagate(False)
        # Навигация по страницам — сверху, чтобы не срезалась в маленьком окне.
        nav = tk.Frame(preview, bg=COLORS["surface_2"])
        nav.pack(fill="x", pady=(8, 0))
        self.btn_prev = IconButton(nav, "chevron_left", self._prev_page,
                                   size=32, parent_bg=COLORS["surface_2"])
        self.btn_prev.pack(side="left", padx=2)
        self.page_entry = tk.Entry(
            nav, width=4, font=FONTS["small"], justify="center",
            bg=COLORS["surface"], fg=COLORS["text"],
            insertbackground=COLORS["text"], relief="flat", bd=0,
            highlightthickness=1, highlightbackground=COLORS["border"],
            highlightcolor=COLORS["primary"])
        self.page_entry.pack(side="left", padx=2, ipady=2)
        self.page_entry.bind("<Return>", self._jump_to_page)
        self.page_total = tk.Label(nav, text="/ 0", font=FONTS["small"],
                                   bg=COLORS["surface_2"],
                                   fg=COLORS["text_dim"])
        self.page_total.pack(side="left", padx=(0, 2))
        self.btn_next = IconButton(nav, "chevron_right", self._next_page,
                                   size=32, parent_bg=COLORS["surface_2"])
        self.btn_next.pack(side="left", padx=2)
        self._set_icons([self.btn_prev, self.btn_next])
        self.page_badge = Badge(nav, text="—", kind="neutral")
        self.page_badge.pack(side="left", padx=(2, 0))
        self.preview_canvas = tk.Canvas(preview, bg=COLORS["surface_2"],
                                        highlightthickness=0, height=60)
        self.preview_canvas.pack(fill="both", expand=True, padx=8, pady=8)

        text_col = tk.Frame(body_row, bg=COLORS["surface"])
        text_col.pack(side="left", fill="both", expand=True)

        toolbar = tk.Frame(text_col, bg=COLORS["surface"])
        toolbar.pack(fill="x", pady=(0, 8))
        self.confidence_badge = Badge(toolbar, text="", kind="neutral")
        self.confidence_badge.pack(side="left")
        self.char_label = tk.Label(toolbar, text="", font=FONTS["small"],
                                   bg=COLORS["surface"], fg=COLORS["text_dim"])
        self.char_label.pack(side="left", padx=10)
        self.btn_copy = RoundedButton(toolbar, text="Копировать", icon="copy",
                                      kind="secondary", height=30,
                                      command=self._copy_text)
        self.btn_copy.pack(side="right", padx=3)
        self._set_icons([self.btn_copy])

        text_frame = tk.Frame(text_col, bg=COLORS["surface_2"],
                              highlightthickness=1,
                              highlightbackground=COLORS["border"])
        text_frame.pack(fill="both", expand=True)
        self.text_widget = tk.Text(text_frame, bg=COLORS["surface_2"],
                                   fg=COLORS["text"],
                                   insertbackground=COLORS["text"],
                                   font=FONTS["mono"], wrap="word",
                                   relief="flat", bd=0, padx=12, pady=12,
                                   height=5, state="disabled")
        scroll = tk.Scrollbar(text_frame, command=self.text_widget.yview,
                              relief="flat")
        self.text_widget.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text_widget.pack(side="left", fill="both", expand=True)

    def _build_questions_view(self, parent: tk.Frame) -> None:
        header = tk.Frame(parent, bg=COLORS["bg"])
        header.pack(fill="x", pady=(4, 8))
        tk.Label(header, text="Вопросы по документу", font=FONTS["h1"],
                 bg=COLORS["bg"], fg=COLORS["text"]).pack(side="left")
        self.btn_gen = RoundedButton(header, text="Сгенерировать",
                                     icon="sparkle", kind="primary",
                                     command=self._start_questions)
        self.btn_gen.pack(side="right")
        self._set_icons([self.btn_gen])

        # Действия с готовым набором вопросов
        actions = tk.Frame(parent, bg=COLORS["bg"])
        actions.pack(fill="x", pady=(0, 8))
        self.btn_export = RoundedButton(actions, text="Сохранить вопросы",
                                        icon="save", kind="secondary",
                                        height=32,
                                        command=self._export_questions)
        self.btn_export.pack(side="left", padx=(0, 6))
        self.btn_library = RoundedButton(actions, text="В библиотеку",
                                         icon="folder", kind="secondary",
                                         height=32,
                                         command=self._save_to_library)
        self.btn_library.pack(side="left", padx=(0, 6))
        self.btn_db = RoundedButton(actions, text="В базу данных",
                                    icon="save", kind="secondary",
                                    height=32, command=self._save_to_db)
        self.btn_db.pack(side="left", padx=(0, 6))
        self._set_icons([self.btn_export, self.btn_library, self.btn_db])
        self.btn_export.set_enabled(False)
        self.btn_library.set_enabled(False)
        self.btn_db.set_enabled(False)

        # Настройки генерации
        settings = Card(parent, padx=14, pady=10)
        settings.pack(fill="x", pady=(0, 8))
        body = settings.inner()

        row1 = tk.Frame(body, bg=COLORS["surface"])
        row1.pack(fill="x", pady=(0, 8))
        tk.Label(row1, text="Область", font=FONTS["small"],
                 bg=COLORS["surface"], fg=COLORS["text_dim"]).pack(
            side="left", padx=(0, 8))
        self._mode_chips = self._make_radio(
            row1, [("Маркетинг", "marketing"), ("Социология", "sociology")],
            self.mode, self._on_mode_select)
        tk.Label(row1, text="Назначение", font=FONTS["small"],
                 bg=COLORS["surface"], fg=COLORS["text_dim"]).pack(
            side="left", padx=(16, 8))
        self._purpose_chips = self._make_radio(
            row1, [("Проверка знаний", "knowledge_check"),
                   ("Опрос", "survey")],
            self.purpose, self._on_purpose_select)

        row2 = tk.Frame(body, bg=COLORS["surface"])
        row2.pack(fill="x")
        tk.Label(row2, text="Вопросов", font=FONTS["small"],
                 bg=COLORS["surface"], fg=COLORS["text_dim"]).pack(
            side="left", padx=(0, 8))
        self.count_entry = tk.Entry(
            row2, width=5, font=FONTS["small"], justify="center",
            bg=COLORS["surface"], fg=COLORS["text"],
            insertbackground=COLORS["text"], relief="flat", bd=0,
            highlightthickness=1, highlightbackground=COLORS["border"],
            highlightcolor=COLORS["primary"])
        self.count_entry.pack(side="left", padx=2, ipady=2)
        self.count_entry.insert(0, str(self.q_count))
        self.count_entry.bind("<Return>", lambda e: self._start_questions())
        tk.Label(row2, text="Язык", font=FONTS["small"],
                 bg=COLORS["surface"], fg=COLORS["text_dim"]).pack(
            side="left", padx=(16, 8))
        self._lang_chips = self._make_radio(
            row2, [("Русский", "ru"), ("English", "en")],
            self.language, self._on_language_select)
        tk.Label(row2, text="Судья", font=FONTS["small"],
                 bg=COLORS["surface"], fg=COLORS["text_dim"]).pack(
            side="left", padx=(16, 8))
        self.switch_judge = Switch(row2, value=self.use_judge,
                                   command=lambda v: setattr(
                                       self, "use_judge", v))
        self.switch_judge.pack(side="left")

        self.questions_subtitle = tk.Label(parent, text="", font=FONTS["small"],
                                           bg=COLORS["bg"],
                                           fg=COLORS["text_dim"], anchor="w")
        self.questions_subtitle.pack(fill="x", pady=(0, 4))
        self.questions_status = tk.Label(parent, text="", font=FONTS["small"],
                                         bg=COLORS["bg"],
                                         fg=COLORS["text_dim"])
        self.questions_status.pack(fill="x", pady=(0, 6))

        # Сообщение/ошибка — фиксированная надпись, не входит в прокрутку.
        self.questions_message = tk.Label(parent, text="", font=FONTS["body"],
                                          bg=COLORS["bg"],
                                          fg=COLORS["text_dim"],
                                          justify="left", anchor="w")
        self.questions_message.pack(fill="x", pady=(0, 6))
        parent.bind("<Configure>", self._on_questions_view_resize)

        self.questions_list = ScrollableFrame(parent, bg=COLORS["bg"])
        self.questions_list.pack(fill="both", expand=True)
        self.questions_list.inner.bind("<Configure>", self._refresh_q_wraplength)

    def _make_radio(self, parent: tk.Frame, options, initial, command) -> dict:
        """Создать группу «чипов» с одиночным выбором (radio)."""
        chips: dict = {}
        for label, value in options:
            chip = ToggleChip(parent, text=label, active=(value == initial),
                              icons=self.icons,
                              command=lambda v, val=value:
                              command(val) if v else None)
            chip.pack(side="left", padx=2)
            chips[value] = chip
        return chips

    def _radio_set(self, chips: dict, selected) -> None:
        for value, chip in chips.items():
            chip.set(value == selected)

    def _on_mode_select(self, value: str) -> None:
        self.mode = value
        self._radio_set(self._mode_chips, value)

    def _on_purpose_select(self, value: str) -> None:
        self.purpose = value
        self._radio_set(self._purpose_chips, value)

    def _read_count(self) -> int:
        """Прочитать и проверить число вопросов из поля ввода (1–50)."""
        try:
            value = int(self.count_entry.get().strip())
        except ValueError:
            value = self.q_count
        value = max(1, min(value, 50))
        self.q_count = value
        return value

    def _on_language_select(self, value: str) -> None:
        self.language = value
        self._radio_set(self._lang_chips, value)

    def _build_history_view(self, parent: tk.Frame) -> None:
        header = tk.Frame(parent, bg=COLORS["bg"])
        header.pack(fill="x", pady=(4, 12))
        left = tk.Frame(header, bg=COLORS["bg"])
        left.pack(side="left")
        tk.Label(left, text="История документов", font=FONTS["h1"],
                 bg=COLORS["bg"], fg=COLORS["text"]).pack(anchor="w")
        tk.Label(left, text="PDF-файлы, загруженные в приложение",
                 font=FONTS["small"], bg=COLORS["bg"],
                 fg=COLORS["text_dim"]).pack(anchor="w")
        self.btn_refresh = RoundedButton(header, text="Обновить", icon="search",
                                         kind="secondary",
                                         command=self._refresh_history)
        self.btn_refresh.pack(side="right")
        self._set_icons([self.btn_refresh])

        self.history_list = ScrollableFrame(parent, bg=COLORS["bg"])
        self.history_list.pack(fill="both", expand=True)

    def _build_library_view(self, parent: tk.Frame) -> None:
        header = tk.Frame(parent, bg=COLORS["bg"])
        header.pack(fill="x", pady=(4, 12))
        left = tk.Frame(header, bg=COLORS["bg"])
        left.pack(side="left")
        tk.Label(left, text="Библиотека", font=FONTS["h1"],
                 bg=COLORS["bg"], fg=COLORS["text"]).pack(anchor="w")
        tk.Label(left, text="Сохранённые опросы и вопросы",
                 font=FONTS["small"], bg=COLORS["bg"],
                 fg=COLORS["text_dim"]).pack(anchor="w")
        self.btn_library_refresh = RoundedButton(
            header, text="Обновить", icon="search", kind="secondary",
            command=self._refresh_library)
        self.btn_library_refresh.pack(side="right")
        self._set_icons([self.btn_library_refresh])

        self.library_list = ScrollableFrame(parent, bg=COLORS["bg"])
        self.library_list.pack(fill="both", expand=True)

    def _make_stat(self, parent: tk.Frame, label: str, value: str) -> tk.Frame:
        box = tk.Frame(parent, bg=COLORS["surface_2"], highlightthickness=1,
                       highlightbackground=COLORS["border"])
        inner = tk.Frame(box, bg=COLORS["surface_2"])
        inner.pack(fill="both", expand=True, padx=12, pady=10)
        value_lbl = tk.Label(inner, text=value, font=FONTS["h1"],
                             bg=COLORS["surface_2"], fg=COLORS["text"])
        value_lbl.pack(anchor="w")
        tk.Label(inner, text=label, font=FONTS["tiny"], bg=COLORS["surface_2"],
                 fg=COLORS["text_faint"]).pack(anchor="w")
        box._value_label = value_lbl  # type: ignore[attr-defined]
        return box

    def _set_stat(self, stat, value: str) -> None:
        stat._value_label.configure(text=value)  # type: ignore[attr-defined]

    def _build_statusbar(self, parent: tk.Frame) -> None:
        bar = tk.Frame(parent, bg=COLORS["bg"], padx=PAD["page"], pady=10)
        bar.pack(side="bottom", fill="x")
        self.status_label = tk.Label(bar, text="Выберите PDF-файл, чтобы начать",
                                     font=FONTS["small"], bg=COLORS["bg"],
                                     fg=COLORS["text_dim"])
        self.status_label.pack(side="left")
        self.progress = ProgressBar(bar, width=220)
        self.progress.pack(side="right")

    # --- Управление состояниями ----------------------------------------------

    def _show_empty_state(self) -> None:
        self.file_card.pack_forget()
        self.options_card.pack_forget()
        self.results_card.pack_forget()
        self.empty_frame.pack(fill="both", expand=True)
        self._set_status(*STATUS_IDLE)

    def _show_loaded_state(self) -> None:
        self.empty_frame.pack_forget()
        self.results_card.pack_forget()
        self.file_card.pack(fill="x", pady=(0, PAD["gap"]))
        self.options_card.pack(fill="x", pady=(0, PAD["gap"]))
        self._set_status(*STATUS_READY)

    def _show_results(self) -> None:
        self.results_card.pack(fill="both", expand=True)
        self._set_status(*STATUS_DONE)

    def _set_status(self, text: str, kind: str) -> None:
        self.status_badge.set(text=text, kind=kind)
        self.status_label.configure(text=text)

    def _toast(self, message: str) -> None:
        self.status_label.configure(text=message)
        self.root.after(3000, lambda: self.status_label.configure(
            text=self._current_status_text()))

    def _current_status_text(self) -> str:
        return self.status_badge._text

    # --- Выбор и загрузка файла ----------------------------------------------

    def _choose_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Выберите PDF-файл",
            filetypes=[("PDF документы", "*.pdf"), ("Все файлы", "*.*")],
        )
        if path:
            self._load_file(Path(path))

    def _load_file(self, path: Path) -> None:
        try:
            info = self._file_info(path)
        except (OSError, ValueError) as error:
            messagebox.showerror("Ошибка", str(error))
            return

        # Копируем в хранилище, чтобы документ попал в «Историю».
        try:
            path = self._copy_to_storage(path)
        except OSError:
            pass

        self.file_path = path
        self.result = None
        self.question_set = None
        self.page_index = 0
        self._fill_file_card(path, info)
        self._show_loaded_state()
        self.btn_save.set_enabled(False)
        self.btn_export.set_enabled(False)
        self.btn_library.set_enabled(False)
        self.btn_db.set_enabled(False)
        self._toast(f"Загружен: {path.name}")

    def _file_info(self, path: Path) -> dict:
        from src.ocr.detect import analyze_pdf  # ленивый импорт
        results = analyze_pdf(path)
        pages = len(results)
        text_pages = sum(1 for r in results if r)
        scan_pages = pages - text_pages
        size = path.stat().st_size
        return {
            "pages": pages,
            "text_pages": text_pages,
            "scan_pages": scan_pages,
            "size": size,
        }

    def _fill_file_card(self, path: Path, info: dict) -> None:
        self.file_name_label.configure(text=path.name)
        size_kb = info["size"] / 1024
        size_str = f"{size_kb / 1024:.1f} МБ" if size_kb >= 1024 else \
            f"{size_kb:.0f} КБ"
        self.file_meta_label.configure(
            text=f"{info['pages']} стр. · {size_str} · "
                 f"текстовый слой: {info['text_pages']} · сканы: {info['scan_pages']}"
        )
        for child in self.file_badges.winfo_children():
            child.destroy()
        if info["text_pages"]:
            Badge(self.file_badges,
                  text=f"Текстовый слой · {info['text_pages']}",
                  kind="accent").pack(side="left", padx=(0, 6))
        if info["scan_pages"]:
            Badge(self.file_badges, text=f"Сканы · {info['scan_pages']}",
                  kind="warning").pack(side="left")

    def _clear(self) -> None:
        if (self._worker and self._worker.is_alive()) or \
                (self._q_worker and self._q_worker.is_alive()):
            return
        self.file_path = None
        self.result = None
        self.question_set = None
        self.page_index = 0
        self.progress.set(0)
        self.btn_save.set_enabled(False)
        self.btn_export.set_enabled(False)
        self.btn_library.set_enabled(False)
        self.btn_db.set_enabled(False)
        self._show_empty_state()

    # --- Обработка PDF -------------------------------------------------------

    def _on_ocr_toggle(self, value: bool) -> None:
        self.ocr_enabled = value
        if value:
            self.preproc_frame.pack(fill="x", pady=(12, 0))
        else:
            self.preproc_frame.pack_forget()

    def _lang(self) -> str:
        parts = [k for k, v in self.langs.items() if v]
        return "+".join(parts) if parts else "eng"

    def _start_processing(self) -> None:
        if self.file_path is None:
            return
        if self._worker and self._worker.is_alive():
            return
        self._set_status(*STATUS_PROCESSING)
        self.btn_process.set_enabled(False)
        self.progress.set(0)

        lang = self._lang()
        ocr_enabled = self.ocr_enabled
        pre = dict(self.preprocess)
        path = self.file_path

        worker = threading.Thread(
            target=self._run_processing,
            args=(path, lang, ocr_enabled, pre),
            daemon=True,
        )
        self._worker = worker
        worker.start()
        self.root.after(60, lambda: self._poll_worker(worker))

    def _run_processing(self, path: Path, lang: str, ocr_enabled: bool,
                        pre: dict) -> None:
        try:
            result = self._process_document(
                path, lang, ocr_enabled, pre,
                progress=lambda page, total:
                self._queue.put(("progress", page, total)),
            )
            self._queue.put(("done", result))
        except Exception as error:  # noqa: BLE001
            self._queue.put(("error", str(error)))

    @staticmethod
    def _process_document(path: Path, lang: str, ocr_enabled: bool,
                          pre: dict, progress) -> object:
        """Постраничная обработка, переиспользующая модули ``src.ocr``."""
        import pymupdf as fitz

        from src.ocr.detect import has_text_layer
        from src.ocr.extract import extract_text_page
        from src.ocr.models import DocumentResult, PageResult
        from src.ocr.ocr_engine import ocr_image
        from src.ocr.preprocess import preprocess
        from src.ocr.render import render_page

        doc = fitz.open(path)
        pages: list[PageResult] = []
        total = len(doc)
        try:
            for i in range(total):
                page = doc[i]
                number = i + 1
                try:
                    if has_text_layer(page, min_chars=30):
                        pages.append(extract_text_page(page, page_number=number))
                    elif ocr_enabled:
                        image = render_page(page, dpi=300, max_side=2400)
                        processed = preprocess(
                            image,
                            grayscale=pre["grayscale"],
                            denoise=pre["denoise"],
                            binarize=pre["binarize"],
                            deskew=pre["deskew"],
                        )
                        text, confidence = ocr_image(processed, lang=lang)
                        pages.append(PageResult(
                            page_number=number, text=text, source="ocr",
                            confidence=confidence, char_count=len(text),
                        ))
                    else:
                        pages.append(PageResult(
                            page_number=number, text="", source="ocr",
                            confidence=None, char_count=0,
                        ))
                except Exception:  # noqa: BLE001
                    pages.append(PageResult(
                        page_number=number, text="", source="ocr",
                        confidence=None, char_count=0,
                    ))
                progress(number, total)
        finally:
            doc.close()
        return DocumentResult(file_name=path.name, pages=pages)

    def _poll_worker(self, worker: threading.Thread) -> None:
        try:
            while True:
                msg = self._queue.get_nowait()
                kind = msg[0]
                if kind == "progress":
                    _, page, total = msg
                    self.progress.set(page / total if total else 0)
                    self._set_status(f"Обработка… стр. {page} из {total}",
                                     "info")
                elif kind == "done":
                    self._on_done(msg[1])
                elif kind == "error":
                    self._on_error(msg[1])
        except queue.Empty:
            pass

        if worker.is_alive():
            self.root.after(60, lambda: self._poll_worker(worker))

    def _on_done(self, result) -> None:
        self.result = result
        self.page_index = 0
        self.btn_process.set_enabled(True)
        self.progress.set(1.0)
        self.btn_save.set_enabled(True)
        self._fill_results()
        self._show_results()
        self._show_page(0)

    def _on_error(self, message: str) -> None:
        self.btn_process.set_enabled(True)
        self.progress.set(0)
        self._set_status(*STATUS_ERROR)
        self._toast(f"Ошибка: {message}")
        messagebox.showerror("Ошибка обработки", message)

    # --- Отображение результата ----------------------------------------------

    def _fill_results(self) -> None:
        pages = self.result.pages
        text_pages = sum(1 for p in pages if p.source == "text_layer")
        ocr_pages = sum(1 for p in pages if p.source == "ocr")
        chars = sum(p.char_count for p in pages)
        self._set_stat(self.stat_pages, str(len(pages)))
        self._set_stat(self.stat_chars, str(chars))
        self._set_stat(self.stat_text, str(text_pages))
        self._set_stat(self.stat_ocr, str(ocr_pages))

    def _show_page(self, index: int) -> None:
        if not self.result:
            return
        pages = self.result.pages
        if not pages:
            return
        index = max(0, min(index, len(pages) - 1))
        self.page_index = index
        page = pages[index]

        self.page_entry.delete(0, "end")
        self.page_entry.insert(0, str(page.page_number))
        self.page_total.configure(text=f"/ {len(pages)}")

        if page.source == "text_layer":
            self.page_badge.set(text="Текстовый слой", kind="accent")
            self.confidence_badge.set(text="Без OCR", kind="neutral")
        else:
            if page.confidence is not None:
                self.page_badge.set(text="OCR", kind="info")
                conf = page.confidence
                kind = ("success" if conf >= 80
                        else ("warning" if conf >= 50 else "error"))
                self.confidence_badge.set(text=f"Уверенность {conf:.0f}%",
                                          kind=kind)
            else:
                self.page_badge.set(text="OCR", kind="warning")
                self.confidence_badge.set(text="Не распознано", kind="error")

        self.char_label.configure(text=f"{page.char_count} симв.")

        self.text_widget.configure(state="normal")
        self.text_widget.delete("1.0", "end")
        self.text_widget.insert("1.0",
                                page.text if page.text else "— нет текста —")
        self.text_widget.configure(state="disabled")

        self._render_preview(index)

    def _prev_page(self) -> None:
        if self.page_index > 0:
            self._show_page(self.page_index - 1)

    def _next_page(self) -> None:
        if self.result and self.page_index < len(self.result.pages) - 1:
            self._show_page(self.page_index + 1)

    def _jump_to_page(self, _event=None) -> None:
        if not self.result or not self.result.pages:
            return
        try:
            number = int(self.page_entry.get().strip())
        except ValueError:
            self._show_page(self.page_index)
            return
        number = max(1, min(number, len(self.result.pages)))
        self._show_page(number - 1)

    def _render_preview(self, index: int) -> None:
        if self.file_path is None:
            return
        try:
            import pymupdf as fitz
            from src.ocr.render import render_page

            doc = fitz.open(self.file_path)
            try:
                image = render_page(doc[index], dpi=80, max_side=900)
            finally:
                doc.close()
        except Exception:  # noqa: BLE001
            return

        canvas = self.preview_canvas
        canvas.update_idletasks()
        cw = canvas.winfo_width()
        ch = canvas.winfo_height()
        if cw <= 2:
            cw = 280
        if ch <= 2:
            ch = 360
        image.thumbnail((max(1, cw - 12), max(1, ch - 12)), Image.LANCZOS)
        self._preview_photo = ImageTk.PhotoImage(image)
        canvas.delete("all")
        canvas.create_image(cw // 2, ch // 2, image=self._preview_photo,
                            anchor="center")

    # --- Генерация вопросов --------------------------------------------------

    def _refresh_questions_view(self) -> None:
        if self.result:
            self.questions_subtitle.configure(
                text=self._ellipsize(self.result.file_name, 50)
                + " · готов к генерации")
        else:
            self.questions_subtitle.configure(text="")
        if self.question_set:
            self._render_questions()
        elif self.result:
            self._show_questions_message(
                "Документ распознан. Выберите параметры и нажмите"
                "«Сгенерировать».")
        else:
            self._show_questions_message(
                "Сначала загрузите документ и нажмите «Распознать»"
                "на вкладке «Документ».")

    def _start_questions(self) -> None:
        if not self.result:
            self._toast("Сначала загрузите и распознайте документ")
            return
        if self._q_worker and self._q_worker.is_alive():
            return

        from src.analysis.pipeline import AnalysisConfig
        config = AnalysisConfig(
            mode=self.mode,
            purpose=self.purpose,
            total_questions=self._read_count(),
            language=self.language,
            use_judge=self.use_judge,
        )
        self._set_questions_status(
            "Генерация вопросов… это может занять время", COLORS["text_dim"])
        self.btn_gen.set_enabled(False)

        worker = threading.Thread(
            target=self._run_questions, args=(self.result, config), daemon=True)
        self._q_worker = worker
        worker.start()
        self.root.after(60, lambda: self._poll_q_worker(worker))

    def _run_questions(self, result, config) -> None:
        try:
            from src.analysis.pipeline import analyze_document
            question_set = analyze_document(result, config=config)
            self._q_queue.put(("done", question_set))
        except Exception as error:  # noqa: BLE001
            self._q_queue.put(("error", str(error)))

    def _poll_q_worker(self, worker: threading.Thread) -> None:
        try:
            while True:
                msg = self._q_queue.get_nowait()
                if msg[0] == "done":
                    self._on_questions_done(msg[1])
                elif msg[0] == "error":
                    self._on_questions_error(msg[1])
        except queue.Empty:
            pass
        if worker.is_alive():
            self.root.after(60, lambda: self._poll_q_worker(worker))

    def _on_questions_done(self, question_set) -> None:
        self.question_set = question_set
        self.btn_gen.set_enabled(True)
        self.btn_export.set_enabled(bool(question_set.questions))
        self.btn_library.set_enabled(bool(question_set.questions))
        self.btn_db.set_enabled(bool(question_set.questions))
        questions = question_set.questions
        meta = question_set.meta
        if not questions:
            self._set_questions_status("Не удалось сгенерировать вопросы",
                                       COLORS["warning"])
            self._show_questions_message(
                "Модель не вернула ни одного валидного вопроса. "
                "Попробуйте другой документ, больше чанков или отключите судью.")
            return
        degraded = " (часть отброшена)" if meta.get("degraded") else ""
        self._set_questions_status(
            f"Сгенерировано вопросов: {len(questions)}{degraded}",
            COLORS["success"])
        self._render_questions()

    def _on_questions_error(self, message: str) -> None:
        self.btn_gen.set_enabled(True)
        self._set_questions_status("Ошибка генерации", COLORS["error"])
        self._show_questions_message(message)

    def _set_questions_status(self, text: str, color: str) -> None:
        self.questions_status.configure(text=text, fg=color)

    def _on_questions_view_resize(self, event) -> None:
        """Подстроить перенос фиксированного сообщения под ширину окна."""
        self.questions_message.configure(wraplength=max(200, event.width - 40))

    def _show_questions_message(self, text: str) -> None:
        self.questions_list.clear()
        self._wrap_labels = []
        self.questions_message.configure(text=text)
        self.questions_list.refresh()

    def _refresh_q_wraplength(self, event=None) -> None:
        if event is not None:
            inner_w = event.width
        else:
            inner_w = self.questions_list.inner.winfo_width()
        if inner_w <= 1:
            inner_w = 800
        for label, offset in self._wrap_labels:
            label.configure(wraplength=max(120, inner_w - offset))

    def _render_questions(self) -> None:
        self.questions_list.clear()
        self._wrap_labels = []
        self.questions_message.configure(text="")
        if not self.question_set or not self.question_set.questions:
            self._show_questions_message("Вопросы пока не сгенерированы.")
            return
        for index, question in enumerate(self.question_set.questions, start=1):
            self._add_question_card(index, question)
        self._refresh_q_wraplength()
        self.questions_list.refresh()

    def _add_question_card(self, index: int, question) -> None:
        card = Card(self.questions_list.inner, padx=14, pady=12)
        card.pack(fill="x", pady=4, padx=2)
        body = card.inner()

        # Заголовок: номер + тип + назначение + страницы
        head = tk.Frame(body, bg=COLORS["surface"])
        head.pack(fill="x", pady=(0, 6))
        Badge(head, text=str(index), kind="accent").pack(
            side="left", padx=(0, 6))
        type_label, type_kind = TYPE_LABELS.get(question.type,
                                                (question.type, "neutral"))
        Badge(head, text=type_label, kind=type_kind).pack(
            side="left", padx=(0, 6))
        purpose_label, purpose_kind = PURPOSE_LABELS.get(
            question.purpose, (question.purpose, "neutral"))
        Badge(head, text=purpose_label, kind=purpose_kind).pack(
            side="left", padx=(0, 6))
        if question.page_refs:
            pages = ", ".join(str(p) for p in sorted(set(question.page_refs)))
            Badge(head, text=f"стр. {pages}", kind="neutral").pack(side="left")

        # Кнопки действий (справа): вверх, вниз, удалить
        actions = tk.Frame(head, bg=COLORS["surface"])
        actions.pack(side="right")
        btn_up = IconButton(actions, "arrow_up",
                            lambda i=index: self._move_question(i, -1),
                            size=26, icon_size=15, parent_bg=COLORS["surface"])
        btn_up.pack(side="left", padx=1)
        btn_down = IconButton(actions, "arrow_down",
                              lambda i=index: self._move_question(i, 1),
                              size=26, icon_size=15, parent_bg=COLORS["surface"])
        btn_down.pack(side="left", padx=1)
        btn_del = IconButton(actions, "trash",
                             lambda i=index: self._delete_question(i),
                             size=26, icon_size=15, parent_bg=COLORS["surface"])
        btn_del.pack(side="left", padx=1)
        self._set_icons([btn_up, btn_down, btn_del])

        # Текст вопроса
        qlbl = tk.Label(body, text=question.text, font=FONTS["body_bold"],
                        bg=COLORS["surface"], fg=COLORS["text"],
                        justify="left", wraplength=520, anchor="nw")
        qlbl.pack(fill="x")
        qlbl.bind("<Double-Button-1>",
                  lambda e, i=index: self._edit_question_text(i))
        self._wrap_labels.append((qlbl, 40))

        # Варианты ответа
        if question.options:
            opts = tk.Frame(body, bg=COLORS["surface"])
            opts.pack(fill="x", pady=(8, 0), padx=(8, 0))
            is_check = question.purpose == "knowledge_check"
            for option in question.options:
                row = tk.Frame(opts, bg=COLORS["surface"])
                row.pack(fill="x", pady=1)
                if is_check and option.is_correct:
                    marker = "✓"
                    fg = COLORS["success"]
                    font = FONTS["body_bold"]
                else:
                    marker = "○" if question.type == "single_choice" else "☐"
                    fg = COLORS["text_dim"]
                    font = FONTS["body"]
                tk.Label(row, text=marker, font=font, bg=COLORS["surface"],
                         fg=fg, width=2, anchor="w").pack(side="left")
                opt_label = tk.Label(row, text=option.text, font=font,
                                     bg=COLORS["surface"], fg=fg,
                                     justify="left", wraplength=480,
                                     anchor="w")
                opt_label.pack(side="left", fill="x", expand=True)
                opt_label.bind("<Double-Button-1>",
                               lambda e, q=question, o=option:
                               self._edit_option(q, o))
                self._wrap_labels.append((opt_label, 90))

        # Шкала
        if question.scale:
            scale = question.scale
            labels = scale.get("labels", {}) if isinstance(scale, dict) else {}
            low = labels.get("1", "") if isinstance(labels, dict) else ""
            high = labels.get("5", "") if isinstance(labels, dict) else ""
            scale_row = tk.Frame(body, bg=COLORS["surface"])
            scale_row.pack(fill="x", pady=(8, 0))
            tk.Label(scale_row, text="Шкала:", font=FONTS["small_bold"],
                     bg=COLORS["surface"], fg=COLORS["text_faint"]).pack(
                side="left", anchor="n", padx=(0, 6))
            scale_txt = tk.Frame(scale_row, bg=COLORS["surface"])
            scale_txt.pack(side="left", fill="x", expand=True)
            for value, text in (("1", low), ("5", high)):
                if text:
                    tk.Label(scale_txt, text=f"{value} — {text}",
                             font=FONTS["body"], bg=COLORS["surface"],
                             fg=COLORS["text_dim"], justify="left",
                             anchor="w").pack(anchor="w")

        # Критерии (open)
        if question.rubric:
            rub = tk.Frame(body, bg=COLORS["surface"])
            rub.pack(fill="x", pady=(8, 0))
            tk.Label(rub, text="Критерии:", font=FONTS["small_bold"],
                     bg=COLORS["surface"], fg=COLORS["text_faint"]).pack(
                side="left", anchor="n", padx=(0, 6))
            rub_txt = tk.Frame(rub, bg=COLORS["surface"])
            rub_txt.pack(side="left", fill="x", expand=True)
            for i, criterion in enumerate(question.rubric, start=1):
                c_lbl = tk.Label(rub_txt, text=f"{i}. {criterion}",
                                 font=FONTS["body"], bg=COLORS["surface"],
                                 fg=COLORS["text_dim"], justify="left",
                                 wraplength=480, anchor="w")
                c_lbl.pack(anchor="w", pady=1)
                self._wrap_labels.append((c_lbl, 90))

        # Evidence (цитата)
        if question.evidence:
            ev = tk.Frame(body, bg=COLORS["surface_2"], highlightthickness=0)
            ev.pack(fill="x", pady=(8, 0), padx=2)
            inner = tk.Frame(ev, bg=COLORS["surface_2"])
            inner.pack(fill="both", expand=True, padx=8, pady=6)
            tk.Label(inner, text="Обоснование", font=FONTS["tiny"],
                     bg=COLORS["surface_2"], fg=COLORS["text_faint"]).pack(
                anchor="w")
            ev_lbl = tk.Label(inner, text=f"«{question.evidence}»",
                              font=FONTS["body"], bg=COLORS["surface_2"],
                              fg=COLORS["text_dim"], justify="left",
                              wraplength=480, anchor="nw")
            ev_lbl.pack(fill="x")
            self._wrap_labels.append((ev_lbl, 80))

    # --- Редактор вопросов ----------------------------------------------------

    def _move_question(self, index: int, delta: int) -> None:
        """Переместить вопрос на одну позицию вверх/вниз."""
        questions = self.question_set.questions
        new_index = index - 1 + delta
        if 0 <= new_index < len(questions):
            questions[index - 1], questions[new_index] = \
                questions[new_index], questions[index - 1]
            self._render_questions()

    def _delete_question(self, index: int) -> None:
        """Удалить вопрос из набора."""
        questions = self.question_set.questions
        if 0 <= index - 1 < len(questions):
            del questions[index - 1]
            self._render_questions()

    def _edit_question_text(self, index: int) -> None:
        """Изменить текст вопроса."""
        question = self.question_set.questions[index - 1]
        new_text = simpledialog.askstring(
            "Редактировать вопрос", "Текст вопроса:",
            initialvalue=question.text, parent=self.root)
        if new_text is not None and new_text.strip():
            question.text = new_text.strip()
            self._render_questions()

    def _edit_option(self, question, option) -> None:
        """Изменить текст варианта ответа."""
        new_text = simpledialog.askstring(
            "Редактировать вариант", "Текст варианта:",
            initialvalue=option.text, parent=self.root)
        if new_text is not None and new_text.strip():
            option.text = new_text.strip()
            self._render_questions()

    # --- История --------------------------------------------------------------

    @staticmethod
    def _ellipsize(text: str, max_len: int = 60) -> str:
        return text if len(text) <= max_len else text[:max_len - 1] + "…"

    @staticmethod
    def _copy_to_storage(path: Path) -> Path:
        """Скопировать PDF в documents/ с авто-переименованием при конфликте."""
        import shutil

        DOCUMENTS_DIR.mkdir(parents=True, exist_ok=True)
        target = DOCUMENTS_DIR / path.name
        number = 1
        while target.exists():
            target = DOCUMENTS_DIR / f"{path.stem}_{number}{path.suffix}"
            number += 1
        shutil.copy2(path, target)
        return target

    def _refresh_history(self) -> None:
        self.history_list.clear()
        pdfs: list[Path] = []
        if DOCUMENTS_DIR.is_dir():
            pdfs = sorted(
                DOCUMENTS_DIR.glob("*.pdf"),
                key=lambda p: p.stat().st_mtime, reverse=True,
            )
        if not pdfs:
            tk.Label(self.history_list.inner,
                     text="Пока нет загруженных документов.",
                     font=FONTS["body"], bg=COLORS["bg"],
                     fg=COLORS["text_dim"], pady=40).pack(fill="x")
            self.history_list.refresh()
            return
        for path in pdfs:
            self._add_row(self.history_list.inner, path, "pdf")
        self.history_list.refresh()

    def _refresh_library(self) -> None:
        self.library_list.clear()

        # --- Секция «База данных» ---
        db_section = tk.Frame(self.library_list.inner, bg=COLORS["bg"])
        db_section.pack(fill="x", pady=(0, 8))
        tk.Label(db_section, text="База данных PostgreSQL",
                 font=FONTS["small_bold"], bg=COLORS["bg"],
                 fg=COLORS["text_dim"]).pack(anchor="w", pady=(0, 4))
        self._db_list_frame = tk.Frame(db_section, bg=COLORS["bg"])
        self._db_list_frame.pack(fill="x")
        tk.Label(self._db_list_frame, text="Загрузка…", font=FONTS["body"],
                 bg=COLORS["bg"], fg=COLORS["text_dim"],
                 pady=8).pack(anchor="w")

        # --- Секция «Файлы» ---
        files_section = tk.Frame(self.library_list.inner, bg=COLORS["bg"])
        files_section.pack(fill="x", pady=(8, 0))
        tk.Label(files_section, text="Файлы (папка exports/)",
                 font=FONTS["small_bold"], bg=COLORS["bg"],
                 fg=COLORS["text_dim"]).pack(anchor="w", pady=(0, 4))
        saved: list[Path] = []
        if EXPORTS_DIR.is_dir():
            saved = sorted(
                EXPORTS_DIR.glob("*.json"),
                key=lambda p: p.stat().st_mtime, reverse=True,
            )
        if not saved:
            tk.Label(files_section, text="Пока нет сохранённых файлов.",
                     font=FONTS["body"], bg=COLORS["bg"],
                     fg=COLORS["text_dim"], pady=8).pack(anchor="w")
        for path in saved:
            self._add_row(files_section, path, "questions")
        self.library_list.refresh()

        # Запуски из БД подгружаем в фоне
        worker = threading.Thread(target=self._run_library_db, daemon=True)
        worker.start()
        self.root.after(60, lambda: self._poll_db(worker))

    def _run_library_db(self) -> None:
        try:
            runs = self._db_list_runs()
            self._db_queue.put(("runs_loaded", runs))
        except Exception as error:  # noqa: BLE001
            self._db_queue.put(("runs_error", str(error)))

    def _render_db_runs(self, runs: list[dict]) -> None:
        frame = getattr(self, "_db_list_frame", None)
        try:
            if frame is None or not frame.winfo_exists():
                return
        except tk.TclError:
            return
        for child in frame.winfo_children():
            child.destroy()
        if not runs:
            tk.Label(frame, text="Пока нет сохранённых в БД запусков. "
                                 "Сгенерируйте вопросы и нажмите «В базу данных».",
                     font=FONTS["body"], bg=COLORS["bg"],
                     fg=COLORS["text_dim"], pady=8,
                     justify="left").pack(anchor="w")
        else:
            for run in runs:
                self._add_db_run_row(frame, run)
        self.library_list.refresh()

    def _render_db_error(self, message: str) -> None:
        frame = getattr(self, "_db_list_frame", None)
        try:
            if frame is None or not frame.winfo_exists():
                return
        except tk.TclError:
            return
        for child in frame.winfo_children():
            child.destroy()
        tk.Label(frame,
                 text="База данных недоступна: " + self._ellipsize(message, 120),
                 font=FONTS["body"], bg=COLORS["bg"], fg=COLORS["warning"],
                 pady=8, justify="left", wraplength=520,
                 anchor="w").pack(anchor="w", fill="x")
        self.library_list.refresh()

    def _add_db_run_row(self, parent: tk.Frame, run: dict) -> None:
        card = Card(parent, padx=14, pady=10)
        card.pack(fill="x", pady=4, padx=2)
        body = card.inner()
        row = tk.Frame(body, bg=COLORS["surface"])
        row.pack(fill="x")
        tk.Label(row, image=self.icons.photo("sparkles", 26, COLORS["cyan"]),
                 bg=COLORS["surface"]).pack(side="left")
        info = tk.Frame(row, bg=COLORS["surface"])
        info.pack(side="left", fill="x", expand=True, padx=12)
        tk.Label(info, text=self._ellipsize(run["file_name"]),
                 font=FONTS["body_bold"], bg=COLORS["surface"],
                 fg=COLORS["text"]).pack(anchor="w")
        try:
            date_str = run["started_at"].strftime("%d.%m.%Y %H:%M")
        except Exception:  # noqa: BLE001
            date_str = ""
        meta = (f"БД · запуск #{run['id']} · {run['mode']} · "
                f"{run['questions']} вопр. · {date_str}")
        tk.Label(info, text=meta, font=FONTS["tiny"], bg=COLORS["surface"],
                 fg=COLORS["text_faint"]).pack(anchor="w")
        btn_survey = RoundedButton(
            row, text="Создать опрос", kind="secondary", height=30,
            command=lambda r=run: self._create_survey_from_run(
                r["id"], r["file_name"]))
        btn_survey.pack(side="right", padx=(6, 0))
        btn_open = RoundedButton(
            row, text="Открыть", kind="secondary", height=30,
            command=lambda r=run: self._open_db_run(r["id"]))
        btn_open.pack(side="right")
        self._set_icons([btn_open, btn_survey])

    def _add_row(self, target: tk.Frame, path: Path, kind: str) -> None:
        card = Card(target, padx=14, pady=10)
        card.pack(fill="x", pady=4, padx=2)
        body = card.inner()
        row = tk.Frame(body, bg=COLORS["surface"])
        row.pack(fill="x")
        if kind == "questions":
            icon = "sparkles"
            icon_color = COLORS["cyan"]
            name = path.stem.rsplit("_questions", 1)[0]
        else:
            icon = "file"
            icon_color = COLORS["primary"]
            name = path.name
        tk.Label(row, image=self.icons.photo(icon, 26, icon_color),
                 bg=COLORS["surface"]).pack(side="left")
        info = tk.Frame(row, bg=COLORS["surface"])
        info.pack(side="left", fill="x", expand=True, padx=12)
        tk.Label(info, text=self._ellipsize(name), font=FONTS["body_bold"],
                 bg=COLORS["surface"], fg=COLORS["text"]).pack(anchor="w")
        try:
            import datetime
            date_str = datetime.datetime.fromtimestamp(
                path.stat().st_mtime).strftime("%d.%m.%Y %H:%M")
            kind_label = "Опрос" if kind == "questions" else "Документ"
            meta = f"{kind_label} · {date_str}"
        except OSError:
            meta = ""
        tk.Label(info, text=meta, font=FONTS["tiny"], bg=COLORS["surface"],
                 fg=COLORS["text_faint"]).pack(anchor="w")
        if kind == "questions":
            command = lambda p=path: self._open_question_set(p)
        else:
            command = lambda p=path: self._open_history_file(p)
        btn = RoundedButton(row, text="Открыть", kind="secondary", height=30,
                            command=command)
        btn.pack(side="right")
        self._set_icons([btn])

    def _open_history_file(self, path: Path) -> None:
        if not path.is_file():
            self._toast("Файл не найден")
            self._refresh_history()
            return
        self._load_file(path)
        self._switch_view("Документ")

    # --- Действия с текстом --------------------------------------------------

    def _copy_text(self) -> None:
        if not self.result:
            return
        text = self.result.pages[self.page_index].text
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self._toast("Текст страницы скопирован в буфер обмена")

    def _save_text(self) -> None:
        if not self.result:
            return
        default = self.result.file_name.rsplit(".", 1)[0] + ".txt"
        path = filedialog.asksaveasfilename(
            title="Сохранить текст",
            defaultextension=".txt",
            initialfile=default,
            filetypes=[("Текстовый файл", "*.txt"), ("Все файлы", "*.*")],
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.result.full_text())
        except OSError as error:
            messagebox.showerror("Ошибка", f"Не удалось сохранить файл: {error}")
            return
        self._toast(f"Сохранено: {path}")

    # --- Экспорт вопросов ----------------------------------------------------

    def _export_questions(self) -> None:
        """Сохранить сгенерированные вопросы в JSON или TXT."""
        if not self.question_set or not self.question_set.questions:
            return
        file_name = self.question_set.document.get("file_name", "questions")
        default = file_name.rsplit(".", 1)[0] + "_questions"
        path = filedialog.asksaveasfilename(
            title="Сохранить вопросы",
            defaultextension=".json",
            initialfile=default,
            filetypes=[
                ("JSON", "*.json"),
                ("Текстовый файл", "*.txt"),
                ("Все файлы", "*.*"),
            ],
        )
        if not path:
            return
        try:
            if path.lower().endswith(".txt"):
                content = self._questions_to_text()
            else:
                content = self.question_set.to_json(indent=2)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
        except OSError as error:
            messagebox.showerror("Ошибка", f"Не удалось сохранить файл: {error}")
            return
        self._toast(f"Сохранено: {path}")

    def _questions_to_text(self) -> str:
        """Отформатировать вопросы в читаемый текст."""
        qs = self.question_set
        lines = [
            f"Вопросы по документу: {qs.document.get('file_name', '')}",
            f"Область: {qs.meta.get('mode', '')}, "
            f"назначение: {qs.meta.get('purpose', '')}",
            f"Всего вопросов: {len(qs.questions)}",
            "",
        ]
        for i, question in enumerate(qs.questions, start=1):
            type_label = TYPE_LABELS.get(question.type, (question.type, ""))[0]
            lines.append(f"{i}. [{type_label}] {question.text}")
            for option in question.options:
                mark = ("[v]" if question.purpose == "knowledge_check"
                        and option.is_correct else "[ ]")
                lines.append(f"   {mark} {option.text}")
            if question.scale and isinstance(question.scale, dict):
                labels = question.scale.get("labels", {})
                if isinstance(labels, dict):
                    for value in ("1", "5"):
                        if labels.get(value):
                            lines.append(f"   {value} — {labels[value]}")
            if question.rubric:
                for j, criterion in enumerate(question.rubric, start=1):
                    lines.append(f"   {j}. {criterion}")
            if question.evidence:
                lines.append(f"   Обоснование: {question.evidence}")
            if question.page_refs:
                pages = ", ".join(str(p) for p in sorted(set(question.page_refs)))
                lines.append(f"   Стр.: {pages}")
            lines.append("")
        if qs.topics:
            lines.append("Темы:")
            lines.extend(f"  - {topic.title}" for topic in qs.topics)
            lines.append("")
        if qs.concepts:
            lines.append("Ключевые понятия:")
            lines.extend(f"  - {concept.term}" for concept in qs.concepts)
        return "\n".join(lines)

    # --- Библиотека -----------------------------------------------------------

    def _save_to_library(self) -> None:
        """Сохранить вопросы в папку exports/ одним кликом."""
        if not self.question_set or not self.question_set.questions:
            return
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        base = self.question_set.document.get("file_name", "questions")
        base = base.rsplit(".", 1)[0]
        target = EXPORTS_DIR / f"{base}_questions.json"
        number = 1
        while target.exists():
            target = EXPORTS_DIR / f"{base}_questions_{number}.json"
            number += 1
        try:
            target.write_text(self.question_set.to_json(indent=2),
                              encoding="utf-8")
        except OSError as error:
            messagebox.showerror("Ошибка", f"Не удалось сохранить: {error}")
            return
        self._toast(f"Сохранено в библиотеку: {target.name}")

    @staticmethod
    def _load_question_set(path: Path):
        """Прочитать сохранённый опрос из JSON и собрать QuestionSet."""
        from src.analysis.models import (AnswerOption, Chunk, Concept,
                                         EvidenceRef, PageSpan, Question,
                                         QuestionSet, SourceBundle, SourcePage,
                                         Topic)

        data = json.loads(path.read_text(encoding="utf-8"))
        questions = []
        for raw in data.get("questions", []):
            raw = dict(raw)
            raw["options"] = [AnswerOption(**option)
                              for option in raw.get("options", [])]
            raw["evidence_refs"] = [EvidenceRef(**ref)
                                    for ref in raw.get("evidence_refs", [])]
            questions.append(Question(**raw))

        raw_sources = data.get("sources") or {}
        chunks = []
        for raw_chunk in raw_sources.get("chunks", []):
            raw_chunk = dict(raw_chunk)
            raw_chunk["spans"] = [PageSpan(**span)
                                  for span in raw_chunk.get("spans", [])]
            raw_chunk.pop("char_count", None)
            raw_chunk.pop("page_start", None)
            raw_chunk.pop("page_end", None)
            raw_chunk.pop("pages", None)
            chunks.append(Chunk(**raw_chunk))
        pages = [SourcePage(**page)
                 for page in raw_sources.get("pages", [])]

        return QuestionSet(
            document=data.get("document", {}),
            questions=questions,
            topics=[Topic(**topic) for topic in data.get("topics", [])],
            concepts=[Concept(**concept)
                      for concept in data.get("concepts", [])],
            meta=data.get("meta", {}),
            schema_version=data.get("schema_version", 2),
            sources=SourceBundle(chunks=chunks, pages=pages),
        )

    def _open_question_set(self, path: Path) -> None:
        """Открыть сохранённый опрос из библиотеки."""
        if not path.is_file():
            self._toast("Файл не найден")
            self._refresh_history()
            return
        try:
            question_set = self._load_question_set(path)
        except (OSError, ValueError, TypeError) as error:
            messagebox.showerror("Ошибка", f"Не удалось открыть файл: {error}")
            return
        self.question_set = question_set
        has_questions = bool(question_set.questions)
        self.btn_export.set_enabled(has_questions)
        self.btn_library.set_enabled(has_questions)
        # Сохранение в БД доступно и для файла из библиотеки: исходный PDF
        # ищется в documents/, а при отсутствии — используются sources из JSON.
        self.btn_db.set_enabled(has_questions)
        self._switch_view("Вопросы")
        self._toast(f"Открыт: {path.name}")

    # --- База данных PostgreSQL ----------------------------------------------

    def _save_to_db(self) -> None:
        """Сохранить текущий набор вопросов в PostgreSQL."""
        if not self.question_set or not self.question_set.questions:
            return
        self.btn_db.set_enabled(False)
        self._set_questions_status("Сохранение в базу данных…",
                                   COLORS["text_dim"])
        question_set = self.question_set
        result = self.result
        file_path = self.file_path
        worker = threading.Thread(
            target=self._run_db_save,
            args=(question_set, result, file_path), daemon=True)
        worker.start()
        self.root.after(60, lambda: self._poll_db(worker))

    def _run_db_save(self, question_set, result=None, file_path=None) -> None:
        try:
            from src.analysis.chunking import chunk_document
            from src.analysis.models import QuestionSet
            from src.analysis.pipeline import AnalysisConfig
            from src.db.connection import session_scope
            from src.db.services.source_links import import_analysis_result
            from src.ocr.models import DocumentResult, PageResult

            meta = question_set.meta or {}
            doc_meta = question_set.document or {}
            doc_name = doc_meta.get("file_name") or ""
            expected_pages = doc_meta.get("pages")

            config = AnalysisConfig(
                mode=meta.get("mode", "marketing"),
                purpose=meta.get("purpose", "knowledge_check"),
                language=meta.get("language", "ru"),
            )

            # 1. Ищем распознанный документ: из GUI или заново из PDF.
            doc_result = None
            if (result is not None and result.file_name == doc_name
                    and (expected_pages is None
                         or len(result.pages) == expected_pages)):
                doc_result = result

            pdf_path = None
            if file_path is not None and Path(file_path).name == doc_name:
                pdf_path = Path(file_path)
            if pdf_path is None and doc_name:
                candidate = DOCUMENTS_DIR / doc_name
                if candidate.is_file():
                    pdf_path = candidate

            if doc_result is None and pdf_path is not None:
                from src.ocr.pipeline import process_pdf
                doc_result = process_pdf(pdf_path)

            if doc_result is not None:
                storage_path = str(pdf_path) if pdf_path is not None else \
                    str(DOCUMENTS_DIR / doc_name)
                chunks = chunk_document(doc_result, config.chunking)
                qs_for_import = question_set
            else:
                # 2. PDF не найден — собираем страницы из sources сохранённого JSON.
                source_pages = list(question_set.sources.pages)
                source_chunks = list(question_set.sources.chunks)
                if not source_pages or not source_chunks:
                    raise ValueError(
                        "Не найден исходный PDF и нет сохранённых источников. "
                        "Загрузите документ на вкладке «Документ» и распознайте его."
                    )
                pages = [
                    PageResult(
                        page_number=sp.page_number,
                        text=sp.text,
                        source=sp.source,
                        confidence=None,
                        char_count=len(sp.text or ""),
                        raw_text=(sp.text
                                  if sp.coordinate_space == "raw_text"
                                  else None),
                    )
                    for sp in source_pages
                ]
                doc_result = DocumentResult(file_name=doc_name, pages=pages)
                chunks = source_chunks
                available = {c.id for c in chunks}
                from dataclasses import replace
                topics = [
                    replace(t, chunk_ids=[cid for cid in t.chunk_ids
                                          if cid in available])
                    for t in question_set.topics
                ]
                concepts = [
                    replace(c, chunk_ids=[cid for cid in c.chunk_ids
                                          if cid in available])
                    for c in question_set.concepts
                ]
                qs_for_import = QuestionSet(
                    document={"file_name": doc_name, "pages": len(pages)},
                    questions=question_set.questions,
                    topics=topics,
                    concepts=concepts,
                    meta=question_set.meta,
                    sources=question_set.sources,
                )
                storage_path = str(DOCUMENTS_DIR / doc_name)

            with session_scope() as session:
                info = import_analysis_result(
                    session,
                    document_result=doc_result,
                    storage_path=storage_path,
                    question_set=qs_for_import,
                    chunks=chunks,
                    config={
                        "mode": config.mode,
                        "purpose": config.purpose,
                        "language": config.language,
                    },
                )
            self._db_queue.put(("saved", info))
        except Exception as error:  # noqa: BLE001
            self._db_queue.put(("save_error", str(error)))

    def _poll_db(self, worker: threading.Thread) -> None:
        """Обработать сообщения фонового потока работы с БД."""
        try:
            while True:
                kind, payload = self._db_queue.get_nowait()
                if kind == "saved":
                    self.btn_db.set_enabled(True)
                    run_id = payload.get("generation_run_id")
                    count = len(payload.get("question_ids", {}))
                    self._set_questions_status(
                        f"Сохранено в базу данных: запуск #{run_id}",
                        COLORS["success"])
                    self._toast(f"Сохранено в БД (запуск #{run_id}, вопросов: {count})")
                elif kind == "save_error":
                    self.btn_db.set_enabled(True)
                    self._set_questions_status("Ошибка сохранения в БД",
                                               COLORS["error"])
                    messagebox.showerror("База данных", payload)
                elif kind == "runs_loaded":
                    self._render_db_runs(payload)
                elif kind == "runs_error":
                    self._render_db_error(payload)
                elif kind == "run_loaded":
                    self._apply_db_run(payload)
                elif kind == "run_error":
                    messagebox.showerror("База данных", payload)
                elif kind == "survey_created":
                    survey_id, path = payload
                    self._toast(f"Опрос #{survey_id} создан: {path}")
                    messagebox.showinfo(
                        "Опрос создан",
                        f"Опрос #{survey_id} сохранён в базе данных.\n"
                        f"TXT-файл: {path}")
                elif kind == "survey_error":
                    messagebox.showerror("База данных", payload)
        except queue.Empty:
            pass
        if worker.is_alive():
            self.root.after(60, lambda: self._poll_db(worker))

    @staticmethod
    def _db_list_runs() -> list[dict]:
        """Список запусков генерации из БД (для вкладки «Библиотека»)."""
        from sqlalchemy import func, select

        from src.db.connection import session_scope
        from src.db.models import Document, GenerationRun, Question

        with session_scope() as session:
            rows = session.execute(
                select(
                    GenerationRun.id,
                    Document.file_name,
                    GenerationRun.mode,
                    GenerationRun.language,
                    GenerationRun.started_at,
                    GenerationRun.status,
                    func.count(Question.id),
                )
                .join(Document, Document.id == GenerationRun.document_id)
                .outerjoin(Question,
                           Question.generation_run_id == GenerationRun.id)
                .group_by(GenerationRun.id, Document.file_name,
                          GenerationRun.mode, GenerationRun.language,
                          GenerationRun.started_at, GenerationRun.status)
                .order_by(GenerationRun.id.desc())
            ).all()
        return [
            {
                "id": row[0],
                "file_name": row[1],
                "mode": row[2],
                "language": row[3],
                "started_at": row[4],
                "status": row[5],
                "questions": row[6],
            }
            for row in rows
        ]

    @staticmethod
    def _db_load_run(run_id: int):
        """Восстановить QuestionSet и DocumentResult из БД по номеру запуска."""
        from sqlalchemy import select

        from src.analysis.models import (AnswerOption, Chunk, Concept,
                                         PageSpan, Question, QuestionSet,
                                         SourceBundle, Topic)
        from src.db.connection import session_scope
        from src.db.models import (ChunkSpan, Document, DocumentChunk,
                                   DocumentPage, GenerationConcept,
                                   GenerationRun, GenerationTopic)
        from src.db.models import Question as DBQuestion
        from src.db.models import QuestionOption, QuestionSource
        from src.ocr.models import DocumentResult, PageResult

        with session_scope() as session:
            run = session.get(GenerationRun, run_id)
            if run is None:
                raise ValueError(f"Запуск #{run_id} не найден")
            doc = session.get(Document, run.document_id)
            pages = list(session.scalars(
                select(DocumentPage)
                .where(DocumentPage.document_id == doc.id)
                .order_by(DocumentPage.page_number)
            ))
            page_number_by_id = {p.id: p.page_number for p in pages}

            chunks_db = list(session.scalars(
                select(DocumentChunk)
                .where(DocumentChunk.generation_run_id == run_id)
                .order_by(DocumentChunk.id)
            ))
            chunk_ids = [c.id for c in chunks_db]
            spans = list(session.scalars(
                select(ChunkSpan)
                .where(ChunkSpan.chunk_id.in_(chunk_ids))
                .order_by(ChunkSpan.chunk_id, ChunkSpan.span_order)
            )) if chunk_ids else []
            spans_by_chunk: dict[int, list] = {}
            for sp in spans:
                spans_by_chunk.setdefault(sp.chunk_id, []).append(sp)
            chunk_ext_by_id = {c.id: c.external_chunk_id for c in chunks_db}
            chunk_id_by_ext = {v: k for k, v in chunk_ext_by_id.items()}

            topics_db = list(session.scalars(
                select(GenerationTopic)
                .where(GenerationTopic.generation_run_id == run_id)
                .order_by(GenerationTopic.id)
            ))
            concepts_db = list(session.scalars(
                select(GenerationConcept)
                .where(GenerationConcept.generation_run_id == run_id)
                .order_by(GenerationConcept.id)
            ))
            topic_ext_by_id = {t.id: t.external_topic_id for t in topics_db}

            q_db = list(session.scalars(
                select(DBQuestion)
                .where(DBQuestion.generation_run_id == run_id)
                .order_by(DBQuestion.id)
            ))
            q_ids = [q.id for q in q_db]
            options_db = list(session.scalars(
                select(QuestionOption)
                .where(QuestionOption.question_id.in_(q_ids))
                .order_by(QuestionOption.question_id,
                          QuestionOption.position)
            )) if q_ids else []
            sources_db = list(session.scalars(
                select(QuestionSource)
                .where(QuestionSource.question_id.in_(q_ids))
            )) if q_ids else []
            options_by_q: dict[int, list] = {}
            for opt in options_db:
                options_by_q.setdefault(opt.question_id, []).append(opt)
            source_by_q: dict[int, list] = {}
            for src in sources_db:
                source_by_q.setdefault(src.question_id, []).append(src)

            # ---- Сборка моделей ----
            doc_pages = [
                PageResult(
                    page_number=p.page_number,
                    text=p.page_text,
                    source=p.source,
                    confidence=(float(p.confidence)
                                if p.confidence is not None else None),
                    char_count=p.char_count or len(p.page_text or ""),
                    raw_text=p.raw_text,
                )
                for p in pages
            ]
            document_result = DocumentResult(file_name=doc.file_name,
                                             pages=doc_pages)

            chunks = []
            for c in chunks_db:
                spans_list = [
                    PageSpan(
                        page_number=page_number_by_id[sp.document_page_id],
                        char_start=sp.char_start,
                        char_end=sp.char_end,
                    )
                    for sp in spans_by_chunk.get(c.id, [])
                ]
                chunks.append(Chunk(
                    id=c.external_chunk_id,
                    text=c.chunk_text,
                    spans=spans_list,
                    ocr_confidence=(float(c.ocr_confidence)
                                    if c.ocr_confidence is not None else None),
                ))

            topics = [
                Topic(id=t.external_topic_id, title=t.title,
                      description=t.description, keywords=list(t.keywords),
                      pages=list(t.page_refs))
                for t in topics_db
            ]
            concepts = [
                Concept(term=c.term, definition=c.definition,
                        pages=list(c.page_refs))
                for c in concepts_db
            ]

            purpose = (run.result_meta or {}).get("purpose",
                                                  "knowledge_check")
            questions = []
            for q in q_db:
                sources_q = source_by_q.get(q.id, [])
                src = sources_q[0] if sources_q else None
                ext_chunk = (chunk_ext_by_id.get(src.chunk_id)
                             if src is not None and src.chunk_id else None)
                page_refs = []
                if ext_chunk is not None:
                    db_chunk_id = chunk_id_by_ext.get(ext_chunk)
                    page_refs = sorted({
                        page_number_by_id[sp.document_page_id]
                        for sp in spans_by_chunk.get(db_chunk_id, [])
                    })
                questions.append(Question(
                    id=q.external_question_id or str(q.id),
                    type=q.question_type_code,
                    text=q.question_text,
                    page_refs=page_refs,
                    chunk_id=ext_chunk or "",
                    purpose=purpose,
                    evidence=src.fragment_text if src is not None else "",
                    options=[
                        AnswerOption(
                            id=o.external_option_id or str(o.id),
                            text=o.option_text,
                            is_correct=o.is_correct,
                            verdict=o.verdict,
                        )
                        for o in options_by_q.get(q.id, [])
                    ],
                    scale=q.scale_config,
                    rubric=list(q.rubric or []),
                    topic_id=topic_ext_by_id.get(q.topic_id),
                    scores=dict(q.scores or {}),
                    issues=list(q.issues or []),
                    valid=bool(q.is_valid) if q.is_valid is not None else True,
                ))

            question_set = QuestionSet(
                document={"file_name": doc.file_name, "pages": len(pages)},
                questions=questions,
                topics=topics,
                concepts=concepts,
                meta=dict(run.result_meta or {}),
                sources=SourceBundle(chunks=chunks, pages=[]),
            )
            storage_path = doc.storage_path
        return question_set, document_result, storage_path

    def _open_db_run(self, run_id: int) -> None:
        """Открыть сохранённый в БД запуск генерации."""
        worker = threading.Thread(
            target=self._run_db_load, args=(run_id,), daemon=True)
        worker.start()
        self.root.after(60, lambda: self._poll_db(worker))

    def _run_db_load(self, run_id: int) -> None:
        try:
            data = self._db_load_run(run_id)
            self._db_queue.put(("run_loaded", data))
        except Exception as error:  # noqa: BLE001
            self._db_queue.put(("run_error", str(error)))

    def _apply_db_run(self, data) -> None:
        question_set, document_result, storage_path = data
        self.question_set = question_set
        self.result = document_result
        path = Path(storage_path)
        self.file_path = path if path.is_file() else None
        has_questions = bool(question_set.questions)
        self.btn_export.set_enabled(has_questions)
        self.btn_library.set_enabled(has_questions)
        self.btn_db.set_enabled(has_questions and self.file_path is not None)
        self.btn_save.set_enabled(True)
        self._switch_view("Вопросы")
        self._toast(f"Открыт из БД: {question_set.document.get('file_name', '')}")

    def _create_survey_from_run(self, run_id: int, file_name: str) -> None:
        """Создать опрос в БД из вопросов запуска и выгрузить его в TXT."""
        worker = threading.Thread(
            target=self._run_create_survey,
            args=(run_id, file_name), daemon=True)
        worker.start()
        self.root.after(60, lambda: self._poll_db(worker))

    def _run_create_survey(self, run_id: int, file_name: str) -> None:
        try:
            from sqlalchemy import select

            from src.db.connection import session_scope
            from src.db.models import GenerationRun
            from src.db.repositories import surveys as surveys_repo
            from src.db.services.survey_export import export_survey_to_txt
            from src.db.models import Question as DBQuestion

            with session_scope() as session:
                run = session.get(GenerationRun, run_id)
                if run is None:
                    raise ValueError(f"Запуск #{run_id} не найден")
                q_ids = list(session.scalars(
                    select(DBQuestion.id)
                    .where(DBQuestion.generation_run_id == run_id)
                    .order_by(DBQuestion.id)
                ))
                if not q_ids:
                    raise ValueError("В запуске нет вопросов")
                survey = surveys_repo.create_survey(
                    session,
                    title=f"{file_name} — опрос",
                    description=f"Опрос по документу {file_name}",
                )
                section = surveys_repo.create_section(
                    session, survey_id=survey.id, title="Вопросы")
                for question_id in q_ids:
                    surveys_repo.add_question_to_section(
                        session, section_id=section.id,
                        question_id=question_id)
                survey_id = survey.id

            EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
            base = Path(file_name).stem + "_survey"
            target = EXPORTS_DIR / f"{base}.txt"
            number = 1
            while target.exists():
                target = EXPORTS_DIR / f"{base}_{number}.txt"
                number += 1
            with session_scope() as session:
                export_survey_to_txt(session, survey_id, target,
                                     overwrite=False)
            self._db_queue.put(("survey_created", (survey_id, str(target))))
        except Exception as error:  # noqa: BLE001
            self._db_queue.put(("survey_error", str(error)))


def _enable_dpi_awareness() -> None:
    """Сделать процесс DPI-aware, чтобы Tk корректно измерял и рисовал шрифты."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:  # noqa: BLE001
                pass


def main() -> None:
    """Точка входа в графический интерфейс."""
    _enable_dpi_awareness()
    root = tk.Tk()
    app = App(root)  # noqa: F841 — ссылка держит приложение живым во время mainloop
    root.mainloop()


if __name__ == "__main__":
    main()
