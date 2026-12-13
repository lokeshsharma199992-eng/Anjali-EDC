# User guide

## First-time setup
Open the local website. Create the first Super Admin account. The username and password are chosen by the administrator; there is no shared starter credential.

## Create staff accounts
Super Admin → Administration → Create user. Assign the minimum role needed. Share temporary credentials through a secure channel. Users can change their own password in Settings.

## Add a participant
Participants → Add participant. Complete the Annexure C fields, screening and consent state. A sequential Study ID is generated automatically. Mark a participant Eligible only after consent is obtained and the approved eligibility review has been completed.

## Record visits
Open a participant → Visits → Add visit. Enter measurements, Hb/ferritin/TIBC where available, prescribed formulation, elemental iron amount, frequency, medication start date and concomitant medications exactly as documented.

## Record symptoms
Open participant → Symptom Diary → Record symptom. Enter each symptom separately using the protocol's 0–3 rating. Multiple symptom records may be entered for the same day.

## Assessments
- OISEM-P: select all seven item scores. Total is calculated automatically (0–21).
- Naranjo: answer the ten items. The score and causality band are calculated automatically.
- Hartwig & Siegel: choose the documented level; category is derived using the protocol bands.
- DRP: select the Annexure D Problem, Cause, Intervention, Acceptance and Status codes.
- MARS-5: do not score until the PI has approved the exact questionnaire and scoring instructions.

## Data exports
Data Export → Complete XLSX, Master Clinical Proforma CSV, CSV Bundle ZIP, PDF summary, DOCX summary or Admin JSON backup. XLSX and CSV exports are generated from all saved database records. The one-row-per-participant Master Clinical Proforma flattens the nested Demographics, Obstetric and Clinical CRF fields into separate columns; repeated visits, symptom entries and assessments are kept as separate row-based datasets. Research exports omit direct identifiers and hospital codes by default. Free-text notes remain as entered and must be reviewed for accidental identifiers before external sharing. The JSON backup is a full recovery artifact, not a de-identified statistical dataset.

## Roles
- Super Admin: user management, settings, exports, backup and full study operations.
- Principal Investigator: study oversight, review, audit and exports.
- Research Coordinator: enrollment workflow, participant data, follow-up and queries.
- Data Entry Researcher: authorized participant data and assessments.
- Statistician: read-only study data and exports; direct hospital code is hidden.
- Auditor: read-only access and audit history.
