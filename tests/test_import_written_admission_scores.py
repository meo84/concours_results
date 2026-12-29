"""Tests for `services.import_written_admission_scores`."""

import shutil

import pytest

from config import InputFolder
from models.classroom import Branch
from services.excel_utils import ParsedFile
from services.import_written_admission_scores import (
    ScoreRow,
    import_written_admission_scores,
    validate_rows,
    write_written_admission_scores,
)
from tests.helpers import (
    copy_fixture_folder,
    import_pipeline_classroom,
    import_pipeline_written_statuses,
    query,
    run_write,
    write_workbook,
)

FILENAME = "Résultats de l_admissibilité pour le Centrale Lyon de PC ({}).xlsx"
SCHOOL_FILENAME = "Résultats de l_admissibilité pour le {} de PC.xlsx"
HEADER = ("Numéro", "Nom", "Prénom", "Statut", "Total écrit", "Moyenne")

ALICE = ScoreRow(2, "Dupont", "Alice", "admissible", 26.5, 13.25)
BOB = ScoreRow(3, "Martin", "Bob", "admissible", 20.5, 10.25)


def run_step():
    import_written_admission_scores(2026, Branch.PC)


def write(files):
    return run_write(write_written_admission_scores, files)


def admissions():
    return query(
        "SELECT s.last_name, sc.name, a.written_status, a.written_points, "
        "a.written_average FROM admissions a "
        "JOIN classroom_students cs ON cs.id = a.classroom_student_id "
        "JOIN students s ON s.id = cs.student_id "
        "JOIN schools sc ON sc.id = a.school_id ORDER BY sc.name, s.last_name"
    )


@pytest.fixture
def previous_steps(data_dir):
    import_pipeline_classroom()
    import_pipeline_written_statuses(data_dir)


@pytest.fixture
def scores_folder(data_dir):
    return data_dir / "input" / InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL


class TestMissingOrEmptyFolder:
    def test_missing_folder_raises(self, previous_steps):
        with pytest.raises(FileNotFoundError, match="Missing input folder"):
            run_step()

    def test_folder_without_matching_files_raises(self, previous_steps, scores_folder):
        scores_folder.mkdir(parents=True)
        (scores_folder / "notes.xlsx").touch()

        with pytest.raises(FileNotFoundError, match="Expected file names"):
            run_step()


class TestFormatErrors:
    @pytest.mark.parametrize(
        ("rows", "message"),
        [
            (
                [("Numéro", "Nom", "Prénom", "Status", "Total écrit", "Moyenne")],
                (
                    "f.xlsx: expected first headers ['Numéro', 'Nom', 'Prénom', "
                    "'Statut'], found ['Numéro', 'Nom', 'Prénom', 'Status']."
                ),
            ),
            (
                [("Numéro", "Nom", "Prénom", "Statut", "Total écrit")],
                (
                    "f.xlsx: expected at least 6 columns starting with ['Numéro', "
                    "'Nom', 'Prénom', 'Statut', 'Total écrit', 'Moyenne'], found "
                    "['Numéro', 'Nom', 'Prénom', 'Statut', 'Total écrit']."
                ),
            ),
            (
                [("Numéro", "Nom", "Prénom", "Statut", "Total écrit", "Total oral")],
                "f.xlsx: expected header 'Moyenne' (loose match), found 'Total oral'.",
            ),
            (
                [HEADER, (1, "Dupont", None, "admissible", 26.5, 13.25)],
                "f.xlsx row 2: missing Nom or Prénom (Nom='Dupont', Prénom=None).",
            ),
            ([], "f.xlsx: file is empty"),
        ],
        ids=[
            "wrong headers",
            "too few columns",
            "wrong loose header",
            "missing name",
            "empty",
        ],
    )
    def test_each_format_error_is_reported_without_rows(self, rows, message):
        result = validate_rows(rows, "f.xlsx")

        assert result.errors == [message]
        assert result.rows is None


