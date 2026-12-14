"""Юнит-тесты логики графического интерфейса без запуска окна Tk."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.analysis.models import (
    AnswerOption,
    Chunk,
    Concept,
    EvidenceRef,
    PageSpan,
    Question,
    QuestionSet,
    SourceBundle,
    SourcePage,
    Topic,
)
from src.gui.app import App
from src.gui.icons import render_icon, render_logo


def _make_question_set() -> QuestionSet:
    return QuestionSet(
        document={"file_name": "test.pdf", "pages": 1},
        questions=[
            Question(
                id="q-0001",
                type="single_choice",
                text="Что такое фотосинтез?",
                page_refs=[1],
                chunk_id="chunk-0001",
                purpose="knowledge_check",
                evidence="Фотосинтез — процесс преобразования света.",
                options=[
                    AnswerOption(id="o1", text="Процесс преобразования света",
                                 is_correct=True),
                    AnswerOption(id="o2", text="Процесс дыхания",
                                 is_correct=False),
                ],
                topic_id="t1",
                evidence_refs=[EvidenceRef(page_number=1, char_start=0,
                                           char_end=10,
                                           coordinate_space="raw_text",
                                           match_type="exact")],
            ),
            Question(
                id="q-0002",
                type="open",
                text="Опишите фотосинтез.",
                page_refs=[1],
                chunk_id="chunk-0001",
                purpose="survey",
                evidence="Фотосинтез — процесс преобразования света.",
                rubric=["критерий 1", "критерий 2", "критерий 3"],
            ),
        ],
        topics=[Topic(id="t1", title="Фотосинтез", keywords=["свет"],
                      pages=[1], chunk_ids=["chunk-0001"])],
        concepts=[Concept(term="Фотосинтез", definition="процесс",
                          pages=[1], chunk_ids=["chunk-0001"])],
        meta={"mode": "marketing", "purpose": "knowledge_check",
              "language": "ru"},
        sources=SourceBundle(
            chunks=[Chunk(id="chunk-0001", text="Фотосинтез — процесс.",
                          spans=[PageSpan(page_number=1, char_start=0,
                                          char_end=10)])],
            pages=[SourcePage(page_number=1, text="Фотосинтез — процесс.",
                              source="text_layer",
                              coordinate_space="raw_text")],
        ),
    )


class TestQuestionSetJson(unittest.TestCase):
    def test_roundtrip_through_library_json(self):
        original = _make_question_set()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test_questions.json"
            path.write_text(original.to_json(indent=2), encoding="utf-8")
            loaded = App._load_question_set(path)

        self.assertEqual(loaded.document, original.document)
        self.assertEqual(len(loaded.questions), 2)
        first = loaded.questions[0]
        self.assertEqual(first.id, "q-0001")
        self.assertEqual(first.text, original.questions[0].text)
        self.assertEqual(first.options[0].text, "Процесс преобразования света")
        self.assertTrue(first.options[0].is_correct)
        self.assertEqual(first.evidence, original.questions[0].evidence)
        self.assertEqual(len(first.evidence_refs), 1)
        self.assertEqual(loaded.questions[1].rubric,
                         ["критерий 1", "критерий 2", "критерий 3"])
        self.assertEqual(loaded.topics[0].title, "Фотосинтез")
        self.assertEqual(loaded.concepts[0].term, "Фотосинтез")
        self.assertEqual(len(loaded.sources.chunks), 1)
        self.assertEqual(len(loaded.sources.pages), 1)

    def test_load_invalid_json_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                App._load_question_set(path)


class TestQuestionsText(unittest.TestCase):
    def test_text_format_contains_questions_options_and_topics(self):
        app = App.__new__(App)
        app.question_set = _make_question_set()
        text = app._questions_to_text()
        self.assertIn("Вопросы по документу: test.pdf", text)
        self.assertIn("1. [Один вариант] Что такое фотосинтез?", text)
        self.assertIn("[v] Процесс преобразования света", text)
        self.assertIn("[ ] Процесс дыхания", text)
        self.assertIn("Опишите фотосинтез.", text)
        self.assertIn("1. критерий 1", text)
        self.assertIn("Темы:", text)
        self.assertIn("Ключевые понятия:", text)


class TestQuestionEditing(unittest.TestCase):
    def test_move_question_changes_order(self):
        app = App.__new__(App)
        app.question_set = _make_question_set()
        app._render_questions = lambda: None
        app._move_question(1, 1)
        self.assertEqual([q.id for q in app.question_set.questions],
                         ["q-0002", "q-0001"])

    def test_move_question_out_of_range_does_nothing(self):
        app = App.__new__(App)
        app.question_set = _make_question_set()
        app._render_questions = lambda: None
        app._move_question(1, -1)
        app._move_question(2, 1)
        self.assertEqual([q.id for q in app.question_set.questions],
                         ["q-0001", "q-0002"])

    def test_delete_question_removes_item(self):
        app = App.__new__(App)
        app.question_set = _make_question_set()
        app._render_questions = lambda: None
        app._delete_question(1)
        self.assertEqual([q.id for q in app.question_set.questions],
                         ["q-0002"])


class TestHelpers(unittest.TestCase):
    def test_ellipsize(self):
        self.assertEqual(App._ellipsize("short.pdf"), "short.pdf")
        long_name = "a" * 80 + ".pdf"
        result = App._ellipsize(long_name, max_len=20)
        self.assertEqual(len(result), 20)
        self.assertTrue(result.endswith("…"))

    def test_icons_render(self):
        for name in ("upload", "file", "save", "trash", "sparkles", "folder"):
            image = render_icon(name, 24, "#FFFFFF")
            self.assertEqual(image.size, (24, 24))
        self.assertEqual(render_logo(32).size, (32, 32))

    def test_unknown_icon_raises(self):
        with self.assertRaises(ValueError):
            render_icon("no_such_icon")


if __name__ == "__main__":
    unittest.main()
