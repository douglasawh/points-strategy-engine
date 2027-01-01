"""Household credit card portfolio and recommendation rules (non-sensitive public rules only)."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PersonFilter = Literal["wendy", "douglas", "household"]
Owner = Literal["wendy", "douglas"]
Period = Literal["monthly", "quarterly", "semi-annual", "annual"]


@dataclass(frozen=True)
class Card:
    id: str
    owner: Owner
    issuer: str
    name: str
    display_name: str
    renewal_label: str
    status: str
    verify_active: bool
    priority_notes: str
    citi_nights_exclusive: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CardRecommendation:
    rank: int
    card: Card
    rate_label: str
    reason: str
    badge: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "card_id": self.card.id,
            "card_name": self.card.display_name,
            "owner": self.card.owner,
            "issuer": self.card.issuer,
            "rate_label": self.rate_label,
            "reason": self.reason,
            "badge": self.badge,
            "verify_active": self.card.verify_active,
            "citi_nights_exclusive": self.card.citi_nights_exclusive,
        }


@dataclass(frozen=True)
class CreditDefinition:
    id: str
    owner: Owner
    card_id: str
    card_name: str
    title: str
    amount_usd: float
    period: Period
    expires_label: str
    notes: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


CARDS: tuple[Card, ...] = (
    Card("douglas-delta-reserve", "douglas", "Amex", "Delta SkyMiles Reserve", "Delta SkyMiles Reserve (Amex)", "Check statement anniversary", "Keep", False, "MSP hub priority: Sky Club access, MQD Headstart, First Class Companion Certificate."),
    Card("douglas-csr", "douglas", "Chase", "Chase Sapphire Reserve", "Chase Sapphire Reserve", "Dec 28", "Keep", False, "Key 1:1 Chase-to-World of Hyatt transfer bridge; strong travel & dining coverage."),
    Card("douglas-citi-strata-elite", "douglas", "Citi", "Citi Strata Elite", "Citi Strata Elite", "Check statement anniversary", "Keep / Review", False, "Sole household copy (Douglas only). Keeps Citi Nights 6x dining Fri/Sat 5 PM–5 AM CT; review downgrade to Strata Premier if evening dining volume drops.", True),
    Card("douglas-amex-gold", "douglas", "Amex", "Amex Gold", "Amex Gold", "Check statement anniversary", "Review", False, "No World of Hyatt transfer partner; review overlap with grocery/dining credits."),
    Card("wendy-amex-plat-consumer", "wendy", "Amex", "Amex Platinum (Consumer)", "Amex Platinum (Consumer)", "Check statement anniversary", "Keep / Review", False, "Strong airport lounge & travel credits; pair with MSP Delta flying."),
    Card("wendy-amex-biz-plat", "wendy", "Amex", "Amex Business Platinum", "Amex Business Platinum", "Apr 10, 2027", "Keep / Review", False, "Review Dell/airline/business credits ahead of Apr 10, 2027 renewal."),
    Card("wendy-delta-reserve", "wendy", "Amex", "Delta SkyMiles Reserve", "Delta SkyMiles Reserve (Amex)", "Check statement anniversary", "Keep", False, "MSP hub priority: Delta Medallion MQD Boost & Headstart, Sky Club, Companion Certificate."),
    Card("wendy-csr", "wendy", "Chase", "Chase Sapphire Reserve", "Chase Sapphire Reserve", "Oct 1, 2027", "Keep", False, "World of Hyatt 1:1 transfer bridge; review annual credits before Oct 1, 2027 renewal."),
    Card("wendy-amex-gold", "wendy", "Amex", "Amex Gold", "Amex Gold", "Verify active", "Verify active", True, "Flagged to verify whether card is still active before relying on 4x dining/groceries."),
)

CARDS_BY_ID: dict[str, Card] = {c.id: c for c in CARDS}

CATEGORIES: tuple[dict[str, str], ...] = (
    {"id": "dining", "label": "Dining & Restaurants", "keywords": "dining restaurant dinner lunch coffee bar food takeout"},
    {"id": "groceries", "label": "Groceries", "keywords": "groceries supermarket whole foods trader joes misfits target"},
    {"id": "delta_flights", "label": "Delta Flights (MSP)", "keywords": "delta flight airline msp ticket airfare"},
    {"id": "flights_other", "label": "Other Flights", "keywords": "flight airline airfare air travel"},
    {"id": "hyatt_hotels", "label": "World of Hyatt / Hotels", "keywords": "hyatt hotel park hyatt andaz lodging stay resort"},
    {"id": "rideshare_transit", "label": "Rideshare & Transit", "keywords": "uber lyft rideshare transit metro taxi parking"},
    {"id": "everything_else", "label": "Everything Else", "keywords": "general retail shopping misc other"},
)

SEED_CREDITS: tuple[CreditDefinition, ...] = (
    CreditDefinition("d-csr-travel-annual", "douglas", "douglas-csr", "Chase Sapphire Reserve", "Annual Travel Credit", 300.0, "annual", "Cardmember year (Dec 28)", "Auto-applied to qualifying travel purchases."),
    CreditDefinition("d-delta-rideshare-monthly", "douglas", "douglas-delta-reserve", "Delta SkyMiles Reserve", "Rideshare Credit", 10.0, "monthly", "End of month", "US rideshare statement credit (enrollment required)."),
    CreditDefinition("d-delta-resy-monthly", "douglas", "douglas-delta-reserve", "Delta SkyMiles Reserve", "Resy Dining Credit", 20.0, "monthly", "End of month", "Eligible US Resy restaurants (enrollment required)."),
    CreditDefinition("d-delta-stays-annual", "douglas", "douglas-delta-reserve", "Delta SkyMiles Reserve", "Delta Stays Credit", 200.0, "annual", "Dec 31", "Prepaid hotels/vacation rentals booked via Delta Stays."),
    CreditDefinition("d-amex-gold-uber-monthly", "douglas", "douglas-amex-gold", "Amex Gold", "Uber Cash", 10.0, "monthly", "End of month", "Uber rides or Uber Eats in the US."),
    CreditDefinition("d-amex-gold-dining-monthly", "douglas", "douglas-amex-gold", "Amex Gold", "Dining Credit", 10.0, "monthly", "End of month", "Eligible dining partners (enrollment required)."),
    CreditDefinition("d-citi-hotel-annual", "douglas", "douglas-citi-strata-elite", "Citi Strata Elite", "Annual Hotel Benefit", 300.0, "annual", "Dec 31", "Douglas-only card: eligible 2+ night hotel stay via Citi Travel."),
    CreditDefinition("d-citi-splurge-annual", "douglas", "douglas-citi-strata-elite", "Citi Strata Elite", "Splurge Credit", 200.0, "annual", "Dec 31", "Douglas-only card: selected eligible merchants."),
    CreditDefinition("w-amex-plat-uber-monthly", "wendy", "wendy-amex-plat-consumer", "Amex Platinum (Consumer)", "Uber Cash", 15.0, "monthly", "End of month ($35 in Dec)", "Use on Uber rides or Uber Eats in the US."),
    CreditDefinition("w-amex-plat-digital-monthly", "wendy", "wendy-amex-plat-consumer", "Amex Platinum (Consumer)", "Digital Entertainment Credit", 20.0, "monthly", "End of month", "Eligible streaming/news subscriptions (enrollment required)."),
    CreditDefinition("w-amex-plat-airline-annual", "wendy", "wendy-amex-plat-consumer", "Amex Platinum (Consumer)", "Airline Fee Credit", 200.0, "annual", "Dec 31", "Incidental fees on selected qualifying airline (e.g., Delta)."),
    CreditDefinition("w-amex-plat-saks-semi", "wendy", "wendy-amex-plat-consumer", "Amex Platinum (Consumer)", "Saks Credit (H2)", 50.0, "semi-annual", "Jun 30 / Dec 31", "Semi-annual Saks Fifth Avenue credit."),
    CreditDefinition("w-biz-plat-dell-semi", "wendy", "wendy-amex-biz-plat", "Amex Business Platinum", "Dell / Business Tech Credit", 200.0, "semi-annual", "Before Apr 10, 2027 renewal", "Verify current semi-annual/annual benefit terms in Amex account."),
    CreditDefinition("w-biz-plat-airline-annual", "wendy", "wendy-amex-biz-plat", "Amex Business Platinum", "Airline Fee Credit", 200.0, "annual", "Dec 31", "Incidental fees on selected qualifying airline."),
    CreditDefinition("w-delta-rideshare-monthly", "wendy", "wendy-delta-reserve", "Delta SkyMiles Reserve", "Rideshare Credit", 10.0, "monthly", "End of month", "US rideshare statement credit (enrollment required)."),
    CreditDefinition("w-delta-resy-monthly", "wendy", "wendy-delta-reserve", "Delta SkyMiles Reserve", "Resy Dining Credit", 20.0, "monthly", "End of month", "Eligible US Resy restaurants (enrollment required)."),
    CreditDefinition("w-delta-stays-annual", "wendy", "wendy-delta-reserve", "Delta SkyMiles Reserve", "Delta Stays Credit", 200.0, "annual", "Dec 31", "Prepaid hotels/vacation rentals booked via Delta Stays."),
    CreditDefinition("w-csr-travel-annual", "wendy", "wendy-csr", "Chase Sapphire Reserve", "Annual Travel Credit", 300.0, "annual", "Cardmember year (Oct 1, 2027)", "Auto-applied to qualifying travel purchases."),
)


def is_citi_nights_now(now: datetime | None = None) -> bool:
    """Return True during Citi Nights window: Fri 5 PM–Sat 5 AM CT or Sat 5 PM–Sun 5 AM CT."""
    try:
        ct = ZoneInfo("America/Chicago")
    except ZoneInfoNotFoundError:
        ct = timezone(timedelta(hours=-6))

    raw = now if now is not None else datetime.now(timezone.utc)
    if raw.tzinfo is None:
        raw = raw.replace(tzinfo=timezone.utc)
    dt = raw.astimezone(ct)
    wd = dt.weekday()
    hour = dt.hour

    if wd == 4 and hour >= 17:
        return True
    if wd == 5 and (hour < 5 or hour >= 17):
        return True
    return wd == 6 and hour < 5


def get_cards(person: str = "household") -> list[Card]:
    """Return cards filtered strictly to the requested owner."""
    p = person.strip().lower()
    if p == "wendy":
        return [c for c in CARDS if c.owner == "wendy" and not c.citi_nights_exclusive]
    if p == "douglas":
        return [c for c in CARDS if c.owner == "douglas"]
    return list(CARDS)


_CATEGORY_PHRASES: tuple[tuple[str, str], ...] = (
    ("park hyatt", "hyatt_hotels"),
    ("whole foods", "groceries"),
    ("trader joes", "groceries"),
    ("trader joe's", "groceries"),
    ("delta flight", "delta_flights"),
    ("air travel", "flights_other"),
)

_DECEMBER_AMOUNT_OVERRIDES: dict[str, float] = {
    "w-amex-plat-uber-monthly": 35.0,
}


def effective_credit_amount(credit_id: str, base_amount: float, month: int | None = None) -> float:
    """Return the effective USD value for a credit, accounting for known seasonal bumps."""
    if month == 12 and credit_id in _DECEMBER_AMOUNT_OVERRIDES:
        return _DECEMBER_AMOUNT_OVERRIDES[credit_id]
    return float(base_amount)


def _normalize_category(query: str) -> str:
    q = (query or "").strip().lower()
    if not q:
        return "dining"
    for cat in CATEGORIES:
        if q == cat["id"]:
            return cat["id"]
    for phrase, cat_id in _CATEGORY_PHRASES:
        if re.search(rf"\b{re.escape(phrase)}\b", q):
            return cat_id
    for cat in CATEGORIES:
        for tok in cat["keywords"].split():
            if len(tok) <= 2:
                continue
            if re.search(rf"\b{re.escape(tok)}\b", q):
                return cat["id"]
    return "everything_else"


def _ranked_rules(category: str, citi_nights: bool) -> list[tuple[str, str, str, str | None]]:
    if category == "dining":
        rules: list[tuple[str, str, str, str | None]] = []
        if citi_nights:
            rules.append(("douglas-citi-strata-elite", "6x Citi Nights", "Douglas-only Citi Nights window: Fri/Sat 5 PM–5 AM CT earns 6x on dining.", "Douglas Only • Active Now"))
        rules.extend([
            ("wendy-amex-gold", "4x Amex MR", "Top everyday dining earner if active — verify card status before using.", "Verify active"),
            ("douglas-amex-gold", "4x Amex MR", "4x at restaurants worldwide (note: no direct Hyatt transfer partner).", None),
            ("wendy-csr", "3x Chase UR", "Flexible 3x dining feeding 1:1 World of Hyatt transfers.", "Hyatt priority"),
            ("douglas-csr", "3x Chase UR", "Flexible 3x dining feeding 1:1 World of Hyatt transfers.", "Hyatt priority"),
        ])
        if not citi_nights:
            rules.append(("douglas-citi-strata-elite", "3x Citi TYP (6x Citi Nights)", "Douglas-only: spikes to 6x during Fri/Sat 5 PM–5 AM CT.", "Douglas Only"))
        return rules
    if category == "groceries":
        return [
            ("wendy-amex-gold", "4x Amex MR", "4x US supermarkets up to annual cap — verify card is still active first.", "Verify active"),
            ("douglas-amex-gold", "4x Amex MR", "4x US supermarkets up to annual cap.", None),
            ("wendy-csr", "1x Chase UR", "Fallback for World of Hyatt point accumulation if Amex Gold is inactive.", "Hyatt priority"),
            ("douglas-citi-strata-elite", "1.5x Citi TYP", "Douglas-only non-bonus fallback.", "Douglas Only"),
        ]
    if category == "delta_flights":
        return [
            ("wendy-amex-plat-consumer", "5x Amex MR", "5x on flights booked directly with Delta + strong travel protections.", "Top Multiplier"),
            ("wendy-amex-biz-plat", "5x Amex MR", "5x on prepaid flights booked via Amex Travel (check airline fee selection).", None),
            ("wendy-delta-reserve", "3x SkyMiles + MQDs", "Use when prioritizing MSP Delta Medallion MQD Boost ($1 MQD per $10 spend).", "Medallion priority"),
            ("douglas-delta-reserve", "3x SkyMiles + MQDs", "Douglas MSP Delta Reserve for Medallion MQDs & perks.", "Medallion priority"),
            ("wendy-csr", "4x/3x Chase UR", "Strong trip delay/cancellation coverage + 1:1 Hyatt transfers.", None),
            ("douglas-csr", "4x/3x Chase UR", "Strong trip delay/cancellation coverage + 1:1 Hyatt transfers.", None),
        ]
    if category == "flights_other":
        return [
            ("wendy-amex-plat-consumer", "5x Amex MR", "5x booked directly with airlines.", "Top Multiplier"),
            ("wendy-csr", "4x/3x Chase UR", "Strong trip protection + flexible Chase UR -> World of Hyatt transfers.", "Hyatt priority"),
            ("douglas-csr", "4x/3x Chase UR", "Strong trip protection + flexible Chase UR -> World of Hyatt transfers.", "Hyatt priority"),
            ("douglas-citi-strata-elite", "1.5x Citi TYP", "Douglas-only fallback.", "Douglas Only"),
        ]
    if category == "hyatt_hotels":
        return [
            ("wendy-csr", "4x/3x Chase UR", "Direct Hyatt spend earns Chase UR transferable 1:1 to World of Hyatt.", "Hyatt priority"),
            ("douglas-csr", "4x/3x Chase UR", "Direct Hyatt spend earns Chase UR transferable 1:1 to World of Hyatt.", "Hyatt priority"),
            ("wendy-delta-reserve", "1x + MQDs", "Only if chasing Delta Medallion MQD Boost threshold.", "Medallion priority"),
            ("douglas-citi-strata-elite", "Portal bonus", "Douglas-only: use only when redeeming annual Citi Travel hotel benefit.", "Douglas Only"),
        ]
    if category == "rideshare_transit":
        return [
            ("wendy-delta-reserve", "$10/mo Rideshare Credit", "Use first each month until Wendy's rideshare credit is marked used.", "Credit first"),
            ("douglas-delta-reserve", "$10/mo Rideshare Credit", "Use first each month until Douglas's rideshare credit is marked used.", "Credit first"),
            ("wendy-csr", "3x Chase UR", "Broad transit/travel multiplier feeding 1:1 Hyatt transfers.", "Hyatt priority"),
            ("douglas-csr", "3x Chase UR", "Broad transit/travel multiplier feeding 1:1 Hyatt transfers.", "Hyatt priority"),
        ]
    return [
        ("wendy-delta-reserve", "1x + MQDs", "Wendy default catch-all when working toward Delta Medallion status.", "Medallion priority"),
        ("wendy-csr", "1x Chase UR", "Wendy catch-all when prioritizing World of Hyatt points.", "Hyatt priority"),
        ("douglas-citi-strata-elite", "1.5x Citi TYP", "Douglas-only highest flat multiplier on general spend.", "Douglas Only"),
        ("douglas-csr", "1x Chase UR", "Douglas catch-all feeding 1:1 World of Hyatt transfers.", "Hyatt priority"),
    ]


def recommend_cards(query: str, person: str = "wendy", is_citi_nights: bool | None = None) -> dict[str, Any]:
    selected_person = (person or "wendy").strip().lower()
    if selected_person not in ("wendy", "douglas", "household"):
        selected_person = "wendy"

    citi_nights = is_citi_nights_now() if is_citi_nights is None else bool(is_citi_nights)
    category = _normalize_category(query)
    allowed_ids = {c.id for c in get_cards(selected_person)}

    recommendations: list[CardRecommendation] = []
    for card_id, rate_label, reason, badge in _ranked_rules(category, citi_nights):
        if card_id not in allowed_ids:
            continue
        card = CARDS_BY_ID[card_id]
        if selected_person == "wendy" and card.citi_nights_exclusive:
            continue
        recommendations.append(CardRecommendation(len(recommendations) + 1, card, rate_label, reason, badge))

    return {
        "person": selected_person,
        "query": query,
        "category": category,
        "citi_nights_active": citi_nights,
        "recommendations": [r.to_dict() for r in recommendations],
    }
