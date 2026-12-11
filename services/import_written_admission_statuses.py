"""Import written admission statuses into concours_results.db.

Reads ./input/ecrits/statuts_par_concours/.

Expected folder content:
    - At least one .xlsx file.
    - Each filename follows the pattern:
        Statuts pour l_admissibilité de la classe {branch}-{branch} pour la banque
        Banque {bank_name} {branch}{optional more characters}.xlsx
      e.g. "Statuts pour l_admissibilité de la classe PC-PC pour la banque
      Banque CCINP _ Banque e3a - Polytech et Groupe INSA PC(2).xlsx"
      -> bank_name = "CCINP _ Banque e3a - Polytech et Groupe INSA"
    - In each file, the first 3 column headers must be: Numéro, Nom, Prénom
    - Every column header after Prénom is a school name.

Requires ./input/students_{year}.xlsx to have already been imported (via
import_classroom_students.py)

Behavior:
    - Missing or empty folder -> raise FileNotFoundError.
    - Any filename or header format issue -> raise ValueError listing every
      issue found, across all files, before creating anything.
    - No classroom found for the given year -> raise ValueError
      telling you to run import_classroom_students.py first.
    - Valid folder ->
        - create a bank per distinct bank_name (loose match: same words,
          case-insensitive, accent- and punctuation-insensitive count as
          the same bank)
        - create a school per school-name column, scoped to its bank
          (same loose matching), only if it doesn't already exist
        - for each data row, find or create the student (exact match on
          first_name/last_name), find or create the classroom_student
          (exact match on classroom_id and student_id)
        - create the admissions record (classroom_student_id,
          school_id), setting written_status from the school-name column if the status
          is not blank (no admissions record created otherwise)

Usage:
    python -m services.import_written_admission_statuses 2026 --branch PC
"""

import argparse
from dataclasses import dataclass
from pathlib import Path

from config import InputFolder
from models.classroom import Branch
from services import db_utils, excel_utils

EXPECTED_FIRST_HEADERS = ["Numéro", "Nom", "Prénom"]


@dataclass(frozen=True)
class WrittenStatusRow:
    """A student row: one written status cell per school column (None if blank)."""

    row_idx: int
    last_name: str
    first_name: str
    statuses: list


def validate_and_read_file(path: Path) -> excel_utils.ParsedFile:
    """Read the file at path and return validate_rows of its rows."""
    return validate_rows(excel_utils.read_xlsx_rows(path), path.name)


def validate_rows(all_rows: list[tuple], filename: str) -> excel_utils.ParsedFile:
    """Return a ParsedFile with school names as headers.

    rows is a list of WrittenStatusRow whose statuses are aligned with the
    school names (None for a blank cell). On any format error, rows is None.
    """
    all_rows = excel_utils.pad_rows(all_rows)
    empty_file_error = excel_utils.validate_non_empty_file(all_rows, filename)
    if empty_file_error:
        return excel_utils.ParsedFile(errors=[empty_file_error])

    normalized_headers = excel_utils.normalize_header_row(all_rows[0])

    if len(normalized_headers) < 3 or normalized_headers[:3] != EXPECTED_FIRST_HEADERS:
        error = (
            f"{filename}: expected first 3 headers {EXPECTED_FIRST_HEADERS}, "
            f"found {normalized_headers[:3]}."
        )
        return excel_utils.ParsedFile(errors=[error])

    columns = excel_utils.named_columns(normalized_headers, 3)
    school_names = [name for _, name in columns]
    if not school_names:
        error = f"{filename}: no school columns found after 'Prénom'."
        return excel_utils.ParsedFile(errors=[error])

    errors = []
    data_rows = []
    for row_idx, row in enumerate(all_rows[1:], start=2):
        last_name, first_name = row[1:3]
        if last_name is None and first_name is None:
            continue  # skip fully blank rows
        name_columns_error = excel_utils.validate_name_columns(
            row_idx, last_name, first_name, filename
        )
        if name_columns_error:
            errors.append(name_columns_error)
            continue
        written_status = [row[i] for i, _ in columns]
        data_rows.append(
            WrittenStatusRow(
                row_idx,
                str(last_name).strip(),
                str(first_name).strip(),
                written_status,
            )
        )

    if errors:
        return excel_utils.ParsedFile(headers=school_names, errors=errors)

    return excel_utils.ParsedFile(headers=school_names, rows=data_rows)


