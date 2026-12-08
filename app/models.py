"""Pydantic models for the Swim Backup Timer API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class MeetInfoUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    meet_date: str = Field(default="", max_length=50)
    venue: str = Field(default="", max_length=200)
    default_lanes: int = Field(default=8, ge=1, le=12)


class EventCreate(BaseModel):
    event_number: int = Field(..., ge=1, le=9999)
    event_name: str = Field(..., min_length=1, max_length=200)
    heats: int = Field(default=1, ge=1, le=200)
    lanes: int | None = Field(default=None, ge=1, le=12)
    distance_m: int | None = Field(default=None, ge=25, le=10000)


class BackupRequestCreate(BaseModel):
    event_number: int = Field(..., ge=1, le=9999)
    event_name: str | None = Field(default=None, max_length=200)
    heat_number: int = Field(..., ge=1, le=200)
    lanes: list[int] = Field(..., min_length=1)
    split_100m_lanes: list[int] = Field(default_factory=list)
    notes: str = Field(default="", max_length=300)

    @field_validator("lanes")
    @classmethod
    def validate_lanes(cls, value: list[int]) -> list[int]:
        unique_sorted = sorted(set(value))
        for lane in unique_sorted:
            if lane < 1 or lane > 12:
                raise ValueError(f"Lane number {lane} must be between 1 and 12.")
        return unique_sorted

    @field_validator("split_100m_lanes")
    @classmethod
    def validate_split_lanes(cls, value: list[int]) -> list[int]:
        return sorted(set(lane for lane in value if 1 <= lane <= 12))


class BackupTimeCapture(BaseModel):
    final_time: str = Field(default="", max_length=32)
    split_100m: str = Field(default="", max_length=32)
    result_code: Literal["OK", "DNS", "DNF", "NT"] = Field(default="OK")
    captured_by: str = Field(default="", max_length=80)
