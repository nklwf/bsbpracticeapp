from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader

try:
    from scripts.extract_answered_pdfs import normalize_for_comparison, normalize_text
except ModuleNotFoundError:
    from extract_answered_pdfs import normalize_for_comparison, normalize_text


ROOT = Path(__file__).resolve().parents[1]
BANK_PATH = ROOT / "data" / "questions.json"
IMPORT_DIR = ROOT / "data" / "imports"
REPORT_PATH = IMPORT_DIR / "civil_answered_sgs_report.json"
BASE = Path("civil") / "Civil Q_A" / "w answers"

QUESTION = re.compile(r"(?im)^\s*Question\s+(\d+)\s*:?[ \t]*$")
OPTION = re.compile(r"(?im)^\s*\[\s*([A-D])\s*[\]}]\s*")
PAGE = re.compile(r"<<<PAGE:(\d+)>>>")
EXPLICIT_ANSWER = re.compile(
    r"(?i)\b(?:the\s+)?CORR\s*E\s*C\s*T\s+(?:A\s*N\s*S\s*W\s*E\s*R|option|response)\b"
    r"|\bRIGHT\s+A\s*N\s*S\s*W\s*E\s*R\b|\bBEST\s+A\s*N\s*S\s*W\s*E\s*R\b"
)
LEADING_STATUS = re.compile(
    r"(?i)^\s*\[+\s*(?:(?:\[[A-D]\]\s+is\s+)?CORR\s*E\s*C\s*T\b|BEST\s+ADVICE\b)"
)
POSITIVE_STATUS = re.compile(r"(?i)(?<!in)\b(?:is|are)\s+CORR\s*E\s*C\s*T\b")
POSITIVE_ADVICE = re.compile(r"(?i)\bBEST\s+ADVICE\b")
NEGATIVE_ADVICE = re.compile(r"(?i)\bnot\s+(?:be\s+)?(?:the\s+)?BEST\s+ADVICE\b")
NEGATIVE_ANSWER = re.compile(r"(?i)\bnot\s+(?:the\s+)?(?:CORRECT|BEST|RIGHT)\s+(?:answer|option|response)\b")
MARKED_LABEL = re.compile(
    r"(?i)(?:answer\s*)?\[([A-D])\]\s+is\s+(?:the\s+)?(?:CORR\s*E\s*C\s*T|BEST)\b"
    r"|\b(?:CORR\s*E\s*C\s*T|BEST)\s+(?:answer|advice)\s+is\s+\[([A-D])\]"
)
HEADER = re.compile(r"(?im)^\s*.*(?:SGS\s+\d+\s+MCQ\s+ANSWERS|Law School\s+SGS\s+\d+|SGS\s+\d+\s+Law School).*\s*$")


class ExtractionError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    key: str
    filename: str
    sgs: int
    expected: int = 10
    year: str = "2019-21"

    @property
    def source(self) -> str:
        return f"City Law School Civil SGS {self.sgs}"

    @property
    def subtopic(self) -> str:
        return f"SGS {self.sgs}"


SOURCES = (
    Source("city_civil_sgs01", "SGS 1 MCQ answers 2019-20 and 19-21.pdf", 1),
    Source("city_civil_sgs02", "CivL-SGS 2 MCQ Answers FT BPTC 19-20 and PT 19-21.pdf", 2),
    Source("city_civil_sgs04", "yOjBov-Civil-SGS 4 MCQ Answers 2019-20 and 2019-21.pdf", 4),
    Source("city_civil_sgs05", "2IpB6Y-Civil SGS 5 MCQ answers FT 19-20  PT 19-21.pdf", 5),
    Source("city_civil_sgs06", "OMmq2v-Civil-SGS 6 MCQ answers 19-20 and 19-21.pdf", 6),
    Source("city_civil_sgs07", "5XSpuM-CivL-SGS 7 MCQ answers 19-20 and 19-21.pdf", 7),
    Source("city_civil_sgs08", "xiY5eo-CivL-SGS 8 MCQ Answers 2019-20 and 2019-21.pdf", 8),
    Source("city_civil_sgs09", "Ceaf4Y-Civil-SGS 9 MCQ Answers 19-20 and 19-21.pdf", 9),
    Source("city_civil_sgs10", "XXks7D-CivL-SGS 10 MCQ Written Answers 2019-2020 and 2019-2021.pdf", 10),
    Source("city_civil_sgs11", "CivL-SGS 11 MCQs Answers 19-20 and 19-21.pdf", 11),
    Source("city_civil_sgs12", "CivL-SGS 12 Ft 19-20 and 19-21 MCQ answers.pdf", 12),
    Source("city_civil_sgs13", "CivL-SGS 13 FT 19-20 Civil MCQ Answers.pdf", 13, year="2019-20"),
    Source("city_civil_sgs14", "CivL-SGS 14 MCQ answers 2019-20.pdf", 14, year="2019-20"),
    Source("city_civil_sgs15", "Civil SGS 15 MCQ Answers FT 19-20.pdf", 15, year="2019-20"),
    Source("city_civil_sgs16", "CivL-SGS 16 MCQ answers FT 2019-20 and PT 19 21.pdf", 16, 12),
    Source("city_civil_sgs17", "Civil-SGS 17 MCQ answers FT BPTC 19-20_1.pdf", 17, year="2019-20"),
    Source("city_civil_sgs18", "CivL-SGS 18 MCQ Answers 19-20.pdf", 18, year="2019-20"),
    Source("city_civil_sgs19", "CivL-SGS 19 MCQ Answers FT BPTC 19-20.pdf", 19, 11, "2019-20"),
)


