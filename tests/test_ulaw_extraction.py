from __future__ import annotations

import unittest

from scripts.extract_ulaw_civil import ANSWER_START, parse_block, split_options


class UlawExtractionTests(unittest.TestCase):
    def test_split_options_repairs_missing_opening_bracket(self) -> None:
        stem, options = split_options("Stem?\n[A] One\n[B] Two\n[C] Three\nD] Four")
        self.assertEqual(stem, "Stem?")
        self.assertEqual(options["D"], "Four")

    def test_answer_marker_does_not_match_answer_in_question_text(self) -> None:
        text = "Which facts answer the defence?\n[A] One\n[B] Two\n[C] Three\n[D] Four\nAnswer: [B]"
        marker = ANSWER_START.search(text)
        self.assertIsNotNone(marker)
        self.assertEqual(text[marker.start():marker.start() + 7].casefold(), "answer:")


if __name__ == "__main__":
    unittest.main()
