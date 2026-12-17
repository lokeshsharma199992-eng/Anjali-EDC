# IDA Research EDC — Standalone Website

A locally hosted, responsive Electronic Data Capture (EDC) website preconfigured for the prospective observational study in the supplied protocol:

**A Prospective Observational Study on the Side Effects of Oral Iron Supplementation Among Pregnant Women with Iron Deficiency Anemia**

Study site in protocol: Maa Hospital, Kalol, Gujarat. Configured sample target: 96 (the discrepancy within the protocol's finite-population calculation is flagged for PI confirmation).

## Quick start on Windows

1. Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/). During setup, select **Add Python to PATH**.
2. Extract this ZIP to a folder you control (for example, `Documents\IDA-Research-EDC`).
3. Double-click `install.bat` and allow the packages to install.
4. Double-click `start.bat`.
5. Your browser opens at `http://127.0.0.1:8000`.
6. On first run, create your own Super Admin name, username and strong password (at least 12 characters). There is no built-in default password.

### Preview on your phone (same Wi-Fi, synthetic data only)

After running `install.bat`, double-click `start-phone-preview.bat`. It prints a local network URL such as `http://192.168.x.x:8000`; open that URL on a phone connected to the same Wi-Fi. Allow Python through Windows Firewall on a private network if prompted. This mode uses unencrypted HTTP and is only for a visual/functionality demo with synthetic records. Do not enter real patient information from a phone using this mode.

## Quick start on macOS / Linux

Open Terminal in the extracted project folder and run:

```bash
chmod +x start.sh
./start.sh
```

Open `http://127.0.0.1:8000` and complete the first-run Super Admin setup.

## What is functional

- First-run Super Admin setup; secure sign-in and sign-out.
- Password hashing (PBKDF2-HMAC-SHA256), server-side sessions, CSRF tokens and login throttling.
- Backend-enforced roles: Super Admin, Principal Investigator, Research Coordinator, Data Entry Researcher, Statistician and Auditor.
- User creation, role changes, account activation/deactivation, password reset by Super Admin, and self-service password change.
- Participant registration with sequential study IDs, screening status and consent status validation.
- Annexure C CRF sections: demographics/vitals, admission date, weight/BMI, obstetric GPA, gestational age, baseline Hb, ferritin/TIBC, oral iron details, initiation date, concomitant medicines, and Annexure C DRP presence checklist.
- Visit / follow-up records; laboratory and medication details.
- Daily symptom diary for the seven protocol symptoms (0–3 severity).
- OISEM-P: seven items, 0–3 each, auto-summed 0–21; no invented total-score severity categories.
- Naranjo: all 10 Annexure D questions, protocol item scoring and automatic standard causality category.
- Hartwig & Siegel severity levels 1, 2, 3, 4a, 4b, 5, 6 and 7; Mild 1–2, Moderate 3–4b and Severe 5–7.
- Annexure D DRP classification (P1–P4, C1–C3, I1–I3, A1–A3, S1–S4).
- Participant documents (PDF, PNG, JPEG up to 10 MB) encrypted at rest using a locally generated Fernet key.
- Data queries and an append-only application audit log.
- Dashboard and descriptive analytics calculated from saved database records.
- Complete de-identified Excel export with flattened Master Clinical Proforma plus separate Screening & Consent, Demographics & Vitals, Obstetric History, Baseline Labs, Medication Details, Annexure C DRP, Follow-up Visits, Symptom Diary, OISEM-P, Naranjo, Hartwig & Siegel, Annexure D DRP, Data Queries, Document Index, Audit Trail and Data Dictionary sheets.
- Master Clinical Proforma CSV and ZIP bundle containing one flat CSV per dataset; PDF and DOCX study summaries; Admin-only JSON recovery backup.
- Descriptive study summary reports in PDF and editable DOCX.
- Admin-only JSON database backup.
- Medical-blue/white bright theme and medical-blue/light-grey dark theme, with a persistent theme toggle.
- Mobile-responsive layout and installable PWA shell.

## Important protocol items intentionally not guessed

- **MARS-5:** the supplied protocol identifies the scale but deployment copy did not provide enough approved questionnaire/scoring detail to implement scoring. It remains pending PI confirmation.
- **OISEM-P cutoffs:** protocol lists total range 0–21 but does not provide validated total-score severity cutoffs. The application only calculates the sum and does not label mild/moderate/severe.
- **Follow-up intervals:** PIS describes daily symptom tracking and routine antenatal visits but does not specify a fixed interval. The application allows visits to be entered, but does not invent a schedule.
- **Sample size:** protocol's final target is 96, while its finite-population calculation reports a core adjusted requirement of 86. The application uses 96 as the provisional configured target and flags PI reconciliation.
- **Consent:** consent status and document storage are available; an upload does not itself prove valid consent. Authorized staff must verify the signed consent under institutional procedure.

