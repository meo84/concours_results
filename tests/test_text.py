"""Unit tests for `models.text.normalize_name`."""

import pytest

from models.text import normalize_name


def test_empty_string_stays_empty():
    assert normalize_name("") == ""


@pytest.mark.parametrize("name", ["   ", "-- ..", "\t\n"])
def test_blank_or_punctuation_only_becomes_empty(name):
    assert normalize_name(name) == ""


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("  Centrale   Lyon  ", "centrale lyon"),
        ("Centrale\t\nLyon", "centrale lyon"),
        ("Mines-Ponts", "mines ponts"),
        ("Saint-Cyr (Spé.)", "saint cyr spe"),
        ("A,,B", "a b"),
    ],
)
def test_punctuation_becomes_spaces_and_whitespace_collapses(name, expected):
    assert normalize_name(name) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [("Résultats", "resultats"), ("Chloé", "chloe"), ("ÉCOLE Ça", "ecole ca")],
)
def test_accents_are_removed(name, expected):
    assert normalize_name(name) == expected


def test_decomposed_and_composed_accents_are_equal():
    assert normalize_name("Chöé") == normalize_name("Chöé")


def test_name_is_lowercased():
    assert normalize_name("CENTRALE Lyon") == "centrale lyon"
