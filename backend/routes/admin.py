"""Admin routes: users, fleets, vehicle assignment and system monitoring."""

from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, Query
from pymongo.errors import PyMongoError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from backend.auth.schemas import OwnerStatusRequest, PasswordResetRequest, UserCreateRequest, UserUpdateRequest
from backend.auth.security import (
    ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_LABELS, ROLE_OWNER, AuthenticatedUser, audit, hash_password,
    require_admin, revoke_all_sessions,
)
from backend.database.mongodb import check_mongodb, get_mongo_db
from backend.database.postgresql import engine, get_db
from backend.predictive_service import verify_models
from backend.routes.notifications import delivery_channels
from backend.routes.schemas import FleetRequest, FleetUpdateRequest, VehicleFleetRequest, VehicleOwnerRequest
from backend.routes.vehicles import filtered_summaries
from backend.services import notifications, predictions, risk, uploads
from backend.services.access import get_accessible_vehicle
from backend.services.telemetry_validation import max_upload_bytes

router = APIRouter(prefix="/admin", tags=["admin"])

USER_SELECT = """
    SELECT u.user_id, u.email, COALESCE(r.role, u.role) AS role,
           COALESCE(u.full_name, p.full_name) AS full_name, u.is_active,
           p.account_status, p.phone_number, u.created_at, u.updated_at,
           (SELECT MAX(s.created_at) FROM auth_sessions s WHERE s.user_id = u.user_id) AS last_login_at,
           (SELECT COUNT(*) FROM vehicle_user_assignments a WHERE a.user_id = u.user_id
              AND a.assignment_type = 'OWNER_PRIMARY' AND a.status = 'APPROVED') AS owned_vehicles,
           (SELECT COUNT(*) FROM fleet_manager_assignment fma WHERE fma.user_id = u.user_id) AS managed_fleets
    FROM users u
    LEFT JOIN user_roles r ON r.user_id = u.user_id
    LEFT JOIN vehicle_owner_profiles p ON p.user_id = u.user_id
"""


def _user(db: Session, user_id: int, lock: bool = False) -> dict:
    if lock:
        db.execute(text("SELECT user_id FROM users WHERE user_id = :id FOR UPDATE"), {"id": user_id})
    row = db.execute(text(f"{USER_SELECT} WHERE u.user_id = :id"), {"id": user_id}).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="User not found.")
    item = dict(row)
    item["role_label"] = ROLE_LABELS.get(item["role"], item["role"])
    return item


# ------------------------------------------------------------------ overview

@router.get("/overview", summary="System-wide counts for the Admin overview")
def overview(admin: AuthenticatedUser = Depends(require_admin), db: Session = Depends(get_db)):
    vehicles = filtered_summaries(db, admin)
    users = db.execute(text("""
        SELECT COALESCE(r.role, u.role) AS role, COUNT(*) AS n, COUNT(*) FILTER (WHERE u.is_active) AS active
        FROM users u LEFT JOIN user_roles r ON r.user_id = u.user_id GROUP BY 1
    """)).mappings().all()
    uploads_by_status = dict(db.execute(text("SELECT status, COUNT(*) FROM telemetry_upload GROUP BY status")).all())
    pending_owners = db.execute(text("SELECT COUNT(*) FROM vehicle_owner_profiles "
                                     "WHERE account_status = 'PENDING_APPROVAL'")).scalar_one()
    return {
        "users_by_role": {ROLE_LABELS.get(r["role"], r["role"]): {"total": r["n"], "active": r["active"]}
                          for r in users},
        "pending_owner_approvals": pending_owners,
        "total_vehicles": len(vehicles),
        "vehicles_without_owner": sum(1 for v in vehicles if v["owner_user_id"] is None),
        "vehicles_without_fleet": sum(1 for v in vehicles if v["fleet_id"] is None),
        "vehicles_by_risk_level": predictions.counts_by_level(vehicles),
        "fleets": db.execute(text("SELECT COUNT(*) FROM fleet")).scalar_one(),
        "predictions": db.execute(text("SELECT COUNT(*) FROM prediction")).scalar_one(),
        "maintenance_records": db.execute(text("SELECT COUNT(*) FROM maintenance_record")).scalar_one(),
        "uploads_by_status": uploads_by_status,
        "unread_notifications": notifications.unread_count(db, admin),
    }


