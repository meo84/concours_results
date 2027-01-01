"""Unit tests for `services.db_utils`, against the `data_dir` database."""

import sqlite3

import pytest

import config
from models.admission import ExamFormat
from models.classroom import Branch
from services import db_utils


@pytest.fixture
def conn(data_dir):
    connection = db_utils.get_connection()
    yield connection
    connection.close()


def make_bank(conn, name="Centrale"):
    return db_utils.get_or_create_bank(conn, name, {})[0]


def make_school(conn, name="Centrale Lyon", bank_id=None):
    bank_id = bank_id or make_bank(conn)
    return db_utils.get_or_create_school(conn, name, bank_id, {})[0]


def make_classroom_student(conn, first="Alice", last="Dupont", year=2026):
    classroom_id, _ = db_utils.get_or_create_classroom(conn, year, Branch.PC)
    student_id, _ = db_utils.get_or_create_student(conn, first, last)
    return db_utils.get_or_create_classroom_student(conn, classroom_id, student_id)[0]


def admission_row(conn, admission_id):
    return conn.execute(
        "SELECT * FROM admissions WHERE id = ?", (admission_id,)
    ).fetchone()


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


class TestGetConnection:
    def test_missing_database_raises(self, data_dir):
        config.paths.db.unlink()

        with pytest.raises(FileNotFoundError, match=str(config.paths.db)):
            db_utils.get_connection()

    def test_create_makes_a_missing_database(self, data_dir):
        config.paths.db.unlink()

        db_utils.get_connection(create=True).close()

        assert config.paths.db.exists()

    def test_foreign_keys_are_enforced(self, conn):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO schools (name, bank_id) VALUES ('Centrale Lyon', 999)"
            )

    def test_rows_are_accessible_by_name(self, conn):
        row = conn.execute("SELECT 1 AS one").fetchone()

        assert row["one"] == 1


class TestTransaction:
    def test_error_rolls_back_re_raises_and_closes(self, data_dir):
        with pytest.raises(RuntimeError, match="boom"), db_utils.transaction() as tx:
            tx.execute("INSERT INTO banks (name) VALUES ('Centrale')")
            raise RuntimeError("boom")

        with pytest.raises(sqlite3.ProgrammingError):
            tx.execute("SELECT 1")
        with db_utils.transaction() as check:
            assert count(check, "banks") == 0

    def test_success_commits_and_closes(self, data_dir):
        with db_utils.transaction() as tx:
            tx.execute("INSERT INTO banks (name) VALUES ('Centrale')")

        with pytest.raises(sqlite3.ProgrammingError):
            tx.execute("SELECT 1")
        with db_utils.transaction() as check:
            assert count(check, "banks") == 1


class TestGetClassroomIdByYear:
    def test_no_classroom_raises(self, conn):
        with pytest.raises(ValueError, match="No classroom found for year 2026"):
            db_utils.get_classroom_id_by_year(conn, 2026, Branch.PC)

    def test_other_branch_or_year_raises(self, conn):
        db_utils.get_or_create_classroom(conn, 2026, Branch.PC)

        with pytest.raises(ValueError):
            db_utils.get_classroom_id_by_year(conn, 2026, Branch.MP)
        with pytest.raises(ValueError):
            db_utils.get_classroom_id_by_year(conn, 2025, Branch.PC)

    def test_existing_classroom_returns_its_id(self, conn):
        classroom_id, _ = db_utils.get_or_create_classroom(conn, 2026, Branch.PC)

        assert db_utils.get_classroom_id_by_year(conn, 2026, Branch.PC) == classroom_id


class TestGetOrCreateClassroom:
    def test_other_branch_is_a_new_classroom(self, conn):
        first, _ = db_utils.get_or_create_classroom(conn, 2026, Branch.PC)

        second, created = db_utils.get_or_create_classroom(conn, 2026, Branch.MP)

        assert created
        assert second != first

    def test_second_call_returns_the_same_id(self, conn):
        first, created_first = db_utils.get_or_create_classroom(conn, 2026, Branch.PC)

        second, created_second = db_utils.get_or_create_classroom(conn, 2026, Branch.PC)

        assert created_first
        assert (second, created_second) == (first, False)


