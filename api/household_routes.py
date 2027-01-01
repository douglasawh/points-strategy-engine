"""Mobile-first household PWA shell, HTMX partials, and JSON API routes."""
from __future__ import annotations

import html
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

from pte.household.store import CreditsStore
from pte.household.wallet import (
    CATEGORIES,
    get_cards,
    is_citi_nights_now,
    recommend_cards,
)

router = APIRouter()

_store: CreditsStore | None = None


def set_store(store: CreditsStore) -> None:
    """Override the module-level CreditsStore (used by tests for isolation)."""
    global _store
    _store = store


def get_store() -> CreditsStore:
    """Return the active CreditsStore, lazily initializing SQLite on first use."""
    global _store
    if _store is None:
        _store = CreditsStore()
    return _store


class ToggleCreditRequest(BaseModel):
    used: bool | None = None
    updated_by: str | None = None


def _parse_bool(value: str | None) -> bool | None:
    if value is None or value == "":
        return None
    v = value.strip().lower()
    if v in ("true", "1", "yes", "on"):
        return True
    if v in ("false", "0", "no", "off"):
        return False
    return None


@router.get("/api/household/recommend")
def api_recommend(
    category: str = Query("dining"),
    person: str = Query("wendy"),
    citi_nights: str | None = Query(None),
) -> dict[str, Any]:
    return recommend_cards(category, person=person, is_citi_nights=_parse_bool(citi_nights))


@router.get("/api/household/credits")
def api_list_credits(
    person: str = Query("all"),
    period: str = Query("all"),
    status: str = Query("all"),
) -> dict[str, Any]:
    store = get_store()
    credits = store.list_credits(person=person, period=period, status=status)
    return {
        "credits": credits,
        "summary": store.summary(credits),
    }


@router.post("/api/household/credits/{credit_id}/toggle")
def api_toggle_credit(
    credit_id: str,
    payload: ToggleCreditRequest | None = None,
) -> dict[str, Any]:
    store = get_store()
    body = payload or ToggleCreditRequest()
    updated = store.toggle_credit(credit_id, used=body.used, updated_by=body.updated_by)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Credit '{credit_id}' not found")
    return updated


@router.get("/api/household/cards")
def api_list_cards(person: str = Query("all")) -> dict[str, Any]:
    p = "household" if person.strip().lower() == "all" else person
    cards = [c.to_dict() for c in get_cards(p)]
    return {"person": p, "cards": cards}


@router.get("/manifest.json")
def pwa_manifest() -> JSONResponse:
    return JSONResponse(
        {
            "name": "Household Points & Wallet",
            "short_name": "Points Wallet",
            "start_url": "/app",
            "display": "standalone",
            "background_color": "#0f172a",
            "theme_color": "#0f172a",
            "icons": [
                {
                    "src": "/static/icon.svg",
                    "sizes": "any",
                    "type": "image/svg+xml",
                    "purpose": "any maskable",
                }
            ],
        }
    )


@router.get("/static/icon.svg")
def pwa_icon() -> Response:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">'
        '<rect width="128" height="128" rx="28" fill="#0f172a"/>'
        '<rect x="18" y="34" width="92" height="60" rx="12" fill="#1e293b" stroke="#38bdf8" stroke-width="5"/>'
        '<rect x="28" y="48" width="22" height="16" rx="4" fill="#fbbf24"/>'
        '<rect x="28" y="74" width="52" height="6" rx="3" fill="#94a3b8"/>'
        '</svg>'
    )
    return Response(content=svg, media_type="image/svg+xml")


@router.get("/sw.js")
def pwa_service_worker() -> Response:
    js = (
        "const CACHE = 'pte-household-v1';\n"
        "self.addEventListener('install', (e) => self.skipWaiting());\n"
        "self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));\n"
        "self.addEventListener('fetch', (e) => {\n"
        "  if (e.request.method !== 'GET') return;\n"
        "  e.respondWith(fetch(e.request).catch(() => caches.match('/app')));\n"
        "});\n"
    )
    return Response(content=js, media_type="application/javascript")


def _esc(val: object) -> str:
    return html.escape(str(val), quote=True)


