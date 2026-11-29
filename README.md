# PDF → вопросы и исследовательские опросы

Приложение на Python извлекает текст из PDF и формирует JSON с вопросами,
темами, ключевыми понятиями, оценками качества и точными ссылками на источник.
Поддерживаются текстовый PDF, OCR через Tesseract и языки `rus+eng`.

Проект различает **предметную область** и **назначение вопросов**:

- `mode`: `marketing` или `sociology`;
- `purpose`:
  - `knowledge_check` — проверка знания документа, есть правильные ответы;
  - `survey` — исследование мнений, опыта и поведения, правильных ответов нет.

`knowledge_check` остаётся значением по умолчанию для обратной совместимости.

## Возможности

- Извлечение текстового слоя через PyMuPDF и OCR через Tesseract.
- Чанкинг по предложениям с overlap и `PageSpan` для каждой страницы.
- Темы и ключевые понятия через LLM, частотный fallback тем при ошибке.
- Четыре типа вопросов: `single_choice`, `multi_choice`, `scale`, `open`.
- Отдельные промпты и правила для `knowledge_check` и `survey`.
- Проверка evidence, нейтральности, ясности, схемы, вариантов и дублей.
- Строгий LLM-судья с результатами по ID и статусом проверки.
- Дедупликация, взвешенное ранжирование и квоты по типам.
- JSON-контракт `schema_version=2` со `SourceBundle` и точными `evidence_refs`.

## Как работает pipeline

```text
PDF
 ├─ текстовый слой или OCR
 ├─ DocumentResult.pages
 ├─ чанки + PageSpan
 ├─ темы и понятия (LLM)
 ├─ генерация вопросов по mode + purpose
 ├─ локальная валидация + evidence offsets
 ├─ LLM-судья (опционально)
 ├─ дедупликация и ранжирование
 └─ QuestionSet schema_version=2
    ├─ questions
    ├─ sources.chunks
    ├─ sources.pages
    ├─ topics / concepts
    └─ meta / usage
```

LLM используется через OpenAI-совместимый `/chat/completions`. Реализация
клиента находится в `src/analysis/llm.py` и не требует OpenAI SDK.

## Установка

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Для OCR нужны системные пакеты:

```bash
sudo apt install tesseract-ocr tesseract-ocr-rus tesseract-ocr-eng
```

Проверка:

```bash
tesseract --version
tesseract --list-langs   # должны быть eng и rus
```

## Настройка LLM

```bash
cp .env.example .env
```

Пример `.env`:

```dotenv
LLM_BASE_URL=https://opencode.ai/inference/go/openai/v1
LLM_API_KEY=ваш_ключ
LLM_MODEL=deepseek-v4.1-flash
LLM_TEMPERATURE=0.3
LLM_TIMEOUT=120
LLM_MAX_RETRIES=2
LLM_MAX_TOKENS=3000
```

`.env` и `documents/` находятся в `.gitignore`. Не помещайте реальные ключи в
код, тесты, JSON или логи.

## Запуск CLI

### Исследовательский опрос

```bash
python -m src.analysis.pipeline documents/file.pdf \
  --mode marketing \
  --purpose survey \
  --questions 12 \
  --out marketing_survey.json
```

```bash
python -m src.analysis.pipeline documents/file.pdf \
  --mode sociology \
  --purpose survey \
  --questions 12 \
  --out sociology_survey.json
```

В survey-режиме варианты не делятся на правильные и неправильные:

- `single_choice`: респондент выбирает один подходящий вариант;
- `multi_choice`: все подходящие ему варианты;
- `scale`: оценка отношения или опыта по шкале 1–5;
- `open`: свободный ответ и три критерия его последующего кодирования.

### Проверка знания документа

```bash
python -m src.analysis.pipeline documents/file.pdf \
  --mode marketing \
  --purpose knowledge_check \
  --questions 12 \
  --out knowledge.json
```

В этом режиме:

- `single_choice`: ровно 4 варианта и один правильный;
- `multi_choice`: 5–6 вариантов и 2–3 правильных;
- `scale`: утверждение и шкала 1–5;
- `open`: вопрос и три критерия оценки ответа.

### Полезные флаги

| Флаг | Назначение |
|---|---|
| `--mode` | Предметная область: `marketing` или `sociology` |
| `--purpose` | `knowledge_check` или `survey` |
| `--questions` | Желаемое число итоговых вопросов |
| `--max-chunks` | Максимум чанков для тем и генерации |
| `--no-judge` | Не вызывать LLM-судью |
| `--min-neutrality` | Порог нейтральности, по умолчанию `0.6` |
| `--seed` | Детерминированное распределение типов |
| `--language` | Язык результата, по умолчанию `ru` |
| `--out` | Файл JSON; без флага результат выводится в stdout |

