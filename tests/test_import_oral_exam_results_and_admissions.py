"""Tests for `services.import_oral_exam_results_and_admissions`."""

import shutil

import pytest

from config import InputFolder
from models.classroom import Branch
from services import db_utils
from services.excel_utils import ParsedFile
from services.import_oral_exam_results_and_admissions import (
    OralRow,
    import_oral_exam_results_and_admissions,
    validate_rows,
    write_oral_exam_results_and_admissions,
)
from tests.helpers import (
    copy_fixture_folder,
    copy_fixture_input,
    import_pipeline_classroom,
    import_pipeline_written_stage,
    query,
    run_write,
    write_workbook,
)

FILENAME = "Résultats de l_admission pour le Centrale Lyon de PC ({}).xlsx"
UNSIZED_FILENAME = FILENAME.format("unsized")
SCHOOL_FILENAME = "Résultats de l_admission pour le {} de PC.xlsx"
LYON_FILENAME = "Résultats de l_admission pour le Centrale Lyon de PC.xlsx"
HEADER = (
    "Numéro",
    "Nom",
    "Prénom",
    "Statut",
    "Rang",
    "Total",
    "Moyenne",
    "Total oral",
    "Total écrit",
)
EXAMS = ["Oral Maths", "Oral Physique"]

ALICE = OralRow(2, "Dupont", "Alice", "classé-e", 3, 40.5, 13.5, 14, [15, 13])
BOB = OralRow(3, "Martin", "Bob", "non classé-e", None, 30, 10, 9.5, [9, 10])


def run_step():
    import_oral_exam_results_and_admissions(2026, Branch.PC)


def write(files):
    return run_write(write_oral_exam_results_and_admissions, files)


def write_lyon(rows):
    return write([("lyon.xlsx", "Centrale Lyon", EXAMS, rows)])


def oral_admissions():
    return query(
        "SELECT s.last_name, sc.name, a.oral_status, a.rank, a.total_points, "
        "a.average, a.oral_points FROM admissions a "
        "JOIN classroom_students cs ON cs.id = a.classroom_student_id "
        "JOIN students s ON s.id = cs.student_id "
        "JOIN schools sc ON sc.id = a.school_id ORDER BY sc.name, s.last_name"
    )


def exam_results():
    return query(
        "SELECT s.last_name, e.name, e.format, er.points FROM exam_results er "
        "JOIN classroom_students cs ON cs.id = er.classroom_student_id "
        "JOIN students s ON s.id = cs.student_id "
        "JOIN exams e ON e.id = er.exam_id WHERE e.format = 'oral' "
        "ORDER BY e.name, s.last_name"
    )


def lyon_admissions():
    return [row for row in oral_admissions() if row[1] == "Centrale Lyon"]


def set_lyon_weight(weight):
    with db_utils.transaction() as conn:
        school_id = db_utils.find_school_by_name(conn, "Centrale Lyon", {})
        db_utils.set_school_oral_weight(conn, school_id, weight)


def lyon_oral_averages():
    return query(
        "SELECT s.last_name, a.oral_average FROM admissions a "
        "JOIN classroom_students cs ON cs.id = a.classroom_student_id "
        "JOIN students s ON s.id = cs.student_id "
        "JOIN schools sc ON sc.id = a.school_id "
        "WHERE sc.name = 'Centrale Lyon' ORDER BY s.last_name"
    )


@pytest.fixture
def previous_steps(data_dir):
    import_pipeline_written_stage(data_dir)


@pytest.fixture
def results_folder(data_dir):
    return data_dir / "input" / InputFolder.ORAL_ADMISSIONS_PER_SCHOOL


class TestMissingOrEmptyFolder:
    def test_missing_folder_raises(self, previous_steps):
        with pytest.raises(FileNotFoundError, match="Missing input folder"):
            run_step()

    def test_folder_without_matching_files_raises(self, previous_steps, results_folder):
        results_folder.mkdir(parents=True)
        (results_folder / "resultats.xlsx").touch()

        with pytest.raises(FileNotFoundError, match="Expected file names"):
            run_step()


