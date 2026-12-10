"""Vehicle routes shared by every role, always limited to the caller's scope.

Admin sees every vehicle, a Fleet Manager the vehicles of their assigned
fleets, a Vehicle Owner only their own vehicles (see services/access.py).
Out-of-scope vehicles return 404.
"""

from __future__ import annotations

from datetime import datetime, time, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pymongo.errors import PyMongoError
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.auth.security import AuthenticatedUser, audit, require_any_role
from backend.database.mongodb import get_mongo_db
from backend.database.postgresql import get_db
from backend.predictive_service import DOMAIN_FEATURES
from backend.routes.schemas import MaintenanceCreateRequest, ProcessUploadRequest, VehicleUpdateRequest
from backend.services import predictions, risk, uploads
from backend.services.access import CATEGORY_LABELS, components_of, get_accessible_vehicle, scope_condition
from backend.services.telemetry_validation import max_upload_bytes, sample_csv, template_csv

router = APIRouter(tags=["vehicles"])

CATEGORY_TO_TYPE = {"aircraft": "Aircraft", "truck": "Truck", "ev": "Electric Vehicle"}


def filtered_summaries(db: Session, user: AuthenticatedUser, *, category: str | None = None,
                       risk_level: str | None = None, health: str | None = None,
                       maintenance: str | None = None, fleet_id: int | None = None,
                       search: str | None = None) -> list[dict]:
    condition, params = scope_condition(user)
    clauses = [f"({condition})"]
    if category:
        if category not in CATEGORY_TO_TYPE:
            raise HTTPException(status_code=422, detail="category must be aircraft, truck or ev.")
        clauses.append("vt.name = :category_name")
        params["category_name"] = CATEGORY_TO_TYPE[category]
    if fleet_id is not None:
        clauses.append("v.fleet_id = :fleet_filter")
        params["fleet_filter"] = fleet_id
    if search:
        clauses.append("(v.source_vehicle_id ILIKE :q OR v.registration_no ILIKE :q "
                       "OR v.make ILIKE :q OR v.model_name ILIKE :q)")
        params["q"] = f"%{search.strip()[:60]}%"
    rows = predictions.vehicle_summaries(db, " AND ".join(clauses), params)
    if risk_level:
        wanted = risk_level.upper()
        rows = [r for r in rows if (r["latest_risk_level"] or "AWAITING") == wanted]
    if health:
        wanted = health.upper()
        rows = [r for r in rows if (r["health_category"] or "UNKNOWN") == wanted]
    if maintenance == "required":
        rows = [r for r in rows if r["requires_maintenance"]]
    elif maintenance == "up_to_date":
        rows = [r for r in rows if not r["requires_maintenance"]]
    elif maintenance == "upcoming":
        rows = [r for r in rows if r["next_maintenance_date"] is not None]
    return rows


@router.get("/vehicles", summary="Vehicles in the caller's scope, with filters")
def list_vehicles(category: str | None = Query(None, description="aircraft | truck | ev"),
                  risk_level: str | None = Query(None, description="HEALTHY | MODERATE | HIGH | CRITICAL | AWAITING"),
                  health: str | None = Query(None, description="GOOD | FAIR | POOR | CRITICAL | UNKNOWN"),
                  maintenance: str | None = Query(None, pattern="^(required|up_to_date|upcoming)$"),
                  fleet_id: int | None = None, search: str | None = Query(None, max_length=60),
                  user: AuthenticatedUser = Depends(require_any_role), db: Session = Depends(get_db)):
    rows = filtered_summaries(db, user, category=category, risk_level=risk_level, health=health,
                              maintenance=maintenance, fleet_id=fleet_id, search=search)
    return {"total": len(rows), "counts": predictions.counts_by_level(rows), "vehicles": rows}


def _summary_for(db: Session, vehicle: dict) -> dict:
    rows = predictions.vehicle_summaries(db, "v.vehicle_id = :one", {"one": vehicle["internal_id"]})
    return rows[0]


@router.get("/vehicles/{vehicle_id}", summary="Vehicle detail with latest assessment")
def vehicle_detail(vehicle_id: str, user: AuthenticatedUser = Depends(require_any_role),
                   db: Session = Depends(get_db)):
    vehicle = get_accessible_vehicle(db, user, vehicle_id)
    summary = _summary_for(db, vehicle)
    latest = (predictions.detail(db, summary["latest_prediction_id"], vehicle["internal_id"])
              if summary["latest_prediction_id"] else None)
    return {**summary, "category": vehicle["category"], "domain": vehicle["domain"],
            "components": components_of(db, vehicle["internal_id"]),
            "latest_prediction": latest,
            "required_csv_columns": ["timestamp", *DOMAIN_FEATURES[vehicle["domain"]]]}


