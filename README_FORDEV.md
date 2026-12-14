# PDF → вопросы → опросник

Превращает PDF-документ в набор проверенных вопросов по тексту: с вариантами ответов, шкалами, рубриками и ссылками на страницы. Поток C позволяет сохранять вопросы в PostgreSQL, собирать из них опросники, редактировать структуру, задавать переходы и экспортировать готовую анкету в TXT.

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
 ├─ JSON с вопросами, оценками и ссылками на страницы (поток B)
 └─ PostgreSQL (поток C) → CRUD → секции/порядок/переходы → TXT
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
- **Сохранение в PostgreSQL:** схема из 18 таблиц, модели SQLAlchemy, создание и редактирование вопросов и опросников.
- **Сборка анкеты:** секции, порядок, перенос вопросов и условные переходы по `single_choice`.
- **Экспорт опросника в TXT:** читаемый текст с нумерацией, вариантами ответа, шкалами и правилами переходов.
- **Привязка к источнику:** связь вопроса с чанком или страницей PDF, получение цитаты и статуса её проверки.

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

Пошаговая инструкция для WSL (Ubuntu), а также установка на Windows и описание
графического интерфейса — в корневом `README.md`.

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
python -m unittest discover -s tests -v   # 123 теста, OK
python -m pytest -q                       # tests/ + src/db/tests/
```

В исходном архиве потоков A/B было **87 тестов**. Тесты этапа анализа не ходят в сеть — используют `FakeLLM`. Для потока C добавлены отдельные тесты в `src/db/tests/` (запускаются через `pytest`), в том числе интеграционные с PostgreSQL (см. ниже). Дублирующиеся модули `tests/test_survey_export_*` и `src/db/tests/test_survey_export_*` собираются через `--import-mode=importlib` (задано в `pytest.ini`), поэтому `pytest -q` из корня работает без ошибок.

Тестовый набор PDF (`tests/test_sample_pdfs.py`) проверяет генерацию и распознавание `text.pdf`, `scan.pdf`, `mixed.pdf`, `sample_marketing.pdf`, `sample_sociology.pdf`; юнит-тесты логики GUI — в `tests/test_gui_logic.py`.

Быстрая проверка окружения:

```bash
python scripts/smoke_test.py --skip-llm   # без API
python scripts/smoke_test.py              # с реальным LLM
```

## Структура

```
src/
  ocr/                     извлечение текста, OCR, рендер, модели страниц
  analysis/
    chunking.py            чанки и page_refs
    topics.py              темы и понятия
    generate.py            генерация 4 типов вопросов
    prompts.py             промпты marketing/sociology, судья, темы
    validate.py            правила, нейтральность, варианты, LLM-судья
    rank.py                дедуп, оценка, отбор
    pipeline.py            сквозной конвейер и CLI
    llm.py                 клиент OpenAI-совместимого API
  db/
    docker-compose.yml     PostgreSQL в Docker
    schema_postgresql_v2.sql
    smoke_test.sql
    connection.py          подключение и транзакции SQLAlchemy
    models.py              ORM-модели 18 таблиц
    verify_schema.py       сверка ORM и существующей БД
    repositories/
      questions.py         CRUD вопросов
      surveys.py           CRUD опросов и секций
    services/
      survey_builder.py    сборка, порядок, ветвления (#21)
      survey_export.py     экспорт анкеты в TXT (#23)
      source_links.py      документы, чанки и источники (#24)
    demo_crud.py
    demo_survey_builder.py
    demo_export_survey.py
    demo_source_links.py
    export_survey.py        CLI экспорта
    show_question_sources.py  CLI просмотра источников
scripts/                   генерация демо-PDF, smoke-тест
tests/                     тесты A/B и дополнительные тесты потока C
documents/                 локальные PDF (gitignored)
exports/                   созданные TXT-файлы (при использовании экспорта)
```

Файлы в `src/db/` относятся к разработанному потоку C. В базовом архиве потоков A/B от ноября 2026 года их ещё не было — они добавляются из отдельных модулей задач #19–#24.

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

## Поток C: база данных и работа с опросниками

Поток C расширяет результат анализа PDF до редактируемого опросника. Он использует существующие классы и данные потоков A/B, а для хранения — **PostgreSQL + SQLAlchemy**. Схема БД проектировалась в задачах #19–#20; функции опросника реализованы в #21–#24.

| Задача | Реализованный компонент | Возможности |
|---|---|---|
| **#19–#20** Модель и БД | `schema_postgresql_v2.sql`, `src/db/models.py` | 18 таблиц, внешние ключи, ограничения, ORM-модели |
| **#22** CRUD | `src/db/repositories/` | создание, просмотр, изменение и удаление вопросов/опросов, управление секциями и вариантами |
| **#21** Сборка опросника | `src/db/services/survey_builder.py` | порядок секций/вопросов, перенос и удаление включений, условные переходы |
| **#23** Экспорт | `src/db/services/survey_export.py` | экспорт собранного опроса в TXT (UTF-8) |
| **#24** Источники | `src/db/services/source_links.py` | сохранение документов и чанков, привязка вопроса к цитате, получение данных для проверки |

### Модель данных

База включает **18 таблиц**:

| Группа | Таблицы |
|---|---|
| PDF и OCR | `documents`, `document_pages` |
| Запуски генерации и чанки | `generation_runs`, `document_chunks`, `chunk_spans` |
| Темы и понятия | `generation_topics`, `topic_chunks`, `generation_concepts`, `concept_chunks` |
| Банк вопросов и источники | `question_types`, `questions`, `question_options`, `question_sources` |
| Опросы | `surveys`, `survey_documents`, `survey_sections`, `survey_questions`, `survey_logic_rules` |

`questions` хранит вопрос как самостоятельную сущность. Таблица `survey_questions` хранит **включение вопроса** в конкретный опрос (секция, позиция, обязательность): один вопрос может использоваться в нескольких анкетах. Условные переходы ссылаются именно на ID включений, а не на ID вопроса из банка.

Система сохраняет четыре типа вопросов, используемые потоком B: `single_choice`, `multi_choice`, `scale`, `open`. Для автоматически сгенерированных вопросов дополнительно сохраняются оценки и замечания генератора; для источников — ссылки на страницу/чанк и цитаты.

### Развёртывание PostgreSQL в Docker

Нужны Docker Compose и запущенный Docker. Команды для БД выполняются в каталоге `src/db`, а команды Python-модулей — **из корня проекта**.

1. Установить зависимости для Python-потока C (из корня проекта). Они уже входят в общий `requirements.txt` (включая `pytest`):

   ```bash
   python3 -m pip install -r requirements.txt
   ```

2. Создать настройки PostgreSQL: файл `src/db/.env` (или указать те же переменные в корневом `.env` — `connection.py` читает `src/db/.env`, а при его отсутствии корневой `.env`), указать свои значения:

   ```dotenv
   POSTGRES_HOST=127.0.0.1
   POSTGRES_PORT=5433
   POSTGRES_USER=survey_user
   POSTGRES_PASSWORD=YOUR_LOCAL_PASSWORD
   POSTGRES_DB=survey_builder
   ```

   Здесь `5433` — **порт на macOS** в рабочем варианте проекта, где локальный PostgreSQL уже занимает `5432`; внутри Docker сервер по-прежнему использует `5432`. Значения пользователя и имени БД могут быть другими: используйте те, которые реально заданы при инициализации контейнера. Переменные `POSTGRES_HOST` и `POSTGRES_PORT` используются Python-подключением; Docker Compose читает `POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`.

3. Запустить контейнер:

   ```bash
   cd src/db
   docker compose up -d
   docker compose ps
   ```

4. Проверить создание таблиц и выполнить SQL Smoke Test:

   ```bash
   docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\dt"'
   docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < smoke_test.sql
   ```

5. Вернуться в корень проекта и проверить соединение/схему:

   ```bash
   cd ../..
   python3 -m src.db.connection
   python3 -m src.db.verify_schema
   ```

При корректном развёртывании `connection.py` покажет базу, пользователя и **18 таблиц** в `public`. `verify_schema.py` сравнивает ORM-модели с имеющимися таблицами, столбцами и первичными ключами, но **не** проверяет все `CHECK`-ограничения и триггеры.

> **Важно:** пароль в `src/db/.env` относится к PostgreSQL в Docker и не обязан совпадать с паролем локального PostgreSQL на macOS. Не коммитьте `.env`. SQL в `/docker-entrypoint-initdb.d` применяется только при первоначальной инициализации *пустого* тома данных. Не используйте `docker compose down -v`, если в БД уже есть важные данные.

### CRUD: вопросы и опросы (#22)

Репозитории находятся в `src/db/repositories/questions.py` и `surveys.py`. В них реализованы операции с ручными вопросами, вариантами ответа, опросами, секциями и включениями вопросов. Компоненты не выполняют `commit` самостоятельно: транзакцией управляет вызывающий код.

Пример создания опросника:

```python
from src.db.connection import session_scope
from src.db.repositories.questions import create_manual_question
from src.db.repositories.surveys import (
    create_survey, create_section, add_question_to_section,
)

with session_scope() as db:
    question = create_manual_question(
        db,
        text="Как часто вы совершаете покупки?",
        question_type_code="single_choice",
        options=["Ежедневно", "Раз в неделю", "Реже"],
    )
    survey = create_survey(db, title="Покупательское поведение")
    section = create_section(db, survey_id=survey.id, title="Привычки")
    add_question_to_section(db, section_id=section.id, question_id=question.id)
```

`session_scope()` подтверждает изменения (`COMMIT`) после успешного выхода и откатывает их (`ROLLBACK`) при ошибке. Проверки:

```bash
python3 -m src.db.demo_crud                     # демонстрация, ROLLBACK
RUN_DB_TESTS=1 python3 -m pytest -q src/db/tests/test_db_integration.py
```

Если воспроизводится ошибка ограничения `ck_question_json` при создании не-шкального вопроса, проверьте, что в `src/db/models.py` для поля `Question.scale_config` используется `JSONB(none_as_null=True)` — Python `None` должен сохраняться как SQL `NULL`.

### Сборка опросника (#21)

Модуль `survey_builder.py` позволяет изменять порядок секций и вопросов, переносить вопросы между секциями одного опроса, удалять включения с перенумерацией, создавать и удалять условные переходы. Для получения структуры готовой анкеты используется `get_survey_structure(session, survey_id)`.

В текущем MVP переходы поддерживаются для **`single_choice`**, по конкретному варианту ответа, только **вперёд** в пределах одного опроса. При отсутствии подходящего правила система переходит к следующему вопросу по порядку. Ответы респондентов не сохраняются.

```bash
python3 -m pytest -q src/db/tests/test_survey_builder_unit.py
RUN_DB_TESTS=1 python3 -m pytest -q src/db/tests/test_survey_builder_integration.py
python3 -m src.db.demo_survey_builder             # ROLLBACK
```

### Экспорт опросника (#23)

Сервис формирует TXT в кодировке UTF-8: заголовок, описание, секции, последовательная нумерация, варианты, шкалы, обязательность и понятные инструкции переходов. Служебные оценки LLM, пометки правильных ответов и доказательные цитаты в текст для респондентов не включаются.

Для демонстрации (создаётся TXT, но изменения в БД откатываются):

```bash
python3 -m src.db.demo_export_survey --out exports/demo_survey.txt
```

Для **уже сохранённого** опроса с реальным ID:

```bash
python3 -m src.db.export_survey --survey-id 1 --out exports/survey_1.txt
# Повторная запись существующего файла:
python3 -m src.db.export_survey --survey-id 1 --out exports/survey_1.txt --overwrite
# Без печати правил переходов:
python3 -m src.db.export_survey --survey-id 1 --out exports/print.txt --no-logic
```

Команды с ID `1` — пример; если демонстрация запускалась с `ROLLBACK`, такой опрос не сохранён. Экспортируются все вопросы, включённые в секции, **в том числе `draft`/`rejected`**: перед публикацией необходима проверка статуса человеком.

```bash
python3 -m pytest -q src/db/tests/test_survey_export_unit.py
RUN_DB_TESTS=1 python3 -m pytest -q src/db/tests/test_survey_export_integration.py
```

### Привязка вопроса к источнику (#24)

`source_links.py` сохраняет результат обработки PDF (поток A), текстовые чанки и их позиции (поток B), вопросы и связи с цитатами. Поддерживаются как автоматические ссылки на чанк, так и ручные ссылки на страницу.

При чтении источника `get_question_sources(session, question_id=...)` возвращает цитату, документ, страницы, смещения и вычисленный `evidence_status`:

- `exact` — цитата дословно найдена;
- `normalized` — совпадает после нормализации;
- `partial` — только частичное совпадение, нужна ручная проверка;
- `unverified` — совпадение не найдено;
- `missing` — цитата отсутствует.

Важный контракт: `QuestionSet` потока B содержит `chunk_id`, `page_refs` и `evidence`, но **не содержит сами объекты `Chunk`**. Для сохранения точных ссылок передавайте в `import_analysis_result()` также список **тех же чанков**, которые использовались генератором, или детерминированно воспроизведённых чанков с идентичной конфигурацией:

```python
from src.ocr.pipeline import process_pdf
from src.analysis.chunking import chunk_document
from src.analysis.pipeline import analyze_document, AnalysisConfig
from src.db.connection import session_scope
from src.db.services.source_links import import_analysis_result

pdf_path = "documents/report.pdf"
parsed = process_pdf(pdf_path)
config = AnalysisConfig(mode="sociology")
chunks = chunk_document(parsed, config.chunking)
question_set = analyze_document(parsed, config=config)  # необходим настроенный LLM

with session_scope() as db:
    result = import_analysis_result(
        db,
        document_result=parsed,
        storage_path=pdf_path,
        question_set=question_set,
        chunks=chunks,
    )
    print(result["question_ids"])
```

Передача несовпадающих чанков отклоняется вместо создания неверных ссылок. Символьные позиции фрагментов не равны геометрическим координатам на PDF-странице; визуальная подсветка исходного PDF ещё не реализована.

```bash
python3 -m pytest -q src/db/tests/test_source_links_unit.py
RUN_DB_TESTS=1 python3 -m pytest -q src/db/tests/test_source_links_integration.py
python3 -m src.db.demo_source_links
# Для уже сохранённого вопроса:
python3 -m src.db.show_question_sources --question-id 1
```

### Примечания по проверке и запуску

- Все Python-команды `python3 -m src.db...` и `python3 -m pytest ...` запускаются **из корня проекта** при работающем Docker PostgreSQL. Пропущенные интеграционные тесты включаются через `RUN_DB_TESTS=1`.
- `demo_crud.py`, `demo_survey_builder.py`, `demo_source_links.py` используют откат изменений по умолчанию. `demo_export_survey.py` откатывает изменения в БД, но сохраняет созданный TXT на диске.
- Для сохранения примеров в БД отдельные демонстрации поддерживают `--commit` (сверяйтесь с их README); не используйте его, если нужны только тесты.
- Если реальный сервер PostgreSQL уже создан и содержит данные, **не** запускайте скрипт создания новой схемы повторно: изменения структуры должны оформляться миграциями.
- Пользователи, ответы респондентов, веб-интерфейс и полноценный сквозной запуск PDF → LLM → редактор → экспорт пока не реализованы как единое приложение. Реализованы отдельные программные модули для такой интеграции.

## Ограничения

- Поток B возвращает JSON; собранные в БД анкеты потока C экспортируются в TXT. Экспорта напрямую в Google Forms / Moodle / DOCX / PDF пока нет.
- Дедупликация без эмбеддингов и морфологии: сложные перефразы ловит LLM-судья, но не все.
- `scale` проверяет наличие `min/max/labels`, но не требует явных текстовых якорей.
- LLM может ошибаться: grounding-проверка отбрасывает вопросы без цитаты, но результат стоит просматривать вручную. Статус `partial`/`unverified` в потоке C не означает подтверждённый источник.
- Reasoning-модели тратят много токенов на рассуждения; при обрыве ответа генерация повторяется с большим лимитом.
