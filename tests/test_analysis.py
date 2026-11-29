"""Тесты этапа 2: генерация, проверка и отбор вопросов (без сети)."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.analysis.generate import GenerationConfig, generate_for_chunk, generate_questions
from src.analysis.llm import LLMConfig, parse_json_content
from src.analysis.models import AnswerOption, Question
from src.ocr.models import DocumentResult, PageResult
from src.analysis.pipeline import AnalysisConfig, analyze_document
from src.analysis.rank import deduplicate, select_questions
from src.analysis.validate import (
    clarity_score,
    evaluate_rules,
    evidence_matches,
    neutrality_score,
)
from src.analysis.chunking import ChunkingConfig


PAGE_TEXT = (
    "Бренд воспринимается через ассоциации и опыт. "
    "NPS измеряет готовность рекомендовать продукт. "
    "Готовность к покупке показывает намерение клиента. "
    "Ценовая чувствительность изучается отдельно."
)
EVIDENCE = "NPS измеряет готовность рекомендовать продукт"


def make_result() -> DocumentResult:
    return DocumentResult(
        file_name="sample.pdf",
        pages=[PageResult(page_number=1, text=PAGE_TEXT, source="text_layer")],
    )


class FakeLLM:
    """Клиент, который отвечает заранее заданной функцией."""

    def __init__(self, handler):
        self.handler = handler
        self.calls: list[list[dict[str, str]]] = []

    def chat_json(self, messages, **kwargs):
        self.calls.append(messages)
        return self.handler(messages, kwargs)


def _question_payload(question_type: str, evidence: str = EVIDENCE) -> dict:
    if question_type == "single_choice":
        return {
            "questions": [
                {
                    "text": "Какой показатель измеряет готовность рекомендовать продукт?",
                    "evidence": evidence,
                    "options": [
                        {"text": "NPS", "is_correct": True},
                        {"text": "CTR", "is_correct": False},
                        {"text": "ROI", "is_correct": False},
                        {"text": "CPC", "is_correct": False},
                    ],
                }
            ]
        }
    if question_type == "multi_choice":
        return {
            "questions": [
                {
                    "text": "Выберите все подходящие варианты: какие метрики упоминаются в тексте?",
                    "evidence": evidence,
                    "options": [
                        {"text": "NPS", "is_correct": True},
                        {"text": "Готовность к покупке", "is_correct": True},
                        {"text": "CTR", "is_correct": False},
                        {"text": "ROI", "is_correct": False},
                        {"text": "CPC", "is_correct": False},
                    ],
                }
            ]
        }
    if question_type == "scale":
        return {
            "questions": [
                {
                    "text": "Насколько вы согласны, что NPS измеряет готовность рекомендовать?",
                    "evidence": evidence,
                    "options": [],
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
                "text": "Как вы понимаете метрику NPS?",
                "evidence": evidence,
                "options": [],
                "rubric": ["точность", "полнота", "пример"],
            }
        ]
    }


def generation_handler(messages, kwargs):
    prompt = messages[-1]["content"]
    match = re.search(r"ТИП ВОПРОСА: (\w+)", prompt)
    question_type = match.group(1) if match else "single_choice"
    return _question_payload(question_type)


def judge_handler(messages, kwargs):
    prompt = messages[-1]["content"]
    match = re.search(
        r"Вопросы и источники \(JSON-ДАННЫЕ\):\n(.*?)\n\nВерни JSON:",
        prompt,
        re.S,
    )
    items = json.loads(match.group(1))
    supported = {"NPS", "Готовность к покупке"}
    results = []
    for item in items:
        if item["purpose"] == "survey":
            results.append(
                {
                    "id": item["id"],
                    "evidence_supported": True,
                    "source_relevance": 0.95,
                    "methodological_quality": 0.95,
                    "neutrality": 0.95,
                    "clarity": 0.9,
                    "option_verdicts": [],
                    "issues": [],
                }
            )
            continue
        if item["type"] in ("single_choice", "multi_choice"):
            verdicts = [
                "supported" if option["text"] in supported else "contradicted"
                for option in item["options"]
            ]
        else:
            verdicts = []
        results.append(
            {
                "id": item["id"],
                "evidence_supported": True,
                "answerable": True,
                "neutrality": 0.95,
                "clarity": 0.9,
                "option_verdicts": verdicts,
                "issues": [],
            }
        )
    return {"results": results}


def topics_handler(messages, kwargs):
    return {
        "topics": [
            {
                "id": "t1",
                "title": "Метрики бренда",
                "description": "NPS и готовность к покупке",
                "keywords": ["NPS", "бренд"],
                "chunk_ids": ["chunk-0001"],
            }
        ],
        "concepts": [
            {
                "term": "NPS",
                "definition": "готовность рекомендовать",
                "chunk_ids": ["chunk-0001"],
            }
        ],
    }


def analysis_handler(messages, kwargs):
    prompt = messages[-1]["content"]
    if "тем документа" in prompt:
        return topics_handler(messages, kwargs)
    if "Проверь каждый вопрос" in prompt:
        return judge_handler(messages, kwargs)
    return generation_handler(messages, kwargs)


class TestJsonParsing(unittest.TestCase):
    def test_plain_json(self):
        self.assertEqual(parse_json_content('{"a": 1}'), {"a": 1})

    def test_code_fence(self):
        content = '```json\n{"a": 1}\n```'
        self.assertEqual(parse_json_content(content), {"a": 1})

    def test_extra_text(self):
        content = 'Вот результат: {"a": 1}. Готово.'
        self.assertEqual(parse_json_content(content), {"a": 1})


class TestLLMConfig(unittest.TestCase):
    def test_from_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(
                "os.environ",
                {
                    "LLM_BASE_URL": "https://example.test/v1",
                    "LLM_API_KEY": "test-key",
                    "LLM_MODEL": "test-model",
                    "LLM_MAX_RETRIES": "0",
                },
                clear=False,
            ):
                config = LLMConfig.from_env(Path(tmp) / "missing.env")
        self.assertEqual(config.base_url, "https://example.test/v1")
        self.assertEqual(config.model, "test-model")
        self.assertEqual(config.api_key, "test-key")


class TestGenerate(unittest.TestCase):
    def test_generate_for_chunk_single(self):
        from src.analysis.chunking import chunk_document

        chunks = chunk_document(
            make_result(), ChunkingConfig(min_chars=0, overlap_chars=0)
        )
        client = FakeLLM(generation_handler)
        questions = generate_for_chunk(
            chunks[0],
            mode="marketing",
            question_type="single_choice",
            count=1,
            language="ru",
            client=client,
        )
        self.assertEqual(len(questions), 1)
        question = questions[0]
        self.assertEqual(question.type, "single_choice")
        self.assertEqual(question.page_refs, [1])
        self.assertEqual(question.chunk_id, chunks[0].id)
        self.assertEqual(len(question.options), 4)
        self.assertEqual(sum(option.is_correct for option in question.options), 1)

    def test_generate_questions_mix(self):
        from src.analysis.chunking import chunk_document

        chunks = chunk_document(
            make_result(), ChunkingConfig(min_chars=0, overlap_chars=0)
        )
        client = FakeLLM(generation_handler)
        config = GenerationConfig(
            total_questions=4,
            mix={
                "single_choice": 1,
                "multi_choice": 1,
                "scale": 1,
                "open": 1,
            },
            max_chunks=1,
            seed=1,
        )
        questions = generate_questions(
            chunks, client, mode="marketing", config=config
        )
        self.assertEqual(len(questions), 4)
        self.assertEqual(
            {question.type for question in questions},
            {"single_choice", "multi_choice", "scale", "open"},
        )
        self.assertEqual(len(client.calls), 4)


class TestValidate(unittest.TestCase):
    def _question(self, question_type="single_choice", **kwargs) -> Question:
        defaults = dict(
            id="q",
            type=question_type,
            text="Какой показатель измеряет готовность рекомендовать?",
            page_refs=[1],
            chunk_id="chunk-0001",
            evidence=EVIDENCE,
            options=[],
        )
        defaults.update(kwargs)
        return Question(**defaults)

    def test_evidence_matches(self):
        self.assertTrue(evidence_matches(EVIDENCE, PAGE_TEXT))
        self.assertFalse(evidence_matches("Такого текста нет", PAGE_TEXT))
        self.assertFalse(evidence_matches("", PAGE_TEXT))

    def test_evidence_matches_ignores_punctuation_and_spacing(self):
        page = "Формула: NPS = A − B."
        self.assertNotIn("NPS A B", page)
        self.assertTrue(evidence_matches("NPS A B", page))

    def test_valid_single_question(self):
        question = self._question(
            options=[
                AnswerOption(id="o1", text="NPS", is_correct=True),
                AnswerOption(id="o2", text="CTR", is_correct=False),
                AnswerOption(id="o3", text="ROI", is_correct=False),
                AnswerOption(id="o4", text="CPC", is_correct=False),
            ]
        )
        evaluate_rules(question, PAGE_TEXT)
        self.assertTrue(question.valid, question.issues)
        self.assertEqual(question.scores["grounding"], 1.0)

    def test_wrong_correct_count(self):
        question = self._question(
            options=[
                AnswerOption(id="o1", text="NPS", is_correct=True),
                AnswerOption(id="o2", text="CTR", is_correct=True),
                AnswerOption(id="o3", text="ROI", is_correct=False),
                AnswerOption(id="o4", text="CPC", is_correct=False),
            ]
        )
        evaluate_rules(question, PAGE_TEXT)
        self.assertFalse(question.valid)
        self.assertIn(
            "single_choice: должен быть ровно 1 правильный вариант",
            question.issues,
        )

    def test_duplicate_options(self):
        question = self._question(
            options=[
                AnswerOption(id="o1", text="NPS", is_correct=True),
                AnswerOption(id="o2", text="NPS", is_correct=False),
                AnswerOption(id="o3", text="ROI", is_correct=False),
                AnswerOption(id="o4", text="CPC", is_correct=False),
            ]
        )
        evaluate_rules(question, PAGE_TEXT)
        self.assertFalse(question.valid)
        self.assertIn("дубли вариантов ответа", question.issues)

    def test_missing_evidence(self):
        question = self._question(
            evidence="Этой цитаты нет в тексте",
            options=[
                AnswerOption(id="o1", text="NPS", is_correct=True),
                AnswerOption(id="o2", text="CTR", is_correct=False),
                AnswerOption(id="o3", text="ROI", is_correct=False),
                AnswerOption(id="o4", text="CPC", is_correct=False),
            ],
        )
        evaluate_rules(question, PAGE_TEXT)
        self.assertFalse(question.valid)
        self.assertIn(
            "цитата-обоснование не найдена в тексте", question.issues
        )

    def test_neutrality(self):
        score, issues = neutrality_score(
            "Разве вы не согласны, что NPS всегда лучше?"
        )
        self.assertLess(score, 0.6)
        self.assertTrue(issues)

    def test_clarity(self):
        question = self._question(text="Да?")
        score, issues = clarity_score(question)
        self.assertLess(score, 0.6)
        self.assertTrue(issues)


class TestRank(unittest.TestCase):
    def test_deduplicate(self):
        first = Question(
            id="q1",
            type="open",
            text="Как вы понимаете метрику NPS?",
            page_refs=[1],
            chunk_id="c1",
            scores={"grounding": 1, "neutrality": 1, "clarity": 1, "option_quality": 1},
        )
        second = Question(
            id="q2",
            type="open",
            text="Как вы понимаете метрику NPS",
            page_refs=[1],
            chunk_id="c1",
            scores={"grounding": 1, "neutrality": 1, "clarity": 1, "option_quality": 1},
        )
        self.assertEqual(len(deduplicate([first, second])), 1)

    def test_select_mix(self):
        texts = [
            "Какой показатель измеряет готовность рекомендовать?",
            "Что влияет на восприятие бренда у клиентов?",
            "Выберите все метрики, упомянутые в документе?",
            "Насколько вы согласны с утверждением о цене?",
            "Как вы понимаете ценовую чувствительность?",
        ]
        questions = []
        for index, (question_type, text) in enumerate(
            zip(
                ["single_choice", "single_choice", "multi_choice", "scale", "open"],
                texts,
            )
        ):
            question = Question(
                id=f"q{index}",
                type=question_type,
                text=text,
                page_refs=[1],
                chunk_id="c1",
                scores={
                    "grounding": 1,
                    "neutrality": 1,
                    "clarity": 1,
                    "option_quality": 1,
                },
                valid=True,
            )
            questions.append(question)

        selected = select_questions(
            questions,
            total=3,
            mix={"single_choice": 1, "multi_choice": 1, "scale": 1},
        )
        self.assertEqual(len(selected), 3)
        self.assertEqual(
            {question.type for question in selected},
            {"single_choice", "multi_choice", "scale"},
        )


class TestPipeline(unittest.TestCase):
    def test_end_to_end_with_fake_llm(self):
        client = FakeLLM(analysis_handler)
        config = AnalysisConfig(
            mode="marketing",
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
        )
        result = analyze_document(make_result(), config=config, client=client)

        self.assertEqual(result.document["file_name"], "sample.pdf")
        self.assertEqual(len(result.questions), 4)
        self.assertEqual(
            {question.type for question in result.questions},
            {"single_choice", "multi_choice", "scale", "open"},
        )
        for question in result.questions:
            self.assertEqual(question.page_refs, [1])
            self.assertTrue(question.id.startswith("q-"))
            self.assertTrue(question.valid, question.issues)
        self.assertEqual(len(result.topics), 1)
        self.assertEqual(result.topics[0].pages, [1])
        self.assertEqual(result.concepts[0].term, "NPS")
        self.assertEqual(result.meta["generated"], 4)
        self.assertEqual(result.meta["selected"], 4)
        self.assertEqual(result.schema_version, 2)
        self.assertEqual(len(result.sources.chunks), 1)
        self.assertEqual(len(result.sources.pages), 1)
        for question in result.questions:
            self.assertTrue(question.evidence_refs)
            self.assertEqual(question.review_status, "reviewed")

        parsed = json.loads(result.to_json())
        self.assertEqual(parsed["schema_version"], 2)
        self.assertEqual(len(parsed["sources"]["chunks"]), 1)
        source_chunk = parsed["sources"]["chunks"][0]
        for key in ("char_count", "page_start", "page_end", "pages"):
            self.assertIn(key, source_chunk)
        self.assertEqual(len(parsed["questions"]), 4)
        self.assertEqual(parsed["questions"][0]["page_refs"], [1])

    def test_pipeline_survives_llm_errors(self):
        def failing_handler(messages, kwargs):
            raise RuntimeError("LLM unavailable")

        client = FakeLLM(failing_handler)
        config = AnalysisConfig(
            total_questions=4,
            max_chunks=1,
            use_judge=False,
            chunking=ChunkingConfig(min_chars=0, overlap_chars=0),
        )
        result = analyze_document(make_result(), config=config, client=client)
        self.assertEqual(result.questions, [])
        # fallback-темы должны остаться
        self.assertEqual(len(result.topics), 1)
        self.assertEqual(result.meta["generated"], 0)

    def test_no_judge_calls(self):
        def handler(messages, kwargs):
            prompt = messages[-1]["content"]
            if "тем документа" in prompt:
                return topics_handler(messages, kwargs)
            if "Проверь каждый вопрос" in prompt:
                raise AssertionError("Судья не должен вызываться")
            return generation_handler(messages, kwargs)

        client = FakeLLM(handler)
        config = AnalysisConfig(
            total_questions=1,
            mix={"single_choice": 1},
            max_chunks=1,
            use_judge=False,
            chunking=ChunkingConfig(min_chars=0, overlap_chars=0),
        )
        result = analyze_document(make_result(), config=config, client=client)
        self.assertEqual(len(result.questions), 1)
        judge_calls = [
            messages
            for messages in client.calls
            if "Проверь каждый вопрос" in messages[-1]["content"]
        ]
        self.assertEqual(judge_calls, [])
        self.assertEqual(result.questions[0].review_status, "not_requested")


if __name__ == "__main__":
    unittest.main()
