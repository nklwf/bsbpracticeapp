from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
BANK_PATH = ROOT / "data" / "questions.json"
IMPORT_DIR = ROOT / "data" / "imports"
REPORT_PATH = IMPORT_DIR / "additional_criminal_report.json"


class ExtractionError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    key: str
    relative_path: str
    name: str
    year: str
    expected: int
    kind: str


SOURCES = (
    Source("criminal_mcq_200_page", r"criminal\Criminal - MCQ 200 Page.pdf", "Criminal MCQ 200 Page", "Undated", 106, "question"),
    Source("criminal_mcqs_part_2", r"criminal\Criminal - MCQs Part 2 of 2.pdf", "Criminal MCQs Part 2 of 2", "Undated", 209, "question"),
    Source("city_criminal_mock_1_2018_19", r"criminal\City law school criminal\CITY LAW SCHOOL CRIMINAL MOCK 1.pdf", "City Law School Criminal Mock 1", "2018-19", 10, "city_mock"),
    Source("city_criminal_sba_50_2018_19", r"criminal\City law school criminal\CITY LAW SCHOOL CRIMINAL SBA 50.pdf", "City Law School Criminal SBA 50", "2018-19", 50, "city_sba"),
)

PAGE = re.compile(r"<<<PAGE:(\d+)>>>")
BRACKET_OPTION = re.compile(r"\[([A-D])\]\s*", re.I)
DOT_OPTION = re.compile(r"(?:^|\s)([A-D])\.\s+", re.I)
ANSWER = re.compile(r"\bANSWER\s*(?:\[\s*([A-D])\s*\]|:\s*\[?\s*([A-D])\s*\]?)", re.I)
CORRECT_ANSWER = re.compile(r"\bCorrect answer\s*:?\s*\[?\s*([A-D])\s*\]?", re.I)
PROPOSITION_ANSWER = re.compile(r"\bANSWER\s*:?[ \t]*(?:Proposition|Option|Answer|Statement)\s+\[?([A-D])\]?\b", re.I)


