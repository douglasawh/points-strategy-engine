"""Pydantic models for API request/response schemas."""
from __future__ import annotations

from datetime import date

from pydantic import BaseModel


class FlightOptionSchema(BaseModel):
    carrier: str
    flight_numbers: list[str]
    cabin: str
    nonstop: bool
    origin: str
    destination: str
    depart_time_local: str | None = None
    arrive_time_local: str | None = None
    duration_minutes: int | None = None
    score: float = 0.0
    rationale: str = ""


class HotelNightSchema(BaseModel):
    date: date
    hotel_name: str
    program: str
    points_price: int | None = None
    cash_price: float | None = None
    is_peak: bool | None = None
    notes: str = ""


class StayPlanSchema(BaseModel):
    nights: list[HotelNightSchema] = []
    total_points: int = 0
    total_cash: float = 0.0


class SessionState(BaseModel):
    session_id: str
    origin: str = "MSP"
    destination: str = "HND"
    start_date: date | None = None
    end_date: date | None = None
    prefer_nonstop: bool = True
    hotel_primary: str = "Park Hyatt Tokyo"
    hotel_alternates: list[str] = ["Andaz Tokyo Toranomon Hills"]


class CreateSessionResponse(BaseModel):
    session_id: str
    state: SessionState


class SetDatesRequest(BaseModel):
    start_date: date
    end_date: date


class SetDatesResponse(BaseModel):
    message: str
    state: SessionState


class SetHotelRequest(BaseModel):
    hotel: str


class SetHotelResponse(BaseModel):
    message: str
    state: SessionState


class SetNonstopRequest(BaseModel):
    prefer_nonstop: bool


class SetNonstopResponse(BaseModel):
    message: str
    state: SessionState


class GeneratePlanResponse(BaseModel):
    message: str
    markdown: str
    flights: list[FlightOptionSchema]
    stay: StayPlanSchema
    state: SessionState


class ErrorResponse(BaseModel):
    error: str
    detail: str | None = None
