from __future__ import annotations

import os
from urllib.parse import quote
import httpx

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
SUPABASE_STORAGE_BUCKET = os.environ.get("SUPABASE_STORAGE_BUCKET", "ida-edc-documents").strip()


def storage_enabled() -> bool:
    return bool(SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY)


def _headers() -> dict[str, str]:
    if not storage_enabled():
        raise RuntimeError("Supabase Storage is not configured")
    # New Supabase sb_secret_ keys are opaque API keys, not JWTs:
    # send them in apikey only. Legacy service_role JWTs still accept Bearer.
    headers = {"apikey": SUPABASE_SERVICE_ROLE_KEY}
    if not SUPABASE_SERVICE_ROLE_KEY.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {SUPABASE_SERVICE_ROLE_KEY}"
    return headers


def ensure_storage_bucket() -> None:
    """Create a private bucket on first startup, if possible.

    Storage setup is deliberately fail-soft: a temporary/permission/configuration
    error in Storage must not take the whole EDC offline when PostgreSQL is healthy.
    The response detail is logged without exposing request headers or secrets.
    """
    if not storage_enabled():
        return
    try:
        with httpx.Client(timeout=20) as client:
            check = client.get(
                f"{SUPABASE_URL}/storage/v1/bucket/{quote(SUPABASE_STORAGE_BUCKET, safe='')}",
                headers=_headers(),
            )
            if check.status_code == 200:
                return
            if check.status_code == 404:
                created = client.post(
                    f"{SUPABASE_URL}/storage/v1/bucket",
                    headers={**_headers(), "Content-Type": "application/json"},
                    json={
                        "id": SUPABASE_STORAGE_BUCKET,
                        "name": SUPABASE_STORAGE_BUCKET,
                        "public": False,
                        "file_size_limit": 10 * 1024 * 1024,
                    },
                )
                if created.status_code not in (200, 201, 409):
                    print(
                        f"WARNING: Supabase Storage bucket creation failed "
                        f"({created.status_code}): {created.text[:500]}",
                        flush=True,
                    )
                return
            print(
                f"WARNING: Supabase Storage bucket check failed "
                f"({check.status_code}): {check.text[:500]}",
                flush=True,
            )
    except httpx.HTTPError as exc:
        print(
            f"WARNING: Supabase Storage initialization request failed: {type(exc).__name__}: {exc}",
            flush=True,
        )


def upload_encrypted_document(object_name: str, content: bytes, local_path) -> None:
    if storage_enabled():
        path = quote(object_name, safe="/")
        with httpx.Client(timeout=45) as client:
            response = client.post(
                f"{SUPABASE_URL}/storage/v1/object/{quote(SUPABASE_STORAGE_BUCKET, safe='')}/{path}",
                headers={**_headers(), "Content-Type": "application/octet-stream", "x-upsert": "true"},
                content=content,
            )
            response.raise_for_status()
    else:
        local_path.write_bytes(content)


def download_encrypted_document(object_name: str, local_path) -> bytes:
    if storage_enabled():
        path = quote(object_name, safe="/")
        with httpx.Client(timeout=45) as client:
            response = client.get(
                f"{SUPABASE_URL}/storage/v1/object/{quote(SUPABASE_STORAGE_BUCKET, safe='')}/{path}",
                headers=_headers(),
            )
            response.raise_for_status()
            return response.content
    return local_path.read_bytes()
