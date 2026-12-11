"""Unit tests for `services.excel_utils`."""

import unicodedata

import openpyxl
import pytest

from config import InputFolder
from models.classroom import Branch
from services import excel_utils
from services.excel_utils import (
    choose_year,
    filter_files,
    find_students_files,
    has_input_files,
    named_columns,
    normalize_header_row,
    pad_rows,
    raise_if_errors,
    read_xlsx_rows,
    validate_name_columns,
    validate_non_empty_file,
    validate_student_sheets,
    validate_students_input,
)
from tests.helpers import FIXTURES

STUDENTS_FIXTURE = FIXTURES / "pipeline" / "input" / "students_2026.xlsx"

NAME_PART_BY_FOLDER = {
    InputFolder.WRITTEN_STATUSES_PER_BANK: (
        (
            "Statuts pour l_admissibilité de la classe PC-PC pour la banque "
            "Banque {} PC.xlsx"
        ),
        "Centrale",
    ),
    InputFolder.WRITTEN_EXAM_RESULTS: (
        "Résultats de la classe PC-PC pour la Banque {} PC.xlsx",
        "Centrale",
    ),
    InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL: (
        "Résultats de l_admissibilité pour le {} de PC.xlsx",
        "Centrale Lyon",
    ),
    InputFolder.ORAL_STATUSES_PER_BANK: (
        (
            "Statuts pour l_admission de la classe PC-PC pour la banque "
            "Banque {} PC.xlsx"
        ),
        "Centrale",
    ),
    InputFolder.ORAL_ADMISSIONS_PER_SCHOOL: (
        "Résultats de l_admission pour le {} de PC.xlsx",
        "Centrale Lyon",
    ),
}
FOLDERS = list(NAME_PART_BY_FOLDER)


def make_input_folder(data_dir, folder, *names):
    directory = data_dir / "input" / folder
    directory.mkdir(parents=True, exist_ok=True)
    for name in names:
        (directory / name).touch()
    return directory


def valid_name(folder, name_part=None):
    template, default = NAME_PART_BY_FOLDER[folder]
    return template.format(name_part or default)


