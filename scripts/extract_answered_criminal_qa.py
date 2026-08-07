from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pdfplumber

try:
    from scripts.extract_answered_pdfs import normalize_for_comparison, normalize_text
except ModuleNotFoundError:
    from extract_answered_pdfs import normalize_for_comparison, normalize_text


ROOT = Path(__file__).resolve().parents[1]
BANK_PATH = ROOT / "data" / "questions.json"
IMPORT_DIR = ROOT / "data" / "imports"
REPORT_PATH = IMPORT_DIR / "answered_criminal_qa_report.json"
BASE = Path("criminal") / "Criminal Q_A" / "w answers"

QUESTION = re.compile(r"(?im)^\s*(?:Answer(?:\s+to)?\s+)?(?:Question|MCQ)\s*:?[ \t]*(\d+)\s*:?[ \t]*$")
OPTION = re.compile(r"(?im)^\s*\[?\s*([A-Da-d])\s*[\]}]\s*")
ANSWER_LINE = re.compile(r"(?im)^\s*ANSWER\s*:?[ \t]*$")
PAGE_FOOTER = re.compile(r"(?im)^\s*(?:Law School\s+Page\s+\d+|Page\s+\d+\s*(?:\||of)\s*\d+|\d+\s+Law School)\s*$")
CORRECT = re.compile(r"(?i)(?<!IN)\bCORRECT\b|\bSINGLE\s+BEST\s+ANSWER\b")
STATUS = re.compile(
    r"(?is)(?:(?:\[\s*)?(?:INCORRECT|CORRECT)(?:\s*\]|\s+[A-Za-z]|\s*[.,(:;\-–])"
    r"|\bIs\s+the\s+SINGLE\s+BEST\s+ANSWER\b|\bThis\s+is\s+the\s+BEST\b)"
)


class ExtractionError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    key: str
    filename: str
    subtopic: str
    source: str
    year: str = "2019-20"


SOURCES = (
    Source("criminal_qa_hearsay_2", "Answers to Hearsay MCQs 2.pdf", "Hearsay", "Hearsay MCQs 2", "Undated"),
    Source("criminal_qa_sgs01_police", "QA SGS 1 Police Powers, Prosecution and Procedure.pdf", "Police Powers and Preliminaries to Prosecution", "BPTC Criminal Litigation SGS 1"),
    Source("criminal_qa_sgs13_identification", "QA SGS 13 Identification.pdf", "Identification Evidence", "BPTC Criminal Litigation SGS 13"),
    Source("criminal_qa_sgs10_appeals", "SGS 10 MCQS and SBAQS Answers.pdf", "Appeals", "BPTC Criminal Litigation SGS 10"),
    Source("criminal_qa_sgs11_youth", "SGS 11 - Youth Court Practice Questions and Solutions.pdf", "Youth Court", "BPTC Criminal Litigation SGS 11"),
    Source("criminal_qa_sgs14_confessions", "SGS 14 Practice Questions and Solutions.pdf", "Confessions", "BPTC Criminal Litigation SGS 14"),
    Source("criminal_qa_sgs16_character", "SGS 16 Character Practice Questions and solutions HS.pdf", "Character", "BPTC Criminal Litigation SGS 16"),
    Source("criminal_qa_sgs18", "SGS 18 MCQ - Answers.pdf", "Criminal Litigation and Evidence", "BPTC Criminal Litigation SGS 18"),
    Source("criminal_qa_sgs02_first_hearings", "SGS 2 First Hearings QAs.pdf", "First Appearances", "BPTC Criminal Litigation SGS 2"),
    Source("criminal_qa_sgs05_disclosure", "SGS 5 MCQs and SBAQs with Answers.pdf", "Disclosure and Considering Evidence", "BPTC Criminal Litigation SGS 5"),
    Source("criminal_qa_sgs06_pre_trial", "SGS 6 MCQ Questions and Answers.pdf", "Pre-trial Matters", "BPTC Criminal Litigation SGS 6"),
    Source("criminal_qa_sgs07_trial", "SGS 7 MCQ Questions and Answers.pdf", "Trial", "BPTC Criminal Litigation SGS 7"),
    Source("criminal_qa_sgs08_sentencing_principles", "SGS 8 19-20 Answers to Practice Questions.pdf", "Sentencing", "BPTC Criminal Litigation SGS 8"),
    Source("criminal_qa_sgs09_sentencing", "SGS 9 19-20 Solutions to Practice Questions.pdf", "Sentencing", "BPTC Criminal Litigation SGS 9"),
    Source("criminal_qa_sgs15_silence", "SGS15 Silence Practice Questions And Solutions.pdf", "Inferences from Silence", "BPTC Criminal Litigation SGS 15"),
)

