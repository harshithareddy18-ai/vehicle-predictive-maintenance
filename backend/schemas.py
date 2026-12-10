
from typing import Literal, Optional

from pydantic import BaseModel, Field, ConfigDict


class VehiclePredictionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_id: str = Field(
        ...,
        min_length=1,
        description="Unique vehicle identifier"
    )

    component_id: str = Field(
        ...,
        min_length=1,
        description="Unique component identifier"
    )

    domain: Literal["aircraft", "truck", "ev"]

    model_type: Literal["random_forest", "xgboost"] = "random_forest"

    sensor_data: dict[str, float] = Field(
        ...,
        description="Numeric vehicle sensor readings"
    )


class VehiclePredictionResponse(BaseModel):

    vehicle_id: str
    component_id: str
    domain: str
    model_type: str

    failure_prediction: int

    failure_probability: float

    prediction_status: str

    message: str

    # Added by the platform upgrade (optional, so older clients keep working)
    prediction_id: Optional[int] = None
    risk_level: Optional[str] = None
    risk_label: Optional[str] = None
    health_score: Optional[float] = None


class HealthResponse(BaseModel):

    status: str
    message: str
    database_status: Optional[str] = None
    postgresql: Optional[str] = None
    mongodb: Optional[str] = None