Стандартный микс имеет веса `single/multi/scale/open = 6/3/2/1`. При малом
числе вопросов некоторые типы могут отсутствовать. После валидации итоговое
количество также может быть меньше запрошенного — это отражается в
`meta.degraded` и `meta.dropped`.

## Использование из Python

```python
from src.analysis import AnalysisConfig, analyze_pdf

result = analyze_pdf(
    "documents/file.pdf",
    config=AnalysisConfig(
        mode="marketing",
        purpose="survey",
        total_questions=8,
        use_judge=True,
    ),
)

for question in result.questions:
    print(question.id, question.purpose, question.type, question.text)
    print(question.evidence_refs)

with open("result.json", "w", encoding="utf-8") as output:
    output.write(result.to_json(indent=2))
```

Для равного микса всех четырёх типов:

```python
config = AnalysisConfig(
    purpose="survey",
    total_questions=4,
    mix={"single_choice": 1, "multi_choice": 1, "scale": 1, "open": 1},
    max_chunks=1,
)
```

## Формат JSON v2

Сокращённый пример survey-результата:

```json
{
  "document": {"file_name": "file.pdf", "pages": 3},
  "schema_version": 2,
  "sources": {
    "chunks": [
      {
        "id": "chunk-0001",
        "text": "...",
        "spans": [
          {"page_number": 1, "char_start": 0, "char_end": 800}
        ]
      }
    ],
    "pages": [
      {
        "page_number": 1,
        "text": "...",
        "source": "text_layer",
        "coordinate_space": "raw_text"
      }
    ]
  },
  "questions": [
    {
      "id": "q-0001",
      "type": "single_choice",
      "purpose": "survey",
      "text": "Как часто вы сравниваете товары перед покупкой?",
      "chunk_id": "chunk-0001",
      "page_refs": [1],
      "evidence": "Цитата, задающая тему вопроса",
      "evidence_refs": [
        {
          "page_number": 1,
          "char_start": 120,
          "char_end": 158,
          "coordinate_space": "raw_text",
          "match_type": "exact"
        }
      ],
      "options": [
        {"id": "o1", "text": "Никогда", "is_correct": null, "verdict": null}
      ],
      "review_status": "not_requested",
      "valid": true
    }
  ],
  "meta": {
    "purpose": "survey",
    "generated": 4,
    "valid": 4,
    "selected": 4,
    "dropped": 0,
    "degraded": false,
    "usage": {}
  }
}
```

`SourceBundle` содержит только чанки и страницы, нужные отобранным вопросам.
`chunk_id` каждого вопроса должен разрешаться в `sources.chunks`.

### Координаты evidence

- `char_start` включительно, `char_end` — не включая;
- `raw_text`: offsets относятся к исходному тексту текстового слоя;
- `page_text`: offsets относятся к `PageResult.text`, в том числе OCR;
- `match_type=exact`: буквальное совпадение;
- `match_type=normalized`: совпадение после Unicode casefold, нормализации
  пробелов и удаления пунктуации; grounding score равен `0.9` вместо `1.0`.

Для текстового интерфейса выделение выполняется без fuzzy-поиска:

```python
pages = {page.page_number: page for page in result.sources.pages}
ref = question.evidence_refs[0]
fragment = pages[ref.page_number].text[ref.char_start : ref.char_end]
```

При normalized match `fragment` может отличаться от `evidence` пунктуацией или
пробелами. Ориентиром для выделения служит именно `EvidenceRef`.

Допуска по первым 80 символам больше нет. Частичная цитата или цитата с
выдуманным окончанием отклоняется. Если цитата пересекает границу spans или
страниц, `evidence_refs` содержит упорядоченные диапазоны её частей.

**PDF `rects/quads` и OCR bounding boxes пока не возвращаются.** Для подсветки
непосредственно в PDF viewer потребуется отдельный геометрический контракт.

## Валидация и LLM-судья

Локальная валидация всегда выполняется, даже с `--no-judge`.

Для всех типов проверяются полная evidence, нейтральность, ясность, дубли и
схема. Для scale требуются диапазон 1–5, пустые `options` и непустые labels
для 1 и 5. Для open требуются пустые `options` и ровно три rubric-критерия.
Для survey-вариантов `is_correct` должен быть `null`. Некорректные типы в ответе
генератора не преобразуются в допустимые значения, а записываются в
`parse_errors` и отбраковывают кандидата.

