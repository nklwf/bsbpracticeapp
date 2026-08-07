# BSB Litigation Practice

A local Streamlit question-bank app for Civil and Criminal Litigation MCQs.

## Project layout

- `app.py` — practice interface
- `data/questions.json` — production question bank
- `data/questions.example.json` — interface-only example record
- `schemas/question_bank.schema.json` — canonical JSON Schema
- `src/question_bank.py` — loading, validation, and filtering
- `tests/` — unit tests for bank integrity
- `src/progress.py` — local SQLite progress tracking

The source-paper folders outside `bsb_app` remain untouched. Store the relative original filename and page number on every imported question so each record remains auditable.

## Setup

Python 3.10 or newer is required. From this directory:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

If PowerShell reports that `py` is not recognised, install Python first and ensure
the installer option to add Python to PATH is enabled. Close and reopen PowerShell,
then repeat the commands above.

To preview the interface before importing real questions, temporarily copy `data/questions.example.json` over `data/questions.json`. Do not merge the demonstration record into the production bank.

Every question must have a unique ID, Civil or Criminal subject, topic, source, four non-empty options, correct answer, source filename, and review status. Explanations may be `null` when unavailable.

Run the dependency-free core tests with:

```powershell
python -m unittest discover -s tests -v
```

## Rebuild the initial imported bank

The importer is deliberately source-specific and fails when document structure changes:

```powershell
python scripts\extract_answered_pdfs.py --check
python scripts\extract_answered_pdfs.py
```

The first command performs a dry validation. The second writes the per-source imports,
the combined production bank, and `data/imports/extraction_report.json`.

Legacy `.doc` marking guides can be converted and imported with:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\convert_legacy_word.ps1 `
  -InputPath "..\criminal\Criminal Litigation\2021-2022\Criminal Litigation Mock October 2021 - Marking guide.doc" `
  -OutputPath "$env:TEMP\bsb-marking-guide-2021-22.docx"
python scripts\extract_answered_word.py `
  --marking-docx "$env:TEMP\bsb-marking-guide-2021-22.docx" --check
python scripts\extract_answered_word.py `
  --marking-docx "$env:TEMP\bsb-marking-guide-2021-22.docx"
```

## Progress tracking

The app creates `data/progress.db` automatically. It stores attempts, accuracy, the
last answer, and the last result against each hidden question ID. Question content
remains in `data/questions.json`.

Practice modes are Unseen, Incorrect, and All questions. Progress can be reset for
the currently selected subject, or for every subject when All is selected. The local
database is excluded from version control.