class TestGetOrCreateStudent:
    @pytest.mark.parametrize(
        ("first", "last"),
        [("Chloe", "Durand"), ("chloé", "Durand"), ("Chloé", "durand")],
    )
    def test_different_accent_or_case_is_a_new_student(self, conn, first, last):
        original, _ = db_utils.get_or_create_student(conn, "Chloé", "Durand")

        other, created = db_utils.get_or_create_student(conn, first, last)

        assert created
        assert other != original

    def test_second_call_returns_the_same_id(self, conn):
        first, created_first = db_utils.get_or_create_student(conn, "Alice", "Dupont")

        second, created_second = db_utils.get_or_create_student(conn, "Alice", "Dupont")

        assert created_first
        assert (second, created_second) == (first, False)


class TestGetOrCreateClassroomStudent:
    def test_second_call_returns_the_same_id(self, conn):
        classroom_id, _ = db_utils.get_or_create_classroom(conn, 2026, Branch.PC)
        student_id, _ = db_utils.get_or_create_student(conn, "Alice", "Dupont")
        first, created_first = db_utils.get_or_create_classroom_student(
            conn, classroom_id, student_id
        )

        second, created_second = db_utils.get_or_create_classroom_student(
            conn, classroom_id, student_id
        )

        assert created_first
        assert (second, created_second) == (first, False)

    def test_repeating_is_stored_on_creation(self, conn):
        classroom_id, _ = db_utils.get_or_create_classroom(conn, 2026, Branch.PC)
        student_id, _ = db_utils.get_or_create_student(conn, "Bob", "Martin")

        row_id, _ = db_utils.get_or_create_classroom_student(
            conn, classroom_id, student_id, repeating=True
        )

        stored = conn.execute(
            "SELECT repeating FROM classroom_students WHERE id = ?", (row_id,)
        ).fetchone()
        assert stored[0] == 1


class TestBanks:
    def test_find_unknown_bank_returns_none(self, conn):
        assert db_utils.find_bank_by_name(conn, "Mines-Ponts", {}) is None

    def test_find_uses_the_cache_even_if_the_name_changed(self, conn):
        bank_id = make_bank(conn, "Centrale")
        cache = {}
        assert db_utils.find_bank_by_name(conn, "Centrale", cache) == bank_id
        conn.execute("UPDATE banks SET name = 'Mines-Ponts' WHERE id = ?", (bank_id,))

        assert db_utils.find_bank_by_name(conn, "Centrale", cache) == bank_id

    @pytest.mark.parametrize("variant", ["CENTRALE", "centralé", " Centrale. "])
    def test_find_matches_case_accent_and_punctuation_variants(self, conn, variant):
        bank_id = make_bank(conn, "Centrale")

        assert db_utils.find_bank_by_name(conn, variant, {}) == bank_id

    def test_find_does_not_create(self, conn):
        db_utils.find_bank_by_name(conn, "Mines-Ponts", {})

        assert count(conn, "banks") == 0

    def test_get_or_create_uses_the_cache_even_if_the_name_changed(self, conn):
        cache = {}
        bank_id, _ = db_utils.get_or_create_bank(conn, "Centrale", cache)
        conn.execute("UPDATE banks SET name = 'Mines-Ponts' WHERE id = ?", (bank_id,))

        assert db_utils.get_or_create_bank(conn, "Centrale", cache) == (
            bank_id,
            False,
        )

    def test_get_or_create_variant_returns_the_existing_bank(self, conn):
        bank_id = make_bank(conn, "Mines-Ponts")

        assert db_utils.get_or_create_bank(conn, "mines ponts", {}) == (
            bank_id,
            False,
        )
        assert count(conn, "banks") == 1

    def test_get_or_create_creates_with_the_given_name(self, conn):
        bank_id, created = db_utils.get_or_create_bank(conn, "Centrale", {})

        assert created
        stored = conn.execute("SELECT name FROM banks WHERE id = ?", (bank_id,))
        assert stored.fetchone()[0] == "Centrale"


