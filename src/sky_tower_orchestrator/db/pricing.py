"""Provider-agnostic pricing registry and cost resolver — the COST SSOT (Strategy B).

Sky Tower tracks every CLI spawn's usage with TWO independent strategy layers:

* **Strategy A — TOKEN COUNTING** (``runner/output.py::extract_tokens`` + ``_TOKEN_STRATEGIES``).
  Tokens are the universal, must-capture primitive; each adapter reports them differently
  (or not at all → local estimate). That layer answers *how many tokens*.
* **Strategy B — COST PRICING (this module).** Cost is a SEPARATE, provider-owned,
  frequently-changing concern, so it lives apart from token counting. Given (provider, model,
  tokens) it answers *how many dollars*. This is the ONE place rates live — never hard-code a
  $/token rate anywhere else; add it to ``PRICING`` here.

Keeping the two apart means a rate change touches only this table, and a new engine's token
extraction touches only ``_TOKEN_STRATEGIES`` — neither disturbs the other.

Lives in ``db/`` (not ``http_server/``) so the invocation projector
(``db/queries/invocation_projection.py``) can price a row without an upward import —
the layer rule is ``db/`` imports nothing internal. ``http_server/telemetry_registry.py``
re-exports the symbols below for backward compatibility; do not hand-edit that file's
copy of this table again.
"""

from __future__ import annotations

from typing import TypedDict

# Maps model-name prefixes to provider/adapter slugs.
# Shared by pricing.py and blueprints/telemetry.py (via the telemetry_registry
# re-export) — single source of truth.
_ADAPTER_PREFIXES: list[tuple[tuple[str, ...], str]] = [
    (("claude-",), "claude"),
    (("gpt-", "o1-", "o3-", "o4-"), "codex"),
    (("gemini-",), "google"),
    (("copilot-",), "copilot"),
]

# Keyed by provider slug → model-family-prefix → (input_$/MTok, output_$/MTok).
# Prefix matching: longest matching prefix wins.
#
# Rates verified 2026-07-15 against the providers' own pricing:
#   - Anthropic: the claude-api skill model table (platform.claude.com/docs/.../pricing).
#   - OpenAI:    developers.openai.com/api/docs/pricing.
#   - Google:    ai.google.dev/gemini-api/docs/pricing.
# Longest-prefix wins, so a specific model (e.g. "claude-opus-4-1") overrides its family default.
PRICING: dict[str, dict[str, tuple[float, float]]] = {
    "claude": {
        "claude-fable-5": (10.00, 50.00),
        # Opus 4.5+ is $5/$25; only legacy 4.0/4.1 were $15/$75 (kept via the longer prefixes).
        "claude-opus-4": (5.00, 25.00),
        "claude-opus-4-0": (15.00, 75.00),
        "claude-opus-4-1": (15.00, 75.00),
        "claude-sonnet-5": (3.00, 15.00),  # $2/$10 intro through 2026-08-31
        "claude-sonnet-4": (3.00, 15.00),  # Sonnet 4.5 / 4.6
        "claude-haiku-4": (1.00, 5.00),  # Haiku 4.5
    },
    # gpt-* → codex provider (see _ADAPTER_PREFIXES). codex spawns with no explicit --model, so the
    # user's codex 0.142 runs report `gpt-5` / `gpt-5-codex` → priced via the "gpt-5" prefix.
    "codex": {
        "gpt-5": (1.25, 10.00),  # base GPT-5 / gpt-5-codex (launch rate)
        "gpt-5.3-codex": (1.75, 14.00),
        "gpt-5.4": (2.50, 15.00),
        "gpt-5.5": (5.00, 30.00),
        "gpt-5.6-sol": (5.00, 30.00),
        "gpt-5.6-terra": (2.50, 15.00),
        "gpt-5.6-luna": (1.00, 6.00),
        "gpt-4o": (2.50, 10.00),
        "o1": (15.00, 60.00),
        "o3": (10.00, 40.00),
    },
    # Gemini 2.5 Pro is context-tiered (≤200k / >200k); we price the ≤200k rate (the common case;
    # >200k is (2.50, 15.00)). agy / antigravity default to gemini-2.5-pro.
    "google": {
        "gemini-2.5-pro": (1.25, 10.00),
        "gemini-2.5-flash-lite": (0.10, 0.40),
        "gemini-2.5-flash": (0.30, 2.50),
    },
    "antigravity": {
        "gemini-2.5-pro": (1.25, 10.00),
    },
}


# Cache-token rate multipliers, as a fraction of the model's INPUT rate:
# provider → model-family-prefix → (cache_read_mult, cache_write_mult). Longest prefix wins.
# Cache tokens are a SUBSET of tokens_in (both token strategies fold them in), so without this
# table every cached token was priced at the full input rate — a ~3-4x overstatement on a
# heavily-cached codex run, ~10x on claude cache reads. A provider/model with no entry keeps the
# old flat behavior (1.0, 1.0): no discount is ever invented for a rate we haven't verified.
#   - Anthropic: cache read 0.1x, 5-minute cache write 1.25x (all current models).
#   - OpenAI:    cached input 0.1x for the GPT-5 family; 0.5x gpt-4o / o1; 0.25x o3. No write
#                surcharge (cache writes bill as ordinary input).
CACHE_RATES: dict[str, dict[str, tuple[float, float]]] = {
    "claude": {"claude-": (0.10, 1.25)},
    "codex": {
        "gpt-5": (0.10, 1.0),
        "gpt-4o": (0.50, 1.0),
        "o1": (0.50, 1.0),
        "o3": (0.25, 1.0),
    },
}