class TestFilterFiles:
    @pytest.mark.parametrize("folder", FOLDERS)
    def test_missing_folder_raises_naming_the_real_folder(self, data_dir, folder):
        with pytest.raises(FileNotFoundError) as error:
            filter_files(folder, Branch.PC)

        assert f"Missing input folder: {data_dir / 'input' / folder}" in str(
            error.value
        )

    @pytest.mark.parametrize("folder", FOLDERS)
    def test_folder_without_matching_file_raises_with_the_example(
        self, data_dir, folder
    ):
        directory = make_input_folder(data_dir, folder, "notes.xlsx")

        with pytest.raises(FileNotFoundError) as error:
            filter_files(folder, Branch.PC)

        message = str(error.value)
        assert str(directory) in message
        assert excel_utils.filename_patterns(Branch.PC)[folder].example in message

    def test_lock_files_are_ignored(self, data_dir):
        folder = InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL
        make_input_folder(data_dir, folder, "~$" + valid_name(folder))

        with pytest.raises(FileNotFoundError):
            filter_files(folder, Branch.PC)

    def test_subfolders_are_ignored(self, data_dir):
        folder = InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL
        directory = make_input_folder(data_dir, folder)
        (directory / valid_name(folder)).mkdir()

        with pytest.raises(FileNotFoundError):
            filter_files(folder, Branch.PC)

    def test_non_matching_names_are_ignored(self, data_dir):
        folder = InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL
        valid = valid_name(folder)
        make_input_folder(data_dir, folder, "notes.xlsx", valid + ".bak", valid)

        assert [name for _, name in filter_files(folder, Branch.PC)] == [
            "Centrale Lyon"
        ]

    @pytest.mark.parametrize("folder", FOLDERS)
    def test_other_branch_files_are_ignored(self, data_dir, folder):
        other = valid_name(folder).replace("PC", "MP")
        make_input_folder(data_dir, folder, other)

        with pytest.raises(FileNotFoundError):
            filter_files(folder, Branch.PC)
        assert len(filter_files(folder, Branch.MP)) == 1

    def test_decomposed_accents_still_match(self, data_dir):
        folder = InputFolder.WRITTEN_EXAM_RESULTS
        decomposed = unicodedata.normalize("NFD", valid_name(folder))
        assert decomposed != valid_name(folder)
        make_input_folder(data_dir, folder, decomposed)

        [(_, name)] = filter_files(folder, Branch.PC)

        assert name == "Centrale"

    @pytest.mark.parametrize(
        "folder",
        [
            InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL,
            InputFolder.ORAL_ADMISSIONS_PER_SCHOOL,
        ],
    )
    @pytest.mark.parametrize("word", ["Résultats", "Resultats"])
    def test_per_school_folders_accept_results_with_or_without_accent(
        self, data_dir, folder, word
    ):
        name = valid_name(folder).replace("Résultats", word)
        make_input_folder(data_dir, folder, name)

        assert [n for _, n in filter_files(folder, Branch.PC)] == ["Centrale Lyon"]

    def test_exam_results_folder_requires_the_accent(self, data_dir):
        folder = InputFolder.WRITTEN_EXAM_RESULTS
        make_input_folder(
            data_dir, folder, valid_name(folder).replace("Résultats", "Resultats")
        )

        with pytest.raises(FileNotFoundError):
            filter_files(folder, Branch.PC)

    def test_suffix_after_the_branch_is_allowed(self, data_dir):
        folder = InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL
        name = valid_name(folder).replace("PC.xlsx", "PC (1).xlsx")
        make_input_folder(data_dir, folder, name)

        assert [n for _, n in filter_files(folder, Branch.PC)] == ["Centrale Lyon"]

    def test_results_are_sorted_by_path(self, data_dir):
        folder = InputFolder.WRITTEN_ADMISSIONS_PER_SCHOOL
        names = [
            valid_name(folder, n)
            for n in ("Mines Paris", "Centrale Nantes", "Centrale Lyon")
        ]
        make_input_folder(data_dir, folder, *names)

        result = filter_files(folder, Branch.PC)

        assert [n for _, n in result] == [
            "Centrale Lyon",
            "Centrale Nantes",
            "Mines Paris",
        ]

    @pytest.mark.parametrize("folder", FOLDERS)
    def test_captures_the_bank_or_school_name(self, data_dir, folder):
        directory = make_input_folder(data_dir, folder, valid_name(folder))

        assert filter_files(folder, Branch.PC) == [
            (directory / valid_name(folder), NAME_PART_BY_FOLDER[folder][1])
        ]


class TestHasInputFiles:
    def test_missing_folder_is_false(self, data_dir):
        assert not has_input_files(InputFolder.ORAL_STATUSES_PER_BANK, Branch.PC)

    def test_folder_without_matching_file_is_false(self, data_dir):
        folder = InputFolder.ORAL_STATUSES_PER_BANK
        make_input_folder(data_dir, folder, "notes.xlsx")

        assert not has_input_files(folder, Branch.PC)

    def test_only_another_branch_files_is_false(self, data_dir):
        folder = InputFolder.ORAL_STATUSES_PER_BANK
        make_input_folder(data_dir, folder, valid_name(folder).replace("PC", "MP"))

        assert not has_input_files(folder, Branch.PC)

    def test_matching_file_is_true(self, data_dir):
        folder = InputFolder.ORAL_STATUSES_PER_BANK
        make_input_folder(data_dir, folder, valid_name(folder))

        assert has_input_files(folder, Branch.PC)


