"""Regression tests using an isolated SQLite database and synthetic records only."""
import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

# Never connect to a live database or storage account during these tests.
TEMP = tempfile.TemporaryDirectory()
os.environ.update({
    "DATABASE_URL": "", "SUPABASE_URL": "", "SUPABASE_SERVICE_ROLE_KEY": "",
    "IDA_EDC_DATA_DIR": TEMP.name, "IDA_EDC_DB": str(Path(TEMP.name) / "test.sqlite3"),
    "IDA_EDC_DOCS_DIR": str(Path(TEMP.name) / "documents"),
    "IDA_EDC_KEY_FILE": str(Path(TEMP.name) / "key"),
    "IDA_EDC_ENCRYPTION_SECRET": "synthetic-test-only", "IDA_EDC_HTTPS_ONLY": "0",
})

from fastapi.testclient import TestClient
from app.main import app
from app.db import connect, init_db
from app import db


class ParticipantManagementTests(unittest.TestCase):
    def test_status_and_frontend_cache_policy(self):
        with TestClient(app) as client:
            status = client.get("/api/status")
            self.assertEqual(status.status_code, 200)
            self.assertEqual(status.json()["version"], "1.2.2")
            self.assertEqual(status.headers["cache-control"], "no-store")
            page = client.get("/")
            self.assertIn("app.js?v=1.2.2", page.text)
            for path in ("/", "/static/app.js", "/static/styles.css", "/sw.js"):
                self.assertIn("no-cache", client.get(path).headers["cache-control"])
            from app.main import DatabaseUnavailable
            with patch("app.main.connect", side_effect=DatabaseUnavailable("synthetic error")):
                response = client.get("/api/status")
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.headers["retry-after"], "5")
                self.assertNotIn("synthetic error", response.text)

    def test_edit_remove_restore(self):
        with TestClient(app) as client:
            r = client.post("/api/setup", json={"username":"admin","full_name":"Synthetic Admin","password":"synthetic-password"})
            self.assertEqual(r.status_code, 200, r.text)
            headers = {"X-CSRF-Token":r.json()["csrf"]}
            r = client.post("/api/participants", headers=headers, json={"age":25,"trimester":"2nd","hospital_code":"TEST-001","clinical":{"notes":"original","extra":"preserve"}})
            self.assertEqual(r.status_code,200,r.text)
            p=r.json(); pid=p["id"]; path=f"/api/participants/{pid}"
            edit = {"age":26,"trimester":"3rd","hospital_code":"TEST-002","clinical":{"notes":"corrected","extra":"preserve"},"expected_updated_at":p["updated_at"],"correction_reason":"Synthetic correction"}
            self.assertEqual(client.patch(path,json=edit,headers=headers).status_code,200)
            self.assertEqual(client.patch(path,json=edit,headers=headers).status_code,409)
            detail=client.get(path).json()
            self.assertEqual((detail["age"],detail["trimester"],detail["hospital_code"]),(26,"3rd","TEST-002"))
            self.assertEqual(detail["clinical"]["extra"],"preserve")
            self.assertEqual(client.post(path+"/visits",headers=headers,json={"visit_name":"Test","visit_date":"2026-12-20","hb":10}).status_code,200)
            self.assertEqual(client.post(path+"/symptoms",headers=headers,json={"entry_date":"2026-12-20","symptom":"Nausea","severity":2}).status_code,200)
            self.assertEqual(client.post("/api/assessments/oisem",headers=headers,json={"participant_id":pid,"assessment_date":"2026-12-20","responses":[1]*7}).status_code,200)
            self.assertEqual(client.post("/api/queries",headers=headers,json={"participant_id":pid,"query_text":"Synthetic query"}).status_code,200)
            doc=client.post(path+"/documents",headers=headers,files={"file":("test.pdf",b"%PDF-1.4 synthetic","application/pdf")})
            self.assertEqual(doc.status_code,200,doc.text)
            docid=doc.json()["id"]
            self.assertEqual(client.post(path+"/archive",json={"reason":" "},headers=headers).status_code,422)
            self.assertEqual(client.post(path+"/archive",json={"reason":"Duplicate test entry"}).status_code,403)
            r=client.post(path+"/archive",headers=headers,json={"reason":"Duplicate test entry"})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(client.get("/api/participants").json(),[])
            self.assertEqual(client.get("/api/participants?archived=true").json()[0]["id"],pid)
            self.assertEqual(client.get(path).status_code,404)
            self.assertEqual(client.get(f"/api/documents/{docid}").status_code,404)
            self.assertEqual(client.patch(path,headers=headers,json={"age":27}).status_code,404)
            self.assertEqual(client.post(path+"/archive",headers=headers,json={"reason":"Duplicate"}).status_code,409)
            dashboard=client.get("/api/dashboard").json()
            for key in ("participants","visits","symptom_reports","assessments"):
                self.assertEqual(dashboard[key],0,key)
            self.assertEqual(client.get("/api/visits").json(),[])
            self.assertEqual(client.get("/api/queries").json(),[])
            analytics=client.get("/api/analytics").json()
            self.assertEqual(analytics["hb"]["n"],0)
            self.assertEqual(analytics["oisem"]["n"],0)
            from app.main import _fetch_export_data, _build_export_sheets
            sheet = _build_export_sheets(_fetch_export_data())
            for name in ("Master Clinical Proforma","Follow-up Visits","Symptom Diary","OISEM-P","Document Index","Data Queries"):
                self.assertEqual(sheet[name],[],name)
            self.assertTrue(any(x["Action"]=="PARTICIPANT_REMOVED" and x["Entity reference"]==p["study_id"] for x in sheet["Audit Trail"]))
            self.assertEqual(client.get("/api/report.pdf").status_code,200)
            self.assertEqual(client.get("/api/report.docx").status_code,200)
            self.assertEqual(client.get("/api/export.xlsx").status_code,200)
            self.assertEqual(client.get("/api/backup.json").json()["participants"][0]["archived"],1)
            # Confirm all linked data are still in storage.
            with connect() as con:
                self.assertEqual(con.execute("SELECT archived FROM participants WHERE id=?",(pid,)).fetchone()["archived"],1)
                self.assertEqual(con.execute("SELECT COUNT(*) n FROM visits WHERE participant_id=?",(pid,)).fetchone()["n"],1)
            # Data entry role may edit active records but cannot remove or restore.
            self.assertEqual(client.post("/api/users",headers=headers,json={"username":"entry","full_name":"Synthetic Entry","role":"Data Entry Researcher","password":"synthetic-password"}).status_code,200)
            with TestClient(app) as entry:
                logged=entry.post("/api/login",json={"username":"entry","password":"synthetic-password"})
                eh={"X-CSRF-Token":logged.json()["csrf"]}
                self.assertEqual(entry.get("/api/participants?archived=true").status_code,403)
                self.assertEqual(entry.post(path+"/restore",headers=eh,json={"reason":"test"}).status_code,403)
            r=client.post(path+"/restore",headers=headers,json={"reason":"Restoration test"})
            self.assertEqual(r.status_code,200,r.text)
            detail=client.get(path).json()
            self.assertEqual(detail["age"],26)
            self.assertEqual(len(detail["visits"]),1)
            self.assertEqual(len(detail["symptoms"]),1)
            self.assertEqual(len(detail["assessments"]),1)
            self.assertEqual(client.get(f"/api/documents/{docid}").status_code,200)
            self.assertEqual(client.get("/api/dashboard").json()["participants"],1)
            self.assertEqual(client.get("/api/analytics").json()["hb"]["n"],1)
            audit=client.get("/api/audit").json()
            self.assertTrue({"PARTICIPANT_UPDATED","PARTICIPANT_REMOVED","PARTICIPANT_RESTORED"} <= {row["action"] for row in audit})
            # Verify withdrawal remains distinct from removal.
            self.assertEqual(client.patch(path,headers=headers,json={"withdrawn":True,"consent_status":"Withdrawn"}).status_code,200)
            self.assertEqual(client.get("/api/participants").json()[0]["withdrawn"],1)
            self.assertEqual(client.patch(path,headers=headers,json={"age":27}).status_code,409)

    def test_migration_of_existing_sqlite_schema(self):
        # Use a separate old-schema database with an existing synthetic row.
        old_path=db.DB_PATH
        try:
            db.DB_PATH=Path(TEMP.name)/"legacy.sqlite3"
            with connect() as con:
                con.executescript(db.SCHEMA.replace("archived INTEGER NOT NULL DEFAULT 0, ",""))
                con.execute("INSERT INTO participants(study_id,age,trimester,created_at,updated_at) VALUES(?,?,?,?,?)",("OLD-001",31,"1st","2026-12-20","2026-12-20"))
            init_db(); init_db()
            with connect() as con:
                row=con.execute("SELECT study_id,archived FROM participants").fetchone()
                self.assertEqual((row["study_id"],row["archived"]),("OLD-001",0))
        finally:
            db.DB_PATH=old_path


if __name__=="__main__":
    unittest.main()