Судья получает полный вопрос и полный текст чанка:

- в `knowledge_check`: `evidence_supported`, `answerable`, оценки и verdict
  каждого варианта;
- в `survey`: `evidence_supported`, `source_relevance`,
  `methodological_quality`, нейтральность и ясность, без правильных ответов.

Результаты сопоставляются по ID, обязательные поля и число verdicts проверяются.
Поле `review_status` принимает значения:

- `not_requested` — судья отключён или локальная проверка уже не пройдена;
- `pending` — проверка выполняется;
- `reviewed` — ответ судьи успешно применён;
- `failed` — судья завершился ошибкой, вопрос не попадает в итоговый набор.

Скрытого fail-open нет: низкие оценки и failed review делают вопрос невалидным.
Это осознанное поведенческое изменение контракта v2: при обязательном судье
временная ошибка проверки может сократить итоговый набор до нуля. Для
best-effort режима без такого требования используйте `--no-judge`.
При этом вопросы с отдельными предупреждениями судьи могут остаться в выдаче;
их `issues` и оценки нужно учитывать при ручном просмотре.

## Демо-данные и проверки

PDF в `documents/` не отслеживаются git. Сгенерировать демонстрационные файлы:

```bash
python scripts/make_sample_pdfs.py
```

Создаются `text.pdf`, `scan.pdf`, `mixed.pdf`, `sample_marketing.pdf` и
`sample_sociology.pdf`.

Тесты:

```bash
python -m unittest discover -s tests -v
```

Ожидается **108 тестов, OK**. Analysis-тесты используют FakeLLM и не требуют API.
Tesseract-тесты локальные и могут зависеть от установленного OCR.

Smoke:

```bash
python scripts/smoke_test.py --skip-llm
python scripts/smoke_test.py
```

Offline smoke проверяет зависимости, Tesseract, демо-PDF и чанкинг. Полный
smoke дополнительно проверяет подключение и реальный survey-pipeline, включая
`schema_version`, SourceBundle, `evidence_refs` и `is_correct=null`.

## Структура проекта

```text
src/ocr/                 извлечение, OCR, render, preprocess, модели страниц
src/analysis/
  chunking.py            чанки и PageSpan
  evidence.py            exact/normalized поиск и offsets evidence
  topics.py              темы и понятия
  generate.py            генерация вопросов и распределение типов
  prompts.py             промпты mode/purpose, судья и темы
  validate.py            схемы, локальные правила и LLM-судья
  rank.py                дедупликация и ранжирование
  pipeline.py            SourceBundle, сквозной pipeline и CLI
  models.py              QuestionSet, EvidenceRef, SourceBundle и другие модели
  llm.py                 OpenAI-совместимый клиент
scripts/                 демо-PDF и smoke
tests/                   unit- и контрактные тесты
documents/               локальные PDF (gitignored)
```

## Производительность и стоимость

При успешном пути число вызовов приблизительно равно:

```text
1 topics + число уникальных пар (chunk, question_type)
+ ceil(число локально валидных вопросов / 2) judge
```

Вызовы выполняются последовательно. Клиентского response cache нет. Сетевые
ошибки и 429/5xx повторяются по настройкам `LLM_MAX_RETRIES`; generation и judge
имеют дополнительные fallback-стратегии. `finish_reason=length` считается
ошибкой и запускает соответствующий retry/fallback.

Фактические `prompt_tokens`, `completion_tokens`, `total_tokens` и `cost`
накапливаются в `meta.usage`, если API их возвращает.

## Ограничения

- Итоговое число вопросов не гарантировано: генерация не выполняет повторный
  добор после валидации и дедупликации. Смотрите `meta.degraded` и `dropped`.
- LLM-судья и LLM-генератор могут ошибаться. Для реальных исследований нужна
  ручная проверка методолога.
- Полнота и непересекаемость survey-категорий проверяются эвристически и через
  судью, но не доказываются формально.
- Дедупликация лексическая, без embeddings и морфологии.
- Гибридная страница с достаточным текстовым слоем может не отправляться в OCR,
  даже если часть содержимого находится в изображении.
- OCR confidence вычисляется только по словам, прошедшим порог, и не показывает
  долю удалённого текста. Таймаут и общий лимит OCR-страниц не настроены.
- Источники содержат текст документа. При работе с конфиденциальными PDF их
  нужно защищать так же, как исходные файлы и отправляемые LLM-фрагменты.
- БД и миграции в репозитории отсутствуют. При интеграции `is_correct` для
  survey следует хранить как nullable, а `schema_version` и `purpose` —
  сохранять вместе с вопросами.
