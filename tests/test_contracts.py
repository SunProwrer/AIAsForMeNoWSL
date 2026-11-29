"""Контрактные тесты evidence, SourceBundle, survey и LLM-судьи."""

from __future__ import annotations

import json
import re
import unittest
from unittest.mock import patch

from src.analysis.chunking import ChunkingConfig, chunk_document
from src.analysis.evidence import locate_evidence, locate_evidence_in_text
from src.analysis.generate import DEFAULT_MIX, _make_slots, generate_for_chunk
from src.analysis.llm import LLMClient, LLMConfig, LLMError
from src.analysis.models import (
    AnswerOption,
    PageSpan,
    Question,
    QuestionSet,
    SourcePage,
)
from src.analysis.pipeline import AnalysisConfig, analyze_document
from src.analysis.prompts import build_judge_prompt
from src.analysis.validate import evaluate_rules, judge_questions
from src.ocr.models import DocumentResult, PageResult

PAGE_TEXT = (
    "Бренд воспринимается через ассоциации и опыт. "
    "NPS измеряет готовность рекомендовать продукт. "
    "Цена влияет на выбор покупателя. "
    "Качество обслуживания влияет на удовлетворённость клиента."
)
EVIDENCE = "NPS измеряет готовность рекомендовать продукт"


def make_result(raw_text: bool = False) -> DocumentResult:
    return DocumentResult(
        file_name="contract.pdf",
        pages=[
            PageResult(
                page_number=1,
                text=PAGE_TEXT,
                raw_text=PAGE_TEXT if raw_text else None,
                source="text_layer",
            )
        ],
    )


def make_question(
    question_type: str = "open",
    *,
    purpose: str = "knowledge_check",
) -> Question:
    options = []
    if question_type == "single_choice":
        options = [
            AnswerOption(id="o1", text="NPS", is_correct=True),
            AnswerOption(id="o2", text="CTR", is_correct=False),
            AnswerOption(id="o3", text="ROI", is_correct=False),
            AnswerOption(id="o4", text="CPC", is_correct=False),
        ]
    return Question(
        id="q",
        type=question_type,
        purpose=purpose,
        text=(
            "Какой показатель измеряет готовность рекомендовать продукт?"
            if question_type == "single_choice"
            else "Что влияет на вашу готовность рекомендовать продукт?"
        ),
        page_refs=[1],
        chunk_id="chunk-0001",
        evidence=EVIDENCE,
        options=options,
        scale=(
            {"min": 1, "max": 5, "labels": {"1": "низко", "5": "высоко"}}
            if question_type == "scale"
            else None
        ),
        rubric=["критерий 1", "критерий 2", "критерий 3"],
        scores={
            "grounding": 1.0,
            "neutrality": 1.0,
            "clarity": 1.0,
            "option_quality": 1.0,
        },
        valid=True,
    )


class FakeClient:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def chat_json(self, messages, **kwargs):
        self.calls.append(messages)
        return self.handler(messages, kwargs)


def survey_payload(question_type: str) -> dict:
    common = {"evidence": EVIDENCE, "options": []}
    if question_type == "single_choice":
        return {
            "questions": [
                {
                    **common,
                    "text": "Как часто вы рекомендуете этот продукт другим?",
                    "options": [
                        {"text": "Никогда"},
                        {"text": "Редко"},
                        {"text": "Иногда"},
                        {"text": "Часто"},
                    ],
                }
            ]
        }
    if question_type == "multi_choice":
        return {
            "questions": [
                {
                    **common,
                    "text": (
                        "Что влияет на вашу готовность рекомендовать продукт? "
                        "Выберите все подходящие варианты."
                    ),
                    "options": [
                        {"text": "Цена"},
                        {"text": "Качество"},
                        {"text": "Сервис"},
                        {"text": "Бренд"},
                        {"text": "Опыт использования"},
                    ],
                }
            ]
        }
    if question_type == "scale":
        return {
            "questions": [
                {
                    **common,
                    "text": "Я готов рекомендовать этот продукт другим.",
                    "scale": {
                        "min": 1,
                        "max": 5,
                        "labels": {
                            "1": "совершенно не согласен",
                            "5": "полностью согласен",
                        },
                    },
                }
            ]
        }
    return {
        "questions": [
            {
                **common,
                "text": "Что влияет на вашу готовность рекомендовать продукт?",
                "rubric": ["цена", "качество", "опыт использования"],
            }
        ]
    }


