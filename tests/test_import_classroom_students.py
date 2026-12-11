"""Tests for `services.import_classroom_students`."""

import pytest

from models.classroom import Branch
from services.import_classroom_students import import_classroom_students
from tests.helpers import FIXTURES, query

INVALID = FIXTURES / "invalid" / "import_classroom_students" / "input"
EDGE = FIXTURES / "edge" / "import_classroom_students" / "input"
PIPELINE = FIXTURES / "pipeline" / "input" / "students_2026.xlsx"


def import_students(path):
    import_classroom_students(2026, path, Branch.PC)


def students_with_repeating():
    return query(
        "SELECT s.last_name, s.first_name, cs.repeating FROM classroom_students cs "
        "JOIN students s ON s.id = cs.student_id ORDER BY s.last_name"
    )


class TestInvalidInput:
    def test_missing_file_raises(self, data_dir):
        missing = data_dir / "input" / "students_2026.xlsx"

        with pytest.raises(
            FileNotFoundError, match="Missing input file: .*students_2026.xlsx"
        ):
            import_students(missing)

    def test_wrong_headers_raise_and_write_nothing(self, data_dir):
        with pytest.raises(ValueError, match="Expected headers") as error:
            import_students(INVALID / "students_wrong_headers.xlsx")

        assert "found ['Nom', 'Prenom']" in str(error.value)
        assert query("SELECT * FROM classrooms") == []
        assert query("SELECT * FROM students") == []

    def test_row_without_first_name_raises_and_writes_nothing(self, data_dir):
        with pytest.raises(ValueError, match="Row 3: missing Nom or Prénom"):
            import_students(INVALID / "students_missing_name.xlsx")

        assert query("SELECT * FROM classrooms") == []
        assert query("SELECT * FROM students") == []


class TestEdgeCases:
    def test_blank_rows_are_skipped_and_values_are_trimmed(self, data_dir):
        import_students(EDGE / "students_2026.xlsx")

        assert students_with_repeating() == [
            ("Dupont", "Alice", 1),
            ("Durand", "Chloé", 0),
            ("Martin", "Bob", 1),
        ]

    def test_rerun_keeps_existing_rows_unchanged(self, data_dir, capsys):
        import_students(PIPELINE)
        before = students_with_repeating()
        capsys.readouterr()

        import_students(EDGE / "students_2026.xlsx")

        assert students_with_repeating() == before
        out = capsys.readouterr().out
        assert "Students: 0 created, 3 already existed (skipped)." in out
        assert "Classroom students: 0 created, 3 already existed (skipped)." in out

    def test_second_year_reuses_students_in_a_new_classroom(self, data_dir):
        import_students(PIPELINE)

        import_classroom_students(2027, PIPELINE, Branch.PC)

        assert len(query("SELECT * FROM students")) == 3
        assert query("SELECT year FROM classrooms ORDER BY year") == [(2026,), (2027,)]
        assert len(query("SELECT * FROM classroom_students")) == 6


class TestHappyPath:
    def test_creates_the_classroom_students_and_redoublants(self, data_dir, capsys):
        import_students(PIPELINE)

        assert query("SELECT year, branch FROM classrooms") == [(2026, "PC")]
        assert students_with_repeating() == [
            ("Dupont", "Alice", 0),
            ("Durand", "Chloé", 0),
            ("Martin", "Bob", 1),
        ]
        out = capsys.readouterr().out
        assert "Validated" in out
        assert "3 student row(s)" in out
        assert "Students: 3 created, 0 already existed (skipped)." in out
        assert "Classroom students: 3 created, 0 already existed (skipped)." in out
