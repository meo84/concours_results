# Concours Results Summary

Builds a per-student summary of admission results for the concours
aux grandes écoles from a classe prépa.

The program:
- reads the raw results from `./input`
- imports them into an SQLite database
- generates a summary per branch in `./output/Summary_{branch}_{year}.xlsx`

## Setup

Install Python 3.11 or later (see https://www.python.org/downloads/ if not installed).
The first run sets up the rest: it creates a virtual environment in `.venv` and installs the dependencies.
When the project's locked versions change, the next run updates the packages automatically.
If the update fails (e.g. offline), the program runs with the installed packages and tries again on the next run.

On Windows, run the commands in Git Bash.

To inspect the SQLite database, you can install [DB Browser for SQLite](https://sqlitebrowser.org/dl/).

## Running the program

### Written results

When written results are published,
- fill out `input/students_{year}.xlsx` using `input/students_{year} (template).xlsx` - e.g. `students_2026.xlsx`
- download expected input files to `./input/ecrits/` and run:
```bash
scripts/get_results
```

A summary per branch is written to `./output/Summary_{branch}_{year}.xlsx`.

### Running a single branch

By default, the program runs for all branches (`PC`, `MP` and `PSI`).
The students file must then have one sheet per branch, and the written results of every branch must be in `./input/ecrits/`.

To run for one branch only:
```bash
scripts/get_results PC
```

The students file must then have only that branch's sheet.

### Oral results

When oral results are published,
- add expected input files to `./input/oraux`
- check `input/oral_weights.xlsx`, which gives each school's total oral weight. It has three columns, `Bank`, `School` and `oral_weights_total`. A weight is a whole number from 1 to 100; leave it blank when unknown, and "Moy oral" stays blank for that school.

Then re-run:
```bash
scripts/get_results
```

The summaries are updated in `./output/Summary_{branch}_{year}.xlsx`.

## Starting from an empty database

To delete the database:
```bash
scripts/reset_db
```

The next run rebuilds it from the files in `./input`.

## Development

Run `scripts/get_results` once to create the virtual environment.
To run `pytest` and `ruff`, activate it first.

macOS / Linux:
```bash
source .venv/bin/activate
```

Windows (Git Bash):
```bash
source .venv/Scripts/activate
```

When you're done:
```bash
deactivate
```

### Locked versions

`requirements.txt` pins the exact version of every dependency.
Dependabot updates it in its own pull requests.

If you change the dependencies in `pyproject.toml` yourself, regenerate it with [pip-tools](https://github.com/pypa/pip-tools)
under Python 3.11, the oldest supported version, so that the pins install on all of them:
```bash
pip-compile --extra=dev --output-file=requirements.txt --strip-extras pyproject.toml
```