# These layouts state the answer in free prose rather than a consistent answer marker.
# Each override was checked against the rendered source page.
ANSWER_OVERRIDES = {
    ("criminal_qa_sgs10_appeals", 9): "C",
    ("criminal_qa_sgs01_police", 5): "D",
    ("criminal_qa_sgs01_police", 8): "D",
    ("criminal_qa_sgs01_police", 9): "C",
    ("criminal_qa_sgs11_youth", 2): "C",
    ("criminal_qa_sgs11_youth", 8): "B",
    ("criminal_qa_sgs14_confessions", 5): "D",
    ("criminal_qa_sgs14_confessions", 9): "D",
    ("criminal_qa_sgs16_character", 3): "B",
    ("criminal_qa_sgs16_character", 4): "C",
    ("criminal_qa_sgs16_character", 5): "C",
    ("criminal_qa_sgs16_character", 6): "D",
    ("criminal_qa_sgs16_character", 7): "D",
    ("criminal_qa_sgs16_character", 8): "D",
    ("criminal_qa_sgs16_character", 9): "C",
    ("criminal_qa_sgs16_character", 10): "A",
    ("criminal_qa_sgs06_pre_trial", 6): "C",
    ("criminal_qa_sgs07_trial", 4): "A",
}

DUPLICATE_OVERRIDES = {
    "criminal_qa_sgs01_police_008": "criminal_topical_police_powers_010",
}


