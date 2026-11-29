"""Shared budget meter and optional live LLM calls for lab sessions."""
from __future__ import annotations

import threading
from typing import Any

MODEL_RATES: dict[str, tuple[float, float]] = {
    "gpt-6-luna": (0.10, 0.50),
    "gpt-6.1-sol": (2.00, 10.00),
    "gpt-6.1-terra": (1.00, 5.00),
    "gpt-6-astra": (10.00, 50.00),
    "gpt-5-mini": (0.25, 2.00),
    "gpt-5": (1.25, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}


class BudgetMeter:
    """Thread-safe shared spend meter across parallel brand sessions."""

    def __init__(self, cap_usd: float):
        self.cap_usd = float(cap_usd)
        self._lock = threading.Lock()
        self.usd = 0.0
        self.calls = 0
        self.tokens_in = 0
        self.tokens_out = 0

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "usd": round(self.usd, 6),
                "calls": self.calls,
                "tokens_in": self.tokens_in,
                "tokens_out": self.tokens_out,
                "cap_usd": self.cap_usd,
            }

    def charge(self, *, model: str, tokens_in: int, tokens_out: int) -> float:
        if model not in MODEL_RATES:
            raise ValueError(f"Unknown rates for {model}: add to MODEL_RATES before using")
        ir, orr = MODEL_RATES[model]
        cost = (tokens_in * ir + tokens_out * orr) / 1_000_000
        with self._lock:
            if self.usd >= self.cap_usd:
                raise RuntimeError(
                    f"Budget cap ${self.cap_usd:.2f} reached. Stopping before another API call."
                )
            self.usd += cost
            self.calls += 1
            self.tokens_in += tokens_in
            self.tokens_out += tokens_out
            return cost

    def ensure_under_cap(self) -> None:
        with self._lock:
            if self.usd >= self.cap_usd:
                raise RuntimeError(
                    f"Budget cap ${self.cap_usd:.2f} reached. Stopping before another API call."
                )


def _supports_reasoning(model: str) -> bool:
    m = model.lower()
    return any(x in m for x in ("gpt-5", "gpt-6", "o1", "o3", "o4"))


def live_call(
    client: Any,
    *,
    model: str,
    instructions: str,
    input_text: str,
    max_output: int,
    meter: BudgetMeter,
) -> tuple[str, int, int, float]:
    """Return (text, tokens_in, tokens_out, cost_usd)."""
    meter.ensure_under_cap()
    kwargs: dict[str, Any] = dict(
        model=model,
        instructions=instructions,
        input=input_text,
        max_output_tokens=max_output,
        store=False,
    )
    if _supports_reasoning(model):
        kwargs["reasoning"] = {"effort": "low"}
    response = client.responses.create(**kwargs)
    used_in = getattr(getattr(response, "usage", None), "input_tokens", 0) or 0
    used_out = getattr(getattr(response, "usage", None), "output_tokens", 0) or 0
    cost = meter.charge(model=model, tokens_in=used_in, tokens_out=used_out)
    text = (response.output_text or "").strip()
    if not text:
        raise RuntimeError("Model returned empty output; raise max_output_tokens or lower reasoning effort")
    return text, used_in, used_out, cost
