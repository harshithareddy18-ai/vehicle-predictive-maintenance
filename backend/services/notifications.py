"""Persistent in-app notifications.

Risk alerts are created in the same transaction as the prediction that
triggers them, one per recipient, deduplicated by the existing
``UNIQUE (user_id, deduplication_key)`` constraint (key ``prediction:<id>``),
so retrying or re-processing never creates a second alert for the same event.

Recipients of a MODERATE / HIGH / CRITICAL prediction:
  * the vehicle's approved owner
  * every active Fleet Manager assigned to the vehicle's fleet (if any)
  * every active Admin, for CRITICAL predictions only
HEALTHY predictions create no alert.

Only in-app delivery is implemented. No email or SMS is sent.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.auth.security import ROLE_FLEET_MANAGER, ROLE_OWNER, AuthenticatedUser
from backend.services import access
from backend.services.risk import RISK_LABELS, SEVERITY_FOR_RISK

SEVERITY_LABELS = {"INFO": "Moderate", "WARNING": "High", "CRITICAL": "Critical"}


def add(db: Session, *, user_id: int, vehicle_id: int | None, notification_type: str,
        severity: str, title: str, message: str, dedupe_key: str,
        risk_level: str | None = None, prediction_id: int | None = None,
        recommended_action: str | None = None, component_id: int | None = None) -> bool:
    """Insert one notification; returns False if it already existed (deduplicated)."""
    row = db.execute(text("""
        INSERT INTO notifications
            (user_id, vehicle_id, component_id, notification_type, severity, title,
             message, deduplication_key, risk_level, prediction_id, recommended_action)
        VALUES (:user_id, :vehicle_id, :component_id, :ntype, :severity, :title,
                :message, :key, :risk_level, :prediction_id, :action)
        ON CONFLICT (user_id, deduplication_key) DO NOTHING
        RETURNING notification_id
    """), {"user_id": user_id, "vehicle_id": vehicle_id, "component_id": component_id,
           "ntype": notification_type, "severity": severity, "title": title[:200],
           "message": message, "key": dedupe_key[:200], "risk_level": risk_level,
           "prediction_id": prediction_id, "action": recommended_action}).first()
    return row is not None


def risk_recipients(db: Session, vehicle: dict, risk_level: str) -> list[int]:
    recipients = []
    if vehicle.get("owner_user_id"):
        recipients.append(int(vehicle["owner_user_id"]))
    recipients.extend(access.fleet_manager_ids(db, vehicle.get("fleet_id")))
    if risk_level == "CRITICAL":
        recipients.extend(access.admin_ids(db))
    return list(dict.fromkeys(recipients))  # unique, stable order


def create_risk_alerts(db: Session, *, vehicle: dict, prediction_id: int, risk_level: str,
                       risk_score: float, reason: str, recommended_action: str | None,
                       component_internal_id: int | None = None) -> int:
    """Create alerts for a risky prediction. Returns the number created."""
    if risk_level not in SEVERITY_FOR_RISK:
        return 0
    severity = SEVERITY_FOR_RISK[risk_level]
    prefix = {"MODERATE": "Moderate risk", "HIGH": "High risk", "CRITICAL": "CRITICAL risk"}[risk_level]
    title = f"{prefix}: {vehicle['vehicle_id']} ({vehicle.get('registration_no') or 'no registration'})"
    message = (f"{RISK_LABELS[risk_level]} detected for {vehicle['vehicle_id']}. "
               f"Risk score {risk_score:.2f} (uncalibrated model output). {reason}")
    created = 0
    for user_id in risk_recipients(db, vehicle, risk_level):
        created += add(db, user_id=user_id, vehicle_id=vehicle["internal_id"],
                       component_id=component_internal_id,
                       notification_type="RISK_ALERT", severity=severity, title=title,
                       message=message, dedupe_key=f"prediction:{prediction_id}",
                       risk_level=risk_level, prediction_id=prediction_id,
                       recommended_action=recommended_action)
    return created


def _visibility_clause(user: AuthenticatedUser) -> tuple[str, dict]:
    """Owners / Fleet Managers only see vehicle alerts for vehicles still in scope."""
    if user.role in (ROLE_OWNER, ROLE_FLEET_MANAGER):
        condition, params = access.scope_condition(user, alias="v")
        return f"(n.vehicle_id IS NULL OR ({condition}))", params
    return "TRUE", {}


def list_for_user(db: Session, user: AuthenticatedUser, *, unread_only: bool = False,
                  limit: int = 100) -> list[dict]:
    clause, params = _visibility_clause(user)
    unread = "AND n.status = 'UNREAD'" if unread_only else ""
    rows = db.execute(text(f"""
        SELECT n.notification_id, n.notification_type, n.severity, n.risk_level,
               n.title, n.message, n.recommended_action, n.status, n.created_at,
               n.read_at, n.prediction_id, v.source_vehicle_id AS vehicle_id
        FROM notifications n
        LEFT JOIN vehicle v ON v.vehicle_id = n.vehicle_id
        WHERE n.user_id = :me AND {clause} {unread}
        ORDER BY n.created_at DESC, n.notification_id DESC
        LIMIT :limit
    """), {"me": user.user_id, "limit": max(1, min(limit, 500)), **params}).mappings().all()
    result = []
    for row in rows:
        item = dict(row)
        item["severity_label"] = SEVERITY_LABELS.get(item["severity"], item["severity"])
        result.append(item)
    return result


def unread_count(db: Session, user: AuthenticatedUser) -> int:
    clause, params = _visibility_clause(user)
    return int(db.execute(text(f"""
        SELECT COUNT(*) FROM notifications n LEFT JOIN vehicle v ON v.vehicle_id = n.vehicle_id
        WHERE n.user_id = :me AND n.status = 'UNREAD' AND {clause}
    """), {"me": user.user_id, **params}).scalar_one())


def mark_read(db: Session, user: AuthenticatedUser, notification_id: int) -> bool:
    row = db.execute(text("""
        UPDATE notifications SET status = 'READ', read_at = COALESCE(read_at, CURRENT_TIMESTAMP)
        WHERE notification_id = :id AND user_id = :me
        RETURNING notification_id
    """), {"id": notification_id, "me": user.user_id}).first()
    return row is not None


def mark_all_read(db: Session, user: AuthenticatedUser) -> int:
    result = db.execute(text("""
        UPDATE notifications SET status = 'READ', read_at = COALESCE(read_at, CURRENT_TIMESTAMP)
        WHERE user_id = :me AND status = 'UNREAD'
    """), {"me": user.user_id})
    return int(result.rowcount or 0)
