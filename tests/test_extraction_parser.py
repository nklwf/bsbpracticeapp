from __future__ import annotations

import unittest

from scripts.extract_answered_pdfs import split_answer_repetition


class AnswerRepetitionTests(unittest.TestCase):
    def test_exact_repetition_is_removed(self) -> None:
        remainder, matched = split_answer_repetition(
            "The correct option. Further explanation.", "The correct option."
        )
        self.assertTrue(matched)
        self.assertEqual(remainder, "Further explanation.")

    def test_minor_wording_difference_is_tolerated(self) -> None:
        remainder, matched = split_answer_repetition(
            "Apply under section 116 Criminal Justice Act 2003. This is the best option.",
            "Apply under s.116 CJA 2003.",
        )
        self.assertTrue(matched)
        self.assertEqual(remainder, "This is the best option.")

    def test_multi_sentence_answer_is_removed(self) -> None:
        remainder, matched = split_answer_repetition(
            "The sanction applies. Relief from the sanction is likely. The delay was minor.",
            "The sanction applies. Permission to file late is likely.",
        )
        self.assertTrue(matched)
        self.assertEqual(remainder, "The delay was minor.")

    def test_unrelated_text_is_flagged(self) -> None:
        body = "This text does not repeat the selected option."
        remainder, matched = split_answer_repetition(body, "Completely different answer.")
        self.assertFalse(matched)
        self.assertEqual(remainder, body)


if __name__ == "__main__":
    unittest.main()