def clean(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\x00", "").replace("Ł", "£")
    text = re.sub(r"<<<PAGE:\d+>>>", "", text)
    text = PAGE_FOOTER.sub("", text)
    text = re.sub(r"(?im)^\s*BPTC[^\n]*(?:SGS|Practice Questions|Answers)[^\n]*$", "", text)
    return normalize_text(text)


def signature(record: dict[str, Any]) -> str:
    fields = [record["question"], *(record["options"][letter] for letter in "ABCD")]
    return "|".join(normalize_for_comparison(value) for value in fields)


def split_status(text: str) -> tuple[str, str]:
    markers = [STATUS.search(text)]
    markers.append(re.search(
        r"(?is)\s*[\[(](?=(?:This|Whilst|While|Although|Yes|As\s+above|s\.\s*\d|Leave|The\s+circumstances|The\s+prosecution|Also|Hanson|It\s+might)\b)",
        text,
    ))
    markers.append(re.search(r"(?is)\s+[A-D]\s+is\s+(?:NOT|the\s+)", text))
    marker = min((item for item in markers if item), key=lambda item: item.start(), default=None)
    if marker is None:
        return clean(text), ""
    return clean(text[:marker.start()]), clean(text[marker.start():])


def annotation_status(text: str) -> str | None:
    """Return the mark-scheme status, preferring explicit '... answer' wording."""
    answer_wording = re.search(r"(?i)(?:therefore\s+the|is\s+the)\s+(INCORRECT|CORRECT)\s+answer", text)
    if answer_wording:
        return answer_wording.group(1).upper()
    leading = re.match(r"(?is)^\s*\[?\s*(INCORRECT|CORRECT)\b", text)
    if leading:
        return leading.group(1).upper()
    wrong = re.search(r"(?i)\bWRONG\b", text)
    correct = CORRECT.search(text)
    if wrong and not correct:
        return "INCORRECT"
    if correct and "INCORRECT" not in text.upper():
        return "CORRECT"
    return None


def singleton_marked_answer(marked: dict[str, str]) -> str | None:
    statuses = {letter: annotation_status(text) for letter, text in marked.items()}
    for status in ("CORRECT", "INCORRECT"):
        letters = [letter for letter, value in statuses.items() if value == status]
        opposite = [letter for letter, value in statuses.items() if value and value != status]
        if len(letters) == 1 and (opposite or len([v for v in statuses.values() if v]) == 1):
            return letters[0]
    return None


def locate_option_run(block: str) -> tuple[list[re.Match[str]], int]:
    matches = list(OPTION.finditer(block))
    for index in range(len(matches) - 3):
        run = matches[index:index + 4]
        if [match.group(1).upper() for match in run] == list("ABCD"):
            return run, index
    raise ExtractionError("could not locate a complete A-D option run")


def parse_block(block: str, forced_answer: str | None = None) -> tuple[str, dict[str, str], str, str]:
    run, run_index = locate_option_run(block)
    all_matches = list(OPTION.finditer(block))
    later = all_matches[run_index + 4:]
    answer_line = ANSWER_LINE.search(block, run[-1].end())
    boundaries = [match.start() for match in later]
    if answer_line:
        boundaries.append(answer_line.start())
    post_start = min(boundaries) if boundaries else len(block)

    options: dict[str, str] = {}
    annotations: dict[str, str] = {}
    for index, match in enumerate(run):
        end = run[index + 1].start() if index < 3 else post_start
        options["ABCD"[index]], annotations["ABCD"[index]] = split_status(block[match.end():end])
    if any(not options[letter] for letter in "ABCD"):
        raise ExtractionError("one or more answer choices were empty")

    post = block[post_start:]
    answer = forced_answer or singleton_marked_answer(annotations)
    if not answer:
        explicit = (
            r"(?i)\[\s*([A-D])\s*[\]}]\s*(?:is\s+)?(?:the\s+)?correct\b",
            r"(?i)(?:correct\s+answer\s+is|therefore\s+the\s+correct\s+answer\s+is)\s*\[?\s*([A-D])",
            r"(?i)\[\s*([A-D])\s*[\]}]\s*To\s+[^\n.]+\s+is\s+the\s+single\s+best\s+answer",
        )
        for pattern in explicit:
            found = re.search(pattern, post)
            if found:
                answer = found.group(1).upper()
                break
    if not answer and later:
        repeated: dict[str, str] = {}
        for index, match in enumerate(later):
            end = later[index + 1].start() if index + 1 < len(later) else len(block)
            repeated[match.group(1).upper()] = clean(block[match.end():end])
        answer = singleton_marked_answer(repeated)
        if not answer and len(repeated) == 1:
            answer = next(iter(repeated))
    if not answer:
        raise ExtractionError("could not identify exactly one marked answer")
    correct = answer

    explanation_parts = [annotations[correct], clean(post)]
    explanation = "\n\n".join(part for part in explanation_parts if part)
    return clean(block[:run[0].start()]), options, correct, explanation


def extract(source: Source, bsb_root: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path = bsb_root / BASE / source.filename
    with pdfplumber.open(path) as pdf:
        pages = [page.extract_text() or "" for page in pdf.pages]
    whole = "\n".join(f"<<<PAGE:{number}>>>\n{text}" for number, text in enumerate(pages, 1))
    headings = list(QUESTION.finditer(whole))
    records: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for index, heading in enumerate(headings):
        number = int(heading.group(1))
        end = headings[index + 1].start() if index + 1 < len(headings) else len(whole)
        block = whole[heading.end():end]
        try:
            question, options, correct, explanation = parse_block(
                block, ANSWER_OVERRIDES.get((source.key, number))
            )
        except ExtractionError as exc:
            skipped.append({"question_number": number, "reason": str(exc)})
            continue
        page_numbers = [int(value) for value in re.findall(r"<<<PAGE:(\d+)>>>", whole[:heading.start()])]
        start_page = page_numbers[-1] if page_numbers else 1
        inside_pages = [int(value) for value in re.findall(r"<<<PAGE:(\d+)>>>", block)]
        records.append({
            "id": f"{source.key}_{number:03d}", "subject": "criminal",
            "topic": "Criminal Litigation, Evidence and Sentencing", "subtopic": source.subtopic,
            "source": source.source, "year": source.year, "question_number": number,
            "question": question, "options": options, "correct_answer": correct,
            "explanation": explanation or None, "source_file": (BASE / source.filename).as_posix(),
            "source_page": start_page, "source_page_end": max([start_page, *inside_pages]),
            "review_status": "unreviewed", "notes": None,
        })
    return records, {
        "source_key": source.key, "source_file": (BASE / source.filename).as_posix(),
        "subtopic": source.subtopic, "pages": len(pages), "questions_found": len(headings),
        "extracted_questions": len(records), "questions_skipped": skipped,
    }


def combine_subtopics(current: str | None, incoming: str) -> str:
    values = [value.strip() for value in (current or "").split(";") if value.strip()]
    if incoming not in values:
        values.append(incoming)
    return "; ".join(values)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract answered criminal SGS PDFs.")
    parser.add_argument("--bsb-root", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    bank = json.loads(BANK_PATH.read_text(encoding="utf-8"))
    combined = list(bank["questions"])
    known = {signature(record): record for record in combined}
    known_by_id = {record["id"]: record for record in combined}
    known_by_stem: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for record in combined:
        known_by_stem.setdefault(
            (record.get("subtopic") or "", normalize_for_comparison(record["question"])), []
        ).append(record)
    additions: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    enriched: list[dict[str, Any]] = []
    reports: list[dict[str, Any]] = []
    for source in SOURCES:
        records, report = extract(source, args.bsb_root)
        imported = []
        for record in records:
            previous = known_by_id.get(DUPLICATE_OVERRIDES.get(record["id"], ""))
            if previous is None:
                previous = known.get(signature(record))
            stem_key = (record.get("subtopic") or "", normalize_for_comparison(record["question"]))
            stem_matches = known_by_stem.get(stem_key, [])
            if previous is None and len(stem_key[1]) >= 60 and len(stem_matches) == 1:
                candidate = stem_matches[0]
                if candidate["correct_answer"] == record["correct_answer"]:
                    previous = candidate
            if previous:
                if record["id"] not in DUPLICATE_OVERRIDES and previous["correct_answer"] != record["correct_answer"]:
                    raise ExtractionError(f"conflicting duplicate answers: {previous['id']} and {record['id']}")
                old_subtopic = previous.get("subtopic")
                new_subtopic = combine_subtopics(old_subtopic, source.subtopic)
                if new_subtopic != old_subtopic:
                    previous["subtopic"] = new_subtopic
                    enriched.append({"id": previous["id"], "added_subtopic": source.subtopic})
                duplicates.append({"kept": previous["id"], "skipped": record["id"]})
                continue
            known[signature(record)] = record
            known_by_id[record["id"]] = record
            known_by_stem.setdefault(stem_key, []).append(record)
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
    duplicate_files = [names for names in hashes.values() if len(names) > 1]
    result = {
        "sources": reports, "starting_questions": len(bank["questions"]),
        "added_questions": len(additions), "existing_questions_enriched": len(enriched),
        "final_questions": len(combined), "duplicates": duplicates, "enriched": enriched,
        "duplicate_source_files": duplicate_files,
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
