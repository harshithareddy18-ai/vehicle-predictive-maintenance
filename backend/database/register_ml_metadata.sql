
BEGIN;

-- Register the three synthetic datasets
INSERT INTO dataset (name, source, version)
VALUES
(
    'Aircraft Telemetry Dataset',
    'Synthetic Aircraft Telemetry CSV',
    '1.0'
),
(
    'Truck Telemetry Dataset',
    'Synthetic Truck Telemetry CSV',
    '1.0'
),
(
    'Electric Vehicle Telemetry Dataset',
    'Synthetic EV Telemetry CSV',
    '1.0'
)
ON CONFLICT (name) DO NOTHING;


-- Register Aircraft models
INSERT INTO ml_model (
    model_name, version, model_type, dataset_id
)
SELECT
    'aircraft_random_forest',
    '1.0',
    'Random Forest',
    dataset_id
FROM dataset
WHERE name = 'Aircraft Telemetry Dataset'
AND NOT EXISTS (
    SELECT 1 FROM ml_model
    WHERE model_name = 'aircraft_random_forest'
);


INSERT INTO ml_model (
    model_name, version, model_type, dataset_id
)
SELECT
    'aircraft_xgboost',
    '1.0',
    'XGBoost',
    dataset_id
FROM dataset
WHERE name = 'Aircraft Telemetry Dataset'
AND NOT EXISTS (
    SELECT 1 FROM ml_model
    WHERE model_name = 'aircraft_xgboost'
);


-- Register Truck models
INSERT INTO ml_model (
    model_name, version, model_type, dataset_id
)
SELECT
    'truck_random_forest',
    '1.0',
    'Random Forest',
    dataset_id
FROM dataset
WHERE name = 'Truck Telemetry Dataset'
AND NOT EXISTS (
    SELECT 1 FROM ml_model
    WHERE model_name = 'truck_random_forest'
);


INSERT INTO ml_model (
    model_name, version, model_type, dataset_id
)
SELECT
    'truck_xgboost',
    '1.0',
    'XGBoost',
    dataset_id
FROM dataset
WHERE name = 'Truck Telemetry Dataset'
AND NOT EXISTS (
    SELECT 1 FROM ml_model
    WHERE model_name = 'truck_xgboost'
);


-- Register EV models
INSERT INTO ml_model (
    model_name, version, model_type, dataset_id
)
SELECT
    'ev_random_forest',
    '1.0',
    'Random Forest',
    dataset_id
FROM dataset
WHERE name = 'Electric Vehicle Telemetry Dataset'
AND NOT EXISTS (
    SELECT 1 FROM ml_model
    WHERE model_name = 'ev_random_forest'
);


INSERT INTO ml_model (
    model_name, version, model_type, dataset_id
)
SELECT
    'ev_xgboost',
    '1.0',
    'XGBoost',
    dataset_id
FROM dataset
WHERE name = 'Electric Vehicle Telemetry Dataset'
AND NOT EXISTS (
    SELECT 1 FROM ml_model
    WHERE model_name = 'ev_xgboost'
);

COMMIT;
