# Схема БД системы составления опросников — v2

Это **новая схема для пустой PostgreSQL 13+**. Она заменяет предварительную схему из задач #19–#20 и учитывает код потоков A/B из `AIAsForMeNoWSL-main.zip` (29.11.2026), а также задачи #21–#24 потока C.

## Быстрый запуск: Docker Compose

1. Установите Docker с поддержкой `docker compose`.
2. В каталоге с файлами скопируйте `.env.example` в `.env` и измените `POSTGRES_PASSWORD`.
3. Выполните:

   ```bash
   docker compose up -d
   ```

4. Проверьте таблицы:

   ```bash
   docker compose exec db psql -U survey_user -d survey_builder -c '\dt'
   ```

   Если вы поменяли `POSTGRES_USER`/`POSTGRES_DB`, используйте новые значения.
5. Запустите проверочную запись (все тестовые INSERT откатываются):

   ```bash
   docker compose exec -T db psql -v ON_ERROR_STOP=1 -U survey_user -d survey_builder < smoke_test.sql
   ```

   При других переменных замените имя пользователя и базы.

**Важно:** `/docker-entrypoint-initdb.d/01_schema.sql` запускается PostgreSQL-контейнером **только при создании пустого тома данных**. Изменения SQL после первого запуска не применяются сами. Не удаляйте том с реальными данными; для изменений используйте миграции.

## Запуск на установленном PostgreSQL без Docker

В терминале с доступом к серверу PostgreSQL:

```bash
createdb survey_builder
psql -v ON_ERROR_STOP=1 -d survey_builder -f schema_postgresql_v2.sql
psql -v ON_ERROR_STOP=1 -d survey_builder -f smoke_test.sql
psql -d survey_builder -c '\dt'
```

При необходимости укажите параметры подключения через `-U`, `-h`, `-p` и настройте права на создание базы.

## Таблицы (18)

| Подсистема | Таблицы |
|---|---|
| PDF / OCR | `documents`, `document_pages` |
| Запуски B | `generation_runs`, `document_chunks`, `chunk_spans` |
| Темы и понятия B | `generation_topics`, `topic_chunks`, `generation_concepts`, `concept_chunks` |
| Вопросы | `question_types`, `questions`, `question_options`, `question_sources` |
| Опросы C | `surveys`, `survey_documents`, `survey_sections`, `survey_questions`, `survey_logic_rules` |

### Важные соответствия моделям Python

- `PageResult.text` → `document_pages.page_text`; `PageResult.raw_text` → `document_pages.raw_text` (нужно хранить **до очистки**, если есть).
- `Chunk.id` → `document_chunks.external_chunk_id` **в пределах `generation_run_id`**. Локальный `chunk-0001` повторяется при новом запуске.
- `Chunk.spans[]` → `chunk_spans`; позиции `[char_start, char_end)` считаются относительно `raw_text`, а при его отсутствии — `page_text`.
- `Topic`, `Concept` → `generation_topics`, `generation_concepts` и их связи с чанками.
- `Question.id` → `questions.external_question_id` **в пределах `generation_run_id`** (например, `q-0001`).
- `Question.type` → `question_types.code`: **`single_choice`, `multi_choice`, `scale`, `open`**.
- `Question.scale`, `rubric`, `scores`, `issues`, `valid` → `questions.scale_config`, `rubric`, `scores`, `issues`, `is_valid`.
- `AnswerOption.id/text/is_correct/verdict` → `question_options.external_option_id/option_text/is_correct/verdict`.
- `Question.chunk_id` + `Question.evidence` → `question_sources.chunk_id` + `question_sources.fragment_text`.
- `Question.page_refs` выводится через `chunk_spans → document_pages` для ссылки на чанк. Отдельно в `questions` не дублируется.
- `QuestionSet.meta` → `generation_runs.result_meta` (плюс `mode`, `model_name`, `prompt_version`).

**Существенный нюанс интеграции:** `analyze_document()` строит `chunks` внутри функции, но возвращает `QuestionSet`, не включающий чанки. Для загрузки в БД точных `chunk_spans` требуется сохранить `chunks` отдельным шагом во время анализа. Само создание таблиц не подключает БД к текущему Python-коду.

### Привязка вопросов к источнику (#24)

- Для автоматически сгенерированного вопроса сохраняйте `question_sources(question_id, chunk_id, fragment_text)`.
- Для вопроса, созданного вручную, можно сохранить `(question_id, document_page_id, fragment_text, start_offset, end_offset)`.
- `start_offset/end_offset` в `question_sources` **необязательные**. Для связи с чанком смещения относятся к `document_chunks.chunk_text`, для связи со страницей — к `COALESCE(raw_text, page_text)`. Не вычисляйте их слепым поиском цитаты: OCR и нормализация могут менять текст.
- Проверка SQL запрещает `chunk_spans`, указывающие на страницу другого документа, и смещения за концом текста страницы.

### Сборка опросов (#21)

1. Сохраните опрос в `surveys`.
2. Прикрепите использованные документы через `survey_documents`.
3. Создайте секции в `survey_sections` с `position`.
4. Поместите существующие вопросы в `survey_questions` с `position` и `is_required`.
5. Необязательные условные переходы — `survey_logic_rules` для `single_choice` (проверяется принадлежность опции исходному вопросу и принадлежность обоих вопросов одному опросу).

Для перестановки секций, вопросов или вариантов внутри одной транзакции можно отложить проверку уникальности позиции:

```sql
BEGIN;
SET CONSTRAINTS uq_survey_section_position, uq_survey_question_position,
                uq_option_position DEFERRED;
-- UPDATE ... SET position = ...
COMMIT;
```

### Что ещё проверяет приложение

- У вопросов с выбором должны быть подходящие варианты, а `scale_config` должна содержать корректные параметры шкалы.
- Условные переходы не должны создавать нежелательные циклы; при отсутствии правила используется обычный порядок.
- После редактирования страниц/чанков нужно поддерживать правильность цитат и смещений. Лучше не перезаписывать извлечённый текст, если на него уже ссылаются вопросы.
- Права доступа, пользователи и ответы респондентов **не включены** — текущие задачи касаются разработки и редактирования опросника, не проведения опроса.

## Содержимое

- `schema_postgresql_v2.sql` — основная схема (таблицы, справочник типов, индексы, триггеры).
- `smoke_test.sql` — пример заполнения A → B → C с `ROLLBACK`.
- `docker-compose.yml`, `.env.example` — развёртывание PostgreSQL в Docker.

## Важное отличие от миграции

Скрипт делает `CREATE TABLE`, а не `ALTER TABLE` существующих таблиц. Если предыдущая схема уже создана в рабочей БД, **не запускайте** этот скрипт поверх неё: нужна отдельная миграция, учитывающая существующие данные.
