"""Shared fixtures: every test runs against its own root folder and database."""

import pytest

import config
from db.init_db import init_db


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    """Point every path at a fresh temporary root with an initialized database."""
    monkeypatch.setattr(config, "paths", config.Paths(tmp_path))
    (tmp_path / "db").mkdir()
    (tmp_path / "output").mkdir()
    init_db()
    return tmp_path
