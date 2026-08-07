import unittest

from scripts.extract_official_civil_mocks import split_question


class OfficialCivilMocksExtractionTests(unittest.TestCase):
    def test_answer_scheme_is_separated_from_options(self):
        block = [
            "SA01 General Matters", "Question text", "[A] Alpha", "[B] Beta", "[C] Gamma", "[D] Delta",
            "ANSWER:", "[B] Beta", "[A] wrong", "[B] correct", "[C] wrong", "[D] wrong", "Next scenario fact",
        ]
        stem, options, correct, explanation, syllabus, trailing = split_question(block)
        self.assertEqual(stem, "Question text")
        self.assertEqual(options["D"], "Delta")
        self.assertEqual(correct, "B")
        self.assertEqual(syllabus, "SA01 General Matters")
        self.assertIn("[B] correct", explanation)
        self.assertEqual(trailing, ["Next scenario fact"])

    def test_inline_option_label_is_supported(self):
        block = [
            "Question text", "[A] Alpha", "[B] Beta [C] Gamma", "[D] Delta",
            "ANSWER", "[C] Gamma", "[A] wrong", "[B] wrong", "[C] correct", "[D] wrong",
        ]
        _, options, correct, _, _, _ = split_question(block)
        self.assertEqual(set(options), set("ABCD"))
        self.assertEqual(correct, "C")


if __name__ == "__main__":
    unittest.main()