class TestSchools:
    def test_find_unknown_school_returns_none(self, conn):
        assert db_utils.find_school_by_name(conn, "Mines Paris", {}) is None

    def test_find_uses_the_cache_even_if_the_name_changed(self, conn):
        school_id = make_school(conn, "Centrale Lyon")
        cache = {}
        assert db_utils.find_school_by_name(conn, "Centrale Lyon", cache) == school_id
        conn.execute(
            "UPDATE schools SET name = 'Mines Paris' WHERE id = ?", (school_id,)
        )

        assert db_utils.find_school_by_name(conn, "Centrale Lyon", cache) == school_id

    def test_find_searches_across_all_banks(self, conn):
        bank_id = make_bank(conn, "Mines-Ponts")
        school_id = make_school(conn, "Mines Paris", bank_id)

        assert db_utils.find_school_by_name(conn, "MINES-PARIS", {}) == school_id

    def test_get_or_create_is_scoped_to_its_bank(self, conn):
        bank_a = make_bank(conn, "Centrale")
        bank_b = make_bank(conn, "Mines-Ponts")
        school_a = make_school(conn, "Centrale Lyon", bank_a)

        with pytest.raises(sqlite3.IntegrityError):
            db_utils.get_or_create_school(conn, "Centrale Lyon", bank_b, {})
        assert db_utils.get_or_create_school(conn, "centrale lyon", bank_a, {}) == (
            school_a,
            False,
        )

    def test_get_or_create_uses_the_cache_even_if_the_name_changed(self, conn):
        bank_id = make_bank(conn)
        cache = {}
        school_id, _ = db_utils.get_or_create_school(
            conn, "Centrale Lyon", bank_id, cache
        )
        conn.execute(
            "UPDATE schools SET name = 'Mines Paris' WHERE id = ?", (school_id,)
        )

        assert db_utils.get_or_create_school(conn, "Centrale Lyon", bank_id, cache) == (
            school_id,
            False,
        )

    def test_get_or_create_variant_returns_the_existing_school(self, conn):
        bank_id = make_bank(conn)
        school_id = make_school(conn, "Centrale Lyon", bank_id)

        assert db_utils.get_or_create_school(conn, "centrale  LYON", bank_id, {}) == (
            school_id,
            False,
        )

    def test_get_or_create_creates_the_school_in_its_bank(self, conn):
        bank_id = make_bank(conn)

        school_id, created = db_utils.get_or_create_school(
            conn, "Centrale Lyon", bank_id, {}
        )

        assert created
        assert db_utils.get_school_bank_id(conn, school_id) == bank_id


class TestSetSchoolOralWeight:
    @pytest.mark.parametrize("weight", [0, 101])
    def test_weight_outside_1_to_100_is_rejected(self, conn, weight):
        school_id = make_school(conn)

        with pytest.raises(sqlite3.IntegrityError):
            db_utils.set_school_oral_weight(conn, school_id, weight)

    def test_stores_and_clears_the_weight(self, conn):
        school_id = make_school(conn)
        sql = "SELECT oral_weight FROM schools WHERE id = ?"

        db_utils.set_school_oral_weight(conn, school_id, 100)
        assert conn.execute(sql, (school_id,)).fetchone()[0] == 100
        db_utils.set_school_oral_weight(conn, school_id, None)
        assert conn.execute(sql, (school_id,)).fetchone()[0] is None