def normalize(text: str) -> str:
    text = PAGE.sub("", text).replace("\u00a0", " ").replace("\x00", "")
    text = re.sub(r"(?im)^\s*Page\s+\d+\s*(?:\||of)\s*\d+.*$", "", text)
    text = re.sub(r"(?im)^\s*©\s*City, University of London.*$", "", text)
    text = re.sub(r"(?im)^\s*CRIMLIT-[^\n]*$", "", text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return re.sub(r"\s+", " ", " ".join(line for line in lines if line)).strip()


def comparable(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


def signature(question: str, options: dict[str, str]) -> str:
    return "|".join([comparable(question), *(comparable(options[letter]) for letter in "ABCD")])


def read_pages(path: Path) -> list[str]:
    return [(page.extract_text() or "") for page in PdfReader(path).pages]


def marked_text(pages: list[str]) -> str:
    return "\n".join(f"<<<PAGE:{i}>>>\n{text}" for i, text in enumerate(pages, 1))


def page_span(text: str, start: int, end: int) -> tuple[int, int]:
    before = PAGE.findall(text[:start])
    within = PAGE.findall(text[start:end])
    first = int(before[-1]) if before else 1
    last = max([first, *(int(value) for value in within)])
    return first, last


def split_options(pre_answer: str) -> tuple[str, dict[str, str]]:
    select = re.search(r"\bSelect one\s*:\s*", pre_answer, re.I)
    stem_part = pre_answer[:select.start()] if select else pre_answer
    option_part = pre_answer[select.end():] if select else pre_answer
    # Ignore bracketed labels that may occur in the stem; the last complete A-D run is the options.
    runs: list[tuple[re.Pattern[str], list[re.Match[str]]]] = []
    for marker in (BRACKET_OPTION, DOT_OPTION):
        matches = list(marker.finditer(option_part))
        for i in range(len(matches) - 3):
            run = matches[i:i + 4]
            if [m.group(1).upper() for m in run] == list("ABCD"):
                runs.append((marker, run))
    if not runs:
        raise ExtractionError("could not locate a complete A-D option run")
    marker, run = max(runs, key=lambda item: item[1][0].start())
    if not select:
        stem_part = option_part[:run[0].start()]
    options: dict[str, str] = {}
    for i, match in enumerate(run):
        option_end = run[i + 1].start() if i < 3 else len(option_part)
        options[match.group(1).upper()] = normalize(option_part[match.end():option_end])
    return normalize(stem_part), options


def locate_answer(block: str) -> tuple[re.Match[str], str]:
    matches: list[tuple[int, re.Match[str], str]] = []
    for match in ANSWER.finditer(block):
        matches.append((match.start(), match, (match.group(1) or match.group(2)).upper()))
    for match in CORRECT_ANSWER.finditer(block):
        matches.append((match.start(), match, match.group(1).upper()))
    for match in PROPOSITION_ANSWER.finditer(block):
        matches.append((match.start(), match, match.group(1).upper()))
    if not matches:
        raise ExtractionError("answer marker not found")
    _, match, letter = min(matches, key=lambda item: item[0])
    return match, letter


def make_record(source: Source, number: int, block: str, whole: str, block_start: int) -> dict[str, Any]:
    answer_match, correct = locate_answer(block)
    stem, options = split_options(block[:answer_match.start()])
    explanation = normalize(block[answer_match.end():]) or None
    start_page, end_page = page_span(whole, block_start, block_start + len(block))
    return {
        "id": f"{source.key}_{number:03d}",
        "subject": "criminal",
        "topic": "Criminal Litigation, Evidence and Sentencing",
        "subtopic": None,
        "source": source.name,
        "year": source.year,
        "question_number": number,
        "question": stem,
        "options": options,
        "correct_answer": correct,
        "explanation": explanation,
        "source_file": source.relative_path.replace("\\", "/"),
        "source_page": start_page,
        "source_page_end": end_page,
        "review_status": "unreviewed",
        "notes": None,
    }


def question_blocks(source: Source, pages: list[str]) -> tuple[str, list[tuple[int, int, int]]]:
    whole = marked_text(pages)
    if source.kind == "question":
        headings = list(re.finditer(r"\bQUESTION\s+(\d+)\b", whole, re.I))
        blocks = []
        for i, heading in enumerate(headings):
            end = headings[i + 1].start() if i + 1 < len(headings) else len(whole)
            blocks.append((int(heading.group(1)), heading.end(), end))
        return whole, blocks

    if source.kind == "city_mock":
        starts = []
        for i, page in enumerate(pages, 1):
            match = re.search(r"(?m)^\s*(\d{1,2})\.\s+", page)
            if match:
                starts.append((int(match.group(1)), whole.index(f"<<<PAGE:{i}>>>") + len(f"<<<PAGE:{i}>>>\n") + match.end()))
        return whole, [(n, pos, starts[i + 1][1] if i + 1 < len(starts) else len(whole)) for i, (n, pos) in enumerate(starts)]

    # The City SBA paper has five questions per session and resets numbering.
    starts = []
    marker = re.compile(r"(?im)(?:^\s*([1-5])\.\s+|small group session[^\n]*?\s+([1-5])\.\s+)")
    for match in marker.finditer(whole):
        starts.append(match.end())
    return whole, [(i + 1, pos, starts[i + 1] if i + 1 < len(starts) else len(whole)) for i, pos in enumerate(starts)]


def extract(source: Source, bsb_root: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    pages = read_pages(bsb_root / source.relative_path)
    whole, blocks = question_blocks(source, pages)
    if len(blocks) != source.expected:
        raise ExtractionError(f"{source.key}: expected {source.expected} question blocks, found {len(blocks)}")
    records = []
    deferred: list[tuple[int, int, int, str]] = []
    for expected, (number, start, end) in enumerate(blocks, 1):
        if source.kind != "city_sba" and number != expected:
            raise ExtractionError(f"{source.key}: expected question {expected}, found {number}")
        block = whole[start:end]
        try:
            records.append(make_record(source, expected, block, whole, start))
        except ExtractionError as exc:
            if str(exc) == "answer marker not found":
                stem, options = split_options(block)
                deferred.append((expected, start, end, signature(stem, options)))
                continue
            raise ExtractionError(f"{source.key} question {expected}: {exc}") from exc
    by_stem = {signature(record["question"], record["options"]): record for record in records}
    for number, start, end, stem_key in deferred:
        matching = by_stem.get(stem_key)
        if matching is None:
            raise ExtractionError(f"{source.key} question {number}: answer marker not found and no answered duplicate exists")
        stem, options = split_options(whole[start:end])
        first_page, last_page = page_span(whole, start, end)
        records.append({**matching, "id": f"{source.key}_{number:03d}", "question_number": number, "question": stem, "options": options, "source_page": first_page, "source_page_end": last_page, "notes": f"Answer recovered from duplicate question {matching['question_number']} in the same source."})
    records.sort(key=lambda record: record["question_number"])
    return records, {
        "source_key": source.key,
        "source_file": source.relative_path.replace("\\", "/"),
        "pdf_pages": len(pages),
        "extracted_questions": len(records),
        "questions_with_explanations": sum(bool(r["explanation"]) for r in records),
    }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bsb-root", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    bank = json.loads(BANK_PATH.read_text(encoding="utf-8"))
    existing = list(bank["questions"])
    known = {signature(q["question"], q["options"]): q for q in existing}
    reports = []
    duplicates = []
    additions = []
    for source in SOURCES:
        records, report = extract(source, args.bsb_root)
        imported = []
        for record in records:
            key = signature(record["question"], record["options"])
            earlier = known.get(key)
            if earlier:
                if earlier["correct_answer"] != record["correct_answer"]:
                    raise ExtractionError(f"conflicting duplicate answers: {earlier['id']} and {record['id']}")
                duplicates.append({"kept": earlier["id"], "skipped": record["id"]})
                continue
            known[key] = record
            imported.append(record)
            additions.append(record)
        report["imported_questions"] = len(imported)
        report["duplicate_questions_skipped"] = len(records) - len(imported)
        reports.append(report)
        if not args.check:
            write_json(IMPORT_DIR / f"{source.key}.json", {"schema_version": "1.0", "questions": imported})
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
