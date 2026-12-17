# Step-by-step: Supabase + Render Free for IDA Research EDC

## A. Keep these details private

Do not paste secrets into ChatGPT, screenshots, GitHub, or frontend files:
- Supabase database password / full `DATABASE_URL`
- Supabase legacy `service_role` key
- `IDA_EDC_ENCRYPTION_SECRET`

The Supabase project URL and project reference are not passwords, but use the URL for the same Mumbai project throughout.

## B. Supabase values to collect

1. `DATABASE_URL`: Connect → Direct Connection → Session pooler → URI. Use port 5432 and replace the password placeholder locally. Percent-encode special characters in the password.
2. `SUPABASE_URL`: Project Settings → API → Project URL.
3. `SUPABASE_SERVICE_ROLE_KEY`: Project Settings → API Keys → Publishable and secret API keys → copy the `sb_secret_...` key for server-side use. Never use the publishable/anon key. The app sends new `sb_secret_` keys in the `apikey` header only. A legacy `service_role` JWT may also work if your project has one, but Supabase is deprecating legacy keys.

## C. Generate a stable encryption secret on Windows

Open PowerShell and run:

```powershell
$bytes = New-Object byte[] 48
[System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
[Convert]::ToBase64String($bytes)
```

Copy the output into a password manager. Set it in Render as `IDA_EDC_ENCRYPTION_SECRET`. Keep it unchanged and backed up; changing it later makes previously encrypted hospital codes and documents unreadable.

## D. GitHub repository structure

Upload the contents of this ZIP into the root of the `main` branch of the `Anjali-EDC` repository. Keep these paths at repository root:

```text
render.yaml
render.persistent.example.yaml
ida-research-edc-website/
  Dockerfile
  requirements.txt
  app/
  static/
```

Do not put `render.yaml` inside `ida-research-edc-website/`, and do not nest the folder inside the old React `ida-research-edc/` folder.

## E. Render Blueprint

1. Open Render → New + → Blueprint.
2. Choose the `lokeshsharma199992-eng/Anjali-EDC` repository and branch `main`.
3. Render reads root `render.yaml` from `Anjali-EDC` → `main` and proposes a separate Web Service called `anjali-ida-edc-supabase`.
4. Review the plan. This is a Free service. The blueprint declares four secret variables as manual inputs: `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, and `IDA_EDC_ENCRYPTION_SECRET`.
5. Set those values in the Render service Environment page if not entered during blueprint setup. Do not publish them.
6. Deploy. On startup the app creates its PostgreSQL schema and private Supabase Storage bucket automatically.

## F. Verify before any real study data

1. Open the new Render URL and complete one-time Super Admin setup.
2. Add a clearly synthetic participant.
3. Log out, close the browser, open the URL again, and log in with the same admin account.
4. Confirm the synthetic participant remains visible.
5. Restart/redeploy the Render service and check again.
6. Test a synthetic PDF upload/download and confirm the file remains available.

Do not enter identifiable patient data until the institution has approved the hosting, privacy, security, access controls, backups, and applicable research/data-protection requirements. Free-tier service is a test deployment, not validated clinical research infrastructure.
