"""Offline tests for the Vercel entrypoint and encrypted document staging."""
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient


class VercelTests(unittest.TestCase):
    def test_no_database_fallback(self):
        config = dict(VERCEL_ENV="production", DATABASE_URL="postgresql://test.invalid/db",
                      SUPABASE_URL="https://test.invalid", IDA_EDC_ENCRYPTION_SECRET="synthetic",
                      SUPABASE_SERVICE_ROLE_KEY="placeholder")
        for key in config:
            with self.subTest(missing=key), patch.dict(os.environ, config, clear=True):
                del os.environ[key]
                pending = runpy.run_path("main.py")["app"]
                with TestClient(pending) as client:
                    self.assertIn("being configured", client.get("/").text)
                    for path in ("/api/setup", "/api/login", "/api/participants"):
                        self.assertEqual(client.post(path).status_code, 503)
                    self.assertEqual(client.get("/api/status").json()["status"], "configuration_pending")
        with patch.dict(os.environ, {**config, "VERCEL_ENV":"preview"}, clear=True):
            self.assertFalse(runpy.run_path("main.py")["configured"]())

    def test_configured_startup_does_not_write(self):
        # Fresh interpreter ensures SQLite from the other tests is never reused.
        config = dict(VERCEL_ENV="production", DATABASE_URL="postgresql://test.invalid/db",
                      SUPABASE_URL="https://test.invalid", IDA_EDC_ENCRYPTION_SECRET="synthetic",
                      SUPABASE_SERVICE_ROLE_KEY="placeholder")
        subprocess.run([sys.executable, "-c", """
from unittest.mock import patch
from fastapi.testclient import TestClient
import main
from app import main as edc
assert main.app is edc.app and edc.SERVERLESS
with patch.object(edc,'warm_db') as warm, patch.object(edc,'init_db') as init, patch.object(edc,'ensure_storage_bucket') as bucket, patch.object(edc,'connect') as db:
    with TestClient(main.app) as client:
        warm.assert_not_called()
        init.assert_not_called()
        bucket.assert_not_called()
        assert client.get('/').status_code == 200
        assert client.post('/api/setup',json={'username':'synthetic','full_name':'Test Only','password':'synthetic-password'}).status_code==403
        assert client.get('/api/participants').status_code==401
        db.assert_not_called()
        rows=db.return_value.__enter__.return_value.execute.return_value
        rows.fetchone.return_value=None
        assert client.get('/api/status').status_code==503
        rows.fetchone.return_value={'present':1}
        status=client.get('/api/status').json()
        assert status['chunked_uploads'] and not status['setup_required']
"""], env=config, check=True, timeout=30)

    def test_upload_parts(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
                "IDA_EDC_ENCRYPTION_SECRET":"test-only", "IDA_EDC_DATA_DIR":tmp,
                "DATABASE_URL":"", "SUPABASE_URL":"", "SUPABASE_SERVICE_ROLE_KEY":""}, clear=True):
            from app.large_uploads import register, MAX_BYTES, PART_BYTES, storage
            staged = {}
            def put(name, data, _):
                self.assertTrue(name.startswith("edc-staging/"))
                self.assertNotIn(b"%PDF-", data)
                staged[name] = data
            def remove(names):
                for name in names:
                    staged.pop(name, None)
            app = FastAPI()
            user = {"id":1, "csrf":"synthetic"}
            save = Mock(return_value={"ok":True})
            permissions, bucket = Mock(), Mock()
            register(app, lambda: user, permissions, save, bucket)
            root = "/api/participants/7/document-uploads"
            raw = b"%PDF-" + b"0" * (MAX_BYTES - 5)
            spec = dict(filename="example.pdf", content_type="application/pdf", size=len(raw), document_type="Test")
            with TestClient(app) as client, patch.object(storage,"upload_encrypted_document",put), \
                    patch.object(storage,"download_encrypted_document",lambda name,_:staged[name]), \
                    patch.object(storage,"remove_staged_parts",remove):
                self.assertEqual(client.post(root,json={**spec,"size":MAX_BYTES+1}).status_code,422)
                result=client.post(root,json=spec).json()
                self.assertEqual(result["part_bytes"], PART_BYTES)
                ref = {"ticket":result["ticket"]}
                bucket.assert_called_once()
                self.assertEqual(client.post(root.replace("/7/","/8/")+"/complete",json=ref).status_code,403)
                for i, start in enumerate(range(0,len(raw),PART_BYTES)):
                    part=raw[start:start+PART_BYTES]
                    r=client.post(root+"/part", data={**ref,"index":i}, files={"file":("part.bin",part)})
                    self.assertEqual(r.status_code,200)
                self.assertEqual(len(staged),4)
                self.assertEqual(client.post(root+"/complete",json=ref).status_code,200)
                save.assert_called_once_with(7,user,"Test","example.pdf","application/pdf",raw)
                self.assertEqual(staged,{})
                self.assertEqual(permissions.call_count,6)
                ref={"ticket":client.post(root,json=spec).json()["ticket"]}
                self.assertEqual(client.post(root+"/part", data={**ref,"index":0},
                    files={"file":("part.bin",raw[:PART_BYTES])}).status_code,200)
                self.assertEqual(client.post(root+"/cancel",json=ref).status_code,200)
                self.assertEqual(staged,{})