# ------------------------------------------------------------------ users

@router.get("/users", summary="All user accounts")
def list_users(role: str | None = Query(None, pattern="^(ADMIN|FLEET_OPERATOR|VEHICLE_OWNER)$"),
               admin: AuthenticatedUser = Depends(require_admin), db: Session = Depends(get_db)):
    where, params = ("WHERE COALESCE(r.role, u.role) = :role", {"role": role}) if role else ("", {})
    rows = db.execute(text(f"{USER_SELECT} {where} ORDER BY u.user_id"), params).mappings().all()
    return {"users": [{**dict(r), "role_label": ROLE_LABELS.get(r["role"], r["role"])} for r in rows]}


@router.post("/users", status_code=201, summary="Create a Fleet Manager or Vehicle Owner account")
def create_user(payload: UserCreateRequest, admin: AuthenticatedUser = Depends(require_admin),
                db: Session = Depends(get_db)):
    try:
        encoded = hash_password(payload.initial_password)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    try:
        # users.role keeps its legacy CHECK (ADMIN/FLEET_OPERATOR); the
        # effective role is stored in user_roles.
        user_id = db.execute(text("""
            INSERT INTO users (email, password_hash, role, is_active, full_name)
            VALUES (:email, :h, 'FLEET_OPERATOR', TRUE, :name) RETURNING user_id
        """), {"email": payload.email, "h": encoded, "name": payload.full_name}).scalar_one()
        db.execute(text("INSERT INTO user_roles (user_id, role) VALUES (:id, :role)"),
                   {"id": user_id, "role": payload.role})
        if payload.role == ROLE_OWNER:
            db.execute(text("""
                INSERT INTO vehicle_owner_profiles (user_id, full_name, phone_number, account_status)
                VALUES (:id, :name, :phone, 'ACTIVE')
            """), {"id": user_id, "name": payload.full_name, "phone": payload.phone_number})
        audit(db, "user_created", actor_id=admin.user_id, target_id=user_id, entity_type="user",
              entity_id=user_id, details={"role": payload.role})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with this email already exists.") from None
    return _user(db, user_id)


