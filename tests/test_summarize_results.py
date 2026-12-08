"""Unit tests for the status helpers of `services.summarize_results`."""

import pytest

from services.summarize_results import map_status, repeating_label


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
