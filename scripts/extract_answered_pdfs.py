from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BSB_ROOT = ROOT.parent
BANK_PATH = ROOT / "data" / "questions.json"
IMPORT_DIR = ROOT / "data" / "imports"
REPORT_PATH = IMPORT_DIR / "extraction_report.json"

PAGE_MARKER = re.compile(r"^<<<PAGE:(\d+)>>>$", re.MULTILINE)
QUESTION_MARKER = re.compile(r"^QUESTION\s+(\d+)\s*$", re.MULTILINE | re.IGNORECASE)
ANSWER_MARKER = re.compile(r"^ANSWER\s*:?\s*$", re.MULTILINE | re.IGNORECASE)
# Some source PDFs contain a typographical closing brace (for example "[D}").
# Accept it as a structural marker while normalising stored options to A-D.
OPTION_MARKER = re.compile(r"^\[([A-D])[\]\}]\s*", re.MULTILINE)

HEADER_PATTERNS = [
    re.compile(r"^Exam number SGS \d+\s*$", re.IGNORECASE),
    re.compile(r"^Paper reference MOCK\s*$", re.IGNORECASE),
    re.compile(r"^Page \d+ of \d+\s*$", re.IGNORECASE),
    re.compile(r"^Please continue to the next page\s*$", re.IGNORECASE),
    re.compile(r"^This is the end of the question paper\s*$", re.IGNORECASE),
    re.compile(r"^©\s+mls\s+\d{4}\s*$", re.IGNORECASE),
]


@dataclass(frozen=True)
class SourceSpec:
    key: str
    relative_path: str
    subject: str
    topic: str
    source: str
    year: str
    expected_questions: int


SOURCES = (
    SourceSpec(
        key="mmu_civil_sgs6_2018_19",
        relative_path=r"civil\MMU civil\BPTC-Civil-Litigation-SGS-6-Test.-WITH-ANSWERS.pdf",
        subject="civil",
        topic="Civil Litigation and Evidence",
        source="MMU BPTC Civil Litigation SGS 6 Test",
        year="2018-19",
        expected_questions=25,
    ),
    SourceSpec(
        key="mmu_civil_sgs12_2018_19",
        relative_path=r"civil\MMU civil\BPTC-Civil-Litigation-SGS-12-Test-WITH-ANSWERS-PROOF.pdf",
        subject="civil",
        topic="Civil Litigation and Evidence",
        source="MMU BPTC Civil Litigation SGS 12 Test",
        year="2018-19",
        expected_questions=25,
    ),
    SourceSpec(
        key="mmu_civil_sgs20_2018_19",
        relative_path=r"civil\MMU civil\BPTC-Civil-Litigation-SGS-20-In-Class-Test-WITH-ANSWERS.pdf",
        subject="civil",
        topic="Civil Litigation and Evidence",
        source="MMU BPTC Civil Litigation SGS 20 Test",
        year="2018-19",
        expected_questions=25,
    ),
    SourceSpec(
        key="criminal_mock_october_2018_19",
        relative_path=r"criminal\Criminal Litigation\2018-2019\Answers - Criminal Litigation Mock October 2018-19.pdf",
        subject="criminal",
        topic="Criminal Litigation, Evidence and Sentencing",
        source="BSB Criminal Litigation Mock October 2018-19",
        year="2018-19",
        expected_questions=75,
    ),
    SourceSpec(
        key="criminal_mock_october_2019_20",
        relative_path=r"criminal\Criminal Litigation\2019-2020\Answers - Criminal Litigation Mock October 2019-20.pdf",
        subject="criminal",
        topic="Criminal Litigation, Evidence and Sentencing",
        source="BSB Criminal Litigation Mock October 2019-20",
        year="2019-20",
        expected_questions=75,
    ),
)


class ExtractionError(ValueError):
    pass


def clean_page(text: str) -> str:
    lines = []
    for raw_line in text.replace("\u00a0", " ").splitlines():
        line = raw_line.strip()
        if any(pattern.fullmatch(line) for pattern in HEADER_PATTERNS):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def normalize_text(text: str) -> str:
    text = PAGE_MARKER.sub("", text)
    text = text.replace("\x00", "").replace("Ł", "£")
    paragraphs = re.split(r"\n\s*\n", text.strip())
    cleaned: list[str] = []
    for paragraph in paragraphs:
        lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
        if lines:
            cleaned.append(" ".join(lines))
    return "\n\n".join(cleaned).strip()


