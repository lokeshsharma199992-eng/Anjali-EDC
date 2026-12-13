# Release update — v1.1.0

## Complete research exports

- `ida-research-export.xlsx` now contains 19 structured worksheets.
- `Master Clinical Proforma` is a flat one-row-per-participant table. Nested Demographics, Obstetric and Clinical JSON values are expanded into separate labelled columns.
- Visits, daily symptom diary records, OISEM-P, Naranjo, Hartwig & Siegel, Other Assessments, Annexure C DRP checklist, Annexure D DRP classification, data queries, document index, audit trail and data dictionary are separate worksheets.
- `/api/export.csv` returns the flat Master Clinical Proforma CSV.
- `/api/export.csv.zip` returns one flat CSV per workbook dataset.
- PDF and DOCX summary reports remain available.
- Research exports are de-identified by default: direct identifier-like fields, encrypted hospital codes, IP addresses and original uploaded filenames are omitted. Free-text clinical notes and query text are preserved as entered; users must review those fields for accidental identifiers before external sharing.
- Withdrawn participants and their saved records remain present and are clearly labelled. Follow the approved study withdrawal and data-retention policy before analysis.

## Workbook layout

1. Export Summary
2. Master Clinical Proforma
3. Screening & Consent
4. Demographics & Vitals
5. Obstetric History
6. Baseline Labs
7. Medication Details
8. Annexure C DRP
9. Follow-up Visits
10. Symptom Diary
11. OISEM-P
12. Naranjo
13. Hartwig & Siegel
14. Other Assessments
15. Annexure D DRP
16. Data Queries
17. Document Index
18. Audit Trail
19. Data Dictionary

## Visual refresh

- Bright mode: white surfaces, light-grey page background and medical-blue accents.
- Dark mode: deep navy background, slate/light-grey cards and medical-blue accents.
- Medical-blue logo and PWA theme color.

## Installation improvement

The Windows installer invokes pip through the virtual-environment Python executable (`python -m pip`) rather than `pip.exe`. This avoids the executable-blocking problem some Windows Device Guard configurations raised during initial setup.

## Important limitations

- The Document Index lists encrypted uploaded documents; the binary document files remain in the local encrypted `instance/documents` store and are not embedded inside the research workbook or CSV bundle.
- Free-text fields cannot be reliably de-identified automatically. Review them before external sharing.
- MARS-5 remains disabled until the PI supplies/approves the full questionnaire and scoring.
- No OISEM-P total-score severity cutoffs or fixed follow-up schedule are invented.
- This application is a local research data-entry tool, not a certified/validated clinical EDC or a public multi-user hosting deployment.
