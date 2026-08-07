from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from docx import Document
from docx.document import Document as DocumentObject
from docx.oxml.ns import qn
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph

try:
    from scripts.extract_answered_pdfs import normalize_for_comparison, normalize_text
except ModuleNotFoundError:
    from extract_answered_pdfs import normalize_for_comparison, normalize_text


ROOT = Path(__file__).resolve().parents[1]
BANK_PATH = ROOT / "data" / "questions.json"
IMPORT_DIR = ROOT / "data" / "imports"
REPORT_PATH = IMPORT_DIR / "uwe_civil_report.json"
BASE = Path("civil") / "UWE PYP"

OPTION = re.compile(
    r"^\s*(?:[\[(\{]([A-D])[\])\]}]?\s*|([A-D])(?:[.)\]]\s*|\s+))",
    re.IGNORECASE,
)
TYPED_QUESTION = re.compile(r"^\s*(\d{1,2})\s*[.)]+(?!\d)\s*")
HEADER = re.compile(
    r"(?i)^(?:The Bar Professional Training Course|Full Time\b|Part Time\b|\(Year 2\)|BRISTOL|"
    r"Faculty of Business and Law|_+|CIVIL LITIGATION|SGS?\s*\d+\b|TASK\s+\d+|"
    r"(?:SBA|MCQ|MULTIPLE CHOICE).*(?:QUESTION|ANSWER))"
)


class UweExtractionError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    key: str
    filename: str
    sg: int
    subtopic: str
    expected: int
    converted_filename: str | None = None

    @property
    def source(self) -> str:
        return f"UWE Civil SGS {self.sg}"


SOURCES = (
    Source("uwe_civil_sgs01", "SGS 1 -MULTIPLE CHOICE -SINGLE BEST ANSWER QUESTIONS WITH ANSWERS.doc", 1,
           "SGS 1 Organisational Matters: Pre-action Protocols and Commencing Proceedings", 10,
           "SGS 1 -MULTIPLE CHOICE -SINGLE BEST ANSWER QUESTIONS WITH ANSWERS.docx"),
    Source("uwe_civil_sgs02", "SGS  2 -SBA -MCQ QUESTIONS WITH ANSWERS.doc", 2,
           "SGS 2 Interim Applications and Judgments without Trial", 10,
           "SGS  2 -SBA -MCQ QUESTIONS WITH ANSWERS.docx"),
    Source("uwe_civil_sgs03", "SGS 3  -SBA-MCQ QUESTION AND ANSWER DOCUMENT.doc", 3,
           "SGS 3 Interim Injunctions", 10,
           "SGS 3  -SBA-MCQ QUESTION AND ANSWER DOCUMENT.docx"),
    Source("uwe_civil_sgs04", "SGS4 MCQ SBA Questions and Answers.doc", 4,
           "SGS 4 Joinder, Additional Claims, Amendment and Parties", 10,
           "SGS4 MCQ SBA Questions and Answers.docx"),
    Source("uwe_civil_sgs05", "SGS 5  LIMITATION MCQ 16.docx", 5,
           "SGS 5 Limitation and Amendment after Limitation has Expired", 10),
    Source("uwe_civil_sgs06", "w answers/BPTC CIV SGS 6  MCQ _ SBA answers 1617.doc", 6,
           "SGS 6 Case Management, Costs Management, Sanctions, Striking Out and Discontinuance", 11,
           "w answers_BPTC CIV SGS 6  MCQ _ SBA answers 1617.docx"),
    Source("uwe_civil_sgs07", "w answers/BPTC CIV SGS 7 MCQ_SBA answers1617.docx", 7,
           "SGS 7 Introduction to Costs", 10),
    Source("uwe_civil_sgs08", "w answers/BPTC CIV SGS 8 MCQ _ SBA answers 1617.doc", 8,
           "SGS 8 Disclosure, Inspection and Privilege", 12,
           "w answers_BPTC CIV SGS 8 MCQ _ SBA answers 1617.docx"),
    Source("uwe_civil_sgs09", "SGS 9 - MCQ - SBA.docx", 9,
           "SGS 9 Interim Payments and Security for Costs", 11),
    Source("uwe_civil_sgs10", "SGS 10 -MCQ- SBA  16 - 17.docx", 10,
           "SGS 10 Preparation for Trial and Evidence", 12),
    Source("uwe_civil_sgs11", "BPTC CIV SGS 11  MCQ _ SBA answers 1617.doc", 11,
           "SGS 11 Evidence Continued", 10,
           "BPTC CIV SGS 11  MCQ _ SBA answers 1617.docx"),
    Source("uwe_civil_sgs12", "BPTC CIV SGS 12  MCQ _ SBA answers 1617(1).doc", 12,
           "SGS 12 Costs Tactics and Offers to Settle", 10,
           "BPTC CIV SGS 12  MCQ _ SBA answers 1617(1).docx"),
    Source("uwe_civil_sgs13", "MCQSBA Q and A.doc", 13,
           "SGS 13 Statements of Case, Further Information and Claim Forms", 10,
           "MCQSBA Q and A.docx"),
    Source("uwe_civil_sgs14", "SGS14 MCQSBA ans.docx", 14,
           "SGS 14 Appeals, Judgments and Orders", 10),
    Source("uwe_civil_sgs15", "SGS 15 MCQ and A document.docx", 15,
           "SGS 15 Enforcement and Revision", 2),
)


