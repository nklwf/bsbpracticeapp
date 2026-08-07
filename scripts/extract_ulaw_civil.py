from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pdfplumber

ROOT = Path(__file__).resolve().parents[1]
BANK_PATH = ROOT / "data" / "questions.json"
IMPORT_DIR = ROOT / "data" / "imports"
REPORT_PATH = IMPORT_DIR / "ulaw_civil_report.json"


class ExtractionError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    key: str
    filename: str
    name: str
    year: str
    expected: int
    heading: str = "question"


SOURCES = (
    Source("ulaw_civil_1516_christmas_quiz", "1617_civ_revision_1516christmasquiz_ce02_answers.pdf", "ULaw Civil 2015-16 Christmas Quiz", "2015-16", 40),
    Source("ulaw_civil_1617_christmas_quiz", "1617_civ_revision_1617christmasquiz_ce02_answers.pdf", "ULaw Civil 2016-17 Christmas Quiz", "2016-17", 40),
    Source("ulaw_civil_revision_paper_1", "1617_civ_revision_paper1_ce02_answers.pdf", "ULaw Civil Revision Paper 1", "2016-17", 40),
    Source("ulaw_civil_revision_paper_2", "1617_civ_revision_paper2_ce02_answers.pdf", "ULaw Civil Revision Paper 2", "2016-17", 28),
    Source("ulaw_civil_single_best_answers", "1617_civ_revision_single_best_answer_questions_ce02_answer_paper-2.pdf", "ULaw Civil Single Best Answer Questions", "2016-17", 15),
    Source("ulaw_civil_s12_disclosure", "1617_civ_s12_ce02_disclosure_mcqs_answers.pdf", "ULaw Civil SGS 12 Disclosure MCQs", "2016-17", 9),
    Source("ulaw_civil_s13_quiz", "1617_civ_s13_ce02_quiz_answers.pdf", "ULaw Civil SGS 13 Quiz", "2016-17", 40),
    Source("ulaw_civil_s20_mcqs", "1617_civ_s20_ce02_mcq_answers.pdf", "ULaw Civil SGS 20 MCQs", "2016-17", 4, "number"),
    Source("ulaw_civil_s20_mcqs_copy", "1617_civ_s20_ce02_mcq_answers-2.pdf", "ULaw Civil SGS 20 MCQs (copy)", "2016-17", 4, "number"),
    Source("ulaw_civil_s21_mcqs", "1617_civ_s21_ce02_mcq_answers.pdf", "ULaw Civil SGS 21 MCQs", "2016-17", 9, "number"),
)

PAGE = re.compile(r"<<<PAGE:(\d+)>>>")
OPTION = re.compile(r"\[([A-F])\]\s*", re.I)
ANSWER_LETTER = re.compile(r"\bANSWER(?:\s+\d+)?\s*(?:(?::|[-–—])\s*\[?([A-F])\]?|\[([A-F])\])(?![A-Za-z])", re.I)
ANSWER_BOOLEAN = re.compile(r"\bANSWER\s*:\s*(True|False)\b", re.I)
ANSWER_START = re.compile(r"(?im)(?:^\s*ANSWER\b|\bANSWER\s*:)")
CORRECT_LINE = re.compile(r"\[([A-F])\]\s*(?:is\s+)?Correct\b", re.I)


def normalize(text: str) -> str:
    text = PAGE.sub("", text).replace("\u00a0", " ").replace("\x00", "")
    text = re.sub(r"(?im)^.*©\s*The University of Law Limited\s*2016-2017.*$", "", text)
    text = re.sub(r"(?im)^\s*1617_civ_[^\n]*$", "", text)
    text = re.sub(r"(?im)^\s*\d+\s*$", "", text)
    return re.sub(r"\s+", " ", text).strip()