@router.patch("/users/{user_id}", summary="Edit, activate/deactivate or change the role of a user")
def update_user(user_id: int, payload: UserUpdateRequest, admin: AuthenticatedUser = Depends(require_admin),
                db: Session = Depends(get_db)):
    target = _user(db, user_id, lock=True)
    if target["role"] == ROLE_ADMIN and (payload.is_active is False or payload.role):
        raise HTTPException(status_code=409, detail="The administrator account cannot be deactivated or re-roled.")
    changes = {}
    if payload.full_name is not None:
        db.execute(text("UPDATE users SET full_name = :n, updated_at = CURRENT_TIMESTAMP WHERE user_id = :id"),
                   {"n": payload.full_name, "id": user_id})
        db.execute(text("UPDATE vehicle_owner_profiles SET full_name = :n, updated_at = CURRENT_TIMESTAMP "
                        "WHERE user_id = :id"), {"n": payload.full_name, "id": user_id})
        changes["full_name"] = payload.full_name
    if payload.phone_number is not None:
        db.execute(text("UPDATE vehicle_owner_profiles SET phone_number = :p, updated_at = CURRENT_TIMESTAMP "
                        "WHERE user_id = :id"), {"p": payload.phone_number.strip() or None, "id": user_id})
        changes["phone_number"] = "updated"
    if payload.role and payload.role != target["role"]:
        if target["owned_vehicles"] or target["managed_fleets"]:
            raise HTTPException(status_code=409, detail="Reassign this user's vehicles and fleets before "
                                                        "changing their role.")
        db.execute(text("""
            INSERT INTO user_roles (user_id, role) VALUES (:id, :role)
            ON CONFLICT (user_id) DO UPDATE SET role = EXCLUDED.role
        """), {"id": user_id, "role": payload.role})
        if payload.role == ROLE_OWNER:
            db.execute(text("""
                INSERT INTO vehicle_owner_profiles (user_id, full_name, account_status)
                VALUES (:id, :name, 'ACTIVE') ON CONFLICT (user_id) DO NOTHING
            """), {"id": user_id, "name": payload.full_name or target["full_name"] or target["email"]})
        revoke_all_sessions(db, user_id)  # new permissions apply from the next sign-in
        changes["role"] = payload.role
    if payload.is_active is not None and payload.is_active != target["is_active"]:
        if user_id == admin.user_id:
            raise HTTPException(status_code=409, detail="You cannot deactivate your own account.")
        db.execute(text("UPDATE users SET is_active = :a, updated_at = CURRENT_TIMESTAMP WHERE user_id = :id"),
                   {"a": payload.is_active, "id": user_id})
        if not payload.is_active:
            revoke_all_sessions(db, user_id)
        changes["is_active"] = payload.is_active
    if not changes:
        db.rollback()
        raise HTTPException(status_code=422, detail="Nothing to update.")
    audit(db, "user_updated", actor_id=admin.user_id, target_id=user_id, entity_type="user",
          entity_id=user_id, details=changes)
    db.commit()
    return _user(db, user_id)


@router.post("/users/{user_id}/reset-password", status_code=204,
             summary="Set a new password for a user (signs them out everywhere)")
def reset_password(user_id: int, payload: PasswordResetRequest, admin: AuthenticatedUser = Depends(require_admin),
                   db: Session = Depends(get_db)):
    _user(db, user_id, lock=True)
    try:
        encoded = hash_password(payload.new_password)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    db.execute(text("UPDATE users SET password_hash = :h, updated_at = CURRENT_TIMESTAMP WHERE user_id = :id"),
               {"h": encoded, "id": user_id})
    revoke_all_sessions(db, user_id)
    audit(db, "password_reset_by_admin", actor_id=admin.user_id, target_id=user_id, entity_type="user",
          entity_id=user_id)
    db.commit()


@router.post("/users/{user_id}/owner-status", summary="Approve, suspend or reject a Vehicle Owner")
def owner_status(user_id: int, payload: OwnerStatusRequest, admin: AuthenticatedUser = Depends(require_admin),
                 db: Session = Depends(get_db)):
    target = _user(db, user_id, lock=True)
    if target["role"] != ROLE_OWNER:
        raise HTTPException(status_code=409, detail="This user is not a Vehicle Owner.")
    db.execute(text("UPDATE vehicle_owner_profiles SET account_status = :s, updated_at = CURRENT_TIMESTAMP "
                    "WHERE user_id = :id"), {"s": payload.account_status, "id": user_id})
    if payload.account_status != "ACTIVE":
        revoke_all_sessions(db, user_id)
    else:
        notifications.add(db, user_id=user_id, vehicle_id=None, notification_type="ACCOUNT",
                          severity="INFO", title="Your Vehicle Owner account is active",
                          message="An administrator approved your account. You can now register vehicles.",
                          dedupe_key=f"owner-approved:{user_id}")
    audit(db, "owner_status_changed", actor_id=admin.user_id, target_id=user_id, entity_type="user",
          entity_id=user_id, details={"account_status": payload.account_status})
    db.commit()
    return _user(db, user_id)


