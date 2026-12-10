-- 001: Authentication, roles, vehicle-owner and notification schema.
-- Copied verbatim from the project's earlier auth_migration.sql (newer project copy)
-- so both copies stay compatible with the shared database. The BEGIN/COMMIT wrapper
-- was removed: backend/database/migrate.py runs each migration in one transaction.
-- Every statement is idempotent (IF NOT EXISTS / ON CONFLICT DO NOTHING).
-- Additive authentication schema. Existing fleet/prediction tables are untouched.

CREATE TABLE IF NOT EXISTS users (
    user_id BIGSERIAL PRIMARY KEY,
    email VARCHAR(320) NOT NULL,
    password_hash TEXT NOT NULL,
    role VARCHAR(32) NOT NULL CHECK (role IN ('ADMIN', 'FLEET_OPERATOR')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower_unique ON users (lower(email));
-- The initial bootstrap is intentionally one-time; enforce it even if two
-- bootstrap processes are started concurrently.
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_single_admin
    ON users (role) WHERE role = 'ADMIN';

CREATE TABLE IF NOT EXISTS auth_sessions (
    session_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    token_hash CHAR(64) NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_active
    ON auth_sessions (user_id, expires_at) WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS auth_audit (
    audit_id BIGSERIAL PRIMARY KEY,
    actor_user_id BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    target_user_id BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    action VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_auth_audit_created_at ON auth_audit (created_at DESC);

-- Canonical role extension. The legacy users.role CHECK only allows the two
-- original roles; keep it intact and represent all effective roles here.
CREATE TABLE IF NOT EXISTS user_roles (
    user_id BIGINT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    role VARCHAR(32) NOT NULL CHECK (role IN ('ADMIN', 'FLEET_OPERATOR', 'VEHICLE_OWNER')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO user_roles (user_id, role)
SELECT user_id, role FROM users
ON CONFLICT (user_id) DO NOTHING;
CREATE UNIQUE INDEX IF NOT EXISTS idx_user_roles_single_admin
    ON user_roles (role) WHERE role = 'ADMIN';

CREATE TABLE IF NOT EXISTS vehicle_owner_profiles (
    user_id BIGINT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    full_name VARCHAR(200) NOT NULL,
    phone_number VARCHAR(40),
    account_status VARCHAR(24) NOT NULL DEFAULT 'PENDING_APPROVAL'
        CHECK (account_status IN ('PENDING_APPROVAL', 'ACTIVE', 'REJECTED', 'SUSPENDED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS vehicle_owner_requests (
    request_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    vehicle_id INTEGER NOT NULL REFERENCES vehicle(vehicle_id) ON DELETE RESTRICT,
    request_reason TEXT NOT NULL,
    submitted_vehicle_reference VARCHAR(100),
    status VARCHAR(16) NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
    rejection_reason TEXT,
    internal_review_note TEXT,
    reviewed_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    reviewed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_owner_requests_status_created
    ON vehicle_owner_requests (status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_owner_requests_user_created
    ON vehicle_owner_requests (user_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_owner_request_one_pending_per_vehicle
    ON vehicle_owner_requests (user_id, vehicle_id) WHERE status = 'PENDING';

CREATE TABLE IF NOT EXISTS vehicle_user_assignments (
    assignment_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicle(vehicle_id) ON DELETE RESTRICT,
    assignment_type VARCHAR(24) NOT NULL CHECK (assignment_type IN ('OWNER_PRIMARY')),
    status VARCHAR(16) NOT NULL DEFAULT 'APPROVED' CHECK (status IN ('APPROVED', 'REVOKED')),
    approved_by BIGINT NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
    approved_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_vehicle_single_primary_owner
    ON vehicle_user_assignments (vehicle_id)
    WHERE assignment_type = 'OWNER_PRIMARY' AND status = 'APPROVED';
CREATE INDEX IF NOT EXISTS idx_owner_assignments_user_active
    ON vehicle_user_assignments (user_id, status, vehicle_id);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    vehicle_id INTEGER REFERENCES vehicle(vehicle_id) ON DELETE CASCADE,
    component_id INTEGER REFERENCES component(component_id) ON DELETE SET NULL,
    notification_type VARCHAR(40) NOT NULL,
    severity VARCHAR(16) NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'CRITICAL')),
    title VARCHAR(200) NOT NULL,
    message TEXT NOT NULL,
    deduplication_key VARCHAR(200) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'UNREAD'
        CHECK (status IN ('UNREAD', 'READ', 'ACKNOWLEDGED', 'RESOLVED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    read_at TIMESTAMPTZ,
    resolved_at TIMESTAMPTZ,
    UNIQUE (user_id, deduplication_key)
);
CREATE INDEX IF NOT EXISTS idx_notifications_user_created
    ON notifications (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_vehicle_created
    ON notifications (vehicle_id, created_at DESC);

