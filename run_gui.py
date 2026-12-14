"""Запуск графического интерфейса приложения AI As For Me.

Запускается из корня проекта::

    python run_gui.py

Требуется Python 3.10+ и зависимости из requirements.txt, а также файл ``.env``
с ключом LLM (см. ``.env.example``).
"""

from __future__ import annotations

import sys

from src.gui import main

if __name__ == "__main__":
    sys.exit(main())