## Data storage and security

- SQLite database, generated encryption key and encrypted documents are stored under `instance/`.
- Keep the whole project folder in a private location. Back up `instance/` securely and keep the encryption key with the backup. If the key is lost, encrypted hospital codes and uploaded documents cannot be recovered.
- The application binds to `127.0.0.1` by default. It is intended for one local computer / local installation. Do not expose it to the public internet or an untrusted Wi-Fi network.
- The service worker caches only the website shell; authenticated API requests and patient data are **not** cached for offline use. This is deliberate to avoid retaining sensitive records in unencrypted browser storage. The application itself runs locally on the laptop and does not need internet once Python and its packages are installed, but it is not an offline-sync EDC and does not support offline form submission when the local server is stopped.
- The default local HTTP server is not a production HTTPS deployment. For phone preview on the same LAN, use `start-phone-preview.bat` with synthetic data only. For multiple remote users or real clinical deployment, place it behind a properly configured HTTPS reverse proxy, harden the host, use a managed database, perform security testing, and obtain institutional approval.
- Application security controls do not constitute a claim of DPDP Act compliance, GCP validation, 21 CFR Part 11 compliance, IEC/IRB approval, or medical-device certification.

## Database backup

Sign in as Super Admin → Data Export → JSON backup, or download the XLSX/CSV research datasets. JSON backup includes user password hashes and encrypted values, so protect it as sensitive material. For full recovery, copy the entire `instance/` directory while the application is stopped.

## Current analysis scope

The Analytics page currently provides database-derived descriptive summaries. Inferential tests (Chi-square, Fisher exact, t-test, Mann–Whitney U and logistic regression) are not implemented in this standalone release. They should be added only with a PI-approved analysis plan, variable coding and assumption checks. The MARS-5 scoring and OISEM-P total-score cutoffs remain disabled as described above.

## Development and tests

```bash
python -m py_compile app/*.py
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Never use real patient data in a development/test copy. Verify calculations, data exports, permissions and backups independently before any research use.

## Deploying a browser preview (Render)

The repository includes a Dockerfile and a root-level `render.yaml` for a **free demo preview**. It can be deployed from the `ida-research-edc` branch using Render Blueprint. The free preview has an ephemeral filesystem: database records, encryption keys, and uploaded documents can be lost when the service restarts or redeploys. **Use synthetic data only. Never enter real patient data in the free preview.**

For a persistent test deployment, review `render.persistent.example.yaml`. It attaches a paid persistent disk at `/var/data`; this can incur charges. Check current pricing and obtain approval before deploying it. The app uses a single SQLite database on the attached disk and must remain a single instance. This is not yet a validated multi-site production research platform.

The app supports `IDA_EDC_DATA_DIR` to place the SQLite database, encryption key, and encrypted documents under a persistent volume. `IDA_EDC_KEY_FILE` and `IDA_EDC_DOCS_DIR` can override those paths independently. On HTTPS deployments set `IDA_EDC_HTTPS_ONLY=1` so the session cookie is marked Secure.

### GitHub-to-Render preview

1. Push this project folder and the root `render.yaml` to the `ida-research-edc` branch.
2. Connect the GitHub repository in Render and select **Blueprint** / the repository's `render.yaml`.
3. Deploy the free preview. Wait for `/api/status` health check to pass.
4. Create the first Super Admin at the new HTTPS URL.
5. Use synthetic data only on this free preview.

To retain actual study data, do not use the free preview. First arrange persistent paid storage, backup/recovery, an institutional security review, a documented data-processing arrangement, access governance, and ethics/privacy approval. The included persistent example is for limited testing, not a claim of regulatory compliance or GCP validation.

## Supabase + Render deployment (PostgreSQL)

This deployment package supports a hosted PostgreSQL database when `DATABASE_URL` is configured. Local runs without `DATABASE_URL` continue to use SQLite.

For a free Render app service with durable database records, configure these server-side environment variables on Render:

- `DATABASE_URL`: Supabase Session Pooler URI for the Mumbai project (port 5432).
- `SUPABASE_URL`: project URL for the same Supabase project.
- `SUPABASE_SERVICE_ROLE_KEY`: server-only legacy `service_role` key; never expose it in browser code or GitHub.
- `IDA_EDC_ENCRYPTION_SECRET`: stable random secret, kept backed up and unchanged. It protects encrypted hospital codes and uploaded documents.

On startup the app creates its PostgreSQL tables and a private Supabase Storage bucket (`ida-edc-documents`). Participant documents are encrypted before being uploaded. See `../README-SUPABASE-MIGRATION.md` for the deployment checklist.

The Free Render service can sleep and has an ephemeral local filesystem. Database records are stored in Supabase PostgreSQL and documents in Supabase Storage, not on Render's local disk. This remains a demonstration deployment, not an approved clinical research production environment.