def _render_recommend_html(query: str, person: str, citi_nights: bool | None) -> str:
    result = recommend_cards(query, person=person, is_citi_nights=citi_nights)
    recs = result["recommendations"]
    active_cn = result["citi_nights_active"]
    badge_cn = (
        '<span class="pill pill-amber">Citi Nights 6x ACTIVE</span>'
        if active_cn
        else '<span class="pill pill-slate">Citi Nights Fri/Sat 5 PM–5 AM CT</span>'
    )
    cards_html = []
    for r in recs:
        extra_badge = f'<span class="pill pill-sky">{_esc(r["badge"])}</span>' if r.get("badge") else ""
        verify_cls = " card-warn" if r.get("verify_active") else ""
        cards_html.append(
            f'<div class="card{verify_cls}">'
            f'<div class="card-top">'
            f'<div class="rank">#{r["rank"]}</div>'
            f'<div class="card-main">'
            f'<div class="card-title">{_esc(r["card_name"])}</div>'
            f'<div class="card-sub">{_esc(r["owner"].title())} • {_esc(r["issuer"])}</div>'
            f'</div>'
            f'<div class="rate">{_esc(r["rate_label"])}</div>'
            f'</div>'
            f'<p class="card-reason">{_esc(r["reason"])}</p>'
            f'<div class="pill-row">{extra_badge}</div>'
            f'</div>'
        )
    return f'<div class="meta-bar"><span>Showing for <strong>{_esc(result["person"].title())}</strong></span>{badge_cn}</div>{"".join(cards_html)}'


def _render_credits_html(person: str, period: str, status: str) -> str:
    store = get_store()
    credits = store.list_credits(person=person, period=period, status=status)
    summary = store.summary(credits)
    rows = []
    for c in credits:
        used = bool(c["used"])
        btn_label = "Used ✓" if used else "Mark used"
        btn_cls = "btn-used" if used else "btn-use"
        row_cls = "credit-card credit-done" if used else "credit-card"
        rows.append(
            f'<div class="{row_cls}">'
            f'<div class="credit-info">'
            f'<div class="credit-title">{_esc(c["title"])} <span class="amount">${c["amount_usd"]:.0f}</span></div>'
            f'<div class="credit-sub">{_esc(c["owner"].title())} • {_esc(c["card_name"])} • {_esc(c["period"].title())}</div>'
            f'<div class="credit-meta">Expires: {_esc(c["expires_label"])}</div>'
            f'</div>'
            f'<button class="btn {btn_cls}" '
            f'hx-post="/app/partials/credits/{_esc(quote(str(c["id"]), safe=""))}/toggle?person={_esc(quote(person, safe=""))}&period={_esc(quote(period, safe=""))}&status={_esc(quote(status, safe=""))}" '
            f'hx-target="#credits-panel" hx-swap="innerHTML">{btn_label}</button>'
            f'</div>'
        )
    header = (
        f'<div class="summary-bar">'
        f'<span>Remaining: <strong>${summary["remaining_usd"]:.0f}</strong> ({summary["remaining_count"]})</span>'
        f'<span>Used: <strong>${summary["used_usd"]:.0f}</strong> ({summary["used_count"]})</span>'
        f'</div>'
    )
    if not rows:
        return header + '<p class="empty">No credits match the current filters.</p>'
    return header + "".join(rows)


def _render_cards_html(person: str) -> str:
    p = "household" if person.strip().lower() == "all" else person
    cards = get_cards(p)
    items = []
    for c in cards:
        status_cls = "pill-amber" if c.verify_active else "pill-emerald" if c.status == "Keep" else "pill-slate"
        items.append(
            f'<div class="card">'
            f'<div class="card-top">'
            f'<div class="card-main">'
            f'<div class="card-title">{_esc(c.display_name)}</div>'
            f'<div class="card-sub">{_esc(c.owner.title())} • {_esc(c.issuer)}</div>'
            f'</div>'
            f'<span class="pill {status_cls}">{_esc(c.status)}</span>'
            f'</div>'
            f'<div class="credit-meta">Renewal: <strong>{_esc(c.renewal_label)}</strong></div>'
            f'<p class="card-reason">{_esc(c.priority_notes)}</p>'
            f'</div>'
        )
    return "".join(items)


@router.get("/app/partials/recommend", response_class=HTMLResponse)
def partial_recommend(
    category: str = Query("dining"),
    q: str = Query(""),
    person: str = Query("wendy"),
    citi_nights: str | None = Query(None),
) -> HTMLResponse:
    query = q.strip() or category
    return HTMLResponse(_render_recommend_html(query, person, _parse_bool(citi_nights)))


@router.get("/app/partials/credits", response_class=HTMLResponse)
def partial_credits(
    person: str = Query("all"),
    period: str = Query("all"),
    status: str = Query("all"),
) -> HTMLResponse:
    return HTMLResponse(_render_credits_html(person, period, status))


@router.post("/app/partials/credits/{credit_id}/toggle", response_class=HTMLResponse)
def partial_toggle_credit(
    credit_id: str,
    person: str = Query("all"),
    period: str = Query("all"),
    status: str = Query("all"),
) -> HTMLResponse:
    store = get_store()
    updated = store.toggle_credit(credit_id, updated_by=None if person == "all" else person)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Credit '{credit_id}' not found")
    return HTMLResponse(_render_credits_html(person, period, status))


