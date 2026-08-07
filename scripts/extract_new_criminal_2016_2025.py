from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import pdfplumber
from docx import Document

try:
    from scripts.extract_answered_pdfs import normalize_for_comparison, normalize_text, split_answer_repetition
except ModuleNotFoundError:
    from extract_answered_pdfs import normalize_for_comparison, normalize_text, split_answer_repetition


ROOT = Path(__file__).resolve().parents[1]
BANK_PATH = ROOT / "data" / "questions.json"
IMPORT_DIR = ROOT / "data" / "imports"
REPORT_PATH = IMPORT_DIR / "new_criminal_2016_2025_report.json"

QUESTION = re.compile(r"(?im)^\s*QUESTION\s+(\d+)\s*$")
ANSWER = re.compile(r"(?im)^\s*ANSWER\s*$")
ANSWER_WITH_LETTER = re.compile(r"(?im)^\s*ANSWER\s*\[([A-D])\]\s*")
OPTION = re.compile(r"(?m)^\s*\[([A-D])[\]}]\s*")
PAGE = re.compile(r"<<<PAGE:(\d+)>>>")


class ExtractionError(ValueError):
    pass


def clean(text: str) -> str:
    text = PAGE.sub("", text).replace("\u00a0", " ").replace("\x00", "")
    text = re.sub(r"(?im)^\s*Exam number MOCK\s*$", "", text)
    text = re.sub(r"(?im)^\s*Page\s+\d+\s+of\s+\d+\s*$", "", text)
    text = re.sub(r"(?im)^\s*This is the end of the question paper\s*$", "", text)
    return normalize_text(text)


def signature(record: dict[str, Any]) -> str:
    values = [record["question"], *(record["options"][letter] for letter in "ABCD")]
    return "|".join(normalize_for_comparison(value) for value in values)


def split_options(text: str) -> tuple[str, dict[str, str]]:
    matches = list(OPTION.finditer(text))
    runs = []
    for index in range(len(matches) - 3):
        run = matches[index:index + 4]
        if [match.group(1) for match in run] == list("ABCD"):
            runs.append(run)
    if not runs:
        raise ExtractionError("could not locate a complete A-D option run")
    run = runs[-1]
    options = {}
    for index, match in enumerate(run):
        end = run[index + 1].start() if index < 3 else len(text)
        options[match.group(1)] = clean(text[match.end():end])
    return clean(text[:run[0].start()]), options


def page_span(text: str, start: int, end: int) -> tuple[int, int]:
    before = PAGE.findall(text[:start])
    within = PAGE.findall(text[start:end])
    first = int(before[-1]) if before else 1
    return first, max([first, *(int(value) for value in within)])


def make_record(
    *, key: str, source: str, year: str, source_file: str, number: int,
    block: str, source_page: int | None, source_page_end: int | None,
) -> dict[str, Any]:
    inline = ANSWER_WITH_LETTER.search(block)
    standalone = ANSWER.search(block)
    if inline:
        answer_start, answer_end, correct = inline.start(), inline.end(), inline.group(1)
    elif standalone:
        post = block[standalone.end():]
        labelled = OPTION.search(post)
        if not labelled:
            raise ExtractionError("no labelled answer found")
        answer_start = standalone.start()
        answer_end = standalone.end() + labelled.end()
        correct = labelled.group(1)
    else:
        raise ExtractionError("answer marker not found")

    question, options = split_options(block[:answer_start])
    answer_body = clean(block[answer_end:])
    explanation, matched = split_answer_repetition(answer_body, options[correct])
    if not matched:
        explanation = answer_body
    return {
        "id": f"{key}_{number:03d}",
        "subject": "criminal",
        "topic": "Criminal Litigation, Evidence and Sentencing",
        "subtopic": None,
        "source": source,
        "year": year,
        "question_number": number,
        "question": question,
        "options": options,
        "correct_answer": correct,
        "explanation": explanation or None,
        "source_file": source_file,
        "source_page": source_page,
        "source_page_end": source_page_end,
        "review_status": "unreviewed",
        "notes": None,
    }


