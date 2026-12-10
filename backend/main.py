
import json
import logging
from datetime import datetime, timezone

import pandas as pd

from fastapi import FastAPI, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from pymongo.errors import PyMongoError

from backend.schemas import (
    VehiclePredictionRequest,
    VehiclePredictionResponse,
    HealthResponse
)

from backend.predictive_service import (
    DOMAIN_FEATURES,
    PredictionInputError,
    ModelUnavailableError,
    predict_vehicle_failure,
)
from backend.database.postgresql import get_db, describe_db_error
from backend.database.mongodb import db, check_mongodb
from backend.auth import routes as auth_routes
from backend.auth.security import AuthenticatedUser, require_any_role
from backend.routes import admin as admin_routes
from backend.routes import fleet as fleet_routes
from backend.routes import notifications as notification_routes
from backend.routes import owner as owner_routes
from backend.routes import vehicles as vehicle_routes
from backend.services import notifications, risk
from backend.services import predictions as store_predictions
from backend.services.access import scope_condition


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger("backend.main")


# --------------------------------------------------
# FASTAPI APPLICATION
# --------------------------------------------------

app = FastAPI(
    title="Vehicle Service & Predictive Maintenance API",
    description=(
        "Role-based vehicle service and predictive maintenance platform "
        "for Aircraft, Trucks and Electric Vehicles. Sign in with POST /auth/login "
        "and send the token as `Authorization: Bearer <token>` (use the Authorize button)."
    ),
    version="2.0.0"
)


# --------------------------------------------------
# ROOT ENDPOINT
# --------------------------------------------------

@app.get("/")
def root():
    return {
        "message": "Vehicle Predictive Maintenance API",
        "status": "running",
        "supported_domains": ["aircraft", "truck", "ev"],
        "documentation": "/docs"
    }


# --------------------------------------------------
# HEALTH CHECK
# --------------------------------------------------

@app.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": HealthResponse}}
)
def health_check(db_session: Session = Depends(get_db)):
    """Checks PostgreSQL (`SELECT 1`) and MongoDB (`ping`) independently.

    Returns 200 when both are reachable, otherwise 503 with the status of
    each database so the failing one is obvious.
    """
    try:
        db_session.execute(text("SELECT 1"))
        postgres_ok, postgres_msg = True, "connected"
    except SQLAlchemyError as error:
        logger.warning("Health: PostgreSQL failed: %s", describe_db_error(error))
        postgres_ok, postgres_msg = False, f"unavailable ({describe_db_error(error)})"

    mongo_ok, _ = check_mongodb()
    mongo_msg = "connected" if mongo_ok else "unavailable"

    if postgres_ok and mongo_ok:
        return HealthResponse(
            status="healthy",
            message="API and both databases are operational.",
            database_status="PostgreSQL and MongoDB connected",
            postgresql=postgres_msg,
            mongodb=mongo_msg,
        )

    body = HealthResponse(
        status="degraded",
        message="One or more databases are unavailable.",
        database_status=f"PostgreSQL {postgres_msg}; MongoDB {mongo_msg}",
        postgresql=postgres_msg,
        mongodb=mongo_msg,
    )
    return JSONResponse(status_code=503, content=body.model_dump())


# --------------------------------------------------
# VEHICLE FAILURE PREDICTION (single reading)
# --------------------------------------------------
# Since the platform upgrade these legacy endpoints require a signed-in user
# and only accept vehicles in that user's scope (Admin: all, Fleet Manager:
# assigned fleets, Vehicle Owner: own vehicles). Request and response bodies
# are unchanged apart from additional optional response fields.