@router.get("/app/partials/cards", response_class=HTMLResponse)
def partial_cards(person: str = Query("all")) -> HTMLResponse:
    return HTMLResponse(_render_cards_html(person))


@router.get("/app", response_class=HTMLResponse)
def pwa_shell() -> HTMLResponse:
    cn_active = is_citi_nights_now()
    cn_text = "Citi Nights 6x ON" if cn_active else "Citi Nights OFF"
    cn_cls = "pill-amber" if cn_active else "pill-slate"
    chips = "".join(
        f'<button type="button" class="chip" data-cat="{_esc(c["id"])}" '
        f'onclick="selectCategory(\'{_esc(c["id"])}\')">{_esc(c["label"])}</button>'
        for c in CATEGORIES
    )
    initial_recs = _render_recommend_html("dining", "wendy", None)
    initial_credits = _render_credits_html("all", "all", "all")
    initial_cards = _render_cards_html("all")

    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
  <meta name="theme-color" content="#0f172a">
  <link rel="manifest" href="/manifest.json">
  <link rel="icon" href="/static/icon.svg" type="image/svg+xml">
  <title>Household Points Wallet</title>
  <script src="https://unpkg.com/htmx.org@2.0.4"></script>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0f172a; color: #f1f5f9; padding-bottom: 84px; }}
    header {{ position: sticky; top: 0; z-index: 20; background: #0f172a; border-bottom: 1px solid #1e293b; padding: 14px 16px; display: flex; justify-content: space-between; align-items: center; }}
    header h1 {{ margin: 0; font-size: 1.05rem; font-weight: 700; }}
    main {{ max-width: 680px; margin: 0 auto; padding: 14px 16px; }}
    .seg {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; background: #1e293b; padding: 4px; border-radius: 12px; margin-bottom: 12px; }}
    .seg button {{ border: 0; background: transparent; color: #cbd5e1; padding: 9px 6px; border-radius: 9px; font-weight: 600; font-size: 0.85rem; cursor: pointer; }}
    .seg button.active {{ background: #38bdf8; color: #0f172a; }}
    .search {{ width: 100%; padding: 11px 13px; border-radius: 10px; border: 1px solid #334155; background: #1e293b; color: #f8fafc; font-size: 0.95rem; margin-bottom: 10px; }}
    .chips {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }}
    .chip {{ border: 1px solid #334155; background: #1e293b; color: #e2e8f0; border-radius: 999px; padding: 7px 11px; font-size: 0.78rem; cursor: pointer; }}
    .chip.active {{ background: #38bdf8; color: #0f172a; border-color: #38bdf8; font-weight: 700; }}
    .meta-bar, .summary-bar {{ display: flex; justify-content: space-between; align-items: center; font-size: 0.82rem; color: #cbd5e1; margin-bottom: 10px; gap: 8px; flex-wrap: wrap; }}
    .card, .credit-card {{ background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 12px 14px; margin-bottom: 10px; }}
    .card-warn {{ border-color: #f59e0b; }}
    .card-top {{ display: flex; align-items: flex-start; gap: 10px; }}
    .rank {{ background: #0f172a; color: #38bdf8; border-radius: 8px; padding: 4px 8px; font-weight: 700; font-size: 0.82rem; }}
    .card-main {{ flex: 1; }}
    .card-title {{ font-weight: 700; font-size: 0.96rem; }}
    .card-sub {{ font-size: 0.78rem; color: #94a3b8; margin-top: 2px; }}
    .rate {{ font-weight: 700; color: #38bdf8; font-size: 0.84rem; text-align: right; }}
    .card-reason {{ font-size: 0.83rem; color: #cbd5e1; margin: 8px 0 0; line-height: 1.4; }}
    .credit-card {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; }}
    .credit-done {{ opacity: 0.65; }}
    .credit-title {{ font-weight: 700; font-size: 0.92rem; }}
    .amount {{ color: #34d399; margin-left: 6px; }}
    .credit-sub, .credit-meta {{ font-size: 0.78rem; color: #94a3b8; margin-top: 2px; }}
    .btn {{ border: 0; border-radius: 9px; padding: 9px 12px; font-weight: 700; font-size: 0.8rem; cursor: pointer; white-space: nowrap; }}
    .btn-use {{ background: #38bdf8; color: #0f172a; }}
    .btn-used {{ background: #065f46; color: #d1fae5; }}
    .pill {{ display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 0.72rem; font-weight: 700; }}
    .pill-row {{ margin-top: 8px; }}
    .pill-amber {{ background: #78350f; color: #fde68a; }}
    .pill-sky {{ background: #0c4a6e; color: #bae6fd; }}
    .pill-emerald {{ background: #064e3b; color: #a7f3d0; }}
    .pill-slate {{ background: #334155; color: #e2e8f0; }}
    .filters {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 12px; }}
    select {{ background: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 9px; padding: 9px; font-size: 0.85rem; }}
    .tab-pane {{ display: none; }}
    .tab-pane.active {{ display: block; }}
    .bottom-nav {{ position: fixed; bottom: 0; left: 0; right: 0; background: #0f172a; border-top: 1px solid #1e293b; display: grid; grid-template-columns: repeat(3, 1fr); padding: 8px 6px calc(8px + env(safe-area-inset-bottom)); }}
    .bottom-nav button {{ border: 0; background: transparent; color: #94a3b8; font-size: 0.78rem; font-weight: 600; padding: 8px 4px; cursor: pointer; border-radius: 8px; }}
    .bottom-nav button.active {{ color: #38bdf8; background: #1e293b; }}
    .empty {{ color: #94a3b8; text-align: center; padding: 24px 0; }}
  </style>
</head>
<body>
  <header>
    <h1>Points Wallet</h1>
    <span class="pill {cn_cls}">{cn_text}</span>
  </header>
  <main>
    <div class="seg" role="group" aria-label="Person filter">
      <button type="button" class="active" data-person="wendy" onclick="setPerson('wendy')">Wendy</button>
      <button type="button" data-person="douglas" onclick="setPerson('douglas')">Douglas</button>
      <button type="button" data-person="household" onclick="setPerson('household')">Household</button>
    </div>

    <section id="tab-recommend" class="tab-pane active">
      <input id="merchant-q" class="search" type="search" placeholder="Search merchant or category (e.g., dinner, Hyatt, Uber)" oninput="refreshRecommend()">
      <div class="chips">{chips}</div>
      <div id="recommend-panel">{initial_recs}</div>
    </section>

    <section id="tab-credits" class="tab-pane">
      <div class="filters">
        <select id="credit-period" onchange="refreshCredits()">
          <option value="all">All periods</option>
          <option value="monthly">Monthly</option>
          <option value="quarterly">Quarterly</option>
          <option value="semi-annual">Semi-annual</option>
          <option value="annual">Annual</option>
        </select>
        <select id="credit-status" onchange="refreshCredits()">
          <option value="all">All status</option>
          <option value="remaining">Remaining</option>
          <option value="used">Used</option>
        </select>
      </div>
      <div id="credits-panel">{initial_credits}</div>
    </section>

    <section id="tab-cards" class="tab-pane">
      <div id="cards-panel">{initial_cards}</div>
    </section>
  </main>

  <nav class="bottom-nav">
    <button type="button" class="active" data-tab="recommend" onclick="showTab('recommend')">Which card?</button>
    <button type="button" data-tab="credits" onclick="showTab('credits')">Expiring credits</button>
    <button type="button" data-tab="cards" onclick="showTab('cards')">Card status</button>
  </nav>

  <script>
    let currentPerson = 'wendy';
    let currentCategory = 'dining';
    function setPerson(p) {{
      currentPerson = p;
      document.querySelectorAll('.seg button').forEach(b => b.classList.toggle('active', b.dataset.person === p));
      refreshRecommend();
      refreshCredits();
      refreshCards();
    }}
    function selectCategory(cat) {{
      currentCategory = cat;
      document.getElementById('merchant-q').value = '';
      document.querySelectorAll('.chip').forEach(b => b.classList.toggle('active', b.dataset.cat === cat));
      refreshRecommend();
    }}
    function refreshRecommend() {{
      const q = encodeURIComponent(document.getElementById('merchant-q').value || '');
      htmx.ajax('GET', `/app/partials/recommend?person=${{currentPerson}}&category=${{currentCategory}}&q=${{q}}`, '#recommend-panel');
    }}
    function refreshCredits() {{
      const cp = currentPerson === 'household' ? 'all' : currentPerson;
      const period = document.getElementById('credit-period').value;
      const status = document.getElementById('credit-status').value;
      htmx.ajax('GET', `/app/partials/credits?person=${{cp}}&period=${{period}}&status=${{status}}`, '#credits-panel');
    }}
    function refreshCards() {{
      const cp = currentPerson === 'household' ? 'all' : currentPerson;
      htmx.ajax('GET', `/app/partials/cards?person=${{cp}}`, '#cards-panel');
    }}
    function showTab(tab) {{
      document.querySelectorAll('.tab-pane').forEach(el => el.classList.remove('active'));
      document.getElementById(`tab-${{tab}}`).classList.add('active');
      document.querySelectorAll('.bottom-nav button').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
    }}
    if ('serviceWorker' in navigator) {{
      navigator.serviceWorker.register('/sw.js').catch(() => {{}});
    }}
  </script>
</body>
</html>"""
    return HTMLResponse(page)
