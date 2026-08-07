from __future__ import annotations

import random
from pathlib import Path

import streamlit as st

from src.question_bank import QuestionBankError, load_bank
from src.progress import (
    PRACTICE_MODES,
    initialise_database,
    load_progress,
    progress_summary,
    questions_for_mode,
    record_attempt,
    reset_progress,
)

ROOT = Path(__file__).resolve().parent
BANK_PATH = ROOT / "data" / "questions.json"
PROGRESS_PATH = ROOT / "data" / "progress.db"
LETTERS = ("A", "B", "C", "D")


@st.cache_data(show_spinner=False)
def get_questions() -> list[dict]:
    return load_bank(BANK_PATH)


def reset_session() -> None:
    question_keys = [
        key
        for key in st.session_state
        if key.startswith("answer_") or key.startswith("recorded_")
    ]
    for key in ("session_ids", "question_index", "checked", "score", "attempted", *question_keys):
        st.session_state.pop(key, None)


def start_session(pool: list[dict], count: int, shuffle: bool) -> None:
    reset_session()
    selected = list(pool)
    if shuffle:
        random.shuffle(selected)
    st.session_state.session_ids = [question["id"] for question in selected[:count]]
    st.session_state.question_index = 0
    st.session_state.checked = False
    st.session_state.score = 0
    st.session_state.attempted = 0


def current_questions(all_questions: list[dict]) -> list[dict]:
    by_id = {question["id"]: question for question in all_questions}
    return [by_id[qid] for qid in st.session_state.get("session_ids", []) if qid in by_id]


def next_question() -> None:
    st.session_state.question_index += 1
    st.session_state.checked = False


def render_feedback(question: dict, selected: str) -> None:
    correct = question["correct_answer"]
    if selected == correct:
        st.success("Correct")
    else:
        st.error(f"Not quite. The correct answer is {correct}.")
    st.markdown(f"**{correct}. {question['options'][correct]}**")
    if question.get("explanation"):
        st.info(question["explanation"], icon="💡")
    else:
        st.caption("No explanation is available for this question.")


def main() -> None:
    st.set_page_config(page_title="BSB Litigation Practice", page_icon="⚖️", layout="centered")
    st.title("BSB Litigation Practice for my Yernbubbas")
    st.caption("Practise Civil and Criminal Litigation multiple-choice questions.")
    try:
        questions = get_questions()
    except QuestionBankError as exc:
        st.error("The question bank could not be loaded.")
        st.code(str(exc))
        st.stop()
    if not questions:
        st.info(
            "The app is ready, but the production question bank is empty. "
            "Import reviewed records into data/questions.json to begin."
        )
        st.stop()

    initialise_database(PROGRESS_PATH)
    progress = load_progress(PROGRESS_PATH)
    summaries = progress_summary(questions, progress)

    subjects = ["All", "Civil", "Criminal"]
    with st.sidebar:
        st.header("Practice setup")
        subject = st.segmented_control("Subject", subjects, default="All") or "All"
        subject_pool = [
            question
            for question in questions
            if subject == "All" or question["subject"] == subject.casefold()
        ]
        mode = st.radio("Practice mode", PRACTICE_MODES, index=0)
        pool = questions_for_mode(subject_pool, progress, mode)

        summary_key = "all" if subject == "All" else subject.casefold()
        summary = summaries[summary_key]
        attempted_questions = summary["attempted_questions"]
        total_questions = summary["total_questions"]
        progress_value = attempted_questions / total_questions if total_questions else 0.0
        st.progress(progress_value, text=f"{attempted_questions}/{total_questions} attempted")
        if summary["attempts"]:
            accuracy = round(summary["correct_attempts"] / summary["attempts"] * 100)
            st.caption(f"Accuracy: {accuracy}% across {summary['attempts']} attempts")
        else:
            st.caption("Accuracy: no attempts yet")

        max_count = max(1, len(pool))
        count_key = f"question_count_{subject}_{mode}"
        default_count = min(10, max_count)
        if st.session_state.get(count_key, default_count) > max_count:
            st.session_state[count_key] = max_count
        count = st.number_input(
            "Questions",
            min_value=1,
            max_value=max_count,
            value=default_count,
            key=count_key,
            disabled=not pool,
        )
        shuffle = st.toggle("Shuffle questions", value=True)
        st.caption(f"{len(pool)} question{'s' if len(pool) != 1 else ''} available")
        if st.button("Start practice", type="primary", use_container_width=True, disabled=not pool):
            start_session(pool, int(count), shuffle)
            st.rerun()
        if st.button("Reset session", use_container_width=True):
            reset_session()
            st.rerun()

        with st.expander("Reset progress"):
            reset_label = "all subjects" if subject == "All" else subject
            confirm_reset = st.checkbox(
                f"Confirm reset for {reset_label}", key=f"confirm_reset_{subject}"
            )
            if st.button(
                "Delete progress", disabled=not confirm_reset, use_container_width=True
            ):
                reset_progress(PROGRESS_PATH, None if subject == "All" else subject.casefold())
                reset_session()
                st.rerun()

    session = current_questions(questions)
    if not session:
        if not pool:
            st.info(f"No {mode.lower()} are available for this subject.")
        else:
            st.info("Choose your setup and start a practice session.")
        return
    index = st.session_state.question_index
    if index >= len(session):
        score = st.session_state.score
        st.success(f"Session complete — {score}/{len(session)} correct.")
        st.progress(score / len(session), text=f"{round(score / len(session) * 100)}%")
        if st.button("Practise again", type="primary"):
            reset_session()
            st.rerun()
        return

    question = session[index]
    answer_key = f"answer_{question['id']}"
    recorded_key = f"recorded_{question['id']}"
    st.progress(index / len(session), text=f"Question {index + 1} of {len(session)}")
    with st.container(border=True):
        question_column, metadata_column = st.columns([3.6, 1.4], gap="large", vertical_alignment="top")
        with question_column:
            st.markdown(f"### Question {index + 1}")
            st.caption(f"{question['subject'].title()} · {question['topic']}")
            st.write(question["question"])
        with metadata_column:
            st.caption("SOURCE")
            st.write(question["source"])
            st.caption("YEAR")
            st.write(question.get("year") or "Not recorded")
            if question.get("subtopic"):
                st.caption("TOPIC")
                st.write(question["subtopic"])
        selected = st.radio(
            "Choose the best answer", LETTERS,
            format_func=lambda letter: f"{letter}. {question['options'][letter]}",
            index=None, key=answer_key, disabled=st.session_state.checked,
        )
        if selected and not st.session_state.checked:
            if st.button("Check answer", type="primary", use_container_width=True):
                is_correct = selected == question["correct_answer"]
                if not st.session_state.get(recorded_key, False):
                    record_attempt(
                        PROGRESS_PATH,
                        question["id"],
                        question["subject"],
                        selected,
                        is_correct,
                    )
                    st.session_state[recorded_key] = True
                st.session_state.checked = True
                st.session_state.attempted += 1
                if is_correct:
                    st.session_state.score += 1
                st.rerun()
        if st.session_state.checked:
            render_feedback(question, selected)
            if st.button("Next question", type="primary", use_container_width=True):
                next_question()
                st.rerun()
    st.caption(f"Score: {st.session_state.score}/{st.session_state.attempted}")


if __name__ == "__main__":
    main()
