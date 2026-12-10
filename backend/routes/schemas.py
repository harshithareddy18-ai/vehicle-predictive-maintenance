"""Request models for the platform routes (vehicles, fleets, maintenance)."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator

OPERATING_STATUSES = ("ACTIVE", "IN_MAINTENANCE", "OUT_OF_SERVICE", "RETIRED")
STATUS_PATTERN = "^(" + "|".join(OPERATING_STATUSES) + ")$"


def _text(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


class VehicleRegistrationRequest(BaseModel):
    """A Vehicle Owner registers one of their own vehicles."""
    model_config = ConfigDict(extra="forbid")
    category: str = Field(pattern="^(aircraft|truck|ev)$",
                          description="aircraft, truck or ev (Electric Vehicle)")
    registration_no: str = Field(min_length=2, max_length=50)
    manufacturer: str = Field(min_length=1, max_length=100)
    model_name: str = Field(min_length=1, max_length=100)
    manufacturing_year: int = Field(ge=1900, le=2100)
    component_name: str | None = Field(default=None, max_length=100,
                                       description="Monitored component; defaults per category")
    installation_date: date | None = None
    operating_status: str = Field(default="ACTIVE", pattern=STATUS_PATTERN)

    @field_validator("registration_no")
    @classmethod
    def clean_registration(cls, value: str) -> str:
        value = "".join(value.split()).upper()
        if not all(ch.isalnum() or ch in "-_/" for ch in value):
            raise ValueError("Registration number may contain letters, digits, '-', '_' and '/'.")
        return value

    @field_validator("manufacturer", "model_name", "component_name")
    @classmethod
    def clean_text(cls, value):
        return _text(value)


class VehicleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operating_status: str | None = Field(default=None, pattern=STATUS_PATTERN)
    manufacturer: str | None = Field(default=None, min_length=1, max_length=100)
    model_name: str | None = Field(default=None, min_length=1, max_length=100)
    manufacturing_year: int | None = Field(default=None, ge=1900, le=2100)

    @field_validator("manufacturer", "model_name")
    @classmethod
    def clean_text(cls, value):
        return _text(value)


class FleetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _text(value)


class FleetUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        return _text(value)


class VehicleFleetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fleet_id: int | None = Field(default=None, description="null removes the vehicle from its fleet")


class VehicleOwnerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: int | None = Field(default=None, description="An ACTIVE Vehicle Owner; null removes the owner")


class MaintenanceCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    component_id: str | None = Field(default=None, max_length=100,
                                     description="Component public ID; defaults to the vehicle's first component")
    maintenance_date: date
    maintenance_type: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=4000)
    status: str = Field(default="completed", pattern="^(completed|scheduled|in_progress|cancelled)$")
    cost: float | None = Field(default=None, ge=0, le=1_000_000_000)
    currency: str | None = Field(default=None, pattern="^[A-Z]{3}$")
    next_due_date: date | None = None

    @field_validator("maintenance_type", "description")
    @classmethod
    def clean_text(cls, value):
        return _text(value)


class ProcessUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_type: str = Field(default="xgboost", pattern="^(random_forest|xgboost)$")
