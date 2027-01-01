from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from api import household_routes
from api.main import app
from pte.household.store import CreditsStore
from pte.household.wallet import (
    CATEGORIES,
    get_cards,
    is_citi_nights_now,
    recommend_cards,
)


@pytest.fixture()
def client(tmp_path):
    store = CreditsStore(db_path=tmp_path / "test_credits.db")
    household_routes.set_store(store)
    with TestClient(app) as tc:
        yield tc


def test_wendy_never_recommended_citi_strata_elite():
    for cat in CATEGORIES:
        for citi_nights in (False, True):
            res = recommend_cards(cat["id"], person="wendy", is_citi_nights=citi_nights)
            ids = [r["card_id"] for r in res["recommendations"]]
            assert "douglas-citi-strata-elite" not in ids


def test_wendy_dining_keywords_never_include_citi_strata_elite():
    res = recommend_cards("Friday night dinner restaurant", person="wendy", is_citi_nights=True)
    assert all("citi" not in r["card_name"].lower() for r in res["recommendations"])


def test_douglas_gets_citi_strata_elite_first_during_citi_nights():
    res = recommend_cards("dining", person="douglas", is_citi_nights=True)
    assert res["recommendations"][0]["card_id"] == "douglas-citi-strata-elite"
    assert "6x" in res["recommendations"][0]["rate_label"]


def test_citi_nights_window_detection():
    ct = ZoneInfo("America/Chicago")
    assert is_citi_nights_now(datetime(2026, 12, 25, 19, 0, tzinfo=ct)) is True
    assert is_citi_nights_now(datetime(2026, 12, 26, 2, 0, tzinfo=ct)) is True
    assert is_citi_nights_now(datetime(2026, 12, 22, 19, 0, tzinfo=ct)) is False


def test_wendy_amex_gold_flagged_verify_active_and_renewals():
    cards = {c.id: c for c in get_cards("household")}
    assert cards["wendy-amex-gold"].verify_active is True
    assert cards["wendy-amex-gold"].status == "Verify active"
    assert cards["douglas-csr"].renewal_label == "Dec 28"
    assert cards["wendy-amex-biz-plat"].renewal_label == "Apr 10, 2027"
    assert cards["wendy-csr"].renewal_label == "Oct 1, 2027"


def test_credit_toggle_persists(client):
    res = client.get("/api/household/credits?person=douglas")
    assert res.status_code == 200
    data = res.json()
    first_id = data["credits"][0]["id"]
    assert data["credits"][0]["used"] is False
    tog = client.post(f"/api/household/credits/{first_id}/toggle", json={"used": True, "updated_by": "wendy"})
    assert tog.status_code == 200
    assert tog.json()["used"] is True
    assert tog.json()["updated_by"] == "wendy"
    after = client.get("/api/household/credits?person=douglas&status=used").json()
    assert first_id in [c["id"] for c in after["credits"]]


def test_api_recommend_filters_for_wendy(client):
    res = client.get("/api/household/recommend?category=dining&person=wendy&citi_nights=true")
    assert res.status_code == 200
    body = res.json()
    assert all(r["card_id"] != "douglas-citi-strata-elite" for r in body["recommendations"])


def test_card_status_and_pwa_routes(client):
    assert client.get("/app").status_code == 200
    assert client.get("/manifest.json").status_code == 200
    assert client.get("/sw.js").status_code == 200
    assert client.get("/static/icon.svg").status_code == 200
    cards_res = client.get("/api/household/cards?person=wendy")
    assert cards_res.status_code == 200
    ids = [c["id"] for c in cards_res.json()["cards"]]
    assert "douglas-citi-strata-elite" not in ids
    assert "wendy-amex-biz-plat" in ids
    partial = client.get("/app/partials/cards?person=all")
    assert partial.status_code == 200
    assert "Apr 10, 2027" in partial.text
    assert "Oct 1, 2027" in partial.text
    assert "Verify active" in partial.text
