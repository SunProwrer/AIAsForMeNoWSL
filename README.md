# PDF → вопросы

Превращает PDF-документ в набор проверенных вопросов по тексту: с вариантами ответов, шкалами, рубриками и ссылками на страницы.

Поддерживает обычные PDF с текстовым слоем и сканы (OCR), русский и английский языки, два режима генерации — **маркетинг** и **социология**.

## Как это работает

```
PDF
 │
 ├─ текстовый слой? ── да ──► извлечение текста
 │                    нет ──► рендер страницы → OCR (Tesseract)
 │
 ├─ чанки по страницам (с overlap и page_refs)
 ├─ темы и ключевые понятия (LLM)
 ├─ генерация вопросов (single / multi / scale / open)
 ├─ проверка: grounding, нейтральность, ясность, варианты, дубли
 ├─ ранжирование и отбор с квотами по типам
 └─ JSON с вопросами, оценками и ссылками на страницы
```

Каждый вопрос содержит дословную цитату `evidence` из документа и `page_refs` — страницы, к которым он относится.

## Возможности

- **Текст + OCR:** текстовый слой через PyMuPDF, сканы через Tesseract (`rus+eng`).
- **Чанкинг:** по предложениям и абзацам, с перекрытием, без потери ссылки на страницу.
- **Темы и понятия:** 5–10 тем и 5–15 ключевых понятий на документ.
- **4 типа вопросов:**
  - `single_choice` — 4 варианта, 1 верный;
  - `multi_choice` — 5–6 вариантов, 2–3 верных;
  - `scale` — утверждение + шкала 1–5;
  - `open` — вопрос + критерии оценки.
- **Два режима промптов:** `marketing` и `sociology`.
- **Фильтрация:** цитата должна быть в тексте, формулировка нейтральной, варианты — без дублей и неоднозначности.
- **LLM-судья:** проверяет отвечаемость, нейтральность, ясность и каждый вариант ответа.
- **Дедупликация и ранжирование:** SequenceMatcher + пересечение слов, взвешенная оценка, квоты по типам.

## Установка

```bash
git clone <repo-url> AIAsForMeNoWSL
cd AIAsForMeNoWSL

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

sudo apt install tesseract-ocr tesseract-ocr-rus tesseract-ocr-eng
```

Проверка OCR:

```bash
tesseract --version
tesseract --list-langs   # должны быть eng, rus
```

## Настройка LLM

Нужен OpenAI-совместимый API. Пример для OpenCode Go:

```bash
cp .env.example .env
```

```dotenv
LLM_BASE_URL=https://opencode.ai/inference/go/openai/v1
LLM_API_KEY=ваш_ключ
LLM_MODEL=deepseek-v4.1-flash
LLM_TEMPERATURE=0.3
LLM_TIMEOUT=120
LLM_MAX_RETRIES=2
LLM_MAX_TOKENS=3000
```

`.env` уже в `.gitignore` — ключ не попадёт в репозиторий.

## Запуск

### CLI

```bash
# маркетинг
python -m src.analysis.pipeline documents/file.pdf \
  --mode marketing --questions 12 --out result_marketing.json

# социология
python -m src.analysis.pipeline documents/file.pdf \
  --mode sociology --questions 12 --out result_sociology.json

# быстрее и дешевле, без LLM-судьи
python -m src.analysis.pipeline documents/file.pdf \
  --questions 8 --no-judge --out result.json
```

Полезные флаги:

| Флаг | Значение |
|---|---|
| `--mode` | `marketing` или `sociology` |
| `--questions` | сколько итоговых вопросов вернуть |
| `--max-chunks` | сколько чанков использовать как источники |
| `--no-judge` | отключить LLM-судью |
| `--min-neutrality` | порог нейтральности (по умолчанию 0.6) |
| `--seed` | детерминированное распределение типов |
| `--out` | путь к JSON (по умолчанию stdout) |

### Python

```python
from src.analysis import analyze_pdf, AnalysisConfig

result = analyze_pdf(
    "documents/file.pdf",
    config=AnalysisConfig(mode="marketing", total_questions=8),
)

for question in result.questions:
    print(question.id, question.type, question.page_refs)
    print(question.text)
    print("scores:", question.scores, "issues:", question.issues)

open("result.json", "w", encoding="utf-8").write(result.to_json(indent=2))
```

Только чанки:

```bash
python -m src.analysis.chunking documents/file.pdf --out chunks.json
```

## Демо-данные

`documents/` в `.gitignore`, поэтому PDF там не хранятся в git. Сгенерировать тестовые файлы:

```bash
python scripts/make_sample_pdfs.py
```

Появятся:

- `text.pdf` — текстовый слой;
- `scan.pdf` — скан;
- `mixed.pdf` — текст + скан;
- `sample_marketing.pdf`, `sample_sociology.pdf` — содержательные примеры.

## Тесты

```bash
python -m unittest discover -s tests -v
```

Ожидается **87 тестов, OK**. Тесты этапа анализа не ходят в сеть — используют `FakeLLM`.

Быстрая проверка окружения:

```bash
python scripts/smoke_test.py --skip-llm   # без API
python scripts/smoke_test.py              # с реальным LLM
```

## Структура

```
src/ocr/                 извлечение текста, OCR, рендер, модели страниц
src/analysis/
  chunking.py            чанки и page_refs
  topics.py              темы и понятия
  generate.py            генерация 4 типов вопросов
  prompts.py             промпты marketing/sociology, судья, темы
  validate.py            правила, нейтральность, варианты, LLM-судья
  rank.py                дедуп, оценка, отбор
  pipeline.py            сквозной конвейер и CLI
  llm.py                 клиент OpenAI-совместимого API
scripts/                 генерация демо-PDF, smoke-тест
tests/                   unit-тесты
documents/               локальные PDF (gitignored)
```

## Формат результата

```json
{
  "document": { "file_name": "file.pdf", "pages": 6 },
  "topics": [{ "id": "t1", "title": "Метрики бренда", "pages": [1] }],
  "concepts": [{ "term": "NPS", "definition": "...", "pages": [1] }],
  "questions": [
    {
      "id": "q-0001",
      "type": "single_choice",
      "text": "Что показывает метрика NPS?",
      "page_refs": [1],
      "evidence": "Метрика NPS показывает...",
      "options": [
        { "text": "Готовность рекомендовать", "is_correct": true, "verdict": "supported" }
      ],
      "scores": { "grounding": 1.0, "neutrality": 0.95, "total": 0.97 },
      "issues": []
    }
  ],
  "meta": { "model": "...", "prompt_version": "...", "usage": {} }
}
```

## Ограничения

- Экспорт только в JSON (без Google Forms / Moodle / DOCX).
- Дедупликация без эмбеддингов и морфологии: сложные перефразы ловит LLM-судья, но не все.
- `scale` проверяет наличие `min/max/labels`, но не требует явных текстовых якорей.
- LLM может ошибаться: grounding-проверка отбрасывает вопросы без цитаты, но результат стоит просматривать вручную.
- Reasoning-модели тратят много токенов на рассуждения; при обрыве ответа генерация повторяется с большим лимитом.