def comparable(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


def signature(question: str, options: dict[str, str]) -> str:
    return "|".join([comparable(question), *(f"{key}:{comparable(value)}" for key, value in options.items())])


def read_pages(path: Path) -> list[str]:
    with pdfplumber.open(path) as pdf:
        return [(page.extract_text() or "") for page in pdf.pages]


def marked_text(pages: list[str]) -> str:
    return "\n".join(f"<<<PAGE:{number}>>>\n{text}" for number, text in enumerate(pages, 1))


def page_span(text: str, start: int, end: int) -> tuple[int, int]:
    before = PAGE.findall(text[:start])
    within = PAGE.findall(text[start:end])
    first = int(before[-1]) if before else 1
    return first, max([first, *(int(value) for value in within)])


def blocks(source: Source, pages: list[str]) -> tuple[str, list[tuple[int, int, int]]]:
    whole = marked_text(pages)
    if source.heading == "question":
        matches = list(re.finditer(r"\bQUESTION\s+(\d+)\b", whole, re.I))
    else:
        matches = list(re.finditer(r"(?m)^\s*(\d{1,2})\.\s+", whole))
    result = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(whole)
        result.append((int(match.group(1)), match.end(), end))
    return whole, result


def split_options(pre_answer: str) -> tuple[str, dict[str, str]]:
    # One source drops the opening bracket from a line-start option ("D]").
    pre_answer = re.sub(r"(?m)^\s*([A-F])\]\s*", r"[\1] ", pre_answer)
    matches = list(OPTION.finditer(pre_answer))
    runs: list[list[re.Match[str]]] = []
    for start in range(len(matches)):
        if matches[start].group(1).upper() != "A":
            continue
        run = [matches[start]]
        for match in matches[start + 1:]:
            expected = chr(ord("A") + len(run))
            if match.group(1).upper() != expected:
                break
            run.append(match)
        if len(run) >= 2:
            runs.append(run)
    if not runs:
        raise ExtractionError("could not locate a sequential option run")
    run = max(runs, key=lambda value: (len(value), value[0].start()))
    stem = normalize(pre_answer[:run[0].start()])
    options = {}
    for index, match in enumerate(run):
        end = run[index + 1].start() if index + 1 < len(run) else len(pre_answer)
        options[match.group(1).upper()] = normalize(pre_answer[match.end():end])
    return stem, options


def parse_block(source: Source, number: int, block: str, whole: str, start: int) -> tuple[dict[str, Any] | None, str | None]:
    answer_start = ANSWER_START.search(block)
    letter = ANSWER_LETTER.search(block)
    boolean = ANSWER_BOOLEAN.search(block)
    inferred = CORRECT_LINE.search(block)
    if not answer_start and not inferred:
        raise ExtractionError("answer marker not found")
    if not answer_start:
        answer_start = inferred
    assert answer_start is not None
    pre_answer = block[:answer_start.start()]
    if boolean and (not letter or boolean.start() < letter.start()):
        return None, "true/false question intentionally excluded"
    else:
        letter_tail = block[letter.end():letter.end() + 20] if letter else ""
        if not letter or ("\n" in letter.group(0) and re.match(r"\s*(?:is\s+)?Incorrect\b", letter_tail, re.I)):
            correct_line = CORRECT_LINE.search(block, answer_start.end())
            if correct_line:
                letter = correct_line
            else:
                answer_text = normalize(block[answer_start.start():answer_start.start() + 160])
                return None, f"unsupported answer format: {answer_text}"
        question, options = split_options(pre_answer)
        correct = (letter.group(1) or (letter.group(2) if letter.lastindex and letter.lastindex >= 2 else None)).upper()
        marker_end = letter.end()
        declaration_tail = block[letter.end():letter.end() + 40]
        tail = normalize(block[letter.start():letter.start() + 160])
        if re.match(r"\s*(?:,|and)\s*\[[A-F]\]", declaration_tail, re.I) or "all answers are correct" in tail.casefold():
            return None, f"unsupported multiple-answer format: {tail}"
        if set(options) != set("ABCD"):
            return None, f"non-four-option question intentionally excluded ({len(options)} options)"
    explanation = normalize(block[marker_end:]) or None
    first_page, last_page = page_span(whole, start, start + len(block))
    record = {
        "id": f"{source.key}_{number:03d}",
        "subject": "civil",
        "topic": "Civil Litigation and Evidence",
        "subtopic": None,
        "source": source.name,
        "year": source.year,
        "question_number": number,
        "question": question,
        "options": options,
        "correct_answer": correct,
        "explanation": explanation,
        "source_file": f"civil/ULaw civil/{source.filename}",
        "source_page": first_page,
        "source_page_end": last_page,
        "review_status": "unreviewed",
        "notes": None,
    }
    return record, None


def extract(source: Source, bsb_root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    path = bsb_root / "civil" / "ULaw civil" / source.filename
    pages = read_pages(path)
    whole, found = blocks(source, pages)
    if len(found) != source.expected:
        raise ExtractionError(f"{source.key}: expected {source.expected} questions, found {len(found)}")
    records = []
    skipped = []
    for expected, (number, start, end) in enumerate(found, 1):
        if number != expected:
            raise ExtractionError(f"{source.key}: expected question {expected}, found {number}")
        try:
            record, reason = parse_block(source, number, whole[start:end], whole, start)
        except ExtractionError as exc:
            raise ExtractionError(f"{source.key} question {number}: {exc}") from exc
        if record is None:
            skipped.append({"question_number": number, "reason": reason})
        else:
            records.append(record)
    return records, skipped, len(pages)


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
    additions = []
    duplicates = []
    reports = []
    for source in SOURCES:
        records, incompatible, page_count = extract(source, args.bsb_root)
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
        report = {
            "source_key": source.key,
            "source_file": f"civil/ULaw civil/{source.filename}",
            "pdf_pages": page_count,
            "questions_found": source.expected,
            "single_answer_questions": len(records),
            "incompatible_questions_skipped": incompatible,
            "imported_questions": len(imported),
            "duplicate_questions_skipped": len(records) - len(imported),
        }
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
