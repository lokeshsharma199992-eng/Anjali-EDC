from __future__ import annotations
import csv, io, json, os, secrets, time, html, zipfile, re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from fastapi import FastAPI, Request, Response, HTTPException, Depends, UploadFile, File
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from docx import Document
from contextlib import contextmanager
from .quality import check_participant, check_visit, check_date, study_code, visible_fields, preserve_retired
from .insights import load_dashboard, summarize, target_size
from .charts import add_dashboard
from .db import DATABASE_URL, connect, init_db, warm_db, close_db, DatabaseUnavailable, ROOT, INSTANCE
from .security import password_hash, verify_password, token_hash, now_iso, expiry_iso, encrypt_text, decrypt_text, encrypt_bytes, decrypt_bytes
from .storage import ensure_storage_bucket, upload_encrypted_document, download_encrypted_document

APP_TITLE = "IDA Research EDC"
APP_VERSION = "1.3.1"
DOCS_DIR = Path(os.environ.get("IDA_EDC_DOCS_DIR", INSTANCE / "documents")).expanduser()
DOCS_DIR.mkdir(parents=True, exist_ok=True)
ROLES = ["Super Admin", "Principal Investigator", "Research Coordinator", "Data Entry Researcher", "Statistician", "Auditor"]
ROLE_PERMS = {
 "Super Admin": {"read","write","manage_users","manage_settings","archive_participants","export","export_identified","backup","restore","audit"},
 "Principal Investigator": {"read","write","review","archive_participants","export","audit"},
 "Research Coordinator": {"read","write","screen","followup","query"},
 "Data Entry Researcher": {"read","write","screen","followup"},
 "Statistician": {"read_deidentified","analytics","export"},
 "Auditor": {"read","audit"},
}
SYMPTOMS = ["Nausea", "Vomiting", "Constipation", "Diarrhea", "Epigastric pain / heartburn", "Abdominal cramps / stomach pain", "Metallic taste"]
NARANJO = [(1,0),(2,-1),(1,0),(2,-1),(-1,2),(-1,1),(1,0),(1,0),(1,0),(1,0)]
DRP_OPTIONS = {
 "problem": {"P1":"Upper Gastrointestinal", "P2":"Lower Gastrointestinal", "P3":"Systemic/Other"},
 "cause": {"C1":"Drug/Formulation Selection", "C2":"Drug Use Process", "C3":"Information/Patient Related"},
 "intervention": {"I1":"At Prescriber Level", "I2":"At Patient Level (Counseling)", "I3":"At Drug Level"},
 "acceptance": {"A1":"Accepted", "A2":"Partially Accepted", "A3":"Not Accepted"},
 "status": {"S1":"Solved", "S2":"Partially Solved", "S3":"Not Solved", "S4":"Unknown"},
}

app = FastAPI(title=APP_TITLE, version=APP_VERSION, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

class SetupIn(BaseModel): username: str = Field(min_length=3, max_length=40); full_name: str = Field(min_length=2,max_length=100); password: str = Field(min_length=12,max_length=200)
class LoginIn(BaseModel): username: str; password: str
class UserIn(BaseModel): username: str = Field(min_length=3,max_length=40); full_name: str=Field(min_length=2,max_length=100); role: str; password: str=Field(min_length=12,max_length=200)
class UserUpdate(BaseModel): full_name: str|None=None; role: str|None=None; active: bool|None=None; password: str|None=None
class ParticipantIn(BaseModel):
 study_id: str|None=None
 age: int=Field(ge=18); trimester: str; screening_status: str="Pending"; consent_status: str="Pending"
 hospital_code: str=""; demographics: dict[str,Any]=Field(default_factory=dict); obstetric: dict[str,Any]=Field(default_factory=dict); clinical: dict[str,Any]=Field(default_factory=dict)
class VisitIn(BaseModel):
 visit_name: str=Field(min_length=1,max_length=80); visit_date: str; gestational_weeks: float|None=None; weight_kg: float|None=None; height_cm: float|None=None; hb: float|None=None; ferritin: float|None=None; iron_formulation: str=""; elemental_iron_mg: float|None=None; frequency: str=""; medication_start_date: str=""; tibc: float|None=None; concomitant_meds: str=""; notes: str=""
class SymptomIn(BaseModel): entry_date: str; symptom: str; severity: int=Field(ge=0,le=3); onset: str=""; frequency: str=""; duration: str=""; relation_to_dose: str=""; notes: str=""
class OisemIn(BaseModel): assessment_date: str; participant_id: int; responses: list[int]; notes: str=""
class NaranjoIn(BaseModel): assessment_date: str; participant_id: int; responses: list[str]; notes: str=""
class HartwigIn(BaseModel): assessment_date: str; participant_id: int; level: str; notes: str=""
class DrpIn(BaseModel): assessment_date: str; participant_id: int; problem_code: str; cause_code: str; intervention_code: str; acceptance_code: str; status_code: str; notes: str=""
class QueryIn(BaseModel): participant_id: int|None=None; query_text: str=Field(min_length=3,max_length=2000)
class QueryUpdate(BaseModel): status: str; response: str=""
class DemoResetIn(BaseModel):
    participant_ids: list[int] = Field(min_length=1, max_length=10000)
    confirmation: str

class ArchiveIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)

login_attempts: dict[str,list[float]] = {}

def user_from_request(request: Request):
    token = request.cookies.get("ida_session")
    if not token: raise HTTPException(401,"Please log in")
    with connect() as con:
        row = con.execute("SELECT u.id,u.username,u.full_name,u.role,u.active,s.csrf,s.expires_at FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?", (token_hash(token),)).fetchone()
        if not row or not row["active"]: raise HTTPException(401,"Session expired or account disabled")
        if row["expires_at"] < now_iso():
            con.execute("DELETE FROM sessions WHERE token_hash=?",(token_hash(token),)); raise HTTPException(401,"Session expired")
        return dict(row)

def require_user(request: Request): return user_from_request(request)
def require_perm(perm: str):
    def dep(user=Depends(require_user)):
        if perm not in ROLE_PERMS.get(user["role"],set()): raise HTTPException(403,"Your role is not authorized for this action")
        return user
    return dep

def check_csrf(request: Request, user=Depends(require_user)):
    if request.method in ("POST","PUT","PATCH","DELETE"):
        supplied=request.headers.get("X-CSRF-Token","")
        if not supplied or not secrets.compare_digest(supplied,user["csrf"]): raise HTTPException(403,"Invalid security token; refresh and retry")
    return user

def _audit_in_transaction(con, user_id, action, entity, entity_id="", details=None, ip=""):
    con.execute("INSERT INTO audit_log(user_id,action,entity,entity_id,details_json,ip_address,created_at) VALUES(?,?,?,?,?,?,?)",(user_id,action,entity,str(entity_id),json.dumps(details or {},ensure_ascii=False),ip,now_iso()))

def audit(user_id, action, entity, entity_id="", details=None, ip=""):
    with connect() as con:
        _audit_in_transaction(con, user_id, action, entity, entity_id, details, ip)

def ensure_access(user, participant_id, write=False):
    if user["role"]=="Statistician":
        if write: raise HTTPException(403,"Statistician access is read-only")
    with connect() as con:
        row=con.execute("SELECT * FROM participants WHERE id=?",(participant_id,)).fetchone()
    if not row or row["archived"]: raise HTTPException(404,"Participant not found or removed")
    if write and row["withdrawn"]: raise HTTPException(409,"Participant has withdrawn; new study data entry is disabled")
    return dict(row)

def jdump(v): return json.dumps(v,ensure_ascii=False,separators=(",",":"))
def participant_out(row, user):
    p=dict(row); p["demographics"]=json.loads(p.pop("demographics_json") or "{}"); p["obstetric"]=json.loads(p.pop("obstetric_json") or "{}"); p["clinical"]=json.loads(p.pop("clinical_json") or "{}")
    for group in ("demographics","clinical","obstetric"):
        p[group] = visible_fields(p[group])
    if user["role"] in ("Super Admin","Principal Investigator","Research Coordinator"):
        p["hospital_code"]=decrypt_text(p.pop("hospital_code_enc",None))
    else: p.pop("hospital_code_enc",None)
    return p

def validate_date(value):
    check_date(value)


@contextmanager
def participant_transaction():
    """The unique constraint also protects simultaneous requests for the same ID."""
    import sqlite3
    try:
        with connect() as con:
            yield con
    except Exception as exc:
        if ((isinstance(exc, sqlite3.IntegrityError) and "participants.study_id" in str(exc))
                or getattr(exc, "sqlstate", None) == "23505"):
            raise HTTPException(409, "That study ID is already in use. Choose a different number.") from exc
        raise


def raise_queries(con, pid, issues, user):
    messages = []
    for issue in issues:
        text = "[Auto] " + issue
        if con.execute("SELECT id FROM data_queries WHERE participant_id=? AND query_text=? AND status NOT IN ('Resolved','Closed')",
                       (pid, text)).fetchone():
            continue
        ts = now_iso()
        qid = con.execute("INSERT INTO data_queries(participant_id,query_text,created_by,created_at,updated_at) VALUES(?,?,?,?,?)",
                          (pid, text, user["id"], ts, ts)).lastrowid
        _audit_in_transaction(con, user["id"], "AUTO_QUERY_CREATED", "query", qid, {"participant_id": pid})
        messages.append(issue)
    return messages


def get_assessment_rows(con, participant_id=None):
    q="SELECT * FROM assessments"; args=()
    if participant_id is not None: q+=" WHERE participant_id=?"; args=(participant_id,)
    q+=" ORDER BY assessment_date DESC,id DESC"
    return [dict(r) for r in con.execute(q,args).fetchall()]

@app.middleware("http")
async def security_headers(request:Request, call_next):
    response=await call_next(request)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["X-Frame-Options"]="DENY"
    response.headers["Referrer-Policy"]="same-origin"
    response.headers["Permissions-Policy"]="camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"]="no-store"
    elif request.url.path == "/" or request.url.path in ("/static/index.html","/static/app.js","/static/dashboard.js","/static/entry-checks.js","/static/styles.css","/sw.js"):
        response.headers["Cache-Control"]="no-cache, must-revalidate"
    return response

@app.exception_handler(DatabaseUnavailable)
async def database_unavailable(request: Request, exc: DatabaseUnavailable):
    # Do not expose database connection details, and never retry a write automatically.
    return JSONResponse(status_code=503, content={"detail":"Database temporarily unavailable. Please wait a moment and try again. If saving a record, check that it was not already saved before retrying."}, headers={"Cache-Control":"no-store","Retry-After":"5"})

@app.on_event("startup")
def startup():
    warm_db()
    init_db()
    ensure_storage_bucket()

@app.on_event("shutdown")
def shutdown():
    close_db()

@app.get("/sw.js")
def service_worker():
    return FileResponse(ROOT / "static" / "sw.js", media_type="application/javascript", headers={"Service-Worker-Allowed":"/","Cache-Control":"no-cache"})

