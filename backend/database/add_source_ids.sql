
ALTER TABLE vehicle_type
ADD COLUMN IF NOT EXISTS source_vehicle_type_id VARCHAR(50);

ALTER TABLE vehicle
ADD COLUMN IF NOT EXISTS source_vehicle_id VARCHAR(50);

ALTER TABLE component
ADD COLUMN IF NOT EXISTS source_component_id VARCHAR(100);

ALTER TABLE maintenance_record
ADD COLUMN IF NOT EXISTS source_maintenance_id VARCHAR(100);

ALTER TABLE failure_record
ADD COLUMN IF NOT EXISTS source_failure_id VARCHAR(100);

CREATE UNIQUE INDEX IF NOT EXISTS idx_vehicle_type_source_id
ON vehicle_type(source_vehicle_type_id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_vehicle_source_id
ON vehicle(source_vehicle_id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_component_source_id
ON component(source_component_id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_maintenance_source_id
ON maintenance_record(source_maintenance_id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_failure_source_id
ON failure_record(source_failure_id);
