from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from docx import Document

try:
    from scripts.extract_answered_pdfs import normalize_for_comparison, normalize_text
except ModuleNotFoundError:
    from extract_answered_pdfs import normalize_for_comparison, normalize_text


ROOT = Path(__file__).resolve().parents[1]
BANK_PATH = ROOT / "data" / "questions.json"
IMPORT_DIR = ROOT / "data" / "imports"
REPORT_PATH = IMPORT_DIR / "official_civil_mocks_report.json"
BASE = Path("civil") / "official mocks"

QUESTION = re.compile(r"(?i)^QUESTION\s+(\d+)$")
ANSWER = re.compile(r"(?i)^(?:CORRECT\s+)?ANSWER\s*:?$")
OPTION = re.compile(r"(?i)(?<!\w)\[([A-D])\]\s*")
SYLLABUS = re.compile(r"(?i)^(?:SA\d+\b|Syllabus\s+Area\s+\d+\b).*$")
RCS = re.compile(r"(?i)^RCS\s*\d+\b")
IGNORED = {"THIS PAGE IS BLANK", "This is the end of the question paper", "PLEASE RECYCLE"}


class ExtractionError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    key: str
    filename: str
    year: str
    paper: str
    expected: int

    @property
    def source_label(self) -> str:
        return f"BSB Official Civil Mock {self.paper}"


SOURCES = (
    Source("official_civil_2021_22_p1", "2122 mock p1.docx", "2021-22", "P1", 50),
    Source("official_civil_2021_22_p2", "2122 mock p2.docx", "2021-22", "P2", 40),
    Source("official_civil_2023_24_p1", "2324 mock p1.docx", "2023-24", "P1", 50),
    Source("official_civil_2023_24_p2", "2324 mock p2.docx", "2023-24", "P2", 40),
    Source("official_civil_2024_25_p1", "2425 mock p1.docx", "2024-25", "P1", 50),
    Source("official_civil_2024_25_p2", "2425 mock p2.docx", "2024-25", "P2", 40),
)