@router.patch("/vehicles/{vehicle_id}", summary="Update vehicle details or operating status")
def update_vehicle(vehicle_id: str, payload: VehicleUpdateRequest,
                   user: AuthenticatedUser = Depends(require_any_role), db: Session = Depends(get_db)):
    vehicle = get_accessible_vehicle(db, user, vehicle_id, for_update=True)
    changes = {k: v for k, v in {"operating_status": payload.operating_status, "make": payload.manufacturer,
                                 "model_name": payload.model_name,
                                 "manufacturing_year": payload.manufacturing_year}.items() if v is not None}
    if not changes:
        raise HTTPException(status_code=422, detail="Nothing to update.")
    assignments = ", ".join(f"{column} = :{column}" for column in changes)
    db.execute(text(f"UPDATE vehicle SET {assignments} WHERE vehicle_id = :id"),
               {**changes, "id": vehicle["internal_id"]})
    audit(db, "vehicle_updated", actor_id=user.user_id, entity_type="vehicle",
          entity_id=vehicle["vehicle_id"], details=changes)
    db.commit()
    return _summary_for(db, vehicle)


@router.get("/vehicles/{vehicle_id}/predictions", summary="Prediction history (newest first)")
def prediction_history(vehicle_id: str, user: AuthenticatedUser = Depends(require_any_role),
                       db: Session = Depends(get_db)):
    vehicle = get_accessible_vehicle(db, user, vehicle_id)
    items = predictions.history(db, vehicle["internal_id"])
    for current, previous in zip(items, items[1:] + [None]):
        if previous is None:
            current["change_from_previous"] = None
            continue
        current["change_from_previous"] = {
            "previous_prediction_id": previous["prediction_id"],
            "risk_score_delta": round(float(current["risk_score"]) - float(previous["risk_score"]), 4),
            "health_score_delta": (round(float(current["health_score"]) - float(previous["health_score"]), 1)
                                   if current["health_score"] is not None and previous["health_score"] is not None
                                   else None),
            "risk_level_changed": current["risk_level"] != previous["risk_level"],
            "previous_risk_level": previous["risk_level"],
        }
    return {"vehicle_id": vehicle["vehicle_id"], "total": len(items), "predictions": items}


@router.get("/vehicles/{vehicle_id}/predictions/{prediction_id}", summary="One prediction with its assessment")
def prediction_detail(vehicle_id: str, prediction_id: int, user: AuthenticatedUser = Depends(require_any_role),
                      db: Session = Depends(get_db)):
    vehicle = get_accessible_vehicle(db, user, vehicle_id)
    item = predictions.detail(db, prediction_id, vehicle["internal_id"])
    if item is None:
        raise HTTPException(status_code=404, detail="Prediction not found for this vehicle.")
    return item


@router.get("/vehicles/{vehicle_id}/telemetry", summary="Stored telemetry readings for charts")
def vehicle_telemetry(vehicle_id: str, limit: int = Query(300, ge=1, le=2000),
                      user: AuthenticatedUser = Depends(require_any_role), db: Session = Depends(get_db),
                      mongo=Depends(get_mongo_db)):
    vehicle = get_accessible_vehicle(db, user, vehicle_id)
    try:
        rows = uploads.telemetry_series(mongo, vehicle, limit)
    except PyMongoError:
        raise HTTPException(status_code=503, detail="Telemetry storage (MongoDB) is unavailable.") from None
    return {"vehicle_id": vehicle["vehicle_id"], "features": DOMAIN_FEATURES[vehicle["domain"]],
            "feature_labels": {f: risk.FEATURE_LABELS.get(f, f) for f in DOMAIN_FEATURES[vehicle["domain"]]},
            "total": len(rows), "readings": rows}


# ------------------------------------------------------------------ maintenance

def maintenance_rows(db: Session, internal_vehicle_id: int) -> list[dict]:
    return [dict(r) for r in db.execute(text("""
        SELECT mr.maintenance_id, mr.maintenance_date, mr.maintenance_type, mr.description,
               mr.status, mr.cost, mr.currency, mr.next_due_date, mr.created_at,
               c.source_component_id AS component_id, c.component_name,
               creator.email AS created_by_email,
               CASE WHEN mr.source_maintenance_id IS NOT NULL THEN 'dataset import' ELSE 'user entry' END AS source
        FROM maintenance_record mr
        JOIN component c ON c.component_id = mr.component_id
        LEFT JOIN users creator ON creator.user_id = mr.created_by
        WHERE mr.vehicle_id = :vid
        ORDER BY mr.maintenance_date DESC, mr.maintenance_id DESC
    """), {"vid": internal_vehicle_id}).mappings()]