class TestFormatErrors:
    @pytest.mark.parametrize(
        ("rows", "message"),
        [
            (
                [("Numéro", "Name") + HEADER[2:], (1, "Dupont", "Alice")],
                "f.xlsx: expected header 'Nom' (loose match), found 'Name'.",
            ),
            (
                [HEADER[:6] + ("Total oral",) + HEADER[7:], (1, "Dupont", "Alice")],
                "f.xlsx: expected header 'Moyenne' (loose match), found 'Total oral'.",
            ),
            (
                [HEADER[:5], (1, "Dupont", "Alice", "classé-e", 3)],
                (
                    "f.xlsx: expected at least 9 columns starting with ['Numéro', "
                    "'Nom', 'Prénom', 'Statut', 'Rang', 'Total', 'Moyenne', "
                    "'Total oral', 'total écrit'], found ['Numéro', 'Nom', 'Prénom', "
                    "'Statut', 'Rang']."
                ),
            ),
            (
                [HEADER, (1, "Dupont", None, "classé-e", 3, 40.5, 13.5, 14, 26.5)],
                "f.xlsx row 2: missing Nom or Prénom (Nom='Dupont', Prénom=None).",
            ),
        ],
        ids=["wrong headers", "wrong loose header", "too few columns", "missing name"],
    )
    def test_each_format_error_is_reported_without_rows(self, rows, message):
        result = validate_rows(rows, "f.xlsx")

        assert result.errors == [message]
        assert result.rows is None


class TestInvalidFiles:
    def test_invalid_file_raises_before_writing_anything(
        self, previous_steps, results_folder
    ):
        before = oral_admissions()
        write_workbook(
            results_folder / FILENAME.format("wrong headers"),
            [("Numéro", "Name") + HEADER[2:], (1, "Dupont", "Alice")],
        )

        with pytest.raises(ValueError, match="expected header 'Nom'") as error:
            run_step()

        assert FILENAME.format("wrong headers") in str(error.value)
        assert oral_admissions() == before
        assert exam_results() == []

    def test_errors_of_all_files_are_gathered_in_one_error(
        self, previous_steps, data_dir, results_folder
    ):
        before = oral_admissions()
        copy_fixture_folder(
            "pipeline", InputFolder.ORAL_ADMISSIONS_PER_SCHOOL, data_dir
        )
        write_workbook(
            results_folder / FILENAME.format("wrong headers"),
            [("Numéro", "Name") + HEADER[2:], (1, "Dupont", "Alice")],
        )
        write_workbook(
            results_folder / FILENAME.format("missing name"),
            [HEADER, (1, "Dupont", None, "classé-e", 3, 40.5, 13.5, 14, 26.5)],
        )

        with pytest.raises(ValueError) as error:
            run_step()

        message = str(error.value)
        assert "(wrong headers).xlsx: expected header 'Nom'" in message
        assert "(missing name).xlsx row 2: missing Nom or Prénom" in message
        assert oral_admissions() == before
        assert exam_results() == []


class TestNoClassroom:
    def test_raises_telling_to_import_students_first(self, data_dir):
        copy_fixture_folder(
            "pipeline", InputFolder.ORAL_ADMISSIONS_PER_SCHOOL, data_dir
        )

        with pytest.raises(ValueError, match="import_classroom_students.py first"):
            run_step()


