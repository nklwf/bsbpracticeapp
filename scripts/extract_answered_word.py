from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from docx import Document

try:
    from scripts.extract_answered_pdfs import (
        ANSWER_MARKER,
        OPTION_MARKER,
        QUESTION_MARKER,
        normalize_for_comparison,
        normalize_legal_comparison,
        normalize_text,
        split_answer_repetition,
        split_marked_sections,
    )
except ModuleNotFoundError:
    from extract_answered_pdfs import (
        ANSWER_MARKER,
        OPTION_MARKER,
        QUESTION_MARKER,
        normalize_for_comparison,
        normalize_legal_comparison,
        normalize_text,
        split_answer_repetition,
        split_marked_sections,
    )


ROOT = Path(__file__).resolve().parents[1]
BANK_PATH = ROOT / "data" / "questions.json"
IMPORT_PATH = ROOT / "data" / "imports" / "criminal_mock_october_2021_22.json"
REPORT_PATH = ROOT / "data" / "imports" / "word_extraction_report.json"
SOURCE_FILE = (
    "criminal/Criminal Litigation/2021-2022/"
    "Criminal Litigation Mock October 2021 - Marking guide.doc"
)
TOPIC_LINE = re.compile(r"^(SA\d+)\s*[–—-]\s*(.+?)\s*$", re.IGNORECASE)
IGNORED_LINES = {"THIS PAGE IS BLANK", "This is the end of the question paper"}


class WordExtractionError(ValueError):
    pass


def document_text(path: Path) -> str:
    document = Document(path)
    if document.tables:
        raise WordExtractionError("The marking guide unexpectedly contains tables.")
    paragraphs = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if text and text not in IGNORED_LINES:
            paragraphs.append(text)
    return "\n".join(paragraphs)


def split_topic(stem_raw: str) -> tuple[str, str]:
    lines = [line.strip() for line in stem_raw.splitlines() if line.strip()]
    if not lines:
        raise WordExtractionError("Question has no stem text.")
    match = TOPIC_LINE.fullmatch(lines[0])
    if not match:
        raise WordExtractionError(f"Question has no recognised syllabus label: {lines[0]}")
    subtopic = f"{match.group(1).upper()} {match.group(2).strip()}"
    return subtopic, normalize_text("\n".join(lines[1:]))


def extract_marking_guide(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    text = document_text(path)
    question_matches = list(QUESTION_MARKER.finditer(text))
    if len(question_matches) != 75:
        raise WordExtractionError(f"Expected 75 question headings, found {len(question_matches)}.")

    records: list[dict[str, Any]] = []
    warnings: list[str] = []
    for index, question_match in enumerate(question_matches):
        number = int(question_match.group(1))
        if number != index + 1:
            raise WordExtractionError(f"Expected question {index + 1}, found {number}.")
        end = question_matches[index + 1].start() if index + 1 < len(question_matches) else len(text)
        block = text[question_match.end() : end]
        answer_matches = list(ANSWER_MARKER.finditer(block))
        if len(answer_matches) != 1:
            raise WordExtractionError(
                f"Question {number}: found {len(answer_matches)} ANSWER markers."
            )
        answer_marker = answer_matches[0]
        stem_raw, options_raw = split_marked_sections(block[: answer_marker.start()], OPTION_MARKER)
        if set(options_raw) != {"A", "B", "C", "D"}:
            raise WordExtractionError(
                f"Question {number}: options found were {sorted(options_raw)}."
            )
        subtopic, question_text = split_topic(stem_raw)

        post_answer = block[answer_marker.end() :]
        answer_match = OPTION_MARKER.search(post_answer)
        if not answer_match:
            raise WordExtractionError(f"Question {number}: no labelled answer found.")
        correct = answer_match.group(1)
        option_text = normalize_text(options_raw[correct])
        answer_body = normalize_text(post_answer[answer_match.end() :])
        explanation, answer_text_matched = split_answer_repetition(answer_body, option_text)
        if not answer_text_matched:
            warnings.append(f"Question {number}: repeated answer text differs from option {correct}.")

        records.append(
            {
                "id": f"criminal_mock_october_2021_22_{number:03d}",
                "subject": "criminal",
                "topic": "Criminal Litigation, Evidence and Sentencing",
                "subtopic": subtopic,
                "source": "BSB Criminal Litigation Mock October 2021",
                "year": "2021-22",
                "question_number": number,
                "question": question_text,
                "options": {letter: normalize_text(options_raw[letter]) for letter in "ABCD"},
                "correct_answer": correct,
                "explanation": explanation if normalize_for_comparison(explanation) else None,
                "source_file": SOURCE_FILE,
                "source_page": None,
                "source_page_end": None,
                "review_status": "unreviewed",
                "notes": None,
            }
        )

    return records, {
        "source_file": SOURCE_FILE,
        "expected_questions": 75,
        "extracted_questions": len(records),
        "questions_with_explanations": sum(bool(record["explanation"]) for record in records),
        "answer_text_mismatches": len(warnings),
        "warnings": warnings,
    }


def merge_new_questions(
    existing: list[dict[str, Any]], incoming: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    by_text = {normalize_for_comparison(record["question"]): record for record in existing}
    imported: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    for record in incoming:
        key = normalize_for_comparison(record["question"])
        previous = by_text.get(key)
        if previous is None:
            by_text[key] = record
            imported.append(record)
            continue
        if previous["correct_answer"] != record["correct_answer"]:
            raise WordExtractionError(
                f"Conflicting duplicate question: {previous['id']} and {record['id']}."
            )
        options_identical = all(
            normalize_legal_comparison(previous["options"][letter])
            == normalize_legal_comparison(record["options"][letter])
            for letter in "ABCD"
        )
        duplicates.append(
            {"kept": previous["id"], "skipped": record["id"], "options_identical": options_identical}
        )
    return [*existing, *imported], imported, duplicates


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Import the answered 2021-22 Criminal mock from DOCX.")
    parser.add_argument("--marking-docx", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    bank = json.loads(BANK_PATH.read_text(encoding="utf-8"))
    incoming, report = extract_marking_guide(args.marking_docx)
    combined, imported, duplicates = merge_new_questions(bank["questions"], incoming)
    report.update(
        {
            "imported_questions": len(imported),
            "duplicate_questions_skipped": duplicates,
            "total_questions_after_import": len(combined),
        }
    )
    if not args.check:
        write_json(IMPORT_PATH, {"schema_version": "1.0", "questions": imported})
        write_json(BANK_PATH, {"schema_version": "1.0", "questions": combined})
        write_json(REPORT_PATH, report)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except WordExtractionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)

