"""Project paths."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent


class InputFolder(StrEnum):
    """An input folder, by its path under the input directory."""

    WRITTEN_STATUSES_PER_BANK = "ecrits/statuts_par_concours"
    WRITTEN_EXAM_RESULTS = "ecrits/notes_par_concours"
    WRITTEN_ADMISSIONS_PER_SCHOOL = "ecrits/notes_par_ecole"
    ORAL_STATUSES_PER_BANK = "oraux/statuts_par_concours"
    ORAL_ADMISSIONS_PER_SCHOOL = "oraux/admissions_par_ecole"


@dataclass(frozen=True)
class Paths:
    """Where the database, inputs and outputs live, under one root folder."""

    root: Path

    @property
    def db(self) -> Path:
        return self.root / "db" / "concours_results.db"

    @property
    def input(self) -> Path:
        return self.root / "input"

    def input_folder(self, folder: InputFolder) -> Path:
        return self.input / folder

    @property
    def oral_weights(self) -> Path:
        return self.input / "oral_weights.xlsx"

    @property
    def output(self) -> Path:
        return self.root / "output"


paths = Paths(PROJECT_ROOT)
