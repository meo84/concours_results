"""Import per-school admission results into concours_results.db.

Reads ./input/ecrits/notes_par_ecole/.

Expected folder content:
    - At least one .xlsx file.
    - Each filename follows the pattern:
        Résultats de l_admissibilité pour le {school_name} de
        {branch}{optional more characters}.xlsx
      e.g. "Resultats de l_admissibilité pour le Arts et Métiers de PC (2).xlsx"
      -> school_name = "Arts et Métiers"
      (the accent on the first word is tolerated either way: "Résultats" or
      "Resultats", since both appear in practice)
    - In each file, columns must be, in order:
        Numéro, Nom, Prénom, Statut   (strict, exact header match)
        Total écrit, Moyenne          (loose header match: accent/
                                        punctuation/case-insensitive)
      Any columns after these 6 are ignored (extra columns are allowed).
    - Each data row holds one student's written admission result at that
      school.

Requires ./input/students_{year}.xlsx to have already been imported (via
import_classroom_students.py)

Behavior:
    - Missing or empty folder -> raise FileNotFoundError.
    - Any filename or header format issue -> raise ValueError listing every
      issue found, across all files, before creating anything.
    - No classroom found for the given year -> raise ValueError
      telling you to run import_classroom_students.py first.
    - Valid folder ->
        - for each file, find the school by name (loose match: same words,
          case-insensitive, accent- and punctuation-insensitive count as
          the same school). If no matching school exists, the file is
          skipped and a warning is recorded (printed in the summary at the
          end) — processing continues with the remaining files.
        - for each data row, find or create the student (exact match on
          first_name/last_name), find or create the classroom_student
          (exact match on classroom_id and student_id)
        - find or create the admissions record (classroom_student_id,
          school_id), setting written_status (from Statut), written_points (from
          Total écrit), and written_average (from Moyenne).
          Rows where all three of Statut/Total écrit/Moyenne are blank
          are skipped entirely (no admissions record created).

Usage:
    python -m services.import_written_admission_scores 2026 --branch PC
"""

import argparse
from dataclasses import dataclass
from pathlib import Path

from config import InputFolder
from models.classroom import Branch
from services import db_utils, excel_utils

EXPECTED_STRICT_HEADERS = ["Numéro", "Nom", "Prénom", "Statut"]
EXPECTED_LOOSE_HEADERS = ["Total écrit", "Moyenne"]


@dataclass(frozen=True)
class ScoreRow:
    """A student row of a per-school written results file."""

    row_idx: int
    last_name: str
    first_name: str
    written_status: str | None
    written_points: float | None
    written_average: float | None


def validate_and_read_file(path: Path) -> excel_utils.ParsedFile:
    """Read the file at path and return validate_rows of its rows."""
    return validate_rows(excel_utils.read_xlsx_rows(path), path.name)


def validate_rows(all_rows: list[tuple], filename: str) -> excel_utils.ParsedFile:
    """Return a ParsedFile whose rows are ScoreRow (it has no headers).

    On any format error, rows is None.
    """
    all_rows = excel_utils.pad_rows(all_rows)
    errors = []

    empty_file_error = excel_utils.validate_non_empty_file(all_rows, filename)
    if empty_file_error:
        return excel_utils.ParsedFile(errors=[empty_file_error])

    normalized_headers = excel_utils.normalize_header_row(all_rows[0])

    expected_count = len(EXPECTED_STRICT_HEADERS) + len(EXPECTED_LOOSE_HEADERS)
    if len(normalized_headers) < expected_count:
        errors.append(
            f"{filename}: expected at least {expected_count} columns starting with "
            f"{EXPECTED_STRICT_HEADERS + EXPECTED_LOOSE_HEADERS}, found "
            f"{normalized_headers}."
        )
        return excel_utils.ParsedFile(errors=errors)

    strict_actual = normalized_headers[: len(EXPECTED_STRICT_HEADERS)]
    if strict_actual != EXPECTED_STRICT_HEADERS:
        errors.append(
            f"{filename}: expected first headers {EXPECTED_STRICT_HEADERS}, found "
            f"{strict_actual}."
        )
        return excel_utils.ParsedFile(errors=errors)

    loose_start = len(EXPECTED_STRICT_HEADERS)
    loose_end = loose_start + len(EXPECTED_LOOSE_HEADERS)
    loose_actual = normalized_headers[loose_start:loose_end]
    for expected, actual in zip(EXPECTED_LOOSE_HEADERS, loose_actual):
        if db_utils.normalize_name(actual or "") != db_utils.normalize_name(expected):
            errors.append(
                f"{filename}: expected header {expected!r} (loose match), found "
                f"{actual!r}."
            )
    if errors:
        return excel_utils.ParsedFile(errors=errors)

    data_rows = []
    for row_idx, row in enumerate(all_rows[1:], start=2):
        (
            last_name,
            first_name,
            written_status,
            written_points,
            written_average,
        ) = row[1:6]

        if last_name is None and first_name is None:
            continue  # skip fully blank rows
        name_columns_error = excel_utils.validate_name_columns(
            row_idx, last_name, first_name, filename
        )
        if name_columns_error:
            errors.append(name_columns_error)
            continue

        data_rows.append(
            ScoreRow(
                row_idx,
                str(last_name).strip(),
                str(first_name).strip(),
                written_status,
                written_points,
                written_average,
            )
        )

    if errors:
        return excel_utils.ParsedFile(errors=errors)

    return excel_utils.ParsedFile(rows=data_rows)


