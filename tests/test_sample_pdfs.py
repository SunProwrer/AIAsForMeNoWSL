"""Тесты тестового набора PDF: текстовые документы, сканы и смешанные файлы.

Набор генерируется скриптом ``scripts/make_sample_pdfs.py`` во временную
папку, поэтому тесты не зависят от содержимого ``documents/``.
"""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

import pytesseract

from src.analysis.chunking import ChunkingConfig, chunk_document
from src.ocr.detect import analyze_pdf
from src.ocr.extract import extract_text_pdf
from src.ocr.pipeline import process_pdf

ROOT = Path(__file__).resolve().parents[1]


def _load_sample_script():
    path = ROOT / "scripts" / "make_sample_pdfs.py"
    spec = importlib.util.spec_from_file_location("make_sample_pdfs", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tesseract_available() -> bool:
    try:
        pytesseract.get_tesseract_version()
        return True
    except Exception:  # noqa: BLE001
        return False


class TestSamplePdfs(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load_sample_script()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.mod._save_text_pdf(cls.dir / "text.pdf")
        cls.mod._save_scan_pdf(cls.dir / "scan.pdf")
        cls.mod._save_mixed_pdf(cls.dir / "mixed.pdf")
        cls.mod._save_repeated_pdf(
            cls.dir / "sample_marketing.pdf", cls.mod.MARKETING)
        cls.mod._save_repeated_pdf(
            cls.dir / "sample_sociology.pdf", cls.mod.SOCIOLOGY)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_sample_set_created(self):
        for name in (
            "text.pdf", "scan.pdf", "mixed.pdf",
            "sample_marketing.pdf", "sample_sociology.pdf",
        ):
            path = self.dir / name
            self.assertTrue(path.is_file(), name)
            self.assertGreater(path.stat().st_size, 1000, name)

    def test_analyze_pdf_detects_text_and_scan_pages(self):
        self.assertEqual(analyze_pdf(self.dir / "text.pdf"), [True])
        self.assertEqual(analyze_pdf(self.dir / "scan.pdf"), [False])
        self.assertEqual(analyze_pdf(self.dir / "mixed.pdf"), [True, False])
        self.assertEqual(analyze_pdf(self.dir / "sample_marketing.pdf"),
                         [True, True, True])
        self.assertEqual(analyze_pdf(self.dir / "sample_sociology.pdf"),
                         [True, True, True])

    def test_text_pdf_extracted_without_ocr(self):
        text = extract_text_pdf(self.dir / "text.pdf").full_text()
        self.assertIn("Hello world", text)
        result = process_pdf(self.dir / "text.pdf")
        self.assertEqual(len(result.pages), 1)
        self.assertEqual(result.pages[0].source, "text_layer")
        self.assertGreater(result.pages[0].char_count, 0)

    def test_mixed_pdf_uses_text_layer_and_ocr(self):
        if not _tesseract_available():
            self.skipTest("Tesseract не установлен")
        result = process_pdf(self.dir / "mixed.pdf")
        self.assertEqual(len(result.pages), 2)
        self.assertEqual(result.pages[0].source, "text_layer")
        self.assertEqual(result.pages[1].source, "ocr")
        self.assertGreater(result.pages[1].char_count, 0)

    def test_scan_pdf_recognized_by_ocr(self):
        if not _tesseract_available():
            self.skipTest("Tesseract не установлен")
        result = process_pdf(self.dir / "scan.pdf")
        page = result.pages[0]
        self.assertEqual(page.source, "ocr")
        self.assertIsNotNone(page.confidence)
        self.assertGreater(page.char_count, 0)

    def test_sample_marketing_pdf_chunked_with_pages(self):
        result = process_pdf(self.dir / "sample_marketing.pdf")
        chunks = chunk_document(result, ChunkingConfig())
        self.assertTrue(chunks)
        for chunk in chunks:
            self.assertTrue(chunk.spans)
            self.assertTrue(chunk.pages)
            self.assertGreater(chunk.char_count, 0)


if __name__ == "__main__":
    unittest.main()
