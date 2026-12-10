"""Fleet Manager routes: overview of the fleets an Admin assigned to them."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.auth.security import AuthenticatedUser, require_fleet_manager
from backend.database.postgresql import get_db
from backend.routes.vehicles import filtered_summaries
from backend.services import notifications, predictions
from backend.services.access import CATEGORY_LABELS, domain_of

router = APIRouter(prefix="/fleet", tags=["fleet manager"])

UPCOMING_DAYS = 30


def assigned_fleets(db: Session, user_id: int) -> list[dict]:
    return [dict(r) for r in db.execute(text("""
        SELECT f.fleet_id, f.name, f.description, f.is_active,
               (SELECT COUNT(*) FROM vehicle v WHERE v.fleet_id = f.fleet_id) AS vehicle_count
        FROM fleet_manager_assignment fma JOIN fleet f ON f.fleet_id = fma.fleet_id
        WHERE fma.user_id = :uid AND f.is_active ORDER BY f.name
    """), {"uid": user_id}).mappings()]


@router.get("/fleets", summary="Fleets assigned to me")
def my_fleets(user: AuthenticatedUser = Depends(require_fleet_manager), db: Session = Depends(get_db)):
    return {"fleets": assigned_fleets(db, user.user_id)}


@router.get("/overview", summary="Fleet dashboard cards and chart data")
def overview(fleet_id: int | None = None, user: AuthenticatedUser = Depends(require_fleet_manager),
             db: Session = Depends(get_db)):
    vehicles = filtered_summaries(db, user, fleet_id=fleet_id)
    counts = predictions.counts_by_level(vehicles)
    horizon = date.today() + timedelta(days=UPCOMING_DAYS)
    upcoming = sorted((v for v in vehicles if v["next_maintenance_date"] and v["next_maintenance_date"] <= horizon),
                      key=lambda v: v["next_maintenance_date"])
    by_category = Counter(CATEGORY_LABELS.get(domain_of(v["vehicle_type"]), v["vehicle_type"]) for v in vehicles)
    by_health = Counter(v["health_category"] or "UNKNOWN" for v in vehicles)
    risk_by_category: dict[str, Counter] = {}
    for v in vehicles:
        label = CATEGORY_LABELS.get(domain_of(v["vehicle_type"]), v["vehicle_type"])
        risk_by_category.setdefault(label, Counter())[v["latest_risk_level"] or "AWAITING"] += 1
    scored = [float(v["latest_health_score"]) for v in vehicles if v["latest_health_score"] is not None]
    return {
        "fleets": assigned_fleets(db, user.user_id),
        "cards": {
            "total_vehicles": len(vehicles),
            "healthy": counts["HEALTHY"], "moderate": counts["MODERATE"],
            "high": counts["HIGH"], "critical": counts["CRITICAL"],
            "awaiting_telemetry": counts["AWAITING"],
            "upcoming_maintenance": len(upcoming),
            "average_health_score": round(sum(scored) / len(scored), 1) if scored else None,
            "unread_notifications": notifications.unread_count(db, user),
        },
        "charts": {
            "vehicles_by_category": dict(by_category),
            "vehicles_by_risk_level": counts,
            "vehicles_by_health_category": dict(by_health),
            "risk_by_category": {k: dict(c) for k, c in risk_by_category.items()},
        },
        "upcoming_maintenance": [{k: v[k] for k in ("vehicle_id", "registration_no", "next_maintenance_date",
                                                    "maintenance_status")} for v in upcoming],
        "upcoming_window_days": UPCOMING_DAYS,
    }


@router.get("/vehicles", summary="Fleet vehicles with filters")
def fleet_vehicles(category: str | None = None, risk_level: str | None = None, health: str | None = None,
                   maintenance: str | None = Query(None, pattern="^(required|up_to_date|upcoming)$"),
                   fleet_id: int | None = None, search: str | None = Query(None, max_length=60),
                   user: AuthenticatedUser = Depends(require_fleet_manager), db: Session = Depends(get_db)):
    rows = filtered_summaries(db, user, category=category, risk_level=risk_level, health=health,
                              maintenance=maintenance, fleet_id=fleet_id, search=search)
    return {"total": len(rows), "vehicles": rows}


@router.get("/predictions", summary="Recent predictions for vehicles in my fleets")
def fleet_predictions(fleet_id: int | None = None, limit: int = Query(200, ge=1, le=1000),
                      user: AuthenticatedUser = Depends(require_fleet_manager), db: Session = Depends(get_db)):
    from backend.services.access import scope_condition

    condition, params = scope_condition(user)
    fleet_clause = "AND v.fleet_id = :fleet_filter" if fleet_id is not None else ""
    rows = db.execute(text(f"""
        SELECT p.prediction_id, p.predicted_at, v.source_vehicle_id AS vehicle_id, v.registration_no,
               vt.name AS vehicle_type, f.name AS fleet_name, m.model_name, p.risk_score, p.risk_level,
               p.health_score, p.upload_id
        FROM prediction p
        JOIN vehicle v ON v.vehicle_id = p.vehicle_id
        JOIN vehicle_type vt ON vt.vehicle_type_id = v.vehicle_type_id
        LEFT JOIN fleet f ON f.fleet_id = v.fleet_id
        JOIN ml_model m ON m.model_id = p.model_id
        WHERE ({condition}) {fleet_clause}
        ORDER BY p.predicted_at DESC NULLS LAST, p.prediction_id DESC
        LIMIT :limit
    """), {**params, "fleet_filter": fleet_id, "limit": limit}).mappings().all()
    items = [predictions.enrich(r) for r in rows]
    return {"total": len(items), "predictions": items}