@dataclass(frozen=True)
class ScoresSummary:
    """What write_written_admission_scores did, and its warnings."""

    students_created: int
    students_skipped: int
    classroom_students_created: int
    classroom_students_skipped: int
    admissions_created: int
    admissions_updated: int
    rows_skipped_blank: int
    warnings: tuple[str, ...]


def write_written_admission_scores(
    conn, classroom_id: int, files: list[tuple[str, str, list]]
) -> ScoresSummary:
    """Write parsed files to the database and return the counts and warnings.

    files is a list of (file_name, school_name, rows) where rows are ScoreRow.
    A file whose school isn't found is skipped with a warning.
    """
    school_cache = {}
    school_not_found_warnings = []
    students_created = 0
    students_skipped = 0
    classroom_students_created = 0
    classroom_students_skipped = 0
    admissions_created = 0
    admissions_updated = 0
    rows_skipped_blank = 0

    for file_name, school_name, data_rows in files:
        school_id = db_utils.find_school_by_name(conn, school_name, school_cache)
        if school_id is None:
            school_not_found_warnings.append(
                f"{file_name}: no school found matching {school_name!r}. File skipped."
            )
            continue

        for row in data_rows:
            if (
                row.written_status is None
                and row.written_points is None
                and row.written_average is None
            ):
                rows_skipped_blank += 1
                continue

            student_id, created = db_utils.get_or_create_student(
                conn, row.first_name, row.last_name
            )
            if created:
                students_created += 1
            else:
                students_skipped += 1

            classroom_student_id, created = db_utils.get_or_create_classroom_student(
                conn, classroom_id, student_id
            )
            if created:
                classroom_students_created += 1
            else:
                classroom_students_skipped += 1

            written_status_value = (
                str(row.written_status).strip()
                if row.written_status is not None
                else None
            )
            _, created = db_utils.upsert_admission_written_result(
                conn,
                classroom_student_id,
                school_id,
                written_status_value,
                row.written_points,
                row.written_average,
            )
            if created:
                admissions_created += 1
            else:
                admissions_updated += 1

    return ScoresSummary(
        students_created=students_created,
        students_skipped=students_skipped,
        classroom_students_created=classroom_students_created,
        classroom_students_skipped=classroom_students_skipped,
        admissions_created=admissions_created,
        admissions_updated=admissions_updated,
        rows_skipped_blank=rows_skipped_blank,
        warnings=tuple(school_not_found_warnings),
    )


def import_written_admission_scores(year: int, branch: Branch) -> None:
    files = excel_utils.filter_files(InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL, branch)

    all_errors = []
    parsed = []  # list of (file_name, school_name, data_rows)
    for path, school_name in files:
        result = validate_and_read_file(path)
        if result.errors:
            all_errors.extend(result.errors)
        else:
            parsed.append((path.name, school_name, result.rows))

    excel_utils.raise_if_errors(all_errors)

    with db_utils.transaction() as conn:
        classroom_id = db_utils.get_classroom_id_by_year(conn, year, branch)
        print(f"Using classroom for year {year} (id={classroom_id})")
        result = write_written_admission_scores(conn, classroom_id, parsed)

    print(
        f"\nDone. {len(parsed)} file(s) processed.\n"
        f"Students created: {result.students_created}, "
        f"skipped: {result.students_skipped}.\n"
        f"Classroom students created: {result.classroom_students_created}, skipped: "
        f"{result.classroom_students_skipped}.\n"
        f"Admissions created: {result.admissions_created}, "
        f"updated: {result.admissions_updated}.\n"
        f"Rows skipped (no data): {result.rows_skipped_blank}."
    )
    if result.warnings:
        print("\nWarnings:")
        for w in result.warnings:
            print(f"- {w}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("year", type=int)
    parser.add_argument(
        "--branch",
        type=Branch,
        choices=list(Branch),
    )

    args = parser.parse_args()
    branch = args.branch
    if branch:
        import_written_admission_scores(args.year, branch)
    else:
        for branch in Branch:
            import_written_admission_scores(args.year, branch)
