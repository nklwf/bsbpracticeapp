from scripts.extract_additional_criminal import comparable, locate_answer, signature, split_options


def test_bracket_options_and_colon_answer():
    block = "A stem? [A] Alpha [B] Beta [C] Gamma [D] Delta Answer: [C] Because."
    answer, letter = locate_answer(block)
    stem, options = split_options(block[:answer.start()])
    assert stem == "A stem?"
    assert options == {"A": "Alpha", "B": "Beta", "C": "Gamma", "D": "Delta"}
    assert letter == "C"


def test_dot_options_and_correct_answer():
    block = "A stem? Select one: A. Alpha B. Beta C. Gamma D. Delta Correct answer [D] Because."
    answer, letter = locate_answer(block)
    stem, options = split_options(block[:answer.start()])
    assert stem == "A stem?"
    assert options["D"] == "Delta"
    assert letter == "D"


def test_signature_distinguishes_generic_stems_with_different_options():
    first = signature("Which statement is incorrect?", {"A": "One", "B": "Two", "C": "Three", "D": "Four"})
    second = signature("Which statement is incorrect?", {"A": "Five", "B": "Six", "C": "Seven", "D": "Eight"})
    assert comparable("Same question!") == comparable("same-question")
    assert first != second
