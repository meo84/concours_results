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

Expected summary statuses: Alice A at Nantes and rank 3 at Lyon, Bob NA at
Nantes and NC at Lyon, Chloé NA at both.

## Banks and schools

Every fixture uses the bank "Centrale" and its schools "Centrale Lyon" and
"Centrale Nantes". A test that needs an unknown bank or school, or a second one,
uses "Mines-Ponts" and "Mines Paris" in code.

## `edge/unsized_sheets/input`

A written statuses file `(unsized)` saved without the sheet size (`<dimension>`),
as some exports do, so openpyxl returns rows that stop at their last non-empty
cell. It has a row holding only its Numéro, and Chloé's Centrale Nantes cell left
empty.