class TestMissingSchool:
    def test_import_prints_the_warning_of_the_skipped_file(
        self, previous_steps, data_dir, capsys
    ):
        folder = copy_fixture_folder(
            "pipeline", InputFolder.ORAL_ADMISSIONS_PER_SCHOOL, data_dir
        )
        shutil.copy(
            folder / LYON_FILENAME, folder / SCHOOL_FILENAME.format("Mines Paris")
        )
        capsys.readouterr()

        run_step()

        assert (
            f"- {SCHOOL_FILENAME.format('Mines Paris')}: "
            "no school found matching 'Mines Paris'. File skipped."
        ) in capsys.readouterr().out

    def test_import_prints_the_row_errors_of_unknown_students(
        self, previous_steps, results_folder, capsys
    ):
        write_workbook(
            results_folder / LYON_FILENAME,
            [
                HEADER + ("Oral Maths",),
                (4, "Lefèvre", "Dana", "classé-e", 1, 45, 15, 20, 25, 7),
            ],
        )
        capsys.readouterr()

        run_step()

        assert (
            "Row errors:\n"
            f"- {LYON_FILENAME} row 2: no student found for 'Dana' 'Lefèvre'. "
            "Row skipped."
        ) in capsys.readouterr().out

    def test_file_is_skipped_with_a_warning_and_others_are_processed(
        self, previous_steps
    ):
        summary = write(
            [
                ("mines.xlsx", "Mines Paris", EXAMS, [BOB]),
                ("lyon.xlsx", "Centrale Lyon", EXAMS, [ALICE]),
            ]
        )

        assert summary.school_warnings == (
            "mines.xlsx: no school found matching 'Mines Paris'. File skipped.",
        )
        assert summary.admissions_updated == 1
        assert exam_results() == [
            ("Dupont", "Oral Maths", "oral", 15),
            ("Dupont", "Oral Physique", "oral", 13),
        ]

    def test_without_any_school_nothing_is_imported(self, data_dir):
        import_pipeline_classroom()

        summary = write_lyon([ALICE])

        assert query("SELECT * FROM exams") == []
        assert summary.school_warnings == (
            "lyon.xlsx: no school found matching 'Centrale Lyon'. File skipped.",
        )


class TestParsing:
    def test_rows_shorter_than_the_header_read_as_padded_with_blanks(self):
        padded = (1, "Dupont", "Alice") + (None,) * (len(HEADER) - 3)

        assert validate_rows([HEADER, (1, "Dupont", "Alice")], "f.xlsx") == (
            validate_rows([HEADER, padded], "f.xlsx")
        )

    @pytest.mark.parametrize(
        "rows",
        [[], [HEADER], [(None, None), (None, None)]],
        ids=["no rows", "header only", "blank cells"],
    )
    def test_file_without_data_is_empty(self, rows):
        assert validate_rows(rows, "f.xlsx") == ParsedFile(is_empty=True)

    def test_loose_header_blank_cells_and_blank_rows_are_read(self):
        rows = [
            HEADER[:8] + ("total ecrit", "Oral Maths", "Oral Physique"),
            (1, "Dupont", "Alice", "classé-e", 3, 40.5, 13.5, None, 26.5, 15, None),
            (None,) * 11,
            (2, "Durand", "Chloé", None, None, None, None, None, 13, 11, None),
        ]

        assert validate_rows(rows, "f.xlsx") == ParsedFile(
            headers=["Oral Maths", "Oral Physique"],
            rows=[
                OralRow(
                    2, "Dupont", "Alice", "classé-e", 3, 40.5, 13.5, None, [15, None]
                ),
                OralRow(4, "Durand", "Chloé", None, None, None, None, None, [11, None]),
            ],
        )


class TestBlankHeaderColumn:
    def test_blank_header_column_is_skipped_without_shifting_exams(self):
        rows = [
            HEADER + ("Oral Maths", None, "Oral Physique"),
            (1, "Dupont", "Alice", "classé-e", 3, 40.5, 13.5, 14, 26.5, 15, None, 13),
        ]

        result = validate_rows(rows, "f.xlsx")

        assert result.headers == ["Oral Maths", "Oral Physique"]
        assert result.rows == [ALICE]


class TestUnsizedSheets:
    def test_rows_shorter_than_the_header_are_read(self, previous_steps, data_dir):
        copy_fixture_input(
            "edge/unsized_sheets", data_dir, only=(FILENAME.format("unsized"),)
        )

        run_step()

        assert exam_results() == [
            ("Dupont", "Oral Maths", "oral", 15),
            ("Martin", "Oral Maths", "oral", 9),
            ("Dupont", "Oral Physique", "oral", 13),
        ]


class TestEmptyFiles:
    def test_empty_files_are_skipped_silently(
        self, previous_steps, data_dir, results_folder, capsys
    ):
        copy_fixture_folder(
            "pipeline", InputFolder.ORAL_ADMISSIONS_PER_SCHOOL, data_dir
        )
        write_workbook(results_folder / FILENAME.format("empty"), [])
        write_workbook(results_folder / FILENAME.format("header only"), [HEADER])
        capsys.readouterr()

        run_step()

        out = capsys.readouterr().out
        assert "Done. 1 file(s) processed, 2 empty file(s) skipped." in out
        assert "Admissions updated: 2." in out

    def test_nothing_is_written_when_there_is_no_file_to_write(self, previous_steps):
        before = oral_admissions()

        summary = write([])

        assert oral_admissions() == before
        assert summary.admissions_updated == 0
        assert summary.results_created == 0


