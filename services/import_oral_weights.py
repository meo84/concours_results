"""Import each school's total oral weight into concours_results.db.

Reads ./input/oral_weights.xlsx.

Expected file content:
    - The column headers must be exactly: Bank, School, oral_weights_total.
    - Each row gives a school name and its weight: a whole number from 1 to
      100, or blank when unknown.

Requires the schools to have been created by the written imports.

Behavior:
    - Missing file -> raise FileNotFoundError.
    - Empty file, wrong headers, invalid weight, missing school name or school
      listed twice -> raise ValueError listing every issue found, before saving
      anything.
    - Valid file -> save each school's weight (a blank cell clears it). Schools
      are found by name (loose match); those not in the database are skipped.

Usage:
    python -m services.import_oral_weights
"""

from dataclasses import dataclass

import config
from models.text import normalize_name
from services import db_utils, excel_utils

EXPECTED_HEADERS = ["Bank", "School", "oral_weights_total"]


@dataclass(frozen=True)
class OralWeightRow:
    """A school row of the oral weights file (weight None for a blank cell)."""

    row_idx: int
    school_name: str
    weight: int | None


def _is_valid_weight(weight) -> bool:
    return weight is None or (type(weight) is int and 1 <= weight <= 100)


def _duplicate_school_errors(rows: list[OralWeightRow], filename: str) -> list[str]:
    errors = []
    first_row_by_school = {}
    for row in rows:
        school = normalize_name(row.school_name)
        if school in first_row_by_school:
            errors.append(
                f"{filename} row {row.row_idx}: school {row.school_name!r} is already "
                f"listed in row {first_row_by_school[school]}."
            )
        else:
            first_row_by_school[school] = row.row_idx
    return errors


def validate_rows(all_rows: list[tuple], filename: str) -> excel_utils.ParsedFile:
    """Return a ParsedFile whose rows is a list of OralWeightRow.

    On any format error, rows is None.
    """
    all_rows = excel_utils.pad_rows(all_rows)
    empty_file_error = excel_utils.validate_non_empty_file(all_rows, filename)
    if empty_file_error:
        return excel_utils.ParsedFile(errors=[empty_file_error])

    headers = excel_utils.normalize_header_row(all_rows[0])
    if headers != EXPECTED_HEADERS:
        error = f"{filename}: expected headers {EXPECTED_HEADERS}, found {headers}."
        return excel_utils.ParsedFile(errors=[error])

    errors = []
    rows = []
    for row_idx, row in enumerate(all_rows[1:], start=2):
        if all(value is None for value in row):
            continue
        school, weight = row[1:3]
        school_name = str(school or "").strip()
        if school_name:
            rows.append(OralWeightRow(row_idx, school_name, weight))
        else:
            errors.append(f"{filename} row {row_idx}: missing School.")
        if not _is_valid_weight(weight):
            errors.append(
                f"{filename} row {row_idx}: weight must be a whole number from 1 to "
                f"100 or blank, found {weight!r}."
            )
    errors.extend(_duplicate_school_errors(rows, filename))

    if errors:
        return excel_utils.ParsedFile(errors=errors)

    return excel_utils.ParsedFile(rows=rows)


def write_oral_weights(conn, rows: list[OralWeightRow]) -> int:
    """Save the weight of each known school and return how many were saved."""
    school_cache = {}
    updated = 0
    for row in rows:
        school_id = db_utils.find_school_by_name(conn, row.school_name, school_cache)
        if school_id is None:
            continue
        db_utils.set_school_oral_weight(conn, school_id, row.weight)
        updated += 1
    return updated


def import_oral_weights() -> None:
    path = config.paths.oral_weights
    if not path.is_file():
        raise FileNotFoundError(
            f"Missing oral weights file: {path}. Please add it to the input folder."
        )
    result = validate_rows(excel_utils.read_xlsx_rows(path), path.name)

    excel_utils.raise_if_errors(result.errors)

    with db_utils.transaction() as conn:
        updated = write_oral_weights(conn, result.rows)

    print(f"Oral weights saved for {updated} school(s).")


if __name__ == "__main__":
    import_oral_weights()