def survey_handler(messages, kwargs):
    prompt = messages[-1]["content"]
    if "тем документа" in prompt:
        return {
            "topics": [
                {
                    "id": "t1",
                    "title": "Готовность рекомендовать",
                    "chunk_ids": ["chunk-0001"],
                }
            ],
            "concepts": [],
        }
    if "Проверь каждый вопрос" in prompt:
        match = re.search(
            r"Вопросы и источники \(JSON-ДАННЫЕ\):\n(.*?)\n\nВерни JSON:",
            prompt,
            re.S,
        )
        items = json.loads(match.group(1))
        return {
            "results": [
                {
                    "id": item["id"],
                    "evidence_supported": True,
                    "source_relevance": 0.95,
                    "methodological_quality": 0.95,
                    "neutrality": 0.95,
                    "clarity": 0.95,
                    "option_verdicts": [],
                    "issues": [],
                }
                for item in items
            ]
        }
    match = re.search(r"ТИП ВОПРОСА: (\w+)", prompt)
    return survey_payload(match.group(1))


class TestEvidenceRefs(unittest.TestCase):
    def test_normalized_match_maps_to_original_offsets(self):
        text = "Формула: NPS = A − B."
        refs = locate_evidence_in_text("NPS A B", text)
        self.assertEqual(len(refs), 1)
        ref = refs[0]
        self.assertEqual(ref.match_type, "normalized")
        self.assertEqual(text[ref.char_start : ref.char_end], "NPS = A − B")

    def test_fabricated_tail_is_rejected(self):
        text = "Подтверждённый текст источника. " * 5
        self.assertEqual(
            locate_evidence_in_text(text + "Выдуманное окончание", text), []
        )

    def test_match_is_restricted_to_chunk_span(self):
        text = "Первая тема. NPS измеряет лояльность."
        chunk = chunk_document(
            DocumentResult(
                file_name="x.pdf",
                pages=[
                    PageResult(
                        page_number=1,
                        text="Первая тема.",
                        raw_text=text,
                        source="text_layer",
                    )
                ],
            ),
            ChunkingConfig(min_chars=0, overlap_chars=0),
        )[0]
        chunk.spans = [PageSpan(1, 0, len("Первая тема."))]
        chunk.text = text[: len("Первая тема.")]
        page = SourcePage(
            page_number=1,
            text=text,
            source="text_layer",
            coordinate_space="raw_text",
        )
        self.assertEqual(locate_evidence("NPS измеряет лояльность", chunk, {1: page}), [])

    def test_pipeline_serializes_raw_text_refs(self):
        client = FakeClient(survey_handler)
        result = analyze_document(
            make_result(raw_text=True),
            config=AnalysisConfig(
                purpose="survey",
                total_questions=1,
                mix={"single_choice": 1},
                max_chunks=1,
                use_judge=False,
                chunking=ChunkingConfig(min_chars=0, overlap_chars=0),
            ),
            client=client,
        )
        question = result.questions[0]
        ref = question.evidence_refs[0]
        page = result.sources.pages[0]
        self.assertEqual(result.schema_version, 2)
        self.assertEqual(ref.coordinate_space, "raw_text")
        self.assertEqual(page.text[ref.char_start : ref.char_end], EVIDENCE)

    def test_cross_page_quote_returns_ordered_parts(self):
        first = "NPS "
        second = "измеряет лояльность"
        chunk = chunk_document(
            DocumentResult(
                file_name="x.pdf",
                pages=[
                    PageResult(page_number=1, text=first, source="ocr"),
                    PageResult(page_number=2, text=second, source="ocr"),
                ],
            ),
            ChunkingConfig(min_chars=400, overlap_chars=0),
        )[0]
        evidence = chunk.text
        pages = {
            1: SourcePage(1, first, "ocr", "page_text"),
            2: SourcePage(2, second, "ocr", "page_text"),
        }
        refs = locate_evidence(evidence, chunk, pages)
        self.assertEqual(len(refs), 2)
        self.assertEqual(first[refs[0].char_start : refs[0].char_end], first.strip())
        self.assertEqual(second[refs[1].char_start : refs[1].char_end], second)

    def test_unicode_casefold_uses_same_mapping(self):
        refs = locate_evidence_in_text("ος", "ΟΣ")
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].match_type, "normalized")
        self.assertEqual((refs[0].char_start, refs[0].char_end), (0, 2))


class TestPositionalCompatibility(unittest.TestCase):
    def test_legacy_positional_constructors(self):
        question = Question("q", "open", "Достаточно длинный вопрос?", [1], "c", EVIDENCE)
        result = QuestionSet({}, [question])
        config = AnalysisConfig("marketing", 4)
        self.assertEqual(question.evidence, EVIDENCE)
        self.assertEqual(question.purpose, "knowledge_check")
        self.assertEqual(result.questions, [question])
        self.assertEqual(result.schema_version, 2)
        self.assertEqual(config.total_questions, 4)
        self.assertEqual(config.purpose, "knowledge_check")


