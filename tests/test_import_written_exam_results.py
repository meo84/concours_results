"""Tests for `services.import_written_exam_results`."""

import shutil

import pytest

from config import InputFolder
from models.classroom import Branch
from services.excel_utils import ParsedFile
from services.import_written_exam_results import (
    ExamResultsRow,
    import_written_exam_results,
    validate_rows,
    write_written_exam_results,
)
from tests.helpers import (
    copy_fixture_folder,
    import_pipeline_classroom,
    import_pipeline_written_statuses,
    query,
    run_write,
    write_workbook,
)

FILENAME = "Résultats de la classe PC-PC pour la Banque Centrale PC ({}).xlsx"
BANK_FILENAME = "Résultats de la classe PC-PC pour la Banque {} PC.xlsx"
HEADER = ("Numéro", "Nom", "Prénom", "Maths 1", "Physique")

ALICE = ExamResultsRow(2, "Dupont", "Alice", [12.5, 14])
BOB = ExamResultsRow(3, "Martin", "Bob", [9, 11.5])
DANA = ExamResultsRow(4, "Lefèvre", "Dana", [8, 9])


def run_step():
    import_written_exam_results(2026, Branch.PC)


def write(files):
    return run_write(write_written_exam_results, files)


def exam_results():
    return query(
        "SELECT s.last_name, e.name, e.format, er.points FROM exam_results er "
        "JOIN classroom_students cs ON cs.id = er.classroom_student_id "
        "JOIN students s ON s.id = cs.student_id "
        "JOIN exams e ON e.id = er.exam_id ORDER BY e.name, s.last_name"
    )


@pytest.fixture
def previous_steps(data_dir):
    import_pipeline_classroom()
    import_pipeline_written_statuses(data_dir)


@pytest.fixture
def results_folder(data_dir):
    return data_dir / "input" / InputFolder.WRITTEN_EXAM_RESULTS


class TestMissingOrEmptyFolder:
    def test_missing_folder_raises(self, previous_steps):
        with pytest.raises(FileNotFoundError, match="Missing input folder"):
            run_step()

    def test_folder_without_matching_files_raises(self, previous_steps, results_folder):
        results_folder.mkdir(parents=True)
        (results_folder / "notes.xlsx").touch()

        with pytest.raises(FileNotFoundError, match="Expected file names"):
            run_step()


class TestFormatErrors:
    @pytest.mark.parametrize(
        ("rows", "message"),
        [
            (
                [("Numéro", "Name", "Prénom", "Maths 1"), (1, "Dupont", "Alice")],
                (
                    "f.xlsx: expected first 3 headers ['Numéro', 'Nom', 'Prénom'], "
                    "found ['Numéro', 'Name', 'Prénom']."
                ),
            ),
            (
                [("Numéro", "Nom"), (1, "Dupont")],
                (
                    "f.xlsx: expected first 3 headers ['Numéro', 'Nom', 'Prénom'], "
                    "found ['Numéro', 'Nom']."
                ),
            ),
            (
                [("Numéro", "Nom", "Prénom"), (1, "Dupont", "Alice")],
                "f.xlsx: no exam columns found after 'Prénom'.",
            ),
            (
                [HEADER, (1, "Dupont", None, 12.5, 14)],
                "f.xlsx row 2: missing Nom or Prénom (Nom='Dupont', Prénom=None).",
            ),
            ([], "f.xlsx: file is empty"),
        ],
        ids=["wrong headers", "too few columns", "no exams", "missing name", "empty"],
    )
    def test_each_format_error_is_reported_without_rows(self, rows, message):
        result = validate_rows(rows, "f.xlsx")

        assert result.errors == [message]
        assert result.rows is None


