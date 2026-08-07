from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.progress import (
    load_progress,
    progress_summary,
    questions_for_mode,
    record_attempt,
    reset_progress,
)


QUESTIONS = [
    {"id": "civil_001", "subject": "civil"},
    {"id": "civil_002", "subject": "civil"},
    {"id": "criminal_001", "subject": "criminal"},
]


class ProgressTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "progress.db"

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_first_attempt_is_persisted(self) -> None:
        record_attempt(self.path, "civil_001", "civil", "B", True)
        row = load_progress(self.path)["civil_001"]
        self.assertEqual(row["attempt_count"], 1)
        self.assertEqual(row["correct_count"], 1)
        self.assertEqual(row["incorrect_count"], 0)
        self.assertEqual(row["last_answer"], "B")
        self.assertEqual(row["last_was_correct"], 1)

    def test_later_attempt_updates_existing_record(self) -> None:
        record_attempt(self.path, "civil_001", "civil", "A", False)
        record_attempt(self.path, "civil_001", "civil", "B", True)
        row = load_progress(self.path)["civil_001"]
        self.assertEqual(row["attempt_count"], 2)
        self.assertEqual(row["correct_count"], 1)
        self.assertEqual(row["incorrect_count"], 1)
        self.assertEqual(row["last_was_correct"], 1)

    def test_practice_modes(self) -> None:
        record_attempt(self.path, "civil_001", "civil", "A", False)
        progress = load_progress(self.path)
        self.assertEqual([q["id"] for q in questions_for_mode(QUESTIONS, progress, "Unseen")], ["civil_002", "criminal_001"])
        self.assertEqual([q["id"] for q in questions_for_mode(QUESTIONS, progress, "Incorrect")], ["civil_001"])
        self.assertEqual(len(questions_for_mode(QUESTIONS, progress, "All questions")), 3)

    def test_summary_ignores_progress_for_absent_questions(self) -> None:
        record_attempt(self.path, "civil_001", "civil", "B", True)
        record_attempt(self.path, "removed_001", "criminal", "C", False)
        summary = progress_summary(QUESTIONS, load_progress(self.path))
        self.assertEqual(summary["civil"]["attempted_questions"], 1)
        self.assertEqual(summary["criminal"]["attempted_questions"], 0)
        self.assertEqual(summary["all"]["attempted_questions"], 1)

    def test_subject_reset_preserves_other_subject(self) -> None:
        record_attempt(self.path, "civil_001", "civil", "B", True)
        record_attempt(self.path, "criminal_001", "criminal", "A", False)
        reset_progress(self.path, "civil")
        self.assertEqual(set(load_progress(self.path)), {"criminal_001"})

    def test_full_reset(self) -> None:
        record_attempt(self.path, "civil_001", "civil", "B", True)
        reset_progress(self.path)
        self.assertEqual(load_progress(self.path), {})


if __name__ == "__main__":
    unittest.main()