class TestNamedColumns:
    def test_blank_headers_are_skipped_keeping_the_index_of_later_columns(self):
        headers = ["Numéro", "Nom", "Prénom", "Centrale Lyon", None, "", "Mines Paris"]

        assert named_columns(headers, 3) == [(3, "Centrale Lyon"), (6, "Mines Paris")]

    def test_without_named_columns_from_start_returns_nothing(self):
        assert named_columns(["Numéro", "Nom", "Prénom", None], 3) == []

    def test_returns_the_index_and_header_of_each_column_from_start(self):
        headers = ["Numéro", "Nom", "Prénom", "Maths 1", "Physique"]

        assert named_columns(headers, 3) == [(3, "Maths 1"), (4, "Physique")]


class TestNormalizeHeaderRow:
    def test_empty_row_gives_empty_list(self):
        assert normalize_header_row(()) == []

    def test_all_none_row_gives_empty_list(self):
        assert normalize_header_row((None, None)) == []

    def test_inner_none_is_kept(self):
        assert normalize_header_row(("Nom", None, "Prénom")) == [
            "Nom",
            None,
            "Prénom",
        ]

    def test_trailing_nones_are_stripped(self):
        assert normalize_header_row(("Nom", "Prénom", None, None)) == [
            "Nom",
            "Prénom",
        ]

    def test_values_are_stripped_and_turned_into_strings(self):
        assert normalize_header_row(("  Nom ", 12, 2.5)) == ["Nom", "12", "2.5"]


class TestValidateNameColumns:
    @pytest.mark.parametrize(("last_name", "first_name"), [(None, "A"), ("B", None)])
    def test_missing_name_gives_an_error(self, last_name, first_name):
        error = validate_name_columns(4, last_name, first_name, "f.xlsx")

        assert error == (
            f"f.xlsx row 4: missing Nom or Prénom "
            f"(Nom={last_name!r}, Prénom={first_name!r})."
        )

    def test_both_names_give_none(self):
        assert validate_name_columns(4, "Dupont", "Alice", "f.xlsx") is None


class TestValidateNonEmptyFile:
    def test_no_rows_gives_an_error(self):
        assert validate_non_empty_file([], "f.xlsx") == "f.xlsx: file is empty"

    def test_rows_give_none(self):
        assert validate_non_empty_file([("a",)], "f.xlsx") is None


class TestRaiseIfErrors:
    def test_message_lists_every_error_under_the_title(self):
        with pytest.raises(ValueError) as error:
            raise_if_errors(["first", "second"], title="Bad")

        assert str(error.value) == "Bad:\n- first\n- second"

    def test_default_title(self):
        with pytest.raises(ValueError, match="^Invalid input format:\n- only$"):
            raise_if_errors(["only"])

    def test_no_errors_does_not_raise(self):
        raise_if_errors([])


class TestFindStudentsFiles:
    def test_no_file_gives_empty_dict(self, data_dir):
        (data_dir / "input").mkdir()

        assert find_students_files() == {}

    @pytest.mark.parametrize(
        "name",
        [
            "students_2026 (template).xlsx",
            "students_26.xlsx",
            "students_20267.xlsx",
            "students_2026.xlsx.bak",
            "students_abcd.xlsx",
            "students_2026.xls",
        ],
    )
    def test_other_names_are_ignored(self, data_dir, name):
        (data_dir / "input").mkdir()
        (data_dir / "input" / name).touch()

        assert find_students_files() == {}

    def test_files_are_keyed_by_year(self, data_dir):
        (data_dir / "input").mkdir()
        for year in (2025, 2026):
            (data_dir / "input" / f"students_{year}.xlsx").touch()

        assert find_students_files() == {
            2025: data_dir / "input" / "students_2025.xlsx",
            2026: data_dir / "input" / "students_2026.xlsx",
        }


