# Vehicle Service & Predictive Maintenance System

A role-based vehicle service and predictive maintenance platform for **aircraft, trucks and electric
vehicles (EVs)**. **Admins**, **Fleet Managers** and **Vehicle Owners** sign in to their own
dashboards. Owners register vehicles and upload telemetry CSVs, and the existing trained
**Random Forest** / **XGBoost** models predict whether the monitored component will fail **within
the next 24 hours**. Each prediction is turned into a risk level, a 0–100 health score,
recommendations and in-app alerts. Fleet data and predictions live in **PostgreSQL**, telemetry in
**MongoDB**. The UI is **Streamlit** and all platform features go through a **FastAPI** backend.

> BTech Computer Science (AI/ML) individual project.

---

## Contents

1. [Project overview](#1-project-overview)
2. [Problem statement](#2-problem-statement)
3. [Objectives](#3-objectives)
4. [Supported vehicle domains](#4-supported-vehicle-domains)
5. [System architecture](#5-system-architecture)
6. [Technology stack](#6-technology-stack)
7. [Directory structure](#7-directory-structure)
8. [Datasets](#8-datasets)
9. [ML models](#9-ml-models)
10. [Model inference workflow](#10-model-inference-workflow)
11. [Database design](#11-database-design)
12. [Backend API](#12-backend-api)
13. [Dashboard](#13-dashboard)
14. [Installation on macOS](#14-installation-on-macos-apple-silicon)
15. [Environment configuration](#15-environment-configuration)
16. [Docker setup](#16-docker-setup)
17. [Database initialization (first time only)](#17-database-initialization-first-time-only)
18. [Launching the backend](#18-launching-the-backend)
19. [Launching the dashboard](#19-launching-the-dashboard)
20. [API testing examples](#20-api-testing-examples)
21. [Troubleshooting](#21-troubleshooting)
22. [Running the tests](#22-running-the-tests)
23. [Safety notes: saved models and existing databases](#23-safety-notes-saved-models-and-existing-databases)
24. [Roles and permissions](#24-roles-and-permissions)
25. [Telemetry CSV upload workflow](#25-telemetry-csv-upload-workflow)
26. [Risk levels, health score and recommendations](#26-risk-levels-health-score-and-recommendations)
27. [Notifications](#27-notifications)
28. [Database migrations](#28-database-migrations)
29. [Known limitations](#29-known-limitations)

---

## 1. Project overview

The system combines a relational database (fleet, components, maintenance, failures, ML model
registry, predictions), a document database (high-volume sensor telemetry and prediction event
logs), six trained classifiers (two per domain) and two user-facing applications:

* **FastAPI backend**: validates sensor readings, runs the selected model, and stores each
  prediction in PostgreSQL (system of record) and MongoDB (event log).
* **Streamlit dashboard**: fleet overview, vehicle diagnostics, telemetry, failure intelligence,
  maintenance control and model analytics.

## 2. Problem statement

Unplanned component failures in aircraft, heavy trucks and EVs are expensive and can be unsafe.
Time-based maintenance either replaces parts too early or misses failures that develop between
inspections. The goal is to use sensor telemetry to estimate, per component, the probability of
failure within the next 24 hours, so maintenance can be scheduled before a breakdown.

## 3. Objectives

* Design a normalized PostgreSQL schema for fleet, component, maintenance, failure, model and prediction data.
* Store time-series telemetry in MongoDB, linked to PostgreSQL by source vehicle/component IDs.
* Train and evaluate Random Forest and XGBoost classifiers per vehicle domain with a vehicle-wise train/validation/test split.
* Serve predictions through a validated REST API and persist every prediction.
* Visualize fleet health, risk scores and model performance in an interactive dashboard.

## 4. Supported vehicle domains

| Domain     | API value  | Example component | Domain-specific sensors |
|------------|------------|-------------------|-------------------------|
| Aircraft   | `aircraft` | Turbofan engine   | fuel flow, oil pressure, exhaust gas temperature, core speed |
| Truck      | `truck`    | Air brake system  | air leak rate, brake pressure, engine RPM, fuel rate |
| Electric vehicle | `ev` | Battery / drivetrain | battery voltage, state of charge, state of health, charge current, motor RPM |

## 5. System architecture

```text
                ┌───────────────────────────┐
                │   Streamlit dashboard     │  http://localhost:8501
                │   dashboard/app.py        │
                └──────┬──────────────┬─────┘
                       │ SQL (read)   │ queries (read)
┌──────────────┐       ▼              ▼
│ API client / │   ┌──────────┐   ┌──────────┐
│ Swagger UI   │   │PostgreSQL│   │ MongoDB  │
└──────┬───────┘   │  16      │   │  7       │
       │ HTTP      │ :5432    │   │ :27018   │
       ▼           └────▲─────┘   └────▲─────┘
┌───────────────────────┴──────────────┴─────┐
│ FastAPI backend  (backend/main.py) :8000   │
│  └ predictive_service.py ──► ml_models/saved_models/*.joblib
└────────────────────────────────────────────┘
```

Configuration for every component is read from the project-root `.env` by `backend/config.py`.

## 6. Technology stack

| Layer          | Technology (pinned version) |
|----------------|-----------------------------|
| Language       | Python 3.11 |
| API            | FastAPI 0.165, Uvicorn 0.54, Pydantic 2.14 |
| Dashboard      | Streamlit 1.67, Plotly 7.1 |
| Relational DB  | PostgreSQL 16 via SQLAlchemy 2.1 + psycopg 3.3 |
| Document DB    | MongoDB 7 via PyMongo 4.20 |
| ML             | scikit-learn 1.9.1, XGBoost 3.2.0, NumPy 2.4.6, joblib 1.6.0, pandas 3.1.1 |
| Reports        | Matplotlib, Seaborn |
| Tests          | pytest, httpx |
| Containers     | Docker Desktop, Docker Compose |

## 7. Directory structure

```text
vehicle-predictive-maintenance/
├── backend/
│   ├── config.py                 # .env loading, PostgreSQL/MongoDB settings, secret masking
│   ├── main.py                   # FastAPI application and endpoints
│   ├── predictive_service.py     # model loading, validation and inference
│   ├── schemas.py                # Pydantic request/response models
│   └── database/
│       ├── postgresql.py         # SQLAlchemy engine/session (pool_pre_ping)
│       ├── mongodb.py            # MongoDB client
│       ├── schema.sql            # PostgreSQL tables and indexes
│       ├── add_source_ids.sql    # source_* ID columns linking CSV/MongoDB IDs
│       ├── register_ml_metadata.sql  # registers the 3 datasets and 6 models
│       ├── initialize_db.py      # FIRST-TIME: applies schema.sql + add_source_ids.sql
│       ├── import_master_data.py # FIRST-TIME: loads master_data CSVs into PostgreSQL
│       ├── import_telemetry.py   # FIRST-TIME: loads telemetry CSVs into MongoDB
│       └── test_connections.py   # read-only connectivity check
├── dashboard/app.py              # Streamlit command-center dashboard
├── datasets/
│   ├── aircraft/ truck/ ev/      # synthetic telemetry (3 × 3,000 rows)
│   ├── master_data/              # vehicle types, vehicles, components, maintenance, failures
│   └── documentation/            # dataset summary
├── ml_models/
│   ├── data/                     # per-domain training tables exported from MongoDB
│   ├── saved_models/             # the six trained .joblib models (DO NOT OVERWRITE)
│   ├── reports/                  # evaluation plots, feature importance, model comparison
│   ├── prepare_data.py           # MongoDB → ml_models/data (won't overwrite without --overwrite)
│   ├── train.py                  # training (refuses to overwrite existing models)
│   ├── evaluate.py, feature_analysis.py
│   └── verify_models.py          # read-only model verification
├── preprocessing/                # dataset inspection, visualization, validate_datasets.py
├── notebooks/data_analysis.ipynb
├── tests/                        # pytest suite
├── docker-compose.yml
├── requirements.txt
├── pytest.ini
├── .env.example                  # configuration template (no real credentials)
└── README.md
```

## 8. Datasets

All telemetry is **synthetic**, generated for this project. Every row is one sensor snapshot of
one component, every 4 hours.

| File | Rows | Description |
|------|------|-------------|
| `datasets/aircraft/aircraft_telemetry_synthetic.csv` | 3,000 | 12 aircraft, turbofan sensors |
| `datasets/truck/truck_telemetry_synthetic.csv` | 3,000 | 12 trucks, air-brake/engine sensors |
| `datasets/ev/ev_telemetry_synthetic.csv` | 3,000 | 12 EVs, battery/motor sensors |
| `datasets/master_data/vehicle_types.csv` | 3 | `VT-AIR`, `VT-TRK`, `VT-EV` |
| `datasets/master_data/vehicles.csv` | 36 | registration, make, model, year |
| `datasets/master_data/components.csv` | 36 | one monitored component per vehicle |
| `datasets/master_data/maintenance_records.csv` | 36 | maintenance history |
| `datasets/master_data/failure_records.csv` | 24 | historical failures with severity |
| `ml_models/data/{aircraft,truck,ev}_data.csv` | 3,000 each | model training tables (IDs, target, model features) |

Common telemetry columns: `record_id, vehicle_id, component_id, timestamp, operating_hours,
operating_load, speed_kmh, component_temperature_c, vibration_mm_s, system_pressure_bar,
sensor_domain, failure_within_next_24h, failure_type, anomaly_label`, plus the domain-specific
sensors in section 4.

**Target:** `failure_within_next_24h` (1 = the component fails within 24 h). The data has about 6.9 % positives
(aircraft 206 / 3,000, truck 206 / 3,000, EV 207 / 3,000).

Validate every CSV read-only (existence, non-zero size, columns, missing values, target, ID
consistency with master data, feature types):

```bash
python preprocessing/validate_datasets.py
```

## 9. ML models

Six trained models are stored in `ml_models/saved_models/`:

| Domain | Random Forest | XGBoost | Features |
|--------|---------------|---------|----------|
| Aircraft | `aircraft_random_forest.joblib` | `aircraft_xgboost.joblib` | 10 |
| Truck | `truck_random_forest.joblib` | `truck_xgboost.joblib` | 10 |
| EV | `ev_random_forest.joblib` | `ev_xgboost.joblib` | 11 |

* **Split:** vehicle-wise, so no vehicle appears in more than one split. Vehicles 1–6, 8 and 11 are used for training, 7 and 9 for validation, 10 and 12 for test.
* **Inputs:** the numeric sensor features only. IDs, timestamp, target, `failure_type`,
  `anomaly_label` and `sensor_domain` are excluded.
* **Output:** class `1` = failure within 24 h, plus the probability of class 1.
* **Evaluation:** `ml_models/reports/model_comparison.csv`, ROC/PR curves and confusion matrices in
  `ml_models/reports/evaluation/`, feature importance in `ml_models/reports/feature_importance/`.

> Note: the recorded test metrics are 1.0 for all six models. With synthetic data this usually means
> the failure signal is very easy to separate. Discuss it as a limitation rather than as real-world accuracy.

Verify all six artifacts **read-only** (loads them, checks class 1 and feature names, prints library versions):

```bash
python ml_models/verify_models.py
```

## 10. Model inference workflow

1. `POST /predict` receives `vehicle_id`, `component_id`, `domain`, `model_type`, `sensor_data`.
2. Pydantic rejects unknown fields, unsupported domains/model types and non-numeric readings (HTTP 422).
3. `predictive_service` checks that every required sensor is present and finite (HTTP 400 lists missing features).
4. The model is loaded lazily from an absolute path and cached per process. Missing or corrupted
   artifacts and library-version mismatches produce a clear HTTP 503 that names the file.
5. Features are reordered to the model's own training order (`feature_names_in_`).
6. `predict` gives the class, and `predict_proba` gives the probability of **class 1**, located through `classes_`.
7. The prediction is inserted into PostgreSQL `prediction` (linked to vehicle, component and registered
   model) and committed. Unknown vehicle, component or model returns HTTP 404 and is rolled back.
8. An event document is written to MongoDB `prediction_events`. If MongoDB is down, this is logged,
   and the committed PostgreSQL record and the response are unaffected.

## 11. Database design

### PostgreSQL (`vehicle_db`)

| Table | Key columns | Purpose |
|-------|-------------|---------|
| `vehicle_type` | `vehicle_type_id`, `name`, `source_vehicle_type_id` | Aircraft / Truck / Electric Vehicle |
| `vehicle` | `vehicle_id`, `registration_no`, `vehicle_type_id` FK, `source_vehicle_id` | fleet register |
| `component` | `component_id`, `vehicle_id` FK, `status`, `source_component_id` | monitored components |
| `maintenance_record` | `vehicle_id` FK, `component_id` FK, `maintenance_date`, `status` | maintenance history |
| `failure_record` | `vehicle_id` FK, `component_id` FK, `failure_timestamp`, `severity` | failure history |
| `dataset` | `dataset_id`, `name` (unique) | training datasets |
| `ml_model` | `model_id`, `model_name`, `model_type`, `dataset_id` FK | model registry |
| `prediction` | `vehicle_id` FK, `model_id` FK, `risk_score` (0–1), `predicted_failure`, `confidence` | stored predictions |
| `recommendation` | `prediction_id` FK (cascade) | maintenance actions per prediction |

`source_*` columns (from `add_source_ids.sql`, unique-indexed) hold the human-readable IDs used in
the CSVs and MongoDB, for example `TRUCK-001` and `TRUCK-001-C1`.

### MongoDB (`vehicle_telemetry`)

* `telemetry_records`: one document per CSV row (`_id` = `record_id`) with a `sensor_data` sub-document;
  indexes on `record_id` (unique), `(vehicle_id, timestamp)` and `failure_within_next_24h`.
* `prediction_events`: one document per API prediction (inputs, outputs, timestamp, PostgreSQL id).

## 12. Backend API

Full, interactive documentation is at **`/docs`** (Swagger). Press **Authorize** and paste the
`access_token` from `POST /auth/login`. Every endpoint except `/`, `/health`, `/auth/login`,
`/auth/register` and `/auth/forgot-password` needs `Authorization: Bearer <token>`.

| Area | Endpoints |
|------|-----------|
| Service | `GET /`, `GET /health` |
| Auth | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/change-password`, `POST /auth/register` (owner sign-up, needs Admin approval), `POST /auth/forgot-password` |
| Admin | `GET /admin/overview`; users `GET/POST /admin/users`, `PATCH /admin/users/{id}`, `POST …/reset-password`, `POST …/owner-status`; `GET /admin/audit`; fleets `GET/POST /admin/fleets`, `PATCH /admin/fleets/{id}`, `PUT/DELETE /admin/fleets/{id}/managers/{user_id}`; vehicles `GET /admin/vehicles`, `PUT /admin/vehicles/{vid}/fleet`, `PUT /admin/vehicles/{vid}/owner`; monitoring `GET /admin/predictions`, `/admin/notifications`, `/admin/uploads`, `/admin/maintenance`, `/admin/models`, `/admin/system-health` |
| Fleet Manager | `GET /fleet/fleets`, `GET /fleet/overview`, `GET /fleet/vehicles` (filters: category, risk_level, health, maintenance, search) |
| Vehicle Owner | `GET /owner/overview`, `GET /owner/vehicles`, `POST /owner/vehicles` (register) |
| Vehicles (any role, scoped) | `GET /vehicles`, `GET/PATCH /vehicles/{vid}`, `GET /vehicles/{vid}/predictions[/{pid}]`, `GET /vehicles/{vid}/telemetry`, `GET/POST /vehicles/{vid}/maintenance`, `GET /vehicles/{vid}/passport`, `GET/POST /vehicles/{vid}/uploads`, `GET /vehicles/{vid}/uploads/{upload_id}`, `POST /vehicles/{vid}/uploads/{upload_id}/process` |
| Telemetry help | `GET /telemetry/categories`, `GET /telemetry/templates/{category}`, `GET /telemetry/samples/{category}?scenario=normal\|failure` |
| Notifications | `GET /notifications`, `GET /notifications/unread-count`, `POST /notifications/{id}/read`, `POST /notifications/read-all` |
| Legacy | `POST /predict` (single reading), `GET /predictions/{vehicle_id}` |

**Change for existing callers:** `POST /predict` and `GET /predictions/{vehicle_id}` now require
sign-in and only accept vehicles in the caller's scope. Their request and response bodies are
unchanged, apart from new optional response fields (`prediction_id`, `risk_level`, `risk_label`,
`health_score`).

All SQL uses bound parameters. Writes run in one transaction and are rolled back on failure.

## 13. Dashboard

`streamlit run dashboard/app.py` opens a sign-in page with branding, a show/hide password field,
validation messages, a loading spinner, "Forgot password?" and owner sign-up. After sign-in the
sidebar shows only the pages for your role. The header has a 🔔 notification bell (unread count,
severity icon and label, link to the vehicle, mark read, mark all read) and an account menu.

* **Admin:** Overview, User Management, Fleet Management, Vehicle Management (owner and fleet of
  every vehicle), Prediction Monitoring, All Notifications, Maintenance Records, Dataset & Uploads,
  ML Model Status, System Health, and **Classic Analytics** (the original six analytics pages).
* **Fleet Manager:** Fleet Overview (cards, charts, upcoming maintenance) and Fleet Vehicles
  (filters by category, risk, health and maintenance, plus a link to vehicle detail).
* **Vehicle Owner:** My Vehicles, Add New Vehicle, Upload Telemetry, Prediction Results,
  Prediction History, Vehicle Health, Maintenance History, Recommendations, Notifications and
  Maintenance Passport.
* **Everyone:** Vehicle Detail, Notifications and Account (change password).

The dashboard calls the API at `VPM_API_URL` (default `http://127.0.0.1:8000`), so the backend
enforces every permission. Only *Classic Analytics* reads the databases directly, and it renders
only for a signed-in Admin. If a database is unreachable, it shows **UNAVAILABLE** instead of
misleading zeros.

## 14. Installation on macOS (Apple Silicon)

Prerequisites: Python 3.11 (`python3.11 --version`), Docker Desktop (running), VS Code (optional).

```bash
cd "/path/to/vehicle-predictive-maintenance"
python3.11 -m venv .venv          # or: python3 -m venv .venv, if python3 is 3.11
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

`requirements.txt` pins the exact versions the saved models were verified with. Do not upgrade
scikit-learn, XGBoost, NumPy or joblib on their own (see section 23).

In VS Code choose **Python: Select Interpreter → .venv**.

## 15. Environment configuration

```bash
cp .env.example .env      # only if you do not already have a .env
```

Then edit `.env`. Values must match `docker-compose.yml` for a local setup.

| Variable | Required | Notes |
|----------|----------|-------|
| `POSTGRES_URL` | option A | full URL, e.g. `postgresql+psycopg://user:pass@localhost:5432/vehicle_db`. Used if set |
| `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | option B | URL is built for you. Special characters in the password are encoded automatically |
| `MONGO_URL` (or alias `MONGO_URI`) | yes | e.g. `mongodb://user:pass@localhost:27018/?authSource=admin` (note host port **27018**) |
| `MONGO_DATABASE` | no | default `vehicle_telemetry` |
| `POSTGRES_CONNECT_TIMEOUT`, `MONGO_TIMEOUT_MS` | no | defaults: 5 s and 5000 ms |

The `.env` file is found by absolute path (project root), so commands work from any directory.
Variables already set in your shell override `.env`. Error messages name missing variables but never
print passwords or full connection URLs. `.env` is git-ignored: never commit it.

## 16. Docker setup

`docker-compose.yml` runs `postgres:16` (container `vehicle_postgres`, port 5432) and `mongo:7`
(container `vehicle_mongodb`, host port 27018 → 27017) with named volumes for persistent data.

Credentials are **not** stored in `docker-compose.yml`. Compose reads them from the project-root
`.env` (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `MONGO_INITDB_ROOT_USERNAME`,
`MONGO_INITDB_ROOT_PASSWORD`) and stops with an error if one is missing. These values only take
effect when a volume is first created. Changing them later does **not** change an existing
database's password. Keep them identical to `POSTGRES_URL` / `MONGO_URL`.

```bash
docker compose up -d        # start (or keep) the existing containers. Data in the volumes is kept
docker compose ps           # check status. PostgreSQL should become "healthy"
docker compose stop         # stop without removing anything
```

The compose file pins `name: vehicle-predictive-maintenance`, so the volumes are always
`vehicle-predictive-maintenance_postgres_data` and `vehicle-predictive-maintenance_mongo_data`,
whatever the project folder is called. **Never** run `docker compose down -v`, `docker volume rm`
or `docker system prune --volumes`: they delete the databases.

## 17. Database initialization (first time only)

> **Skip this section if your databases already contain data.** Check first:
> `python backend/database/test_connections.py`. To start an already-initialized database,
> `docker compose up -d` is all you need.
> Each script below refuses to run if it finds existing data, unless you add `--force`.

Run these on a brand-new, empty database, in this order:

```bash
docker compose up -d
python backend/database/initialize_db.py          # schema.sql + add_source_ids.sql
python backend/database/import_master_data.py     # vehicle types, vehicles, components, maintenance, failures
docker exec -i vehicle_postgres psql -U <postgres-user> -d vehicle_db \
    < backend/database/register_ml_metadata.sql   # registers 3 datasets + 6 models (idempotent)
python backend/database/import_telemetry.py       # 9,000 telemetry documents into MongoDB
python -m backend.database.migrate --apply         # platform tables (see section 28)
python -m backend.auth.bootstrap_admin             # create the first Admin (prompts; refuses if one exists)
python backend/database/test_connections.py       # verify
```

For an **existing** database you only need the migration step: run
`python -m backend.database.migrate` (dry run) and then `--apply`. Back up first (section 28).

## 18. Launching the backend

```bash
source .venv/bin/activate
python -m uvicorn backend.main:app --reload
```

API: <http://localhost:8000>, Swagger: <http://localhost:8000/docs>.
If port 8000 is taken, use `--port 8001` and start the dashboard with `VPM_API_URL=http://127.0.0.1:8001`.

## 19. Launching the dashboard

In a second terminal, with the backend running:

```bash
source .venv/bin/activate
streamlit run dashboard/app.py                     # VPM_API_URL=http://127.0.0.1:8001 if needed
```

Dashboard: <http://localhost:8501> (add `--server.port 8502` if 8501 is in use).
Sign in with an existing account. Admins create Fleet Manager and Owner accounts under
*User Management*, and owners can also sign up from the login page (an Admin must approve them).

## 20. API testing examples

```bash
curl http://localhost:8000/
curl -i http://localhost:8000/health
read -rs PW   # type your password (not echoed, not stored in shell history)
TOKEN=$(curl -s -X POST http://localhost:8000/auth/login -H "Content-Type: application/json" \
  -d "{\"email\": \"you@example.com\", \"password\": \"$PW\"}" | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/predictions/TRUCK-001
```

Upload and score a telemetry CSV (as the vehicle's owner, its fleet manager or an Admin):

```bash
curl -H "Authorization: Bearer $TOKEN" -F "file=@trip.csv" http://localhost:8000/vehicles/TRUCK-U00037/uploads
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"model_type": "xgboost"}' \
  http://localhost:8000/vehicles/TRUCK-U00037/uploads/<upload_id>/process
```

Single-reading prediction (this **stores a new prediction record** in your database):

```bash
curl -X POST http://localhost:8000/predict \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{
        "vehicle_id": "TRUCK-001",
        "component_id": "TRUCK-001-C1",
        "domain": "truck",
        "model_type": "xgboost",
        "sensor_data": {
          "air_leak_rate_l_min": 1.5383, "operating_load": 0.7773,
          "vibration_mm_s": 1.3936, "system_pressure_bar": 9.4677,
          "brake_pressure_bar": 8.9024, "operating_hours": 0.0,
          "component_temperature_c": 89.96, "engine_rpm": 1623.94,
          "fuel_rate_l_100km": 29.591, "speed_kmh": 61.154
        }
      }'
```

Response shape:

```json
{"vehicle_id": "TRUCK-001", "component_id": "TRUCK-001-C1", "domain": "truck",
 "model_type": "xgboost", "failure_prediction": 0, "failure_probability": 0.0056,
 "prediction_status": "NORMAL", "message": "The model does not predict a failure within the next 24 hours."}
```

Required `sensor_data` keys per domain are listed in `DOMAIN_FEATURES` in
`backend/predictive_service.py`. A request with missing keys returns HTTP 400 listing them.

## 21. Troubleshooting

| Symptom | Cause / fix |
|---------|-------------|
| `ConfigurationError: PostgreSQL is not configured…` | `.env` missing or incomplete. Copy `.env.example` and fill it in |
| `/health` returns 503 / dashboard shows OFFLINE | containers not running: `docker compose up -d`, then `docker compose ps` |
| MongoDB connection timeout | URL must use host port **27018** and `?authSource=admin` |
| `docker compose up` creates new, empty databases | the compose file must keep `name: vehicle-predictive-maintenance`. Check with `docker volume ls` |
| `Container name "/vehicle_postgres" is already in use` | another copy of the project started the containers. With the pinned name both copies share them. Run `docker compose ps` |
| `Address already in use` on 8000 / 8501 | another server is running. Stop it, or use `--port 8001` / `--server.port 8502` |
| HTTP 503 `Model … could not be loaded` | library versions differ from `requirements.txt`. Reinstall into `.venv`, then run `python ml_models/verify_models.py` |
| HTTP 503 `Model file not found` / `empty` | restore the artifact from your backup. Models are never regenerated automatically |
| HTTP 404 on `/predict` | vehicle/component IDs unknown, component not on that vehicle, or model not registered in `ml_model` |
| `ModuleNotFoundError: backend` | run commands from the project root, or use the script paths shown in this README |
| Dashboard: "The backend API is not reachable" | start uvicorn (section 18), or set `VPM_API_URL` to its address |
| HTTP 401 after a while | sessions expire after `AUTH_SESSION_TTL_HOURS` (default 8). Sign in again |
| Owner gets "awaiting administrator approval" | an Admin must approve the account under *User Management* |
| Fleet Manager sees no vehicles | an Admin must assign a fleet to them and vehicles to that fleet |
| `schema_migrations` reports `CHANGED SINCE APPLIED` | an applied migration file was edited. Restore it and add a new numbered migration instead |

## 22. Running the tests

```bash
source .venv/bin/activate
python -m pytest                       # unit tests: no database needed, no real data touched
VPM_INTEGRATION=1 python -m pytest     # also run read-only checks against the live databases
scripts/run_platform_tests.sh          # role-based platform tests on DISPOSABLE databases
```

* **Unit mode** ignores `.env` and points both databases at an unreachable address.
* **Integration mode** uses only `SELECT`, `EXPLAIN` and `ping`, so it writes nothing.
* **Platform mode** starts two throwaway containers (`vpm_test_postgres` on 127.0.0.1:55432,
  `vpm_test_mongo` on 127.0.0.1:57017, removed when stopped) and builds the schema and master data
  in them. It then runs `tests/test_platform_api.py` and `tests/test_platform_dashboard.py`: auth,
  RBAC and ownership, CSV validation, prediction storage, notifications, fleets, maintenance, admin
  and every dashboard page. A guard refuses to run against the default ports or a database whose
  name lacks `test`.

## 23. Safety notes: saved models and existing databases

* **Saved models** (`ml_models/saved_models/*.joblib`) are the trained artifacts. The application only
  reads them. `ml_models/train.py` refuses to run while they exist unless you pass
  `--overwrite-existing-models`. Back them up before you ever do that.
* **Training data** (`ml_models/data/*.csv`): `prepare_data.py` skips existing files unless `--overwrite` is given.
* **Library versions:** pickled models are tied to the library versions they were saved with. Keep
  the pins in `requirements.txt`, and run `python ml_models/verify_models.py` after any environment change.
* **Databases:** initialization and import scripts refuse to run against populated databases unless
  `--force` is given. Never use `docker compose down -v` or prune volumes.
* **Secrets:** keep credentials in `.env` only. It is git-ignored. `.env.example` contains placeholders.

* **Backups before migrations:** `docker exec vehicle_postgres pg_dump -U <user> -d vehicle_db -Fc > backups/vehicle_db_<date>.dump`.
  `backups/` and `storage/` are git-ignored.

## 24. Roles and permissions

| | Admin | Fleet Manager | Vehicle Owner |
|---|---|---|---|
| Vehicles visible | all | vehicles in **active fleets assigned to them** | **their own** (approved `OWNER_PRIMARY` assignment) |
| Register vehicles | – | – | ✔ (becomes owner) |
| Upload telemetry / record maintenance | ✔ | ✔ (fleet vehicles) | ✔ (own vehicles) |
| Users, roles, fleets, assignments | ✔ | – | – |
| Alerts received | CRITICAL for every vehicle | MODERATE+ for fleet vehicles | MODERATE+ for own vehicles |

* Roles are stored in `user_roles`. The legacy `users.role` CHECK constraint (ADMIN / FLEET_OPERATOR)
  is left unchanged, so owners are stored there as `FLEET_OPERATOR`, and `user_roles` decides.
  The database allows exactly one Admin.
* Scope is enforced in SQL on the backend (`backend/services/access.py`). A vehicle outside your
  scope returns **404**, so its existence is not revealed. Owner and fleet IDs in requests are
  always checked against permissions.
* Passwords are hashed with scrypt (12+ characters). Tokens are random, and only their SHA-256 is
  stored. Failed sign-ins are rate limited (8 per 5 minutes), and unknown email, wrong password and
  disabled account all get the same message.
* Deactivating a user, changing their role, resetting their password or changing a password revokes
  their sessions. Admin actions, uploads, registrations and sign-ins are written to `auth_audit`.
* **Forgot password:** no email provider is configured, so the request creates an in-app task for
  the Admins, who reset the password in *User Management*. The response is identical whether or not
  the account exists.

## 25. Telemetry CSV upload workflow

1. **Upload** (`POST /vehicles/{vid}/uploads`): the file is validated and previewed, but **not scored**.
   * `.csv` only, at most `UPLOAD_MAX_BYTES` (default 5 MiB) and 5,000 rows, UTF-8.
   * Required columns are `timestamp` plus the category's model features (download the template
     or a sample from the upload page or `/telemetry/templates/{category}`). Optional columns are
     `record_id`, `component_id` and `vehicle_id`; the last two must match this vehicle.
   * Label columns such as `failure_within_next_24h` are **rejected**, so labels can never leak into
     model inputs. Unknown columns are rejected too, with a hint if the file belongs to another
     category.
   * Each row is checked for missing or non-numeric values, physically implausible values, invalid
     timestamps, and duplicate timestamps or record IDs, both within the file and against telemetry
     already stored for the vehicle. Errors are reported per CSV line. Any error rejects the whole
     file, so nothing is partly processed.
   * Accepted files are stored as `storage/uploads/<vehicle>/<uuid>.csv` (`VPM_UPLOAD_DIR`). That
     directory is outside every web-served path, and the user's filename is kept only as metadata,
     which rules out path traversal. Rejected files are not stored.
2. **Process** (`POST …/uploads/{id}/process`, model `xgboost` or `random_forest`):
   * The stored file is checksum-verified and re-validated, and every row is scored with the
     **existing** model. Nothing is retrained.
   * The prediction, recommendations, alerts and upload status are written in **one PostgreSQL
     transaction**, and the rows are then published to MongoDB `telemetry_records` with
     `source_type: REAL_CSV_UPLOAD`.
   * Processing is idempotent: repeating it returns the same prediction, and the same file cannot
     be processed twice for a vehicle.

## 26. Risk levels, health score and recommendations

* **Risk score:** the highest model failure probability among the readings in the **last 24 hours**
  of the upload. This matches the model's "failure within the next 24 hours" target.
* **Risk levels:** Healthy < 0.40 ≤ Moderate < 0.70 ≤ High < 0.90 ≤ Critical. Change them with
  `RISK_MODERATE_THRESHOLD`, `RISK_HIGH_THRESHOLD` and `RISK_CRITICAL_THRESHOLD`.
  * These bands are a policy choice, not a calibration.
  * On the synthetic data the models are close to binary (scores near 0 or 1), so most results are
    Healthy or Critical.
  * Older predictions without a stored level are classified from their score and labelled as such.
* **Health score (0–100):** a documented rule on top of the ML output, not an ML prediction:
  * `0.7 × 100 × (1 − risk score)` plus `0.3 ×` the share of sensors inside their normal band.
  * The bands are the 1st–99th percentile of failure-free training rows. `operating_hours` is
    excluded.
  * Set the weight with `HEALTH_MODEL_WEIGHT`.
  * Categories: Good ≥ 80, Fair ≥ 60, Poor ≥ 40, Critical < 40.
* **Confidence:** no confidence value is invented. Upload predictions store `confidence = NULL`,
  and scores are labelled as uncalibrated.
* **Component level:** each model predicts only whether *the monitored component* fails, so
  failure-type and per-component predictions are shown as **not available**.
* **Recommendations:** rule-based actions for the risk level, plus a check for every sensor outside
  its band. They are stored in the existing `recommendation` table.

## 27. Notifications

* Stored in the `notifications` table and deduplicated per prediction (`prediction:<id>`) and per
  recipient, so reprocessing never creates duplicates.
* Severity mapping: Moderate → INFO, High → WARNING, Critical → CRITICAL. Each alert is shown with
  an icon **and** a text label, never by colour alone.
* Recipients: the owner and the fleet's managers for Moderate and above, plus every Admin for
  Critical.
* **Delivery is in-app only.** Email and SMS are not configured and the system never claims to send
  them; the UI and API show "not configured".

## 28. Database migrations

`backend/database/migrations/NNN_*.sql` are additive and idempotent: new tables, new nullable
columns, new indexes and named CHECK constraints. They never drop or rewrite data.

```bash
python -m backend.database.migrate            # dry run: lists pending migrations, changes nothing
python -m backend.database.migrate --apply    # apply pending ones, each in its own transaction
```

Applied versions and checksums are recorded in `schema_migrations`. An edited, already-applied file
is refused. `001_auth_and_owners` matches the auth schema used by the other copy of this project, so
both copies can share the database.

## 29. Known limitations

* The models were trained on **synthetic** telemetry. Scores are uncalibrated and not validated on
  real vehicles. Treat predictions as decision support, not as a safety certification.
* There is no per-component or failure-type prediction, because the datasets do not support it.
* **Cost estimation and spare parts are future-ready only.** The data has no prices or inventory,
  so nothing is estimated. The passport totals only the costs users entered.
* Email and SMS delivery and self-service password reset links need an external provider. Neither
  is configured.
* Sessions live in the browser session. Reloading the page signs you out of the dashboard, but the
  API token stays valid until it expires or you sign out.

## 30. Dashboard theme (dark redesign)

- The dark theme is set in two places. `.streamlit/config.toml` `[theme]` and `[theme.sidebar]` hold the native widget colours, so inputs, selects, dataframes and file uploaders are never white. `dashboard/theme.py` holds the design tokens, the Plotly template `vpm_dark` and the shared CSS.
- Reusable components live in `dashboard/ui.py`: page header, breadcrumbs, notification bell, account menu, KPI cards, risk badges (icon + text, never colour alone), health bars, empty states, searchable tables and toasts.
- Pages: a login page with an owner-registration tab; admin **Command Center** overview; Fleet Manager overview plus **Prediction History**, backed by the new read-only, scope-checked `GET /fleet/predictions`; owner garage, a step-by-step CSV upload (validate → preview → **Process CSV**) and the prediction report with risk and health gauges.
- Every number and chart comes from the API. When there is no data, the page shows an empty state rather than placeholder values.
- Limitations:
  - No "remember me", because sessions live in Streamlit session state.
  - The Inter font loads from Google Fonts, with a system-font fallback.
  - A few CSS rules target Streamlit `data-testid` / `st-key-*` hooks, which may need adjusting after a Streamlit upgrade.
  - Classic Analytics keeps its own stylesheet, recoloured to the same palette.
