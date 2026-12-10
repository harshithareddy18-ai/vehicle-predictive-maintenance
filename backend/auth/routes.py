"""Authentication endpoints: login, logout, profile, password change, sign-up."""

from __future__ import annotations

import hashlib
import threading
import time
from datetime import date
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.auth.schemas import (
    AuthUserResponse, ForgotPasswordRequest, LoginRequest, LoginResponse,
    OwnerSelfRegistrationRequest, PasswordChangeRequest,
)
from backend.auth.security import (
    ROLE_ADMIN, ROLE_LABELS, ROLE_OWNER, AuthenticatedUser, audit, bearer_scheme,
    get_current_user, hash_password, issue_session, normalize_email,
    revoke_all_sessions, revoke_session, verify_password,
)
from backend.database.postgresql import get_db
from backend.services import notifications

router = APIRouter(prefix="/auth", tags=["authentication"])

_attempts: dict[str, deque[float]] = defaultdict(deque)
_attempt_lock = threading.Lock()
WINDOW_SECONDS = 300
MAX_FAILED_ATTEMPTS = 8
# Verifying against a dummy hash for unknown emails keeps response timing similar.
_DUMMY_PASSWORD_HASH = hash_password("timing-only-dummy-password-not-for-login")


def _bucket_key(request: Request, email: str) -> str:
    client_ip = request.client.host if request.client else "unknown"
    return hashlib.sha256(f"{client_ip}|{normalize_email(email)}".encode()).hexdigest()


def _check_login_rate(request: Request, email: str) -> str:
    key = _bucket_key(request, email)
    now = time.monotonic()
    with _attempt_lock:
        attempts = _attempts[key]
        while attempts and now - attempts[0] >= WINDOW_SECONDS:
            attempts.popleft()
        if len(attempts) >= MAX_FAILED_ATTEMPTS:
            raise HTTPException(status_code=429, detail="Too many sign-in attempts. Try again later.")
    return key


def _record_failed_login(key: str) -> None:
    with _attempt_lock:
        _attempts[key].append(time.monotonic())


def _clear_failed_logins(key: str) -> None:
    with _attempt_lock:
        _attempts.pop(key, None)


def reset_rate_limits() -> None:
    """Test helper."""
    with _attempt_lock:
        _attempts.clear()


def user_response(user: AuthenticatedUser) -> AuthUserResponse:
    return AuthUserResponse(user_id=user.user_id, email=user.email, role=user.role,
                            role_label=user.role_label, full_name=user.full_name,
                            account_status=user.account_status)


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    key = _check_login_rate(request, payload.email)
    row = db.execute(text("""
        SELECT u.user_id, u.email, u.password_hash, u.is_active,
               COALESCE(r.role, u.role) AS role,
               COALESCE(u.full_name, p.full_name) AS full_name, p.account_status
        FROM users u
        LEFT JOIN user_roles r ON r.user_id = u.user_id
        LEFT JOIN vehicle_owner_profiles p ON p.user_id = u.user_id
        WHERE lower(u.email) = :email
    """), {"email": normalize_email(payload.email)}).mappings().first()
    valid = verify_password(payload.password, row["password_hash"] if row else _DUMMY_PASSWORD_HASH)
    if row is None or not row["is_active"] or not valid:
        _record_failed_login(key)
        audit(db, "login_failed", target_id=int(row["user_id"]) if row else None)
        db.commit()
        # Same message for unknown email, wrong password and disabled account.
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    _clear_failed_logins(key)
    token, expires_at = issue_session(db, int(row["user_id"]))
    audit(db, "login_succeeded", actor_id=int(row["user_id"]))
    db.commit()
    user = AuthenticatedUser(int(row["user_id"]), row["email"], row["role"],
                             row["full_name"], row["account_status"])
    return LoginResponse(access_token=token, expires_at=expires_at, user=user_response(user))


@router.post("/logout", status_code=204)
def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    revoke_session(db, credentials.credentials)
    audit(db, "logout", actor_id=user.user_id)
    db.commit()
    return Response(status_code=204)


@router.get("/me", response_model=AuthUserResponse)
def me(user: AuthenticatedUser = Depends(get_current_user)):
    return user_response(user)


@router.post("/change-password", status_code=204)
def change_password(
    payload: PasswordChangeRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.execute(text("SELECT password_hash FROM users WHERE user_id = :id AND is_active"),
                     {"id": user.user_id}).mappings().first()
    if row is None or not verify_password(payload.current_password, row["password_hash"]):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=400, detail="Choose a different new password.")
    try:
        encoded = hash_password(payload.new_password)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    db.execute(text("UPDATE users SET password_hash = :h, updated_at = CURRENT_TIMESTAMP WHERE user_id = :id"),
               {"h": encoded, "id": user.user_id})
    revoke_all_sessions(db, user.user_id)  # sign out everywhere, including this session
    audit(db, "password_changed", actor_id=user.user_id, target_id=user.user_id)
    db.commit()
    return Response(status_code=204)


