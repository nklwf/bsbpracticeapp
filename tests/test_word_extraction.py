from __future__ import annotations

import unittest

from scripts.extract_answered_word import WordExtractionError, merge_new_questions, split_topic


class WordExtractionTests(unittest.TestCase):
    def test_topic_label_is_removed_from_stem(self) -> None:
        subtopic, stem = split_topic("SA15 – Character evidence\nQuestion text here?")
        self.assertEqual(subtopic, "SA15 Character evidence")
        self.assertEqual(stem, "Question text here?")

    def test_hyphen_topic_label_is_supported(self) -> None:
        subtopic, stem = split_topic("SA3 - Bail and Remands\nQuestion text here?")
        self.assertEqual(subtopic, "SA3 Bail and Remands")
        self.assertEqual(stem, "Question text here?")

    def test_missing_topic_label_fails_closed(self) -> None:
        with self.assertRaises(WordExtractionError):
            split_topic("Question text without a syllabus label?")

    def test_duplicate_preserves_existing_id(self) -> None:
        existing = [{
            "id": "old", "question": "Same question?", "correct_answer": "A",
            "options": {"A": "One", "B": "Two", "C": "Three", "D": "Four"},
        }]
        incoming = [{
            "id": "new", "question": "Same question?", "correct_answer": "A",
            "options": {"A": "One", "B": "Two", "C": "Three", "D": "Four"},
        }]
        combined, imported, duplicates = merge_new_questions(existing, incoming)
        self.assertEqual([record["id"] for record in combined], ["old"])
        self.assertEqual(imported, [])
        self.assertEqual(duplicates[0]["kept"], "old")


if __name__ == "__main__":
    unittest.main()

