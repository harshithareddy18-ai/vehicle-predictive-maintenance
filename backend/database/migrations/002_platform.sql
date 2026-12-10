-- 002: Role-based platform extensions (fleets, telemetry uploads, risk-aware
-- predictions, richer notifications, maintenance cost fields, audit details).
--
-- ADDITIVE ONLY: new tables, new NULLABLE columns, new indexes and CHECK
-- constraints on the new columns. No table, column, constraint or row is
-- dropped or rewritten. Existing rows get NULL in every new column.
-- Every statement is idempotent so the migration can be re-run safely.

-- ---------------------------------------------------------------- users
ALTER TABLE users ADD COLUMN IF NOT EXISTS full_name VARCHAR(200);

-- ---------------------------------------------------------------- fleets
CREATE TABLE IF NOT EXISTS fleet (
    fleet_id BIGSERIAL PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    description TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_fleet_name_lower_unique ON fleet (lower(name));

-- A fleet manager (users with effective role FLEET_OPERATOR) may be granted
-- one or more fleets by an Admin. Access is only through these rows.
CREATE TABLE IF NOT EXISTS fleet_manager_assignment (
    fleet_id BIGINT NOT NULL REFERENCES fleet(fleet_id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    granted_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    granted_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (fleet_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_fleet_manager_user ON fleet_manager_assignment (user_id);

-- ---------------------------------------------------------------- vehicle
ALTER TABLE vehicle ADD COLUMN IF NOT EXISTS fleet_id BIGINT REFERENCES fleet(fleet_id) ON DELETE SET NULL;
ALTER TABLE vehicle ADD COLUMN IF NOT EXISTS operating_status VARCHAR(32);
ALTER TABLE vehicle ADD COLUMN IF NOT EXISTS registered_at TIMESTAMPTZ;
ALTER TABLE vehicle ADD COLUMN IF NOT EXISTS registered_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL;
-- Default applies to newly inserted rows only; existing rows keep NULL.
ALTER TABLE vehicle ALTER COLUMN registered_at SET DEFAULT CURRENT_TIMESTAMP;
CREATE INDEX IF NOT EXISTS idx_vehicle_fleet ON vehicle (fleet_id);

-- ---------------------------------------------------------------- telemetry uploads
-- Metadata only. Raw files are stored on the server outside any public
-- directory; validated rows are stored once, in MongoDB telemetry_records.
CREATE TABLE IF NOT EXISTS telemetry_upload (
    upload_id UUID PRIMARY KEY,
    vehicle_id INTEGER NOT NULL REFERENCES vehicle(vehicle_id) ON DELETE RESTRICT,
    uploaded_by BIGINT NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
    original_filename VARCHAR(255) NOT NULL,
    stored_filename VARCHAR(255) NOT NULL,
    file_size_bytes INTEGER NOT NULL CHECK (file_size_bytes >= 0),
    sha256 CHAR(64) NOT NULL,
    domain VARCHAR(16) NOT NULL CHECK (domain IN ('aircraft', 'truck', 'ev')),
    total_rows INTEGER NOT NULL DEFAULT 0 CHECK (total_rows >= 0),
    valid_rows INTEGER NOT NULL DEFAULT 0 CHECK (valid_rows >= 0),
    status VARCHAR(16) NOT NULL
        CHECK (status IN ('VALIDATED', 'REJECTED', 'PROCESSED', 'FAILED')),
    validation_errors JSONB NOT NULL DEFAULT '[]'::jsonb,
    model_type VARCHAR(32),
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    processed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_upload_vehicle_created ON telemetry_upload (vehicle_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_upload_user_created ON telemetry_upload (uploaded_by, created_at DESC);
-- The same file cannot be processed twice for the same vehicle.
CREATE UNIQUE INDEX IF NOT EXISTS idx_upload_processed_file_once
    ON telemetry_upload (vehicle_id, sha256) WHERE status = 'PROCESSED';

-- ---------------------------------------------------------------- prediction
ALTER TABLE prediction ADD COLUMN IF NOT EXISTS upload_id UUID REFERENCES telemetry_upload(upload_id) ON DELETE SET NULL;
ALTER TABLE prediction ADD COLUMN IF NOT EXISTS requested_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL;
ALTER TABLE prediction ADD COLUMN IF NOT EXISTS owner_user_id BIGINT REFERENCES users(user_id) ON DELETE SET NULL;
ALTER TABLE prediction ADD COLUMN IF NOT EXISTS component_id INTEGER REFERENCES component(component_id) ON DELETE SET NULL;
ALTER TABLE prediction ADD COLUMN IF NOT EXISTS risk_level VARCHAR(16);
ALTER TABLE prediction ADD COLUMN IF NOT EXISTS health_score DOUBLE PRECISION;
ALTER TABLE prediction ADD COLUMN IF NOT EXISTS assessment JSONB;
CREATE UNIQUE INDEX IF NOT EXISTS idx_prediction_one_per_upload ON prediction (upload_id) WHERE upload_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_prediction_vehicle_date ON prediction (vehicle_id, predicted_at DESC);
CREATE INDEX IF NOT EXISTS idx_prediction_risk_level ON prediction (risk_level);

-- ---------------------------------------------------------------- notifications
ALTER TABLE notifications ADD COLUMN IF NOT EXISTS risk_level VARCHAR(16);
ALTER TABLE notifications ADD COLUMN IF NOT EXISTS prediction_id INTEGER REFERENCES prediction(prediction_id) ON DELETE SET NULL;
ALTER TABLE notifications ADD COLUMN IF NOT EXISTS recommended_action TEXT;
CREATE INDEX IF NOT EXISTS idx_notifications_user_status ON notifications (user_id, status);

-- ---------------------------------------------------------------- maintenance
ALTER TABLE maintenance_record ADD COLUMN IF NOT EXISTS cost NUMERIC(12, 2);
ALTER TABLE maintenance_record ADD COLUMN IF NOT EXISTS currency CHAR(3);
ALTER TABLE maintenance_record ADD COLUMN IF NOT EXISTS next_due_date DATE;
ALTER TABLE maintenance_record ADD COLUMN IF NOT EXISTS created_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL;
ALTER TABLE maintenance_record ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ;
ALTER TABLE maintenance_record ALTER COLUMN created_at SET DEFAULT CURRENT_TIMESTAMP;
ALTER TABLE maintenance_record ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ;

-- ---------------------------------------------------------------- audit details
ALTER TABLE auth_audit ADD COLUMN IF NOT EXISTS entity_type VARCHAR(40);
ALTER TABLE auth_audit ADD COLUMN IF NOT EXISTS entity_id VARCHAR(100);
ALTER TABLE auth_audit ADD COLUMN IF NOT EXISTS details JSONB;

-- ---------------------------------------------------------------- CHECK constraints on NEW columns
-- (PostgreSQL has no ADD CONSTRAINT IF NOT EXISTS, so guard by name.)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'vehicle_operating_status_check') THEN
        ALTER TABLE vehicle ADD CONSTRAINT vehicle_operating_status_check CHECK (
            operating_status IS NULL OR operating_status IN
            ('ACTIVE', 'IN_MAINTENANCE', 'OUT_OF_SERVICE', 'RETIRED'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'prediction_risk_level_check') THEN
        ALTER TABLE prediction ADD CONSTRAINT prediction_risk_level_check CHECK (
            risk_level IS NULL OR risk_level IN ('HEALTHY', 'MODERATE', 'HIGH', 'CRITICAL'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'prediction_health_score_check') THEN
        ALTER TABLE prediction ADD CONSTRAINT prediction_health_score_check CHECK (
            health_score IS NULL OR (health_score >= 0 AND health_score <= 100));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'notifications_risk_level_check') THEN
        ALTER TABLE notifications ADD CONSTRAINT notifications_risk_level_check CHECK (
            risk_level IS NULL OR risk_level IN ('HEALTHY', 'MODERATE', 'HIGH', 'CRITICAL'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'maintenance_cost_check') THEN
        ALTER TABLE maintenance_record ADD CONSTRAINT maintenance_cost_check CHECK (
            cost IS NULL OR cost >= 0);
    END IF;
END $$;
