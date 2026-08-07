from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from docx import Document
from docx.text.paragraph import Paragraph

try:
    from scripts.extract_answered_pdfs import normalize_for_comparison, normalize_text
except ModuleNotFoundError:
    from extract_answered_pdfs import normalize_for_comparison, normalize_text


ROOT = Path(__file__).resolve().parents[1]
BANK_PATH = ROOT / "data" / "questions.json"
IMPORT_DIR = ROOT / "data" / "imports"
REPORT_PATH = IMPORT_DIR / "cardiff_civil_report.json"
BASE = Path("civil") / "Cardiff civil" / "Cardiff civil" / "w answers"

LABEL = re.compile(r"^\s*[\[(]([A-D])[\])\]}]?\s*", re.IGNORECASE)
ANSWER = re.compile(r"(?i)^\s*ANSWER\b")
QUESTION = re.compile(r"(?i)^\s*Question\s+(\d+)\s*$")
NUMBERED_QUESTION = re.compile(r"^\s*(\d+)\s*[.)]\s+")


class CardiffExtractionError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    key: str
    filename: str
    sg: int
    topic: str
    answers: str
    starts: tuple[int, ...] | None = None
    converted_filename: str | None = None

    @property
    def source(self) -> str:
        return f"Cardiff Civil SG {self.sg}"

    @property
    def subtopic(self) -> str:
        return f"SG {self.sg} {self.topic}"


SOURCES = (
    Source("cardiff_civil_sg01", "SG1 Unseen questions and answers.doc", 1,
           "Pre-action conduct, Statements of Case and Further Information", "CDDBACAC",
           (5, 15, 22, 29, 36, 47, 53, 60), "SG1 Unseen questions and answers.docx"),
    Source("cardiff_civil_sg02", "SG2 - Unseen questions and answers.doc", 2,
           "Multiple Causes of Action, Counterclaims and Other Additional Claims", "DDBBBB",
           (5, 14, 21, 31, 43, 54), "SG2 - Unseen questions and answers.docx"),
    Source("cardiff_civil_sg03", "SG3 - Unseen question  _ Answers.doc", 3,
           "Amendments, Multiple Causes of Action and Multiple Parties", "BDBABAABCCAB",
           (6, 12, 19, 26, 33, 40, 47, 54, 61, 68, 75, 85), "SG3 - Unseen question  _ Answers.docx"),
    Source("cardiff_civil_sg04", "SG4- unseen questions and answers.docx", 4,
           "Limitation", "DCDCBB CBD".replace(" ", "")),
    Source("cardiff_civil_sg06", "SG6 - unseen questions and answers.docx", 6,
           "Case management, sanctions and striking out", "ABDDCBCC"),
    Source("cardiff_civil_sg07", "SG7 Unseen questions _ answers.docx", 7,
           "Interim Applications, Default Judgment and Summary Judgment", "DCBBAACC",
           (5, 15, 25, 34, 43, 53, 59, 65)),
    Source("cardiff_civil_sg08", "SG8 - Unseen question and answers.docx", 8,
           "Interim Payments, Security for Costs and Interim Injunctions", "CADAD DDB".replace(" ", ""),
           (5, 13, 23, 30, 38, 47, 53, 60)),
    Source("cardiff_civil_sg09", "SG9 - unseen questions  and answers.docx", 9,
           "Disclosure and Inspection", "CCCCAC"),
    Source("cardiff_civil_sg10", "SG10 - unseen questions  and answers.docx", 10,
           "Costs", "BBCCADDB"),
    Source("cardiff_civil_sg11", "SG11 - Unseen questions and answers.docx", 11,
           "Offers to Settle", "BCCACBACBC"),
    Source("cardiff_civil_sg12", "SG12 - Unseen questions and answers.docx", 12,
           "Judgments, Orders and Appeals", "BBDBCDDB"),
    Source("cardiff_civil_sg13", "Unseen MCQs _ SBAs  _ answers.docx", 13,
           "Enforcement of Judgments", "DCBCBA"),
    Source("cardiff_civil_sg14", "SG14 Unseen questions _ answers.docx", 14,
           "Evidence of Fact, Expert Evidence and the Civil Trial", "CBDCACBC"),
)