def iter_paragraphs(parent: DocumentObject | _Cell) -> Iterator[Paragraph]:
    element = parent.element.body if isinstance(parent, DocumentObject) else parent._tc
    for child in element.iterchildren():
        if child.tag == qn("w:p"):
            paragraph = Paragraph(child, parent)
            if paragraph.text.strip():
                yield paragraph
        elif child.tag == qn("w:tbl"):
            table = Table(child, parent)
            for row in table.rows:
                for cell in row.cells:
                    yield from iter_paragraphs(cell)


def numbering_format(document: DocumentObject, paragraph: Paragraph) -> tuple[str | None, str | None]:
    props = paragraph._p.pPr
    num_props = props.numPr if props is not None and props.numPr is not None else None
    if num_props is None:
        style_props = paragraph.style._element.pPr
        num_props = style_props.numPr if style_props is not None and style_props.numPr is not None else None
    if num_props is None or num_props.numId is None:
        return None, None
    num_id = str(num_props.numId.val)
    level = str(num_props.ilvl.val if num_props.ilvl is not None else 0)
    root = document.part.numbering_part.element
    nums = root.xpath(f'./w:num[@w:numId="{num_id}"]')
    if not nums:
        return num_id, None
    abstract_id = nums[0].find(qn("w:abstractNumId")).get(qn("w:val"))
    abstracts = root.xpath(f'./w:abstractNum[@w:abstractNumId="{abstract_id}"]')
    if not abstracts:
        return num_id, None
    levels = [
        item for item in abstracts[0].findall(qn("w:lvl"))
        if item.get(qn("w:ilvl")) == level
    ]
    if not levels:
        return num_id, None
    num_format = levels[0].find(qn("w:numFmt"))
    return num_id, num_format.get(qn("w:val")) if num_format is not None else None


def clean(text: str) -> str:
    text = text.replace("Ł", "£").replace("\u00a0", " ")
    text = re.sub(r"^\s*\d{1,2}\s*[.)]+(?!\d)\s*", "", text)
    return normalize_text(text)


def question_starts(document: DocumentObject, paragraphs: list[Paragraph]) -> list[int]:
    starts: list[int] = []
    numbered: list[tuple[int, int]] = []
    for index, paragraph in enumerate(paragraphs):
        text = paragraph.text.strip()
        _, fmt = numbering_format(document, paragraph)
        typed = TYPED_QUESTION.match(text)
        if typed:
            numbered.append((index, int(typed.group(1))))
        if typed or fmt == "decimal":
            starts.append(index)
    if numbered:
        sequence: list[int] = []
        expected_number = 1
        for index, number in numbered:
            if number == expected_number:
                sequence.append(index)
                expected_number += 1
        if len(sequence) >= 2:
            return sequence
    return starts


def repair_missing_first_start(paragraphs: list[Paragraph], starts: list[int], expected: int) -> list[int]:
    if len(starts) != expected - 1 or not starts:
        return starts
    last_header = max(
        (index for index, paragraph in enumerate(paragraphs[:starts[0]]) if HEADER.match(paragraph.text.strip())),
        default=-1,
    )
    return [last_header + 1, *starts]


def option_candidates(document: DocumentObject, block: list[Paragraph]) -> list[tuple[int, str | None, str | None]]:
    result: list[tuple[int, str | None, str | None]] = []
    for index, paragraph in enumerate(block):
        text = paragraph.text.strip()
        match = OPTION.match(text)
        num_id, fmt = numbering_format(document, paragraph)
        if fmt in {"lowerLetter", "upperLetter"}:
            result.append((index, None, num_id))
        elif match:
            result.append((index, (match.group(1) or match.group(2)).upper(), num_id))
    return result


