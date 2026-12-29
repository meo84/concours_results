"""Tests for `services.import_oral_admission_statuses`."""

import pytest

from config import InputFolder
from models.classroom import Branch
from services import db_utils
from services.excel_utils import ParsedFile
from services.import_oral_admission_statuses import (
    OralStatusRow,
    import_oral_admission_statuses,
    validate_rows,
    write_oral_admission_statuses,
)
from tests.helpers import (
    copy_fixture_folder,
    import_pipeline_classroom,
    import_pipeline_written_statuses,
    query,
    run_write,
    write_workbook,
)

FILENAME = (
    "Statuts pour l_admission de la classe PC-PC pour la banque "
    "Banque Centrale PC ({}).xlsx"
)
HEADER = ("Numéro", "Nom", "Prénom", "Centrale Lyon")

ALICE = OralStatusRow(2, "Dupont", "Alice", ["classé-e"])
BOB = OralStatusRow(3, "Martin", "Bob", ["non classé-e"])


def run_step():
    import_oral_admission_statuses(2026, Branch.PC)


def write(files):
    return run_write(write_oral_admission_statuses, files)


def oral_statuses():
    return query(
        "SELECT s.last_name, sc.name, a.oral_status, a.rank FROM admissions a "
        "JOIN classroom_students cs ON cs.id = a.classroom_student_id "
        "JOIN students s ON s.id = cs.student_id "
        "JOIN schools sc ON sc.id = a.school_id ORDER BY sc.name, s.last_name"
    )


def lyon_statuses():
    return [row for row in oral_statuses() if row[1] == "Centrale Lyon"]


@pytest.fixture
def previous_steps(data_dir):
    import_pipeline_classroom()
    import_pipeline_written_statuses(data_dir)


@pytest.fixture
def statuses_folder(data_dir):
    return data_dir / "input" / InputFolder.ORAL_STATUSES_PER_BANK


class TestMissingOrEmptyFolder:
    def test_missing_folder_raises(self, previous_steps):
        with pytest.raises(FileNotFoundError, match="Missing input folder"):
            run_step()

    def test_folder_without_matching_files_raises(
        self, previous_steps, statuses_folder
    ):
        statuses_folder.mkdir(parents=True)
        (statuses_folder / "statuts.xlsx").touch()

        with pytest.raises(FileNotFoundError, match="Expected file names"):
            run_step()


class TestFormatErrors:
    @pytest.mark.parametrize(
        ("rows", "message"),
        [
            (
                [("Numéro", "Name", "Prénom", "Centrale Lyon"), (1, "Dupont", "Alice")],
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
                "f.xlsx: no school columns found after 'Prénom'.",
            ),
            (
                [HEADER, (1, "Dupont", None, "classé-e")],
                "f.xlsx row 2: missing Nom or Prénom (Nom='Dupont', Prénom=None).",
            ),
            ([], "f.xlsx: file is empty"),
        ],
        ids=["wrong headers", "too few columns", "no schools", "missing name", "empty"],
    )
    def test_each_format_error_is_reported_without_rows(self, rows, message):
        result = validate_rows(rows, "f.xlsx")

        assert result.errors == [message]
        assert result.rows is None


class TestInvalidFiles:
    def test_invalid_file_raises_before_writing_anything(
        self, previous_steps, statuses_folder
    ):
        before = oral_statuses()
        write_workbook(
            statuses_folder / FILENAME.format("wrong headers"),
            [("Numéro", "Name", "Prénom", "Centrale Lyon"), (1, "Dupont", "Alice")],
        )

        with pytest.raises(ValueError, match="expected first 3 headers") as error:
            run_step()

        assert FILENAME.format("wrong headers") in str(error.value)
        assert oral_statuses() == before

    def test_errors_of_all_files_are_gathered_in_one_error(
        self, previous_steps, data_dir, statuses_folder
    ):
        before = oral_statuses()
        copy_fixture_folder("pipeline", InputFolder.ORAL_STATUSES_PER_BANK, data_dir)
        write_workbook(
            statuses_folder / FILENAME.format("wrong headers"),
            [("Numéro", "Name", "Prénom", "Centrale Lyon")],
        )
        write_workbook(statuses_folder / FILENAME.format("empty"), [])

        with pytest.raises(ValueError) as error:
            run_step()

        message = str(error.value)
        assert "(wrong headers).xlsx: expected first 3 headers" in message
        assert "(empty).xlsx: file is empty" in message
        assert oral_statuses() == before