def clean(value: str) -> str:
    value = value.replace("Ł", "£").replace("\u00a0", " ")
    value = re.sub(r"(?i)^\s*(?:Question\s+\d+|\d+\s*[.)])\s*", "", value)
    return normalize_text(value)


def has_numbering(paragraph: Paragraph) -> bool:
    props = paragraph._p.pPr
    return bool(props is not None and props.numPr is not None and props.numPr.numId is not None)


def option_candidate(paragraph: Paragraph) -> tuple[bool, str | None]:
    match = LABEL.match(paragraph.text.strip())
    if match:
        return True, match.group(1).upper()
    return has_numbering(paragraph), None


def automatic_starts(paragraphs: list[Paragraph], expected: int) -> list[int]:
    starts: list[tuple[int, int]] = []
    for index, paragraph in enumerate(paragraphs):
        text = paragraph.text.strip()
        match = QUESTION.fullmatch(text) or NUMBERED_QUESTION.match(text)
        if match:
            starts.append((int(match.group(1)), index))
    by_number: dict[int, int] = {}
    for number, index in starts:
        by_number.setdefault(number, index)
    result = [by_number[number] for number in range(1, expected + 1) if number in by_number]
    if len(result) != expected:
        raise CardiffExtractionError(f"expected {expected} numbered question starts, found {len(result)}")
    return result


def locate_answer(block: list[Paragraph], correct: str) -> int:
    for index, paragraph in enumerate(block):
        if ANSWER.match(paragraph.text.strip()):
            return index
    candidates = [index for index, paragraph in enumerate(block) if option_candidate(paragraph)[0]]
    for index in reversed(candidates[4:]):
        match = LABEL.match(block[index].text.strip())
        if match and match.group(1).upper() == correct:
            return index
    raise CardiffExtractionError("could not locate the answer explanation")


def parse_block(block: list[Paragraph], correct: str) -> tuple[str, dict[str, str], str]:
    answer_at = locate_answer(block, correct)
    candidates = [
        (index, option_candidate(paragraph)[1])
        for index, paragraph in enumerate(block[:answer_at])
        if option_candidate(paragraph)[0]
    ]
    if len(candidates) < 4:
        raise CardiffExtractionError(f"found only {len(candidates)} option candidates")
    choices = candidates[-4:]
    for letter, (_, detected) in zip("ABCD", choices):
        if detected is not None and detected != letter:
            raise CardiffExtractionError(f"option sequence mismatch: expected {letter}, found {detected}")

    options: dict[str, str] = {}
    for position, (letter, (start, _)) in enumerate(zip("ABCD", choices)):
        end = choices[position + 1][0] if position < 3 else answer_at
        parts = [block[index].text.strip() for index in range(start, end)]
        parts[0] = LABEL.sub("", parts[0], count=1)
        options[letter] = clean("\n".join(parts))
    if any(not options[letter] for letter in "ABCD"):
        raise CardiffExtractionError("one or more answer choices were empty")

    stem_parts = [paragraph.text.strip() for paragraph in block[: choices[0][0]]]
    question = clean("\n".join(stem_parts))
    if not question:
        raise CardiffExtractionError("question stem was empty")
    explanation = clean("\n".join(paragraph.text.strip() for paragraph in block[answer_at:]))
    explanation = re.sub(r"(?i)^ANSWER\s*:?[ \t]*(?:\[?[A-D]\]?)?\s*[-–:]?\s*", "", explanation).strip()
    return question, options, explanation


