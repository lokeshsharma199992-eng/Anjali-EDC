# User guide

## First-time setup
Open the local website. Create the first Super Admin account. The username and password are chosen by the administrator; there is no shared starter credential.

## Create staff accounts
Super Admin → Administration → Create user. Assign the minimum role needed. Share temporary credentials through a secure channel. Users can change their own password in Settings.

## Add a participant
Participants → Add participant. Complete the Annexure C fields, screening and consent state. Leave Patient ID blank to generate the next number, or type a study number. For example, 25 becomes IDA-0025. To change it, choose Edit, enter the corrected code and provide a reason. Visits, assessments, queries and documents stay linked. The audit records both codes. Removed participants still reserve their codes. Mark a participant Eligible only after consent is obtained and the approved eligibility review has been completed.

## Record visits
Open a participant → Visits → Add visit. Enter measurements, Hb/ferritin/TIBC where available, prescribed formulation, elemental iron amount, frequency, medication start date and concomitant medications exactly as documented.

## Record symptoms
Open participant → Symptom Diary → Record symptom. Enter each symptom separately using the protocol's 0–3 rating. Multiple symptom records may be entered for the same day.

## Assessments
- OISEM-P: select all seven item scores. Total is calculated automatically (0–21).
- Naranjo: answer the ten items. The score and causality band are calculated automatically.
- Hartwig & Siegel: choose the documented level; category is derived using the protocol bands.
- DRP: select the Annexure D Problem, Cause, Intervention, Acceptance and Status codes.

## Review and correct data

The form flags invalid values as you type. Correct blocking errors before saving. Plausible discrepancies, such as a missing consent date, a BMI mismatch or a repeated diary entry, open a query when saved. The Dashboard lists items needing attention. Go to Data Queries, open the participant, verify the source, then use Update to record a response and mark the query Resolved or Closed. Correcting a field alone does not close a query.

## Read the charts

Dashboard and Safety analytics use active records. Enrollment requires both eligibility and obtained consent. Baseline Hb comes from the participant form or a baseline visit. Follow-up Hb uses visit order by date, and missing measurements stay blank. Use Final visit to indicate completion. The weekly heatmap counts each participant once per symptom and week. Only participants with an entry for that symptom in that week contribute to its denominator, including zero scores. Week 1 starts at iron initiation, falling back to baseline visit and then admission. These descriptive windows do not set the visit schedule.

## Data exports

Graphs is the first sheet of the Excel download. Seven editable charts and the weekly heatmap use the same summaries as the dashboard at export time. Download again to include newly saved entries. The original hidden fields remain in storage for historical records.

Data Export → Complete XLSX, Master Clinical Proforma CSV, CSV Bundle ZIP, PDF summary, DOCX summary or Admin JSON backup. XLSX and CSV exports are generated from all saved database records. The one-row-per-participant Master Clinical Proforma flattens the nested Demographics, Obstetric and Clinical CRF fields into separate columns; repeated visits, symptom entries and assessments are kept as separate row-based datasets. Research exports omit direct identifiers and hospital codes by default. Free-text notes remain as entered and must be reviewed for accidental identifiers before external sharing. The JSON backup is a full recovery artifact, not a de-identified statistical dataset.

## Roles
- Super Admin: user management, settings, exports, backup and full study operations.
- Principal Investigator: study oversight, review, audit and exports.
- Research Coordinator: enrollment workflow, participant data, follow-up and queries.
- Data Entry Researcher: authorized participant data and assessments.
- Statistician: read-only study data and exports; direct hospital code is hidden.
- Auditor: read-only access and audit history.
