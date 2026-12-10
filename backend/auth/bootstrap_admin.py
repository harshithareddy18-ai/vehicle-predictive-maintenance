"""Create the first administrator. Refuses if an administrator already exists.

    python -m backend.auth.bootstrap_admin

Prompts for the email and password (the password is never echoed, logged or
passed on the command line). It never resets or modifies an existing account.
"""

from __future__ import annotations

import sys
from getpass import getpass

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.auth.schemas import LoginRequest
from backend.auth.security import ROLE_ADMIN, audit, hash_password


class BootstrapError(RuntimeError):
    pass


def create_first_admin(db: Session, email: str, password: str, full_name: str | None = None) -> int:
    """Insert the first Admin in the caller's transaction. Returns the user id."""
    try:
        email = LoginRequest(email=email, password="validation-only").email
    except Exception as error:  # pydantic ValidationError
        raise BootstrapError("Enter a valid administrator email address.") from error
    try:
        encoded = hash_password(password)
    except ValueError as error:
        raise BootstrapError(str(error)) from error
    existing = db.execute(text("""
        SELECT 1 FROM users u LEFT JOIN user_roles r ON r.user_id = u.user_id
        WHERE COALESCE(r.role, u.role) = 'ADMIN' OR u.role = 'ADMIN' LIMIT 1
    """)).first()
    if existing:
        raise BootstrapError("An administrator already exists; bootstrap will not add or reset one.")
    if db.execute(text("SELECT 1 FROM users WHERE lower(email) = :e"), {"e": email}).first():
        raise BootstrapError("This email is already used by another account.")
    admin_id = db.execute(text("""
        INSERT INTO users (email, password_hash, role, is_active, full_name)
        VALUES (:email, :h, 'ADMIN', TRUE, :name) RETURNING user_id
    """), {"email": email, "h": encoded, "name": full_name}).scalar_one()
    db.execute(text("INSERT INTO user_roles (user_id, role) VALUES (:id, :role)"),
               {"id": admin_id, "role": ROLE_ADMIN})
    audit(db, "admin_bootstrapped", target_id=admin_id, entity_type="user", entity_id=admin_id)
    return int(admin_id)


def main() -> int:
    from backend.database.postgresql import SessionLocal

    email = input("Initial administrator email: ").strip()
    name = input("Full name (optional): ").strip() or None
    password = getpass("Password (12+ characters): ")
    if password != getpass("Confirm password: "):
        print("Passwords did not match; no account was created.")
        return 1
    db = SessionLocal()
    try:
        create_first_admin(db, email, password, name)
        db.commit()
    except BootstrapError as error:
        db.rollback()
        print(error)
        return 1
    except Exception:
        db.rollback()
        print("Administrator creation failed; nothing was changed.")
        return 1
    finally:
        db.close()
    print("Administrator created. Sign in through the dashboard.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