@app.get("/")
def home(): return FileResponse(ROOT / "static" / "index.html")

@app.get("/api/status")
def status():
    with connect() as con: existing=con.execute("SELECT 1 AS present FROM users LIMIT 1").fetchone()
    return {"setup_required":existing is None,"app":APP_TITLE,"version":APP_VERSION}

@app.post("/api/setup")
def setup(data: SetupIn, request: Request, response: Response):
    with connect() as con:
        if con.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]: raise HTTPException(409,"Initial setup has already been completed")
        username=data.username.strip().lower()
        if not username.replace("_","").replace("-","").isalnum(): raise HTTPException(422,"Username may contain letters, numbers, underscore and hyphen")
        cur=con.execute("INSERT INTO users(username,full_name,role,password_hash,created_at) VALUES(?,?,?,?,?)",(username,data.full_name.strip(),"Super Admin",password_hash(data.password),now_iso()))
        uid=cur.lastrowid
        token=secrets.token_urlsafe(40); csrf=secrets.token_urlsafe(24)
        con.execute("INSERT INTO sessions(token_hash,user_id,csrf,expires_at,created_at) VALUES(?,?,?,?,?)",(token_hash(token),uid,csrf,expiry_iso(),now_iso()))
        con.execute("INSERT OR REPLACE INTO app_settings(key,value,updated_at) VALUES('study_title',?,?)",("A Prospective Observational Study on the Side Effects of Oral Iron Supplementation Among Pregnant Women with Iron Deficiency Anemia",now_iso()))
    response.set_cookie("ida_session",token,httponly=True,samesite="strict",secure=os.environ.get("IDA_EDC_HTTPS_ONLY")=="1",max_age=43200,path="/")
    audit(uid,"INITIAL_ADMIN_CREATED","user",uid,ip=request.client.host if request.client else "")
    return {"ok":True,"csrf":csrf,"user":{"id":uid,"username":username,"full_name":data.full_name,"role":"Super Admin"}}

@app.post("/api/login")
def login(data: LoginIn, request: Request, response: Response):
    ip=request.client.host if request.client else "unknown"; now=time.time(); attempts=[x for x in login_attempts.get(ip,[]) if now-x<600]
    if len(attempts)>=10: raise HTTPException(429,"Too many login attempts. Try again in 10 minutes")
    username=data.username.strip().lower()
    with connect() as con: row=con.execute("SELECT * FROM users WHERE username=?",(username,)).fetchone()
    if not row or not row["active"] or not verify_password(data.password,row["password_hash"]):
        attempts.append(now); login_attempts[ip]=attempts
        audit(row["id"] if row else None,"LOGIN_FAILED","user",row["id"] if row else username,ip=ip)
        raise HTTPException(401,"Incorrect username or password")
    login_attempts[ip]=[]; token=secrets.token_urlsafe(40); csrf=secrets.token_urlsafe(24)
    with connect() as con:
        con.execute("INSERT INTO sessions(token_hash,user_id,csrf,expires_at,created_at) VALUES(?,?,?,?,?)",(token_hash(token),row["id"],csrf,expiry_iso(),now_iso()))
    response.set_cookie("ida_session",token,httponly=True,samesite="strict",secure=os.environ.get("IDA_EDC_HTTPS_ONLY")=="1",max_age=43200,path="/")
    audit(row["id"],"LOGIN","user",row["id"],ip=ip)
    return {"ok":True,"csrf":csrf,"user":{"id":row["id"],"username":row["username"],"full_name":row["full_name"],"role":row["role"]}}

@app.post("/api/logout")
def logout(request: Request, response: Response, user=Depends(check_csrf)):
    token=request.cookies.get("ida_session")
    with connect() as con: con.execute("DELETE FROM sessions WHERE token_hash=?",(token_hash(token),))
    response.delete_cookie("ida_session",path="/"); audit(user["id"],"LOGOUT","user",user["id"])
    return {"ok":True}

@app.get("/api/me")
def me(user=Depends(require_user)):
    return {"user":{"id":user["id"],"username":user["username"],"full_name":user["full_name"],"role":user["role"]},"csrf":user["csrf"],"permissions":sorted(ROLE_PERMS.get(user["role"],set()))}

@app.get("/api/users")
def list_users(user=Depends(require_perm("manage_users"))):
    with connect() as con: rows=con.execute("SELECT id,username,full_name,role,active,created_at FROM users ORDER BY id").fetchall()
    return [dict(r) for r in rows]

@app.post("/api/users")
def create_user(data: UserIn, request: Request, user=Depends(check_csrf)):
    if "manage_users" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Admin permission required")
    if data.role not in ROLES: raise HTTPException(422,"Invalid role")
    username=data.username.strip().lower()
    with connect() as con:
        try:
            cur=con.execute("INSERT INTO users(username,full_name,role,password_hash,created_at) VALUES(?,?,?,?,?)",(username,data.full_name.strip(),data.role,password_hash(data.password),now_iso()))
        except Exception as e: raise HTTPException(409,"Username already exists or is invalid") from e
    audit(user["id"],"USER_CREATED","user",cur.lastrowid,{"username":username,"role":data.role},request.client.host if request.client else "")
    return {"id":cur.lastrowid,"username":username,"role":data.role}

@app.patch("/api/users/{uid}")
def update_user(uid:int,data:UserUpdate,request:Request,user=Depends(check_csrf)):
    if "manage_users" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Admin permission required")
    with connect() as con:
        target = con.execute("SELECT role,active FROM users WHERE id=?",(uid,)).fetchone()
        if not target: raise HTTPException(404,"User not found")
        active_admins = con.execute("SELECT COUNT(*) n FROM users WHERE role='Super Admin' AND active=1").fetchone()["n"]
    if uid==user["id"] and data.role is not None and data.role!="Super Admin":
        raise HTTPException(422,"You cannot remove your own Super Admin role")
    if target["role"]=="Super Admin" and target["active"] and active_admins<=1:
        if data.active is False or (data.role is not None and data.role!="Super Admin"):
            raise HTTPException(422,"At least one active Super Admin account must remain")
    updates=[]; vals=[]
    if data.full_name is not None: updates.append("full_name=?"); vals.append(data.full_name.strip())
    if data.role is not None:
        if data.role not in ROLES: raise HTTPException(422,"Invalid role")
        updates.append("role=?"); vals.append(data.role)
    if data.active is not None:
        if uid==user["id"] and not data.active: raise HTTPException(422,"You cannot deactivate your own account")
        updates.append("active=?"); vals.append(int(data.active))
    if data.password:
        if len(data.password)<12: raise HTTPException(422,"Password must be at least 12 characters")
        updates.append("password_hash=?"); vals.append(password_hash(data.password));
        with connect() as con: con.execute("DELETE FROM sessions WHERE user_id=?",(uid,))
    if not updates: raise HTTPException(422,"No changes provided")
    vals.append(uid)
    with connect() as con:
        if not con.execute("SELECT id FROM users WHERE id=?",(uid,)).fetchone(): raise HTTPException(404,"User not found")
        con.execute("UPDATE users SET "+", ".join(updates)+" WHERE id=?",vals)
    audit(user["id"],"USER_UPDATED","user",uid,data.model_dump(exclude_none=True),request.client.host if request.client else "")
    return {"ok":True}

@app.get("/api/participants")
def list_participants(q:str="", status_filter:str="", archived:bool=False, user=Depends(require_user)):
    if archived and "archive_participants" not in ROLE_PERMS[user["role"]]:
        raise HTTPException(403,"Only the Super Admin or Principal Investigator may view removed participants")
    with connect() as con:
        rows=con.execute("SELECT * FROM participants WHERE archived=? ORDER BY id DESC",(int(archived),)).fetchall()
    result=[]
    for r in rows:
        p=participant_out(r,user)
        if q and q.lower() not in (p["study_id"]+" "+str(p["age"])+" "+p["trimester"]).lower(): continue
        if status_filter and p["screening_status"]!=status_filter: continue
        result.append(p)
    return result

