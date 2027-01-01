from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class Trip:
    origin: str
    destination: str
    start_date: date | None
    end_date: date | None
    pax: int = 2
    cabin_pref: str = "business"
    prefer_nonstop: bool = True
    hotel_primary: str = "Park Hyatt Tokyo"
    hotel_alternates: list[str] = field(default_factory=lambda: ["Andaz Tokyo Toranomon Hills"])
    program_priority: list[str] = field(default_factory=lambda: ["World of Hyatt"])
    notes: str = ""

@dataclass
class FlightOption:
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

@dataclass
class HotelNight:
    date: date
    hotel_name: str
    program: str
    points_price: int | None
    cash_price: float | None
    is_peak: bool | None
    notes: str = ""

@dataclass
class StayPlan:
    nights: list[HotelNight] = field(default_factory=list)
    def total_points(self) -> int:
        return sum(n.points_price for n in self.nights if n.points_price is not None)
    def total_cash(self) -> float:
        return sum(n.cash_price for n in self.nights if n.cash_price is not None)

@dataclass
class Recommendation:
    trip: Trip
    flights: list[FlightOption]
    stay: StayPlan
    summary: str = ""
    caveats: list[str] = field(default_factory=list)

def daterange(start: date, end: date):
    from datetime import timedelta
    d = start
    while d < end:
        yield d
        d += timedelta(days=1)
