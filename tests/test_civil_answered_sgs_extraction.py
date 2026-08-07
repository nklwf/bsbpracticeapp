import unittest

from scripts.extract_civil_answered_sgs import parse_block


class CivilAnsweredSgsExtractionTests(unittest.TestCase):
    def test_inline_bracketed_rationales_are_removed(self):
        block = """Which is correct?\n[A] Alpha [Incorrect.]\n[B] Beta [[B] is the CORRECT answer. Reason.]\n[C] Gamma [Incorrect.]\n[D] Delta [Incorrect.]"""
        question, options, correct, explanation = parse_block(block)
        self.assertEqual(question, "Which is correct?")
        self.assertEqual(options["B"], "Beta")
        self.assertEqual(correct, "B")
        self.assertIn("Reason", explanation)

    def test_right_answer_wording_is_supported(self):
        block = """Which is wrong?\n[A] Alpha [Correct statement.]\n[B] Beta [Correct statement.]\n[C] Gamma [This is WRONG and therefore the RIGHT ANSWER.]\n[D] Delta [Correct statement.]"""
        _, _, correct, _ = parse_block(block)
        self.assertEqual(correct, "C")


if __name__ == "__main__":
    unittest.main()