@router.get("/audit", summary="Audit log (newest first)")
def audit_log(limit: int = Query(200, ge=1, le=1000), admin: AuthenticatedUser = Depends(require_admin),
              db: Session = Depends(get_db)):
    rows = db.execute(text("""
        SELECT a.audit_id, a.created_at, a.action, actor.email AS actor_email, target.email AS target_email,
               a.entity_type, a.entity_id, a.details
        FROM auth_audit a
        LEFT JOIN users actor ON actor.user_id = a.actor_user_id
        LEFT JOIN users target ON target.user_id = a.target_user_id
        ORDER BY a.created_at DESC, a.audit_id DESC LIMIT :limit
    """), {"limit": limit}).mappings().all()
    return {"entries": [dict(r) for r in rows]}


# ------------------------------------------------------------------ fleets

def _fleets(db: Session, fleet_id: int | None = None) -> list[dict]:
    where = "WHERE f.fleet_id = :id" if fleet_id is not None else ""
    rows = db.execute(text(f"""
        SELECT f.fleet_id, f.name, f.description, f.is_active, f.created_at, f.updated_at,
               (SELECT COUNT(*) FROM vehicle v WHERE v.fleet_id = f.fleet_id) AS vehicle_count,
               COALESCE((SELECT json_agg(json_build_object('user_id', u.user_id, 'email', u.email,
                                                           'full_name', u.full_name) ORDER BY u.email)
                         FROM fleet_manager_assignment fma JOIN users u ON u.user_id = fma.user_id
                         WHERE fma.fleet_id = f.fleet_id), '[]'::json) AS managers
        FROM fleet f {where} ORDER BY f.name
    """), {"id": fleet_id}).mappings().all()
    return [dict(r) for r in rows]


def _fleet(db: Session, fleet_id: int) -> dict:
    rows = _fleets(db, fleet_id)
    if not rows:
        raise HTTPException(status_code=404, detail="Fleet not found.")
    return rows[0]


@router.get("/fleets", summary="All fleets with managers")
def list_fleets(admin: AuthenticatedUser = Depends(require_admin), db: Session = Depends(get_db)):
    return {"fleets": _fleets(db)}


@router.post("/fleets", status_code=201, summary="Create a fleet")
def create_fleet(payload: FleetRequest, admin: AuthenticatedUser = Depends(require_admin),
                 db: Session = Depends(get_db)):
    try:
        fleet_id = db.execute(text("""
            INSERT INTO fleet (name, description, created_by) VALUES (:n, :d, :by) RETURNING fleet_id
        """), {"n": payload.name, "d": payload.description, "by": admin.user_id}).scalar_one()
        audit(db, "fleet_created", actor_id=admin.user_id, entity_type="fleet", entity_id=fleet_id,
              details={"name": payload.name})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A fleet with this name already exists.") from None
    return _fleet(db, fleet_id)


@router.patch("/fleets/{fleet_id}", summary="Rename, describe or (de)activate a fleet")
def update_fleet(fleet_id: int, payload: FleetUpdateRequest, admin: AuthenticatedUser = Depends(require_admin),
                 db: Session = Depends(get_db)):
    _fleet(db, fleet_id)
    changes = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    if not changes:
        raise HTTPException(status_code=422, detail="Nothing to update.")
    assignments = ", ".join(f"{column} = :{column}" for column in changes)
    try:
        db.execute(text(f"UPDATE fleet SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE fleet_id = :id"),
                   {**changes, "id": fleet_id})
        audit(db, "fleet_updated", actor_id=admin.user_id, entity_type="fleet", entity_id=fleet_id, details=changes)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A fleet with this name already exists.") from None
    return _fleet(db, fleet_id)


@router.put("/fleets/{fleet_id}/managers/{user_id}", summary="Assign a Fleet Manager to a fleet")
def assign_manager(fleet_id: int, user_id: int, admin: AuthenticatedUser = Depends(require_admin),
                   db: Session = Depends(get_db)):
    _fleet(db, fleet_id)
    target = _user(db, user_id)
    if target["role"] != ROLE_FLEET_MANAGER or not target["is_active"]:
        raise HTTPException(status_code=409, detail="Only an active Fleet Manager can be assigned to a fleet.")
    created = db.execute(text("""
        INSERT INTO fleet_manager_assignment (fleet_id, user_id, granted_by) VALUES (:f, :u, :by)
        ON CONFLICT (fleet_id, user_id) DO NOTHING RETURNING fleet_id
    """), {"f": fleet_id, "u": user_id, "by": admin.user_id}).first()
    if created:
        audit(db, "fleet_manager_assigned", actor_id=admin.user_id, target_id=user_id, entity_type="fleet",
              entity_id=fleet_id)
    db.commit()
    return _fleet(db, fleet_id)