def clean(text: str) -> str:
    text = PAGE.sub("", text)
    text = HEADER.sub("", text)
    text = text.replace("\u00a0", " ").replace("\x00", "").replace("Ł", "£")
    text = re.sub(r"(?im)^\s*(?:Please\s+select\s+ONE\s+of\s+the\s+following|MULTIPLE\s+CHOICE\s+(?:QUESTION\s+)?ANSWERS|Bar\s+Professional|Training\s+Course)\s*:?[ \t]*$", "", text)
    return normalize_text(text)


def split_option(raw: str) -> tuple[str, str]:
    # Answer commentary is consistently bracketed, while the answer choice itself is not.
    marker = re.search(r"\s*\[", raw)
    if marker:
        return clean(raw[:marker.start()]), clean(raw[marker.start():])
    return clean(raw), ""


def option_run(block: str) -> list[re.Match[str]]:
    matches = list(OPTION.finditer(block))
    run: list[re.Match[str]] = []
    cursor = 0
    for letter in "ABCD":
        match = next(
            (candidate for candidate in matches if candidate.start() >= cursor and candidate.group(1).upper() == letter),
            None,
        )
        if match is None:
            break
        run.append(match)
        cursor = match.end()
    if len(run) == 4:
        return run
    raise ExtractionError("could not locate a complete A-D option run")


def parse_block(block: str) -> tuple[str, dict[str, str], str, str]:
    run = option_run(block)
    options: dict[str, str] = {}
    commentary: dict[str, str] = {}
    for index, match in enumerate(run):
        end = run[index + 1].start() if index < 3 else len(block)
        options["ABCD"[index]], commentary["ABCD"[index]] = split_option(block[match.end():end])
    if any(not options[letter] for letter in "ABCD"):
        raise ExtractionError("one or more answer choices were empty")
    labels = {
        next(group for group in match.groups() if group).upper()
        for text in commentary.values()
        for match in MARKED_LABEL.finditer(text)
    }
    candidates = sorted(labels)
    if len(candidates) != 1:
        candidates = [
            letter for letter in "ABCD"
            if EXPLICIT_ANSWER.search(commentary[letter]) and not NEGATIVE_ANSWER.search(commentary[letter])
        ]
    if len(candidates) != 1:
        candidates = [letter for letter in "ABCD" if LEADING_STATUS.search(commentary[letter])]
    if len(candidates) != 1:
        candidates = [letter for letter in "ABCD" if POSITIVE_STATUS.search(commentary[letter])]
    if len(candidates) != 1:
        candidates = [
            letter for letter in "ABCD"
            if POSITIVE_ADVICE.search(commentary[letter]) and not NEGATIVE_ADVICE.search(commentary[letter])
        ]
    if len(candidates) != 1:
        # A small number of layouts place the rationale directly after the option
        # without a leading bracket; inspect the entire raw segment as a fallback.
        candidates = []
        for index, match in enumerate(run):
            end = run[index + 1].start() if index < 3 else len(block)
            if EXPLICIT_ANSWER.search(block[match.end():end]):
                candidates.append("ABCD"[index])
    if len(candidates) != 1:
        raise ExtractionError(f"could not identify exactly one marked answer (found {candidates})")
    explanation = "\n\n".join(f"[{letter}] {commentary[letter]}" for letter in "ABCD" if commentary[letter])
    return clean(block[:run[0].start()]), options, candidates[0], explanation


def extract(source: Source, bsb_root: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path = bsb_root / BASE / source.filename
    reader = PdfReader(str(path))
    whole = "\n".join(f"<<<PAGE:{number}>>>\n{page.extract_text() or ''}" for number, page in enumerate(reader.pages, 1))
    headings = list(QUESTION.finditer(whole))
    if len(headings) != source.expected:
        raise ExtractionError(f"{source.key}: expected {source.expected} questions, found {len(headings)}")
    records: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for index, heading in enumerate(headings):
        number = int(heading.group(1))
        if number != index + 1:
            raise ExtractionError(f"{source.key}: expected question {index + 1}, found {number}")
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
            "id": f"{source.key}_{number:03d}", "subject": "civil",
            "topic": "Civil Litigation and Evidence", "subtopic": source.subtopic,
            "source": source.source, "year": source.year, "question_number": number,
            "question": question, "options": options, "correct_answer": correct,
            "explanation": explanation or None, "source_file": (BASE / source.filename).as_posix(),
            "source_page": start_page, "source_page_end": max([start_page, *inside_pages]),
            "review_status": "unreviewed", "notes": None,
        })
    return records, {
        "source_key": source.key, "source_file": (BASE / source.filename).as_posix(),
        "source": source.source, "year": source.year, "pdf_pages": len(reader.pages),
        "questions_found": len(headings), "extracted_questions": len(records),
        "questions_skipped": skipped, "questions_with_explanations": sum(bool(x["explanation"]) for x in records),
    }


def signature(record: dict[str, Any]) -> str:
    values = [record["question"], *(record["options"][letter] for letter in "ABCD")]
    return "|".join(normalize_for_comparison(value) for value in values)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract answered City Law School civil SGS PDFs.")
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
        if report["questions_skipped"]:
            raise ExtractionError(f"{source.key}: questions skipped: {report['questions_skipped']}")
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

    files = sorted((args.bsb_root / BASE).glob("*.pdf"))
    hashes: dict[str, list[str]] = {}
    for path in files:
        hashes.setdefault(hashlib.sha256(path.read_bytes()).hexdigest(), []).append(path.name)
    result = {
        "sources": reports, "source_questions": sum(source.expected for source in SOURCES),
        "starting_questions": len(bank["questions"]), "added_questions": len(additions),
        "duplicate_questions_skipped": len(duplicates), "final_questions": len(combined),
        "duplicates": duplicates, "duplicate_source_files": [names for names in hashes.values() if len(names) > 1],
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