def locate_options(document: DocumentObject, block: list[Paragraph]) -> list[tuple[int, str | None, str | None]]:
    candidates = option_candidates(document, block)
    for offset in range(len(candidates) - 3):
        run = candidates[offset:offset + 4]
        compatible = all(detected is None or detected == letter for letter, (_, detected, _) in zip("ABCD", run))
        indices = [item[0] for item in run]
        if not compatible or indices != sorted(indices):
            continue
        # Automatic lettered answer lists use one numbering definition for all four choices.
        auto_ids = [item[2] for item in run if item[1] is None]
        if auto_ids and all(item[1] is None for item in run) and len(set(auto_ids)) != 1:
            continue
        return run
    raise UweExtractionError(f"could not locate a complete A-D option run (candidates={len(candidates)})")


ANSWER_PATTERNS = (
    re.compile(r"(?i)\b(?:answer|advice|guidance|action|approach|statement|course|option|order)\b"
               r"[^.]{0,160}?\bis\s*:?[ \t]*\[?([A-D])\]?"),
    re.compile(r"(?i)\b(?:correct|best|appropriate|most\s+appropriate|most\s+accurate|most\s+likely|most\s+important)\b"
               r"[^.]{0,140}?\bis\s*:?[ \t]*\[?([A-D])\]?"),
    re.compile(r"(?i)\b(?:answer|advice|guidance|action|approach|statement|course|option|order)\b[^.]{0,100}?"
               r"(?:set\s+out\s+at|represented\s+by)\s*\[?([A-D])\]?"),
    re.compile(r"(?i)\b(?:correct|best|most\s+appropriate|most\s+accurate|most\s+likely)\s+"
               r"(?:answer|advice|guidance|action|approach|statement|course|option|order)?\s*(?:is|:|=|are\s+set\s+out\s+at)\s*:?[ \t]*\[?([A-D])\]?"),
    re.compile(r"(?i)\b([A-D])\b\s+(?:is|reflects|represents)\s+(?:the\s+)?"
               r"(?:correct|best|most\s+appropriate|most\s+accurate|most\s+likely)\b"),
    re.compile(r"(?i)\bANSWER\s*:?[ \t]*\[?([A-D])\]?"),
    re.compile(r"(?i)\bFEEDBACK\b[^\n]{0,80}?\b([A-D])\b"),
)
FEEDBACK_HEADING = re.compile(r"(?i)^\s*(?:FEEDBACK|Correction\s*,?\s*Please\s+note)\b")


def infer_answer(feedback: str) -> str:
    for pattern in ANSWER_PATTERNS:
        match = pattern.search(feedback)
        if match:
            return match.group(1).upper()
    raise UweExtractionError(f"could not infer marked answer from: {feedback[:180]!r}")


def parse_inline_block(block: list[Paragraph]) -> tuple[str, dict[str, str], str, str]:
    text = "\n".join(paragraph.text.strip() for paragraph in block)
    markers = list(re.finditer(r"(?m)^\s*\[([A-D])\]\s*", text, re.IGNORECASE))
    run = None
    for offset in range(len(markers) - 3):
        candidate = markers[offset:offset + 4]
        if [match.group(1).upper() for match in candidate] == list("ABCD"):
            run = candidate
            break
    if run is None:
        raise UweExtractionError("could not locate inline A-D options")
    feedback_at = len(text)
    for pattern in ANSWER_PATTERNS:
        match = pattern.search(text, run[3].end())
        if match:
            feedback_at = min(feedback_at, match.start())
    options: dict[str, str] = {}
    for index, (letter, marker) in enumerate(zip("ABCD", run)):
        end = run[index + 1].start() if index < 3 else feedback_at
        options[letter] = clean(text[marker.end():end])
    feedback = clean(text[feedback_at:])
    question = clean(text[:run[0].start()])
    return question, options, infer_answer(feedback), feedback


