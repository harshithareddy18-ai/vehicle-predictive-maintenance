"""Storing assessments and reading prediction/vehicle summaries."""

from __future__ import annotations

import json

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.services.risk import RISK_LABELS, classify_risk, health_category


def model_id_for(db: Session, model_name: str) -> int | None:
    return db.execute(text("SELECT model_id FROM ml_model WHERE model_name = :n ORDER BY model_id LIMIT 1"),
                      {"n": model_name}).scalar_one_or_none()


def insert_prediction(db: Session, *, vehicle: dict, model_id: int, risk_score: float,
                      predicted_failure: int, risk_level: str, health_score: float | None,
                      assessment: dict | None, requested_by: int | None,
                      component_internal_id: int | None, upload_id: str | None,
                      predicted_at, confidence: float | None = None) -> int:
    return int(db.execute(text("""
        INSERT INTO prediction (vehicle_id, model_id, risk_score, predicted_failure, confidence,
                                predicted_at, upload_id, requested_by, owner_user_id,
                                component_id, risk_level, health_score, assessment)
        VALUES (:vehicle_id, :model_id, :risk_score, :predicted_failure, :confidence,
                :predicted_at, :upload_id, :requested_by, :owner_user_id,
                :component_id, :risk_level, :health_score, CAST(:assessment AS JSONB))
        RETURNING prediction_id
    """), {"vehicle_id": vehicle["internal_id"], "model_id": model_id,
           "risk_score": risk_score, "predicted_failure": str(int(predicted_failure)),
           "confidence": confidence, "predicted_at": predicted_at.replace(tzinfo=None),
           "upload_id": upload_id, "requested_by": requested_by,
           "owner_user_id": vehicle.get("owner_user_id"), "component_id": component_internal_id,
           "risk_level": risk_level, "health_score": health_score,
           "assessment": json.dumps(assessment, default=str) if assessment else None}).scalar_one())


def insert_recommendations(db: Session, prediction_id: int, items: list[dict]) -> None:
    for item in items:
        db.execute(text("""
            INSERT INTO recommendation (action, priority, explanation, prediction_id)
            VALUES (:action, :priority, :explanation, :prediction_id)
        """), {"action": item["action"][:255], "priority": item["priority"],
               "explanation": item["explanation"], "prediction_id": prediction_id})


def enrich(row: dict) -> dict:
    """Derive the risk level for legacy predictions that pre-date risk_level."""
    item = dict(row)
    if item.get("risk_level") is None and item.get("risk_score") is not None:
        item["risk_level"] = classify_risk(float(item["risk_score"]))
        item["risk_level_source"] = "derived from risk_score"
    elif item.get("risk_level"):
        item["risk_level_source"] = "stored"
    item["risk_label"] = RISK_LABELS.get(item.get("risk_level"), "No prediction yet")
    item["health_category"] = health_category(item.get("health_score"))
    return item


def history(db: Session, internal_vehicle_id: int, limit: int = 200) -> list[dict]:
    rows = db.execute(text("""
        SELECT p.prediction_id, p.predicted_at, m.model_name, p.risk_score,
               p.predicted_failure, p.risk_level, p.health_score, p.upload_id,
               p.requested_by, req.email AS requested_by_email, p.owner_user_id,
               c.source_component_id AS component_id,
               (SELECT r.action FROM recommendation r WHERE r.prediction_id = p.prediction_id
                ORDER BY r.recommendation_id LIMIT 1) AS top_recommendation
        FROM prediction p
        JOIN ml_model m ON m.model_id = p.model_id
        LEFT JOIN users req ON req.user_id = p.requested_by
        LEFT JOIN component c ON c.component_id = p.component_id
        WHERE p.vehicle_id = :vid
        ORDER BY p.predicted_at DESC NULLS LAST, p.prediction_id DESC
        LIMIT :limit
    """), {"vid": internal_vehicle_id, "limit": limit}).mappings().all()
    return [enrich(r) for r in rows]


def detail(db: Session, prediction_id: int, internal_vehicle_id: int) -> dict | None:
    row = db.execute(text("""
        SELECT p.prediction_id, p.predicted_at, m.model_name, p.risk_score, p.predicted_failure,
               p.risk_level, p.health_score, p.assessment, p.upload_id,
               c.source_component_id AS component_id, c.component_name
        FROM prediction p JOIN ml_model m ON m.model_id = p.model_id
        LEFT JOIN component c ON c.component_id = p.component_id
        WHERE p.prediction_id = :pid AND p.vehicle_id = :vid
    """), {"pid": prediction_id, "vid": internal_vehicle_id}).mappings().first()
    if row is None:
        return None
    item = enrich(row)
    item["recommendations"] = [dict(r) for r in db.execute(text("""
        SELECT recommendation_id, action, priority, explanation, created_at
        FROM recommendation WHERE prediction_id = :pid ORDER BY recommendation_id
    """), {"pid": prediction_id}).mappings()]
    return item


