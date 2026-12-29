"""Data-entry checks. Blocking errors are never stored as observations."""
import math
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException

SITE_TZ = timezone(timedelta(hours=5, minutes=30))
RETIRED = {"occupation", "education", "adherence", "mars5", "mars5_scoring", "crf_ad1", "crf_ad2"}


def visible_fields(record):
    if isinstance(record, dict):
        return {k: visible_fields(v) for k, v in record.items() if k.lower() not in RETIRED}
    return record


def preserve_retired(new, old):
    """Ignore incoming retired fields and keep pre-existing values in storage."""
    result = visible_fields(new)
    for k, v in old.items():
        if k.lower() in RETIRED:
            result[k] = v
        elif isinstance(v, dict):
            saved = preserve_retired(result.get(k, {}) if isinstance(result.get(k), dict) else {}, v)
            if saved:
                result[k] = saved
    return result


def study_code(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?i:IDA-)?[0-9]{1,8}", value.strip()):
        raise HTTPException(422, "Enter a study number or an ID such as IDA-0025 (1–8 digits).")
    number = int(value.strip().split("-")[-1])
    if not number:
        raise HTTPException(422, "Study ID must be greater than zero.")
    return f"IDA-{number:04d}"


def check_date(value, label="Date"):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError
    except (ValueError, TypeError):
        raise HTTPException(422, f"{label} must use YYYY-MM-DD.")
    if parsed > datetime.now(SITE_TZ).date():
        raise HTTPException(422, f"{label} cannot be in the future.")
    return parsed


# Reuse the original eCRF's input bounds. These are entry checks, not diagnoses.
BOUNDS = {
    "weight_kg": ("Weight (kg)", 1, 300), "height_cm": ("Height (cm)", 50, 250),
    "bmi": ("BMI", 10, 100), "hb": ("Hemoglobin (g/dL)", 0, 30),
    "ferritin": ("Serum ferritin", 0, None), "tibc": ("TIBC", 0, None),
    "elemental_iron_mg": ("Elemental iron", 0, None),
    "gestational_weeks": ("Gestational age (weeks)", 0, None),
    "gravida": ("Gravida", 1, None), "para": ("Para", 0, None), "abortions": ("Abortions", 0, None),
}


def check_numbers(data):
    for k, value in data.items():
        key = k.removeprefix("baseline_")
        if key not in BOUNDS or value in ("", None):
            continue
        label, low, high = BOUNDS[key]
        if type(value) not in (float, int) or abs(value) > 1e100 or not math.isfinite(value):
            raise HTTPException(422, f"{label} must be a valid number.")
        if key in ("gravida", "para", "abortions") and int(value) != value:
            raise HTTPException(422, f"{label} must be a whole number.")
        if value < low or (high is not None and value > high):
            bounds = f"between {low} and {high}" if high else f"at least {low}"
            raise HTTPException(422, f"{label} must be {bounds}.")


def check_participant(age, demo, obst, clinical, consent):
    if type(age) is not int or not 18 <= age <= 120:
        raise HTTPException(422, "Check age. Enter whole years from 18 to 120.")
    for group in (demo, obst, clinical):
        check_numbers(group)
    for value, label in ((demo.get("admission_date"), "Admission date"),
                         (clinical.get("consent_date"), "Consent date"),
                         (clinical.get("initiation_date"), "Initiation date")):
        if value not in (None, ""):
            check_date(value, label)
    for key in ("screening_eligibility", "annexure_c_drp_checklist"):
        if not isinstance(clinical.get(key, {}), dict):
            raise HTTPException(422, "Check the screening and DRP checklists.")
    g, p, a = (obst.get(k) or 0 for k in ("gravida", "para", "abortions"))
    if g and p + a > g:
        raise HTTPException(422, "Para plus abortions cannot exceed gravida. Check obstetric history.")
    issues = []
    if g and p + a == g:
        issues.append("Verify gravida, para and abortions against the ongoing pregnancy.")
    w, h, bmi = (demo.get(k) for k in ("weight_kg", "height_cm", "bmi"))
    if w and h and bmi and abs(bmi - w / (h / 100) ** 2) > 0.15:
        issues.append("BMI differs from recorded weight and height. Verify the baseline values.")
    if consent == "Obtained" and not clinical.get("consent_date"):
        issues.append("Consent is marked obtained but the consent date is missing.")
    if consent == "Obtained" and clinical.get("screening_eligibility", {}).get("refused_consent"):
        issues.append("Consent is marked both obtained and refused. Review the screening checklist.")
    return issues


def check_visit(visit):
    check_numbers(visit.model_dump())
    if not visit.visit_name.strip():
        raise HTTPException(422, "Enter the visit name.")
    day = check_date(visit.visit_date, "Visit date")
    if visit.medication_start_date and check_date(visit.medication_start_date, "Medication start date") > day:
        raise HTTPException(422, "Medication start date cannot be after the recorded visit.")
