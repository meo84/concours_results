# AGENTS.md

## Overview

Builds per-student summaries of concours aux grandes écoles results for a classe prépa: raw `.xlsx` exports from `input/` are imported into SQLite (`db/concours_results.db`), then written to `output/Summary_{branch}_{year}.xlsx`.

Domain vocabulary used throughout the code and input files:
- **banque de concours / bank**: a group of schools sharing exams
- **écrits / written** and **admissibilité**: first stage. A student ends up `admissible` or `non admissible`.
- **oraux / oral** and **admission**: second stage. A student ends up `classé-e` (with a rank) or `non classé-e`.
- **filière / branch**: the classroom's track
- **redoublant**: repeating student (5/2)

## Commands

See `README.md` for setup and running the whole pipeline. Run a single module from the repo root as `python -m services.<module> ...`, so `config` and `models` resolve.

## Library documentation

Library docs are looked up with the Context7 MCP server (plugin). These are the Context7 library IDs for this project's key libraries (resolved 2026-12-07), so lookups can skip `resolve-library-id`. Our version constraints are in `pyproject.toml`.

Append a version to the ID (`/org/project/<version>`) only when Context7 has one matching ours; otherwise use the unversioned ID (latest).

| Library | Context7 ID | Context7 versions | Notes |
|---|---|---|---|
| Python (language and standard library) | `/python/cpython` | versioned, e.g. `3.14` | Covers `sqlite3`, `enum.StrEnum`, `dataclasses`, `argparse`, `unicodedata`. `requires-python` is `>=3.11`, so check "Added in version" notes before using newer features. |
| openpyxl | `/websites/openpyxl_readthedocs_io_en_stable` | latest only | Reads the input `.xlsx` files and writes the summary workbook (`openpyxl.styles`, `openpyxl.utils`). |
| SQLite | `/websites/sqlite_docs` | latest only | SQL dialect of `db/init_db.py`: `CREATE ... IF NOT EXISTS`, the `updated_at` triggers, indexes. |
| pytest | `/pytest-dev/pytest` | latest only | Test runner and fixtures (`tmp_path`, `monkeypatch`, `capsys`). |
| Ruff | `/websites/astral_sh_ruff` | latest only | Rule codes and `[tool.ruff]` settings. |

## The real database

- It persists between runs, and every run re-imports every input file, so each step must stay safe to run again on the same data.
- There are no migrations, so a schema change only reaches it once it is deleted and rebuilt by a full run.

## Personal data

`input/**/*.xlsx` (except the two tracked files below), `db/concours_results.db` and `output/Summary*.xlsx` contain real student data and are gitignored, as is the `tmp/` scratch folder. Only `input/students_{year} (template).xlsx` and `input/oral_weights.xlsx` are tracked; `oral_weights.xlsx` holds only school names and weights, no student data.

Tests must never reach that data:
- Read paths as `config.paths.<x>` at call time, never `from config import paths`. The autouse `data_dir` fixture swaps `config.paths` for a temporary root, and a copy taken at import would still point at the real files.
- Fixtures under `tests/fixtures/` are committed, so they hold only made-up student names.
