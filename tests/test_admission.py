"""Unit tests for the admission domain enums."""

import pytest

from models.admission import ExamFormat, Status


class TestStatusParse:
    @pytest.mark.parametrize("raw", ["", "   ", "inconnu", "admis", "non"])
    def test_unknown_value_returns_none(self, raw):
        assert Status.parse(raw) is None

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("admissible", Status.ADMISSIBLE),
            ("Admissible", Status.ADMISSIBLE),
            (" ADMISSIBLE ", Status.ADMISSIBLE),
            ("non admissible", Status.NON_ADMISSIBLE),
            ("Non Admissible", Status.NON_ADMISSIBLE),
            ("non-admissible", Status.NON_ADMISSIBLE),
            ("classé-e", Status.CLASSE),
            ("Classé-e", Status.CLASSE),
            ("classee", Status.CLASSE),
            ("classée", Status.CLASSE),
            ("classe-e", Status.CLASSE),
            ("CLASSÉ-E", Status.CLASSE),
            ("non classé-e", Status.NON_CLASSE),
            ("Non classé-e", Status.NON_CLASSE),
            ("non classee", Status.NON_CLASSE),
            ("non classée", Status.NON_CLASSE),
            ("non classe-e", Status.NON_CLASSE),
        ],
    )
    def test_alias_maps_to_its_status(self, raw, expected):
        assert Status.parse(raw) is expected


class TestExamFormat:
    def test_values_are_the_stored_strings(self):
        assert ExamFormat.WRITTEN == "written"
        assert ExamFormat.ORAL == "oral"