class TestInvalidFiles:
    def test_invalid_file_raises_before_writing_anything(
        self, previous_steps, scores_folder
    ):
        before = admissions()
        write_workbook(
            scores_folder / FILENAME.format("wrong headers"),
            [("Numéro", "Nom", "Prénom", "Status", "Total écrit", "Moyenne")],
        )

        with pytest.raises(ValueError, match="expected first headers") as error:
            run_step()

        assert FILENAME.format("wrong headers") in str(error.value)
        assert admissions() == before

    def test_errors_of_all_files_are_gathered_in_one_error(
        self, previous_steps, data_dir, scores_folder
    ):
        before = admissions()
        copy_fixture_folder(
            "pipeline", InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL, data_dir
        )
        write_workbook(
            scores_folder / FILENAME.format("wrong headers"),
            [("Numéro", "Nom", "Prénom", "Status", "Total écrit", "Moyenne")],
        )
        write_workbook(scores_folder / FILENAME.format("empty"), [])

        with pytest.raises(ValueError) as error:
            run_step()

        message = str(error.value)
        assert "(wrong headers).xlsx: expected first headers" in message
        assert "(empty).xlsx: file is empty" in message
        assert admissions() == before


class TestNoClassroom:
    def test_raises_telling_to_import_students_first(self, data_dir):
        copy_fixture_folder(
            "pipeline", InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL, data_dir
        )

        with pytest.raises(ValueError, match="import_classroom_students.py first"):
            run_step()

        assert query("SELECT * FROM admissions") == []


class TestMissingSchool:
    def test_import_prints_the_warning_of_the_skipped_file(
        self, previous_steps, data_dir, capsys
    ):
        folder = copy_fixture_folder(
            "pipeline", InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL, data_dir
        )
        shutil.copy(
            folder / SCHOOL_FILENAME.format("Centrale Lyon"),
            folder / SCHOOL_FILENAME.format("Mines Paris"),
        )
        capsys.readouterr()

        run_step()

        assert (
            f"- {SCHOOL_FILENAME.format('Mines Paris')}: "
            "no school found matching 'Mines Paris'. File skipped."
        ) in capsys.readouterr().out

    def test_file_is_skipped_with_a_warning_and_others_are_processed(
        self, previous_steps
    ):
        summary = write(
            [
                ("mines.xlsx", "Mines Paris", [BOB]),
                ("lyon.xlsx", "Centrale Lyon", [ALICE]),
            ]
        )

        assert summary.warnings == (
            "mines.xlsx: no school found matching 'Mines Paris'. File skipped.",
        )
        assert query("SELECT name FROM schools ORDER BY name") == [
            ("Centrale Lyon",),
            ("Centrale Nantes",),
        ]
        assert [row for row in admissions() if row[3] is not None] == [
            ("Dupont", "Centrale Lyon", "admissible", 26.5, 13.25)
        ]
        assert summary.admissions_updated == 1

    def test_without_any_school_nothing_is_imported(self, data_dir):
        import_pipeline_classroom()

        summary = write([("lyon.xlsx", "Centrale Lyon", [ALICE])])

        assert query("SELECT * FROM admissions") == []
        assert summary.warnings == (
            "lyon.xlsx: no school found matching 'Centrale Lyon'. File skipped.",
        )


class TestParsing:
    def test_rows_shorter_than_the_header_read_as_padded_with_blanks(self):
        padded = (1, "Dupont", "Alice") + (None,) * (len(HEADER) - 3)

        assert validate_rows([HEADER, (1, "Dupont", "Alice")], "f.xlsx") == (
            validate_rows([HEADER, padded], "f.xlsx")
        )

    def test_loose_headers_and_extra_columns_are_accepted_and_blank_rows_skipped(
        self,
    ):
        rows = [
            ("Numéro", "Nom", "Prénom", "Statut", "Total ecrit", "moyenne", "Remarque"),
            (1, "Dupont", "Alice", " admissible ", 30, 15, "x"),
            (None, None, None, None, None, None, None),
            (2, "Martin", "Bob", None, None, None, None),
            (3, "Lefèvre", "Dana", "non admissible", None, None, None),
        ]

        assert validate_rows(rows, "f.xlsx") == ParsedFile(
            rows=[
                ScoreRow(2, "Dupont", "Alice", " admissible ", 30, 15),
                ScoreRow(4, "Martin", "Bob", None, None, None),
                ScoreRow(5, "Lefèvre", "Dana", "non admissible", None, None),
            ]
        )


