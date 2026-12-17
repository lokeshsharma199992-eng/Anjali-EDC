# IDA Research EDC — Supabase migration package

This package keeps the FastAPI application and moves its durable data to Supabase:

- PostgreSQL is selected when `DATABASE_URL` is set. Without it, local development continues to use SQLite.
- Uploaded participant documents are encrypted and stored in a private Supabase Storage bucket when `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` are set. The app attempts to create the private bucket `ida-edc-documents` on first startup.
- Set `IDA_EDC_ENCRYPTION_SECRET` to a strong, stable secret. Do not change it after storing encrypted hospital codes or documents, or those encrypted values cannot be decrypted.
- Never expose `DATABASE_URL` or `SUPABASE_SERVICE_ROLE_KEY` in the browser, frontend, GitHub, screenshots, or chat.

## Required Render environment variables

1. `DATABASE_URL`: Supabase Session Pooler URI for the Mumbai project, using port 5432. Replace the password placeholder locally; percent-encode special characters in the password.
2. `SUPABASE_URL`: `https://<project-ref>.supabase.co` for the same Mumbai project.
3. `SUPABASE_SERVICE_ROLE_KEY`: Supabase server-only service role/secret key. Do not use the anon/publishable key here.
4. `IDA_EDC_ENCRYPTION_SECRET`: a strong random secret of at least 32 characters. Keep it stable and back it up securely.

`SUPABASE_STORAGE_BUCKET` defaults to `ida-edc-documents` and can be left as configured in `render.yaml`.

## Deployment notes

This deployment package is configured for the `Anjali-EDC` GitHub repository on its `main` branch. The Docker application folder must remain at repository path `ida-research-edc-website/`.

- `render.yaml` provisions a separate Free Docker Web Service named `anjali-ida-edc-supabase`, so it does not overwrite the earlier static preview site.
- Free Render web services may sleep and their local filesystem is ephemeral. This is acceptable for application code only because structured data is in Supabase PostgreSQL and document files are in Supabase Storage.
- First launch creates database tables and attempts to create the private storage bucket. It does not create the first administrator automatically; open the app and complete the one-time setup form.
- Do not use this free-tier demonstration deployment for identifiable clinical data until the institution approves the hosting, security, privacy, access control, backup, and applicable regulatory requirements.
