from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import date
from typing import Any, Literal, Protocol, runtime_checkable

from pte.nlp.intent import Intent, parse_query

IntentName = Literal[
    "set_dates",
    "set_nonstop",
    "set_start_hotel",
    "add_alternate_hotel",
    "show_plan",
    "plan_trip",
    "help",
    "reset",
    "quit",
]

ALLOWED_INTENTS: tuple[IntentName, ...] = (
    "set_dates",
    "set_nonstop",
    "set_start_hotel",
    "add_alternate_hotel",
    "show_plan",
    "plan_trip",
    "help",
    "reset",
    "quit",
)

DEFAULT_SLOTS: dict[str, Any] = {
    "start": None,
    "end": None,
    "prefer_nonstop": None,
    "hotel": None,
}

SYSTEM_PROMPT = """You are a strict intent extractor for a travel planner.
Return ONLY compact JSON with no explanations and no markdown.
Schema:
{
  "intent": "<one of: set_dates | set_nonstop | set_start_hotel | add_alternate_hotel | show_plan | plan_trip | help | reset>",
  "slots": {
    "start": "YYYY-MM-DD or null",
    "end": "YYYY-MM-DD or null",
    "prefer_nonstop": true/false or null,
    "hotel": "<exact name or null>"
  }
}

Rules:
- Dates: extract if present; otherwise null.
- Nonstop: infer True if user asks for nonstop/direct/no connections; False if they say not nonstop or prefer connections.
- hotel: normalize to either "Park Hyatt Tokyo" or "Andaz Tokyo Toranomon Hills" if mentioned; otherwise null.
- If user asks to generate or show the plan, intent=show_plan.
- If user asks generally to plan a trip or describes preferences without explicit action, intent=plan_trip.
- Return ONLY the JSON object. No prose, no code fences.
"""


@runtime_checkable
class IntentExtractor(Protocol):
    """Portable interface returning {"intent": ..., "slots": {...}}."""

    def extract(self, message: str) -> dict[str, Any]:
        ...


def _normalize_hotel(hotel: Any) -> str | None:
    if not isinstance(hotel, str) or not hotel.strip():
        return None
    h = hotel.lower().strip()
    if h.startswith("park"):
        return "Park Hyatt Tokyo"
    if h.startswith("andaz"):
        return "Andaz Tokyo Toranomon Hills"
    return hotel.strip()


def _serialize_date(value: Any) -> str | None:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _normalize_payload(intent: str, raw_slots: dict[str, Any] | None) -> dict[str, Any]:
    name = intent if intent in ALLOWED_INTENTS else "plan_trip"
    src = raw_slots if isinstance(raw_slots, dict) else {}
    slots = dict(DEFAULT_SLOTS)
    slots["start"] = _serialize_date(src.get("start"))
    slots["end"] = _serialize_date(src.get("end"))
    if isinstance(src.get("prefer_nonstop"), bool):
        slots["prefer_nonstop"] = src["prefer_nonstop"]
    slots["hotel"] = _normalize_hotel(src.get("hotel"))
    return {"intent": name, "slots": slots}


class DeterministicIntentExtractor:
    """Zero-LLM default extractor backed by pte.nlp.intent.parse_query."""

    def extract(self, message: str) -> dict[str, Any]:
        result = parse_query(message)
        if isinstance(result, Intent):
            return _normalize_payload(result.name, result.slots)
        if isinstance(result, dict):
            return _normalize_payload(str(result.get("intent", "plan_trip")), result.get("slots"))
        return _normalize_payload("plan_trip", None)


class OllamaIntentExtractor:
    """Optional local LLM extractor wrapping pte.nlp.llm_intent_ollama."""

    def __init__(self, model: str | None = None, temperature: float = 0.1) -> None:
        self.model = model or os.getenv("PTE_OLLAMA_MODEL", "llama3")
        self.temperature = temperature

    def extract(self, message: str) -> dict[str, Any]:
        try:
            from pte.nlp.llm_intent_ollama import llm_extract_intent
        except ImportError as exc:
            raise RuntimeError(
                "Ollama provider selected but 'ollama' package is not installed. "
                "Install with: pip install '.[ollama]'"
            ) from exc

        data = llm_extract_intent(message, model=self.model, temperature=self.temperature)
        if isinstance(data, dict):
            return _normalize_payload(str(data.get("intent", "plan_trip")), data.get("slots"))
        return DeterministicIntentExtractor().extract(message)


class OpenAICompatIntentExtractor:
    """Optional OpenAI-compatible HTTP endpoint extractor using Python stdlib only."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.base_url = (base_url or os.getenv("PTE_LLM_BASE_URL", "")).rstrip("/")
        self.api_key = api_key or os.getenv("PTE_LLM_API_KEY", "")
        self.model = model or os.getenv("PTE_LLM_MODEL", "gpt-4o-mini")
        self.timeout = timeout
        if not self.base_url:
            raise ValueError(
                "PTE_LLM_BASE_URL must be set when PTE_LLM_PROVIDER=openai-compat."
            )

    def extract(self, message: str) -> dict[str, Any]:
        url = f"{self.base_url}/chat/completions"
        payload = json.dumps(
            {
                "model": self.model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": message},
                ],
            }
        ).encode("utf-8")

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"OpenAI-compatible intent extraction failed: {exc}") from exc

        content = body["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        return _normalize_payload(str(parsed.get("intent", "plan_trip")), parsed.get("slots"))


def get_intent_extractor(provider: str | None = None) -> IntentExtractor:
    """Factory reading PTE_LLM_PROVIDER=none|ollama|openai-compat (default: none)."""
    selected = (provider or os.getenv("PTE_LLM_PROVIDER", "none")).strip().lower()
    if selected in ("", "none", "deterministic", "rules"):
        return DeterministicIntentExtractor()
    if selected == "ollama":
        return OllamaIntentExtractor()
    if selected in ("openai-compat", "openai_compat", "openai"):
        return OpenAICompatIntentExtractor()
    raise ValueError(
        f"Unsupported PTE_LLM_PROVIDER={selected!r}. Expected: none, ollama, or openai-compat."
    )
