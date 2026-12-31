"""Tests for scripts/get_results, run on a copy of it with a stub Python."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "get_results"
PIP_INSTALL = "-m pip install -e .[dev] -c requirements.txt"

STUB_PYTHON = """#!/usr/bin/env bash
echo "$*" >> calls.log
if [[ "$*" == "-m venv"* ]]; then
  mkdir -p .venv/bin
  cp "$0" .venv/bin/python
elif [[ "$*" == "-m pip install"* && -e pip_fails ]]; then
  exit 1
fi
"""


class Project:
    """A throwaway copy of the project that only holds what the script reads."""

    def __init__(self, root: Path):
        self.root = root
        (root / "scripts").mkdir()
        shutil.copy(SCRIPT, root / "scripts")
        self.system_python = root / "bin" / "python3"
        self.system_python.parent.mkdir()
        self.system_python.write_text(STUB_PYTHON)
        self.system_python.chmod(0o755)
        self.lock("openpyxl==3.1.0\n")

    def lock(self, content: str) -> None:
        (self.root / "requirements.txt").write_text(content)

    def get_results(self) -> subprocess.CompletedProcess:
        (self.root / "calls.log").unlink(missing_ok=True)
        path = f"{self.system_python.parent}{os.pathsep}{os.environ['PATH']}"
        return subprocess.run(
            [self.root / "scripts" / "get_results"],
            env={**os.environ, "PATH": path},
            capture_output=True,
            text=True,
            check=False,
        )

    def add_venv(self) -> None:
        venv_bin = self.root / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        shutil.copy(self.system_python, venv_bin / "python")

    def break_pip(self) -> None:
        (self.root / "pip_fails").touch()

    def calls(self) -> list[str]:
        return (self.root / "calls.log").read_text().splitlines()


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    return Project(root)


def test_failed_update_warns_runs_anyway_and_retries_next_time(project):
    project.add_venv()
    project.break_pip()

    for _ in range(2):
        result = project.get_results()

        assert result.returncode == 0
        assert "Warning: could not update the packages" in result.stderr
        assert project.calls() == [PIP_INSTALL, "main.py"]


def test_failed_first_install_leaves_no_venv_and_does_not_run(project):
    project.break_pip()

    result = project.get_results()

    assert result.returncode != 0
    assert not (project.root / ".venv").exists()
    assert project.calls() == ["-m venv --clear .venv", PIP_INSTALL]


def test_changed_lock_updates_the_packages_before_running(project):
    project.get_results()
    project.lock("openpyxl==3.2.0\n")

    result = project.get_results()

    assert result.returncode == 0
    assert "Updating packages" in result.stdout
    assert project.calls() == [PIP_INSTALL, "main.py"]


def test_first_run_sets_up_and_the_next_one_only_runs_the_program(project):
    first = project.get_results()

    assert first.returncode == 0
    assert project.calls() == ["-m venv --clear .venv", PIP_INSTALL, "main.py"]

    second = project.get_results()

    assert second.returncode == 0
    assert "Updating packages" not in second.stdout
    assert project.calls() == ["main.py"]