class TestInvalidFiles:
    def test_invalid_file_raises_before_writing_anything(
        self, previous_steps, results_folder
    ):
        write_workbook(
            results_folder / FILENAME.format("wrong headers"),
            [("Numéro", "Name", "Prénom", "Maths 1"), (1, "Dupont", "Alice", 12.5)],
        )

        with pytest.raises(ValueError, match="expected first 3 headers") as error:
            run_step()

        assert FILENAME.format("wrong headers") in str(error.value)
        assert query("SELECT * FROM exams") == []
        assert query("SELECT * FROM exam_results") == []

    def test_errors_of_all_files_are_gathered_in_one_error(
        self, previous_steps, data_dir, results_folder
    ):
        copy_fixture_folder("pipeline", InputFolder.WRITTEN_EXAM_RESULTS, data_dir)
        write_workbook(
            results_folder / FILENAME.format("wrong headers"),
            [("Numéro", "Name", "Prénom", "Maths 1")],
        )
        write_workbook(
            results_folder / FILENAME.format("missing name"),
            [("Numéro", "Nom", "Prénom", "Maths 1"), (1, "Dupont", None, 12.5)],
        )

        with pytest.raises(ValueError) as error:
            run_step()

        message = str(error.value)
        assert "(wrong headers).xlsx: expected first 3 headers" in message
        assert "(missing name).xlsx row 2: missing Nom or Prénom" in message
        assert query("SELECT * FROM exams") == []
        assert query("SELECT * FROM exam_results") == []


class TestNoClassroom:
    def test_raises_telling_to_import_students_first(self, data_dir):
        copy_fixture_folder("pipeline", InputFolder.WRITTEN_EXAM_RESULTS, data_dir)

        with pytest.raises(ValueError, match="import_classroom_students.py first"):
            run_step()

        assert query("SELECT * FROM exams") == []


class TestMissingBank:
    def test_import_prints_the_warning_of_the_skipped_file(
        self, previous_steps, data_dir, capsys
    ):
        folder = copy_fixture_folder(
            "pipeline", InputFolder.WRITTEN_EXAM_RESULTS, data_dir
        )
        shutil.copy(
            folder / BANK_FILENAME.format("Centrale"),
            folder / BANK_FILENAME.format("Mines-Ponts"),
        )
        capsys.readouterr()

        run_step()

        assert (
            f"- {BANK_FILENAME.format('Mines-Ponts')}: "
            "no bank found matching 'Mines-Ponts'. File skipped."
        ) in capsys.readouterr().out

    def test_file_is_skipped_with_a_warning_and_others_are_processed(
        self, previous_steps
    ):
        summary = write(
            [
                ("mines.xlsx", "Mines-Ponts", ["Maths 1", "Physique"], [BOB]),
                ("centrale.xlsx", "Centrale", ["Maths 1", "Physique"], [ALICE]),
            ]
        )

        assert summary.warnings == (
            "mines.xlsx: no bank found matching 'Mines-Ponts'. File skipped.",
        )
        assert query("SELECT name FROM banks") == [("Centrale",)]
        assert exam_results() == [
            ("Dupont", "Maths 1", "written", 12.5),
            ("Dupont", "Physique", "written", 14),
        ]

    def test_without_any_bank_nothing_is_imported(self, data_dir):
        import_pipeline_classroom()

        summary = write([("f.xlsx", "Centrale", ["Maths 1", "Physique"], [ALICE])])

        assert query("SELECT * FROM exams") == []
        assert summary.warnings == (
            "f.xlsx: no bank found matching 'Centrale'. File skipped.",
        )


class TestParsing:
    def test_rows_shorter_than_the_header_read_as_padded_with_blanks(self):
        padded = (1, "Dupont", "Alice") + (None,) * (len(HEADER) - 3)

        assert validate_rows([HEADER, (1, "Dupont", "Alice")], "f.xlsx") == (
            validate_rows([HEADER, padded], "f.xlsx")
        )

    def test_blank_rows_are_skipped_and_blank_cells_are_none(self):
        rows = [
            HEADER,
            (1, "Dupont", "Alice", 12.5, None),
            (None, None, None, None, None),
            (2, "Lefèvre", "Dana", 8, 9),
        ]

        assert validate_rows(rows, "f.xlsx") == ParsedFile(
            headers=["Maths 1", "Physique"],
            rows=[
                ExamResultsRow(2, "Dupont", "Alice", [12.5, None]),
                ExamResultsRow(4, "Lefèvre", "Dana", [8, 9]),
            ],
        )