class TestNoClassroom:
    def test_raises_telling_to_import_students_first(self, data_dir):
        copy_fixture_folder("pipeline", InputFolder.ORAL_STATUSES_PER_BANK, data_dir)

        with pytest.raises(ValueError, match="import_classroom_students.py first"):
            run_step()


class TestMissingBankOrSchool:
    def test_file_of_an_unknown_bank_is_skipped_and_others_are_processed(
        self, previous_steps
    ):
        other_alice = OralStatusRow(2, "Dupont", "Alice", ["classé-e 1"])

        summary = write(
            [
                ("mines.xlsx", "Mines-Ponts", ["Centrale Lyon"], [other_alice]),
                ("centrale.xlsx", "Centrale", ["Centrale Lyon"], [ALICE, BOB]),
            ]
        )

        assert summary.bank_warnings == (
            "mines.xlsx: no bank found matching 'Mines-Ponts'. File skipped.",
        )
        assert lyon_statuses() == [
            ("Dupont", "Centrale Lyon", "classé-e", None),
            ("Durand", "Centrale Lyon", None, None),
            ("Martin", "Centrale Lyon", "non classé-e", None),
        ]

    def test_without_any_bank_nothing_is_updated(self, data_dir):
        import_pipeline_classroom()

        summary = write([("f.xlsx", "Centrale", ["Centrale Lyon"], [ALICE])])

        assert query("SELECT * FROM admissions") == []
        assert summary.bank_warnings == (
            "f.xlsx: no bank found matching 'Centrale'. File skipped.",
        )

    def test_unknown_school_is_reported(self, previous_steps):
        alice = OralStatusRow(2, "Dupont", "Alice", ["classé-e", "classé-e"])

        summary = write(
            [("f.xlsx", "Centrale", ["Centrale Lyon", "Mines Paris"], [alice])]
        )

        assert summary.school_warnings == (
            "f.xlsx: no school found matching 'Mines Paris'. File skipped.",
        )
        assert summary.admissions_updated == 1


class TestParsing:
    def test_rows_shorter_than_the_header_read_as_padded_with_blanks(self):
        padded = (1, "Dupont", "Alice") + (None,) * (len(HEADER) - 3)

        assert validate_rows([HEADER, (1, "Dupont", "Alice")], "f.xlsx") == (
            validate_rows([HEADER, padded], "f.xlsx")
        )

    def test_blank_rows_are_skipped_and_blank_statuses_are_none(self):
        rows = [
            ("Numéro", "Nom", "Prénom", "centrale  nantes", "Centrale Lyon"),
            (1, "Dupont", "Alice", "Non classée", "Classé-e 3"),
            (2, "Martin", "Bob", None, None),
            (None, None, None, None, None),
            (3, "Lefèvre", "Dana", "classé-e 1", "classé-e 2"),
        ]

        assert validate_rows(rows, "f.xlsx") == ParsedFile(
            headers=["centrale  nantes", "Centrale Lyon"],
            rows=[
                OralStatusRow(2, "Dupont", "Alice", ["Non classée", "Classé-e 3"]),
                OralStatusRow(3, "Martin", "Bob", [None, None]),
                OralStatusRow(5, "Lefèvre", "Dana", ["classé-e 1", "classé-e 2"]),
            ],
        )


class TestBlankHeaderColumn:
    def test_blank_header_column_is_skipped_without_shifting_schools(self):
        rows = [
            ("Numéro", "Nom", "Prénom", "Centrale Lyon", None, "Centrale Nantes"),
            (1, "Dupont", "Alice", "classé-e", None, "non classé-e"),
        ]

        result = validate_rows(rows, "f.xlsx")

        assert result.headers == ["Centrale Lyon", "Centrale Nantes"]
        assert result.rows == [
            OralStatusRow(2, "Dupont", "Alice", ["classé-e", "non classé-e"])
        ]


