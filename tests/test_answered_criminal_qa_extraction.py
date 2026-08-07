import unittest

from scripts.extract_answered_criminal_qa import parse_block


class AnsweredCriminalQaExtractionTests(unittest.TestCase):
    def test_inline_marking_is_removed_from_options(self):
        block = """Which is correct?\n[A] Alpha. INCORRECT. Why.\n[B] Beta. CORRECT. Because.\n[C] Gamma. INCORRECT.\n[D] Delta. INCORRECT."""
        question, options, correct, explanation = parse_block(block)
        self.assertEqual(question, "Which is correct?")
        self.assertEqual(options["B"], "Beta.")
        self.assertEqual(correct, "B")
        self.assertIn("Because", explanation)

    def test_repeated_answer_label_is_detected(self):
        block = """Question text\n[A] Alpha\n[B] Beta\n[C] Gamma\n[D] Delta\n[B] is the correct answer. Explanation."""
        _, options, correct, _ = parse_block(block)
        self.assertEqual(set(options), set("ABCD"))
        self.assertEqual(correct, "B")

    def test_best_course_commentary_is_kept_out_of_option(self):
        block = """Which is best?\n[A] Alpha\n[B] Beta\n[C] Gamma. This is the BEST course because it preserves fairness.\n[D] Delta"""
        _, options, correct, explanation = parse_block(block, "C")
        self.assertEqual(options["C"], "Gamma.")
        self.assertEqual(correct, "C")
        self.assertIn("preserves fairness", explanation)


if __name__ == "__main__":
    unittest.main()
