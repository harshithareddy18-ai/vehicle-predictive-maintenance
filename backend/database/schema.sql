
-- ============================================
-- VEHICLE PREDICTIVE MAINTENANCE SYSTEM
-- PostgreSQL Database Schema
-- ============================================

CREATE TABLE IF NOT EXISTS vehicle_type (
    vehicle_type_id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    description TEXT
);

CREATE TABLE IF NOT EXISTS vehicle (
    vehicle_id SERIAL PRIMARY KEY,
    registration_no VARCHAR(50) NOT NULL UNIQUE,
    make VARCHAR(100),
    model_name VARCHAR(100),
    manufacturing_year INT,
    vehicle_type_id INT NOT NULL,
    FOREIGN KEY (vehicle_type_id)
        REFERENCES vehicle_type(vehicle_type_id)
);

CREATE TABLE IF NOT EXISTS component (
    component_id SERIAL PRIMARY KEY,
    component_name VARCHAR(100) NOT NULL,
    installation_date DATE,
    status VARCHAR(50) DEFAULT 'Active',
    vehicle_id INT NOT NULL,
    FOREIGN KEY (vehicle_id)
        REFERENCES vehicle(vehicle_id)
);

CREATE TABLE IF NOT EXISTS dataset (
    dataset_id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    source VARCHAR(255),
    version VARCHAR(50)
);

CREATE TABLE IF NOT EXISTS ml_model (
    model_id SERIAL PRIMARY KEY,
    model_name VARCHAR(100) NOT NULL,
    version VARCHAR(50),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    model_type VARCHAR(100),
    dataset_id INT NOT NULL,
    FOREIGN KEY (dataset_id)
        REFERENCES dataset(dataset_id)
);

CREATE TABLE IF NOT EXISTS prediction (
    prediction_id SERIAL PRIMARY KEY,
    predicted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    risk_score FLOAT NOT NULL,
    predicted_failure VARCHAR(100),
    confidence FLOAT,
    rul_estimate VARCHAR(100),
    vehicle_id INT NOT NULL,
    model_id INT NOT NULL,
    FOREIGN KEY (vehicle_id)
        REFERENCES vehicle(vehicle_id),
    FOREIGN KEY (model_id)
        REFERENCES ml_model(model_id),
    CHECK (risk_score >= 0 AND risk_score <= 1),
    CHECK (confidence IS NULL OR
           (confidence >= 0 AND confidence <= 1))
);

CREATE TABLE IF NOT EXISTS recommendation (
    recommendation_id SERIAL PRIMARY KEY,
    action VARCHAR(255) NOT NULL,
    priority VARCHAR(50),
    explanation TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    prediction_id INT NOT NULL,
    FOREIGN KEY (prediction_id)
        REFERENCES prediction(prediction_id)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS maintenance_record (
    maintenance_id SERIAL PRIMARY KEY,
    vehicle_id INT NOT NULL,
    component_id INT NOT NULL,
    maintenance_date TIMESTAMP NOT NULL,
    maintenance_type VARCHAR(100),
    description TEXT,
    status VARCHAR(50),
    FOREIGN KEY (vehicle_id)
        REFERENCES vehicle(vehicle_id),
    FOREIGN KEY (component_id)
        REFERENCES component(component_id)
);

CREATE TABLE IF NOT EXISTS failure_record (
    failure_id SERIAL PRIMARY KEY,
    vehicle_id INT NOT NULL,
    component_id INT NOT NULL,
    failure_timestamp TIMESTAMP NOT NULL,
    failure_type VARCHAR(100),
    source VARCHAR(100),
    severity VARCHAR(50),
    FOREIGN KEY (vehicle_id)
        REFERENCES vehicle(vehicle_id),
    FOREIGN KEY (component_id)
        REFERENCES component(component_id)
);

-- ============================================
-- INDEXES FOR FASTER DATABASE QUERIES
-- ============================================

CREATE INDEX IF NOT EXISTS idx_vehicle_type
ON vehicle(vehicle_type_id);

CREATE INDEX IF NOT EXISTS idx_component_vehicle
ON component(vehicle_id);

CREATE INDEX IF NOT EXISTS idx_model_dataset
ON ml_model(dataset_id);

CREATE INDEX IF NOT EXISTS idx_prediction_vehicle
ON prediction(vehicle_id);

CREATE INDEX IF NOT EXISTS idx_prediction_model
ON prediction(model_id);

CREATE INDEX IF NOT EXISTS idx_prediction_date
ON prediction(predicted_at);

CREATE INDEX IF NOT EXISTS idx_maintenance_vehicle
ON maintenance_record(vehicle_id);

CREATE INDEX IF NOT EXISTS idx_failure_vehicle
ON failure_record(vehicle_id);

-- ============================================
-- SCHEMA CREATION COMPLETED
-- ============================================
