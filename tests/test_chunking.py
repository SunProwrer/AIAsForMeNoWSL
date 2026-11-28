"""Тесты разбиения документа на чанки."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pymupdf as fitz

from src.analysis.chunking import (
    ChunkingConfig,
    chunk_document,
    chunk_pdf,
    split_sentences,
)
from src.ocr.models import DocumentResult, PageResult


def make_page(
    number: int,
    text: str,
    *,
    confidence: float | None = None,
    raw_text: str | None = None,
) -> PageResult:
    return PageResult(
        page_number=number,
        text=text,
        source="ocr" if confidence is not None else "text_layer",
        confidence=confidence,
        raw_text=raw_text,
    )


def make_result(*pages: PageResult) -> DocumentResult:
    return DocumentResult(file_name="test.pdf", pages=list(pages))


class TestSplitSentences(unittest.TestCase):
    def test_basic(self):
        text = "Первое предложение. Второе предложение! Третье?"
        spans = split_sentences(text)
        self.assertEqual(len(spans), 3)
        self.assertEqual(
            [text[start:end] for start, end in spans],
            ["Первое предложение.", "Второе предложение!", "Третье?"],
        )

    def test_abbreviation_not_split(self):
        text = "Это т.е. пример. Следующее предложение."
        spans = split_sentences(text)
        self.assertEqual(len(spans), 2)
        self.assertEqual(text[spans[0][0]:spans[0][1]], "Это т.е. пример.")
        self.assertEqual(
            text[spans[1][0]:spans[1][1]], "Следующее предложение."
        )

    def test_decimal_not_split(self):
        text = "Версия 3.14 вышла. Далее текст."
        spans = split_sentences(text)
        self.assertEqual(len(spans), 2)
        self.assertEqual(text[spans[0][0]:spans[0][1]], "Версия 3.14 вышла.")

    def test_paragraph_break(self):
        text = "Первый абзац.\n\nВторой абзац."
        spans = split_sentences(text)
        self.assertEqual(len(spans), 2)
        self.assertEqual(text[spans[0][0]:spans[0][1]], "Первый абзац.")
        self.assertEqual(text[spans[1][0]:spans[1][1]], "Второй абзац.")

    def test_empty(self):
        self.assertEqual(split_sentences(""), [])
        self.assertEqual(split_sentences("   \n  "), [])


class TestChunkingConfig(unittest.TestCase):
    def test_invalid_values(self):
        with self.assertRaises(ValueError):
            ChunkingConfig(max_chars=0)
        with self.assertRaises(ValueError):
            ChunkingConfig(max_chars=100, min_chars=200)
        with self.assertRaises(ValueError):
            ChunkingConfig(max_chars=100, overlap_chars=100)


class TestChunkDocument(unittest.TestCase):
    def test_ids_and_order(self):
        text = " ".join(f"Предложение номер {i}." for i in range(1, 21))
        result = make_result(make_page(1, text))
        config = ChunkingConfig(max_chars=100, min_chars=0, overlap_chars=0)
        chunks = chunk_document(result, config)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(
            [chunk.id for chunk in chunks],
            [f"chunk-{i:04d}" for i in range(1, len(chunks) + 1)],
        )
        for chunk in chunks:
            self.assertTrue(chunk.text.strip())

    def test_chunks_keep_page_refs(self):
        page1 = "Первая страница. " * 20
        page2 = "Вторая страница. " * 20
        result = make_result(make_page(1, page1), make_page(2, page2))
        config = ChunkingConfig(
            max_chars=500, min_chars=0, overlap_chars=0, merge_short_pages=False
        )
        chunks = chunk_document(result, config)
        self.assertTrue(chunks)
        for chunk in chunks:
            self.assertEqual(len(chunk.pages), 1)
            self.assertEqual(chunk.page_start, chunk.page_end)
        self.assertEqual({chunk.pages[0] for chunk in chunks}, {1, 2})

    def test_short_page_merges_with_previous(self):
        page1 = "Длинная первая страница. " * 10
        page2 = "Короткая страница."
        result = make_result(make_page(1, page1), make_page(2, page2))
        config = ChunkingConfig(max_chars=2000, min_chars=300, overlap_chars=0)
        chunks = chunk_document(result, config)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].pages, [1, 2])
        self.assertEqual(chunks[0].page_start, 1)
        self.assertEqual(chunks[0].page_end, 2)
        self.assertEqual(len(chunks[0].spans), 2)
        self.assertIn("Длинная", chunks[0].text)
        self.assertIn("Короткая", chunks[0].text)

    def test_offsets_reconstruct_chunk_text(self):
        raw1 = "Первый абзац.\nВторой абзац.\n\nТретий абзац."
        raw2 = "Короткая страница."
        result = make_result(
            make_page(1, "Первый абзац. Второй абзац. Третий абзац.", raw_text=raw1),
            make_page(2, raw2, raw_text=raw2),
        )
        config = ChunkingConfig(max_chars=2000, min_chars=300, overlap_chars=0)
        chunks = chunk_document(result, config)
        page_text = {1: raw1, 2: raw2}
        for chunk in chunks:
            reconstructed = "\n\n".join(
                page_text[span.page_number][span.char_start:span.char_end]
                for span in chunk.spans
            )
            self.assertEqual(reconstructed, chunk.text)

    def test_overlap(self):
        sentences = [f"Sentence {name} is here." for name in (
            "one", "two", "three", "four", "five", "six",
        )]
        text = " ".join(sentences)
        result = make_result(make_page(1, text))
        config = ChunkingConfig(max_chars=60, min_chars=0, overlap_chars=30)
        chunks = chunk_document(result, config)
        self.assertGreater(len(chunks), 1)
        self.assertIn("Sentence two is here.", chunks[0].text)
        self.assertIn("Sentence two is here.", chunks[1].text)

    def test_max_chars_respected(self):
        text = " ".join(f"Sentence number {i} is here." for i in range(1, 21))
        result = make_result(make_page(1, text))
        config = ChunkingConfig(max_chars=100, min_chars=0, overlap_chars=0)
        chunks = chunk_document(result, config)
        for chunk in chunks:
            self.assertLessEqual(chunk.char_count, 100)

    def test_empty_pages_skipped(self):
        result = make_result(
            make_page(1, ""),
            make_page(2, "   \n  "),
            make_page(3, "Текст на третьей странице."),
        )
        config = ChunkingConfig(min_chars=0)
        chunks = chunk_document(result, config)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].pages, [3])

    def test_min_confidence_filters_pages(self):
        result = make_result(
            make_page(1, "Плохая OCR-страница.", confidence=10.0),
            make_page(2, "Хорошая OCR-страница.", confidence=80.0),
        )
        config = ChunkingConfig(
            min_chars=0, merge_short_pages=False, min_confidence=50.0
        )
        chunks = chunk_document(result, config)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].pages, [2])

    def test_merged_chunk_confidence_is_min(self):
        result = make_result(
            make_page(1, "Первая страница. " * 10, confidence=90.0),
            make_page(2, "Короткая.", confidence=70.0),
        )
        config = ChunkingConfig(max_chars=2000, min_chars=300, overlap_chars=0)
        chunks = chunk_document(result, config)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].ocr_confidence, 70.0)

    def test_raw_text_used_for_offsets(self):
        raw = "Один.\nДва."
        result = make_result(make_page(1, "Один. Два.", raw_text=raw))
        config = ChunkingConfig(max_chars=1000, min_chars=0, overlap_chars=0)
        chunks = chunk_document(result, config)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].text, raw)
        self.assertIn("\n", chunks[0].text)

    def test_to_dict(self):
        result = make_result(make_page(1, "Текст страницы."))
        chunks = chunk_document(result, ChunkingConfig(min_chars=0))
        data = chunks[0].to_dict()
        self.assertEqual(data["pages"], [1])
        self.assertEqual(data["page_start"], 1)
        self.assertEqual(data["char_count"], len(data["text"]))
        self.assertEqual(data["spans"][0]["page_number"], 1)


class TestChunkPdf(unittest.TestCase):
    def test_chunk_pdf_text_layer(self):
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text(
            (72, 72),
            "Hello world. This is a test document with enough text for chunking.",
        )
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            path = tmp.name
        try:
            doc.save(path)
            doc.close()
            chunks = chunk_pdf(
                path, ChunkingConfig(max_chars=500, min_chars=0, overlap_chars=0)
            )
            self.assertTrue(chunks)
            self.assertEqual(chunks[0].page_start, 1)
            self.assertIn("Hello world.", chunks[0].text)
        finally:
            Path(path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