class TestGetOrCreateExam:
    def test_exams_are_scoped_to_their_bank(self, conn):
        bank_a = make_bank(conn, "Centrale")
        bank_b = make_bank(conn, "Mines-Ponts")
        exam_a, _ = db_utils.get_or_create_exam(
            conn, "Maths", bank_a, ExamFormat.WRITTEN, {}
        )

        exam_b, created = db_utils.get_or_create_exam(
            conn, "Maths", bank_b, ExamFormat.WRITTEN, {}
        )

        assert created
        assert exam_b != exam_a

    def test_exams_are_scoped_to_their_format(self, conn):
        bank_id = make_bank(conn)
        written, _ = db_utils.get_or_create_exam(
            conn, "Maths", bank_id, ExamFormat.WRITTEN, {}
        )

        oral, created = db_utils.get_or_create_exam(
            conn, "Maths", bank_id, ExamFormat.ORAL, {}
        )

        assert created
        assert oral != written

    def test_uses_the_cache_even_if_the_name_changed(self, conn):
        bank_id = make_bank(conn)
        cache = {}
        exam_id, _ = db_utils.get_or_create_exam(
            conn, "Maths", bank_id, ExamFormat.WRITTEN, cache
        )
        conn.execute("UPDATE exams SET name = 'Autre' WHERE id = ?", (exam_id,))

        assert db_utils.get_or_create_exam(
            conn, "Maths", bank_id, ExamFormat.WRITTEN, cache
        ) == (exam_id, False)

    def test_variant_returns_the_existing_exam(self, conn):
        bank_id = make_bank(conn)
        exam_id, _ = db_utils.get_or_create_exam(
            conn, "Mathématiques 1", bank_id, ExamFormat.WRITTEN, {}
        )

        assert db_utils.get_or_create_exam(
            conn, "MATHEMATIQUES-1", bank_id, ExamFormat.WRITTEN, {}
        ) == (exam_id, False)

    def test_creates_the_exam_with_its_format(self, conn):
        bank_id = make_bank(conn)

        exam_id, created = db_utils.get_or_create_exam(
            conn, "Maths", bank_id, ExamFormat.ORAL, {}
        )

        assert created
        stored = conn.execute(
            "SELECT bank_id, format FROM exams WHERE id = ?", (exam_id,)
        ).fetchone()
        assert (stored["bank_id"], stored["format"]) == (bank_id, "oral")


class TestGetOrCreateAdmission:
    def test_no_status_raises(self, conn):
        with pytest.raises(ValueError, match="at least one"):
            db_utils.get_or_create_admission(
                conn, make_classroom_student(conn), make_school(conn)
            )

    def test_existing_row_is_not_updated(self, conn):
        cs_id, school_id = make_classroom_student(conn), make_school(conn)
        admission_id, _ = db_utils.get_or_create_admission(
            conn, cs_id, school_id, written_status="admissible"
        )

        again, created = db_utils.get_or_create_admission(
            conn, cs_id, school_id, written_status="non admissible", oral_status="x"
        )

        assert (again, created) == (admission_id, False)
        row = admission_row(conn, admission_id)
        assert (row["written_status"], row["oral_status"]) == ("admissible", None)

    def test_creates_only_the_given_statuses(self, conn):
        admission_id, created = db_utils.get_or_create_admission(
            conn,
            make_classroom_student(conn),
            make_school(conn),
            oral_status="classé-e",
        )

        assert created
        row = admission_row(conn, admission_id)
        assert (row["written_status"], row["oral_status"]) == (None, "classé-e")


class TestUpsertAdmissionWrittenResult:
    def test_existing_row_is_overwritten_including_with_none(self, conn):
        cs_id, school_id = make_classroom_student(conn), make_school(conn)
        admission_id, _ = db_utils.upsert_admission_written_result(
            conn, cs_id, school_id, "admissible", 26.5, 13.25
        )

        again, created = db_utils.upsert_admission_written_result(
            conn, cs_id, school_id, "non admissible", None, 10.0
        )

        assert (again, created) == (admission_id, False)
        row = admission_row(conn, admission_id)
        assert row["written_status"] == "non admissible"
        assert row["written_points"] is None
        assert row["written_average"] == 10.0
        assert count(conn, "admissions") == 1

    def test_creates_the_row(self, conn):
        cs_id, school_id = make_classroom_student(conn), make_school(conn)

        admission_id, created = db_utils.upsert_admission_written_result(
            conn, cs_id, school_id, "admissible", 26.5, 13.25
        )

        assert created
        row = admission_row(conn, admission_id)
        assert (
            row["written_status"],
            row["written_points"],
            row["written_average"],
        ) == ("admissible", 26.5, 13.25)


