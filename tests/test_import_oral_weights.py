"""Tests for `services.import_oral_weights`."""

import shutil

import pytest

import config
from services.excel_utils import ParsedFile
from services.import_oral_weights import (
    OralWeightRow,
    import_oral_weights,
    validate_rows,
)
from tests.helpers import (
    FIXTURES,
    import_pipeline_written_stage,
    query,
    write_workbook,
)

HEADER = ("Bank", "School", "oral_weights_total")
LYON = ("Centrale", "Centrale Lyon", 2)
BAD_WEIGHT = (
    "f.xlsx row 2: weight must be a whole number from 1 to 100 or blank, found "
)


def weights():
    return query("SELECT name, oral_weight FROM schools ORDER BY name")


@pytest.fixture
def previous_steps(data_dir):
    import_pipeline_written_stage(data_dir)


class TestMissingFile:
    def test_raises_naming_the_expected_file(self, previous_steps):
        with pytest.raises(FileNotFoundError, match="Missing oral weights file") as e:
            import_oral_weights()

        assert str(config.paths.oral_weights) in str(e.value)


class TestFormatErrors:
    @pytest.mark.parametrize(
        ("rows", "message"),
        [
            ([], "f.xlsx: file is empty"),
            (
                [("Bank", "school", "oral_weights_total"), LYON],
                (
                    "f.xlsx: expected headers ['Bank', 'School', "
                    "'oral_weights_total'], found ['Bank', 'school', "
                    "'oral_weights_total']."
                ),
            ),
            (
                [HEADER + ("Year",), LYON + (2026,)],
                (
                    "f.xlsx: expected headers ['Bank', 'School', "
                    "'oral_weights_total'], found ['Bank', 'School', "
                    "'oral_weights_total', 'Year']."
                ),
            ),
            (
                [HEADER, ("Centrale", "Centrale Lyon", 0)],
                BAD_WEIGHT + "0.",
            ),
            (
                [HEADER, ("Centrale", "Centrale Lyon", 101)],
                BAD_WEIGHT + "101.",
            ),
            (
                [HEADER, ("Centrale", "Centrale Lyon", 12.5)],
                BAD_WEIGHT + "12.5.",
            ),
            (
                [HEADER, ("Centrale", "Centrale Lyon", "100")],
                BAD_WEIGHT + "'100'.",
            ),
            (
                [HEADER, ("Centrale", "Centrale Lyon", True)],
                BAD_WEIGHT + "True.",
            ),
            (
                [HEADER, ("Centrale", None, 100)],
                "f.xlsx row 2: missing School.",
            ),
            (
                [HEADER, LYON, ("Centrale", "CENTRALE-LYON", 3)],
                "f.xlsx row 3: school 'CENTRALE-LYON' is already listed in row 2.",
            ),
            (
                [HEADER, ("Centrale", "   ", 100)],
                "f.xlsx row 2: missing School.",
            ),
        ],
        ids=[
            "empty file",
            "wrong header",
            "extra column",
            "zero",
            "over 100",
            "decimal",
            "text",
            "boolean",
            "no school name",
            "duplicate school",
            "blank school name",
        ],
    )
    def test_each_format_error_is_reported_without_rows(self, rows, message):
        result = validate_rows(rows, "f.xlsx")

        assert result.errors == [message]
        assert result.rows is None


class TestInvalidFile:
    def test_raises_before_saving_any_weight(self, previous_steps):
        write_workbook(
            config.paths.oral_weights,
            [HEADER, LYON, ("Centrale", "Centrale Nantes", 101)],
        )

        with pytest.raises(ValueError, match="oral_weights.xlsx row 3: weight"):
            import_oral_weights()

        assert weights() == [("Centrale Lyon", None), ("Centrale Nantes", None)]


class TestUnknownSchool:
    def test_is_skipped_silently_and_others_are_saved(self, previous_steps, capsys):
        write_workbook(
            config.paths.oral_weights,
            [HEADER, ("Mines-Ponts", "Mines Paris", 100), LYON],
        )
        capsys.readouterr()

        import_oral_weights()

        assert weights() == [("Centrale Lyon", 2), ("Centrale Nantes", None)]
        assert capsys.readouterr().out == "Oral weights saved for 1 school(s).\n"


class TestParsing:
    def test_school_name_is_read_as_trimmed_text(self):
        rows = [HEADER, ("Centrale", 42, 2), ("Centrale", " Centrale Lyon ", 3)]

        assert validate_rows(rows, "f.xlsx").rows == [
            OralWeightRow(2, "42", 2),
            OralWeightRow(3, "Centrale Lyon", 3),
        ]

    def test_blank_trailing_columns_are_ignored(self):
        rows = [HEADER + (None, None), LYON + (None, None)]

        assert validate_rows(rows, "f.xlsx") == ParsedFile(
            rows=[OralWeightRow(2, "Centrale Lyon", 2)]
        )

    def test_blank_rows_are_skipped(self):
        rows = [HEADER, (None, None, None), LYON]

        assert validate_rows(rows, "f.xlsx") == ParsedFile(
            rows=[OralWeightRow(3, "Centrale Lyon", 2)]
        )


class TestRerun:
    @pytest.mark.parametrize("weight", [None, 3], ids=["blanked", "changed"])
    def test_overwrites_the_previous_weight(self, previous_steps, weight):
        write_workbook(config.paths.oral_weights, [HEADER, LYON])
        import_oral_weights()
        write_workbook(
            config.paths.oral_weights, [HEADER, ("Centrale", "Centrale Lyon", weight)]
        )

        import_oral_weights()

        assert ("Centrale Lyon", weight) in weights()


class TestHappyPath:
    def test_saves_each_school_weight(self, previous_steps, capsys):
        shutil.copy(
            FIXTURES / "pipeline" / "input" / "oral_weights.xlsx",
            config.paths.input,
        )
        capsys.readouterr()

        import_oral_weights()

        assert weights() == [("Centrale Lyon", 2), ("Centrale Nantes", None)]
        assert "Oral weights saved for 2 school(s)." in capsys.readouterr().out
