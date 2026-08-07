from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from difflib import SequenceMatcher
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
REPORT_PATH = IMPORT_DIR / "topical_criminal_report.json"
BASE = Path("criminal") / "Criminal - By TOPIC MCQs"


class ExtractionError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    key: str
    relative_path: str
    subtopic: str
    expected: int


SOURCES = (
    Source("criminal_topical_appeals", r"Appeals MCQs\Appeals.pdf", "Appeals", 28),
    Source("criminal_topical_bail", r"Bail MCQs\Bail.pdf", "Bail", 29),
    Source("criminal_topical_character", r"CHARACTER MCQs\Character.pdf", "Character", 21),
    Source("criminal_topical_confessions", r"CONFESSIONS MCQs\Confessions.pdf", "Confessions", 20),
    Source("criminal_topical_disclosure", r"Disclosure and Considering Evidence MCQs\Disclosure and Considering Evidence.pdf", "Disclosure and Considering Evidence", 14),
    Source("criminal_topical_evidential_concepts", r"EVIDENTIAL CONCEPTS MCQs\EVIDENTIAL CONCEPTS.pdf", "Evidential Concepts", 31),
    Source("criminal_topical_hearsay", r"HEARSAY MCQs\Hearsay.pdf", "Hearsay", 34),
    Source("criminal_topical_identification", r"IDENTIFICATION EVIDENCE  MCQs\IDENTIFICATION EVIDENCE.pdf", "Identification Evidence", 20),
    Source("criminal_topical_inferences_silence", r"INFERENCES FROM SILENCE  MCQs\INFERENCES FROM SILENCE.pdf", "Inferences from Silence", 14),
    Source("criminal_topical_first_appearances", r"MCQs\FIRST APPEARANCES.pdf", "First Appearances", 26),
    Source("criminal_topical_police_powers", r"Police Power and Preliminaries to prosecution MCQs\Police Power and Preliminaries to prosecution.pdf", "Police Powers and Preliminaries to Prosecution", 26),
    Source("criminal_topical_pre_trial", r"Pre-trial Matters MCQs\Pre-trial Matters MCQs.pdf", "Pre-trial Matters", 24),
    Source("criminal_topical_sentencing", r"SENTENCING  MCQs\SENTENCING.pdf", "Sentencing", 28),
    Source("criminal_topical_trial", r"TRIAL MCQs\TRIAL.pdf", "Trial", 30),
    Source("criminal_topical_youth_court", r"Youth Court MCQs\Youth Court.pdf", "Youth Court", 30),
)

QUESTION = re.compile(r"(?im)^\s*Question\s+(\d+)\s*$")
OPTION = re.compile(r"(?m)^\s*\[\s*([A-D])[\]}]?\s*")
PAGE_FOOTER = re.compile(r"(?im)^\s*Page\s+\d+\s*(?:\||of)\s*\d+\s*$")