@router.get("/vehicles/{vehicle_id}/maintenance", summary="Maintenance history")
def list_maintenance(vehicle_id: str, user: AuthenticatedUser = Depends(require_any_role),
                     db: Session = Depends(get_db)):
    vehicle = get_accessible_vehicle(db, user, vehicle_id)
    rows = maintenance_rows(db, vehicle["internal_id"])
    return {"vehicle_id": vehicle["vehicle_id"], "total": len(rows), "records": rows}


@router.post("/vehicles/{vehicle_id}/maintenance", status_code=201, summary="Record maintenance")
def create_maintenance(vehicle_id: str, payload: MaintenanceCreateRequest,
                       user: AuthenticatedUser = Depends(require_any_role), db: Session = Depends(get_db)):
    vehicle = get_accessible_vehicle(db, user, vehicle_id)
    components = components_of(db, vehicle["internal_id"])
    if not components:
        raise HTTPException(status_code=409, detail="This vehicle has no component to record maintenance against.")
    component = (next((c for c in components if c["component_id"] == payload.component_id), None)
                 if payload.component_id else components[0])
    if component is None:
        raise HTTPException(status_code=422, detail="component_id does not belong to this vehicle.")
    if (payload.cost is None) != (payload.currency is None):
        raise HTTPException(status_code=422, detail="Give both cost and currency, or neither.")
    if payload.next_due_date and payload.next_due_date < payload.maintenance_date:
        raise HTTPException(status_code=422, detail="next_due_date cannot be before the maintenance date.")
    maintenance_id = db.execute(text("""
        INSERT INTO maintenance_record (vehicle_id, component_id, maintenance_date, maintenance_type,
                                        description, status, cost, currency, next_due_date, created_by)
        VALUES (:vid, :cid, :date, :mtype, :desc, :status, :cost, :currency, :next_due, :by)
        RETURNING maintenance_id
    """), {"vid": vehicle["internal_id"], "cid": component["internal_id"],
           "date": datetime.combine(payload.maintenance_date, time.min), "mtype": payload.maintenance_type,
           "desc": payload.description, "status": payload.status, "cost": payload.cost,
           "currency": payload.currency, "next_due": payload.next_due_date, "by": user.user_id}).scalar_one()
    audit(db, "maintenance_recorded", actor_id=user.user_id, entity_type="maintenance_record",
          entity_id=maintenance_id, details={"vehicle_id": vehicle["vehicle_id"], "status": payload.status})
    db.commit()
    return next(r for r in maintenance_rows(db, vehicle["internal_id"]) if r["maintenance_id"] == maintenance_id)


@router.get("/vehicles/{vehicle_id}/passport", summary="Maintenance passport (full service record)")
def maintenance_passport(vehicle_id: str, user: AuthenticatedUser = Depends(require_any_role),
                         db: Session = Depends(get_db)):
    vehicle = get_accessible_vehicle(db, user, vehicle_id)
    summary = _summary_for(db, vehicle)
    records = maintenance_rows(db, vehicle["internal_id"])
    failures = [dict(r) for r in db.execute(text("""
        SELECT f.failure_timestamp, f.failure_type, f.severity, f.source,
               c.source_component_id AS component_id
        FROM failure_record f JOIN component c ON c.component_id = f.component_id
        WHERE f.vehicle_id = :vid ORDER BY f.failure_timestamp DESC
    """), {"vid": vehicle["internal_id"]}).mappings()]
    costed = [r for r in records if r["cost"] is not None]
    totals: dict[str, float] = {}
    for r in costed:
        totals[r["currency"]] = round(totals.get(r["currency"], 0.0) + float(r["cost"]), 2)
    history = predictions.history(db, vehicle["internal_id"], limit=20)
    return {
        "generated_at": datetime.now(timezone.utc),
        "vehicle": {k: summary[k] for k in ("vehicle_id", "registration_no", "make", "model_name",
                                            "manufacturing_year", "vehicle_type", "fleet_name",
                                            "operating_status", "registered_at", "owner_name", "owner_email")},
        "category": vehicle["category"],
        "components": components_of(db, vehicle["internal_id"]),
        "current_condition": {k: summary[k] for k in ("prediction_status", "latest_risk_score",
                                                      "latest_health_score", "health_category",
                                                      "latest_prediction_at", "maintenance_status",
                                                      "next_maintenance_date")},
        "maintenance_records": records,
        "maintenance_cost": {
            "records_with_cost": len(costed), "records_without_cost": len(records) - len(costed),
            "totals_by_currency": totals,
            "note": "Totals include only records where a cost was entered; no prices are estimated.",
        },
        "failure_records": failures,
        "recent_predictions": history,
    }


