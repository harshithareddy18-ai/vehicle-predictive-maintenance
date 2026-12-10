"""In-app notifications for the signed-in user."""

from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.auth.security import AuthenticatedUser, require_any_role
from backend.database.postgresql import get_db
from backend.services import notifications

router = APIRouter(prefix="/notifications", tags=["notifications"])


def delivery_channels() -> dict:
    """Only in-app delivery is implemented. External channels are reported honestly."""
    return {
        "in_app": "enabled",
        "email": "not configured" if not os.getenv("SMTP_HOST") else
                 "provider configured but sending is not implemented in this version",
        "sms": "not configured",
    }


@router.get("", summary="My notifications (newest first)")
def list_notifications(unread_only: bool = False, limit: int = Query(100, ge=1, le=500),
                       user: AuthenticatedUser = Depends(require_any_role), db: Session = Depends(get_db)):
    items = notifications.list_for_user(db, user, unread_only=unread_only, limit=limit)
    return {"unread_count": notifications.unread_count(db, user), "total": len(items),
            "delivery_channels": delivery_channels(), "notifications": items}


@router.get("/unread-count", summary="Number of unread notifications")
def unread_count(user: AuthenticatedUser = Depends(require_any_role), db: Session = Depends(get_db)):
    return {"unread_count": notifications.unread_count(db, user)}


@router.post("/{notification_id}/read", summary="Mark one notification as read")
def mark_read(notification_id: int, user: AuthenticatedUser = Depends(require_any_role),
              db: Session = Depends(get_db)):
    if not notifications.mark_read(db, user, notification_id):
        db.rollback()
        raise HTTPException(status_code=404, detail="Notification not found.")
    db.commit()
    return {"notification_id": notification_id, "status": "READ",
            "unread_count": notifications.unread_count(db, user)}


@router.post("/read-all", summary="Mark all my notifications as read")
def mark_all_read(user: AuthenticatedUser = Depends(require_any_role), db: Session = Depends(get_db)):
    updated = notifications.mark_all_read(db, user)
    db.commit()
    return {"marked_read": updated, "unread_count": notifications.unread_count(db, user)}
