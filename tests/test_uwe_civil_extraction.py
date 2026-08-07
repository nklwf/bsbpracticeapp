from __future__ import annotations

import unittest

from scripts.extract_uwe_civil import infer_answer


class UweCivilExtractionTests(unittest.TestCase):
    def test_feedback_prefix_answer(self) -> None:
        self.assertEqual(infer_answer("FEEDBACK – D is the correct answer."), "D")

    def test_correct_answer_prefix(self) -> None:
        self.assertEqual(infer_answer("The correct answer is B. See CPR 25.7."), "B")

    def test_best_advice_wording(self) -> None:
        self.assertEqual(infer_answer("Feedback – the best advice is C because it reflects CPR 44.2."), "C")


if __name__ == "__main__":
    unittest.main()
