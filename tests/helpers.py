"""Helpers shared by the tests."""

import shutil
import sqlite3
from pathlib import Path

import openpyxl

import config
from config import InputFolder
from models.classroom import Branch
from services import db_utils
from services.import_classroom_students import import_classroom_students
from services.import_oral_admission_statuses import import_oral_admission_statuses
from services.import_oral_exam_results_and_admissions import (
    import_oral_exam_results_and_admissions,
)
from services.import_oral_weights import import_oral_weights
from services.import_written_admission_scores import import_written_admission_scores
from services.import_written_admission_statuses import (
    import_written_admission_statuses,
)
from services.import_written_exam_results import import_written_exam_results

FIXTURES = Path(__file__).parent / "fixtures"


def copy_fixture_input(
    name: str, data_dir: Path, only: tuple[str, ...] | None = None
) -> Path:
    """Copy the fixture's `input` tree into the test root and return it.

    The tree is merged into any existing `input` folder. With `only`, files
    whose name isn't listed are left out.
    """

    def skip_unlisted_files(directory, names):
        if only is None:
            return []
        return [n for n in names if (Path(directory) / n).is_file() and n not in only]

    return shutil.copytree(
        FIXTURES / name / "input",
        data_dir / "input",
        ignore=skip_unlisted_files,
        dirs_exist_ok=True,
    )


def copy_fixture_folder(name: str, folder: InputFolder, data_dir: Path) -> Path:
    """Copy one input folder of the fixture into the test root."""
    return shutil.copytree(
        FIXTURES / name / "input" / folder,
        data_dir / "input" / folder,
        dirs_exist_ok=True,
    )


def write_workbook(path: Path, rows: list[tuple]) -> Path:
    """Write rows to a one-sheet workbook at path, creating its folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook = openpyxl.Workbook()
    for row in rows:
        workbook.active.append(row)
    workbook.save(path)
    return path


def run_write(write_function, files: list[tuple]):
    """Call a step's write function on the PC 2026 classroom and commit."""
    with db_utils.transaction() as conn:
        classroom_id = db_utils.get_classroom_id_by_year(conn, 2026, Branch.PC)
        return write_function(conn, classroom_id, files)


def sheet_values(workbook_path: Path, sheet_name: str) -> list[tuple]:
    """Return the cell values of a worksheet, one tuple per row."""
    wb = openpyxl.load_workbook(workbook_path)
    try:
        return list(wb[sheet_name].iter_rows(values_only=True))
    finally:
        wb.close()


def query(sql: str, params: tuple = ()) -> list[tuple]:
    """Run a read-only query on the test database and return its rows."""
    conn = sqlite3.connect(config.paths.db)
    try:
        return [tuple(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def import_pipeline_classroom() -> None:
    """Run the students import on the pipeline fixture's PC 2026 classroom."""
    import_classroom_students(
        2026, FIXTURES / "pipeline" / "input" / "students_2026.xlsx", Branch.PC
    )


def import_pipeline_written_statuses(data_dir: Path) -> None:
    """Run the written statuses import on the pipeline fixture."""
    copy_fixture_folder("pipeline", InputFolder.WRITTEN_STATUSES_PER_BANK, data_dir)
    import_written_admission_statuses(2026, Branch.PC)


def import_pipeline_written_stage(data_dir: Path) -> None:
    """Run the four written steps on the pipeline fixture."""
    import_pipeline_classroom()
    import_pipeline_written_statuses(data_dir)
    copy_fixture_folder("pipeline", InputFolder.WRITTEN_EXAM_RESULTS, data_dir)
    import_written_exam_results(2026, Branch.PC)
    copy_fixture_folder("pipeline", InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL, data_dir)
    import_written_admission_scores(2026, Branch.PC)


def import_pipeline_oral_stage(data_dir: Path) -> None:
    """Run the three oral steps on the pipeline fixture."""
    copy_fixture_input("pipeline", data_dir, only=(config.paths.oral_weights.name,))
    import_oral_weights()
    copy_fixture_folder("pipeline", InputFolder.ORAL_STATUSES_PER_BANK, data_dir)
    import_oral_admission_statuses(2026, Branch.PC)
    copy_fixture_folder("pipeline", InputFolder.ORAL_ADMISSIONS_PER_SCHOOL, data_dir)
    import_oral_exam_results_and_admissions(2026, Branch.PC)
