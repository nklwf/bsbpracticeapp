import unittest

from scripts.extract_city_civil_revision import parse_block


class CityCivilRevisionExtractionTests(unittest.TestCase):
    def test_dotted_options_and_answer_are_parsed(self):
        block = """Question text\nSelect one:\nA. Alpha\nB. Beta\nC. Gamma\nD. Delta\nANSWER: [C] Explanation here.\nThe correct answer is: Gamma"""
        question, options, correct, explanation = parse_block(block)
        self.assertEqual(question, "Question text")
        self.assertEqual(options["D"], "Delta")
        self.assertEqual(correct, "C")
        self.assertIn("Explanation here", explanation)

    def test_bracketed_options_are_supported(self):
        block = """Question text\n[A] Alpha\n[B] Beta\n[C] Gamma\n[D] Delta\nAnswer [A]. Explanation."""
        _, options, correct, _ = parse_block(block)
        self.assertEqual(set(options), set("ABCD"))
        self.assertEqual(correct, "A")

    def test_feedback_before_answer_is_not_part_of_option_d(self):
        block = """Question text\nA. Alpha\nB. Beta\nC. Gamma\nD. Delta\nFeedback\nYour answer is incorrect.\nANSWER: [B] Explanation."""
        _, options, correct, _ = parse_block(block)
        self.assertEqual(options["D"], "Delta")
        self.assertEqual(correct, "B")


if __name__ == "__main__":
    unittest.main()
