"""Tests for `services.summarize_results`: its helpers and the summary workbook."""

import pytest

from models.classroom import Branch
from services import db_utils
from services.summarize_results import (
    ADMISSION_ATTR_HEADERS,
    ADMISSIONS_DATA_START_ROW,
    FIRST_DATA_COL,
    N_SUB,
    NOTES_DATA_START_ROW,
    map_status,
    repeating_label,
    summarize_results,
)
from tests.helpers import (
    import_pipeline_classroom,
    import_pipeline_oral_stage,
    import_pipeline_written_stage,
    sheet_values,
)

SUMMARY = "Summary_PC_2026.xlsx"
FIRST_COL = FIRST_DATA_COL - 1
LYON = slice(FIRST_COL, FIRST_COL + N_SUB)
NANTES = slice(FIRST_COL + N_SUB, FIRST_COL + 2 * N_SUB)


class TestMapStatus:
    @pytest.mark.parametrize("rank", [None, 3])
    def test_unknown_status_is_returned_unchanged(self, rank):
        assert map_status("en attente", rank) == "en attente"

    def test_classe_without_rank_is_none(self):
        assert map_status("classé-e", None) is None

    @pytest.mark.parametrize(
        ("status", "expected"),
        [
            ("admissible", "A"),
            ("Admissible", "A"),
            ("non admissible", "NA"),
            ("non classé-e", "NC"),
            ("Non classee", "NC"),
        ],
    )
    def test_status_labels_ignore_the_rank(self, status, expected):
        assert map_status(status, 7) == expected

    @pytest.mark.parametrize("status", ["classé-e", "Classee", "classe-e"])
    def test_classe_gives_its_rank(self, status):
        assert map_status(status, 3) == 3


class TestRepeatingLabel:
    def test_not_repeating_is_none(self):
        assert repeating_label(False) is None

    def test_repeating_is_r(self):
        assert repeating_label(True) == "R"


def summarize(data_dir):
    summarize_results(2026, Branch.PC)
    return data_dir / "output" / SUMMARY


def insert_students(*names):
    """Create the PC 2026 classroom with students given as (first, last) names."""
    with db_utils.transaction() as conn:
        classroom_id, _ = db_utils.get_or_create_classroom(conn, 2026, Branch.PC)
        for first_name, last_name in names:
            student_id, _ = db_utils.get_or_create_student(conn, first_name, last_name)
            db_utils.get_or_create_classroom_student(conn, classroom_id, student_id)


def student_column(rows, first_data_row, column):
    return [row[column] for row in rows[first_data_row - 1 :]]


class TestSummarizeResultsErrors:
    def test_without_a_classroom_raises_telling_to_import_students_first(
        self, data_dir
    ):
        with pytest.raises(ValueError, match="import_classroom_students.py first"):
            summarize_results(2026, Branch.PC)

        assert not (data_dir / "output" / SUMMARY).exists()


class TestSummarizeEmptyClassroom:
    def test_classroom_without_students_still_writes_both_tabs(self, data_dir):
        insert_students()

        summary = summarize(data_dir)

        assert sheet_values(summary, "Admissions")[ADMISSIONS_DATA_START_ROW - 2 :] == [
            ("Nom", "Prénom", "Redoublant")
        ]
        assert sheet_values(summary, "Notes")[NOTES_DATA_START_ROW - 2 :] == [
            ("Nom", "Prénom", "Redoublant")
        ]

    def test_students_without_admissions_or_results_have_no_school_or_exam_columns(
        self, data_dir
    ):
        import_pipeline_classroom()

        summary = summarize(data_dir)

        for tab, first_row in (
            ("Admissions", ADMISSIONS_DATA_START_ROW),
            ("Notes", NOTES_DATA_START_ROW),
        ):
            rows = sheet_values(summary, tab)
            assert rows[first_row - 1 :] == [
                ("Dupont", "Alice", None),
                ("Durand", "Chloé", None),
                ("Martin", "Bob", "R"),
            ]
            assert rows[0] == (None, None, None)


class TestRerun:
    def test_overwrites_the_output_file_with_the_current_database(self, data_dir):
        import_pipeline_written_stage(data_dir)
        summary = summarize(data_dir)
        before = sheet_values(summary, "Admissions")
        import_pipeline_oral_stage(data_dir)

        summarize(data_dir)

        after = sheet_values(summary, "Admissions")
        assert before[ADMISSIONS_DATA_START_ROW - 1][FIRST_COL] == "A"
        assert after[ADMISSIONS_DATA_START_ROW - 1][FIRST_COL] == 3
        assert list(summary.parent.iterdir()) == [summary]