@app.post("/api/participants")
def create_participant(data:ParticipantIn,request:Request,user=Depends(check_csrf)):
    if "write" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Read-only role")
    if data.trimester not in ("1st","2nd","3rd"): raise HTTPException(422,"Trimester must be 1st, 2nd or 3rd")
    if data.screening_status not in ("Pending","Eligible","Not eligible","Screening failure"): raise HTTPException(422,"Invalid screening status")
    if data.consent_status not in ("Pending","Obtained","Refused","Withdrawn"): raise HTTPException(422,"Invalid consent status")
    if data.consent_status == "Withdrawn":
        raise HTTPException(422, "Use Record withdrawal for an existing participant.")
    data.demographics, data.obstetric, data.clinical = map(visible_fields, (data.demographics, data.obstetric, data.clinical))
    issues = check_participant(data.age, data.demographics, data.obstetric, data.clinical, data.consent_status)
    requested = study_code(data.study_id) if data.study_id else None
    if data.screening_status=="Eligible":
        if data.consent_status!="Obtained": raise HTTPException(422,"Eligible participant cannot be enrolled without verified consent")
        checklist=data.clinical.get("screening_eligibility",{})
        required=("ida_diagnosed","oral_iron_duration_confirmed","pregnant_receiving_oral_iron")
        exclusions=("iv_im_iron_or_transfusion","preexisting_gi_disorder","other_anemia_cause","unable_to_complete_questionnaire","refused_consent")
        if any(checklist.get(k) is not True for k in required): raise HTTPException(422,"Eligibility checklist incomplete: confirm IDA diagnosis, oral iron duration and pregnancy/oral iron status")
        if any(checklist.get(k) is True for k in exclusions): raise HTTPException(422,"Participant has a protocol exclusion criterion; cannot mark Eligible")
    ts=now_iso(); hospital=encrypt_text(data.hospital_code.strip())
    with participant_transaction() as con:
        if DATABASE_URL:
            con.execute("LOCK TABLE participants IN SHARE ROW EXCLUSIVE MODE")
        else:
            con.execute("BEGIN IMMEDIATE")
        cur=con.execute("INSERT INTO participants(study_id,age,trimester,screening_status,consent_status,hospital_code_enc,demographics_json,obstetric_json,clinical_json,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (requested or "NEW-"+secrets.token_hex(12),data.age,data.trimester,data.screening_status,data.consent_status,hospital,jdump(data.demographics),jdump(data.obstetric),jdump(data.clinical),user["id"],ts,ts))
        pid = cur.lastrowid
        sid = requested
        if not sid:
            # The visible study sequence is independent of the immutable database ID.
            # All existing (including archived) study numbers still reserve their codes.
            existing = [r["study_id"] for r in con.execute("SELECT study_id FROM participants").fetchall()]
            numbers = [int(code[4:]) for code in existing if re.fullmatch(r"IDA-[0-9]{1,8}", code)]
            number = max(numbers, default=0) + 1
            if number > 99999999:
                raise HTTPException(409, "No automatic study number remains. Contact the administrator.")
            sid = f"IDA-{number:04d}"
            con.execute("UPDATE participants SET study_id=? WHERE id=?", (sid, pid))
        row=con.execute("SELECT * FROM participants WHERE id=?",(pid,)).fetchone()
        _audit_in_transaction(con,user["id"],"PARTICIPANT_CREATED","participant",pid,{"study_id":sid,"screening_status":data.screening_status,"consent_status":data.consent_status},request.client.host if request.client else "")
        raised = raise_queries(con, pid, issues, user)
    return {**participant_out(row,user), "auto_queries": raised}

@app.get("/api/participants/{pid}")
def get_participant(pid:int,user=Depends(require_user)):
    row=ensure_access(user,pid)
    p=participant_out(row,user)
    with connect() as con:
        p["visits"]=[dict(x) for x in con.execute("SELECT * FROM visits WHERE participant_id=? ORDER BY visit_date DESC,id DESC",(pid,)).fetchall()]
        p["symptoms"]=[dict(x) for x in con.execute("SELECT * FROM symptom_entries WHERE participant_id=? ORDER BY entry_date DESC,id DESC",(pid,)).fetchall()]
        p["assessments"]=get_assessment_rows(con,pid)
        p["drps"]=[dict(x) for x in con.execute("SELECT * FROM drps WHERE participant_id=? AND problem_code!='P4' ORDER BY assessment_date DESC,id DESC",(pid,)).fetchall()]
    return p

@app.patch("/api/participants/{pid}")
def update_participant(pid:int,data:dict,request:Request,user=Depends(check_csrf)):
    if "write" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Read-only role")
    expected_updated_at=data.pop("expected_updated_at",None)
    correction_reason=data.pop("correction_reason","")
    if not isinstance(correction_reason,str) or len(correction_reason)>500: raise HTTPException(422,"Invalid correction reason")
    allowed={"study_id","age","trimester","screening_status","consent_status","demographics","obstetric","clinical","hospital_code","withdrawn"}
    if set(data)-allowed: raise HTTPException(422,"Unknown participant fields")
    current=ensure_access(user,pid,True); updates=[]; vals=[]
    if expected_updated_at is not None and not correction_reason.strip(): raise HTTPException(422,"A correction reason is required")
    if expected_updated_at is not None and expected_updated_at!=current["updated_at"]:
        raise HTTPException(409,"This participant changed since you opened the form. Reopen and try again.")
    for key in ("demographics","obstetric","clinical"):
        if key in data and not isinstance(data[key],dict): raise HTTPException(422,f"{key} must be an object")
    if "hospital_code" in data and user["role"] not in ("Super Admin","Principal Investigator","Research Coordinator"):
        raise HTTPException(403,"Hospital code access is restricted")
    audit_details = {"reason": correction_reason.strip()}
    if "study_id" in data:
        data["study_id"] = study_code(data["study_id"])
        if data["study_id"] != current["study_id"]:
            if expected_updated_at is None or not correction_reason.strip():
                raise HTTPException(422, "Reopen the record and give a reason for changing its study ID.")
            audit_details.update(previous_study_id=current["study_id"], new_study_id=data["study_id"])
    groups = {}
    for key in ("demographics", "obstetric", "clinical"):
        old = json.loads(current[key + "_json"] or "{}")
        if key in data:
            data[key] = preserve_retired(data[key], old)
        groups[key] = data.get(key, old)
    proposed_screen=data.get("screening_status",current["screening_status"])
    proposed_consent=data.get("consent_status",current["consent_status"])
    if proposed_screen not in ("Pending","Eligible","Not eligible","Screening failure"):
        raise HTTPException(422,"Invalid screening status")
    if proposed_consent not in ("Pending","Obtained","Refused","Withdrawn"):
        raise HTTPException(422,"Invalid consent status")
    if "withdrawn" in data and type(data["withdrawn"]) is not bool:
        raise HTTPException(422, "Invalid withdrawal flag")
    if proposed_consent=="Withdrawn" and not data.get("withdrawn"):
        raise HTTPException(422, "Use Record withdrawal on the participant overview to confirm withdrawal.")
    issues = []
    if not data.get("withdrawn") or set(data) - {"withdrawn", "consent_status"}:
        issues = check_participant(data.get("age", current["age"]), groups["demographics"], groups["obstetric"], groups["clinical"], proposed_consent)
    if proposed_screen=="Eligible" and not bool(data.get("withdrawn", current["withdrawn"])):
        if proposed_consent!="Obtained": raise HTTPException(422,"Eligible participant cannot be enrolled without verified consent")
        clinical=data.get("clinical",json.loads(current["clinical_json"] or "{}"))
        checklist=clinical.get("screening_eligibility",{})
        required=("ida_diagnosed","oral_iron_duration_confirmed","pregnant_receiving_oral_iron")
        exclusions=("iv_im_iron_or_transfusion","preexisting_gi_disorder","other_anemia_cause","unable_to_complete_questionnaire","refused_consent")
        if any(checklist.get(k) is not True for k in required) or any(checklist.get(k) is True for k in exclusions): raise HTTPException(422,"Eligibility checklist is not satisfied")
    for key,val in data.items():
        if key=="study_id":
            updates.append("study_id=?"); vals.append(val)
        elif key=="age":
            if not isinstance(val,int) or val<18: raise HTTPException(422,"Age must be 18 years or above")
            updates.append("age=?"); vals.append(val)
        elif key=="trimester":
            if val not in ("1st","2nd","3rd"): raise HTTPException(422,"Invalid trimester")
            updates.append("trimester=?"); vals.append(val)
        elif key=="screening_status": updates.append("screening_status=?"); vals.append(val)
        elif key=="consent_status": updates.append("consent_status=?"); vals.append(val)
        elif key in ("demographics","obstetric","clinical"): updates.append(key+"_json=?"); vals.append(jdump(val))
        elif key=="hospital_code": updates.append("hospital_code_enc=?"); vals.append(encrypt_text(str(val)))
        elif key=="withdrawn": updates.append("withdrawn=?"); vals.append(int(bool(val)))
    if "write" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Read-only role")
    if not updates: raise HTTPException(422,"No updates provided")
    updates.append("updated_at=?"); vals.extend([datetime.now(timezone.utc).isoformat(timespec="microseconds"),pid,current["updated_at"]])
    with participant_transaction() as con:
        result=con.execute("UPDATE participants SET "+", ".join(updates)+" WHERE id=? AND archived=0 AND withdrawn=0 AND updated_at=?",vals)
        if result.rowcount!=1: raise HTTPException(409,"Participant changed or was removed. Reopen and try again.")
        _audit_in_transaction(con,user["id"],"PARTICIPANT_UPDATED","participant",pid,{"changed_fields":list(data.keys()), **audit_details},request.client.host if request.client else "")
        raised = raise_queries(con, pid, issues, user)
    return {"ok":True, "study_id":data.get("study_id", current["study_id"]), "auto_queries":raised}

def _set_archived(pid:int, data:ArchiveIn, archived:bool, request:Request, user):
    if "archive_participants" not in ROLE_PERMS[user["role"]]:
        raise HTTPException(403,"Only the Super Admin or Principal Investigator may remove or restore participants")
    reason=data.reason.strip()
    if not reason: raise HTTPException(422,"A reason is required")
    with connect() as con:
        row=con.execute("SELECT id,study_id,archived FROM participants WHERE id=?",(pid,)).fetchone()
        if not row: raise HTTPException(404,"Participant not found")
        if bool(row["archived"])==archived: raise HTTPException(409,"Participant is already in this state")
        result=con.execute("UPDATE participants SET archived=?,updated_at=? WHERE id=? AND archived=?",(int(archived),datetime.now(timezone.utc).isoformat(timespec="microseconds"),pid,int(not archived)))
        if result.rowcount!=1: raise HTTPException(409,"Participant changed. Refresh and retry.")
        _audit_in_transaction(con,user["id"],"PARTICIPANT_REMOVED" if archived else "PARTICIPANT_RESTORED","participant",pid,{"study_id":row["study_id"],"reason":reason},request.client.host if request.client else "")
    return {"ok":True,"archived":archived}

@app.post("/api/participants/{pid}/archive")
def archive_participant(pid:int,data:ArchiveIn,request:Request,user=Depends(check_csrf)):
    return _set_archived(pid,data,True,request,user)

@app.post("/api/participants/{pid}/restore")
def restore_participant(pid:int,data:ArchiveIn,request:Request,user=Depends(check_csrf)):
    return _set_archived(pid,data,False,request,user)

@app.post("/api/admin/reset-demo")
def reset_demo(data:DemoResetIn, request:Request, user=Depends(check_csrf)):
    """Empty an archived, pre-enrollment demo cohort, preserving encrypted recovery data."""
    if user["role"] != "Super Admin":
        raise HTTPException(403, "Only a Super Admin can clear archived demo data")
    if data.confirmation != "CLEAR DEMO DATA":
        raise HTTPException(422, "Type CLEAR DEMO DATA to confirm")
    linked = ("visits", "symptom_entries", "assessments", "drps", "participant_documents", "data_queries")
    reset_id = secrets.token_hex(16)
    with connect() as con:
        if DATABASE_URL:
            con.execute("LOCK TABLE participants, visits, symptom_entries, assessments, drps, participant_documents, data_queries IN SHARE ROW EXCLUSIVE MODE")
        else:
            con.execute("BEGIN IMMEDIATE")
        participants = [dict(r) for r in con.execute("SELECT * FROM participants ORDER BY id").fetchall()]
        if any(not p["archived"] for p in participants):
            raise HTTPException(409, "Active participants exist. No records were cleared.")
        if sorted(set(data.participant_ids)) != [p["id"] for p in participants]:
            raise HTTPException(409, "The archived cohort changed. Refresh and review the records before clearing.")
        snapshot = {"participants": participants}
        for table in linked:
            snapshot[table] = [dict(r) for r in con.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()]
        # Documents are already encrypted in private storage. Keep their objects and
        # preserve their identifying metadata inside the encrypted recovery copy.
        payload = jdump(snapshot).encode("utf-8")
        encrypted = encrypt_bytes(payload)
        con.execute("INSERT INTO demo_reset_backups(reset_id,created_at,created_by,participant_count,encrypted_snapshot) VALUES(?,?,?,?,?)",
                    (reset_id, now_iso(), user["id"], len(participants), encrypted.decode("ascii")))
        saved = con.execute("SELECT encrypted_snapshot FROM demo_reset_backups WHERE reset_id=?", (reset_id,)).fetchone()
        if not saved or decrypt_bytes(saved["encrypted_snapshot"].encode("ascii")) != payload:
            raise HTTPException(500, "Recovery copy could not be verified. No records were cleared.")
        for table in linked:
            con.execute(f"DELETE FROM {table}")
        con.execute("DELETE FROM participants")
        # Keep original audit history and never reset internal row IDs.
        _audit_in_transaction(con, user["id"], "DEMO_DATA_RESET", "study", reset_id,
                              {"participant_count":len(participants), "next_study_id":"IDA-0001", "encrypted_recovery_copy":True},
                              request.client.host if request.client else "")
    return {"ok":True, "cleared":len(participants), "next_study_id":"IDA-0001"}


@app.get("/api/admin/reset-demo/{reset_id}/backup")
def download_demo_backup(reset_id:str, user=Depends(require_perm("backup"))):
    """Super Admin only. Recovery payload remains encrypted in transit and at rest."""
    if user["role"] != "Super Admin":
        raise HTTPException(403, "Only a Super Admin can access the recovery copy")
    with connect() as con:
        row = con.execute("SELECT encrypted_snapshot FROM demo_reset_backups WHERE reset_id=?", (reset_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Recovery copy not found")
    audit(user["id"], "DEMO_BACKUP_EXPORTED", "study", reset_id)
    return Response(row["encrypted_snapshot"].encode("ascii"), media_type="application/octet-stream",
                    headers={"Content-Disposition":"attachment; filename=ida-demo-recovery.fernet","Cache-Control":"no-store"})


@app.get("/api/visits")
def list_visits(user=Depends(require_user)):
    with connect() as con:
        rows=con.execute("SELECT v.*,p.study_id FROM visits v JOIN participants p ON p.id=v.participant_id WHERE p.archived=0 AND p.withdrawn=0 ORDER BY v.visit_date DESC,v.id DESC").fetchall()
    return [dict(r) for r in rows]

@app.post("/api/participants/{pid}/visits")
def add_visit(pid:int,data:VisitIn,request:Request,user=Depends(check_csrf)):
    if "write" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Read-only role")
    ensure_access(user,pid,True); check_visit(data)
    with connect() as con:
        duplicate = con.execute("SELECT id FROM visits WHERE participant_id=? AND visit_date=? AND LOWER(visit_name)=LOWER(?)",
                                (pid,data.visit_date,data.visit_name.strip())).fetchone()
        cur=con.execute("INSERT INTO visits(participant_id,visit_name,visit_date,gestational_weeks,weight_kg,height_cm,hb,ferritin,iron_formulation,elemental_iron_mg,frequency,medication_start_date,tibc,concomitant_meds,notes,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(pid,data.visit_name,data.visit_date,data.gestational_weeks,data.weight_kg,data.height_cm,data.hb,data.ferritin,data.iron_formulation,data.elemental_iron_mg,data.frequency,data.medication_start_date,data.tibc,data.concomitant_meds,data.notes,user["id"],now_iso()))
        _audit_in_transaction(con,user["id"],"VISIT_CREATED","visit",cur.lastrowid,{"participant_id":pid},request.client.host if request.client else "")
        issues = [f"Possible duplicate visit entry on {data.visit_date}. Check records #{duplicate['id']} and #{cur.lastrowid}."] if duplicate else []
        raised = raise_queries(con, pid, issues, user)
    return {"id":cur.lastrowid,"ok":True,"auto_queries":raised}


@app.post("/api/participants/{pid}/symptoms")
def add_symptom(pid:int,data:SymptomIn,request:Request,user=Depends(check_csrf)):
    if "write" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Read-only role")
    ensure_access(user,pid,True); validate_date(data.entry_date)
    if data.symptom not in SYMPTOMS: raise HTTPException(422,"Unknown protocol symptom")
    with connect() as con:
        duplicate = con.execute("SELECT id FROM symptom_entries WHERE participant_id=? AND entry_date=? AND LOWER(symptom)=LOWER(?)",
                                (pid,data.entry_date,data.symptom.strip())).fetchone()
        cur=con.execute("INSERT INTO symptom_entries(participant_id,entry_date,symptom,severity,onset,frequency,duration,relation_to_dose,notes,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(pid,data.entry_date,data.symptom,data.severity,data.onset,data.frequency,data.duration,data.relation_to_dose,data.notes,user["id"],now_iso()))
        _audit_in_transaction(con,user["id"],"SYMPTOM_CREATED","symptom",cur.lastrowid,{"participant_id":pid,"symptom":data.symptom},request.client.host if request.client else "")
        issues = [f"Possible duplicate symptom entry on {data.entry_date}. Check records #{duplicate['id']} and #{cur.lastrowid}."] if duplicate else []
        raised = raise_queries(con, pid, issues, user)
    return {"id":cur.lastrowid,"ok":True,"auto_queries":raised}


@app.post("/api/assessments/oisem")
def save_oisem(data:OisemIn,request:Request,user=Depends(check_csrf)):
    if "write" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Read-only role")
    ensure_access(user,data.participant_id,True); validate_date(data.assessment_date)
    if len(data.responses)!=7 or any(not isinstance(x,int) or x<0 or x>3 for x in data.responses): raise HTTPException(422,"OISEM-P requires seven item scores, each 0–3")
    total=sum(data.responses)
    with connect() as con: cur=con.execute("INSERT INTO assessments(participant_id,assessment_type,assessment_date,responses_json,total_score,category,notes,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)",(data.participant_id,"OISEM-P",data.assessment_date,jdump(dict(zip(SYMPTOMS,data.responses))),total,None,data.notes,user["id"],now_iso()))
    audit(user["id"],"ASSESSMENT_CREATED","assessment",cur.lastrowid,{"type":"OISEM-P","total":total},request.client.host if request.client else "")
    return {"id":cur.lastrowid,"total_score":total,"maximum":21,"category":None,"ok":True}

@app.post("/api/assessments/naranjo")
def save_naranjo(data:NaranjoIn,request:Request,user=Depends(check_csrf)):
    if "write" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Read-only role")
    ensure_access(user,data.participant_id,True); validate_date(data.assessment_date)
    if len(data.responses)!=10 or any(x not in ("Yes","No","Unknown","Do Not Know / Inconclusive") for x in data.responses): raise HTTPException(422,"Naranjo requires ten Yes/No/Do Not Know responses")
    score=sum(NARANJO[i][0] if ans=="Yes" else NARANJO[i][1] if ans=="No" else 0 for i,ans in enumerate(data.responses))
    category="Definite" if score>=9 else "Probable" if score>=5 else "Possible" if score>=1 else "Doubtful"
    with connect() as con: cur=con.execute("INSERT INTO assessments(participant_id,assessment_type,assessment_date,responses_json,total_score,category,notes,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)",(data.participant_id,"Naranjo",data.assessment_date,jdump(data.responses),score,category,data.notes,user["id"],now_iso()))
    audit(user["id"],"ASSESSMENT_CREATED","assessment",cur.lastrowid,{"type":"Naranjo","score":score,"category":category},request.client.host if request.client else "")
    return {"id":cur.lastrowid,"total_score":score,"category":category,"ok":True}

@app.post("/api/assessments/hartwig")
def save_hartwig(data:HartwigIn,request:Request,user=Depends(check_csrf)):
    if "write" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Read-only role")
    ensure_access(user,data.participant_id,True); validate_date(data.assessment_date)
    levels={"1":"Mild","2":"Mild","3":"Moderate","4a":"Moderate","4b":"Moderate","5":"Severe","6":"Severe","7":"Severe"}
    if data.level not in levels: raise HTTPException(422,"Invalid Hartwig level")
    with connect() as con: cur=con.execute("INSERT INTO assessments(participant_id,assessment_type,assessment_date,responses_json,total_score,category,notes,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)",(data.participant_id,"Hartwig & Siegel",data.assessment_date,jdump({"level":data.level}),None,levels[data.level],data.notes,user["id"],now_iso()))
    audit(user["id"],"ASSESSMENT_CREATED","assessment",cur.lastrowid,{"type":"Hartwig & Siegel","level":data.level,"category":levels[data.level]},request.client.host if request.client else "")
    return {"id":cur.lastrowid,"category":levels[data.level],"ok":True}

@app.post("/api/drps")
def save_drp(data:DrpIn,request:Request,user=Depends(check_csrf)):
    if "write" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Read-only role")
    ensure_access(user,data.participant_id,True); validate_date(data.assessment_date)
    for key, val in [("problem",data.problem_code),("cause",data.cause_code),("intervention",data.intervention_code),("acceptance",data.acceptance_code),("status",data.status_code)]:
        if val not in DRP_OPTIONS[key]: raise HTTPException(422,"Invalid DRP code: "+val)
    with connect() as con: cur=con.execute("INSERT INTO drps(participant_id,assessment_date,problem_code,cause_code,intervention_code,acceptance_code,status_code,notes,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",(data.participant_id,data.assessment_date,data.problem_code,data.cause_code,data.intervention_code,data.acceptance_code,data.status_code,data.notes,user["id"],now_iso()))
    audit(user["id"],"DRP_CREATED","drp",cur.lastrowid,{"participant_id":data.participant_id},request.client.host if request.client else "")
    return {"id":cur.lastrowid,"ok":True}

@app.get("/api/dashboard")
def dashboard(user=Depends(require_user)):
    with connect() as con:
        return summarize(load_dashboard(con), target_size(con), SYMPTOMS, DRP_OPTIONS["problem"])

@app.get("/api/analytics")
def analytics(user=Depends(require_user)):
    with connect() as con:
        count=con.execute("SELECT COUNT(*) n FROM participants WHERE archived=0 AND withdrawn=0 AND consent_status!='Withdrawn'").fetchone()["n"]
        symptom=con.execute("SELECT symptom,COUNT(*) n,AVG(severity) avg_severity FROM symptom_entries WHERE participant_id IN (SELECT id FROM participants WHERE archived=0 AND withdrawn=0 AND consent_status!='Withdrawn') AND severity>0 GROUP BY symptom").fetchall()
        assessments=con.execute("SELECT assessment_type,category,COUNT(*) n FROM assessments WHERE participant_id IN (SELECT id FROM participants WHERE archived=0 AND withdrawn=0 AND consent_status!='Withdrawn') GROUP BY assessment_type,category ORDER BY assessment_type,category").fetchall()
        trimester=con.execute("SELECT trimester,COUNT(*) n FROM participants WHERE archived=0 AND withdrawn=0 AND consent_status!='Withdrawn' GROUP BY trimester").fetchall()
        hbs=[r["hb"] for r in con.execute("SELECT hb FROM visits WHERE participant_id IN (SELECT id FROM participants WHERE archived=0 AND withdrawn=0 AND consent_status!='Withdrawn') AND hb IS NOT NULL").fetchall()]
        oisem=[r["total_score"] for r in con.execute("SELECT total_score FROM assessments WHERE participant_id IN (SELECT id FROM participants WHERE archived=0 AND withdrawn=0 AND consent_status!='Withdrawn') AND assessment_type='OISEM-P'").fetchall()]
    def stats(vals):
        vals=sorted(float(x) for x in vals if x is not None)
        if not vals:return {"n":0,"mean":None,"median":None,"min":None,"max":None}
        n=len(vals); med=vals[n//2] if n%2 else (vals[n//2-1]+vals[n//2])/2
        return {"n":n,"mean":round(sum(vals)/n,2),"median":round(med,2),"min":min(vals),"max":max(vals)}
    return {"n":count,"symptoms":[dict(x) for x in symptom],"assessments":[dict(x) for x in assessments],"trimester":[dict(x) for x in trimester],"hb":stats(hbs),"oisem":stats(oisem),"note":"Descriptive summaries only. Inferential testing requires a validated analysis plan and assumptions checks."}

@app.get("/api/queries")
def queries(user=Depends(require_user)):
    with connect() as con: rows=con.execute("SELECT q.*,p.study_id,u.full_name assigned_name FROM data_queries q LEFT JOIN participants p ON p.id=q.participant_id LEFT JOIN users u ON u.id=q.assigned_to WHERE q.participant_id IS NULL OR p.archived=0 ORDER BY q.id DESC").fetchall()
    return [dict(r) for r in rows]
@app.post("/api/queries")
def create_query(data:QueryIn,request:Request,user=Depends(check_csrf)):
    if "query" not in ROLE_PERMS[user["role"]] and user["role"] not in ("Super Admin","Principal Investigator"): raise HTTPException(403,"Query permission required")
    if data.participant_id: ensure_access(user,data.participant_id)
    ts=now_iso()
    with connect() as con: cur=con.execute("INSERT INTO data_queries(participant_id,query_text,created_by,created_at,updated_at) VALUES(?,?,?,?,?)",(data.participant_id,data.query_text,user["id"],ts,ts))
    audit(user["id"],"QUERY_CREATED","query",cur.lastrowid)
    return {"id":cur.lastrowid,"ok":True}
@app.patch("/api/queries/{qid}")
def update_query(qid:int,data:QueryUpdate,request:Request,user=Depends(check_csrf)):
    if user["role"] not in ("Super Admin","Principal Investigator","Research Coordinator"): raise HTTPException(403,"Not authorized")
    if data.status not in ("Open","Assigned","Answered","Resolved","Closed"): raise HTTPException(422,"Invalid query status")
    with connect() as con:
        if not con.execute("SELECT q.id FROM data_queries q LEFT JOIN participants p ON p.id=q.participant_id WHERE q.id=? AND (q.participant_id IS NULL OR p.archived=0)",(qid,)).fetchone(): raise HTTPException(404,"Query not found")
        con.execute("UPDATE data_queries SET status=?,response=?,updated_at=? WHERE id=?",(data.status,data.response,now_iso(),qid))
    audit(user["id"],"QUERY_UPDATED","query",qid,{"status":data.status})
    return {"ok":True}

@app.get("/api/audit")
def audit_list(limit:int=100,user=Depends(require_perm("audit"))):
    limit=max(1,min(limit,500))
    with connect() as con: rows=con.execute("SELECT a.*,u.username,u.full_name FROM audit_log a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT ?",(limit,)).fetchall()
    return [dict(r) for r in rows]

# ---- Research-ready, de-identified export engine ---------------------------------
DEID_BLOCKED_KEYS = {
    "name", "fullname", "patientname", "firstname", "lastname", "phone", "mobile",
    "contactnumber", "email", "address", "streetaddress", "hospitalcode", "hospitalid",
    "mrn", "medicalrecordnumber", "patientidentifier", "patientnumber", "patientno",
    "hospitalnumber", "registrationnumber", "uhid", "uniquehealthid", "aadhaar", "aadhar", "pan",
    "passport", "dob", "dateofbirth", "birthdate", "patientphone", "patientemail",
}
ANNEXURE_C_LABELS = {
    "crf_p1": "P1 - Upper GI", "crf_p2": "P2 - Lower GI", "crf_p3": "P3 - Systemic / Other",
    "crf_ds1": "Inappropriate drug choice / formulation", "crf_ds2": "Ineffective iron preparation",
    "crf_ds3": "Untreated indication / unnecessary drug therapy", "crf_dose1": "Subtherapeutic dose",
    "crf_dose2": "Supratherapeutic / excessive dose", "crf_dose3": "Inappropriate dosing frequency / interval",
    "crf_ad3": "Treatment duration too short or extended", "crf_ot1": "Drug-drug or drug-food interaction",
    "crf_ot2": "Lack of awareness / anxiety regarding harmless side effects",
}
SCREENING_LABELS = {
    "ida_diagnosed": "IDA diagnosis confirmed", "oral_iron_duration_confirmed": "Minimum oral iron duration confirmed",
    "pregnant_receiving_oral_iron": "Pregnant and receiving oral iron", "iv_im_iron_or_transfusion": "IV/IM iron or transfusion",
    "preexisting_gi_disorder": "Pre-existing GI disorder", "other_anemia_cause": "Other anemia cause",
    "unable_to_complete_questionnaire": "Unable to complete questionnaire", "refused_consent": "Refused consent",
}
OISEM_LABELS = SYMPTOMS
NARANJO_QUESTIONS = [
    "Previous conclusive reports on this reaction?", "Event appeared after suspected drug was administered?",
    "Reaction improved after discontinuation or antagonist?", "Reaction reappeared on re-administration?",
    "Alternative causes present?", "Reaction reappeared with placebo?", "Drug detected at toxic concentration?",
    "Reaction changed with dose increase/decrease?", "Similar reaction on previous exposure?",
    "Event confirmed by objective evidence?",
]
HARTWIG_DESCRIPTIONS = {
    "1": "Side effect without change in oral iron therapy", "2": "Therapy withheld/discontinued/changed without additional treatment",
    "3": "Additional treatment without prolonged hospital stay", "4a": "Treatment required and stay increased by at least one day",
    "4b": "Side effect responsible for hospital admission", "5": "Intensive medical care",
    "6": "Permanent harm", "7": "Contributed directly or indirectly to death",
}

def _key_norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())

def _is_deid_blocked(key: str) -> bool:
    k = _key_norm(key)
    return k in DEID_BLOCKED_KEYS or k.endswith("phone") or k.endswith("email") or k.endswith("address")

def _flat_dict(data: Any, prefix: str = "", blocked=DEID_BLOCKED_KEYS) -> dict[str, Any]:
    """Flatten nested form JSON to spreadsheet-safe columns; omit direct identifiers."""
    out: dict[str, Any] = {}
    if not isinstance(data, dict):
        return out
    for key, value in data.items():
        key_s = str(key)
        if _is_deid_blocked(key_s):
            continue
        col = f"{prefix}{key_s}" if prefix else key_s
        if isinstance(value, dict):
            out.update(_flat_dict(value, col + "_"))
        elif isinstance(value, list):
            # Preserve structured repeated values as numbered columns, never as JSON blobs.
            for i, item in enumerate(value, 1):
                if isinstance(item, dict): out.update(_flat_dict(item, f"{col}_{i}_"))
                elif isinstance(item, (str, int, float, bool)) or item is None: out[f"{col}_{i}"] = item
        elif isinstance(value, (str, int, float, bool)) or value is None:
            out[col] = value
    return out

def _json_obj(value: Any) -> dict[str, Any]:
    if isinstance(value, dict): return value
    try:
        parsed = json.loads(value or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}

def _clean_export_value(value: Any) -> Any:
    if value is None: return None
    if isinstance(value, bool): return "Yes" if value else "No"
    return value

def _participant_field_label(group_name: str, flat_key: str) -> str:
    key = flat_key
    maps = {
        "Demographics": {"admission_date":"Date of admission", "weight_kg":"Weight (kg)", "height_cm":"Height (cm)", "bmi":"BMI (kg/m²)"},
        "Obstetric": {"gravida":"Gravida", "para":"Para", "abortions":"Abortions", "gestational_weeks":"Gestational age (weeks)"},
        "Clinical": {
            "consent_type":"Consent type", "consent_date":"Consent date", "consent_version":"Consent form version",
            "baseline_hb":"Baseline hemoglobin (g/dL)", "baseline_ferritin":"Baseline serum ferritin", "baseline_tibc":"Baseline TIBC",
            "oral_iron":"Oral iron prescribed / formulation", "dose_frequency":"Dose & frequency (as entered)",
            "initiation_date":"Date of initiation", "concomitant_medications":"Concomitant medications",
            "medical_history":"Medical history", "notes":"Research notes",
        },
    }
    if group_name == "Clinical" and key.startswith("screening_eligibility_"):
        return "Screening eligibility / " + SCREENING_LABELS.get(key[len("screening_eligibility_"):], key[len("screening_eligibility_"):].replace("_"," ").title())
    if group_name == "Clinical" and key.startswith("annexure_c_drp_checklist_"):
        code = key[len("annexure_c_drp_checklist_"):]
        return "Annexure C DRP / " + ANNEXURE_C_LABELS.get(code, code.replace("_"," ").title())
    if key in maps.get(group_name, {}): return maps[group_name][key]
    return key.replace("_", " ").strip().capitalize()

def _deid_participant_base(p: dict[str, Any]) -> dict[str, Any]:
    demo = _json_obj(p.get("demographics_json"))
    obst = _json_obj(p.get("obstetric_json"))
    clin = _json_obj(p.get("clinical_json"))
    base = {
        "Study ID": p.get("study_id"), "Age (years)": p.get("age"), "Trimester": p.get("trimester"),
        "Screening status": p.get("screening_status"), "Consent status": p.get("consent_status"),
        "Withdrawal status": "Withdrawn" if p.get("withdrawn") else "Active / not withdrawn",
        "Participant created at": p.get("created_at"), "Last updated at": p.get("updated_at"),
    }
    for group_name, obj in (("Demographics", demo), ("Obstetric", obst), ("Clinical", clin)):
        for key, value in _flat_dict(visible_fields(obj)).items():
            col = f"{group_name} / {_participant_field_label(group_name, key)}"
            base[col] = _clean_export_value(value)
    return base

def _fetch_export_data():
    with connect() as con:
        participants = [dict(r) for r in con.execute("SELECT * FROM participants WHERE archived=0 ORDER BY id").fetchall()]
        visits = [dict(r) for r in con.execute("SELECT v.*,p.study_id FROM visits v JOIN participants p ON p.id=v.participant_id WHERE p.archived=0 ORDER BY p.id,v.visit_date,v.id").fetchall()]
        symptoms = [dict(r) for r in con.execute("SELECT s.*,p.study_id FROM symptom_entries s JOIN participants p ON p.id=s.participant_id WHERE p.archived=0 ORDER BY p.id,s.entry_date,s.id").fetchall()]
        assessments = [dict(r) for r in con.execute("SELECT a.*,p.study_id FROM assessments a JOIN participants p ON p.id=a.participant_id WHERE p.archived=0 ORDER BY p.id,a.assessment_date,a.id").fetchall()]
        drps = [dict(r) for r in con.execute("SELECT d.*,p.study_id FROM drps d JOIN participants p ON p.id=d.participant_id WHERE p.archived=0 ORDER BY p.id,d.assessment_date,d.id").fetchall()]
        queries = [dict(r) for r in con.execute("SELECT q.*,p.study_id,u.username AS created_by_username,au.username AS assigned_to_username FROM data_queries q LEFT JOIN participants p ON p.id=q.participant_id LEFT JOIN users u ON u.id=q.created_by LEFT JOIN users au ON au.id=q.assigned_to WHERE q.participant_id IS NULL OR p.archived=0 ORDER BY q.id").fetchall()]
        documents = [dict(r) for r in con.execute("SELECT d.*,p.study_id FROM participant_documents d JOIN participants p ON p.id=d.participant_id WHERE p.archived=0 ORDER BY p.id,d.id").fetchall()]
        audit_rows = [dict(r) for r in con.execute("SELECT a.*,u.username,u.role FROM audit_log a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id").fetchall()]
        participant_refs = [dict(r) for r in con.execute("SELECT id,study_id FROM participants").fetchall()]
        target = target_size(con)
    return participants, visits, symptoms, assessments, drps, queries, documents, audit_rows, participant_refs, target

def _participant_lookup(participants):
    return {p["id"]: p for p in participants}

def _bool_label(value):
    if value is True or value == 1: return "Yes"
    if value is False or value == 0: return "No"
    return ""

def _build_export_sheets(data):
    participants, visits, symptoms, assessments, drps, queries, documents, audit_rows, participant_refs, target = data
    pmap = _participant_lookup(participant_refs)
    master = [_deid_participant_base(p) for p in participants]

    screening_rows, demographic_rows, obstetric_rows, lab_rows, medication_rows, crf_drp_rows = [], [], [], [], [], []
    for p in participants:
        demo, obst, clin = _json_obj(p.get("demographics_json")), _json_obj(p.get("obstetric_json")), _json_obj(p.get("clinical_json"))
        elig = clin.get("screening_eligibility", {}) if isinstance(clin.get("screening_eligibility"), dict) else {}
        cdrp = clin.get("annexure_c_drp_checklist", {}) if isinstance(clin.get("annexure_c_drp_checklist"), dict) else {}
        base = {"Study ID":p.get("study_id"),"Age (years)":p.get("age"),"Trimester":p.get("trimester"),"Screening status":p.get("screening_status"),"Consent status":p.get("consent_status"),"Withdrawal status":"Withdrawn" if p.get("withdrawn") else "Active / not withdrawn"}
        screening_rows.append({**base, "Consent type":clin.get("consent_type"),"Consent date":clin.get("consent_date"),"Consent form version":clin.get("consent_version"),**{SCREENING_LABELS.get(k,k):_bool_label(v) for k,v in elig.items()}})
        demographic_rows.append({**base,"Date of admission":demo.get("admission_date"),"Weight (kg)":demo.get("weight_kg"),"Height (cm)":demo.get("height_cm"),"BMI (kg/m²)":demo.get("bmi")})
        obstetric_rows.append({"Study ID":p.get("study_id"),"Gravida":obst.get("gravida"),"Para":obst.get("para"),"Abortions":obst.get("abortions"),"Gestational age (weeks)":obst.get("gestational_weeks"),"Trimester":p.get("trimester")})
        lab_rows.append({"Study ID":p.get("study_id"),"Baseline hemoglobin (g/dL)":clin.get("baseline_hb"),"Baseline serum ferritin":clin.get("baseline_ferritin"),"Baseline TIBC":clin.get("baseline_tibc")})
        medication_rows.append({"Study ID":p.get("study_id"),"Oral iron prescribed / formulation":clin.get("oral_iron"),"Dose & frequency (as entered)":clin.get("dose_frequency"),"Date of initiation":clin.get("initiation_date"),"Concomitant medications":clin.get("concomitant_medications")})
        crf_drp_rows.append({"Study ID":p.get("study_id"),**{ANNEXURE_C_LABELS.get(k,k):_bool_label(v) for k,v in visible_fields(cdrp).items()},"Medical history":clin.get("medical_history"),"Research notes":clin.get("notes")})

    visit_rows = [{"Study ID":r.get("study_id"),"Visit record ID":r.get("id"),"Visit name":r.get("visit_name"),"Visit date":r.get("visit_date"),"Gestational age (weeks)":r.get("gestational_weeks"),"Weight (kg)":r.get("weight_kg"),"Height (cm)":r.get("height_cm"),"Hemoglobin (g/dL)":r.get("hb"),"Ferritin":r.get("ferritin"),"TIBC":r.get("tibc"),"Iron formulation":r.get("iron_formulation"),"Elemental iron (mg)":r.get("elemental_iron_mg"),"Frequency":r.get("frequency"),"Medication start date":r.get("medication_start_date"),"Concomitant medications":r.get("concomitant_meds"),"Notes":r.get("notes"),"Created at":r.get("created_at")} for r in visits]
    symptom_rows = [{"Study ID":r.get("study_id"),"Symptom entry ID":r.get("id"),"Entry date":r.get("entry_date"),"Symptom":r.get("symptom"),"Severity (0–3)":r.get("severity"),"Onset":r.get("onset"),"Frequency":r.get("frequency"),"Duration":r.get("duration"),"Relation to dose":r.get("relation_to_dose"),"Notes":r.get("notes"),"Created at":r.get("created_at")} for r in symptoms]

    oisem_rows, naranjo_rows, hartwig_rows, other_assessment_rows = [], [], [], []
    for r in assessments:
        if r["assessment_type"].lower() in ("adherence","mars-5","mars5"): continue
        try:
            responses = json.loads(r.get("responses_json") or "{}")
        except Exception:
            responses = {}
        common = {"Study ID":r.get("study_id"),"Assessment record ID":r.get("id"),"Assessment date":r.get("assessment_date"),"Total score":r.get("total_score"),"Category":r.get("category"),"Notes":r.get("notes"),"Created at":r.get("created_at")}
        if r.get("assessment_type") == "OISEM-P":
            row = dict(common)
            for label in SYMPTOMS: row[label + " (0–3)"] = responses.get(label)
            oisem_rows.append(row)
        elif r.get("assessment_type") == "Naranjo":
            row = dict(common)
            response_list = responses if isinstance(responses, list) else list(responses.values())
            answer_labels = ["Yes","No","Do Not Know / Inconclusive"]
            for i, q in enumerate(NARANJO_QUESTIONS):
                answer = response_list[i] if i < len(response_list) else None
                score = None
                if answer == "Yes": score = NARANJO[i][0]
                elif answer == "No": score = NARANJO[i][1]
                elif answer in ("Do Not Know","Unknown","Do Not Know / Inconclusive","Inconclusive"): score = 0
                row[f"Q{i+1} - {q}"] = answer
                row[f"Q{i+1} score"] = score
            naranjo_rows.append(row)
        elif r.get("assessment_type") == "Hartwig & Siegel":
            level = str(responses.get("level", ""))
            row = dict(common); row["Hartwig & Siegel level"] = level; row["Level description"] = HARTWIG_DESCRIPTIONS.get(level)
            hartwig_rows.append(row)
        else:
            row = {**common, "Assessment type":r.get("assessment_type")}
            for k,v in _flat_dict(responses, "Response_").items(): row[k] = v
            other_assessment_rows.append(row)

    drp_rows = []
    for r in drps:
        if r["problem_code"] == "P4": continue
        drp_rows.append({"Study ID":r.get("study_id"),"DRP record ID":r.get("id"),"Assessment date":r.get("assessment_date"),
            "Problem code":r.get("problem_code"),"Problem description":DRP_OPTIONS["problem"].get(r.get("problem_code")),
            "Cause code":r.get("cause_code"),"Cause description":DRP_OPTIONS["cause"].get(r.get("cause_code")),
            "Intervention code":r.get("intervention_code"),"Intervention description":DRP_OPTIONS["intervention"].get(r.get("intervention_code")),
            "Acceptance code":r.get("acceptance_code"),"Acceptance description":DRP_OPTIONS["acceptance"].get(r.get("acceptance_code")),
            "Status code":r.get("status_code"),"Status description":DRP_OPTIONS["status"].get(r.get("status_code")),"Notes":r.get("notes"),"Created at":r.get("created_at")})

    query_rows = [{"Study ID":r.get("study_id") or "(No participant linked)","Query ID":r.get("id"),"Query":r.get("query_text"),"Status":r.get("status"),"Response":r.get("response"),"Created by username":r.get("created_by_username"),"Assigned to username":r.get("assigned_to_username"),"Created at":r.get("created_at"),"Updated at":r.get("updated_at")} for r in queries]
    document_rows = [{"Study ID":r.get("study_id"),"Document record ID":r.get("id"),"Document label":f"Document {r.get('id')}","Document type":r.get("document_type"),"Content type":r.get("content_type"),"Size (bytes)":r.get("size_bytes"),"Uploaded at":r.get("created_at"),"Note":"File content remains separately encrypted in the local document store; direct original filename omitted from de-identified export."} for r in documents]
    audit_export_rows = []
    for r in audit_rows:
        details = _json_obj(r.get("details_json"))
        flat_details = _flat_dict(details,"Details / ")
        # Replace internal numeric participant references with study IDs when present.
        for detail_key in list(flat_details):
            if detail_key.lower().endswith("participant_id"):
                try:
                    linked = pmap.get(int(flat_details[detail_key]))
                    flat_details[detail_key] = linked.get("study_id") if linked else "Participant reference not resolved"
                except (TypeError, ValueError):
                    pass
        entity_ref = r.get("entity_id")
        if r.get("entity") == "participant":
            try:
                linked = pmap.get(int(entity_ref))
                entity_ref = linked.get("study_id") if linked else "Participant reference not resolved"
            except (TypeError, ValueError):
                pass
        audit_export_rows.append({"Audit record ID":r.get("id"),"Date/time":r.get("created_at"),"User":r.get("username"),"User role":r.get("role"),"Action":r.get("action"),"Entity":r.get("entity"),"Entity reference":entity_ref,**flat_details,"IP address":"Omitted from de-identified export"})

    # Add a field inventory from every flattened participant JSON column.
    dictionary = [
        ("Study ID","Unique research code. Corrections are recorded in the audit trail."),
        ("Age (years)","Age stored in the participant record."),
        ("Trimester","Protocol trimester value recorded for the participant."),
        ("Consent status","Consent status stored in the participant record; document verification remains a study-team responsibility."),
        ("Withdrawal status","Withdrawal flag from the participant record; withdrawn records are retained and labelled in the export."),
        ("Removed participants","Archived records and their linked clinical data are excluded from research exports; audit events remain."),
        ("OISEM-P","Seven protocol symptoms, each 0–3; calculated total range 0–21. No unapproved severity cutoff is applied."),
        ("Naranjo","Ten protocol questions; item answer and derived score exported separately, with standard category."),
        ("Hartwig & Siegel","Levels 1, 2, 3, 4a, 4b, 5, 6, 7; Mild 1–2, Moderate 3–4b, Severe 5–7."),
        ("Annexure C DRP checklist","Original clinical proforma checkboxes exported as individual Yes/No fields."),
        ("Annexure D DRP","Problem P1–P3; Causes C1–C3; Interventions I1–I3; Acceptance A1–A3; Status S1–S4."),
        ("Blank values","Not recorded / not available; blanks are not replaced with zero."),
        ("De-identification","Direct identifiers, hospital code, direct contact details, dates of birth and original uploaded document names are omitted."),
        ("Free-text fields","Clinical notes and query text are preserved as entered; review free-text for accidental identifiers before external sharing."),
        ("Follow-up schedule","No fixed interval invented; visit dates exported as recorded."),
        ("OISEM-P cutoffs","No total-score severity interpretation configured because no approved cutoffs were supplied."),
    ]
    dynamic_fields = []
    known_dictionary_fields = {x[0] for x in dictionary}
    for row in master:
        for key in row.keys():
            if key not in known_dictionary_fields:
                dynamic_fields.append((key,"Flattened participant field exported from the saved Demographics, Obstetric or Clinical CRF JSON."))
                known_dictionary_fields.add(key)
    dictionary.extend(dynamic_fields)

    summary = [
        {"Metric":"Participants (all statuses)","Value":len(participants)},
        {"Metric":"Active / not withdrawn","Value":sum(not bool(p.get("withdrawn")) for p in participants)},
        {"Metric":"Withdrawn participants retained in export","Value":sum(bool(p.get("withdrawn")) for p in participants)},
        {"Metric":"Eligible participants","Value":sum(p.get("screening_status")=="Eligible" for p in participants)},
        {"Metric":"Consent obtained","Value":sum(p.get("consent_status")=="Obtained" for p in participants)},
        {"Metric":"Follow-up visits","Value":len(visits)}, {"Metric":"Daily symptom entries","Value":len(symptoms)},
        {"Metric":"OISEM-P assessments","Value":len(oisem_rows)}, {"Metric":"Naranjo assessments","Value":len(naranjo_rows)},
        {"Metric":"Hartwig & Siegel assessments","Value":len(hartwig_rows)}, {"Metric":"Other assessments","Value":len(other_assessment_rows)},
        {"Metric":"Annexure D DRP records","Value":len(drp_rows)}, {"Metric":"Participant documents (index only)","Value":len(document_rows)},
        {"Metric":"Data queries","Value":len(query_rows)}, {"Metric":"Audit events","Value":len(audit_export_rows)},
        {"Metric":"Export generated","Value":now_iso()},
        {"Metric":"Study target","Value":target},
    ]
    return {
        "Export Summary":summary, "Master Clinical Proforma":master, "Screening & Consent":screening_rows,
        "Demographics & Vitals":demographic_rows, "Obstetric History":obstetric_rows, "Baseline Labs":lab_rows,
        "Medication Details":medication_rows, "Annexure C DRP":crf_drp_rows, "Follow-up Visits":visit_rows,
        "Symptom Diary":symptom_rows, "OISEM-P":oisem_rows, "Naranjo":naranjo_rows,
        "Hartwig & Siegel":hartwig_rows, "Other Assessments":other_assessment_rows,
        "Annexure D DRP":drp_rows, "Data Queries":query_rows, "Document Index":document_rows,
        "Audit Trail":audit_export_rows, "Data Dictionary": [{"Variable / section":k,"Definition / notes":v} for k,v in dictionary],
    }

def _export_csv_bytes(headers, rows):
    output=io.StringIO(newline="")
    writer=csv.writer(output)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([row.get(h) for h in headers])
    return ("\ufeff"+output.getvalue()).encode("utf-8")

def _rows_to_csv(rows):
    headers=[]
    for row in rows:
        for k in row.keys():
            if k not in headers: headers.append(k)
    return _export_csv_bytes(headers, rows) if headers else "\ufeff".encode("utf-8")

def _make_csv_bundle(sheets):
    buff=io.BytesIO()
    with zipfile.ZipFile(buff,"w",zipfile.ZIP_DEFLATED) as zf:
        for name, rows in sheets.items():
            safe=re.sub(r"[^A-Za-z0-9_-]+","_",name).strip("_").lower()
            zf.writestr(safe+".csv",_rows_to_csv(rows))
        zf.writestr("README.txt", "IDA Research EDC de-identified CSV bundle\nEach CSV is a flat dataset. All rows are linked by Study ID. Blank values mean not recorded/not available, not zero. Direct identifiers and hospital codes are omitted. Review free-text notes/query text for accidental identifiers before external sharing.\n")
    buff.seek(0)
    return buff

def _write_excel_sheet(ws, rows, headers=None):
    if headers is None:
        headers=[]
        for row in rows:
            for key in row.keys():
                if key not in headers: headers.append(key)
    if not headers: headers=["No records"]
    ws.append(headers)
    for c in ws[1]:
        c.font=Font(bold=True,color="FFFFFF",size=10)
        c.fill=PatternFill("solid",fgColor="216FB6")
        c.alignment=Alignment(horizontal="center",vertical="center",wrap_text=True)
    ws.row_dimensions[1].height=30
    for row in rows:
        ws.append([row.get(h) for h in headers] if headers != ["No records"] else ["No records in this dataset"])
    ws.freeze_panes="A2"
    ws.auto_filter.ref=ws.dimensions
    for col_cells in ws.columns:
        col_letter=col_cells[0].column_letter
        max_len=max((len(str(c.value if c.value is not None else "")) for c in list(col_cells)[:100]),default=10)
        ws.column_dimensions[col_letter].width=min(42,max(13,max_len+2))
        for c in list(col_cells)[1:]:
            if c.data_type == "f":  # User-entered notes are always literal text.
                c.data_type = "s"
            c.alignment=Alignment(vertical="top",wrap_text=True)
    ws.sheet_view.showGridLines=False
    ws.sheet_properties.pageSetUpPr.fitToPage=True

@app.get("/api/export.csv")
def export_csv(user=Depends(require_perm("export"))):
    audit(user["id"],"DATA_EXPORTED","export","master_csv",{"deidentified":True})
    sheets=_build_export_sheets(_fetch_export_data())
    rows=sheets["Master Clinical Proforma"]
    payload=_rows_to_csv(rows)
    return StreamingResponse(iter([payload]),media_type="text/csv; charset=utf-8",headers={"Content-Disposition":"attachment; filename=ida-master-clinical-proforma.csv","Cache-Control":"no-store"})

@app.get("/api/export.csv.zip")
def export_csv_bundle(user=Depends(require_perm("export"))):
    audit(user["id"],"DATA_EXPORTED","export","csv_bundle",{"deidentified":True})
    bundle=_make_csv_bundle(_build_export_sheets(_fetch_export_data()))
    return StreamingResponse(bundle,media_type="application/zip",headers={"Content-Disposition":"attachment; filename=ida-research-csv-bundle.zip","Cache-Control":"no-store"})

@app.get("/api/export.xlsx")
def export_xlsx(user=Depends(require_perm("export"))):
    audit(user["id"],"DATA_EXPORTED","export","xlsx",{"deidentified":True})
    records = _fetch_export_data()
    sheets = _build_export_sheets(records)
    book=Workbook(); book.remove(book.active)
    target = records[-1]
    add_dashboard(book, summarize(records, target, SYMPTOMS, DRP_OPTIONS["problem"]))
    for name, rows in sheets.items():
        ws=book.create_sheet(title=name[:31])
        _write_excel_sheet(ws, rows)
    data=io.BytesIO(); book.save(data); data.seek(0)
    return StreamingResponse(data,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":"attachment; filename=ida-research-complete-export.xlsx","Cache-Control":"no-store"})

@app.get("/api/report.pdf")
def report_pdf(user=Depends(require_perm("export"))):
    with connect() as con:
        total=con.execute("SELECT COUNT(*) n FROM participants WHERE archived=0 AND withdrawn=0").fetchone()["n"]
        eligible=con.execute("SELECT COUNT(*) n FROM participants WHERE screening_status='Eligible' AND archived=0 AND withdrawn=0").fetchone()["n"]
        consented=con.execute("SELECT COUNT(*) n FROM participants WHERE consent_status='Obtained' AND archived=0 AND withdrawn=0").fetchone()["n"]
        symptoms=con.execute("SELECT symptom,COUNT(*) n,ROUND(AVG(severity),2) avg_severity FROM symptom_entries WHERE participant_id IN (SELECT id FROM participants WHERE archived=0) AND severity>0 GROUP BY symptom ORDER BY n DESC").fetchall()
        assessment=con.execute("SELECT assessment_type,category,COUNT(*) n FROM assessments WHERE participant_id IN (SELECT id FROM participants WHERE archived=0) GROUP BY assessment_type,category ORDER BY assessment_type,category").fetchall()
        visits=con.execute("SELECT COUNT(*) n FROM visits WHERE participant_id IN (SELECT id FROM participants WHERE archived=0)").fetchone()["n"]
    output=io.BytesIO(); doc=SimpleDocTemplate(output,pagesize=A4,rightMargin=36,leftMargin=36,topMargin=36,bottomMargin=36)
    styles=getSampleStyleSheet(); story=[Paragraph("IDA Research EDC — Study Summary",styles["Title"]),Spacer(1,10)]
    story.append(Paragraph(html.escape("A Prospective Observational Study on the Side Effects of Oral Iron Supplementation Among Pregnant Women with Iron Deficiency Anemia"),styles["BodyText"]))
    story.append(Paragraph("Study site: Maa Hospital, Kalol, Gujarat, India",styles["BodyText"]))
    story.append(Paragraph("Generated: "+html.escape(now_iso()),styles["BodyText"])); story.append(Spacer(1,14))
    summary=[["Indicator","Value"],["Target sample size (provisional)","96"],["Participants",str(total)],["Eligible",str(eligible)],["Consent obtained",str(consented)],["Visits",str(visits)]]
    t=Table(summary,colWidths=[260,180]); t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#173B4B")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.4,colors.lightgrey),("PADDING",(0,0),(-1,-1),7)])); story.append(t); story.append(Spacer(1,16))
    story.append(Paragraph("Reported symptom diary entries",styles["Heading2"]))
    st=[["Symptom","Entries","Mean severity (0–3)"]]+[[str(r["symptom"]),str(r["n"]),str(r["avg_severity"])] for r in symptoms]
    t=Table(st,colWidths=[250,90,130]);t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#DDEFEA")),("GRID",(0,0),(-1,-1),.4,colors.lightgrey),("PADDING",(0,0),(-1,-1),6)]));story.append(t);story.append(Spacer(1,14))
    story.append(Paragraph("Assessment categories",styles["Heading2"]))
    at=[["Assessment","Category","Records"]]+[[str(r["assessment_type"]),str(r["category"] or "Not classified"),str(r["n"])] for r in assessment]
    t=Table(at,colWidths=[190,210,70]);t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#DDEFEA")),("GRID",(0,0),(-1,-1),.4,colors.lightgrey),("PADDING",(0,0),(-1,-1),6)]));story.append(t);story.append(Spacer(1,12))
    story.append(Paragraph("This report is generated from the records saved in this local EDC database. It is descriptive and is not a substitute for a validated statistical analysis. OISEM-P total-score cutoffs and follow-up schedule remain pending PI confirmation.",styles["Italic"]))
    doc.build(story); output.seek(0)
    audit(user["id"],"REPORT_EXPORTED","report","pdf")
    return StreamingResponse(output,media_type="application/pdf",headers={"Content-Disposition":"attachment; filename=ida-study-summary.pdf"})

@app.get("/api/report.docx")
def report_docx(user=Depends(require_perm("export"))):
    with connect() as con:
        total=con.execute("SELECT COUNT(*) n FROM participants WHERE archived=0 AND withdrawn=0").fetchone()["n"]
        eligible=con.execute("SELECT COUNT(*) n FROM participants WHERE screening_status='Eligible' AND archived=0 AND withdrawn=0").fetchone()["n"]
        consented=con.execute("SELECT COUNT(*) n FROM participants WHERE consent_status='Obtained' AND archived=0 AND withdrawn=0").fetchone()["n"]
        symptoms=con.execute("SELECT symptom,COUNT(*) n,ROUND(AVG(severity),2) avg_severity FROM symptom_entries WHERE participant_id IN (SELECT id FROM participants WHERE archived=0) AND severity>0 GROUP BY symptom ORDER BY n DESC").fetchall()
        assessment=con.execute("SELECT assessment_type,category,COUNT(*) n FROM assessments WHERE participant_id IN (SELECT id FROM participants WHERE archived=0) GROUP BY assessment_type,category ORDER BY assessment_type,category").fetchall()
        visits=con.execute("SELECT COUNT(*) n FROM visits WHERE participant_id IN (SELECT id FROM participants WHERE archived=0)").fetchone()["n"]
    doc=Document(); doc.add_heading("IDA Research EDC — Study Summary",0)
    doc.add_paragraph("A Prospective Observational Study on the Side Effects of Oral Iron Supplementation Among Pregnant Women with Iron Deficiency Anemia")
    doc.add_paragraph("Study site: Maa Hospital, Kalol, Gujarat, India")
    doc.add_paragraph("Generated: "+now_iso())
    table=doc.add_table(rows=1,cols=2); table.style="Light Shading Accent 1"; table.rows[0].cells[0].text="Indicator";table.rows[0].cells[1].text="Value"
    for k,v in [("Target sample size (provisional)","96"),("Participants",str(total)),("Eligible",str(eligible)),("Consent obtained",str(consented)),("Visits",str(visits))]:
        cells=table.add_row().cells;cells[0].text=k;cells[1].text=v
    doc.add_heading("Reported symptom diary entries",level=1)
    table=doc.add_table(rows=1,cols=3);table.style="Light Shading Accent 1"
    for c,v in zip(table.rows[0].cells,["Symptom","Entries","Mean severity (0–3)"]):c.text=v
    for r in symptoms:
        cells=table.add_row().cells
        for c,v in zip(cells,[r["symptom"],str(r["n"]),str(r["avg_severity"])]):c.text=v
    doc.add_heading("Assessment categories",level=1)
    table=doc.add_table(rows=1,cols=3);table.style="Light Shading Accent 1"
    for c,v in zip(table.rows[0].cells,["Assessment","Category","Records"]):c.text=v
    for r in assessment:
        cells=table.add_row().cells
        for c,v in zip(cells,[r["assessment_type"],r["category"] or "Not classified",str(r["n"])]):c.text=str(v)
    doc.add_paragraph("This report contains descriptive summaries from the saved local database. Inferential analysis is not included. OISEM-P total-score cutoffs and follow-up schedule remain pending PI confirmation.")
    out=io.BytesIO();doc.save(out);out.seek(0);audit(user["id"],"REPORT_EXPORTED","report","docx")
    return StreamingResponse(out,media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",headers={"Content-Disposition":"attachment; filename=ida-study-summary.docx"})

@app.get("/api/backup.json")
def backup(user=Depends(require_perm("backup"))):
    with connect() as con:
        data={}
        for table in ("users","participants","visits","symptom_entries","assessments","drps","participant_documents","data_queries","audit_log","app_settings"):
            data[table]=[dict(r) for r in con.execute(f"SELECT * FROM {table}").fetchall()]
    audit(user["id"],"BACKUP_EXPORTED","database","all")
    return JSONResponse(data,headers={"Content-Disposition":"attachment; filename=ida-edc-backup.json"})

@app.get("/api/settings")
def get_settings(user=Depends(require_user)):
    with connect() as con: rows=con.execute("SELECT key,value FROM app_settings").fetchall()
    defaults={"sample_size_target":"96","study_site":"Maa Hospital, Kalol, Gujarat, India","followup_schedule":"Pending PI confirmation","oisem_cutoffs":"No approved total-score severity cutoffs configured"}
    defaults.update({r["key"]:r["value"] for r in rows})
    defaults.pop("mars5_scoring", None)
    return defaults
@app.put("/api/settings")
def save_settings(request:Request,data:dict,user=Depends(check_csrf)):
    if "manage_settings" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Administrator permission required")
    allowed={"study_title","study_site","sample_size_target","followup_schedule","oisem_cutoffs"}
    if set(data)-allowed: raise HTTPException(422,"Unsupported setting")
    if "sample_size_target" in data and not re.fullmatch(r"[1-9][0-9]{0,8}", str(data["sample_size_target"])):
        raise HTTPException(422, "Target sample size must be a positive whole number up to 9 digits.")
    with connect() as con:
        for k,v in data.items(): con.execute("INSERT OR REPLACE INTO app_settings(key,value,updated_at) VALUES(?,?,?)",(k,str(v),now_iso()))
    audit(user["id"],"SETTINGS_UPDATED","settings","study",{"keys":list(data.keys())})
    return {"ok":True}

@app.get("/api/protocol-options")
def protocol_options(): return {"symptoms":SYMPTOMS,"drp":DRP_OPTIONS,"roles":ROLES,"naranjo_questions":[
"Are there previous conclusive reports on this reaction?","Did the adverse event appear after the suspected drug was administered?","Did the adverse reaction improve when the drug was discontinued or a specific antagonist was administered?","Did the adverse reaction reappear when the drug was readministered?","Are there alternative causes other than the drug?","Did the reaction reappear when a placebo was given?","Was the drug detected in blood or other fluids in concentrations known to be toxic?","Was the reaction more severe when the dose was increased, or less severe when the dose was decreased?","Did the patient have a similar reaction to the same or similar drugs in any previous exposure?","Was the adverse event confirmed by objective evidence?"],"hartwig_levels":{"1":"No change to therapy","2":"Withhold, discontinue or change oral iron preparation; no additional treatment","3":"Additional treatment without prolonged stay","4a":"Treatment and hospital stay increased by at least one day","4b":"Side effects responsible for hospital admission","5":"Intensive medical care","6":"Permanent harm","7":"Contributed to death"}}

@app.post("/api/participants/{pid}/documents")
async def upload_document(pid:int,request:Request,document_type:str="Other",file:UploadFile=File(...),user=Depends(check_csrf)):
    if "write" not in ROLE_PERMS[user["role"]]: raise HTTPException(403,"Read-only role")
    ensure_access(user,pid,True)
    allowed={"application/pdf","image/png","image/jpeg"}
    if file.content_type not in allowed: raise HTTPException(415,"Only PDF, PNG or JPEG documents are accepted")
    raw=await file.read(10*1024*1024+1)
    if len(raw)>10*1024*1024: raise HTTPException(413,"Maximum document size is 10 MB")
    if not raw: raise HTTPException(422,"Empty document")
    signatures={"application/pdf":raw.startswith(b"%PDF-"),"image/png":raw.startswith(b"\x89PNG\r\n\x1a\n"),"image/jpeg":raw.startswith(b"\xff\xd8\xff")}
    if not signatures.get(file.content_type,False): raise HTTPException(415,"Uploaded file content does not match the declared PDF/PNG/JPEG type")
    safe_name=Path((file.filename or "document").replace("\\","/")).name[:180].replace("\r","").replace("\n","")
    stored=secrets.token_hex(20)+".enc"
    encrypted = encrypt_bytes(raw)
    upload_encrypted_document(stored, encrypted, DOCS_DIR/stored)
    with connect() as con:
        cur=con.execute("INSERT INTO participant_documents(participant_id,document_type,original_name,stored_name,content_type,size_bytes,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)",(pid,document_type[:60],safe_name,stored,file.content_type,len(raw),user["id"],now_iso()))
    audit(user["id"],"DOCUMENT_UPLOADED","document",cur.lastrowid,{"participant_id":pid,"document_type":document_type,"size_bytes":len(raw)})
    return {"id":cur.lastrowid,"document_type":document_type,"filename":safe_name,"size_bytes":len(raw),"ok":True}

@app.get("/api/participants/{pid}/documents")
def list_documents(pid:int,user=Depends(require_user)):
    if user["role"] not in ("Super Admin","Principal Investigator","Research Coordinator","Data Entry Researcher"): raise HTTPException(403,"Document access is restricted")
    ensure_access(user,pid)
    with connect() as con: rows=con.execute("SELECT id,document_type,original_name,content_type,size_bytes,created_at FROM participant_documents WHERE participant_id=? ORDER BY id DESC",(pid,)).fetchall()
    return [dict(r) for r in rows]

@app.get("/api/documents/{docid}")
def download_document(docid:int,user=Depends(require_user)):
    if user["role"] not in ("Super Admin","Principal Investigator","Research Coordinator","Data Entry Researcher"): raise HTTPException(403,"Document access is restricted")
    with connect() as con: row=con.execute("SELECT * FROM participant_documents WHERE id=?",(docid,)).fetchone()
    if not row: raise HTTPException(404,"Document not found")
    ensure_access(user,row["participant_id"])
    try: raw=decrypt_bytes(download_encrypted_document(row["stored_name"], DOCS_DIR/row["stored_name"]))
    except Exception: raise HTTPException(500,"Document could not be decrypted; verify the installation key")
    audit(user["id"],"DOCUMENT_DOWNLOADED","document",docid)
    return StreamingResponse(io.BytesIO(raw),media_type=row["content_type"],headers={"Content-Disposition":f'attachment; filename="{row["original_name"].replace(chr(34), "")}"'})

@app.post("/api/change-password")
def change_password(request:Request,data:dict,user=Depends(check_csrf)):
    current=str(data.get("current_password", "")); new=str(data.get("new_password", ""))
    with connect() as con: row=con.execute("SELECT password_hash FROM users WHERE id=?",(user["id"],)).fetchone()
    if not row or not verify_password(current,row["password_hash"]): raise HTTPException(400,"Current password is incorrect")
    if len(new)<12: raise HTTPException(422,"New password must contain at least 12 characters")
    with connect() as con:
        con.execute("UPDATE users SET password_hash=? WHERE id=?",(password_hash(new),user["id"]))
        con.execute("DELETE FROM sessions WHERE user_id=?",(user["id"],))
    audit(user["id"],"PASSWORD_CHANGED","user",user["id"])
    return {"ok":True,"relogin_required":True}

@app.exception_handler(HTTPException)
async def http_exception_handler(request:Request, exc:HTTPException):
    return JSONResponse({"detail":exc.detail},status_code=exc.status_code,headers=exc.headers)
