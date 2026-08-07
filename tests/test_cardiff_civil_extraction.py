from __future__ import annotations

import unittest

from docx import Document

from scripts.extract_cardiff_civil import parse_block


def paragraphs(*values: str):
    document = Document()
    return [document.add_paragraph(value) for value in values]


class CardiffCivilExtractionTests(unittest.TestCase):
    def test_labelled_options_and_answer_are_separated(self) -> None:
        block = paragraphs(
            "Question 1", "Which statement is correct?", "[A] One", "[B] Two",
            "[C] Three", "[D] Four", "Answer [C] - Explanation",
        )
        question, options, explanation = parse_block(block, "C")
        self.assertEqual(question, "Which statement is correct?")
        self.assertEqual(options["C"], "Three")
        self.assertEqual(explanation, "Explanation")

    def test_unlabelled_answer_marker_uses_manifest_key(self) -> None:
        block = paragraphs(
            "Question 8", "Which statement is correct?", "[A] One", "[B] Two",
            "[C] Three", "[D] Four", "Answer - CPR 16.2(5)",
        )
        _, options, explanation = parse_block(block, "C")
        self.assertEqual(set(options), set("ABCD"))
        self.assertEqual(explanation, "CPR 16.2(5)")


if __name__ == "__main__":
    unittest.main()