class TestSurveyPipeline(unittest.TestCase):
    def test_all_survey_types_have_no_correct_answers(self):
        client = FakeClient(survey_handler)
        result = analyze_document(
            make_result(),
            config=AnalysisConfig(
                mode="marketing",
                purpose="survey",
                total_questions=4,
                mix={
                    "single_choice": 1,
                    "multi_choice": 1,
                    "scale": 1,
                    "open": 1,
                },
                max_chunks=1,
                use_judge=True,
                chunking=ChunkingConfig(min_chars=0, overlap_chars=0),
            ),
            client=client,
        )
        self.assertEqual(len(result.questions), 4)
        self.assertEqual(result.meta["purpose"], "survey")
        for question in result.questions:
            self.assertEqual(question.purpose, "survey")
            self.assertEqual(question.review_status, "reviewed")
            self.assertTrue(question.evidence_refs)
            self.assertTrue(question.valid, question.issues)
            for option in question.options:
                self.assertIsNone(option.is_correct)
                self.assertIsNone(option.verdict)
        payload = json.loads(result.to_json())
        self.assertEqual(payload["schema_version"], 2)
        self.assertEqual(payload["sources"]["chunks"][0]["id"], "chunk-0001")

    def test_survey_rejects_correctness_and_knowledge_wording(self):
        question = make_question("single_choice", purpose="survey")
        question.text = "Что указано в документе о метрике NPS?"
        evaluate_rules(question, PAGE_TEXT, purpose="survey")
        self.assertFalse(question.valid)
        self.assertIn("survey: is_correct должен быть null", question.issues)
        self.assertIn(
            "survey: формулировка проверяет знание документа",
            question.issues,
        )

    def test_strict_scale_and_rubric_schema(self):
        scale = make_question("scale")
        scale.scale["labels"] = {"1": "только нижний полюс"}
        evaluate_rules(scale, PAGE_TEXT)
        self.assertFalse(scale.valid)
        open_question = make_question("open")
        open_question.rubric = ["один критерий"]
        evaluate_rules(open_question, PAGE_TEXT)
        self.assertFalse(open_question.valid)


class TestJudgeContract(unittest.TestCase):
    def test_results_are_matched_by_id_not_position(self):
        first = make_question("open")
        second = make_question("open")

        def reversed_handler(messages, kwargs):
            return {
                "results": [
                    {
                        "id": "q2",
                        "evidence_supported": True,
                        "answerable": False,
                        "neutrality": 1.0,
                        "clarity": 1.0,
                        "option_verdicts": [],
                        "issues": [],
                    },
                    {
                        "id": "q1",
                        "evidence_supported": True,
                        "answerable": True,
                        "neutrality": 1.0,
                        "clarity": 1.0,
                        "option_verdicts": [],
                        "issues": [],
                    },
                ]
            }

        judge_questions(
            [first, second],
            {"chunk-0001": PAGE_TEXT},
            FakeClient(reversed_handler),
        )
        self.assertTrue(first.valid)
        self.assertFalse(second.valid)
        self.assertEqual(first.review_status, "reviewed")
        self.assertEqual(second.review_status, "reviewed")

    def test_low_scores_and_failed_review_are_not_selected(self):
        low = make_question("open")
        failed = make_question("open")

        def low_handler(messages, kwargs):
            return {
                "results": [
                    {
                        "id": "q1",
                        "evidence_supported": True,
                        "answerable": True,
                        "neutrality": 0.0,
                        "clarity": 0.0,
                        "option_verdicts": [],
                        "issues": [],
                    }
                ]
            }

        judge_questions([low], {"chunk-0001": PAGE_TEXT}, FakeClient(low_handler))
        self.assertFalse(low.valid)
        self.assertEqual(low.review_status, "reviewed")

        def failing_handler(messages, kwargs):
            raise RuntimeError("judge unavailable")

        judge_questions(
            [failed], {"chunk-0001": PAGE_TEXT}, FakeClient(failing_handler)
        )
        self.assertFalse(failed.valid)
        self.assertEqual(failed.review_status, "failed")

    def test_incomplete_option_verdicts_fail_review(self):
        question = make_question("single_choice")

        def incomplete_handler(messages, kwargs):
            return {
                "results": [
                    {
                        "id": "q1",
                        "evidence_supported": True,
                        "answerable": True,
                        "neutrality": 1.0,
                        "clarity": 1.0,
                        "option_verdicts": ["supported"],
                        "issues": [],
                    }
                ]
            }

        judge_questions(
            [question], {"chunk-0001": PAGE_TEXT}, FakeClient(incomplete_handler)
        )
        self.assertFalse(question.valid)
        self.assertEqual(question.review_status, "failed")

    def test_purpose_is_inferred_and_evidence_is_required(self):
        question = make_question("open", purpose="survey")
        judge_questions(
            [question], {"chunk-0001": PAGE_TEXT}, FakeClient(survey_handler)
        )
        self.assertEqual(question.review_status, "reviewed")
        self.assertTrue(question.valid)

        def unsupported_handler(messages, kwargs):
            return {
                "results": [
                    {
                        "id": "q1",
                        "evidence_supported": False,
                        "source_relevance": 1.0,
                        "methodological_quality": 1.0,
                        "neutrality": 1.0,
                        "clarity": 1.0,
                        "option_verdicts": [],
                        "issues": [],
                    }
                ]
            }

        second = make_question("open", purpose="survey")
        judge_questions(
            [second], {"chunk-0001": PAGE_TEXT}, FakeClient(unsupported_handler)
        )
        self.assertFalse(second.valid)

    def test_judge_receives_full_question_and_source(self):
        question = make_question("scale")
        long_text = PAGE_TEXT + " Дополнительный текст." * 100
        messages = build_judge_prompt(
            [question], {"chunk-0001": long_text}, purpose="knowledge_check"
        )
        prompt = messages[1]["content"]
        match = re.search(
            r"Вопросы и источники \(JSON-ДАННЫЕ\):\n(.*?)\n\nВерни JSON:",
            prompt,
            re.S,
        )
        item = json.loads(match.group(1))[0]
        self.assertIn("scale", item)
        self.assertIn("rubric", item)
        self.assertEqual(item["chunk_text"], long_text)