INSERT_PREDICTION = text("""
    WITH target AS (
        SELECT v.vehicle_id, v.fleet_id, v.registration_no, c.component_id, m.model_id,
               (SELECT a.user_id FROM vehicle_user_assignments a
                 WHERE a.vehicle_id = v.vehicle_id AND a.assignment_type = 'OWNER_PRIMARY'
                   AND a.status = 'APPROVED' LIMIT 1) AS owner_user_id
        FROM vehicle v
        JOIN component c
            ON c.vehicle_id = v.vehicle_id
        CROSS JOIN ml_model m
        WHERE v.source_vehicle_id = :source_vehicle_id
          AND c.source_component_id = :source_component_id
          AND m.model_name = :model_name
          AND ({scope})
        ORDER BY m.model_id
        LIMIT 1
    ), inserted AS (
        INSERT INTO prediction (
            vehicle_id, model_id, risk_score, predicted_failure, confidence, predicted_at,
            requested_by, owner_user_id, component_id, risk_level, health_score, assessment
        )
        SELECT vehicle_id, model_id, :risk_score, :predicted_failure, :confidence, :predicted_at,
               :requested_by, owner_user_id, component_id, :risk_level, :health_score,
               CAST(:assessment AS JSONB)
        FROM target
        RETURNING prediction_id
    )
    SELECT inserted.prediction_id, target.vehicle_id, target.fleet_id, target.owner_user_id,
           target.registration_no, target.component_id
    FROM inserted CROSS JOIN target
""")


def single_reading_assessment(domain: str, result: dict, sensor_data: dict, now: datetime) -> dict:
    frame = pd.DataFrame([{f: float(sensor_data[f]) for f in DOMAIN_FEATURES[domain]}])
    assessment = risk.assess(domain, pd.Series([now]), frame,
                             [result["failure_probability"]], [result["failure_prediction"]])
    assessment["source"] = "single reading (/predict)"
    return assessment


@app.post(
    "/predict",
    response_model=VehiclePredictionResponse,
    tags=["predictions"],
)
def predict(
    request: VehiclePredictionRequest,
    db_session: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(require_any_role),
):
    # 1. Generate ML prediction (no database access yet)
    try:
        result = predict_vehicle_failure(
            vehicle_id=request.vehicle_id,
            component_id=request.component_id,
            domain=request.domain,
            model_type=request.model_type,
            sensor_data=request.sensor_data
        )
    except PredictionInputError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except ModelUnavailableError as error:
        logger.error("Model unavailable: %s", error)
        raise HTTPException(status_code=503, detail=str(error))

    now = datetime.now(timezone.utc)
    assessment = single_reading_assessment(request.domain, result, request.sensor_data, now)
    scope, scope_params = scope_condition(user)

    # 2. Store prediction (+ alerts) in PostgreSQL, the system of record
    try:
        db_result = db_session.execute(
            text(INSERT_PREDICTION.text.replace("{scope}", scope)),
            {
                "risk_score": result["failure_probability"],
                "predicted_failure": str(result["failure_prediction"]),
                "confidence": max(
                    result["failure_probability"],
                    1 - result["failure_probability"]
                ),
                "predicted_at": now.replace(tzinfo=None),
                "source_vehicle_id": request.vehicle_id,
                "source_component_id": request.component_id,
                "model_name": (
                    f"{request.domain}_{request.model_type}"
                ),
                "requested_by": user.user_id,
                "risk_level": assessment["risk_level"],
                "health_score": assessment["health_score"],
                "assessment": json.dumps(assessment, default=str),
                **scope_params,
            }
        )

        prediction_row = db_result.fetchone()

        if prediction_row is None:
            db_session.rollback()
            raise HTTPException(
                status_code=404,
                detail=(
                    "Vehicle, component or ML model not found: check that "
                    f"vehicle '{request.vehicle_id}' exists and is accessible to this "
                    f"account, that component '{request.component_id}' belongs to it, "
                    f"and that model '{request.domain}_{request.model_type}' is registered."
                )
            )
        prediction_id = prediction_row[0]
        vehicle = {"internal_id": prediction_row[1], "fleet_id": prediction_row[2],
                   "owner_user_id": prediction_row[3], "registration_no": prediction_row[4],
                   "vehicle_id": request.vehicle_id}
        recs = risk.recommendations(assessment["risk_level"], None, assessment["sensor_indicators"])
        store_predictions.insert_recommendations(db_session, prediction_id, recs)
        notifications.create_risk_alerts(
            db_session, vehicle=vehicle, prediction_id=prediction_id,
            risk_level=assessment["risk_level"], risk_score=assessment["risk_score"],
            reason="Single-reading prediction submitted through the API.",
            recommended_action=recs[0]["action"], component_internal_id=prediction_row[5])
        db_session.commit()

    except HTTPException:
        raise
    except SQLAlchemyError as error:
        db_session.rollback()
        logger.error("Storing prediction failed: %s", describe_db_error(error))
        raise HTTPException(
            status_code=503,
            detail="Prediction was generated but could not be stored: PostgreSQL is unavailable."
        )

    # 3. Log prediction event in MongoDB (best effort: the PostgreSQL
    #    record is already committed and is not affected by a failure here)
    prediction_document = {
        "vehicle_id": request.vehicle_id,
        "component_id": request.component_id,
        "domain": request.domain,
        "model_type": request.model_type,
        "failure_prediction": result["failure_prediction"],
        "failure_probability": result["failure_probability"],
        "prediction_status": result["prediction_status"],
        "risk_level": assessment["risk_level"],
        "sensor_data": request.sensor_data,
        "requested_by": user.user_id,
        "prediction_timestamp": now,
        "postgres_prediction_id": prediction_id,
    }

    try:
        db["prediction_events"].insert_one(prediction_document)
    except PyMongoError as mongo_error:
        logger.warning(
            "MongoDB prediction logging failed (prediction %s is stored in "
            "PostgreSQL): %s", prediction_id, type(mongo_error).__name__
        )

    return VehiclePredictionResponse(
        **result, prediction_id=prediction_id, risk_level=assessment["risk_level"],
        risk_label=assessment["risk_label"], health_score=assessment["health_score"],
    )


