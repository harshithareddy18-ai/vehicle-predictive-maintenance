"""Telemetry CSV upload: validate + store (step 1), process + predict (step 2).

Files are written to UPLOAD_DIR (default <project>/storage/uploads), which is
outside every web-served directory and git-ignored. The stored name is
``<vehicle internal id>/<upload uuid>.csv``; the user-supplied filename is
kept only as metadata, so it cannot influence the path (no traversal).

Processing is idempotent and transactional:
  1. lock the upload row; a PROCESSED upload returns its existing prediction
  2. re-read the stored file, verify its SHA-256 and re-validate it
  3. reject rows already stored for this vehicle (same timestamp or record_id)
  4. stage rows in MongoDB telemetry_records with batch_status PENDING
  5. score every row with the existing model; build the assessment
  6. ONE PostgreSQL transaction: prediction + recommendations + alerts +
     upload status + audit entry
  7. publish the MongoDB rows (batch_status COMPLETE)
A failure before step 6 commits leaves no prediction and marks the upload
FAILED; it can be retried, and staged rows from the same upload are reused.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from fastapi import HTTPException
from pymongo.errors import PyMongoError
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.auth.security import AuthenticatedUser, audit
from backend.predictive_service import (
    DOMAIN_FEATURES, SUPPORTED_MODEL_TYPES, ModelUnavailableError, PredictionInputError,
    predict_batch,
)
from backend.services import notifications, predictions, risk
from backend.services.access import components_of
from backend.services.telemetry_validation import ValidationResult, validate_csv_bytes

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TELEMETRY_COLLECTION = "telemetry_records"
PREDICTION_EVENTS_COLLECTION = "prediction_events"
PUBLISHED = {"$or": [{"batch_status": "COMPLETE"}, {"batch_status": {"$exists": False}}]}


def upload_dir() -> Path:
    base = Path(os.getenv("VPM_UPLOAD_DIR") or PROJECT_ROOT / "storage" / "uploads")
    return base.expanduser().resolve()


def _stored_path(internal_vehicle_id: int, upload_id: str) -> Path:
    base = upload_dir()
    path = (base / str(int(internal_vehicle_id)) / f"{uuid.UUID(upload_id)}.csv").resolve()
    if base not in path.parents:  # defence in depth; inputs are already int/UUID
        raise HTTPException(status_code=400, detail="Invalid upload path.")
    return path


def safe_original_name(filename: str | None) -> str:
    name = Path((filename or "").replace("\\", "/")).name.strip()
    name = "".join(ch for ch in name if ch.isprintable())[:255]
    return name or "upload.csv"


def _namespaced_record_id(vehicle_id: str, record_id: str) -> str:
    """User record_ids are made unique per vehicle (telemetry_records.record_id is unique)."""
    if record_id.startswith("CSV-") or record_id.startswith(f"{vehicle_id}-") or \
            record_id.startswith(f"{vehicle_id}:"):
        return record_id
    return f"{vehicle_id}:{record_id}"


def _validate(db: Session, vehicle: dict, content: bytes, filename: str) -> ValidationResult:
    components = [c["component_id"] for c in components_of(db, vehicle["internal_id"])]
    result = validate_csv_bytes(content, filename=filename, domain=vehicle["domain"],
                                vehicle_id=vehicle["vehicle_id"], component_ids=components)
    for row in result.rows:
        row["record_id"] = _namespaced_record_id(vehicle["vehicle_id"], row["record_id"])
    return result


def _existing_duplicates(mongo, vehicle_id: str, rows: list[dict], upload_id: str | None) -> list[dict]:
    """Rows already stored (published) for this vehicle, by record_id or component+timestamp.

    Staged (PENDING) rows of this or other unfinished uploads are not
    duplicates: they never became visible telemetry.
    """
    if not rows:
        return []
    timestamps = [r["timestamp"].astimezone(timezone.utc).replace(tzinfo=None) for r in rows]
    query = {"$and": [
        {"vehicle_id": vehicle_id}, PUBLISHED,
        {"$or": [{"record_id": {"$in": [r["record_id"] for r in rows]}},
                 {"timestamp": {"$in": timestamps}}]},
    ]}
    if upload_id is not None:
        query["$and"].append({"upload_id": {"$ne": upload_id}})
    found = list(mongo[TELEMETRY_COLLECTION].find(
        query, {"record_id": 1, "component_id": 1, "timestamp": 1}).limit(5000))
    ids = {d.get("record_id") for d in found}
    keys = {(d.get("component_id"), d.get("timestamp").replace(tzinfo=None))
            for d in found if isinstance(d.get("timestamp"), datetime)}
    return [r for r, ts in zip(rows, timestamps)
            if r["record_id"] in ids or (r["component_id"], ts) in keys]


# ----------------------------------------------------------------- step 1

def create_upload(db: Session, mongo, user: AuthenticatedUser, vehicle: dict,
                  filename: str, content: bytes) -> dict:
    original = safe_original_name(filename)
    upload_id = str(uuid.uuid4())
    digest = hashlib.sha256(content).hexdigest()
    result = _validate(db, vehicle, content, original)

    if result.ok:
        previous = db.execute(text("""
            SELECT upload_id FROM telemetry_upload
            WHERE vehicle_id = :vid AND sha256 = :sha AND status = 'PROCESSED' LIMIT 1
        """), {"vid": vehicle["internal_id"], "sha": digest}).scalar_one_or_none()
        if previous:
            result.error(None, f"This exact file was already processed for this vehicle (upload {previous}).")
    if result.ok:
        try:
            dupes = _existing_duplicates(mongo, vehicle["vehicle_id"], result.rows, None)
        except PyMongoError:
            dupes = []
            result.warnings.append("Telemetry storage is unavailable, so the duplicate check against "
                                   "previously stored readings will run again when processing.")
        if dupes:
            result.duplicate_rows += len(dupes)
            sample = ", ".join(sorted({r["original_timestamp"] for r in dupes})[:5])
            result.error(None, f"{len(dupes)} row(s) duplicate telemetry already stored for this "
                               f"vehicle (e.g. timestamps {sample}).")

    status = "VALIDATED" if result.ok else "REJECTED"
    stored_name = f"{int(vehicle['internal_id'])}/{upload_id}.csv"
    path = _stored_path(vehicle["internal_id"], upload_id)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Only well-formed, size-checked text files are kept; rejected uploads are
    # recorded (metadata + errors) but their content is not stored.
    if status == "VALIDATED":
        path.write_bytes(content)
        os.chmod(path, 0o600)

    db.execute(text("""
        INSERT INTO telemetry_upload (upload_id, vehicle_id, uploaded_by, original_filename,
            stored_filename, file_size_bytes, sha256, domain, total_rows, valid_rows,
            status, validation_errors)
        VALUES (:id, :vid, :uid, :orig, :stored, :size, :sha, :domain, :total, :valid,
                :status, CAST(:errors AS JSONB))
    """), {"id": upload_id, "vid": vehicle["internal_id"], "uid": user.user_id,
           "orig": original, "stored": stored_name if status == "VALIDATED" else "",
           "size": len(content), "sha": digest, "domain": vehicle["domain"],
           "total": result.total_rows, "valid": result.valid_rows, "status": status,
           "errors": json.dumps(result.errors[:100])})
    audit(db, "telemetry_upload_" + status.lower(), actor_id=user.user_id,
          entity_type="telemetry_upload", entity_id=upload_id,
          details={"vehicle_id": vehicle["vehicle_id"], "rows": result.total_rows})
    db.commit()
    return {"upload_id": upload_id, "status": status, "original_filename": original,
            "file_size_bytes": len(content), **result.as_dict()}


# ----------------------------------------------------------------- step 2

def _upload_row(db: Session, vehicle: dict, upload_id: str, lock: bool = False) -> dict:
    try:
        upload_id = str(uuid.UUID(upload_id))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=404, detail="Upload not found.") from None
    row = db.execute(text(f"""
        SELECT * FROM telemetry_upload WHERE upload_id = :id AND vehicle_id = :vid
        {'FOR UPDATE' if lock else ''}
    """), {"id": upload_id, "vid": vehicle["internal_id"]}).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Upload not found.")
    return dict(row)


def get_upload(db: Session, vehicle: dict, upload_id: str) -> dict:
    row = _upload_row(db, vehicle, upload_id)
    row["prediction_id"] = db.execute(text("SELECT prediction_id FROM prediction WHERE upload_id = :id"),
                                      {"id": row["upload_id"]}).scalar_one_or_none()
    row.pop("stored_filename", None)  # never expose server paths
    return row


def list_uploads(db: Session, internal_vehicle_id: int | None = None, limit: int = 200) -> list[dict]:
    where = "WHERE u.vehicle_id = :vid" if internal_vehicle_id is not None else ""
    rows = db.execute(text(f"""
        SELECT u.upload_id, v.source_vehicle_id AS vehicle_id, u.original_filename,
               u.file_size_bytes, u.domain, u.total_rows, u.valid_rows, u.status,
               jsonb_array_length(u.validation_errors) AS error_count, u.model_type,
               u.created_at, u.processed_at, uploader.email AS uploaded_by_email,
               p.prediction_id, p.risk_level, p.risk_score, p.health_score
        FROM telemetry_upload u
        JOIN vehicle v ON v.vehicle_id = u.vehicle_id
        JOIN users uploader ON uploader.user_id = u.uploaded_by
        LEFT JOIN prediction p ON p.upload_id = u.upload_id
        {where}
        ORDER BY u.created_at DESC LIMIT :limit
    """), {"vid": internal_vehicle_id, "limit": limit}).mappings().all()
    return [dict(r) for r in rows]


def _mark_failed(db: Session, upload_id: str, message: str) -> None:
    try:
        db.execute(text("""
            UPDATE telemetry_upload SET status = 'FAILED', error_message = :msg
            WHERE upload_id = :id AND status <> 'PROCESSED'
        """), {"id": upload_id, "msg": message[:500]})
        db.commit()
    except Exception:  # pragma: no cover - best effort status update
        db.rollback()
        logger.exception("Could not mark upload %s as FAILED", upload_id)


def process_upload(db: Session, mongo, user: AuthenticatedUser, vehicle: dict,
                   upload_id: str, model_type: str) -> dict:
    if model_type not in SUPPORTED_MODEL_TYPES:
        raise HTTPException(status_code=422, detail=f"model_type must be one of {list(SUPPORTED_MODEL_TYPES)}.")
    # Serialise processing per vehicle (concurrent uploads of overlapping
    # telemetry cannot both pass the duplicate check), then lock the upload.
    db.execute(text("SELECT vehicle_id FROM vehicle WHERE vehicle_id = :id FOR UPDATE"),
               {"id": vehicle["internal_id"]})
    upload = _upload_row(db, vehicle, upload_id, lock=True)
    upload_id = str(upload["upload_id"])

    if upload["status"] == "PROCESSED":
        prediction_id = db.execute(text("SELECT prediction_id FROM prediction WHERE upload_id = :id"),
                                   {"id": upload_id}).scalar_one()
        db.rollback()
        return {"upload_id": upload_id, "status": "PROCESSED", "idempotent_replay": True,
                "prediction": predictions.detail(db, prediction_id, vehicle["internal_id"])}
    if upload["status"] == "REJECTED":
        db.rollback()
        raise HTTPException(status_code=409, detail="This upload failed validation and cannot be processed. "
                                                    "Fix the file and upload it again.")

    path = _stored_path(vehicle["internal_id"], upload_id)
    if not path.is_file():
        db.rollback()
        _mark_failed(db, upload_id, "Stored upload file is missing.")
        raise HTTPException(status_code=410, detail="The stored upload file is missing; upload the CSV again.")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != upload["sha256"].strip():
        db.rollback()
        _mark_failed(db, upload_id, "Stored file checksum mismatch.")
        raise HTTPException(status_code=409, detail="The stored upload file changed; upload the CSV again.")

    result = _validate(db, vehicle, content, upload["original_filename"])
    if not result.ok:
        db.rollback()
        _mark_failed(db, upload_id, "Re-validation failed.")
        raise HTTPException(status_code=422, detail={"message": "The stored file no longer passes validation.",
                                                     "errors": result.errors[:20]})
    try:
        dupes = _existing_duplicates(mongo, vehicle["vehicle_id"], result.rows, upload_id)
    except PyMongoError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Telemetry storage (MongoDB) is unavailable; "
                                                    "nothing was processed. Try again later.") from None
    if dupes:
        db.rollback()
        _mark_failed(db, upload_id, f"{len(dupes)} rows duplicate stored telemetry.")
        raise HTTPException(status_code=409, detail=f"{len(dupes)} row(s) duplicate telemetry already "
                                                    "stored for this vehicle; nothing was processed.")

    collection = mongo[TELEMETRY_COLLECTION]
    now = datetime.now(timezone.utc)
    documents = [{
        "_id": row["record_id"], "record_id": row["record_id"],
        "vehicle_id": vehicle["vehicle_id"], "component_id": row["component_id"],
        "timestamp": row["timestamp"].astimezone(timezone.utc).replace(tzinfo=None),
        "original_timestamp": row["original_timestamp"],
        "domain": vehicle["domain"], "sensor_data": row["sensor_data"],
        "source_type": "REAL_CSV_UPLOAD", "upload_id": upload_id, "uploaded_by": user.user_id,
        "original_filename": upload["original_filename"], "created_at": now,
        "validation_status": "VALID", "batch_status": "PENDING",
    } for row in result.rows]
    try:
        # Leftover PENDING rows with the same ids come from an earlier failed
        # attempt (this or another upload of this vehicle; processing is
        # serialised by the vehicle lock), so they are safe to replace.
        collection.delete_many({"_id": {"$in": [d["_id"] for d in documents]},
                                "vehicle_id": vehicle["vehicle_id"], "batch_status": "PENDING"})
        new_docs = documents
        if new_docs:
            collection.insert_many(new_docs, ordered=False)
    except PyMongoError:
        db.rollback()
        logger.exception("Staging telemetry for upload %s failed", upload_id)
        raise HTTPException(status_code=503, detail="Telemetry could not be stored (MongoDB error); "
                                                    "nothing was processed. Retrying is safe.") from None

    try:
        scored = predict_batch(vehicle["domain"], model_type, [r["sensor_data"] for r in result.rows])
        frame = pd.DataFrame([r["sensor_data"] for r in result.rows])
        assessment = risk.assess(vehicle["domain"], pd.Series([r["timestamp"] for r in result.rows]),
                                 frame, scored["probabilities"], scored["predictions"])
        latest_row = max(result.rows, key=lambda r: r["timestamp"])
        components = {c["component_id"]: c for c in components_of(db, vehicle["internal_id"])}
        component = components.get(latest_row["component_id"])
        model_id = predictions.model_id_for(db, scored["model_name"])
        if model_id is None:
            raise ModelUnavailableError(f"Model '{scored['model_name']}' is not registered in ml_model.")
        assessment.update({"model_name": scored["model_name"], "upload_id": upload_id,
                           "component_id": latest_row["component_id"]})
        prediction_id = predictions.insert_prediction(
            db, vehicle=vehicle, model_id=model_id, risk_score=assessment["risk_score"],
            predicted_failure=1 if assessment["failure_predicted_rows_in_window"] else 0,
            risk_level=assessment["risk_level"], health_score=assessment["health_score"],
            assessment=assessment, requested_by=user.user_id,
            component_internal_id=component["internal_id"] if component else None,
            upload_id=upload_id, predicted_at=now)
        recs = risk.recommendations(assessment["risk_level"],
                                    component["component_name"] if component else None,
                                    assessment["sensor_indicators"])
        predictions.insert_recommendations(db, prediction_id, recs)
        alerts = notifications.create_risk_alerts(
            db, vehicle=vehicle, prediction_id=prediction_id, risk_level=assessment["risk_level"],
            risk_score=assessment["risk_score"],
            reason=f"{assessment['failure_predicted_rows_in_window']} of {assessment['window_rows']} "
                   f"readings in the last 24 h of the upload were classified as pre-failure.",
            recommended_action=recs[0]["action"],
            component_internal_id=component["internal_id"] if component else None)
        db.execute(text("""
            UPDATE telemetry_upload SET status = 'PROCESSED', processed_at = :now,
                   model_type = :mt, error_message = NULL
            WHERE upload_id = :id
        """), {"now": now, "mt": model_type, "id": upload_id})
        audit(db, "telemetry_upload_processed", actor_id=user.user_id,
              entity_type="prediction", entity_id=prediction_id,
              details={"vehicle_id": vehicle["vehicle_id"], "upload_id": upload_id,
                       "risk_level": assessment["risk_level"], "alerts_created": alerts})
        db.commit()
    except (PredictionInputError, ModelUnavailableError) as error:
        db.rollback()
        _mark_failed(db, upload_id, str(error))
        raise HTTPException(status_code=503 if isinstance(error, ModelUnavailableError) else 422,
                            detail=str(error)) from None
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Processing upload %s failed", upload_id)
        _mark_failed(db, upload_id, "Unexpected processing error.")
        raise HTTPException(status_code=500, detail="Processing failed; no prediction was stored. "
                                                    "Retrying is safe.") from None

    published = True
    try:
        collection.update_many({"upload_id": upload_id}, {"$set": {"batch_status": "COMPLETE"}})
        mongo[PREDICTION_EVENTS_COLLECTION].insert_one({
            "prediction_id": prediction_id, "vehicle_id": vehicle["vehicle_id"],
            "upload_id": upload_id, "model_name": scored["model_name"],
            "risk_score": assessment["risk_score"], "risk_level": assessment["risk_level"],
            "requested_by": user.user_id, "prediction_timestamp": now,
            "source": "telemetry_upload",
        })
    except PyMongoError:
        published = False
        logger.exception("Prediction %s stored, but publishing MongoDB rows failed", prediction_id)

    return {"upload_id": upload_id, "status": "PROCESSED", "idempotent_replay": False,
            "alerts_created": alerts, "telemetry_published": published,
            "prediction": predictions.detail(db, prediction_id, vehicle["internal_id"])}


def telemetry_series(mongo, vehicle: dict, limit: int = 500) -> list[dict]:
    """Published telemetry for charts (latest first). Raises PyMongoError if down."""
    cursor = mongo[TELEMETRY_COLLECTION].find(
        {"$and": [{"vehicle_id": vehicle["vehicle_id"]}, PUBLISHED]},
        {"_id": 0, "timestamp": 1, "component_id": 1, "sensor_data": 1, "source_type": 1, "upload_id": 1},
    ).sort("timestamp", -1).limit(max(1, min(limit, 2000)))
    features = DOMAIN_FEATURES.get(vehicle["domain"], [])
    out = []
    for doc in cursor:
        readings = doc.get("sensor_data") or {}
        out.append({"timestamp": doc.get("timestamp"), "component_id": doc.get("component_id"),
                    "source_type": doc.get("source_type", "DATASET_IMPORT"),
                    "upload_id": doc.get("upload_id"),
                    **{f: readings.get(f) for f in features}})
    return out