class TestAdmissionsTab:
    def test_students_are_sorted_by_last_name_ignoring_case(self, data_dir):
        insert_students(
            ("Zoé", "martin"),
            ("Dana", "Durand"),
            ("Eli", "de Lattre"),
            ("Alice", "Adam"),
        )

        rows = sheet_values(summarize(data_dir), "Admissions")

        assert student_column(rows, ADMISSIONS_DATA_START_ROW, 0) == [
            "Adam",
            "de Lattre",
            "Durand",
            "martin",
        ]

    def test_written_stage_shows_admissibility_without_ranks(self, data_dir):
        import_pipeline_written_stage(data_dir)

        rows = sheet_values(summarize(data_dir), "Admissions")

        assert student_column(rows, ADMISSIONS_DATA_START_ROW, FIRST_COL) == [
            "A",
            "NA",
            "A",
        ]
        assert student_column(rows, ADMISSIONS_DATA_START_ROW, FIRST_COL + N_SUB) == [
            "A",
            "NA",
            "NA",
        ]
        lyon_dupont = rows[ADMISSIONS_DATA_START_ROW - 1][LYON]
        assert lyon_dupont == ("A", None, None, 26.5, 13.25, None, None)

    def test_oral_stage_replaces_statuses_with_ranks_and_fills_totals(self, data_dir):
        import_pipeline_written_stage(data_dir)
        import_pipeline_oral_stage(data_dir)

        rows = sheet_values(summarize(data_dir), "Admissions")

        dupont, durand, martin = rows[ADMISSIONS_DATA_START_ROW - 1 :]
        assert dupont[LYON] == (3, 40.5, 13.5, 26.5, 13.25, 14, None)
        assert dict(zip(ADMISSION_ATTR_HEADERS, dupont[LYON])) == {
            "Statut": 3,
            "Total points": 40.5,
            "Moy": 13.5,
            "Total écrit": 26.5,
            "Moy écrit": 13.25,
            "Total oral": 14,
            "Moy oral": None,
        }
        assert durand[LYON][0] == "NA"
        assert martin[LYON] == ("NC", 30, 10, 20.5, 10.25, 9.5, None)
        assert [row[NANTES][0] for row in (dupont, durand, martin)] == [
            "A",
            "NA",
            "NA",
        ]

    def test_stats_block_counts_students_and_admissibles_per_school(self, data_dir):
        import_pipeline_written_stage(data_dir)

        rows = sheet_values(summarize(data_dir), "Admissions")

        first, last = ADMISSIONS_DATA_START_ROW, ADMISSIONS_DATA_START_ROW + 2
        assert rows[2][FIRST_COL] == f"=COUNTA(D{first}:D{last})"
        assert rows[3][FIRST_COL] == "=2"
        assert rows[4][FIRST_COL] == "=IF(D3=0,0,D4/D3)"
        assert rows[3][FIRST_COL + N_SUB] == "=1"
        stat_labels = [rows[i][2] for i in range(2, 10)]
        assert stat_labels == [
            "Inscrits",
            "Admissibles",
            "Pourcentage admissibles",
            None,
            "Moyenne",
            "Ecart-type",
            "Min",
            "Max",
        ]
        total_points_col = "E"
        assert rows[6][FIRST_COL + 1] == (
            f'=IFERROR(AVERAGE({total_points_col}{first}:{total_points_col}{last}),"")'
        )
        assert rows[5][LYON] == tuple(ADMISSION_ATTR_HEADERS)
        assert rows[6][FIRST_COL] is None

    def test_bank_and_school_headers_and_redoublant_column(self, data_dir):
        import_pipeline_written_stage(data_dir)

        rows = sheet_values(summarize(data_dir), "Admissions")

        assert rows[0][FIRST_COL] == "Centrale"
        assert rows[1][FIRST_COL] == "Centrale Lyon"
        assert rows[1][FIRST_COL + N_SUB] == "Centrale Nantes"
        assert rows[ADMISSIONS_DATA_START_ROW - 2][:3] == (
            "Nom",
            "Prénom",
            "Redoublant",
        )
        assert [row[:3] for row in rows[ADMISSIONS_DATA_START_ROW - 1 :]] == [
            ("Dupont", "Alice", None),
            ("Durand", "Chloé", None),
            ("Martin", "Bob", "R"),
        ]


class TestNotesTab:
    def test_written_exams_only_before_the_oral_stage(self, data_dir):
        import_pipeline_written_stage(data_dir)

        rows = sheet_values(summarize(data_dir), "Notes")

        assert rows[2][FIRST_COL:] == ("Maths 1", "Physique")
        assert rows[1][FIRST_COL:] == ("écrit", "écrit")

    def test_oral_exams_are_added_after_the_oral_stage(self, data_dir):
        import_pipeline_written_stage(data_dir)
        import_pipeline_oral_stage(data_dir)

        rows = sheet_values(summarize(data_dir), "Notes")

        assert rows[2][FIRST_COL:] == (
            "Maths 1",
            "Oral Maths",
            "Oral Physique",
            "Physique",
        )
        assert rows[1][FIRST_COL:] == ("écrit", "oral", "oral", "écrit")
        assert rows[0][FIRST_COL] == "Centrale"
        assert [
            row[:3] + row[FIRST_COL:] for row in rows[NOTES_DATA_START_ROW - 1 :]
        ] == [
            ("Dupont", "Alice", None, 12.5, 15, 13, 14),
            ("Durand", "Chloé", None, 6, None, None, 7),
            ("Martin", "Bob", "R", 9, 9, 10, 11.5),
        ]

    def test_stats_block_covers_each_exam_column(self, data_dir):
        import_pipeline_written_stage(data_dir)

        rows = sheet_values(summarize(data_dir), "Notes")

        first, last = NOTES_DATA_START_ROW, NOTES_DATA_START_ROW + 2
        assert rows[3][FIRST_COL] == f'=IFERROR(AVERAGE(D{first}:D{last}),"")'
        assert (
            rows[6][FIRST_COL]
            == f'=IF(COUNT(D{first}:D{last})=0,"",MAX(D{first}:D{last}))'
        )