@dataclass(frozen=True)
class WrittenStatusesSummary:
    """What write_written_admission_statuses created or skipped."""

    banks_created: int
    schools_created: int
    schools_skipped: int
    students_created: int
    students_skipped: int
    classroom_students_created: int
    classroom_students_skipped: int
    admissions_created: int
    admissions_skipped: int


def write_written_admission_statuses(
    conn, classroom_id: int, files: list[tuple[str, str, list[str], list]]
) -> WrittenStatusesSummary:
    """Write parsed files to the database and return the counts.

    files is a list of (file_name, bank_name, school_names, rows) where rows
    are WrittenStatusRow. Prints a line for each bank and school created.
    """
    bank_cache = {}
    school_cache = {}
    banks_created = 0
    schools_created = 0
    schools_skipped = 0
    students_created = 0
    students_skipped = 0
    classroom_students_created = 0
    classroom_students_skipped = 0
    admissions_created = 0
    admissions_skipped = 0

    for _file_name, bank_name, school_names, data_rows in files:
        bank_id, created = db_utils.get_or_create_bank(conn, bank_name, bank_cache)
        if created:
            banks_created += 1
            print(f"Created bank: {bank_name!r} (id={bank_id})")

        school_ids = []
        for school_name in school_names:
            school_id, created = db_utils.get_or_create_school(
                conn, school_name, bank_id, school_cache
            )
            school_ids.append(school_id)
            if created:
                schools_created += 1
                print(
                    f"  Created school: {school_name!r} (id={school_id}, "
                    f"bank_id={bank_id})"
                )
            else:
                schools_skipped += 1

        for row in data_rows:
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

            for school_id, written_status in zip(school_ids, row.statuses):
                if written_status is None:
                    continue  # no written_status for this student/school
                _, created = db_utils.get_or_create_admission(
                    conn,
                    classroom_student_id,
                    school_id,
                    written_status=written_status,
                )
                if created:
                    admissions_created += 1
                else:
                    admissions_skipped += 1

    return WrittenStatusesSummary(
        banks_created=banks_created,
        schools_created=schools_created,
        schools_skipped=schools_skipped,
        students_created=students_created,
        students_skipped=students_skipped,
        classroom_students_created=classroom_students_created,
        classroom_students_skipped=classroom_students_skipped,
        admissions_created=admissions_created,
        admissions_skipped=admissions_skipped,
    )


def import_written_admission_statuses(year: int, branch: Branch) -> None:
    files = excel_utils.filter_files(InputFolder.WRITTEN_STATUSES_PER_BANK, branch)

    all_errors = []
    parsed = []  # list of (file_name, bank_name, school_names, data_rows)
    for path, bank_name in files:
        result = validate_and_read_file(path)
        if result.errors:
            all_errors.extend(result.errors)
        else:
            parsed.append((path.name, bank_name, result.headers, result.rows))

    excel_utils.raise_if_errors(all_errors)

    with db_utils.transaction() as conn:
        classroom_id = db_utils.get_classroom_id_by_year(conn, year, branch)
        print(f"Using {branch} classroom for year {year} (id={classroom_id})")
        result = write_written_admission_statuses(conn, classroom_id, parsed)

    print(
        f"\nDone. {len(parsed)} file(s) processed.\n"
        f"Banks created: {result.banks_created}.\n"
        f"Schools created: {result.schools_created}, "
        f"skipped: {result.schools_skipped}.\n"
        f"Students created: {result.students_created}, "
        f"skipped: {result.students_skipped}.\n"
        f"Classroom students created: {result.classroom_students_created}, skipped: "
        f"{result.classroom_students_skipped}.\n"
        f"Admissions created: {result.admissions_created}, "
        f"skipped: {result.admissions_skipped}.\n"
    )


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
        import_written_admission_statuses(args.year, branch)
    else:
        for branch in Branch:
            import_written_admission_statuses(args.year, branch)