def vehicle_summaries(db: Session, condition: str, params: dict) -> list[dict]:
    """Vehicles in scope with latest prediction, last upload and maintenance status."""
    rows = db.execute(text(f"""
        SELECT v.vehicle_id AS internal_id, v.source_vehicle_id AS vehicle_id,
               v.registration_no, v.make, v.model_name, v.manufacturing_year,
               vt.name AS vehicle_type, v.fleet_id, f.name AS fleet_name,
               COALESCE(v.operating_status, 'ACTIVE') AS operating_status, v.registered_at,
               owner.user_id AS owner_user_id, owner.email AS owner_email,
               COALESCE(owner.full_name, op.full_name) AS owner_name,
               lp.prediction_id AS latest_prediction_id, lp.predicted_at AS latest_prediction_at,
               lp.risk_score AS latest_risk_score, lp.risk_level AS latest_risk_level,
               lp.health_score AS latest_health_score, lm.model_name AS latest_model,
               lu.created_at AS last_upload_at, lu.status AS last_upload_status,
               (SELECT COUNT(*) FROM maintenance_record mr
                 WHERE mr.vehicle_id = v.vehicle_id
                   AND lower(COALESCE(mr.status, '')) IN ('scheduled', 'in_progress', 'open', 'pending')
               ) AS open_maintenance,
               (SELECT MIN(due) FROM (
                    SELECT mr.next_due_date AS due FROM maintenance_record mr
                     WHERE mr.vehicle_id = v.vehicle_id AND mr.next_due_date >= CURRENT_DATE
                       AND lower(COALESCE(mr.status, '')) <> 'cancelled'
                    UNION ALL
                    SELECT mr.maintenance_date::date FROM maintenance_record mr
                     WHERE mr.vehicle_id = v.vehicle_id AND mr.maintenance_date::date >= CURRENT_DATE
                       AND lower(COALESCE(mr.status, '')) IN ('scheduled', 'in_progress')
               ) d) AS next_maintenance_date,
               -- Read-only: most recent service on or before today that is not still planned or cancelled.
               (SELECT MAX(mr.maintenance_date)::date FROM maintenance_record mr
                 WHERE mr.vehicle_id = v.vehicle_id AND mr.maintenance_date::date <= CURRENT_DATE
                   AND lower(COALESCE(mr.status, ''))
                       NOT IN ('scheduled', 'in_progress', 'open', 'pending', 'cancelled')
               ) AS last_maintenance_date
        FROM vehicle v
        JOIN vehicle_type vt ON vt.vehicle_type_id = v.vehicle_type_id
        LEFT JOIN fleet f ON f.fleet_id = v.fleet_id
        LEFT JOIN vehicle_user_assignments a
               ON a.vehicle_id = v.vehicle_id AND a.assignment_type = 'OWNER_PRIMARY' AND a.status = 'APPROVED'
        LEFT JOIN users owner ON owner.user_id = a.user_id
        LEFT JOIN vehicle_owner_profiles op ON op.user_id = a.user_id
        LEFT JOIN LATERAL (
            SELECT p.* FROM prediction p WHERE p.vehicle_id = v.vehicle_id
            ORDER BY p.predicted_at DESC NULLS LAST, p.prediction_id DESC LIMIT 1
        ) lp ON TRUE
        LEFT JOIN ml_model lm ON lm.model_id = lp.model_id
        LEFT JOIN LATERAL (
            SELECT u.created_at, u.status FROM telemetry_upload u WHERE u.vehicle_id = v.vehicle_id
            ORDER BY u.created_at DESC LIMIT 1
        ) lu ON TRUE
        WHERE {condition}
        ORDER BY v.source_vehicle_id
    """), params).mappings().all()
    result = []
    for row in rows:
        item = dict(row)
        item["latest_risk_level_source"] = (None if item["latest_prediction_id"] is None
                                            else "stored" if item["latest_risk_level"] else "derived from risk_score")
        level = item["latest_risk_level"] or (classify_risk(float(item["latest_risk_score"]))
                                              if item["latest_risk_score"] is not None else None)
        item["latest_risk_level"] = level
        item["risk_label"] = RISK_LABELS.get(level, "Awaiting Telemetry Data")
        item["health_category"] = health_category(item["latest_health_score"])
        item["prediction_status"] = ("Awaiting Telemetry Data" if item["latest_prediction_id"] is None
                                     else RISK_LABELS[level])
        item["requires_maintenance"] = bool(level in ("HIGH", "CRITICAL") or item["open_maintenance"])
        item["maintenance_status"] = ("Open maintenance" if item["open_maintenance"]
                                      else "Inspection recommended" if level in ("HIGH", "CRITICAL")
                                      else "Up to date")
        result.append(item)
    return result


def counts_by_level(summaries: list[dict]) -> dict:
    counts = {"HEALTHY": 0, "MODERATE": 0, "HIGH": 0, "CRITICAL": 0, "AWAITING": 0}
    for s in summaries:
        counts[s["latest_risk_level"] or "AWAITING"] += 1
    return counts