@router.post("/register", status_code=202)
def register_owner(payload: OwnerSelfRegistrationRequest, db: Session = Depends(get_db)):
    """Vehicle Owner self-registration. An Admin must activate the account."""
    try:
        encoded = hash_password(payload.password)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    try:
        # users.role keeps its legacy CHECK constraint; the canonical role is
        # stored in user_roles in the same transaction.
        user_id = db.execute(text("""
            INSERT INTO users (email, password_hash, role, is_active, full_name)
            VALUES (:email, :h, 'FLEET_OPERATOR', TRUE, :name)
            RETURNING user_id
        """), {"email": payload.email, "h": encoded, "name": payload.full_name}).scalar_one()
        db.execute(text("INSERT INTO user_roles (user_id, role) VALUES (:id, :role)"),
                   {"id": user_id, "role": ROLE_OWNER})
        db.execute(text("""
            INSERT INTO vehicle_owner_profiles (user_id, full_name, phone_number, account_status)
            VALUES (:id, :name, :phone, 'PENDING_APPROVAL')
        """), {"id": user_id, "name": payload.full_name,
               "phone": payload.phone_number.strip() if payload.phone_number else None})
        audit(db, "owner_self_registered", actor_id=user_id, target_id=user_id)
        for admin_id in db.execute(text("""
                SELECT u.user_id FROM users u LEFT JOIN user_roles r ON r.user_id = u.user_id
                WHERE COALESCE(r.role, u.role) = :admin AND u.is_active""" ),
                {"admin": ROLE_ADMIN}).scalars():
            notifications.add(db, user_id=admin_id, vehicle_id=None,
                              notification_type="OWNER_REGISTRATION", severity="INFO",
                              title="New Vehicle Owner awaiting approval",
                              message=f"{payload.full_name} registered and is awaiting activation.",
                              dedupe_key=f"owner-registration:{user_id}")
        db.commit()
    except IntegrityError:
        db.rollback()
        # Do not reveal whether the email is already registered.
        raise HTTPException(status_code=409,
                            detail="Registration could not be completed. Contact an administrator.")
    return {"status": "PENDING_APPROVAL",
            "message": "Your account was created and is awaiting administrator approval. "
                       "You can sign in, but vehicle features unlock once an Admin activates it.",
            "role_label": ROLE_LABELS[ROLE_OWNER]}


FORGOT_PASSWORD_MESSAGE = ("If an account exists for this email, an administrator has been asked to reset "
                           "its password. Email delivery is not configured, so the administrator will "
                           "give you a new password directly.")


@router.post("/forgot-password", status_code=202)
def forgot_password(payload: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    """Safe password-reset request.

    No email provider is configured, so no reset link is sent. Instead every
    active Admin gets an in-app request (at most one per account per day) and
    resets the password from User Management. The response is identical
    whether or not the account exists, so it cannot be used to discover accounts.
    """
    key = _check_login_rate(request, "forgot:" + payload.email)
    _record_failed_login(key)  # every request counts toward the rate limit
    row = db.execute(text("""
        SELECT u.user_id, COALESCE(r.role, u.role) AS role FROM users u
        LEFT JOIN user_roles r ON r.user_id = u.user_id
        WHERE lower(u.email) = :email AND u.is_active
    """), {"email": normalize_email(payload.email)}).mappings().first()
    if row is not None and row["role"] != ROLE_ADMIN:
        for admin_id in db.execute(text("""
                SELECT u.user_id FROM users u LEFT JOIN user_roles r ON r.user_id = u.user_id
                WHERE COALESCE(r.role, u.role) = :admin AND u.is_active"""), {"admin": ROLE_ADMIN}).scalars():
            notifications.add(db, user_id=admin_id, vehicle_id=None, notification_type="PASSWORD_RESET_REQUEST",
                              severity="INFO", title="Password reset requested",
                              message=f"User #{row['user_id']} ({payload.email}) asked for a password reset. "
                                      "Verify their identity, then use Admin > Users > Reset password.",
                              dedupe_key=f"password-reset:{row['user_id']}:{date.today().isoformat()}")
        audit(db, "password_reset_requested", target_id=int(row["user_id"]))
    db.commit()
    return {"message": FORGOT_PASSWORD_MESSAGE}
