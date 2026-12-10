"""Vehicle Owner routes: overview and vehicle registration.

Every other owner action (uploads, predictions, maintenance, passport) uses
the shared /vehicles/{vehicle_id} routes, which enforce ownership.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.auth.security import AuthenticatedUser, audit, require_active_owner
from backend.database.postgresql import get_db
from backend.routes.schemas import VehicleRegistrationRequest
from backend.routes.vehicles import CATEGORY_TO_TYPE, filtered_summaries
from backend.services import notifications, predictions
from backend.services.access import SOURCE_ID_PREFIX, get_accessible_vehicle

router = APIRouter(prefix="/owner", tags=["vehicle owner"])

DEFAULT_COMPONENT = {"aircraft": "Turbofan", "truck": "Heavy Truck", "ev": "Electric Vehicle"}


@router.get("/overview", summary="Owner dashboard summary")
def overview(user: AuthenticatedUser = Depends(require_active_owner), db: Session = Depends(get_db)):
    vehicles = filtered_summaries(db, user)
    return {
        "total_vehicles": len(vehicles),
        "counts": predictions.counts_by_level(vehicles),
        "requires_maintenance": sum(1 for v in vehicles if v["requires_maintenance"]),
        "unread_notifications": notifications.unread_count(db, user),
        "vehicles": vehicles,
    }


@router.get("/vehicles", summary="My vehicles")
def my_vehicles(user: AuthenticatedUser = Depends(require_active_owner), db: Session = Depends(get_db)):
    vehicles = filtered_summaries(db, user)
    return {"total": len(vehicles), "vehicles": vehicles}


@router.post("/vehicles", status_code=201, summary="Register a new vehicle I own")
def register_vehicle(payload: VehicleRegistrationRequest,
                     user: AuthenticatedUser = Depends(require_active_owner),
                     db: Session = Depends(get_db)):
    duplicate = db.execute(text("SELECT 1 FROM vehicle WHERE upper(registration_no) = :reg"),
                           {"reg": payload.registration_no}).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="A vehicle with this registration number is already registered.")
    type_id = db.execute(text("SELECT vehicle_type_id FROM vehicle_type WHERE name = :n"),
                         {"n": CATEGORY_TO_TYPE[payload.category]}).scalar_one_or_none()
    if type_id is None:
        raise HTTPException(status_code=503, detail="Vehicle categories are not configured in the database.")
    try:
        internal_id = db.execute(text("""
            INSERT INTO vehicle (registration_no, make, model_name, manufacturing_year, vehicle_type_id,
                                 operating_status, registered_by)
            VALUES (:reg, :make, :model, :year, :type_id, :status, :by)
            RETURNING vehicle_id
        """), {"reg": payload.registration_no, "make": payload.manufacturer, "model": payload.model_name,
               "year": payload.manufacturing_year, "type_id": type_id,
               "status": payload.operating_status, "by": user.user_id}).scalar_one()
        public_id = f"{SOURCE_ID_PREFIX[payload.category]}-U{internal_id:05d}"
        db.execute(text("UPDATE vehicle SET source_vehicle_id = :sid WHERE vehicle_id = :id"),
                   {"sid": public_id, "id": internal_id})
        db.execute(text("""
            INSERT INTO component (component_name, installation_date, status, vehicle_id, source_component_id)
            VALUES (:name, :installed, 'Active', :vid, :cid)
        """), {"name": payload.component_name or DEFAULT_COMPONENT[payload.category],
               "installed": payload.installation_date, "vid": internal_id, "cid": f"{public_id}-C1"})
        db.execute(text("""
            INSERT INTO vehicle_user_assignments (user_id, vehicle_id, assignment_type, status, approved_by)
            VALUES (:uid, :vid, 'OWNER_PRIMARY', 'APPROVED', :uid)
        """), {"uid": user.user_id, "vid": internal_id})
        audit(db, "vehicle_registered", actor_id=user.user_id, entity_type="vehicle", entity_id=public_id,
              details={"registration_no": payload.registration_no, "category": payload.category})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409,
                            detail="A vehicle with this registration number is already registered.") from None
    vehicle = get_accessible_vehicle(db, user, public_id)
    summary = predictions.vehicle_summaries(db, "v.vehicle_id = :one", {"one": vehicle["internal_id"]})[0]
    return {**summary, "category": vehicle["category"],
            "next_step": "Upload a telemetry CSV for this vehicle to get its first prediction."}