def extract_pdf(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    with pdfplumber.open(path) as pdf:
        pages = [page.extract_text() or "" for page in pdf.pages]
    whole = "\n".join(f"<<<PAGE:{number}>>>\n{text}" for number, text in enumerate(pages, 1))
    headings = list(QUESTION.finditer(whole))
    if len(headings) != 75:
        raise ExtractionError(f"2016-17 PDF: expected 75 questions, found {len(headings)}")
    records = []
    for index, heading in enumerate(headings):
        number = int(heading.group(1))
        if number != index + 1:
            raise ExtractionError(f"2016-17 PDF: expected question {index + 1}, found {number}")
        end = headings[index + 1].start() if index + 1 < len(headings) else len(whole)
        first_page, last_page = page_span(whole, heading.end(), end)
        try:
            records.append(make_record(
                key="bsb_criminal_mock_2016_17", source="BSB Criminal Litigation Mock 2016-17",
                year="2016-17", source_file="criminal/BSB 2016-2017.pdf", number=number,
                block=whole[heading.end():end], source_page=first_page, source_page_end=last_page,
            ))
        except ExtractionError as exc:
            raise ExtractionError(f"2016-17 PDF question {number}: {exc}") from exc
    return records, {"source_key": "bsb_criminal_mock_2016_17", "source_file": "criminal/BSB 2016-2017.pdf", "pages": len(pages), "extracted_questions": len(records)}


def extract_docx(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    document = Document(path)
    if document.tables:
        raise ExtractionError("2025 DOCX unexpectedly contains tables")
    text = "\n".join(paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip())
    headings = list(QUESTION.finditer(text))
    if len(headings) != 75:
        raise ExtractionError(f"2025 DOCX: expected 75 questions, found {len(headings)}")
    records = []
    for index, heading in enumerate(headings):
        number = int(heading.group(1))
        if number != index + 1:
            raise ExtractionError(f"2025 DOCX: expected question {index + 1}, found {number}")
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        try:
            records.append(make_record(
                key="bsb_criminal_mock_2025", source="BSB Criminal Litigation Mock 2025",
                year="2025", source_file="criminal/Mock 25 Criminal Litigation Final Mark Scheme (1).docx",
                number=number, block=text[heading.end():end], source_page=None, source_page_end=None,
            ))
        except ExtractionError as exc:
            raise ExtractionError(f"2025 DOCX question {number}: {exc}") from exc
    return records, {"source_key": "bsb_criminal_mock_2025", "source_file": "criminal/Mock 25 Criminal Litigation Final Mark Scheme (1).docx", "extracted_questions": len(records)}


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bsb-root", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    sources = [
        extract_pdf(args.bsb_root / "criminal" / "BSB 2016-2017.pdf"),
        extract_docx(args.bsb_root / "criminal" / "Mock 25 Criminal Litigation Final Mark Scheme (1).docx"),
    ]
    bank = json.loads(BANK_PATH.read_text(encoding="utf-8"))
    existing = list(bank["questions"])
    known = {signature(record): record for record in existing}
    additions = []
    duplicates = []
    reports = []
    for records, report in sources:
        imported = []
        for record in records:
            previous = known.get(signature(record))
            if previous:
                if previous["correct_answer"] != record["correct_answer"]:
                    raise ExtractionError(f"conflicting duplicate answers: {previous['id']} and {record['id']}")
                duplicates.append({"kept": previous["id"], "skipped": record["id"]})
                continue
            known[signature(record)] = record
            imported.append(record)
            additions.append(record)
        report.update({"imported_questions": len(imported), "duplicate_questions_skipped": len(records) - len(imported), "questions_with_explanations": sum(bool(record["explanation"]) for record in records)})
        reports.append(report)
        if not args.check:
            write_json(IMPORT_DIR / f"{report['source_key']}.json", {"schema_version": "1.0", "questions": imported})
    result = {"sources": reports, "starting_questions": len(existing), "added_questions": len(additions), "final_questions": len(existing) + len(additions), "duplicates": duplicates}
    if not args.check:
        write_json(BANK_PATH, {"schema_version": bank.get("schema_version", "1.0"), "questions": existing + additions})
        write_json(REPORT_PATH, result)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ExtractionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
