"""Tests for `services.import_written_admission_statuses`."""

import pytest

from config import InputFolder
from models.classroom import Branch
from services.excel_utils import ParsedFile
from services.import_written_admission_statuses import (
    WrittenStatusRow,
    import_written_admission_statuses,
    validate_rows,
    write_written_admission_statuses,
)
from tests.helpers import (
    copy_fixture_folder,
    copy_fixture_input,
    import_pipeline_classroom,
    query,
    run_write,
    write_workbook,
)

FILENAME = (
    "Statuts pour l_admissibilité de la classe PC-PC pour la banque "
    "Banque Centrale PC ({}).xlsx"
)
UNSIZED_FILENAME = FILENAME.format("unsized")
HEADER = ("Numéro", "Nom", "Prénom", "Centrale Lyon")

ALICE = WrittenStatusRow(2, "Dupont", "Alice", ["admissible"])
BOB = WrittenStatusRow(3, "Martin", "Bob", ["non admissible"])
DANA = WrittenStatusRow(4, "Lefèvre", "Dana", ["non admissible"])


def run_step():
    import_written_admission_statuses(2026, Branch.PC)


def write(files):
    return run_write(write_written_admission_statuses, files)


def admissions():
    return query(
        "SELECT s.last_name, sc.name, a.written_status FROM admissions a "
        "JOIN classroom_students cs ON cs.id = a.classroom_student_id "
        "JOIN students s ON s.id = cs.student_id "
        "JOIN schools sc ON sc.id = a.school_id ORDER BY sc.name, s.last_name"
    )


@pytest.fixture
def statuses_folder(data_dir):
    return data_dir / "input" / InputFolder.WRITTEN_STATUSES_PER_BANK


class TestMissingOrEmptyFolder:
    def test_missing_folder_raises(self, data_dir):
        import_pipeline_classroom()

        with pytest.raises(FileNotFoundError, match="Missing input folder"):
            run_step()

    def test_folder_without_matching_files_raises(self, data_dir, statuses_folder):
        import_pipeline_classroom()
        statuses_folder.mkdir(parents=True)
        (statuses_folder / "notes.xlsx").touch()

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
                [HEADER, (1, "Dupont", None, "admissible")],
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
        self, data_dir, statuses_folder
    ):
        import_pipeline_classroom()
        write_workbook(
            statuses_folder / FILENAME.format("wrong headers"),
            [("Numéro", "Name", "Prénom", "Centrale Lyon"), (1, "Dupont", "Alice")],
        )

        with pytest.raises(ValueError, match="expected first 3 headers") as error:
            run_step()

        assert FILENAME.format("wrong headers") in str(error.value)
        assert query("SELECT * FROM banks") == []
        assert query("SELECT * FROM admissions") == []

    def test_errors_of_all_files_are_gathered_in_one_error(
        self, data_dir, statuses_folder
    ):
        import_pipeline_classroom()
        copy_fixture_folder("pipeline", InputFolder.WRITTEN_STATUSES_PER_BANK, data_dir)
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
        assert query("SELECT * FROM banks") == []
        assert query("SELECT * FROM admissions") == []


class TestNoClassroom:
    def test_raises_telling_to_import_students_first(self, data_dir):
        copy_fixture_folder("pipeline", InputFolder.WRITTEN_STATUSES_PER_BANK, data_dir)

        with pytest.raises(ValueError, match="import_classroom_students.py first"):
            run_step()

        assert query("SELECT * FROM banks") == []


class TestParsing:
    def test_rows_shorter_than_the_header_read_as_padded_with_blanks(self):
        padded = (1, "Dupont", "Alice") + (None,) * (len(HEADER) - 3)

        assert validate_rows([HEADER, (1, "Dupont", "Alice")], "f.xlsx") == (
            validate_rows([HEADER, padded], "f.xlsx")
        )

    def test_blank_rows_are_skipped_and_blank_statuses_are_none(self):
        rows = [
            HEADER,
            (1, "Dupont", "Alice", "admissible"),
            (None, None, None, None),
            (2, "Martin", "Bob", None),
            (3, "Lefèvre", "Dana", "non admissible"),
        ]

        assert validate_rows(rows, "f.xlsx") == ParsedFile(
            headers=["Centrale Lyon"],
            rows=[
                WrittenStatusRow(2, "Dupont", "Alice", ["admissible"]),
                WrittenStatusRow(4, "Martin", "Bob", [None]),
                WrittenStatusRow(5, "Lefèvre", "Dana", ["non admissible"]),
            ],
        )


