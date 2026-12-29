"""Import oral admission statuses into concours_results.db.

Reads ./input/oraux/statuts_par_concours/.

Expected folder content:
    - At least one .xlsx file.
    - Each filename follows the pattern:
        Statuts pour l_admission de la classe {branch}-{branch} pour la banque
        Banque {bank_name} {branch}{optional more characters}.xlsx
      e.g. "Statuts pour l_admission de la classe PC-PC pour la banque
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
        - for each file, find the bank by name (loose match: same words,
          case-insensitive, accent- and punctuation-insensitive count as
          the same school). If no matching bank exists, the file is
          skipped and a warning is recorded (printed in the summary at the
          end) — processing continues with the remaining files.
        - for each data row:
            - find the student (exact match on first_name/last_name) and
              the classroom_student (exact match on classroom_id,
              student_id). Neither is created here — both are expected to
              already exist from earlier imports. If either is missing,
              the row is skipped and an error is recorded (printed at the
              end) — processing continues with the remaining rows.
            - find the admissions record (classroom_student_id, school_id).
              If missing, the admissions update for this row is skipped and
              an error is recorded.
              If found, it is updated (overwritten, not just filled in) with
              the oral_ status from the school-name column if the status is not blank

Usage:
    python -m services.import_oral_admission_statuses 2026 --branch PC
"""

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

from config import InputFolder
from models.admission import Status
from models.classroom import Branch
from services import db_utils, excel_utils

EXPECTED_FIRST_HEADERS = ["Numéro", "Nom", "Prénom"]


@dataclass(frozen=True)
class OralStatusRow:
    """A student row: one oral status cell per school column (None if blank)."""

    row_idx: int
    last_name: str
    first_name: str
    statuses: list


def validate_and_read_file(path: Path) -> excel_utils.ParsedFile:
    """Read the file at path and return validate_rows of its rows."""
    return validate_rows(excel_utils.read_xlsx_rows(path), path.name)


def validate_rows(all_rows: list[tuple], filename: str) -> excel_utils.ParsedFile:
    """Return a ParsedFile with school names as headers.

    rows is a list of OralStatusRow whose statuses are aligned with the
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
        oral_status = [row[i] for i, _ in columns]
        data_rows.append(
            OralStatusRow(
                row_idx, str(last_name).strip(), str(first_name).strip(), oral_status
            )
        )

    if errors:
        return excel_utils.ParsedFile(headers=school_names, errors=errors)

    return excel_utils.ParsedFile(headers=school_names, rows=data_rows)


@dataclass(frozen=True)
class OralStatusesSummary:
    """What write_oral_admission_statuses updated, and what it skipped."""

    admissions_updated: int
    bank_warnings: tuple[str, ...]
    school_warnings: tuple[str, ...]
    row_errors: tuple[str, ...]


def write_oral_admission_statuses(
    conn, classroom_id: int, files: list[tuple[str, str, list[str], list]]
) -> OralStatusesSummary:
    """Update oral statuses on existing admissions and return the outcome.

    files is a list of (file_name, bank_name, school_names, rows) where rows
    are OralStatusRow. A file whose bank isn't found is skipped, and rows
    without a matching student, classroom student or admission are reported
    in row_errors.
    """
    bank_cache = {}
    school_cache = {}
    school_not_found_warnings = []
    bank_not_found_warnings = []
    row_errors = []
    admissions_updated = 0

    for file_name, bank_name, school_names, data_rows in files:
        bank_id = db_utils.find_bank_by_name(conn, bank_name, bank_cache)
        if bank_id is None:
            bank_not_found_warnings.append(
                f"{file_name}: no bank found matching {bank_name!r}. File skipped."
            )
            continue

        school_ids = []
        for school_name in school_names:
            school_id = db_utils.find_school_by_name(conn, school_name, school_cache)
            if school_id is None:
                school_not_found_warnings.append(
                    f"{file_name}: no school found matching {school_name!r}. "
                    "File skipped."
                )
                continue

            school_ids.append(school_id)

        for row in data_rows:
            student_id = db_utils.find_student_by_name(
                conn, row.first_name, row.last_name
            )
            if student_id is None:
                row_errors.append(
                    f"{file_name} row {row.row_idx}: no student found for "
                    f"{row.first_name!r} {row.last_name!r}. Row skipped."
                )
                continue

            classroom_student_id = db_utils.find_classroom_student(
                conn, classroom_id, student_id
            )
            if classroom_student_id is None:
                row_errors.append(
                    f"{file_name} row {row.row_idx}: no classroom_student "
                    "found for "
                    f"{row.first_name!r} {row.last_name!r} in classroom "
                    f"{classroom_id}. Row skipped."
                )
                continue

            for school_id, oral_status in zip(school_ids, row.statuses):
                if oral_status is None:
                    continue  # no oral_status for this student/school

                admission = db_utils.find_admission(
                    conn, classroom_student_id, school_id
                )
                if admission is None:
                    row_errors.append(
                        f"{file_name} row {row.row_idx}: no admissions record "
                        "found for "
                        f"{row.first_name!r} {row.last_name!r} at "
                        f"school_id={school_id}. "
                        f"Admissions update skipped for this row."
                    )
                    continue

                admission_id, _ = admission
                oral_status, rank = parse_admission_status(oral_status)
                db_utils.update_admission(
                    conn, admission_id, oral_status=oral_status, rank=rank
                )
                admissions_updated += 1

    return OralStatusesSummary(
        admissions_updated=admissions_updated,
        bank_warnings=tuple(bank_not_found_warnings),
        school_warnings=tuple(school_not_found_warnings),
        row_errors=tuple(row_errors),
    )


def import_oral_admission_statuses(year: int, branch: Branch) -> None:
    files = excel_utils.filter_files(InputFolder.ORAL_STATUSES_PER_BANK, branch)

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
        print(f"Using classroom for year {year} (id={classroom_id})")
        result = write_oral_admission_statuses(conn, classroom_id, parsed)

    print(
        f"\nDone. {len(parsed)} file(s) processed\n"
        f"Admissions updated: {result.admissions_updated}.\n"
    )


def parse_admission_status(status):
    normalized = db_utils.normalize_name(status)
    match = re.match(r"^classe e (\d+)$", normalized)
    if match:
        return Status.CLASSE, int(match.group(1))
    return status, None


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
        import_oral_admission_statuses(args.year, branch)
    else:
        for branch in Branch:
            import_oral_admission_statuses(args.year, branch)
