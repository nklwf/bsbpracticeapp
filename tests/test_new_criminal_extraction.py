from __future__ import annotations

import unittest

from scripts.extract_new_criminal_2016_2025 import make_record, split_options


class NewCriminalExtractionTests(unittest.TestCase):
    def test_option_typographical_brace_is_supported(self) -> None:
        stem, options = split_options("Stem\n[A] One\n[B] Two\n[C] Three\n[D} Four")
        self.assertEqual(stem, "Stem")
        self.assertEqual(options["D"], "Four")

    def test_standalone_answer_marker_extracts_correct_option(self) -> None:
        record = make_record(
            key="test", source="Test", year="2025", source_file="test.docx", number=1,
            block="Stem\n[A] One\n[B] Two\n[C] Three\n[D] Four\nANSWER\n[C] Three\nReason",
            source_page=None, source_page_end=None,
        )
        self.assertEqual(record["correct_answer"], "C")
        self.assertEqual(record["explanation"], "Reason")


if __name__ == "__main__":
    unittest.main()
