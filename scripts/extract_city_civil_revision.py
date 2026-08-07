from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from pypdf import PdfReader

try:
    from scripts.extract_answered_pdfs import normalize_for_comparison, normalize_text
except ModuleNotFoundError:
    from extract_answered_pdfs import normalize_for_comparison, normalize_text


ROOT = Path(__file__).resolve().parents[1]
BANK_PATH = ROOT / "data" / "questions.json"
IMPORT_PATH = ROOT / "data" / "imports" / "city_civil_exam_revision.json"
REPORT_PATH = ROOT / "data" / "imports" / "city_civil_exam_revision_report.json"
SOURCE_FILE = Path("civil") / "Civil - Exam Revision Session (City Law School).pdf"

QUESTION = re.compile(r"(?im)^\s*Question\s+(\d+)\s*$")
PAGE = re.compile(r"<<<PAGE:(\d+)>>>")
OPTION = re.compile(r"(?im)^\s*(?:\[\s*([A-D])\s*\]|([A-D])\.)\s+")
ANSWER = re.compile(r"(?i)\bANSWER\s*:?\s*\[?\s*([A-D])\s*\]?[.]?")
CORRECT_LINE = re.compile(r"(?im)^\s*The\s+correct\s+answer\s+is\s*:")
FEEDBACK_LINE = re.compile(r"(?im)^\s*(?:Feedback|General\s+feedback:|Your\s+answer\s+is\s+incorrect\.)\s*$")


class ExtractionError(ValueError):
    pass


def clean(text: str) -> str:
    text = PAGE.sub("", text)
    text = text.replace("\u00a0", " ").replace("\x00", "").replace("Ł", "£")
    text = re.sub(r"(?im)^\s*(?:Select\s+one|Select\s+ONE\s+of\s+the\s+following)\s*:?[ \t]*$", "", text)
    text = re.sub(r"(?im)^\s*(?:Feedback|MULTIPLE CHOICE QUESTIONS|ANSWERS|Bar Professional)\s*$", "", text)
    return normalize_text(text)


def option_letter(match: re.Match[str]) -> str:
    return (match.group(1) or match.group(2)).upper()


def option_run(block: str) -> list[re.Match[str]]:
    matches = list(OPTION.finditer(block))
    for index in range(len(matches) - 3):
        run = matches[index:index + 4]
        if [option_letter(match) for match in run] == list("ABCD"):
            return run
    raise ExtractionError("could not locate a complete A-D option run")


def parse_block(block: str) -> tuple[str, dict[str, str], str, str]:
    run = option_run(block)
    answer_matches = list(ANSWER.finditer(block, run[-1].end()))
    answer = answer_matches[0] if answer_matches else None
    correct_line = CORRECT_LINE.search(block, run[-1].end())
    if answer is None and correct_line is None:
        raise ExtractionError("could not locate an answer")
    boundaries = [answer.start() if answer else correct_line.start()]
    feedback = FEEDBACK_LINE.search(block, run[-1].end())
    if feedback:
        boundaries.append(feedback.start())
    boundary = min(boundaries)
    options: dict[str, str] = {}
    for index, match in enumerate(run):
        end = run[index + 1].start() if index < 3 else boundary
        options["ABCD"[index]] = clean(block[match.end():end])
    if any(not options[letter] for letter in "ABCD"):
        raise ExtractionError("one or more options were empty")
    question = clean(block[:run[0].start()])
    if answer:
        correct = answer.group(1).upper()
        explanation = clean(block[answer.end():])
    else:
        stated = clean(block[correct_line.end():])
        stated = stated.split("\n\n", 1)[0]
        matches = [
            letter for letter in "ABCD"
            if normalize_for_comparison(options[letter]) == normalize_for_comparison(stated)
        ]
        if len(matches) != 1:
            raise ExtractionError("unlabelled correct-answer text did not match exactly one option")
        correct = matches[0]
        explanation = clean(block[correct_line.end():])
    return question, options, correct, explanation


def extract(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    reader = PdfReader(str(path))
    whole = "\n".join(
        f"<<<PAGE:{number}>>>\n{page.extract_text() or ''}"
        for number, page in enumerate(reader.pages, 1)
    )
    headings = list(QUESTION.finditer(whole))
    if len(headings) != 350:
        raise ExtractionError(f"expected 350 questions, found {len(headings)}")
    records: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for index, heading in enumerate(headings):
        number = int(heading.group(1))
        if number != index + 1:
            raise ExtractionError(f"expected question {index + 1}, found {number}")
        end = headings[index + 1].start() if index + 1 < len(headings) else len(whole)
        block = whole[heading.end():end]
        try:
            question, options, correct, explanation = parse_block(block)
        except ExtractionError as exc:
            skipped.append({"question_number": number, "reason": str(exc)})
            continue
        preceding_pages = [int(value) for value in PAGE.findall(whole[:heading.start()])]
        start_page = preceding_pages[-1] if preceding_pages else 1
        inside_pages = [int(value) for value in PAGE.findall(block)]
        records.append({
            "id": f"city_civil_exam_revision_{number:03d}", "subject": "civil",
            "topic": "Civil Litigation and Evidence", "subtopic": None,
            "source": "City Law School Civil Exam Revision Session", "year": "Undated",
            "question_number": number, "question": question, "options": options,
            "correct_answer": correct, "explanation": explanation or None,
            "source_file": SOURCE_FILE.as_posix(), "source_page": start_page,
            "source_page_end": max([start_page, *inside_pages]),
            "review_status": "unreviewed", "notes": None,
        })
    return records, {
        "source_file": SOURCE_FILE.as_posix(), "pdf_pages": len(reader.pages),
        "questions_found": len(headings), "extracted_questions": len(records),
        "questions_skipped": skipped,
        "questions_with_explanations": sum(bool(record["explanation"]) for record in records),
    }


def signature(record: dict[str, Any]) -> str:
    values = [record["question"], *(record["options"][letter] for letter in "ABCD")]
    return "|".join(normalize_for_comparison(value) for value in values)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract the City Law School civil revision PDF.")
    parser.add_argument("--bsb-root", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    records, source_report = extract(args.bsb_root / SOURCE_FILE)
    if source_report["questions_skipped"]:
        raise ExtractionError(f"questions could not be extracted: {source_report['questions_skipped']}")
    bank = json.loads(BANK_PATH.read_text(encoding="utf-8"))
    combined = list(bank["questions"])
    known = {signature(record): record for record in combined}
    additions: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    for record in records:
        previous = known.get(signature(record))
        if previous:
            if previous["correct_answer"] != record["correct_answer"]:
                raise ExtractionError(f"conflicting duplicate answers: {previous['id']} and {record['id']}")
            duplicates.append({"kept": previous["id"], "skipped": record["id"]})
            continue
        known[signature(record)] = record
        combined.append(record)
        additions.append(record)
    report = {
        **source_report, "starting_questions": len(bank["questions"]),
        "added_questions": len(additions), "duplicate_questions_skipped": len(duplicates),
        "final_questions": len(combined), "duplicates": duplicates,
    }
    if not args.check:
        write_json(IMPORT_PATH, {"schema_version": "1.0", "questions": additions})
        write_json(BANK_PATH, {"schema_version": bank.get("schema_version", "1.0"), "questions": combined})
        write_json(REPORT_PATH, report)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ExtractionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
