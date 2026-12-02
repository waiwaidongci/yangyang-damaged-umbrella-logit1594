from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.domain.contract import Observation


ID = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
SHEET = Field(min_length=1, max_length=40)
DISPOSITION = Literal["keep-for-repair", "parts-donor"]


class ReadingInput(BaseModel):
    """One sheet's reading; omitted fields fall back to the intake reading."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = ID
    frame_family: str | None = Field(None, min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    broken_ribs: int | None = Field(None, ge=0, le=10)
    matching_spares: int | None = Field(None, ge=0, le=10)
    latch_fit_pct: float | None = Field(None, ge=0, le=100)
    hinge_slack_mm: float | None = Field(None, ge=0, le=8)
    matched_requests: int | None = Field(None, ge=0, le=20)
    salvage_parts: int | None = Field(None, ge=0, le=20)


class SupplementInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    sheet: str = SHEET
    readings: list[ReadingInput] = Field(min_length=1, max_length=500)


class RecheckInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    umbrella_id: str = ID
    decision: DISPOSITION | None = None
    note: str | None = Field(None, min_length=1, max_length=600)
    reading: ReadingInput | None = None


class ClaimInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    umbrella_ids: list[str] = Field(min_length=1, max_length=500)


def reading_values(reading: ReadingInput) -> dict:
    """Validated reading fields that a supplement may override."""
    return reading.model_dump(exclude={"id"}, exclude_none=True)


def merged_reading(intake_row: dict, overrides: dict) -> dict:
    base = {
        key: intake_row[key]
        for key in ("id", "frame_family", "broken_ribs", "matching_spares", "latch_fit_pct",
                    "hinge_slack_mm", "matched_requests", "salvage_parts")
    }
    base.update(overrides)
    Observation.model_validate({**base, "observed": 0, "was_donor": 0})
    return base


def intake_row_values(row: dict) -> dict:
    return {
        key: row[key]
        for key in ("frame_family", "broken_ribs", "matching_spares", "latch_fit_pct",
                    "hinge_slack_mm", "matched_requests", "salvage_parts")
    }
