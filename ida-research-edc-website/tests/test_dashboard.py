"""Exercise ID corrections, data queries and the shared chart calculations on synthetic data."""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.update(DATABASE_URL="", SUPABASE_URL="", SUPABASE_SERVICE_ROLE_KEY="",
                  IDA_EDC_HTTPS_ONLY="0", IDA_EDC_ENCRYPTION_SECRET="synthetic-test-only")
TMP = tempfile.TemporaryDirectory()
os.environ.update(IDA_EDC_DATA_DIR=TMP.name, IDA_EDC_DB=str(Path(TMP.name)/"data.sqlite3"),
                  IDA_EDC_DOCS_DIR=str(Path(TMP.name)/"docs"), IDA_EDC_KEY_FILE=str(Path(TMP.name)/"key"))
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from app import db
from app.main import app


class StudyDashboardTests(unittest.TestCase):
    def setUp(self):
        self.original_path = db.DB_PATH
        db.DB_PATH = Path(TMP.name) / (self._testMethodName+".sqlite3")
        self.client = self.enterContext(TestClient(app))
        r = self.client.post("/api/setup", json={"username":"tester","full_name":"Demo Researcher","password":"demo-records-only"})
        self.client.headers.update({"X-CSRF-Token":r.json()["csrf"]})

    def tearDown(self):
        db.DB_PATH = self.original_path

    def create(self, **data):
        response = self.client.post("/api/participants", json={"age":23, "trimester":"2nd", **data})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_id_correction_and_audit(self):
        p = self.create(study_id="2")
        self.assertEqual(p["study_id"], "IDA-0002")
        path = f"/api/participants/{p['id']}"
        other = self.create()
        self.assertEqual(other["study_id"], "IDA-0003")
        self.assertEqual(self.client.post(path+"/visits",json={"visit_name":"Visit 1","visit_date":"2025-03-01","hb":9}).status_code,200)
        self.assertEqual(self.client.patch(path,json={"study_id":"12"}).status_code,422)
        body = {"expected_updated_at":p["updated_at"], "correction_reason":"Number corrected"}
        for code,status in (("ida-3",409),("0",422),("patient name",422),("51",200),("52",409)):
            r=self.client.patch(path,json={**body,"study_id":code})
            self.assertEqual(r.status_code,status,r.text)
        self.assertEqual(self.client.get("/api/visits").json()[0]["study_id"],"IDA-0051")
        self.assertEqual(self.client.get(path).json()["visits"][0]["hb"],9)
        details = json.loads(self.client.get("/api/audit").json()[0]["details_json"])
        self.assertEqual((details["previous_study_id"],details["new_study_id"]),("IDA-0002","IDA-0051"))
        self.assertEqual(self.client.post(path+"/archive",json={"reason":"Test"}).status_code,200)
        self.assertEqual(self.client.post("/api/participants",json={"age":21,"trimester":"1st","study_id":"51"}).status_code,409)

    def test_demo_reset_preserves_recovery_and_restarts_study_id(self):
        c=self.client
        records=[self.create() for _ in range(6)]
        ids=[p["id"] for p in records]
        path=f"/api/participants/{ids[0]}"
        self.assertEqual(c.post(path+"/visits",json={"visit_name":"Demo","visit_date":"2025-01-01","hb":9}).status_code,200)
        self.assertEqual(c.post(path+"/symptoms",json={"entry_date":"2025-01-01","symptom":"Nausea","severity":2}).status_code,200)
        self.assertEqual(c.post("/api/queries",json={"participant_id":ids[0],"query_text":"Demo query"}).status_code,200)
        body={"participant_ids":ids,"confirmation":"CLEAR DEMO DATA"}
        endpoint="/api/admin/reset-demo"
        self.assertEqual(c.post(endpoint,json=body).status_code,409)
        for pid in ids:
            self.assertEqual(c.post(f"/api/participants/{pid}/archive",json={"reason":"Synthetic data"}).status_code,200)
        self.assertEqual(c.post(endpoint,json={**body,"confirmation":"no"}).status_code,422)
        self.assertEqual(c.post(endpoint,json={**body,"participant_ids":ids[:-1]}).status_code,409)
        self.assertEqual(len(c.get("/api/participants?archived=true").json()),6)
        r=c.post(endpoint,json=body)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json(),{"ok":True,"cleared":6,"next_study_id":"IDA-0001"})
        self.assertEqual(c.get("/api/participants?archived=true").json(),[])
        self.assertEqual(c.get("/api/participants").json(),[])
        self.assertEqual(c.get("/api/queries").json(),[])
        self.assertEqual(c.get("/api/dashboard").json()["visits"],0)
        from app.security import decrypt_bytes
        with db.connect() as con:
            saved=con.execute("SELECT * FROM demo_reset_backups").fetchone()
            snapshot=json.loads(decrypt_bytes(saved["encrypted_snapshot"].encode()))
            self.assertEqual(len(snapshot["participants"]),6)
            self.assertEqual(len(snapshot["visits"]),1)
            self.assertEqual(len(snapshot["symptom_entries"]),1)
            self.assertEqual(len(snapshot["data_queries"]),1)
            self.assertEqual(con.execute("SELECT COUNT(*) n FROM users").fetchone()["n"],1)
            self.assertTrue(con.execute("SELECT id FROM audit_log WHERE action='DEMO_DATA_RESET'").fetchone())
        self.assertEqual(c.get("/api/settings").json()["sample_size_target"],"96")
        new=self.create()
        self.assertEqual(new["study_id"],"IDA-0001")
        self.assertGreater(new["id"],max(ids))
        self.assertEqual(self.create()["study_id"],"IDA-0002")

    def test_checks_and_query_lifecycle(self):
        c=self.client
        for bad in ({"age":17},{"demographics":{"height_cm":-1}},{"obstetric":{"gravida":1,"para":2}},
                    {"clinical":{"baseline_hb":31}},{"clinical":{"consent_date":"2099-04-01"}},
                    {"obstetric":{"abortions":-1}},{"clinical":{"screening_eligibility":"yes"}}):
            self.assertEqual(c.post("/api/participants",json={"age":24,"trimester":"2nd",**bad}).status_code,422)
        self.assertEqual(c.get("/api/participants").json(),[])
        p=self.create(demographics={"weight_kg":60,"height_cm":160,"bmi":38}, consent_status="Obtained")
        path="/api/participants/"+str(p["id"])
        self.assertEqual(len(p["auto_queries"]),2)
        self.assertEqual(c.patch(path,json={"age":27}).json()["auto_queries"],[])
        visit={"visit_name":"Visit","visit_date":"2025-03-02","hb":11}
        for data in ({"hb":-3},{"medication_start_date":"2025-03-04"},{"visit_date":"2099-01-01"}):
            self.assertEqual(c.post(path+"/visits",json={**visit,**data}).status_code,422)
        self.assertEqual(c.get(path).json()["visits"],[])
        self.assertEqual(c.post(path+"/visits",json=visit).json()["auto_queries"],[])
        self.assertEqual(len(c.post(path+"/visits",json=visit).json()["auto_queries"]),1)
        self.assertEqual(c.get("/api/dashboard").json()["open_queries"],3)
        q=c.get("/api/queries").json()[0]
        self.assertEqual(c.patch("/api/queries/"+str(q["id"]),json={"status":"Resolved","response":"Checked"}).status_code,200)
        self.assertEqual(c.get("/api/dashboard").json()["open_queries"],2)

    def test_saved_legacy_fields_remain_private(self):
        p=self.create()
        with db.connect() as con:
            con.execute("UPDATE participants SET demographics_json=?,clinical_json=? WHERE id=?",
                        (json.dumps({"occupation":"private old","education":"private old"}),
                         json.dumps({"annexure_c_drp_checklist":{"crf_ad1":True}}),p["id"]))
        path="/api/participants/"+str(p["id"])
        self.assertNotIn("private old",self.client.get(path).text)
        self.assertEqual(self.client.patch(path,json={"demographics":{"weight_kg":52},"clinical":{"notes":"edited"}}).status_code,200)
        with db.connect() as con:
            row=con.execute("SELECT * FROM participants WHERE id=?", (p["id"],)).fetchone()
            self.assertEqual(json.loads(row["demographics_json"])["education"],"private old")
            self.assertTrue(json.loads(row["clinical_json"])["annexure_c_drp_checklist"]["crf_ad1"])
        csv=self.client.get("/api/export.csv").text.lower()
        for k in ("education","occupation","private old","crf_ad1","non-compliance"):
            self.assertNotIn(k,csv)

    def test_web_and_excel_charts(self):
        c=self.client
        c.put("/api/settings",json={"sample_size_target":"50"})
        eligible={"ida_diagnosed":True,"oral_iron_duration_confirmed":True,"pregnant_receiving_oral_iron":True}
        p=self.create(consent_status="Obtained",screening_status="Eligible",
                      clinical={"screening_eligibility":eligible,"baseline_hb":9.4,"consent_date":"2025-01-01","initiation_date":"2025-01-01"})
        pending=self.create(demographics={"admission_date":"2025-01-01"})
        path="/api/participants/"+str(p["id"])
        for day, name, hb in (("01","Baseline",8.5),("13","Final visit",11),("08","Follow-up",None)):
            self.assertEqual(c.post(path+"/visits",json={"visit_name":name,"visit_date":"2025-01-"+day,"hb":hb}).status_code,200)
        for person,level,day in ((p,3,"01"),(p,1,"02"),(pending,0,"02"),(pending,0,"08")):
            self.assertEqual(c.post(f"/api/participants/{person['id']}/symptoms",json={"entry_date":"2025-01-"+day,"severity":level,"symptom":"Nausea"}).status_code,200)
        self.assertEqual(c.post("/api/assessments/naranjo",json={"participant_id":p["id"],"assessment_date":"2025-01-01","responses":["Unknown"]*10}).status_code,200)
        d=c.get("/api/dashboard").json()
        self.assertEqual((d["target"], d["enrolled"], d["participants"],d["symptom_reports"],d["affected"]),(50,1,2,2,1))
        self.assertEqual([x["count"] for x in d["journey"]],[2,1,1,1,1])
        self.assertEqual([x["mean"] for x in d["hb_trend"]],[9.4,None,11,None])
        self.assertEqual(d["naranjo"][3]["count"],1)
        self.assertEqual([x["pct"] for x in d["heat"][0]["cells"]],[50,0,None,None])
        book=load_workbook(io.BytesIO(c.get("/api/export.xlsx").content))
        self.assertEqual(book.active.title,"Graphs")
        self.assertIn("Master Clinical Proforma",book.sheetnames)
        sheet=book.active
        self.assertEqual(len(sheet._charts),7)
        self.assertEqual(sheet["L49"].value,.5)
        self.assertEqual(sheet["M49"].value,0)
        self.assertEqual(sheet["N49"].value,"—")
        self.assertIn("1 / 50",sheet["A3"].value)
        for chart in sheet._charts:
            series=chart.series[0]
            self.assertIn("Graphs",series.val.numRef.f)
            self.assertIsNotNone(series.val.numRef.numCache)
            self.assertGreater(len(series.cat.strRef.strCache.pt),0)
        self.assertEqual(c.patch(path,json={"withdrawn":True,"consent_status":"Withdrawn"}).status_code,200)
        d=c.get("/api/dashboard").json()
        self.assertEqual((d["enrolled"],d["symptom_reports"],d["visits"],d["assessments"]),(0,0,0,0))