class TestWriting:
    def test_unknown_students_are_not_created_and_reported(self, previous_steps):
        ranked = OralStatusRow(2, "Dupont", "Alice", ["Classé-e 3"])
        dana = OralStatusRow(4, "Lefèvre", "Dana", ["classé-e 1"])

        summary = write([("f.xlsx", "Centrale", ["Centrale Lyon"], [dana, ranked])])

        assert query("SELECT last_name FROM students ORDER BY last_name") == [
            ("Dupont",),
            ("Durand",),
            ("Martin",),
        ]
        assert summary.row_errors == (
            "f.xlsx row 4: no student found for 'Dana' 'Lefèvre'. Row skipped.",
        )
        assert ("Dupont", "Centrale Lyon", "classé-e", 3) in oral_statuses()

    def test_student_outside_the_classroom_is_reported(self, previous_steps):
        with db_utils.transaction() as conn:
            db_utils.get_or_create_student(conn, "Dana", "Lefèvre")
        dana = OralStatusRow(4, "Lefèvre", "Dana", ["classé-e 1"])

        summary = write([("f.xlsx", "Centrale", ["Centrale Lyon"], [dana])])

        [error] = summary.row_errors
        assert error.startswith(
            "f.xlsx row 4: no classroom_student found for 'Dana' 'Lefèvre'"
        )
        assert summary.admissions_updated == 0

    def test_student_without_admission_is_reported(self, previous_steps):
        with db_utils.transaction() as conn:
            conn.execute(
                "DELETE FROM admissions WHERE school_id = "
                "(SELECT id FROM schools WHERE name = 'Centrale Lyon') "
                "AND classroom_student_id = (SELECT cs.id FROM classroom_students cs "
                "JOIN students s ON s.id = cs.student_id WHERE s.last_name = 'Dupont')"
            )

        summary = write([("f.xlsx", "Centrale", ["Centrale Lyon"], [ALICE, BOB])])

        [error] = summary.row_errors
        assert "f.xlsx row 2: no admissions record found for 'Alice' 'Dupont'" in error
        assert summary.admissions_updated == 1

    def test_schools_are_matched_by_header_in_any_order(self, previous_steps):
        alice = OralStatusRow(2, "Dupont", "Alice", ["Non classée", "Classé-e 3"])

        write(
            [
                (
                    "f.xlsx",
                    "centrale",
                    ["centrale  nantes", "Centrale Lyon"],
                    [alice],
                )
            ]
        )

        assert [row for row in oral_statuses() if row[0] == "Dupont"] == [
            ("Dupont", "Centrale Lyon", "classé-e", 3),
            ("Dupont", "Centrale Nantes", "Non classée", None),
        ]

    def test_blank_cells_leave_the_oral_status_untouched(self, previous_steps):
        files = [("f.xlsx", "Centrale", ["Centrale Lyon"], [BOB])]
        write(files)
        blank = OralStatusRow(3, "Martin", "Bob", [None])

        summary = write([("f.xlsx", "Centrale", ["Centrale Lyon"], [blank])])

        assert [row for row in lyon_statuses() if row[0] == "Martin"] == [
            ("Martin", "Centrale Lyon", "non classé-e", None)
        ]
        assert summary.admissions_updated == 0

    def test_rerun_overwrites_the_status_but_cannot_clear_it(self, previous_steps):
        write([("f.xlsx", "Centrale", ["Centrale Lyon"], [ALICE, BOB])])
        reranked = OralStatusRow(2, "Dupont", "Alice", ["classé-e 2"])
        cleared = OralStatusRow(3, "Martin", "Bob", [None])

        write([("f.xlsx", "Centrale", ["Centrale Lyon"], [reranked, cleared])])

        assert lyon_statuses() == [
            ("Dupont", "Centrale Lyon", "classé-e", 2),
            ("Durand", "Centrale Lyon", None, None),
            ("Martin", "Centrale Lyon", "non classé-e", None),
        ]


class TestHappyPath:
    def test_sets_the_oral_status_of_each_school(
        self, previous_steps, data_dir, capsys
    ):
        copy_fixture_folder("pipeline", InputFolder.ORAL_STATUSES_PER_BANK, data_dir)
        capsys.readouterr()

        run_step()

        assert oral_statuses() == [
            ("Dupont", "Centrale Lyon", "classé-e", None),
            ("Durand", "Centrale Lyon", None, None),
            ("Martin", "Centrale Lyon", "non classé-e", None),
            ("Dupont", "Centrale Nantes", None, None),
            ("Durand", "Centrale Nantes", None, None),
            ("Martin", "Centrale Nantes", None, None),
        ]
        out = capsys.readouterr().out
        assert "Done. 1 file(s) processed" in out
        assert "Admissions updated: 2." in out
