from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any


PRACTICE_MODES = ("Unseen", "Incorrect", "All questions")


def initialise_database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS question_progress (
                    question_id TEXT PRIMARY KEY,
                    subject TEXT NOT NULL CHECK (subject IN ('civil', 'criminal')),
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    correct_count INTEGER NOT NULL DEFAULT 0,
                    incorrect_count INTEGER NOT NULL DEFAULT 0,
                    last_answer TEXT NOT NULL CHECK (last_answer IN ('A', 'B', 'C', 'D')),
                    last_was_correct INTEGER NOT NULL CHECK (last_was_correct IN (0, 1)),
                    first_attempted_at TEXT NOT NULL,
                    last_attempted_at TEXT NOT NULL
                )
                """
            )


def load_progress(path: Path) -> dict[str, dict[str, Any]]:
    initialise_database(path)
    with closing(sqlite3.connect(path)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute("SELECT * FROM question_progress").fetchall()
    return {row["question_id"]: dict(row) for row in rows}


def record_attempt(
    path: Path,
    question_id: str,
    subject: str,
    selected_answer: str,
    is_correct: bool,
) -> None:
    if subject not in {"civil", "criminal"}:
        raise ValueError(f"Unsupported subject: {subject}")
    if selected_answer not in {"A", "B", "C", "D"}:
        raise ValueError(f"Unsupported answer: {selected_answer}")
    initialise_database(path)
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute(
                """
                INSERT INTO question_progress (
                    question_id, subject, attempt_count, correct_count, incorrect_count,
                    last_answer, last_was_correct, first_attempted_at, last_attempted_at
                ) VALUES (?, ?, 1, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                ON CONFLICT(question_id) DO UPDATE SET
                    subject = excluded.subject,
                    attempt_count = question_progress.attempt_count + 1,
                    correct_count = question_progress.correct_count + excluded.correct_count,
                    incorrect_count = question_progress.incorrect_count + excluded.incorrect_count,
                    last_answer = excluded.last_answer,
                    last_was_correct = excluded.last_was_correct,
                    last_attempted_at = CURRENT_TIMESTAMP
                """,
                (
                    question_id,
                    subject,
                    int(is_correct),
                    int(not is_correct),
                    selected_answer,
                    int(is_correct),
                ),
            )


def questions_for_mode(
    questions: list[dict[str, Any]],
    progress: dict[str, dict[str, Any]],
    mode: str,
) -> list[dict[str, Any]]:
    if mode not in PRACTICE_MODES:
        raise ValueError(f"Unsupported practice mode: {mode}")
    if mode == "All questions":
        return list(questions)
    if mode == "Unseen":
        return [question for question in questions if question["id"] not in progress]
    return [
        question
        for question in questions
        if question["id"] in progress and not bool(progress[question["id"]]["last_was_correct"])
    ]


def progress_summary(
    questions: list[dict[str, Any]], progress: dict[str, dict[str, Any]]
) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for subject in ("civil", "criminal", "all"):
        subject_questions = [
            question for question in questions if subject == "all" or question["subject"] == subject
        ]
        ids = {question["id"] for question in subject_questions}
        rows = [progress[question_id] for question_id in ids if question_id in progress]
        result[subject] = {
            "total_questions": len(subject_questions),
            "attempted_questions": len(rows),
            "attempts": sum(int(row["attempt_count"]) for row in rows),
            "correct_attempts": sum(int(row["correct_count"]) for row in rows),
        }
    return result


def reset_progress(path: Path, subject: str | None = None) -> None:
    initialise_database(path)
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            if subject is None:
                connection.execute("DELETE FROM question_progress")
            elif subject in {"civil", "criminal"}:
                connection.execute("DELETE FROM question_progress WHERE subject = ?", (subject,))
            else:
                raise ValueError(f"Unsupported subject: {subject}")