class TestWriting:
    def test_unknown_students_are_not_created_and_reported_as_row_errors(
        self, previous_steps
    ):
        dana = OralRow(6, "Lefèvre", "Dana", "classé-e", 1, 45, 15, 20, [7, 5])

        summary = write_lyon([ALICE, dana])

        assert query("SELECT last_name FROM students ORDER BY last_name") == [
            ("Dupont",),
            ("Durand",),
            ("Martin",),
        ]
        assert summary.row_errors == (
            "lyon.xlsx row 6: no student found for 'Dana' 'Lefèvre'. Row skipped.",
        )

    def test_student_without_admission_is_reported_but_still_gets_exam_results(
        self, previous_steps
    ):
        with db_utils.transaction() as conn:
            conn.execute(
                "DELETE FROM admissions WHERE school_id = "
                "(SELECT id FROM schools WHERE name = 'Centrale Lyon') "
                "AND classroom_student_id = (SELECT cs.id FROM classroom_students cs "
                "JOIN students s ON s.id = cs.student_id WHERE s.last_name = 'Dupont')"
            )

        summary = write_lyon([ALICE, BOB])

        assert [row for row in lyon_admissions() if row[0] == "Dupont"] == []
        assert ("Dupont", "Oral Maths", "oral", 15) in exam_results()
        [error] = summary.row_errors
        assert "row 2: no admissions record found for 'Alice' 'Dupont'" in error
        assert summary.admissions_updated == 1

    def test_grand_admissible_exempt_from_orals_has_no_oral_points(
        self, previous_steps
    ):
        alice = OralRow(2, "Dupont", "Alice", "classé-e", 3, 26.5, 8, None, [None] * 2)

        write_lyon([alice])

        dupont = ("Dupont", "Centrale Lyon", "classé-e", 3, 26.5, 8, None)
        assert dupont in lyon_admissions()

    def test_oral_points_fall_back_to_total_minus_written_points(self, previous_steps):
        alice = OralRow(2, "Dupont", "Alice", "classé-e", 3, 40.5, 13.5, None, [15, 13])
        bob = OralRow(3, "Martin", "Bob", "non classé-e", None, 30, 10, None, [9, 10])
        chloe = OralRow(4, "Durand", "Chloé", None, None, None, None, None, [None] * 2)

        write_lyon([alice, bob, chloe])

        assert lyon_admissions() == [
            ("Dupont", "Centrale Lyon", "classé-e", 3, 40.5, 13.5, 14),
            ("Durand", "Centrale Lyon", None, None, None, None, None),
            ("Martin", "Centrale Lyon", "non classé-e", None, 30, 10, 9.5),
        ]

    def test_exam_column_blank_for_all_known_students_creates_no_exam(
        self, previous_steps
    ):
        alice = OralRow(2, "Dupont", "Alice", "classé-e", 3, 40.5, 13.5, 14, [15, None])
        dana = OralRow(6, "Lefèvre", "Dana", "classé-e", 1, 45, 15, 20, [7, 5])

        write_lyon([alice, dana])

        assert query("SELECT name FROM exams WHERE format = 'oral'") == [
            ("Oral Maths",)
        ]
        assert exam_results() == [("Dupont", "Oral Maths", "oral", 15)]

    def test_rerun_overwrites_admissions_cannot_clear_fields_and_keeps_results(
        self, previous_steps
    ):
        write_lyon([ALICE, BOB])
        changed = OralRow(2, "Dupont", "Alice", "classé-e", 1, 50, None, 14, [1, 13])

        summary = write_lyon([changed, BOB])

        dupont = [row for row in lyon_admissions() if row[0] == "Dupont"]
        assert dupont == [("Dupont", "Centrale Lyon", "classé-e", 1, 50, 13.5, 14)]
        assert ("Dupont", "Oral Maths", "oral", 15) in exam_results()
        assert len(exam_results()) == 4
        assert summary.exams_created == 0
        assert summary.results_created == 0
        assert summary.results_skipped == 4