class TestBlankHeaderColumn:
    def test_blank_header_column_is_skipped_without_shifting_exams(self):
        rows = [
            ("Numéro", "Nom", "Prénom", "Maths 1", None, "Physique"),
            (1, "Dupont", "Alice", 12.5, None, 14),
        ]

        result = validate_rows(rows, "f.xlsx")

        assert result.headers == ["Maths 1", "Physique"]
        assert result.rows == [ExamResultsRow(2, "Dupont", "Alice", [12.5, 14])]


class TestWriting:
    def test_blank_cells_create_no_result(self, previous_steps):
        blank_physique = ExamResultsRow(2, "Dupont", "Alice", [12.5, None])

        summary = write(
            [("f.xlsx", "Centrale", ["Maths 1", "Physique"], [blank_physique, DANA])]
        )

        assert exam_results() == [
            ("Dupont", "Maths 1", "written", 12.5),
            ("Lefèvre", "Maths 1", "written", 8),
            ("Lefèvre", "Physique", "written", 9),
        ]
        assert summary.results_created == 3

    def test_unknown_students_are_created_as_non_redoublants(self, previous_steps):
        summary = write(
            [("f.xlsx", "Centrale", ["Maths 1", "Physique"], [ALICE, DANA])]
        )

        assert query(
            "SELECT s.first_name, cs.repeating FROM classroom_students cs "
            "JOIN students s ON s.id = cs.student_id ORDER BY s.last_name"
        ) == [("Alice", 0), ("Chloé", 0), ("Dana", 0), ("Bob", 1)]
        assert summary.students_created == 1
        assert summary.students_skipped == 1

    def test_rerun_keeps_the_original_points(self, previous_steps):
        names = ["Maths 1", "Physique"]
        write([("f.xlsx", "Centrale", names, [ALICE, BOB])])
        before = exam_results()
        changed = ExamResultsRow(2, "Dupont", "Alice", [19, 14])

        summary = write([("f.xlsx", "Centrale", names, [changed, BOB])])

        assert exam_results() == before
        assert summary.exams_created == 0
        assert summary.exams_skipped == 2
        assert summary.results_created == 0
        assert summary.results_skipped == 4


class TestHappyPath:
    def test_creates_written_exams_and_results(self, previous_steps, data_dir, capsys):
        copy_fixture_folder("pipeline", InputFolder.WRITTEN_EXAM_RESULTS, data_dir)
        capsys.readouterr()

        run_step()

        assert query(
            "SELECT e.name, e.format, b.name FROM exams e "
            "JOIN banks b ON b.id = e.bank_id ORDER BY e.name"
        ) == [
            ("Maths 1", "written", "Centrale"),
            ("Physique", "written", "Centrale"),
        ]
        assert exam_results() == [
            ("Dupont", "Maths 1", "written", 12.5),
            ("Durand", "Maths 1", "written", 6),
            ("Martin", "Maths 1", "written", 9),
            ("Dupont", "Physique", "written", 14),
            ("Durand", "Physique", "written", 7),
            ("Martin", "Physique", "written", 11.5),
        ]
        out = capsys.readouterr().out
        assert "Done. 1 file(s) processed." in out
        assert "Exams created: 2, skipped: 0." in out
        assert "Students created: 0, skipped: 3." in out
        assert "Classroom students created: 0, skipped: 3." in out
        assert "Exam results created: 6, skipped: 0." in out
        assert "Warnings" not in out