def _longest_prefix(table: dict[str, tuple[float, float]], model: str) -> str | None:
    best: str | None = None
    for key in table:
        if model.startswith(key) and (best is None or len(key) > len(best)):
            best = key
    return best


class CacheTokens(TypedDict):
    cache_read_tokens: int
    cache_write_tokens: int


def cache_tokens_of(record: object) -> CacheTokens:
    """The ``cache_read_tokens``/``cache_write_tokens`` kwargs carried by a parsed-result /
    billing dict (0 when absent or malformed) — splat into ``estimate_cost(..., **…)``.
    """

    def _get(key: str) -> int:
        try:
            return max(0, int(record.get(key) or 0)) if isinstance(record, dict) else 0
        except (TypeError, ValueError):
            return 0

    return {
        "cache_read_tokens": _get("cache_read_tokens"),
        "cache_write_tokens": _get("cache_write_tokens"),
    }


class PricingRegistry:
    """Resolve cost_usd and cost_source for any provider/model combination."""

    def compute(
        self,
        provider: str,
        model: str,
        tokens_in: int,
        tokens_out: int,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
    ) -> tuple[float, str]:
        """Return (cost_usd, cost_source).

        Prefix-matches model against the provider's table; longest key wins.
        Returns (0.0, "unpriced") when provider is unknown or no prefix matches,
        or when both token counts are zero.

        ``cache_read_tokens``/``cache_write_tokens`` are SUBSETS of ``tokens_in``; they are
        priced at the ``CACHE_RATES`` multiples of the input rate and the remainder at the
        full input rate. Clamped so they can never exceed ``tokens_in``.
        """
        if tokens_in == 0 and tokens_out == 0:
            return (0.0, "unpriced")

        table = PRICING.get(provider, {})
        if not table:
            return (0.0, "unpriced")

        best_key = _longest_prefix(table, model)
        if best_key is None:
            return (0.0, "unpriced")

        in_rate, out_rate = table[best_key]
        cache_table = CACHE_RATES.get(provider, {})
        cache_key = _longest_prefix(cache_table, model)
        read_mult, write_mult = cache_table[cache_key] if cache_key else (1.0, 1.0)
        c_read = min(max(0, int(cache_read_tokens or 0)), tokens_in)
        c_write = min(max(0, int(cache_write_tokens or 0)), tokens_in - c_read)
        uncached = tokens_in - c_read - c_write
        input_cost = (
            (uncached + c_read * read_mult + c_write * write_mult) / 1_000_000 * in_rate
        )
        cost = round(input_cost + (tokens_out / 1_000_000 * out_rate), 6)
        return (cost, "estimated")

    def all_providers(self) -> dict[str, dict[str, dict[str, float]]]:
        """Return the full pricing table for the API endpoint."""
        return {
            provider: {
                model: {"input": in_rate, "output": out_rate}
                for model, (in_rate, out_rate) in models.items()
            }
            for provider, models in PRICING.items()
        }


def infer_provider(model: str) -> str:
    """Return the provider slug for *model* via prefix match, or ``"unknown"``."""
    m = (model or "").lower()
    for prefixes, slug in _ADAPTER_PREFIXES:
        if any(m.startswith(p) for p in prefixes):
            return slug
    return "unknown"


def estimate_cost(
    model: str,
    tokens_in: int,
    tokens_out: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> tuple[float, str]:
    """Resolve (cost_usd, cost_source) for *model*, inferring its provider from the name."""
    return PricingRegistry().compute(
        infer_provider(model),
        model,
        tokens_in,
        tokens_out,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
    )


# When only an adapter slug is known (a renderer one-shot spawns with no explicit --model, so
# the CLI runs its built-in default), fall back to that adapter's representative model family so
# a token-bearing run can still be estimated. Advisory only (cost_source stays "estimated").
ADAPTER_DEFAULT_MODEL: dict[str, str] = {
    "codex": "gpt-5",
    "claude": "claude-sonnet-4",
    "agy": "gemini-2.5-pro",
    "antigravity": "gemini-2.5-pro",
    "gemini": "gemini-2.5-pro",
}


def estimate_cost_for(
    name: str,
    tokens_in: int,
    tokens_out: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> tuple[float, str]:
    """Like :func:`estimate_cost`, but *name* may be a model OR an adapter slug.

    Tries *name* as a model first; if it doesn't resolve to a priced provider, retries with the
    adapter's default model family (``ADAPTER_DEFAULT_MODEL``). Returns (0.0, "unpriced") when
    neither resolves or there are no tokens.
    """
    cache = {
        "cache_read_tokens": cache_read_tokens,
        "cache_write_tokens": cache_write_tokens,
    }
    cost, src = estimate_cost(name, tokens_in, tokens_out, **cache)
    if src == "estimated":
        return cost, src
    fallback = ADAPTER_DEFAULT_MODEL.get((name or "").strip().lower())
    if fallback:
        return estimate_cost(fallback, tokens_in, tokens_out, **cache)
    return cost, src
