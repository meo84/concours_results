# Test fixtures

## `pipeline/input`

A made-up PC 2026 classroom of three students, with one bank, "Centrale",
two schools, "Centrale Lyon" and "Centrale Nantes", and two written exams,
"Maths 1" and "Physique". The oral stage has one oral file, for Centrale Lyon,
with two oral exams, "Oral Maths" and "Oral Physique".

| Student | Redoublant | Maths 1 | Physique | Lyon written | Nantes written | Lyon oral | Nantes oral |
|---|---|---|---|---|---|---|---|
| Alice Dupont | no | 12.5 | 14 | admissible, 26.5 (avg 13.25) | admissible, 27 (avg 13.5) | classé-e, rank 3, total 40.5 (avg 13.5), oral 14 | none |
| Bob Martin | yes | 9 | 11.5 | admissible, 20.5 (avg 10.25) | non admissible | non classé-e, total 30 (avg 10), oral 9.5 | none |
| Chloé Durand | no | 6 | 7 | non admissible, 13 (avg 6.5) | non admissible | none | none |

Oral exam points: Alice 15 in Oral Maths and 13 in Oral Physique, Bob 9 and 10,
Chloé none.

`oral_weights.xlsx` gives Centrale Lyon a weight of 2 and leaves Centrale
Nantes blank, so the expected Lyon oral averages are Alice 7 and Bob 4.75.

Expected summary statuses: Alice A at Nantes and rank 3 at Lyon, Bob NA at
Nantes and NC at Lyon, Chloé NA at both.

## Banks and schools

Every fixture uses the bank "Centrale" and its schools "Centrale Lyon" and
"Centrale Nantes". A test that needs an unknown bank or school, or a second one,
uses "Mines-Ponts" and "Mines Paris" in code.

## What is a workbook and what is not

Workbooks are committed only where reading the file itself matters. Parsing is
tested on lists of tuples (`validate_rows`) and database writes on the row
dataclasses (`write_<step>`), so the importer tests build their rows in code.
A test that needs a small invalid or empty file writes it into its temporary
root with `write_workbook` in `tests/helpers.py`.

## `invalid/import_classroom_students/input`

`import_classroom_students` reads the workbook directly.
- `students_wrong_headers.xlsx`: the PC sheet has the headers Nom, Prenom and no
  Redoublant.
- `students_missing_name.xlsx`: a row with a Nom and no Prénom.

## `edge/import_classroom_students/input`

Alice marked `r` (lowercase), a blank row, names and flags padded with spaces
(` Bob ` with `R `), and Chloé with `oui`, which is not a redoublant.

## `edge/unsized_sheets/input`

Files saved without the sheet size (`<dimension>`), as some exports do, so
openpyxl returns rows that stop at their last non-empty cell:
- a written statuses file `(unsized)` with a row holding only its Numéro, and
  Chloé's Centrale Nantes cell left empty;
- an oral results file for Centrale Lyon `(unsized)` where Bob's last exam
  cell, Oral Physique, is empty.
