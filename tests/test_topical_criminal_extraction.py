from __future__ import annotations

import unittest

from scripts.extract_topical_criminal import combine_subtopics, split_options


class TopicalCriminalExtractionTests(unittest.TestCase):
    def test_repeated_option_label_is_repaired(self) -> None:
        _, options, _ = split_options("Stem\n[A] One\n[B] Two\n[B] Three\n[C] Four\nANSWER [A]")
        self.assertEqual(list(options), list("ABCD"))
        self.assertEqual(options["D"], "Four")

    def test_subtopics_are_added_once(self) -> None:
        self.assertEqual(combine_subtopics(None, "Bail"), "Bail")
        self.assertEqual(combine_subtopics("Bail", "Bail"), "Bail")
        self.assertEqual(combine_subtopics("Bail", "Appeals"), "Bail; Appeals")


if __name__ == "__main__":
    unittest.main()