def extract(source: Source, bsb_root: Path, converted_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path = converted_dir / source.converted_filename if source.converted_filename else bsb_root / BASE / source.filename
    document = Document(path)
    if document.tables:
        raise CardiffExtractionError(f"{source.key}: unexpected tables in source")
    paragraphs = [paragraph for paragraph in document.paragraphs if paragraph.text.strip()]
    starts = list(source.starts) if source.starts else automatic_starts(paragraphs, len(source.answers))
    if len(starts) != len(source.answers):
        raise CardiffExtractionError(f"{source.key}: expected {len(source.answers)} starts, found {len(starts)}")

    records: list[dict[str, Any]] = []
    for index, (start, correct) in enumerate(zip(starts, source.answers), 1):
        end = starts[index] if index < len(starts) else len(paragraphs)
        try:
            question, options, explanation = parse_block(paragraphs[start:end], correct)
        except CardiffExtractionError as exc:
            raise CardiffExtractionError(f"{source.key} question {index}: {exc}") from exc
        records.append({
            "id": f"{source.key}_{index:03d}",
            "subject": "civil",
            "topic": "Civil Litigation and Evidence",
            "subtopic": source.subtopic,
            "source": source.source,
            "year": "2016-17",
            "question_number": index,
            "question": question,
            "options": options,
            "correct_answer": correct,
            "explanation": explanation or None,
            "source_file": (BASE / source.filename).as_posix(),
            "source_page": None,
            "source_page_end": None,
            "review_status": "unreviewed",
            "notes": None,
        })
    return records, {
        "source_key": source.key,
        "source_file": (BASE / source.filename).as_posix(),
        "source": source.source,
        "subtopic": source.subtopic,
        "year": "2016-17",
        "questions_found": len(records),
        "extracted_questions": len(records),
        "questions_with_explanations": sum(bool(record["explanation"]) for record in records),
    }


def signature(record: dict[str, Any]) -> str:
    values = [record["question"], *(record["options"][letter] for letter in "ABCD")]
    return "|".join(normalize_for_comparison(value) for value in values)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Import answered Cardiff Civil seminar questions.")
    parser.add_argument("--bsb-root", type=Path, required=True)
    parser.add_argument("--converted-dir", type=Path, default=ROOT / ".cardiff_converted")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    bank = json.loads(BANK_PATH.read_text(encoding="utf-8"))
    existing = bank["questions"]
    known = {signature(record): record for record in existing}
    imported: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    reports: list[dict[str, Any]] = []
    per_source: dict[str, list[dict[str, Any]]] = {}

    for source in SOURCES:
        records, report = extract(source, args.bsb_root, args.converted_dir)
        kept: list[dict[str, Any]] = []
        for record in records:
            previous = known.get(signature(record))
            if previous:
                if previous["correct_answer"] != record["correct_answer"]:
                    raise CardiffExtractionError(
                        f"conflicting duplicate answers: {previous['id']} and {record['id']}"
                    )
                duplicates.append({"kept": previous["id"], "skipped": record["id"]})
                continue
            known[signature(record)] = record
            imported.append(record)
            kept.append(record)
        report["imported_questions"] = len(kept)
        report["duplicate_questions_skipped"] = len(records) - len(kept)
        reports.append(report)
        per_source[source.key] = kept

    result = {
        "sources": reports,
        "source_questions": sum(len(source.answers) for source in SOURCES),
        "starting_questions": len(existing),
        "added_questions": len(imported),
        "duplicate_questions_skipped": len(duplicates),
        "final_questions": len(existing) + len(imported),
        "duplicates": duplicates,
    }
    if not args.check:
        write_json(BANK_PATH, {"schema_version": bank.get("schema_version", "1.0"), "questions": [*existing, *imported]})
        for source in SOURCES:
            write_json(IMPORT_DIR / f"{source.key}.json", {"schema_version": "1.0", "questions": per_source[source.key]})
        write_json(REPORT_PATH, result)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except CardiffExtractionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