@router.delete("/fleets/{fleet_id}/managers/{user_id}", summary="Remove a Fleet Manager from a fleet")
def revoke_manager(fleet_id: int, user_id: int, admin: AuthenticatedUser = Depends(require_admin),
                   db: Session = Depends(get_db)):
    _fleet(db, fleet_id)
    removed = db.execute(text("DELETE FROM fleet_manager_assignment WHERE fleet_id = :f AND user_id = :u "
                              "RETURNING fleet_id"), {"f": fleet_id, "u": user_id}).first()
    if removed is None:
        db.rollback()
        raise HTTPException(status_code=404, detail="This user is not assigned to the fleet.")
    audit(db, "fleet_manager_removed", actor_id=admin.user_id, target_id=user_id, entity_type="fleet",
          entity_id=fleet_id)
    db.commit()
    return _fleet(db, fleet_id)


# ------------------------------------------------------------------ vehicles

@router.get("/vehicles", summary="Every vehicle with owner, fleet and latest prediction")
def all_vehicles(category: str | None = None, risk_level: str | None = None, health: str | None = None,
                 maintenance: str | None = Query(None, pattern="^(required|up_to_date|upcoming)$"),
                 fleet_id: int | None = None, search: str | None = Query(None, max_length=60),
                 admin: AuthenticatedUser = Depends(require_admin), db: Session = Depends(get_db)):
    rows = filtered_summaries(db, admin, category=category, risk_level=risk_level, health=health,
                              maintenance=maintenance, fleet_id=fleet_id, search=search)
    return {"total": len(rows), "counts": predictions.counts_by_level(rows), "vehicles": rows}


@router.put("/vehicles/{vehicle_id}/fleet", summary="Assign a vehicle to a fleet (or remove it)")
def set_vehicle_fleet(vehicle_id: str, payload: VehicleFleetRequest,
                      admin: AuthenticatedUser = Depends(require_admin), db: Session = Depends(get_db)):
    vehicle = get_accessible_vehicle(db, admin, vehicle_id, for_update=True)
    if payload.fleet_id is not None:
        _fleet(db, payload.fleet_id)
    db.execute(text("UPDATE vehicle SET fleet_id = :f WHERE vehicle_id = :id"),
               {"f": payload.fleet_id, "id": vehicle["internal_id"]})
    audit(db, "vehicle_fleet_assigned", actor_id=admin.user_id, entity_type="vehicle",
          entity_id=vehicle["vehicle_id"], details={"fleet_id": payload.fleet_id,
                                                    "previous_fleet_id": vehicle["fleet_id"]})
    db.commit()
    return predictions.vehicle_summaries(db, "v.vehicle_id = :one", {"one": vehicle["internal_id"]})[0]


