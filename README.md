# Points Strategy Engine

**Pull requests are welcome!** I’d love help with points calculations, travel planning, and documentation. Please use fictional examples in tests and screenshots.

Meant to be AGPL but when I did a git --force it got rewritten. I'll fix it eventually.

At first, this may be a simple financial simulator, using information about prices (cash and points) to decide when to go where.

Ultimately, the goal is that this will be a full-blown travel assistant with some sort of ollama integration built in for natural language queries.

Looking for the planning output format? See [README_PLAN.md](README_PLAN.md).

## Tech Stack

**Frontend**
- React 18 + TypeScript
- Vite
- Tailwind CSS v4
- shadcn/ui components

**Backend**
- Python 3
- FastAPI
- Pydantic
- Uvicorn

**Other**
- Streamlit (legacy web app - leaving as backup for now as things are moving fast with development)
- Ollama (for natural language processing)

## Running the App

### Backend (FastAPI)

```bash
# Create and activate a virtual environment (recommended)
python3 -m venv venv
source venv/bin/activate

# Install dependencies and run
pip install -r requirements.txt
uvicorn api.main:app --reload --port 8000
```

The API will be available at http://localhost:8000 (docs at http://localhost:8000/docs).

### Frontend (React + Vite)

For detailed frontend documentation, see [frontend/README.md](frontend/README.md).

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 in your browser.

## Quick Test

1. Start the backend in one terminal
2. Start the frontend in another terminal
3. Open http://localhost:5173
4. Try these commands in the chat:
   - `Nov 20 2027 to Dec 4 2027` - Set travel dates
   - `start at Andaz` - Set primary hotel
   - `generate plan` - Create your travel plan
## Household Mobile PWA (Wendy & Douglas)

A lightweight, mobile-first web UI is mounted directly on the FastAPI backend at `/app`:
- **Which card?** — Quick merchant/category lookup with a **Wendy / Douglas / Household** toggle. Wendy's wallet strictly excludes Citi Strata Elite (Douglas-only 6x Citi Nights Fri/Sat 5 PM–5 AM CT dining).
- **Expiring credits** — Monthly, quarterly/semi-annual, and annual credits with one-tap **Mark used / Undo** persistence via SQLite (`data/household_credits.db`, configurable via `PTE_CREDITS_DB_PATH`).
- **Card status** — Renewal dates, MSP/Delta Medallion & World of Hyatt priority notes, and keep/review status (including flagging Wendy's Amex Gold to verify active).

### Run Locally

Run `pip install -e ".[dev]"` and start the server with `PTE_LLM_PROVIDER=none uvicorn api.main:app --host 0.0.0.0 --port 8000`, then open `/app` on port 8000.

### Add to Phone Home Screen (PWA)

The app serves `/manifest.json`, `/sw.js`, and `/static/icon.svg`:
- **iOS (Safari):** Share → **Add to Home Screen**
- **Android (Chrome):** Menu → **Install app** / **Add to Home screen**

### Private Access (Tailscale or Cloudflare Access)

Do **not** expose this app publicly without authentication. Keep secrets out of the repo and protect it with one of:
- **Tailscale:** Run `tailscale serve --bg 8000` and invite Douglas and Wendy's devices to the tailnet; open the private tailnet hostname at `/app`.
- **Cloudflare Access:** Point `cloudflared tunnel` at local port 8000 and restrict the Zero Trust Access policy to only Douglas and Wendy's Google email addresses.

### Optional Google Sheets Sync Hook

Credit state defaults to local SQLite seeded from non-sensitive public benefit rules. To wire up the 2027 Household Credit Card Benefits Tracker Google Sheet later, implement `pte.household.store.SheetsCreditsAdapter` using environment variables only (never hardcode sheet IDs or credentials):
- `PTE_BENEFITS_SHEET_ID` — target Google Sheet ID
- `PTE_GOOGLE_CREDENTIALS_FILE` — path to OAuth token or service-account JSON

### Run Tests

Run `PTE_LLM_PROVIDER=none pytest -v tests/test_nlp.py tests/test_smoke.py tests/test_household.py`.
