"""Vercel entrypoint. Serve only the existing, configured Supabase study."""
import os
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

REQUIRED = ("DATABASE_URL", "IDA_EDC_ENCRYPTION_SECRET",
            "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY")


def configured():
    return (os.getenv("VERCEL_ENV") == "production"
            and all(os.getenv(key, "").strip() for key in REQUIRED)
            and os.environ["DATABASE_URL"].strip().startswith(("postgres://", "postgresql://"))
            and os.environ["SUPABASE_URL"].strip().startswith("https://"))


if configured():
    # Only temporary directories are writable on Vercel. App data is remote.
    os.environ.update(IDA_EDC_DATA_DIR="/tmp/ida-edc", IDA_EDC_HTTPS_ONLY="1",
                      IDA_EDC_SERVERLESS="1")
    from app.main import app
else:
    # Prevent a missing secret or preview deployment from creating a local
    # database, offering first-admin registration or accepting credentials.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    headers = {"Cache-Control":"no-store", "X-Robots-Tag":"noindex, nofollow",
               "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'none'",
               "X-Content-Type-Options":"nosniff"}

    @app.get("/")
    def pending():
        return HTMLResponse("""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>IDA Research EDC</title>
<style>body{margin:0;background:#0d1b2a;color:#edf4fb;font:16px/1.55 system-ui;display:grid;
min-height:100svh;place-items:center}main{max-width:30rem;padding:2rem}strong{color:#86bdee}
h1{font-size:1.65rem;margin:.5rem 0}p{color:#c2d4e6;margin:0}</style></head>
<body><main><strong>IDA Research EDC</strong><h1>Study workspace is being configured</h1>
<p>Sign-in and data entry will be available once the study database is connected.
Please continue using your current study link.</p></main></body></html>""", headers=headers)

    @app.api_route("/{path:path}", methods=["GET","POST","PUT","PATCH","DELETE","HEAD"])
    def blocked(path: str):
        return JSONResponse({"status":"configuration_pending","detail":"Study database is not connected."},
                            status_code=503, headers=headers)