@router.put("/vehicles/{vehicle_id}/owner", summary="Assign a vehicle to a Vehicle Owner (or remove the owner)")
def set_vehicle_owner(vehicle_id: str, payload: VehicleOwnerRequest,
                      admin: AuthenticatedUser = Depends(require_admin), db: Session = Depends(get_db)):
    vehicle = get_accessible_vehicle(db, admin, vehicle_id, for_update=True)
    if payload.user_id is not None:
        target = _user(db, payload.user_id)
        if target["role"] != ROLE_OWNER or target["account_status"] != "ACTIVE" or not target["is_active"]:
            raise HTTPException(status_code=409, detail="Only an active, approved Vehicle Owner can own a vehicle.")
    if payload.user_id == vehicle["owner_user_id"]:
        db.rollback()
        return predictions.vehicle_summaries(db, "v.vehicle_id = :one", {"one": vehicle["internal_id"]})[0]
    db.execute(text("""
        UPDATE vehicle_user_assignments SET status = 'REVOKED', revoked_at = CURRENT_TIMESTAMP
        WHERE vehicle_id = :vid AND assignment_type = 'OWNER_PRIMARY' AND status = 'APPROVED'
    """), {"vid": vehicle["internal_id"]})
    if payload.user_id is not None:
        db.execute(text("""
            INSERT INTO vehicle_user_assignments (user_id, vehicle_id, assignment_type, status, approved_by)
            VALUES (:uid, :vid, 'OWNER_PRIMARY', 'APPROVED', :by)
        """), {"uid": payload.user_id, "vid": vehicle["internal_id"], "by": admin.user_id})
    audit(db, "vehicle_owner_assigned", actor_id=admin.user_id, target_id=payload.user_id,
          entity_type="vehicle", entity_id=vehicle["vehicle_id"],
          details={"previous_owner_user_id": vehicle["owner_user_id"]})
    db.commit()
    return predictions.vehicle_summaries(db, "v.vehicle_id = :one", {"one": vehicle["internal_id"]})[0]


# ------------------------------------------------------------------ monitoring

