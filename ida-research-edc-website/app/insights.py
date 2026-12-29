"""Aggregates shared by the web dashboard and the Excel export."""
from collections import Counter, defaultdict
from datetime import date
import json
import math
import re
from statistics import mean


def load_dashboard(con):
    # No identifier ciphertext, document metadata or free-text notes are needed.
    selects = [
        "id,study_id,trimester,screening_status,consent_status,withdrawn,demographics_json,clinical_json FROM participants WHERE archived=0",
        "v.participant_id,v.visit_name,v.visit_date,v.hb,v.id FROM visits v",
        "v.participant_id,v.symptom,v.severity,v.entry_date FROM symptom_entries v",
        "v.participant_id,v.assessment_type,v.category,v.total_score FROM assessments v",
        "v.participant_id,v.problem_code FROM drps v",
        "v.participant_id,v.status,v.id,v.query_text FROM data_queries v",
    ]
    rows = []
    for i, fields in enumerate(selects):
        if i:
            fields += " LEFT JOIN participants p ON p.id=v.participant_id WHERE p.archived=0"
            if i == 5:
                fields += " OR v.participant_id IS NULL"
        rows.append([dict(r) for r in con.execute("SELECT " + fields).fetchall()])
    return rows


def target_size(con):
    row = con.execute("SELECT value FROM app_settings WHERE key='sample_size_target'").fetchone()
    return int(row["value"]) if row and re.fullmatch(r"[1-9][0-9]{0,8}", row["value"]) else 96


def _date(raw):
    try:
        return date.fromisoformat(raw)
    except (ValueError, TypeError):
        return None


def _number(raw):
    try:
        value = float(raw)
        if math.isfinite(value):
            return value
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def _series(counts, names):
    return [{"label": name, "count": counts[name]} for name in names]