class TestBlankHeaderColumn:
    def test_blank_header_column_is_skipped_without_shifting_schools(self):
        rows = [
            ("Numéro", "Nom", "Prénom", "Centrale Lyon", None, "Centrale Nantes"),
            (1, "Dupont", "Alice", "admissible", None, "non admissible"),
        ]

        result = validate_rows(rows, "f.xlsx")

        assert result.headers == ["Centrale Lyon", "Centrale Nantes"]
        assert result.rows == [
            WrittenStatusRow(2, "Dupont", "Alice", ["admissible", "non admissible"])
        ]


class TestUnsizedSheets:
    def test_rows_shorter_than_the_header_are_read(self, data_dir):
        import_pipeline_classroom()
        copy_fixture_input("edge/unsized_sheets", data_dir, only=(UNSIZED_FILENAME,))

        run_step()

        assert admissions() == [
            ("Dupont", "Centrale Lyon", "admissible"),
            ("Durand", "Centrale Lyon", "non admissible"),
            ("Dupont", "Centrale Nantes", "admissible"),
        ]


class TestWriting:
    def test_blank_statuses_create_no_admission(self, data_dir):
        import_pipeline_classroom()
        blank = WrittenStatusRow(3, "Martin", "Bob", [None])

        summary = write([("f.xlsx", "Centrale", ["Centrale Lyon"], [ALICE, blank])])

        assert admissions() == [("Dupont", "Centrale Lyon", "admissible")]
        assert summary.admissions_created == 1

    def test_unknown_students_are_created_as_non_redoublants(self, data_dir):
        import_pipeline_classroom()

        summary = write([("f.xlsx", "Centrale", ["Centrale Lyon"], [ALICE, DANA])])

        assert query(
            "SELECT s.first_name, cs.repeating FROM classroom_students cs "
            "JOIN students s ON s.id = cs.student_id ORDER BY s.last_name"
        ) == [("Alice", 0), ("Chloé", 0), ("Dana", 0), ("Bob", 1)]
        assert summary.students_created == 1
        assert summary.students_skipped == 1

    def test_loosely_equal_bank_and_school_names_are_one_row(self, data_dir):
        import_pipeline_classroom()

        summary = write(
            [
                ("a.xlsx", "Centrale", ["Centrale Lyon"], [ALICE]),
                ("b.xlsx", "centrale", ["centrale  lyon"], [BOB]),
            ]
        )

        assert query("SELECT name FROM banks") == [("Centrale",)]
        assert query("SELECT name FROM schools") == [("Centrale Lyon",)]
        assert summary.banks_created == 1
        assert summary.schools_created == 1
        assert summary.schools_skipped == 1

    def test_rerun_keeps_existing_admissions_unchanged(self, data_dir):
        import_pipeline_classroom()
        files = [("f.xlsx", "Centrale", ["Centrale Lyon"], [ALICE, BOB])]
        write(files)
        before = admissions()
        changed = WrittenStatusRow(2, "Dupont", "Alice", ["non admissible"])

        summary = write([("f.xlsx", "Centrale", ["Centrale Lyon"], [changed, BOB])])

        assert admissions() == before
        assert summary.banks_created == 0
        assert summary.schools_created == 0
        assert summary.schools_skipped == 1
        assert summary.admissions_created == 0
        assert summary.admissions_skipped == 2


class TestHappyPath:
    def test_creates_bank_schools_and_written_admissions(self, data_dir, capsys):
        import_pipeline_classroom()
        copy_fixture_folder("pipeline", InputFolder.WRITTEN_STATUSES_PER_BANK, data_dir)
        capsys.readouterr()

        run_step()

        assert query("SELECT name FROM banks") == [("Centrale",)]
        assert query(
            "SELECT s.name, b.name FROM schools s JOIN banks b ON b.id = s.bank_id "
            "ORDER BY s.name"
        ) == [("Centrale Lyon", "Centrale"), ("Centrale Nantes", "Centrale")]
        assert admissions() == [
            ("Dupont", "Centrale Lyon", "admissible"),
            ("Durand", "Centrale Lyon", "non admissible"),
            ("Martin", "Centrale Lyon", "admissible"),
            ("Dupont", "Centrale Nantes", "admissible"),
            ("Durand", "Centrale Nantes", "non admissible"),
            ("Martin", "Centrale Nantes", "non admissible"),
        ]
        assert query("SELECT COUNT(*) FROM students") == [(3,)]
        out = capsys.readouterr().out
        assert "Using PC classroom for year 2026" in out
        assert "Done. 1 file(s) processed." in out
        assert "Banks created: 1." in out
        assert "Schools created: 2, skipped: 0." in out
        assert "Students created: 0, skipped: 3." in out
        assert "Classroom students created: 0, skipped: 3." in out
        assert "Admissions created: 6, skipped: 0." in out
