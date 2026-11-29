"""Smoke-проверка окружения и сквозного анализа.

Запуск из корня репозитория:
    python scripts/smoke_test.py
    python scripts/smoke_test.py --skip-llm   # без вызова API
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check(name: str, function) -> bool:
    try:
        detail = function()
    except Exception as error:  # noqa: BLE001
        print(f"[FAIL] {name}: {error}")
        return False
    suffix = f" — {detail}" if detail else ""
    print(f"[OK]   {name}{suffix}")
    return True


def check_dependencies():
    import cv2  # noqa: F401
    import numpy  # noqa: F401
    import PIL  # noqa: F401
    import pymupdf  # noqa: F401
    import pypdf  # noqa: F401
    import pytesseract  # noqa: F401

    return "pymupdf, pypdf, opencv, numpy, pillow, pytesseract"


def check_tesseract():
    import pytesseract

    if shutil.which("tesseract") is None:
        raise RuntimeError("tesseract не найден в PATH")
    version = str(pytesseract.get_tesseract_version()).splitlines()[0]
    languages = pytesseract.get_languages(config="")
    missing = {"rus", "eng"} - set(languages)
    if missing:
        raise RuntimeError(f"нет языков Tesseract: {sorted(missing)}")
    return f"v{version}, языки: {', '.join(sorted(languages))}"


def check_llm_config():
    from src.analysis.llm import LLMConfig

    config = LLMConfig.from_env()
    if not config.api_key:
        raise RuntimeError("LLM_API_KEY пуст (проверьте .env)")
    return f"{config.model} @ {config.base_url}"


def check_sample_pdfs():
    documents = ROOT / "documents"
    expected = [
        "text.pdf",
        "scan.pdf",
        "mixed.pdf",
        "sample_marketing.pdf",
        "sample_sociology.pdf",
    ]
    missing = [name for name in expected if not (documents / name).is_file()]
    if missing:
        raise RuntimeError(
            "нет файлов: "
            + ", ".join(missing)
            + "; запустите python scripts/make_sample_pdfs.py"
        )
    return f"{len(expected)} PDF в documents/"


def check_chunking():
    from src.analysis.chunking import ChunkingConfig, chunk_pdf

    chunks = chunk_pdf(
        ROOT / "documents/sample_marketing.pdf",
        ChunkingConfig(min_chars=0, overlap_chars=0),
    )
    if not chunks:
        raise RuntimeError("чанки не созданы")
    for chunk in chunks:
        if not chunk.spans or not chunk.pages:
            raise RuntimeError(f"{chunk.id}: нет ссылок на страницы")
        if not (1 <= chunk.page_start <= chunk.page_end):
            raise RuntimeError(f"{chunk.id}: некорректные страницы")
    return f"{len(chunks)} чанков, страницы 1–{chunks[-1].page_end}"


def check_llm_connection():
    from src.analysis.llm import LLMClient, LLMConfig

    client = LLMClient(LLMConfig.from_env())
    answer = client.chat(
        [{"role": "user", "content": "Ответь одним словом: работает?"}],
        max_tokens=500,
    )
    return f"ответ: {answer.strip()[:40]!r}"


def check_pipeline():
    from src.analysis.pipeline import AnalysisConfig, analyze_pdf

    config = AnalysisConfig(
        mode="marketing",
        purpose="survey",
        total_questions=2,
        mix={"single_choice": 1, "multi_choice": 1},
        max_chunks=1,
        use_judge=False,
    )
    result = analyze_pdf(ROOT / "documents/sample_marketing.pdf", config=config)
    if not result.questions:
        raise RuntimeError("pipeline не вернул ни одного вопроса")
    if result.schema_version != 2 or not result.sources.chunks:
        raise RuntimeError("нет schema_version=2 или SourceBundle.chunks")
    for question in result.questions:
        if not question.page_refs or not question.evidence_refs:
            raise RuntimeError(f"{question.id}: нет page_refs/evidence_refs")
        if question.type in ("single_choice", "multi_choice") and not question.options:
            raise RuntimeError(f"{question.id}: нет вариантов ответа")
        if any(option.is_correct is not None for option in question.options):
            raise RuntimeError(f"{question.id}: survey содержит is_correct")
    parsed = json.loads(result.to_json())
    if not parsed.get("questions") or not parsed.get("sources", {}).get("pages"):
        raise RuntimeError("to_json() не содержит вопросы и исходные страницы")
    return f"{len(result.questions)} вопросов, meta.usage={result.meta.get('usage')}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke-проверка проекта.")
    parser.add_argument(
        "--skip-llm", action="store_true", help="Не вызывать LLM API."
    )
    args = parser.parse_args()

    results = [
        check("Python-зависимости", check_dependencies),
        check("Tesseract", check_tesseract),
        check("Демо-PDF", check_sample_pdfs),
        check("Чанки и ссылки на страницы", check_chunking),
    ]

    if not args.skip_llm:
        results.extend(
            [
                check("Конфиг LLM (.env)", check_llm_config),
                check("Подключение к LLM", check_llm_connection),
                check("Сквозной pipeline", check_pipeline),
            ]
        )

    failed = results.count(False)
    print()
    if failed:
        print(f"Итог: {failed} проверок не прошло.")
        return 1
    print("Итог: все проверки прошли.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
