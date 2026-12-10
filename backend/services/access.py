"""Backend-enforced data scoping for every role.

All vehicle-scoped queries use :func:`scope_condition`, so permissions never
depend on frontend filtering:

* Admin         - every vehicle
* Fleet Manager - vehicles whose ``fleet_id`` is an *active* fleet the Admin
                  assigned to them in ``fleet_manager_assignment``
* Vehicle Owner - vehicles with an APPROVED ``OWNER_PRIMARY`` row in
                  ``vehicle_user_assignments``

A vehicle outside the caller's scope is reported as 404 (not 403) so the API
does not reveal whether it exists.
"""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.auth.security import ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_OWNER, AuthenticatedUser

DOMAIN_BY_TYPE_NAME = {
    "aircraft": "aircraft",
    "truck": "truck",
    "electric vehicle": "ev",
    "ev": "ev",
}
CATEGORY_LABELS = {"aircraft": "Aircraft", "truck": "Truck", "ev": "Electric Vehicle"}
SOURCE_ID_PREFIX = {"aircraft": "AIRCRAFT", "truck": "TRUCK", "ev": "EV"}

OWNER_SUBQUERY = """
    SELECT a.user_id FROM vehicle_user_assignments a
    WHERE a.vehicle_id = v.vehicle_id AND a.assignment_type = 'OWNER_PRIMARY'
      AND a.status = 'APPROVED'
    LIMIT 1
"""


def domain_of(type_name: str | None) -> str | None:
    return DOMAIN_BY_TYPE_NAME.get((type_name or "").strip().lower())


def scope_condition(user: AuthenticatedUser, alias: str = "v") -> tuple[str, dict]:
    """SQL boolean expression (and params) limiting vehicles to the user's scope."""
    if user.role == ROLE_ADMIN:
        return "TRUE", {}
    if user.role == ROLE_FLEET_MANAGER:
        return (f"""{alias}.fleet_id IN (
                    SELECT fma.fleet_id FROM fleet_manager_assignment fma
                    JOIN fleet f ON f.fleet_id = fma.fleet_id
                    WHERE fma.user_id = :scope_user_id AND f.is_active)""",
                {"scope_user_id": user.user_id})
    if user.role == ROLE_OWNER and user.account_status == "ACTIVE":
        return (f"""EXISTS (
                    SELECT 1 FROM vehicle_user_assignments a
                    WHERE a.vehicle_id = {alias}.vehicle_id AND a.user_id = :scope_user_id
                      AND a.assignment_type = 'OWNER_PRIMARY' AND a.status = 'APPROVED')""",
                {"scope_user_id": user.user_id})
    return "FALSE", {}


VEHICLE_SELECT = f"""
    SELECT v.vehicle_id AS internal_id, v.source_vehicle_id AS vehicle_id,
           v.registration_no, v.make, v.model_name, v.manufacturing_year,
           vt.name AS vehicle_type, v.fleet_id, f.name AS fleet_name,
           COALESCE(v.operating_status, 'ACTIVE') AS operating_status,
           v.registered_at,
           ({OWNER_SUBQUERY}) AS owner_user_id
    FROM vehicle v
    JOIN vehicle_type vt ON vt.vehicle_type_id = v.vehicle_type_id
    LEFT JOIN fleet f ON f.fleet_id = v.fleet_id
"""


def get_accessible_vehicle(db: Session, user: AuthenticatedUser, vehicle_id: str,
                           *, for_update: bool = False) -> dict:
    """Return the vehicle (by its public ID) if the user may access it, else 404."""
    condition, params = scope_condition(user)
    lock = " FOR UPDATE OF v" if for_update else ""
    row = db.execute(text(f"{VEHICLE_SELECT} WHERE v.source_vehicle_id = :vid AND ({condition}){lock}"),
                     {"vid": vehicle_id, **params}).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Vehicle not found or not accessible to this account.")
    vehicle = dict(row)
    vehicle["domain"] = domain_of(vehicle["vehicle_type"])
    vehicle["category"] = CATEGORY_LABELS.get(vehicle["domain"], vehicle["vehicle_type"])
    return vehicle


def fleet_manager_ids(db: Session, fleet_id: int | None) -> list[int]:
    if fleet_id is None:
        return []
    return [int(x) for x in db.execute(text("""
        SELECT fma.user_id FROM fleet_manager_assignment fma
        JOIN fleet f ON f.fleet_id = fma.fleet_id
        JOIN users u ON u.user_id = fma.user_id
        WHERE fma.fleet_id = :fleet_id AND f.is_active AND u.is_active
    """), {"fleet_id": fleet_id}).scalars()]


def admin_ids(db: Session) -> list[int]:
    return [int(x) for x in db.execute(text("""
        SELECT u.user_id FROM users u LEFT JOIN user_roles r ON r.user_id = u.user_id
        WHERE COALESCE(r.role, u.role) = 'ADMIN' AND u.is_active
    """)).scalars()]


def components_of(db: Session, internal_vehicle_id: int) -> list[dict]:
    return [dict(r) for r in db.execute(text("""
        SELECT component_id AS internal_id, source_component_id AS component_id,
               component_name, status, installation_date
        FROM component WHERE vehicle_id = :id ORDER BY component_id
    """), {"id": internal_vehicle_id}).mappings()]