class TestWriting:
    def test_rows_with_no_data_are_skipped(self, previous_steps):
        empty = ScoreRow(3, "Martin", "Bob", None, None, None)
        dana = ScoreRow(4, "Lefèvre", "Dana", "non admissible", None, None)

        summary = write([("lyon.xlsx", "Centrale Lyon", [ALICE, empty, dana])])

        lyon = [row for row in admissions() if row[1] == "Centrale Lyon"]
        assert lyon == [
            ("Dupont", "Centrale Lyon", "admissible", 26.5, 13.25),
            ("Durand", "Centrale Lyon", "non admissible", None, None),
            ("Lefèvre", "Centrale Lyon", "non admissible", None, None),
            ("Martin", "Centrale Lyon", "admissible", None, None),
        ]
        assert summary.rows_skipped_blank == 1
        assert summary.admissions_created == 1
        assert summary.admissions_updated == 1

    def test_status_is_stripped(self, previous_steps):
        padded = ScoreRow(2, "Dupont", "Alice", " non admissible ", 1, 0.5)

        write([("lyon.xlsx", "Centrale Lyon", [padded])])

        assert ("Dupont", "Centrale Lyon", "non admissible", 1, 0.5) in admissions()

    def test_unknown_students_are_created_as_non_redoublants(self, previous_steps):
        dana = ScoreRow(4, "Lefèvre", "Dana", "non admissible", 10, 5)

        summary = write([("lyon.xlsx", "Centrale Lyon", [ALICE, dana])])

        assert query(
            "SELECT s.first_name, cs.repeating FROM classroom_students cs "
            "JOIN students s ON s.id = cs.student_id ORDER BY s.last_name"
        ) == [("Alice", 0), ("Chloé", 0), ("Dana", 0), ("Bob", 1)]
        assert summary.students_created == 1
        assert summary.students_skipped == 1

    def test_rerun_overwrites_written_results(self, previous_steps):
        write([("lyon.xlsx", "Centrale Lyon", [ALICE])])
        changed = ScoreRow(2, "Dupont", "Alice", "non admissible", 1, 0.5)

        summary = write([("lyon.xlsx", "Centrale Lyon", [changed])])

        assert ("Dupont", "Centrale Lyon", "non admissible", 1, 0.5) in admissions()
        assert len(admissions()) == 6
        assert summary.admissions_created == 0
        assert summary.admissions_updated == 1


class TestHappyPath:
    def test_sets_written_status_points_and_average(
        self, previous_steps, data_dir, capsys
    ):
        copy_fixture_folder(
            "pipeline", InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL, data_dir
        )
        capsys.readouterr()

        run_step()

        assert admissions() == [
            ("Dupont", "Centrale Lyon", "admissible", 26.5, 13.25),
            ("Durand", "Centrale Lyon", "non admissible", 13, 6.5),
            ("Martin", "Centrale Lyon", "admissible", 20.5, 10.25),
            ("Dupont", "Centrale Nantes", "admissible", 27, 13.5),
            ("Durand", "Centrale Nantes", "non admissible", 13, 6.5),
            ("Martin", "Centrale Nantes", "non admissible", 20.5, 10.25),
        ]
        out = capsys.readouterr().out
        assert "Done. 2 file(s) processed." in out
        assert "Students created: 0, skipped: 6." in out
        assert "Classroom students created: 0, skipped: 6." in out
        assert "Admissions created: 0, updated: 6." in out
        assert "Rows skipped (no data): 0." in out
        assert "Warnings" not in out
