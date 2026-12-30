"""End-to-end test of the pipeline on the made-up PC 2026 classroom."""

import shutil

import pytest

import main
from models.classroom import Branch
from services.summarize_results import (
    ADMISSIONS_DATA_START_ROW,
    N_SUB,
    NOTES_DATA_START_ROW,
)
from tests.helpers import copy_fixture_input, query, sheet_values, write_workbook

YEAR = 2026


def run_pipeline(data_dir):
    students_path = data_dir / "input" / "students_2026.xlsx"
    main.process_results(YEAR, students_path, Branch.PC)
    return data_dir / "output" / "Summary_PC_2026.xlsx"


def student_rows(rows, first_data_row):
    """Return each student's row by "First Last" name."""
    return {f"{r[1]} {r[0]}": r for r in rows[first_data_row - 1 :]}


def admissions_by_student(summary, school):
    """Return each student's Admissions cells for a school, keyed by header."""
    rows = sheet_values(summary, "Admissions")
    start = rows[1].index(school)
    headers = rows[5][start : start + N_SUB]
    return {
        name: dict(zip(headers, row[start : start + N_SUB]))
        for name, row in student_rows(rows, ADMISSIONS_DATA_START_ROW).items()
    }


def notes_by_student(summary):
    """Return each student's Notes cells, keyed by exam name."""
    rows = sheet_values(summary, "Notes")
    exams = {name: i for i, name in enumerate(rows[2]) if name}
    return {
        name: {exam: row[i] for exam, i in exams.items()}
        for name, row in student_rows(rows, NOTES_DATA_START_ROW).items()
    }


def write_weights(data_dir, *rows):
    write_workbook(
        data_dir / "input" / "oral_weights.xlsx",
        [("Bank", "School", "oral_weights_total"), *rows],
    )


def lyon_oral_averages(summary):
    lyon = admissions_by_student(summary, "Centrale Lyon")
    return {name: cells["Moy oral"] for name, cells in lyon.items()}


def test_fails_when_written_inputs_are_missing(data_dir):
    copy_fixture_input("pipeline", data_dir)
    shutil.rmtree(data_dir / "input" / "ecrits" / "notes_par_ecole")

    with pytest.raises(FileNotFoundError):
        run_pipeline(data_dir)


def test_skips_oral_results_when_there_are_no_oral_inputs(data_dir, capsys):
    copy_fixture_input("pipeline", data_dir)
    shutil.rmtree(data_dir / "input" / "oraux")

    summary = run_pipeline(data_dir)

    assert (
        "No oral inputs found for PC 2026. Skipping oral results."
        in capsys.readouterr().out
    )
    lyon = admissions_by_student(summary, "Centrale Lyon")
    assert lyon["Alice Dupont"]["Statut"] == "A"
    assert lyon["Chloé Durand"]["Statut"] == "NA"
    assert lyon["Alice Dupont"]["Total écrit"] == 26.5
    assert lyon["Alice Dupont"]["Total oral"] is None


def test_stops_at_the_oral_stage_when_the_weights_file_is_missing(data_dir):
    copy_fixture_input("pipeline", data_dir)
    (data_dir / "input" / "oral_weights.xlsx").unlink()

    with pytest.raises(FileNotFoundError, match="oral_weights.xlsx"):
        run_pipeline(data_dir)

    lyon = admissions_by_student(
        data_dir / "output" / "Summary_PC_2026.xlsx", "Centrale Lyon"
    )
    assert lyon["Alice Dupont"]["Total écrit"] == 26.5
    assert lyon["Alice Dupont"]["Total oral"] is None


def test_saves_no_oral_result_when_the_weights_file_is_invalid(data_dir):
    copy_fixture_input("pipeline", data_dir)
    write_weights(data_dir, ("Centrale", "Centrale Lyon", 101))

    with pytest.raises(ValueError, match="weight must be a whole number"):
        run_pipeline(data_dir)

    assert (
        query(
            "SELECT oral_points, oral_weight FROM admissions a "
            "JOIN schools s ON s.id = a.school_id "
            "WHERE oral_points IS NOT NULL OR oral_weight IS NOT NULL"
        )
        == []
    )


def test_averages_follow_a_corrected_then_blanked_weight(data_dir):
    copy_fixture_input("pipeline", data_dir)
    run_pipeline(data_dir)

    write_weights(data_dir, ("Centrale", "Centrale Lyon", 4))
    corrected = lyon_oral_averages(run_pipeline(data_dir))
    write_weights(data_dir, ("Centrale", "Centrale Lyon", None))
    blanked = lyon_oral_averages(run_pipeline(data_dir))

    assert corrected["Alice Dupont"] == 3.5
    assert blanked == {"Alice Dupont": None, "Bob Martin": None, "Chloé Durand": None}


def test_ignores_weights_of_schools_without_results(data_dir, capsys):
    copy_fixture_input("pipeline", data_dir)
    write_weights(
        data_dir,
        ("Mines-Ponts", "Mines Paris", 100),
        ("Centrale", "Centrale Lyon", 2),
    )

    summary = run_pipeline(data_dir)

    assert lyon_oral_averages(summary)["Alice Dupont"] == 7
    assert "Mines Paris" not in capsys.readouterr().out


def test_summarizes_written_and_oral_results(data_dir):
    copy_fixture_input("pipeline", data_dir)

    summary = run_pipeline(data_dir)

    assert summary.exists()
    lyon = admissions_by_student(summary, "Centrale Lyon")
    nantes = admissions_by_student(summary, "Centrale Nantes")
    assert lyon["Alice Dupont"] == {
        "Statut": 3,
        "Total points": 40.5,
        "Moy": 13.5,
        "Total écrit": 26.5,
        "Moy écrit": 13.25,
        "Total oral": 14,
        "Moy oral": 7,
    }
    assert lyon["Bob Martin"]["Moy oral"] == 4.75
    assert lyon["Chloé Durand"]["Moy oral"] is None
    assert lyon["Bob Martin"]["Statut"] == "NC"
    assert lyon["Chloé Durand"]["Statut"] == "NA"
    assert nantes["Alice Dupont"]["Statut"] == "A"
    assert nantes["Bob Martin"]["Statut"] == "NA"

    notes = notes_by_student(summary)
    assert notes["Alice Dupont"] == {
        "Maths 1": 12.5,
        "Oral Maths": 15,
        "Oral Physique": 13,
        "Physique": 14,
    }
    assert notes["Chloé Durand"]["Maths 1"] == 6
    assert notes["Chloé Durand"]["Oral Maths"] is None

    redoublant_labels = {
        f"{row[1]} {row[0]}": row[2]
        for row in sheet_values(summary, "Admissions")[ADMISSIONS_DATA_START_ROW - 1 :]
    }
    assert redoublant_labels == {
        "Alice Dupont": None,
        "Bob Martin": "R",
        "Chloé Durand": None,
    }