class TestMalformedGeneration(unittest.TestCase):
    def test_invalid_survey_correctness_is_not_sanitized(self):
        payload = survey_payload("single_choice")
        payload["questions"][0]["options"][0]["is_correct"] = 0
        chunk = chunk_document(
            make_result(), ChunkingConfig(min_chars=0, overlap_chars=0)
        )[0]
        questions = generate_for_chunk(
            chunk,
            mode="marketing",
            purpose="survey",
            question_type="single_choice",
            count=1,
            language="ru",
            client=FakeClient(lambda messages, kwargs: payload),
        )
        self.assertTrue(questions[0].parse_errors)
        evaluate_rules(questions[0], chunk.text, purpose="survey")
        self.assertFalse(questions[0].valid)

    def test_non_string_rubric_and_labels_are_rejected(self):
        open_question = make_question("open")
        open_question.rubric = [None, None, None]
        evaluate_rules(open_question, PAGE_TEXT)
        self.assertFalse(open_question.valid)
        scale = make_question("scale")
        scale.scale["labels"] = {"1": None, "5": []}
        evaluate_rules(scale, PAGE_TEXT)
        self.assertFalse(scale.valid)

    def test_empty_document_has_consistent_meta(self):
        result = analyze_document(
            DocumentResult(file_name="empty.pdf", pages=[]),
            config=AnalysisConfig(total_questions=2),
            client=FakeClient(survey_handler),
        )
        for key in (
            "language",
            "model",
            "valid",
            "use_judge",
            "judge_failed",
            "dropped",
            "degraded",
        ):
            self.assertIn(key, result.meta)
        self.assertTrue(result.meta["degraded"])
        self.assertEqual(result.sources.chunks, [])


class TestLLMAndAllocation(unittest.TestCase):
    def test_finish_reason_length_is_an_error(self):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(
                    {
                        "choices": [
                            {
                                "message": {"content": '{"questions": []}'},
                                "finish_reason": "length",
                            }
                        ]
                    }
                ).encode()

        client = LLMClient(
            LLMConfig(
                base_url="http://offline.invalid",
                api_key="",
                model="fake",
                max_retries=0,
            )
        )
        with patch("urllib.request.urlopen", return_value=FakeResponse()):
            with self.assertRaises(LLMError):
                client.chat_json([{"role": "user", "content": "offline"}])

    def test_allocation_never_adds_unrequested_single_choice(self):
        slots = _make_slots(1, {"open": 1, "scale": 1}, seed=0)
        self.assertEqual(slots, ["open"])
        slots = _make_slots(11, DEFAULT_MIX, seed=0)
        self.assertEqual(len(slots), 11)
        self.assertEqual(set(slots), set(DEFAULT_MIX))


if __name__ == "__main__":
    unittest.main()