def clean(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\x00", "").replace("Ł", "£")
    return normalize_text(text)


def paragraphs(path: Path) -> list[str]:
    document = Document(path)
    if document.tables:
        raise ExtractionError(f"{path.name}: unexpected tables")
    return [
        paragraph.text.strip()
        for paragraph in document.paragraphs
        if paragraph.text.strip() and paragraph.text.strip() not in IGNORED
    ]


def option_run(text: str) -> list[re.Match[str]]:
    matches = list(OPTION.finditer(text))
    for index in range(len(matches) - 3):
        run = matches[index:index + 4]
        if [match.group(1).upper() for match in run] == list("ABCD"):
            return run
    raise ExtractionError("could not locate a complete A-D option run")


def split_question(block: list[str]) -> tuple[str, dict[str, str], str, str, str | None, list[str]]:
    answer_indexes = [index for index, text in enumerate(block) if ANSWER.fullmatch(text)]
    if len(answer_indexes) != 1:
        raise ExtractionError(f"found {len(answer_indexes)} answer headings")
    answer_index = answer_indexes[0]
    pre_answer = "\n".join(block[:answer_index])
    run = option_run(pre_answer)
    options: dict[str, str] = {}
    for index, match in enumerate(run):
        end = run[index + 1].start() if index < 3 else len(pre_answer)
        options["ABCD"[index]] = clean(pre_answer[match.end():end])
    stem_lines = [line for line in pre_answer[:run[0].start()].splitlines() if line.strip()]
    syllabus = next((clean(line) for line in stem_lines if SYLLABUS.fullmatch(line.strip())), None)
    stem = clean("\n".join(line for line in stem_lines if not SYLLABUS.fullmatch(line.strip())))

    post_lines = block[answer_index + 1:]
    post_text = "\n".join(post_lines)
    answer_match = OPTION.search(post_text)
    if not answer_match:
        raise ExtractionError("no labelled correct answer after answer heading")
    correct = answer_match.group(1).upper()

    # The final labelled rationale marks the end of the answer scheme. Some older
    # guides omit a separate rationale for the already-repeated correct option.
    option_indexes = [index for index, line in enumerate(post_lines) if re.match(r"(?i)^\s*\[[A-D]\]", line)]
    rationale_end = option_indexes[-1] + 1 if option_indexes else len(post_lines)
    trailing_context = post_lines[rationale_end:]
    explanation_lines = post_lines[:rationale_end]
    explanation = clean("\n".join(explanation_lines))
    return stem, options, correct, explanation, syllabus, trailing_context


def extract(source: Source, bsb_root: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path = bsb_root / BASE / source.filename
    items = paragraphs(path)
    headings = [(index, QUESTION.fullmatch(text)) for index, text in enumerate(items) if QUESTION.fullmatch(text)]
    if len(headings) != source.expected:
        raise ExtractionError(f"{source.key}: expected {source.expected} questions, found {len(headings)}")
    records: list[dict[str, Any]] = []
    scenario: list[str] = []
    for position, (heading_index, match) in enumerate(headings):
        number = int(match.group(1))
        if number != position + 1:
            raise ExtractionError(f"{source.key}: expected question {position + 1}, found {number}")
        end = headings[position + 1][0] if position + 1 < len(headings) else len(items)
        block = items[heading_index + 1:end]
        try:
            stem, options, correct, explanation, syllabus, trailing = split_question(block)
        except ExtractionError as exc:
            raise ExtractionError(f"{source.key} question {number}: {exc}") from exc
        question_parts = []
        if scenario:
            question_parts.append(clean("\n".join(scenario)))
        question_parts.append(stem)
        question = "\n\n".join(part for part in question_parts if part)
        records.append({
            "id": f"{source.key}_{number:03d}", "subject": "civil",
            "topic": "Civil Litigation and Evidence", "subtopic": syllabus,
            "source": source.source_label, "year": source.year, "question_number": number,
            "question": question, "options": options, "correct_answer": correct,
            "explanation": explanation or None, "source_file": (BASE / source.filename).as_posix(),
            "source_page": None, "source_page_end": None,
            "review_status": "unreviewed", "notes": None,
        })

        # A new RCS heading can occur anywhere after the answer in older guides,
        # so use the raw block as the reset authority rather than the rationale split.
        rcs_positions_in_block = [index for index, line in enumerate(block) if RCS.match(line)]
        useful_trailing = [line for line in trailing if line not in IGNORED]
        rcs_positions = [index for index, line in enumerate(useful_trailing) if RCS.match(line)]
        if rcs_positions_in_block:
            scenario = block[rcs_positions_in_block[-1]:]
        elif rcs_positions:
            scenario = useful_trailing[rcs_positions[-1]:]
        elif scenario and useful_trailing:
            scenario.extend(useful_trailing)
    return records, {
        "source_key": source.key, "source_file": (BASE / source.filename).as_posix(),
        "source": source.source_label, "year": source.year, "questions_found": len(headings),
        "extracted_questions": len(records), "questions_with_explanations": sum(bool(x["explanation"]) for x in records),
    }


def signature(record: dict[str, Any]) -> str:
    return "|".join(normalize_for_comparison(value) for value in [record["question"], *(record["options"][letter] for letter in "ABCD")])


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract official answered BSB civil mock DOCX files.")
    parser.add_argument("--bsb-root", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    bank = json.loads(BANK_PATH.read_text(encoding="utf-8"))
    combined = list(bank["questions"])
    known = {signature(record): record for record in combined}
    additions: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    reports: list[dict[str, Any]] = []
    for source in SOURCES:
        records, report = extract(source, args.bsb_root)
        imported = []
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
            imported.append(record)
        report.update({"imported_questions": len(imported), "duplicate_questions_skipped": len(records) - len(imported)})
        reports.append(report)
        if not args.check:
            write_json(IMPORT_DIR / f"{source.key}.json", {"schema_version": "1.0", "questions": imported})
    result = {
        "sources": reports, "starting_questions": len(bank["questions"]), "source_questions": sum(s.expected for s in SOURCES),
        "added_questions": len(additions), "final_questions": len(combined), "duplicates": duplicates,
    }
    if not args.check:
        write_json(BANK_PATH, {"schema_version": bank.get("schema_version", "1.0"), "questions": combined})
        write_json(REPORT_PATH, result)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ExtractionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