def summarize(rows, target, symptoms, problems):
    people, visits, diary, assessments, drps, queries = rows[:6]
    active = {p["id"]: p for p in people if not p.get("archived") and not p["withdrawn"]
              and p["consent_status"] != "Withdrawn"}
    eligible = {i for i, p in active.items() if p["screening_status"] == "Eligible"}
    consent = {i for i, p in active.items() if p["consent_status"] == "Obtained"}
    enrolled = eligible & consent
    trim = Counter(active[i]["trimester"] for i in enrolled)
    by_person = defaultdict(list)
    for v in visits:
        if v["participant_id"] in active:
            by_person[v["participant_id"]].append(v)

    start, followed, completed = {}, set(), set()
    hb = defaultdict(list)
    max_visit = 0
    for i, p in active.items():
        clinical = json.loads(p["clinical_json"] or "{}")
        admission = json.loads(p["demographics_json"] or "{}").get("admission_date")
        base = _number(clinical.get("baseline_hb"))
        baseline_date = None
        ordinal = 0
        for v in sorted(by_person[i], key=lambda v: (v["visit_date"], v["id"])):
            label = v["visit_name"].strip().lower()
            if re.fullmatch(r"(baseline( visit)?|screening|initial( visit)?|day[ -]?0|week[ -]?0)", label):
                baseline_date = baseline_date or _date(v["visit_date"])
                if base is None:
                    base = _number(v["hb"])
                continue
            followed.add(i)
            if label in ("completed", "study completed", "final", "final visit", "study completion", "end of study"):
                completed.add(i)
            ordinal += 1
            value = _number(v["hb"])
            if value is not None:
                hb[ordinal].append(value)
            max_visit = max(max_visit, ordinal)
        if base is not None:
            hb[0].append(base)
        start[i] = _date(clinical.get("initiation_date")) or baseline_date or _date(admission)
    trend = [{"label": "Baseline" if n == 0 else f"Visit {n}", "n": len(hb[n]),
              "mean": round(mean(hb[n]), 2) if hb[n] else None} for n in range(max(3, max_visit)+1)]
    journey = [("Screened", len(active)), ("Eligible", len(eligible)), ("Enrolled", len(enrolled)),
               ("Follow-up", len(enrolled & followed)), ("Completed", len(enrolled & completed))]
    severity, frequency, reported, severe = Counter(), Counter(), set(), {}
    observed, positive = defaultdict(set), defaultdict(set)
    weeks = [1, 2, 4, 8]
    for s in diary:
        i, level, name = s["participant_id"], s["severity"], s["symptom"]
        if i not in active:
            continue
        if level > 0:
            reported.add(i)
            frequency[name] += 1
            severity[level] += 1
        if level == 3:
            severe[i] = max(severe.get(i, ("", "")), (s["entry_date"], name))
        day = _date(s["entry_date"])
        if day and start[i] and day >= start[i]:
            week = (day - start[i]).days // 7 + 1
            observed[name, week].add(i)
            if level > 0:
                positive[name, week].add(i)
    heat = []
    for name in symptoms:
        cells = []
        for week in weeks:
            n, k = len(observed[name, week]), len(positive[name, week])
            cells.append({"n": n, "k": k, "pct": round(100*k/n, 1) if n else None})
        heat.append({"label": name, "cells": cells})
    scored = [a for a in assessments if a["participant_id"] in active]
    causality = Counter(a["category"] for a in scored if a["assessment_type"] == "Naranjo")
    oisem = [a["total_score"] for a in scored if a["assessment_type"] == "OISEM-P" and a["total_score"] is not None]
    types = Counter(d["problem_code"] for d in drps if d["participant_id"] in active and d["problem_code"] in problems)
    opened = sorted([q for q in queries if q["status"] not in ("Resolved", "Closed")
                     and (q["participant_id"] is None or q["participant_id"] in active)], key=lambda x: -x["id"])
    attention = []
    for q in opened:
        i = q["participant_id"]
        # Free-text query responses are only needed in the query workspace.
        issue = q["query_text"] if q["query_text"].startswith("[Auto] ") else f'Open data query #{q["id"]}'
        attention.append({"id": i, "study_id": active[i]["study_id"] if i else "Study",
                          "issue": issue, "action": "Review query"})
    for i, (day, name) in sorted(severe.items(), key=lambda item: item[1], reverse=True):
        attention.append({"id": i, "study_id": active[i]["study_id"], "issue": f"Severe diary report · {name} · {day}",
                          "action": "View diary"})
    pending = [p for p in active.values() if p["screening_status"] == "Pending"]
    attention.extend({"id": p["id"], "study_id": p["study_id"], "issue": "Screening pending",
                      "action": "Review record"} for p in pending)
    return {
        "target": target, "participants": len(active), "eligible": len(eligible), "consented": len(consent),
        "enrolled": len(enrolled), "pending_screening": len(pending), "visits": sum(map(len, by_person.values())),
        "assessments": len(scored), "enrollment_percent": round(len(enrolled)*100/target, 1),
        "journey": [{"label": label, "count": n} for label, n in journey],
        "trimester_distribution": [{"trimester": label, "count": trim[label]} for label in ("1st", "2nd", "3rd")],
        "hb_trend": trend, "symptom_reports": sum(frequency.values()), "affected": len(reported),
        "symptom_distribution": [{"symptom": label, "count": frequency[label]} for label in sorted(symptoms, key=lambda k: -frequency[k])],
        "severity": [{"label": label, "count": severity[n]} for n, label in enumerate(("Mild", "Moderate", "Severe"), 1)],
        "naranjo": _series(causality, ("Definite", "Probable", "Possible", "Doubtful")),
        "drps": [{"label": label, "count": types[code]} for code, label in problems.items()],
        "weeks": weeks, "heat": heat, "open_queries": len(opened), "attention": attention,
        "oisem_n": len(oisem), "oisem_mean": round(mean(oisem), 2) if oisem else None,
    }
