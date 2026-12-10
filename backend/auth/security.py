"""Password hashing, opaque database-backed sessions and role checks.

Ported from the project's earlier authentication implementation (scrypt
hashes, SHA-256 token digests in ``auth_sessions``) and extended for three
roles. Role values stored in the database:

* ``ADMIN``           - system administrator (one account, enforced by index)
* ``FLEET_OPERATOR``  - shown in the UI as "Fleet Manager"
* ``VEHICLE_OWNER``   - stored in ``user_roles`` (the legacy ``users.role``
                         CHECK constraint only allows the first two values and
                         is intentionally left unchanged)

The effective role is ``COALESCE(user_roles.role, users.role)``.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.database.postgresql import get_db

ROLE_ADMIN = "ADMIN"
ROLE_FLEET_MANAGER = "FLEET_OPERATOR"
ROLE_OWNER = "VEHICLE_OWNER"
ROLE_LABELS = {
    ROLE_ADMIN: "Admin",
    ROLE_FLEET_MANAGER: "Fleet Manager",
    ROLE_OWNER: "Vehicle Owner",
}

MIN_PASSWORD_LENGTH = 12
TOKEN_TTL_HOURS = max(1, min(int(os.getenv("AUTH_SESSION_TTL_HOURS", "8")), 24))
SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 64 * 1024 * 1024

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: int
    email: str
    role: str
    full_name: str | None = None
    account_status: str | None = None

    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, self.role)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_password_strength(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must contain at least {MIN_PASSWORD_LENGTH} characters.")
    if password.strip() != password or not password.strip():
        raise ValueError("Password must not start or end with spaces.")


def hash_password(password: str) -> str:
    validate_password_strength(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R,
        p=SCRYPT_P, dklen=32, maxmem=SCRYPT_MAXMEM,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, n, r, p, salt_hex, digest_hex = encoded.split("$", 5)
        if algorithm != "scrypt":
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.scrypt(
            password.encode("utf-8"), salt=bytes.fromhex(salt_hex),
            n=int(n), r=int(r), p=int(p), dklen=len(expected), maxmem=SCRYPT_MAXMEM,
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, MemoryError, AttributeError):
        return False


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii", errors="ignore")).hexdigest()


def issue_session(db: Session, user_id: int) -> tuple[str, datetime]:
    """Create a session. Only the SHA-256 digest of the token is stored."""
    token = secrets.token_urlsafe(48)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=TOKEN_TTL_HOURS)
    db.execute(text("""
        INSERT INTO auth_sessions (user_id, token_hash, expires_at)
        VALUES (:user_id, :token_hash, :expires_at)
    """), {"user_id": user_id, "token_hash": token_digest(token),
           "expires_at": expires_at.replace(tzinfo=None)})
    return token, expires_at


def revoke_session(db: Session, token: str) -> None:
    db.execute(text("""
        UPDATE auth_sessions SET revoked_at = CURRENT_TIMESTAMP
        WHERE token_hash = :token_hash AND revoked_at IS NULL
    """), {"token_hash": token_digest(token)})


def revoke_all_sessions(db: Session, user_id: int) -> None:
    db.execute(text("""
        UPDATE auth_sessions SET revoked_at = CURRENT_TIMESTAMP
        WHERE user_id = :user_id AND revoked_at IS NULL
    """), {"user_id": user_id})


def audit(db: Session, action: str, actor_id: int | None = None,
          target_id: int | None = None, entity_type: str | None = None,
          entity_id: str | int | None = None, details: dict | None = None) -> None:
    """Record an audit event. Never pass passwords, tokens or secrets in details."""
    import json

    db.execute(text("""
        INSERT INTO auth_audit (actor_user_id, target_user_id, action,
                                entity_type, entity_id, details)
        VALUES (:actor, :target, :action, :entity_type, :entity_id,
                CAST(:details AS JSONB))
    """), {"actor": actor_id, "target": target_id, "action": action[:64],
           "entity_type": entity_type,
           "entity_id": str(entity_id) if entity_id is not None else None,
           "details": json.dumps(details, default=str) if details else None})


# Session timestamps are stored as UTC (TIMESTAMP columns in the live database),
# so expiry is compared with the UTC clock rather than the server's local time.
USER_FROM_TOKEN_SQL = text("""
    SELECT u.user_id, u.email, COALESCE(r.role, u.role) AS role,
           COALESCE(u.full_name, p.full_name) AS full_name, p.account_status
    FROM auth_sessions s
    JOIN users u ON u.user_id = s.user_id
    LEFT JOIN user_roles r ON r.user_id = u.user_id
    LEFT JOIN vehicle_owner_profiles p ON p.user_id = u.user_id
    WHERE s.token_hash = :token_hash
      AND s.revoked_at IS NULL
      AND s.expires_at > (now() AT TIME ZONE 'UTC')
      AND u.is_active = TRUE
""")


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(status_code=401, detail="Authentication required.",
                            headers={"WWW-Authenticate": "Bearer"})
    row = db.execute(USER_FROM_TOKEN_SQL,
                     {"token_hash": token_digest(credentials.credentials)}).mappings().first()
    if row is None:
        raise HTTPException(status_code=401, detail="Session is invalid or expired.",
                            headers={"WWW-Authenticate": "Bearer"})
    return AuthenticatedUser(int(row["user_id"]), row["email"], row["role"],
                             row["full_name"], row["account_status"])


def require_roles(*roles: str):
    allowed = set(roles)

    def dependency(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if user.role not in allowed:
            raise HTTPException(status_code=403, detail="You do not have permission for this action.")
        if user.role == ROLE_OWNER and user.account_status != "ACTIVE":
            raise HTTPException(status_code=403,
                                detail="Your Vehicle Owner account is awaiting administrator approval.")
        return user

    return dependency


require_admin = require_roles(ROLE_ADMIN)
require_fleet_manager = require_roles(ROLE_FLEET_MANAGER)
require_active_owner = require_roles(ROLE_OWNER)
require_any_role = require_roles(ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_OWNER)