def clean(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\x00", "")
    text = PAGE_FOOTER.sub("", text)
    text = re.sub(r"(?im)^\s*MULTIPLE CHOICE QUESTIONS ANSWERS\s*$", "", text)
    text = re.sub(r"(?im)^\s*Bar Professional\s*$", "", text)
    return normalize_text(text)


def signature(record: dict[str, Any]) -> str:
    return "|".join(normalize_for_comparison(value) for value in [record["question"], *(record["options"][letter] for letter in "ABCD")])


def split_options(block: str) -> tuple[str, dict[str, str], str]:
    matches = list(OPTION.finditer(block))
    runs = []
    for index in range(len(matches) - 3):
        run = matches[index:index + 4]
        labels = [match.group(1) for match in run]
        if labels in (list("ABCD"), list("ABCC"), list("ABBC")):
            runs.append((run, list("ABCD")))
    if not runs:
        raise ExtractionError("could not locate a complete A-D option run")
    run, option_labels = runs[0]
    # The answer commentary starts at the first labelled item after option D.
    following = [match.start() for match in matches if match.start() > run[-1].start()]
    answer_boundary = re.search(
        r"(?im)^\s*(?:ANSWER\b|\[?CORRECT\b|[A-D]\s+is\b)",
        block[run[-1].end():],
    )
    boundary_positions = list(following)
    if answer_boundary:
        boundary_positions.append(run[-1].end() + answer_boundary.start())
    post_start = min(boundary_positions) if boundary_positions else len(block)
    options = {}
    for index, match in enumerate(run):
        end = run[index + 1].start() if index < 3 else post_start
        options[option_labels[index]] = clean(block[match.end():end])
    return clean(block[:run[0].start()]), options, block[post_start:]


def correct_answer(block: str, post_options: str) -> str:
    explicit_patterns = (
        r"(?i)\bANSWER\s*:?[ \t]*\[?([A-D])\]?\b",
        r"(?i)\bCORRECT\s+ANSWER\s*:?[ \t]*\[?([A-D])\]?\b",
        r"(?i)\bCORRECT\s*:\s*See\s*\[([A-D])\]",
        r"(?i)\b(?:The\s+)?correct\s+answer\s+is\s*:?[ \t]*\[?([A-D])\]?\b",
    )
    descriptive_patterns = (
        r"(?i)\[?([A-D])\]?\s+(?:is\s+)?(?:the\s+)?CORRECT\s+ANSWER\b",
        r"(?i)\[?([A-D])\]?\s+is\s+CORRECT\b",
        r"(?i)\[?([A-D])\]?\s+This\s+is\s+(?:the\s+)?correct\b",
    )
    for pattern in explicit_patterns:
        match = re.search(pattern, block)
        if match:
            return match.group(1).upper()
    for pattern in descriptive_patterns:
        match = re.search(pattern, post_options)
        if match:
            return match.group(1).upper()
    first_label = OPTION.search(post_options)
    if first_label:
        return first_label.group(1).upper()
    bare_label = re.search(r"(?im)^\s*([A-D])\s+is\b", post_options)
    if bare_label:
        return bare_label.group(1).upper()
    raise ExtractionError("could not identify the marked answer")


ANSWER_OVERRIDES = {
    ("criminal_topical_hearsay", 15): "B",
    ("criminal_topical_inferences_silence", 7): "A",
    ("criminal_topical_inferences_silence", 10): "A",
    ("criminal_topical_first_appearances", 12): "B",
    ("criminal_topical_first_appearances", 13): "B",
}


def extract(source: Source, bsb_root: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path = bsb_root / BASE / source.relative_path
    with pdfplumber.open(path) as pdf:
        pages = [page.extract_text() or "" for page in pdf.pages]
    whole = "\n".join(f"<<<PAGE:{number}>>>\n{text}" for number, text in enumerate(pages, 1))
    headings = list(QUESTION.finditer(whole))
    if len(headings) != source.expected:
        raise ExtractionError(f"{source.key}: expected {source.expected} questions, found {len(headings)}")
    records = []
    skipped = []
    for index, heading in enumerate(headings):
        number = int(heading.group(1))
        end = headings[index + 1].start() if index + 1 < len(headings) else len(whole)
        block = whole[heading.end():end]
        try:
            question, options, post_options = split_options(block)
            correct = ANSWER_OVERRIDES.get((source.key, number)) or correct_answer(block, post_options)
        except ExtractionError as exc:
            skipped.append({"question_number": number, "reason": str(exc)})
            continue
        page_numbers = [int(value) for value in re.findall(r"<<<PAGE:(\d+)>>>", whole[:heading.start()])]
        start_page = page_numbers[-1] if page_numbers else 1
        inside_pages = [int(value) for value in re.findall(r"<<<PAGE:(\d+)>>>", block)]
        end_page = max([start_page, *inside_pages])
        answer_body = clean(post_options)
        explanation, matched = split_answer_repetition(answer_body, options[correct])
        if not matched:
            explanation = answer_body
        records.append({
            "id": f"{source.key}_{number:03d}", "subject": "criminal",
            "topic": "Criminal Litigation, Evidence and Sentencing", "subtopic": source.subtopic,
            "source": "Criminal Topical MCQs", "year": "Undated", "question_number": number,
            "question": question, "options": options, "correct_answer": correct,
            "explanation": explanation or None,
            "source_file": (BASE / source.relative_path).as_posix(),
            "source_page": start_page, "source_page_end": end_page,
            "review_status": "unreviewed", "notes": None,
        })
    return records, {"source_key": source.key, "source_file": (BASE / source.relative_path).as_posix(), "subtopic": source.subtopic, "pages": len(pages), "questions_found": len(headings), "extracted_questions": len(records), "questions_skipped": skipped}


def combine_subtopics(current: str | None, incoming: str) -> str:
    values = [value.strip() for value in (current or "").split(";") if value.strip()]
    if incoming not in values:
        values.append(incoming)
    return "; ".join(values)


def verify_docx_duplicate(bsb_root: Path) -> dict[str, Any]:
    folder = bsb_root / BASE / "INFERENCES FROM SILENCE  MCQs"
    document = Document(folder / "INFERENCES FROM SILENCE.docx")
    doc_text = normalize_for_comparison("\n".join(paragraph.text for paragraph in document.paragraphs))
    with pdfplumber.open(folder / "INFERENCES FROM SILENCE.pdf") as pdf:
        pdf_text = normalize_for_comparison("\n".join(page.extract_text() or "" for page in pdf.pages))
    # Headers/footers differ slightly, so require strong containment rather than byte equality.
    similarity = SequenceMatcher(None, doc_text, pdf_text).ratio()
    return {"docx_file": (BASE / "INFERENCES FROM SILENCE  MCQs" / "INFERENCES FROM SILENCE.docx").as_posix(), "represented_by": (BASE / "INFERENCES FROM SILENCE  MCQs" / "INFERENCES FROM SILENCE.pdf").as_posix(), "text_similarity": round(similarity, 4), "treated_as_duplicate_representation": similarity > 0.9}


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bsb-root", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    bank = json.loads(BANK_PATH.read_text(encoding="utf-8"))
    combined = list(bank["questions"])
    known = {signature(record): record for record in combined}
    additions, duplicates, enriched, reports = [], [], [], []
    for source in SOURCES:
        records, report = extract(source, args.bsb_root)
        imported = []
        for record in records:
            previous = known.get(signature(record))
            if previous:
                if previous["correct_answer"] != record["correct_answer"]:
                    raise ExtractionError(f"conflicting duplicate answers: {previous['id']} and {record['id']}")
                old_subtopic = previous.get("subtopic")
                new_subtopic = combine_subtopics(old_subtopic, source.subtopic)
                if new_subtopic != old_subtopic:
                    previous["subtopic"] = new_subtopic
                    enriched.append({"id": previous["id"], "added_subtopic": source.subtopic})
                duplicates.append({"kept": previous["id"], "skipped": record["id"], "subtopic": source.subtopic})
                continue
            known[signature(record)] = record
            combined.append(record)
            additions.append(record)
            imported.append(record)
        report.update({"imported_questions": len(imported), "duplicate_questions_skipped": len(records) - len(imported), "existing_questions_enriched": sum(item["added_subtopic"] == source.subtopic for item in enriched)})
        reports.append(report)
        if not args.check:
            write_json(IMPORT_DIR / f"{source.key}.json", {"schema_version": "1.0", "questions": imported})
    docx_check = verify_docx_duplicate(args.bsb_root)
    if not docx_check["treated_as_duplicate_representation"]:
        raise ExtractionError("Inferences from Silence DOCX did not match its PDF representation")
    result = {"sources": reports, "docx_duplicate_check": docx_check, "starting_questions": len(bank["questions"]), "added_questions": len(additions), "existing_questions_enriched": len(enriched), "final_questions": len(combined), "duplicates": duplicates, "enriched": enriched}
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
