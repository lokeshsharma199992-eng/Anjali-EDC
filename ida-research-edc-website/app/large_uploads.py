"""Vercel uploads use encrypted temporary parts in the existing private bucket."""
from __future__ import annotations
import json
import secrets
import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from . import storage
from .security import get_fernet

PART_BYTES = 3 * 1024 * 1024
MAX_BYTES = 10 * 1024 * 1024
TICKET_SECONDS = 1800
TYPES = {"application/pdf", "image/jpeg", "image/png"}


class UploadSpec(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_type: str
    size: int = Field(gt=0, le=MAX_BYTES)
    document_type: str = Field(max_length=60)


class UploadRef(BaseModel):
    ticket: str = Field(min_length=1, max_length=4096)


def _open(ticket, pid, user):
    try:
        data = json.loads(get_fernet().decrypt(ticket.encode(), ttl=TICKET_SECONDS))
        if (data["kind"] != "document-parts-v1" or data["pid"] != pid
                or data["uid"] != user["id"] or not secrets.compare_digest(data["csrf"], user["csrf"])):
            raise ValueError()
        return data
    except (InvalidToken, ValueError, KeyError, TypeError):
        raise HTTPException(403, "Upload expired or invalid. Select the file again.") from None


def _names(data):
    count = (data["spec"]["size"] + PART_BYTES - 1) // PART_BYTES
    return [f"edc-staging/{data['id']}/{n}.enc" for n in range(count)]


def _cleanup(names):
    try:
        storage.remove_staged_parts(names)
    except (httpx.HTTPError, ValueError, RuntimeError):
        # Never report a completed upload as failed if housekeeping is delayed.
        print("WARNING: encrypted staging cleanup deferred", flush=True)


def register(app, csrf_check, check_write, save_document, private_bucket):
    root = "/api/participants/{pid}/document-uploads"

    @app.post(root)
    def begin(pid: int, spec: UploadSpec, user=Depends(csrf_check)):
        check_write(user, pid)
        if spec.content_type not in TYPES:
            raise HTTPException(415, "Only PDF, PNG or JPEG documents are accepted")
        private_bucket()
        # Each upload uses a disposable key inside an authenticated, opaque
        # ticket. Neither the ticket nor file metadata is written to logs/URLs.
        data = {"kind":"document-parts-v1", "id":secrets.token_hex(24), "uid":user["id"],
                "pid":pid, "csrf":user["csrf"], "spec":spec.model_dump(),
                "key":Fernet.generate_key().decode()}
        ticket = get_fernet().encrypt(json.dumps(data,ensure_ascii=False).encode()).decode()
        return {"ticket":ticket, "part_bytes":PART_BYTES}

    @app.post(root + "/part")
    def part(pid: int, ticket: str = Form(..., max_length=4096), index: int = Form(...),
             file: UploadFile = File(...), user=Depends(csrf_check)):
        data = _open(ticket, pid, user)
        check_write(user, pid)
        names = _names(data)
        if not 0 <= index < len(names):
            raise HTTPException(422, "Invalid part index")
        raw = file.file.read(PART_BYTES+1)
        if len(raw) != min(PART_BYTES, data["spec"]["size"] - index*PART_BYTES):
            raise HTTPException(422, "Incomplete document part")
        encrypted = Fernet(data["key"].encode()).encrypt(bytes([index]) + raw)
        try:
            storage.upload_encrypted_document(names[index], encrypted, None)
        except httpx.HTTPError:
            raise HTTPException(503, "Private document storage is unavailable") from None
        return {"ok":True, "index":index}

    @app.post(root + "/cancel")
    def cancel(pid: int, ref: UploadRef, user=Depends(csrf_check)):
        data = _open(ref.ticket, pid, user)
        _cleanup(_names(data))
        return {"ok":True}

    @app.post(root + "/complete")
    def complete(pid: int, ref: UploadRef, user=Depends(csrf_check)):
        data = _open(ref.ticket, pid, user)
        check_write(user, pid)
        names = _names(data)
        spec = data["spec"]
        cipher = Fernet(data["key"].encode())
        parts = []
        try:
            for index, name in enumerate(names):
                encrypted = storage.download_encrypted_document(name, None)
                part = cipher.decrypt(encrypted, ttl=TICKET_SECONDS)
                expected = min(PART_BYTES, spec["size"] - index*PART_BYTES)
                if part[:1] != bytes([index]) or len(part) != expected+1:
                    raise HTTPException(422, "Incomplete document upload")
                parts.append(part[1:])
            # Final object uses the existing single encrypted document format.
            return save_document(pid, user, spec["document_type"], spec["filename"],
                                 spec["content_type"], b"".join(parts))
        except (httpx.HTTPError, InvalidToken):
            raise HTTPException(503, "Document parts unavailable. Please select the file again.") from None
        finally:
            _cleanup(names)