# --------------------------------------------------
# VEHICLE PREDICTION HISTORY
# --------------------------------------------------

@app.get("/predictions/{vehicle_id}", tags=["predictions"])
def get_vehicle_predictions(
    vehicle_id: str,
    db_session: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(require_any_role),
):
    """Prediction history. Vehicles outside the caller's scope return an empty
    list, exactly like an unknown vehicle, so existence is not revealed."""
    scope, scope_params = scope_condition(user)
    query = text(f"""
        SELECT
            p.prediction_id,
            v.source_vehicle_id AS vehicle_id,
            m.model_name,
            p.predicted_failure,
            p.risk_score,
            p.confidence,
            p.predicted_at,
            p.risk_level,
            p.health_score
        FROM prediction p
        JOIN vehicle v
            ON p.vehicle_id = v.vehicle_id
        JOIN ml_model m
            ON p.model_id = m.model_id
        WHERE v.source_vehicle_id = :vehicle_id
          AND ({scope})
        ORDER BY p.predicted_at DESC
    """)

    try:
        rows = db_session.execute(
            query,
            {"vehicle_id": vehicle_id, **scope_params}
        ).mappings().all()
    except SQLAlchemyError as error:
        logger.error("Reading predictions failed: %s", describe_db_error(error))
        raise HTTPException(
            status_code=503,
            detail="Prediction history is unavailable: PostgreSQL could not be queried."
        )

    return {
        "vehicle_id": vehicle_id,
        "total_predictions": len(rows),
        "predictions": [
            store_predictions.enrich(row) for row in rows
        ]
    }


# --------------------------------------------------
# PLATFORM ROUTERS
# --------------------------------------------------

app.include_router(auth_routes.router)
app.include_router(admin_routes.router)
app.include_router(fleet_routes.router)
app.include_router(owner_routes.router)
app.include_router(vehicle_routes.router)
app.include_router(notification_routes.router)
