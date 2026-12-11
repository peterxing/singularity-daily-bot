"""
Settings and small helpers for the Singularity Daily bot (singularity_bot.py), kept free of the bot's dependencies so
they can be unit-tested anywhere: python -m unittest discover -s tests

Everything can be changed without editing code, through environment variables (in GitHub Actions: Settings > Secrets and
variables > Actions > Variables). Unset variables keep the defaults below.

  BOT_FORECASTERS      the forecasting ensemble, e.g. "openrouter/anthropic/claude-opus-5.5*3,openrouter/openai/gpt-6.2-sol"
                       (model*runs, comma-separated; every run is one forecast, and the forecasts are averaged)
  BOT_REASONING_EFFORT low | medium | high (default high) for the forecasters
  BOT_MAX_TOKENS       the forecasters' output budget, reasoning included (default 16000)
  BOT_RESEARCHER       the news researcher when AskNews isn't set up (default: GPT-6.2 Sol with OpenRouter's native search)
  BOT_PARSER           the small model that reads each forecast's final numbers (default Claude Haiku 5.5)
  BOT_BINARY_FLOOR     the lowest probability the bot will give (default 0.03); BOT_BINARY_CEILING the highest (0.97)
  BOT_CREDIT_RESERVE   skip a run when the OpenRouter key has less than this many dollars left (default 3), so a burst
                       of questions can't leave forecasts half-made
  BOT_DAILY_EVIDENCE   off to stop adding The Singularity Daily's and The Transhuman Daily's stories to the research
  TOURNAMENT_ID        override the seasonal FutureEval tournament (default: forecasting-tools' current one)
  MINIBENCH_ID         override the MiniBench tournament (default: "minibench")
"""
from __future__ import annotations

import json
import math
import os
import urllib.request

DEFAULT_FORECASTERS = "openrouter/anthropic/claude-opus-5.5*3,openrouter/openai/gpt-6.2-sol*1"
DEFAULT_RESEARCHER = "openrouter/openai/gpt-6.2-sol:online"
DEFAULT_PARSER = "openrouter/anthropic/claude-haiku-5.5"
DEFAULT_SUMMARIZER = "openrouter/anthropic/claude-haiku-5.5"


def env(name: str, default: str = "") -> str:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def env_float(name: str, default: float) -> float:
    try:
        return float(env(name, str(default)))
    except ValueError:
        return default


def env_int(name: str, default: int) -> int:
    try:
        return int(float(env(name, str(default))))
    except ValueError:
        return default


def parse_forecasters(spec: str) -> list[str]:
    """'a*3, b' -> ['a', 'a', 'a', 'b']. A model without '*n' runs once; n is capped at 10."""
    models: list[str] = []
    for part in (spec or "").split(","):
        part = part.strip()
        if not part:
            continue
        name, _, count = part.partition("*")
        name = name.strip()
        try:
            n = int(count) if count.strip() else 1
        except ValueError:
            n = 1
        if name:
            models.extend([name] * max(1, min(10, n)))
    return models


def forecasters() -> list[str]:
    return parse_forecasters(env("BOT_FORECASTERS", DEFAULT_FORECASTERS)) or parse_forecasters(DEFAULT_FORECASTERS)


def binary_floor_and_ceiling() -> tuple[float, float]:
    floor = min(0.2, max(0.001, env_float("BOT_BINARY_FLOOR", 0.03)))
    ceiling = max(0.8, min(0.999, env_float("BOT_BINARY_CEILING", 0.97)))
    return floor, ceiling


def aggregate_binary(values: list[float], floor: float = 0.03, ceiling: float = 0.97) -> float:
    """The plain mean of the ensemble's probabilities, clamped to [floor, ceiling].

    Bot makers' advice after Summer 2026: a few strong models, plain averaging and a clamp; saying 99% instead of 95%
    gains little when right and costs a lot when wrong.
    """
    clean = [float(v) for v in values if v is not None and not math.isnan(float(v))]
    if not clean:
        raise ValueError("no probabilities to aggregate")
    mean = sum(clean) / len(clean)
    return min(ceiling, max(floor, mean))


def daily_evidence_enabled() -> bool:
    return env("BOT_DAILY_EVIDENCE", "on").lower() not in ("off", "false", "0", "no")


def openrouter_credit_remaining(api_key: str, timeout: float = 15.0) -> float | None:
    """Dollars left on an OpenRouter key (limit_remaining), or None if the key has no limit or the check fails."""
    if not api_key:
        return None
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/key",
        headers={"Authorization": f"Bearer {api_key}", "User-Agent": "singularity-daily-bot"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8")).get("data") or {}
    except Exception:
        return None
    remaining = data.get("limit_remaining")
    return float(remaining) if isinstance(remaining, (int, float)) else None


def github_output(name: str, value: str) -> None:
    """Set a step output when running in GitHub Actions (no-op elsewhere)."""
    path = os.getenv("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")