def normalize_for_comparison(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


def normalize_legal_comparison(text: str) -> str:
    expanded = text.casefold()
    replacements = {
        "police and criminal evidence act": "pace",
        "criminal justice act": "cja",
        "magistrates’ courts act": "mca",
        "magistrates' courts act": "mca",
    }
    for phrase, abbreviation in replacements.items():
        expanded = expanded.replace(phrase, abbreviation)
    expanded = re.sub(r"\bof\s+(?:the\s+)?(pace|cja|mca)\b", r"\1", expanded)
    return normalize_for_comparison(expanded)


def split_answer_repetition(answer_body: str, option_text: str) -> tuple[str, bool]:
    """Remove the repeated correct option while tolerating minor mark-scheme edits."""
    if answer_body.startswith(option_text):
        return answer_body[len(option_text) :].strip(), True
    if normalize_for_comparison(answer_body) == normalize_for_comparison(option_text):
        return "", True

    option_comparison = normalize_legal_comparison(option_text)
    sentence_ends = [match.end() for match in re.finditer(r"[.!?](?=\s|$)", answer_body)]
    best: tuple[float, int] | None = None
    for end in sentence_ends[:6]:
        prefix_comparison = normalize_legal_comparison(answer_body[:end])
        if not prefix_comparison or not option_comparison:
            continue
        length_ratio = len(prefix_comparison) / len(option_comparison)
        if not 0.35 <= length_ratio <= 1.65:
            continue
        similarity = SequenceMatcher(None, prefix_comparison, option_comparison).ratio()
        if best is None or similarity > best[0]:
            best = (similarity, end)
    if best is not None and best[0] >= 0.68:
        return answer_body[best[1] :].strip(), True
    return answer_body, False


def page_text(path: Path) -> tuple[str, int]:
    reader = PdfReader(str(path))
    parts = []
    for page_number, page in enumerate(reader.pages, start=1):
        parts.append(f"<<<PAGE:{page_number}>>>\n{clean_page(page.extract_text() or '')}")
    return "\n".join(parts), len(reader.pages)


def split_marked_sections(text: str, marker: re.Pattern[str]) -> tuple[str, dict[str, str]]:
    matches = list(marker.finditer(text))
    prefix = text[: matches[0].start()] if matches else text
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections[match.group(1).upper()] = text[match.end() : end]
    return prefix, sections


def extract_source(spec: SourceSpec, bsb_root: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path = bsb_root / spec.relative_path
    text, page_count = page_text(path)
    question_matches = list(QUESTION_MARKER.finditer(text))
    if len(question_matches) != spec.expected_questions:
        raise ExtractionError(
            f"{spec.key}: expected {spec.expected_questions} question headings, found {len(question_matches)}"
        )

    records: list[dict[str, Any]] = []
    warnings: list[str] = []
    for index, question_match in enumerate(question_matches):
        number = int(question_match.group(1))
        expected_number = index + 1
        if number != expected_number:
            raise ExtractionError(f"{spec.key}: expected question {expected_number}, found {number}")
        end = question_matches[index + 1].start() if index + 1 < len(question_matches) else len(text)
        block = text[question_match.end() : end]
        preceding_pages = PAGE_MARKER.findall(text[: question_match.start()])
        start_page = int(preceding_pages[-1]) if preceding_pages else 1
        content_pages = [start_page]
        page_markers = list(PAGE_MARKER.finditer(block))
        for page_index, page_marker in enumerate(page_markers):
            page_end = page_markers[page_index + 1].start() if page_index + 1 < len(page_markers) else len(block)
            if block[page_marker.end() : page_end].strip():
                content_pages.append(int(page_marker.group(1)))
        end_page = max(content_pages)

        answer_matches = list(ANSWER_MARKER.finditer(block))
        if len(answer_matches) != 1:
            raise ExtractionError(f"{spec.key} question {number}: found {len(answer_matches)} ANSWER markers")
        answer_marker = answer_matches[0]
        pre_answer = block[: answer_marker.start()]
        post_answer = block[answer_marker.end() :]

        stem_raw, options_raw = split_marked_sections(pre_answer, OPTION_MARKER)
        if set(options_raw) != {"A", "B", "C", "D"}:
            raise ExtractionError(
                f"{spec.key} question {number}: options found were {sorted(options_raw)}"
            )
        answer_match = OPTION_MARKER.search(post_answer)
        if not answer_match:
            raise ExtractionError(f"{spec.key} question {number}: no labelled answer found")
        correct = answer_match.group(1)
        answer_body = normalize_text(post_answer[answer_match.end() :])
        option_text = normalize_text(options_raw[correct])
        remainder, answer_text_matched = split_answer_repetition(answer_body, option_text)
        if not answer_text_matched:
            warnings.append(f"Question {number}: repeated answer text differs from option {correct}")
        explanation = remainder if normalize_for_comparison(remainder) else None

        records.append(
            {
                "id": f"{spec.key}_{number:03d}",
                "subject": spec.subject,
                "topic": spec.topic,
                "subtopic": None,
                "source": spec.source,
                "year": spec.year,
                "question_number": number,
                "question": normalize_text(stem_raw),
                "options": {letter: normalize_text(options_raw[letter]) for letter in "ABCD"},
                "correct_answer": correct,
                "explanation": explanation,
                "source_file": spec.relative_path.replace("\\", "/"),
                "source_page": start_page,
                "source_page_end": end_page,
                "review_status": "unreviewed",
                "notes": None,
            }
        )

    report = {
        "source_key": spec.key,
        "source_file": spec.relative_path.replace("\\", "/"),
        "pdf_pages": page_count,
        "expected_questions": spec.expected_questions,
        "extracted_questions": len(records),
        "questions_with_explanations": sum(bool(record["explanation"]) for record in records),
        "answer_text_mismatches": len(warnings),
        "warnings": warnings,
    }
    return records, report


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract answered BSB MCQ PDFs into the app question bank.")
    parser.add_argument("--check", action="store_true", help="Validate extraction without writing files.")
    parser.add_argument("--bsb-root", type=Path, default=DEFAULT_BSB_ROOT, help="Folder containing civil/ and criminal/.")
    args = parser.parse_args()

    all_records: list[dict[str, Any]] = []
    reports: list[dict[str, Any]] = []
    records_by_question_text: dict[str, dict[str, Any]] = {}
    duplicate_questions: list[dict[str, Any]] = []
    for spec in SOURCES:
        records, report = extract_source(spec, args.bsb_root)
        unique_records: list[dict[str, Any]] = []
        for record in records:
            normalised_question = normalize_for_comparison(record["question"])
            existing = records_by_question_text.get(normalised_question)
            if existing is None:
                records_by_question_text[normalised_question] = record
                unique_records.append(record)
                all_records.append(record)
                continue
            same_options = all(
                normalize_legal_comparison(existing["options"][letter])
                == normalize_legal_comparison(record["options"][letter])
                for letter in "ABCD"
            )
            if existing["correct_answer"] != record["correct_answer"]:
                raise ExtractionError(
                    f"Conflicting duplicate question: {existing['id']} and {record['id']}"
                )
            duplicate_questions.append(
                {
                    "kept": existing["id"],
                    "skipped": record["id"],
                    "options_identical": same_options,
                }
            )
        report["imported_questions"] = len(unique_records)
        report["duplicate_questions_skipped"] = len(records) - len(unique_records)
        reports.append(report)
        if not args.check:
            write_json(
                IMPORT_DIR / f"{spec.key}.json",
                {"schema_version": "1.0", "questions": unique_records},
            )

    if len({record["id"] for record in all_records}) != len(all_records):
        raise ExtractionError("Duplicate IDs found across sources")
    combined = {"schema_version": "1.0", "questions": all_records}
    report = {
        "sources": reports,
        "total_questions": len(all_records),
        "duplicate_questions_skipped": duplicate_questions,
    }
    if not args.check:
        write_json(BANK_PATH, combined)
        write_json(REPORT_PATH, report)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ExtractionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
