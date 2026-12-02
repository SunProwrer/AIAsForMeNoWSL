-- Тестовая запись полного цикла: A → B → C.
-- Все изменения откатываются (ROLLBACK): существующие данные не затрагиваются.
-- psql -v ON_ERROR_STOP=1 -d survey_builder -f smoke_test.sql
BEGIN;

DO $test$
DECLARE
    v_document_id BIGINT;
    v_page_id BIGINT;
    v_run_id BIGINT;
    v_chunk_id BIGINT;
    v_topic_id BIGINT;
    v_concept_id BIGINT;
    v_question_id BIGINT;
    v_manual_question_id BIGINT;
    v_option_id BIGINT;
    v_survey_id BIGINT;
    v_section_id BIGINT;
    v_survey_question_id BIGINT;
    v_target_survey_question_id BIGINT;
BEGIN
    INSERT INTO documents (file_name, storage_path, processing_status)
    VALUES ('test_research.pdf', '/tmp/survey_db_v2_test_research.pdf', 'completed')
    RETURNING id INTO v_document_id;

    INSERT INTO document_pages
        (document_id, page_number, page_text, raw_text, source, char_count)
    VALUES
        (v_document_id, 1,
         'Клиенты выбирают доставку по скорости и стоимости.',
         'Клиенты выбирают доставку по скорости и стоимости.',
         'text_layer', 50)
    RETURNING id INTO v_page_id;

    INSERT INTO generation_runs
        (document_id, mode, language, model_name, prompt_version, status, result_meta)
    VALUES
        (v_document_id, 'marketing', 'ru', 'mock-test', 'test-1',
         'completed', '{"selected": 1, "chunks": 1}'::jsonb)
    RETURNING id INTO v_run_id;

    INSERT INTO document_chunks (generation_run_id, external_chunk_id, chunk_text)
    VALUES (v_run_id, 'chunk-0001', 'Клиенты выбирают доставку по скорости и стоимости.')
    RETURNING id INTO v_chunk_id;

    INSERT INTO chunk_spans (chunk_id, document_page_id, span_order, char_start, char_end)
    VALUES (v_chunk_id, v_page_id, 1, 0, 20);

    INSERT INTO generation_topics
        (generation_run_id, external_topic_id, title, keywords, page_refs)
    VALUES (v_run_id, 't1', 'Доставка', ARRAY['скорость', 'стоимость'], ARRAY[1])
    RETURNING id INTO v_topic_id;

    INSERT INTO topic_chunks (generation_run_id, topic_id, chunk_id)
    VALUES (v_run_id, v_topic_id, v_chunk_id);

    INSERT INTO generation_concepts
        (generation_run_id, term, definition, page_refs)
    VALUES (v_run_id, 'Доставка', 'Получение заказа клиентом', ARRAY[1])
    RETURNING id INTO v_concept_id;

    INSERT INTO concept_chunks (generation_run_id, concept_id, chunk_id)
    VALUES (v_run_id, v_concept_id, v_chunk_id);

    INSERT INTO questions
        (generation_run_id, external_question_id, question_type_code,
         question_text, origin, topic_id, scores, issues, is_valid)
    VALUES
        (v_run_id, 'q-0001', 'single_choice',
         'Что влияет на выбор способа доставки?', 'generated',
         v_topic_id, '{"grounding":1.0,"total":0.9}'::jsonb, '[]'::jsonb, TRUE)
    RETURNING id INTO v_question_id;

    INSERT INTO question_options
        (question_id, external_option_id, option_text, position, is_correct, verdict)
    VALUES (v_question_id, 'o1', 'Скорость', 1, TRUE, 'supported')
    RETURNING id INTO v_option_id;

    INSERT INTO question_sources (question_id, chunk_id, fragment_text)
    VALUES (v_question_id, v_chunk_id, 'Клиенты выбирают доставку по скорости');

    INSERT INTO questions (question_type_code, question_text, origin)
    VALUES ('open', 'Что бы вы улучшили в доставке?', 'manual')
    RETURNING id INTO v_manual_question_id;

    INSERT INTO question_sources
        (question_id, document_page_id, fragment_text, start_offset, end_offset)
    VALUES (v_manual_question_id, v_page_id, 'Клиенты', 0, 7);

    INSERT INTO surveys (title, description)
    VALUES ('Тестовый опрос', 'Проверка цепочки A-B-C')
    RETURNING id INTO v_survey_id;

    INSERT INTO survey_documents (survey_id, document_id)
    VALUES (v_survey_id, v_document_id);

    INSERT INTO survey_sections (survey_id, title, position)
    VALUES (v_survey_id, 'Основные вопросы', 1)
    RETURNING id INTO v_section_id;

    INSERT INTO survey_questions (section_id, question_id, position)
    VALUES (v_section_id, v_question_id, 1)
    RETURNING id INTO v_survey_question_id;

    INSERT INTO survey_questions (section_id, question_id, position)
    VALUES (v_section_id, v_manual_question_id, 2)
    RETURNING id INTO v_target_survey_question_id;

    INSERT INTO survey_logic_rules
        (from_survey_question_id, option_id, to_survey_question_id)
    VALUES (v_survey_question_id, v_option_id, v_target_survey_question_id);

    IF NOT EXISTS (
        SELECT 1 FROM survey_logic_rules WHERE from_survey_question_id = v_survey_question_id
    ) THEN
        RAISE EXCEPTION 'Проверка не пройдена: правило перехода не сохранилось';
    END IF;

    RAISE NOTICE 'OK: документ %, запуск %, вопрос %, опрос %, связь с чанком и переход созданы',
        v_document_id, v_run_id, v_question_id, v_survey_id;
END;
$test$;

ROLLBACK;