def parse_block(document: DocumentObject, block: list[Paragraph]) -> tuple[str, dict[str, str], str, str]:
    try:
        run = locate_options(document, block)
    except UweExtractionError:
        return parse_inline_block(block)
    choices: dict[str, str] = {}
    for position, (letter, (start, _, _)) in enumerate(zip("ABCD", run)):
        end = run[position + 1][0] if position < 3 else len(block)
        if position == 3:
            # The first paragraph after D which explicitly discusses the answer starts feedback.
            for candidate in range(start + 1, len(block)):
                text = block[candidate].text.strip()
                if any(pattern.search(text) for pattern in ANSWER_PATTERNS) or FEEDBACK_HEADING.match(text):
                    end = candidate
                    break
        parts = [block[index].text.strip() for index in range(start, end)]
        parts[0] = OPTION.sub("", parts[0], count=1)
        choices[letter] = clean("\n".join(parts))
    if any(not choices[letter] for letter in "ABCD"):
        raise UweExtractionError("one or more options were empty")
    # One source appends an editorial correction to option D in the same
    # paragraph. It is commentary, not part of the selectable answer.
    choices["D"] = clean(re.split(r"(?i)\s+Correction\s*,?\s*Please\s+note\b", choices["D"], maxsplit=1)[0])

    feedback_start = run[3][0] + 1
    for candidate in range(feedback_start, len(block)):
        text = block[candidate].text.strip()
        if any(pattern.search(text) for pattern in ANSWER_PATTERNS) or FEEDBACK_HEADING.match(text):
            feedback_start = candidate
            break
    feedback = clean("\n".join(paragraph.text.strip() for paragraph in block[feedback_start:]))
    correct = infer_answer(feedback)
    question_parts = [paragraph.text.strip() for paragraph in block[:run[0][0]] if not HEADER.match(paragraph.text.strip())]
    question = clean("\n".join(question_parts))
    if not question:
        raise UweExtractionError("question stem was empty")
    return question, choices, correct, feedback


def extract(source: Source, bsb_root: Path, converted_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path = converted_dir / source.converted_filename if source.converted_filename else bsb_root / BASE / source.filename
    document = Document(path)
    paragraphs = list(iter_paragraphs(document))
    starts = repair_missing_first_start(paragraphs, question_starts(document, paragraphs), source.expected)
    if len(starts) != source.expected:
        raise UweExtractionError(f"{source.key}: expected {source.expected} question starts, found {len(starts)}")
    records: list[dict[str, Any]] = []
    for index, start in enumerate(starts, 1):
        end = starts[index] if index < len(starts) else len(paragraphs)
        try:
            question, options, correct, explanation = parse_block(document, paragraphs[start:end])
        except UweExtractionError as exc:
            raise UweExtractionError(f"{source.key} question {index}: {exc}") from exc
        records.append({
            "id": f"{source.key}_{index:03d}", "subject": "civil",
            "topic": "Civil Litigation and Evidence", "subtopic": source.subtopic,
            "source": source.source, "year": "2016-17", "question_number": index,
            "question": question, "options": options, "correct_answer": correct,
            "explanation": explanation or None, "source_file": (BASE / source.filename).as_posix(),
            "source_page": None, "source_page_end": None, "review_status": "unreviewed", "notes": None,
        })
    return records, {
        "source_key": source.key, "source_file": (BASE / source.filename).as_posix(),
        "source": source.source, "subtopic": source.subtopic, "year": "2016-17",
        "questions_found": len(records), "extracted_questions": len(records),
        "questions_with_explanations": sum(bool(record["explanation"]) for record in records),
    }


def signature(record: dict[str, Any]) -> str:
    return "|".join(normalize_for_comparison(value) for value in (
        record["question"], *(record["options"][letter] for letter in "ABCD")
    ))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Import answered UWE Civil seminar questions.")
    parser.add_argument("--bsb-root", type=Path, required=True)
    parser.add_argument("--converted-dir", type=Path, default=ROOT / ".uwe_converted")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    bank = json.loads(BANK_PATH.read_text(encoding="utf-8"))
    # Replace this import's prior output so rerunning the extractor is idempotent
    # and parser fixes are reflected in the bank instead of treated as duplicates.
    existing = [record for record in bank["questions"] if not record["id"].startswith("uwe_civil_")]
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
                    raise UweExtractionError(f"conflicting duplicate answers: {previous['id']} and {record['id']}")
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
        "sources": reports, "source_questions": sum(source.expected for source in SOURCES),
        "starting_questions": len(existing), "added_questions": len(imported),
        "duplicate_questions_skipped": len(duplicates), "final_questions": len(existing) + len(imported),
        "duplicates": duplicates,
        "duplicate_source_files_skipped": 10,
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
    except UweExtractionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
