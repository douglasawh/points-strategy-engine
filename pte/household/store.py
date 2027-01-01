"""SQLite-backed store for expiring credit toggles + Google Sheets adapter hook."""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from pte.household.wallet import SEED_CREDITS, effective_credit_amount


def default_db_path() -> Path:
    env_path = os.getenv("PTE_CREDITS_DB_PATH")
    if env_path:
        return Path(env_path)
    return Path("data") / "household_credits.db"


class CreditsStore:
    """Lightweight SQLite store persisting one-tap used/remaining credit toggles."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._seed_missing()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS credit_states (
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
            conn.commit()

    def _seed_missing(self) -> None:
        with closing(self._connect()) as conn:
            for item in SEED_CREDITS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO credit_states (
                        id, owner, card_id, card_name, title,
                        amount_usd, period, expires_label, notes, used
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (
                        item.id,
                        item.owner,
                        item.card_id,
                        item.card_name,
                        item.title,
                        item.amount_usd,
                        item.period,
                        item.expires_label,
                        item.notes,
                    ),
                )
            # Migrate previously seeded semi-annual credits from legacy 'quarterly' label.
            conn.execute(
                """
                UPDATE credit_states
                SET period = 'semi-annual'
                WHERE id IN ('w-amex-plat-saks-semi', 'w-biz-plat-dell-semi')
                  AND period = 'quarterly'
                """
            )
            conn.commit()

    def list_credits(self, person: str = "all", period: str = "all", status: str = "all") -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        p = (person or "all").strip().lower()
        if p in ("wendy", "douglas"):
            clauses.append("owner = ?")
            params.append(p)
        per = (period or "all").strip().lower()
        if per in ("semi_annual", "semiannual"):
            per = "semi-annual"
        if per in ("monthly", "quarterly", "semi-annual", "annual"):
            clauses.append("period = ?")
            params.append(per)
        st = (status or "all").strip().lower()
        if st == "remaining":
            clauses.append("used = 0")
        elif st == "used":
            clauses.append("used = 1")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT id, owner, card_id, card_name, title, amount_usd,
                   period, expires_label, notes, used, updated_at, updated_by
            FROM credit_states
            {where}
            ORDER BY used ASC, CASE period WHEN 'monthly' THEN 1 WHEN 'quarterly' THEN 2 WHEN 'semi-annual' THEN 3 ELSE 4 END, owner ASC, card_name ASC
        """
        with closing(self._connect()) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [{**dict(r), "used": bool(r["used"])} for r in rows]

    def get_credit(self, credit_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM credit_states WHERE id = ?", (credit_id,)).fetchone()
        return {**dict(row), "used": bool(row["used"])} if row else None

    def toggle_credit(self, credit_id: str, used: bool | None = None, updated_by: str | None = None) -> dict[str, Any] | None:
        current = self.get_credit(credit_id)
        if not current:
            return None
        new_used = (not current["used"]) if used is None else bool(used)
        ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
        actor = (updated_by or "").strip().lower() or None
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE credit_states SET used = ?, updated_at = ?, updated_by = ? WHERE id = ?",
                (1 if new_used else 0, ts, actor, credit_id),
            )
            conn.commit()
        return self.get_credit(credit_id)

    def summary(self, credits: list[dict[str, Any]] | None = None, month: int | None = None) -> dict[str, Any]:
        items = credits if credits is not None else self.list_credits()
        remaining = [c for c in items if not c["used"]]
        used = [c for c in items if c["used"]]
        return {
            "total_count": len(items),
            "remaining_count": len(remaining),
            "used_count": len(used),
            "remaining_usd": round(sum(effective_credit_amount(c["id"], float(c["amount_usd"]), month=month) for c in remaining), 2),
            "used_usd": round(sum(effective_credit_amount(c["id"], float(c["amount_usd"]), month=month) for c in used), 2),
        }


@runtime_checkable
class SheetsCreditsAdapter(Protocol):
    """Adapter contract for syncing with the 2027 Household Benefits Tracker Sheet via env vars only."""

    def pull_credits(self) -> list[dict[str, Any]]:
        ...

    def push_toggle(self, credit_id: str, used: bool, updated_by: str | None = None) -> None:
        ...