class TestUpdateAdmission:
    def make_admission(self, conn):
        admission_id, _ = db_utils.upsert_admission_written_result(
            conn, make_classroom_student(conn), make_school(conn), "admissible", 1, 2
        )
        return admission_id

    def test_all_none_is_a_no_op(self, conn):
        admission_id = self.make_admission(conn)
        before = tuple(admission_row(conn, admission_id))

        db_utils.update_admission(conn, admission_id)

        assert tuple(admission_row(conn, admission_id)) == before

    def test_none_values_do_not_clear_existing_fields(self, conn):
        admission_id = self.make_admission(conn)
        db_utils.update_admission(conn, admission_id, rank=3, oral_points=14.0)

        db_utils.update_admission(conn, admission_id, rank=None, average=13.5)

        row = admission_row(conn, admission_id)
        assert (row["rank"], row["oral_points"], row["average"]) == (3, 14.0, 13.5)

    def test_given_fields_are_updated_and_others_kept(self, conn):
        admission_id = self.make_admission(conn)

        db_utils.update_admission(
            conn,
            admission_id,
            oral_status="classé-e",
            rank=3,
            total_points=40.5,
            average=13.5,
            oral_points=14.0,
        )

        row = admission_row(conn, admission_id)
        assert (
            row["oral_status"],
            row["rank"],
            row["total_points"],
            row["average"],
            row["oral_points"],
        ) == ("classé-e", 3, 40.5, 13.5, 14.0)
        assert row["written_status"] == "admissible"


class TestGetOrCreateExamResult:
    def test_second_call_keeps_the_original_points(self, conn):
        cs_id = make_classroom_student(conn)
        exam_id, _ = db_utils.get_or_create_exam(
            conn, "Maths", make_bank(conn), ExamFormat.WRITTEN, {}
        )
        result_id, _ = db_utils.get_or_create_exam_result(conn, cs_id, exam_id, 12.5)

        again, created = db_utils.get_or_create_exam_result(conn, cs_id, exam_id, 3.0)

        assert (again, created) == (result_id, False)
        points = conn.execute(
            "SELECT points FROM exam_results WHERE id = ?", (result_id,)
        ).fetchone()[0]
        assert points == 12.5

    def test_creates_the_result_with_its_points(self, conn):
        cs_id = make_classroom_student(conn)
        exam_id, _ = db_utils.get_or_create_exam(
            conn, "Maths", make_bank(conn), ExamFormat.WRITTEN, {}
        )

        result_id, created = db_utils.get_or_create_exam_result(
            conn, cs_id, exam_id, None
        )

        assert created
        points = conn.execute(
            "SELECT points FROM exam_results WHERE id = ?", (result_id,)
        ).fetchone()[0]
        assert points is None


class TestEligibleStudentCountsBySchool:
    def test_no_admissions_gives_empty_dict(self, conn):
        classroom_id, _ = db_utils.get_or_create_classroom(conn, 2026, Branch.PC)

        assert db_utils.eligible_student_counts_by_school(conn, classroom_id) == {}

    def test_only_admissible_students_of_the_classroom_are_counted(self, conn):
        bank_id = make_bank(conn)
        lyon = make_school(conn, "Centrale Lyon", bank_id)
        nantes = make_school(conn, "Centrale Nantes", bank_id)
        alice = make_classroom_student(conn, "Alice", "Dupont")
        bob = make_classroom_student(conn, "Bob", "Martin")
        chloe = make_classroom_student(conn, "Chloé", "Durand")
        other_year = make_classroom_student(conn, "Dan", "Petit", year=2025)
        for cs_id, school_id, status in [
            (alice, lyon, "admissible"),
            (bob, lyon, "non admissible"),
            (chloe, lyon, "  Admissible "),
            (alice, nantes, "ADMISSIBLE"),
            (bob, nantes, "non admissible"),
            (other_year, lyon, "admissible"),
        ]:
            db_utils.get_or_create_admission(
                conn, cs_id, school_id, written_status=status
            )
        classroom_id = db_utils.get_classroom_id_by_year(conn, 2026, Branch.PC)

        counts = db_utils.eligible_student_counts_by_school(conn, classroom_id)

        assert counts == {lyon: 2, nantes: 1}