# ------------------------------------------------------------------ uploads

@router.get("/vehicles/{vehicle_id}/uploads", summary="Telemetry uploads for this vehicle")
def vehicle_uploads(vehicle_id: str, user: AuthenticatedUser = Depends(require_any_role),
                    db: Session = Depends(get_db)):
    vehicle = get_accessible_vehicle(db, user, vehicle_id)
    rows = uploads.list_uploads(db, vehicle["internal_id"])
    return {"vehicle_id": vehicle["vehicle_id"], "total": len(rows), "uploads": rows}


@router.post("/vehicles/{vehicle_id}/uploads", status_code=201,
             summary="Step 1: upload a telemetry CSV; it is validated and previewed, not yet scored")
async def upload_telemetry(vehicle_id: str, file: UploadFile = File(...),
                           user: AuthenticatedUser = Depends(require_any_role),
                           db: Session = Depends(get_db), mongo=Depends(get_mongo_db)):
    vehicle = get_accessible_vehicle(db, user, vehicle_id)
    limit = max_upload_bytes()
    content = await file.read(limit + 1)  # never read more than limit + 1 bytes
    await file.close()
    if len(content) > limit:
        raise HTTPException(status_code=413, detail=f"The file exceeds the {limit // (1024 * 1024)} MiB upload limit.")
    return uploads.create_upload(db, mongo, user, vehicle, file.filename or "", content)


@router.get("/vehicles/{vehicle_id}/uploads/{upload_id}", summary="Upload status and validation errors")
def upload_status(vehicle_id: str, upload_id: str, user: AuthenticatedUser = Depends(require_any_role),
                  db: Session = Depends(get_db)):
    vehicle = get_accessible_vehicle(db, user, vehicle_id)
    return uploads.get_upload(db, vehicle, upload_id)


@router.post("/vehicles/{vehicle_id}/uploads/{upload_id}/process",
             summary="Step 2: score a validated upload with an existing model and store the prediction")
def process_upload(vehicle_id: str, upload_id: str, payload: ProcessUploadRequest | None = None,
                   user: AuthenticatedUser = Depends(require_any_role),
                   db: Session = Depends(get_db), mongo=Depends(get_mongo_db)):
    vehicle = get_accessible_vehicle(db, user, vehicle_id)
    model_type = (payload or ProcessUploadRequest()).model_type
    return uploads.process_upload(db, mongo, user, vehicle, upload_id, model_type)


# ------------------------------------------------------------------ templates

def _csv(content: str, filename: str) -> Response:
    return Response(content=content, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/telemetry/categories", summary="Required CSV columns per vehicle category")
def telemetry_categories(user: AuthenticatedUser = Depends(require_any_role)):
    return {d: {"label": CATEGORY_LABELS[d], "required_columns": ["timestamp", *features],
                "optional_columns": ["record_id", "vehicle_id", "component_id", "sensor_domain"],
                "feature_labels": {f: risk.FEATURE_LABELS.get(f, f) for f in features},
                "max_upload_bytes": max_upload_bytes()}
            for d, features in DOMAIN_FEATURES.items()}


@router.get("/telemetry/templates/{category}", summary="Empty CSV template (header only)")
def telemetry_template(category: str, user: AuthenticatedUser = Depends(require_any_role)):
    if category not in DOMAIN_FEATURES:
        raise HTTPException(status_code=404, detail="Unknown category.")
    return _csv(template_csv(category), f"{category}_telemetry_template.csv")


@router.get("/telemetry/samples/{category}", summary="Small sample CSV built from the training datasets")
def telemetry_sample(category: str, scenario: str = Query("normal", pattern="^(normal|failure)$"),
                     user: AuthenticatedUser = Depends(require_any_role)):
    if category not in DOMAIN_FEATURES:
        raise HTTPException(status_code=404, detail="Unknown category.")
    return _csv(sample_csv(category, scenario), f"{category}_telemetry_sample_{scenario}.csv")
