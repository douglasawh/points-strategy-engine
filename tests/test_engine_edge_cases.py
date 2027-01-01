from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from api import household_routes
from api.main import app
from pte.engine.models import HotelNight, StayPlan, Trip
from pte.engine.scorer import score_stay
from pte.household.store import CreditsStore
from pte.household.wallet import (
    effective_credit_amount,
    is_citi_nights_now,
    recommend_cards,
)
from pte.providers.hotels.hyatt import HyattCalendar, allocate_hyatt_stay
from pte.utils.date_utils import parse_date_or_none, validate_date_range


@pytest.fixture()
def client(tmp_path):
    store = CreditsStore(db_path=tmp_path / "edge_credits.db")
    household_routes.set_store(store)
    with TestClient(app) as tc:
        yield tc


def test_semi_annual_credits_and_migration(tmp_path):
    db_path = tmp_path / "legacy.db"
    # Create legacy table with old 'quarterly' period values for semi-annual credits.
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute(
            """
            CREATE TABLE credit_states (
                id TEXT PRIMARY KEY,
                owner TEXT NOT NULL,
                card_id TEXT NOT NULL,
                card_name TEXT NOT NULL,
                title TEXT NOT NULL,
                amount_usd REAL NOT NULL,
                period TEXT NOT NULL,
                expires_label TEXT NOT NULL,
                notes TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT,
                updated_by TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO credit_states (
                id, owner, card_id, card_name, title,
                amount_usd, period, expires_label, notes, used
            ) VALUES (
                'w-amex-plat-saks-semi', 'wendy', 'wendy-amex-plat-consumer',
                'Amex Platinum (Consumer)', 'Saks Credit (H2)',
                50.0, 'quarterly', 'Jun 30 / Dec 31',
                'Semi-annual Saks Fifth Avenue credit.', 1
            )
            """
        )
        conn.commit()

    store = CreditsStore(db_path=db_path)
    migrated = store.get_credit("w-amex-plat-saks-semi")
    assert migrated is not None
    assert migrated["period"] == "semi-annual"
    assert migrated["used"] is True  # preserves user state

    semi_items = store.list_credits(period="semi-annual")
    semi_ids = {c["id"] for c in semi_items}
    assert "w-amex-plat-saks-semi" in semi_ids
    assert "w-biz-plat-dell-semi" in semi_ids
    assert store.list_credits(period="semi_annual") == semi_items
    assert store.list_credits(period="semiannual") == semi_items


def test_december_uber_cash_effective_amount(tmp_path):
    assert effective_credit_amount("w-amex-plat-uber-monthly", 15.0, month=11) == 15.0
    assert effective_credit_amount("w-amex-plat-uber-monthly", 15.0, month=12) == 35.0
    assert effective_credit_amount("d-amex-gold-uber-monthly", 10.0, month=12) == 10.0

    store = CreditsStore(db_path=tmp_path / "dec_credits.db")
    base_summary = store.summary()
    dec_summary = store.summary(month=12)
    assert round(dec_summary["remaining_usd"] - base_summary["remaining_usd"], 2) == 20.0


def test_category_phrase_and_word_boundary_matching():
    assert recommend_cards("Whole Foods", person="douglas")["category"] == "groceries"
    assert recommend_cards("Trader Joe's run", person="douglas")["category"] == "groceries"
    assert recommend_cards("barber shop", person="douglas")["category"] == "everything_else"
    assert recommend_cards("Park Hyatt Tokyo", person="wendy")["category"] == "hyatt_hotels"
    assert recommend_cards("Friday dinner", person="douglas")["category"] == "dining"


def test_citi_nights_boundaries_and_naive_utc():
    ct = ZoneInfo("America/Chicago")
    # Friday Dec 25, 2026
    assert is_citi_nights_now(datetime(2026, 12, 25, 16, 59, tzinfo=ct)) is False
    assert is_citi_nights_now(datetime(2026, 12, 25, 17, 0, tzinfo=ct)) is True
    # Saturday Dec 26, 2026
    assert is_citi_nights_now(datetime(2026, 12, 26, 4, 59, tzinfo=ct)) is True
    assert is_citi_nights_now(datetime(2026, 12, 26, 5, 0, tzinfo=ct)) is False
    assert is_citi_nights_now(datetime(2026, 12, 26, 17, 0, tzinfo=ct)) is True
    # Sunday Dec 27, 2026
    assert is_citi_nights_now(datetime(2026, 12, 27, 4, 59, tzinfo=ct)) is True
    assert is_citi_nights_now(datetime(2026, 12, 27, 5, 0, tzinfo=ct)) is False

    # Naive datetime is treated deterministically as UTC:
    # 2026-12-25 23:00 UTC == 2026-12-25 17:00 CST -> True
    assert is_citi_nights_now(datetime(2026, 12, 25, 23, 0)) is True
    assert is_citi_nights_now(datetime(2026, 12, 25, 23, 0, tzinfo=timezone.utc)) is True


def test_score_stay_valuation_edge_cases():
    empty = StayPlan([])
    assert score_stay(empty) == 0.0

    positive = StayPlan(
        [HotelNight(date(2027, 11, 20), "Park Hyatt Tokyo", "World of Hyatt", 40000, 1100.0, False)]
    )
    assert score_stay(positive, hyatt_cents_per_point=2.0) == 300.0
    assert score_stay(positive, hyatt_cents_per_point=3.0) == 0.0

    negative_inputs = StayPlan(
        [HotelNight(date(2027, 11, 20), "Park Hyatt Tokyo", "World of Hyatt", -1000, 500.0, False)]
    )
    assert score_stay(negative_inputs) == 0.0


def test_allocate_hyatt_stay_unknown_points_is_peak_none():
    trip = Trip(
        origin="MSP",
        destination="HND",
        start_date=date(2027, 11, 20),
        end_date=date(2027, 11, 22),
    )
    calendars = {
        "Park Hyatt Tokyo": HyattCalendar({date(2027, 11, 20): None, date(2027, 11, 21): 45000}),
        "Andaz Tokyo Toranomon Hills": HyattCalendar({date(2027, 11, 20): None, date(2027, 11, 21): 45000}),
    }
    stay = allocate_hyatt_stay(trip, "Park Hyatt Tokyo", ["Andaz Tokyo Toranomon Hills"], calendars)
    assert stay.nights[0].points_price is None
    assert stay.nights[0].is_peak is None
    assert stay.nights[1].is_peak is True


def test_date_utils_edge_cases():
    assert parse_date_or_none("") is None
    assert parse_date_or_none("not-a-date") is None
    ok, _ = validate_date_range(date(2027, 11, 20), date(2027, 11, 20))
    assert ok is False
    ok, _ = validate_date_range(date(2027, 11, 21), date(2027, 11, 20))
    assert ok is False
    ok, _ = validate_date_range(None, date(2027, 11, 20))
    assert ok is False


def test_api_semi_annual_filter_and_404(client):
    res = client.get("/api/household/credits?period=semi-annual")
    assert res.status_code == 200
    body = res.json()
    assert len(body["credits"]) == 2
    assert all(c["period"] == "semi-annual" for c in body["credits"])

    missing = client.post("/api/household/credits/does-not-exist/toggle", json={"used": True})
    assert missing.status_code == 404

    app_html = client.get("/app")
    assert app_html.status_code == 200
    assert 'value="semi-annual"' in app_html.text
