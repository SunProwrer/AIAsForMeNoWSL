"""Показать источники существующего вопроса из PostgreSQL."""

import argparse
import json

from .connection import SessionLocal
from .services.source_links import get_question_sources


def main() -> None:
    parser = argparse.ArgumentParser(description="Показать источники вопроса и страницы PDF")
    parser.add_argument("--question-id", type=int, required=True)
    args = parser.parse_args()

    with SessionLocal() as session:
        rows = get_question_sources(session, question_id=args.question_id)
        print(json.dumps(rows, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