@router.get("/predictions", summary="Recent predictions across all vehicles")
def recent_predictions(risk_level: str | None = Query(None, pattern="^(HEALTHY|MODERATE|HIGH|CRITICAL)$"),
                       limit: int = Query(200, ge=1, le=1000),
                       admin: AuthenticatedUser = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(text("""
        SELECT p.prediction_id, p.predicted_at, v.source_vehicle_id AS vehicle_id, m.model_name,
               p.risk_score, p.risk_level, p.health_score, p.upload_id, req.email AS requested_by_email,
               owner.email AS owner_email
        FROM prediction p
        JOIN vehicle v ON v.vehicle_id = p.vehicle_id
        JOIN ml_model m ON m.model_id = p.model_id
        LEFT JOIN users req ON req.user_id = p.requested_by
        LEFT JOIN users owner ON owner.user_id = p.owner_user_id
        ORDER BY p.predicted_at DESC NULLS LAST, p.prediction_id DESC LIMIT :limit
    """), {"limit": 5000}).mappings().all()
    items = [predictions.enrich(r) for r in rows]
    if risk_level:
        items = [i for i in items if i["risk_level"] == risk_level]
    return {"total": len(items[:limit]), "thresholds": risk.thresholds(), "predictions": items[:limit]}


@router.get("/notifications", summary="Recent notifications sent to all users")
def all_notifications(limit: int = Query(200, ge=1, le=1000), admin: AuthenticatedUser = Depends(require_admin),
                      db: Session = Depends(get_db)):
    rows = db.execute(text("""
        SELECT n.notification_id, n.created_at, n.severity, n.risk_level, n.notification_type, n.title,
               n.status, u.email AS recipient_email, v.source_vehicle_id AS vehicle_id, n.prediction_id
        FROM notifications n JOIN users u ON u.user_id = n.user_id
        LEFT JOIN vehicle v ON v.vehicle_id = n.vehicle_id
        ORDER BY n.created_at DESC, n.notification_id DESC LIMIT :limit
    """), {"limit": limit}).mappings().all()
    items = [{**dict(r), "severity_label": notifications.SEVERITY_LABELS.get(r["severity"], r["severity"])}
             for r in rows]
    return {"delivery_channels": delivery_channels(), "notifications": items}


@router.get("/uploads", summary="Telemetry uploads across all vehicles")
def all_uploads(limit: int = Query(200, ge=1, le=1000), admin: AuthenticatedUser = Depends(require_admin),
                db: Session = Depends(get_db)):
    rows = uploads.list_uploads(db, None, limit)
    return {"total": len(rows), "max_upload_bytes": max_upload_bytes(), "uploads": rows}


@router.get("/maintenance", summary="Maintenance records across all vehicles")
def all_maintenance(limit: int = Query(300, ge=1, le=2000), admin: AuthenticatedUser = Depends(require_admin),
                    db: Session = Depends(get_db)):
    rows = db.execute(text("""
        SELECT mr.maintenance_id, mr.maintenance_date, v.source_vehicle_id AS vehicle_id,
               c.source_component_id AS component_id, mr.maintenance_type, mr.status, mr.cost,
               mr.currency, mr.next_due_date, creator.email AS created_by_email
        FROM maintenance_record mr
        JOIN vehicle v ON v.vehicle_id = mr.vehicle_id
        JOIN component c ON c.component_id = mr.component_id
        LEFT JOIN users creator ON creator.user_id = mr.created_by
        ORDER BY mr.maintenance_date DESC, mr.maintenance_id DESC LIMIT :limit
    """), {"limit": limit}).mappings().all()
    return {"total": len(rows), "records": [dict(r) for r in rows]}


@router.get("/models", summary="Status of the six trained models (read-only check)")
def model_status(admin: AuthenticatedUser = Depends(require_admin), db: Session = Depends(get_db)):
    registry = {r["model_name"]: dict(r) for r in db.execute(text("""
        SELECT m.model_id, m.model_name, m.version, m.model_type, m.created_at, d.name AS dataset,
               (SELECT COUNT(*) FROM prediction p WHERE p.model_id = m.model_id) AS predictions_made
        FROM ml_model m LEFT JOIN dataset d ON d.dataset_id = m.dataset_id ORDER BY m.model_id
    """)).mappings()}
    models = []
    for entry in verify_models():
        models.append({**entry, "registered": entry["model"] in registry,
                       **{k: v for k, v in registry.get(entry["model"], {}).items() if k != "model_name"}})
    return {"models": models, "all_loadable": all(m["ok"] for m in models),
            "training": "Models are loaded read-only; this system never retrains them.",
            "data_note": "Models were trained on synthetic telemetry; scores are uncalibrated."}


@router.get("/system-health", summary="Databases, models, storage and migrations")
def system_health(admin: AuthenticatedUser = Depends(require_admin), db: Session = Depends(get_db),
                  mongo=Depends(get_mongo_db)):
    try:
        db.execute(text("SELECT 1"))
        postgres = {"ok": True, "status": "connected"}
    except SQLAlchemyError:
        postgres = {"ok": False, "status": "unavailable"}
    mongo_ok, _ = check_mongodb()
    mongo_status = {"ok": mongo_ok, "status": "connected" if mongo_ok else "unavailable"}
    if mongo_ok:
        try:
            mongo_status["telemetry_records"] = mongo[uploads.TELEMETRY_COLLECTION].estimated_document_count()
            mongo_status["prediction_events"] = mongo[uploads.PREDICTION_EVENTS_COLLECTION].estimated_document_count()
        except PyMongoError:
            mongo_status.update(ok=False, status="unavailable")
    storage = uploads.upload_dir()
    probe = storage if storage.exists() else storage.parent
    try:
        from backend.database.migrate import status as migration_status
        migrations = [{"version": m["version"], "state": m["state"]}
                      for m in migration_status(engine)]
    except Exception:  # noqa: BLE001 - reported, not raised
        migrations = None
    models = verify_models()
    return {
        "postgresql": postgres,
        "mongodb": mongo_status,
        "models": {"loadable": sum(m["ok"] for m in models), "expected": len(models)},
        "upload_storage": {"exists": storage.exists(), "writable": os.access(probe, os.W_OK),
                           "location": "project storage directory (not web-served)"},
        "migrations": migrations,
        "notification_channels": delivery_channels(),
        "risk_thresholds": risk.thresholds(),
        "health_model_weight": risk.health_model_weight(),
    }
