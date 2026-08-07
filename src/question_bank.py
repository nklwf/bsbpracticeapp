from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SUBJECTS = {"civil", "criminal"}
ANSWERS = {"A", "B", "C", "D"}
REVIEW_STATUSES = {"unreviewed", "reviewed", "verified"}
REQUIRED_FIELDS = {
    "id", "subject", "topic", "source", "question", "options",
    "correct_answer", "explanation", "source_file", "review_status",
}


class QuestionBankError(ValueError):
    """Raised when a question bank cannot be safely loaded."""


def _non_empty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_question(question: Any, position: int) -> list[str]:
    label = f"Question at position {position}"
    if not isinstance(question, dict):
        return [f"{label} must be an object."]
    errors: list[str] = []
    missing = sorted(REQUIRED_FIELDS - set(question))
    if missing:
        errors.append(f"{label} is missing: {', '.join(missing)}.")
    question_id = question.get("id")
    if not _non_empty_string(question_id):
        errors.append(f"{label} has no valid id.")
    else:
        label = f"Question '{question_id}'"
    if question.get("subject") not in SUBJECTS:
        errors.append(f"{label} has an invalid subject.")
    for field in ("topic", "source", "question", "source_file"):
        if not _non_empty_string(question.get(field)):
            errors.append(f"{label} has no {field}.")
    if question.get("review_status") not in REVIEW_STATUSES:
        errors.append(f"{label} has an invalid review_status.")
    options = question.get("options")
    if not isinstance(options, dict) or set(options) != ANSWERS:
        errors.append(f"{label} must have exactly A, B, C and D options.")
    elif any(not _non_empty_string(options[key]) for key in ANSWERS):
        errors.append(f"{label} contains an empty answer option.")
    if question.get("correct_answer") not in ANSWERS:
        errors.append(f"{label} has an invalid correct_answer.")
    explanation = question.get("explanation")
    if explanation is not None and not isinstance(explanation, str):
        errors.append(f"{label} explanation must be text or null.")
    return errors


def validate_bank(bank: Any) -> list[str]:
    if not isinstance(bank, dict):
        return ["The question bank must be a JSON object."]
    errors: list[str] = []
    if bank.get("schema_version") != "1.0":
        errors.append("schema_version must be '1.0'.")
    questions = bank.get("questions")
    if not isinstance(questions, list):
        return [*errors, "questions must be an array."]
    ids: set[str] = set()
    for position, question in enumerate(questions, start=1):
        errors.extend(validate_question(question, position))
        if isinstance(question, dict) and _non_empty_string(question.get("id")):
            question_id = question["id"]
            if question_id in ids:
                errors.append(f"Duplicate question id: {question_id}.")
            ids.add(question_id)
    return errors


def load_bank(path: Path) -> list[dict[str, Any]]:
    try:
        bank = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise QuestionBankError(f"Question bank not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise QuestionBankError(f"Question bank contains invalid JSON: {exc}") from exc
    errors = validate_bank(bank)
    if errors:
        raise QuestionBankError("\n".join(errors))
    return bank["questions"]


def filter_questions(
    questions: list[dict[str, Any]], subject: str, topic: str, source: str
) -> list[dict[str, Any]]:
    return [
        question for question in questions
        if (subject == "All" or question["subject"] == subject)
        and (topic == "All" or question["topic"] == topic)
        and (source == "All" or question["source"] == source)
    ]
