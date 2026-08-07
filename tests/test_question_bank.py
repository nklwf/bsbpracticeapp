from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.question_bank import QuestionBankError, filter_questions, load_bank, validate_bank

EXAMPLE = {
    "id": "criminal_test_001", "subject": "criminal", "topic": "Bail",
    "source": "Test source", "question": "Test question?",
    "options": {"A": "One", "B": "Two", "C": "Three", "D": "Four"},
    "correct_answer": "A", "explanation": None, "source_file": "test.pdf",
    "review_status": "reviewed",
}


class QuestionBankTests(unittest.TestCase):
    def test_valid_bank(self) -> None:
        self.assertEqual(validate_bank({"schema_version": "1.0", "questions": [EXAMPLE]}), [])

    def test_duplicate_ids_are_rejected(self) -> None:
        errors = validate_bank({"schema_version": "1.0", "questions": [EXAMPLE, EXAMPLE]})
        self.assertTrue(any("Duplicate question id" in error for error in errors))

    def test_bad_options_are_rejected(self) -> None:
        question = {**EXAMPLE, "options": {"A": "One", "B": "Two"}}
        errors = validate_bank({"schema_version": "1.0", "questions": [question]})
        self.assertTrue(any("exactly A, B, C and D" in error for error in errors))

    def test_load_bank_reports_invalid_data(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bank.json"
            path.write_text(json.dumps({"schema_version": "1.0", "questions": [{"id": "bad"}]}))
            with self.assertRaises(QuestionBankError):
                load_bank(path)

    def test_filter_questions(self) -> None:
        questions = [EXAMPLE, {**EXAMPLE, "id": "civil_test_001", "subject": "civil"}]
        result = filter_questions(questions, "criminal", "All", "All")
        self.assertEqual([question["id"] for question in result], ["criminal_test_001"])


if __name__ == "__main__":
    unittest.main()