class TestOralAverages:
    def test_is_blank_when_the_school_has_no_weight(self, previous_steps):
        write_lyon([ALICE, BOB])

        assert lyon_oral_averages() == [
            ("Dupont", None),
            ("Durand", None),
            ("Martin", None),
        ]

    def test_is_blank_for_a_student_without_oral_points(self, previous_steps):
        set_lyon_weight(2)

        write_lyon([ALICE])

        assert ("Durand", None) in lyon_oral_averages()

    def test_zero_oral_points_give_an_average_of_zero(self, previous_steps):
        set_lyon_weight(2)
        alice = OralRow(2, "Dupont", "Alice", "classé-e", 3, 26.5, 8, 0, [0, 0])

        write_lyon([alice])

        assert ("Dupont", 0) in lyon_oral_averages()

    def test_is_cleared_when_the_weight_is_blanked(self, previous_steps):
        set_lyon_weight(2)
        write_lyon([ALICE])
        set_lyon_weight(None)

        write_lyon([ALICE])

        assert ("Dupont", None) in lyon_oral_averages()

    def test_other_classrooms_are_left_untouched(self, previous_steps):
        set_lyon_weight(2)
        with db_utils.transaction() as conn:
            other_classroom_id, _ = db_utils.get_or_create_classroom(
                conn, 2025, Branch.PC
            )
            student_id, _ = db_utils.get_or_create_student(conn, "Dan", "Petit")
            classroom_student_id, _ = db_utils.get_or_create_classroom_student(
                conn, other_classroom_id, student_id
            )
            school_id = db_utils.find_school_by_name(conn, "Centrale Lyon", {})
            admission_id, _ = db_utils.get_or_create_admission(
                conn, classroom_student_id, school_id, written_status="admissible"
            )
            db_utils.update_admission(conn, admission_id, oral_points=10)

        write_lyon([ALICE])

        assert ("Petit", None) in lyon_oral_averages()

    def test_uses_the_oral_points_computed_from_the_total(self, previous_steps):
        set_lyon_weight(2)
        alice = OralRow(2, "Dupont", "Alice", "classé-e", 3, 40.5, 13.5, None, [15, 13])

        write_lyon([alice])

        assert ("Dupont", 7) in lyon_oral_averages()

    def test_divides_oral_points_by_the_school_weight(self, previous_steps):
        set_lyon_weight(2)

        write_lyon([ALICE, BOB])

        assert lyon_oral_averages() == [
            ("Dupont", 7),
            ("Durand", None),
            ("Martin", 4.75),
        ]


class TestHappyPath:
    def test_sets_oral_admission_fields_and_oral_exam_results(
        self, previous_steps, data_dir, capsys
    ):
        copy_fixture_folder(
            "pipeline", InputFolder.ORAL_ADMISSIONS_PER_SCHOOL, data_dir
        )
        capsys.readouterr()

        run_step()

        assert oral_admissions() == [
            ("Dupont", "Centrale Lyon", "classé-e", 3, 40.5, 13.5, 14),
            ("Durand", "Centrale Lyon", None, None, None, None, None),
            ("Martin", "Centrale Lyon", "non classé-e", None, 30, 10, 9.5),
            ("Dupont", "Centrale Nantes", None, None, None, None, None),
            ("Durand", "Centrale Nantes", None, None, None, None, None),
            ("Martin", "Centrale Nantes", None, None, None, None, None),
        ]
        assert exam_results() == [
            ("Dupont", "Oral Maths", "oral", 15),
            ("Martin", "Oral Maths", "oral", 9),
            ("Dupont", "Oral Physique", "oral", 13),
            ("Martin", "Oral Physique", "oral", 10),
        ]
        out = capsys.readouterr().out
        assert "Done. 1 file(s) processed, 0 empty file(s) skipped." in out
        assert "Admissions updated: 2." in out
        assert "Exams created: 2, skipped: 0." in out
        assert "Exam results created: 4, skipped: 0." in out
        assert "Row errors" not in out