class TestValidateStudentsInput:
    def test_no_file_raises_naming_the_folder(self, data_dir):
        (data_dir / "input").mkdir()

        with pytest.raises(FileNotFoundError, match=str(data_dir / "input")):
            validate_students_input([Branch.PC])

    def test_template_name_is_not_a_students_file(self, data_dir):
        (data_dir / "input").mkdir()
        (data_dir / "input" / "students_2026 (template).xlsx").touch()

        with pytest.raises(FileNotFoundError):
            validate_students_input([Branch.PC])

    def test_invalid_sheets_raise(self, data_dir):
        (data_dir / "input").mkdir()
        (data_dir / "input" / "students_2026.xlsx").write_bytes(
            STUDENTS_FIXTURE.read_bytes()
        )

        with pytest.raises(ValueError, match="Missing"):
            validate_students_input([Branch.PC, Branch.MP])

    def test_one_file_returns_its_year_and_path(self, data_dir):
        (data_dir / "input").mkdir()
        path = data_dir / "input" / "students_2026.xlsx"
        path.write_bytes(STUDENTS_FIXTURE.read_bytes())

        assert validate_students_input([Branch.PC]) == (2026, path)


class TestChooseYear:
    def test_invalid_input_is_asked_again(self, monkeypatch, capsys):
        answers = iter(["abc", "2030", "", " 2025 "])
        prompts = []

        def fake_input(prompt):
            prompts.append(prompt)
            return next(answers)

        monkeypatch.setattr("builtins.input", fake_input)

        year = choose_year({2025: "a", 2026: "b"})

        assert year == 2025
        assert prompts == [
            "Type the year to use: ",
            "Not a valid year, try again: ",
            "Not a valid year, try again: ",
            "Not a valid year, try again: ",
        ]
        out = capsys.readouterr().out
        assert "  - 2025" in out
        assert "  - 2026" in out

    def test_one_year_is_returned_without_prompting(self, monkeypatch):
        def fail(_):
            raise AssertionError("must not prompt")

        monkeypatch.setattr("builtins.input", fail)

        assert choose_year({2026: "a"}) == 2026

    def test_chosen_year_is_returned_among_several(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda _: "2026")

        assert choose_year({2025: "a", 2026: "b"}) == 2026


class TestValidateStudentSheets:
    def test_missing_and_unexpected_sheets_are_named(self):
        with pytest.raises(ValueError) as error:
            validate_student_sheets(STUDENTS_FIXTURE, [Branch.MP])

        message = str(error.value)
        missing, unexpected = message.split("Unexpected:")
        assert "MP" in missing
        assert "PC" in unexpected

    def test_missing_sheet_is_named(self):
        with pytest.raises(ValueError, match=r"Missing: \[.*MP.*\], Unexpected: \[\]"):
            validate_student_sheets(STUDENTS_FIXTURE, [Branch.PC, Branch.MP])

    def test_unexpected_sheet_is_named(self):
        with pytest.raises(ValueError, match=r"Missing: \[\], Unexpected: \['PC'\]"):
            validate_student_sheets(STUDENTS_FIXTURE, [])

    def test_matching_branches_pass(self):
        validate_student_sheets(STUDENTS_FIXTURE, [Branch.PC])


class TestPadRows:
    def test_no_rows_stay_empty(self):
        assert pad_rows([]) == []

    def test_short_rows_are_padded_with_none_to_the_widest_row(self):
        rows = [("Numéro", "Nom", "Prénom", "Centrale Lyon"), (2,), (3, "Durand")]

        assert pad_rows(rows) == [
            ("Numéro", "Nom", "Prénom", "Centrale Lyon"),
            (2, None, None, None),
            (3, "Durand", None, None),
        ]


class TestReadXlsxRows:
    def test_only_the_first_sheet_is_read(self, tmp_path):
        workbook = openpyxl.Workbook()
        workbook.active.append(["first", 1])
        workbook.create_sheet("Other").append(["second", 2])
        path = tmp_path / "two_sheets.xlsx"
        workbook.save(path)

        assert read_xlsx_rows(path) == [("first", 1)]

    def test_reads_the_rows_of_the_fixture(self):
        rows = read_xlsx_rows(STUDENTS_FIXTURE)

        assert rows[0] == ("Nom", "Prénom", "Redoublant")
        assert rows[1][:2] == ("Dupont", "Alice")
