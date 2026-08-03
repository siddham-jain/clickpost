"""Configuration loading. Weights and account lists stay out of the code."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .models import Account

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_DIR = REPO_ROOT / "config"
DEFAULT_DB_PATH = REPO_ROOT / "data" / "intent.db"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "output"


@dataclass
class Taxonomy:
    """The scoring rulebook, loaded from config/taxonomy.yaml."""

    categories: dict[str, dict[str, Any]]
    signals: dict[str, dict[str, Any]]
    fit: dict[str, Any]
    tiers: dict[str, float]
    vendors: dict[str, dict[str, list[str]]]
    job_titles: dict[str, list[str]]
    news_rules: dict[str, list[str]]
    policy_rules: dict[str, list[str]]
    cross_border_markers: list[str]

    def category_of(self, signal_type: str) -> str:
        return self.signals[signal_type]["category"]

    def is_collected(self, signal_type: str) -> bool:
        return self.signals[signal_type].get("status", "collected") == "collected"

    def not_collected(self) -> dict[str, str]:
        """Signal types the taxonomy defines but no permitted source can capture."""
        return {
            name: " ".join(spec.get("blocked_by", "").split())
            for name, spec in self.signals.items()
            if spec.get("status") == "not_collected"
        }

    def weight_of(self, signal_type: str) -> float:
        return float(self.signals[signal_type]["weight"])

    def half_life_of(self, signal_type: str) -> float | None:
        value = self.signals[signal_type].get("half_life_days")
        return float(value) if value else None

    def why(self, signal_type: str) -> str:
        return " ".join(self.signals[signal_type].get("why", "").split())

    @classmethod
    def load(cls, path: Path) -> "Taxonomy":
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls(
            categories=raw["categories"],
            signals=raw["signals"],
            fit=raw["fit"],
            tiers=raw["tiers"],
            vendors=raw["vendors"],
            job_titles=raw["job_titles"],
            news_rules=raw["news_rules"],
            policy_rules=raw["policy_rules"],
            cross_border_markers=raw["cross_border_markers"],
        )


@dataclass
class LLMSettings:
    """OpenRouter is used through its OpenAI compatible chat completions API."""

    api_key: str = ""
    base_url: str = "https://openrouter.ai/api/v1"
    model: str = "openai/gpt-4o-mini"
    temperature: float = 0.4
    max_tokens: int = 1200
    timeout: int = 90
    referer: str = "https://github.com/clickpost-intent-prototype"
    title: str = "ClickPost Intent Prototype"

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    @classmethod
    def from_env(cls) -> "LLMSettings":
        return cls(
            api_key=os.getenv("OPENROUTER_API_KEY", "").strip(),
            base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").strip(),
            model=os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini").strip(),
            temperature=float(os.getenv("OPENROUTER_TEMPERATURE", "0.4")),
            max_tokens=int(os.getenv("OPENROUTER_MAX_TOKENS", "1200")),
        )


@dataclass
class Settings:
    config_dir: Path = DEFAULT_CONFIG_DIR
    db_path: Path = DEFAULT_DB_PATH
    output_dir: Path = DEFAULT_OUTPUT_DIR
    cache_ttl_hours: int = 72
    request_timeout: int = 25
    host_delay_seconds: float = 1.0
    # Hosts that publish their own rate limit get it honoured rather than probed.
    # GDELT asks for no more than one request every five seconds.
    host_delays: dict[str, float] = field(
        default_factory=lambda: {"api.gdeltproject.org": 6.0}
    )
    workers: int = 8
    news_window_days: int = 365
    forum_window_days: int = 365
    user_agent: str = (
        "ClickPostIntentPrototype/0.1 (research prototype; contact: sdr-ops@example.com)"
    )
    llm: LLMSettings = field(default_factory=LLMSettings.from_env)

    @property
    def accounts_path(self) -> Path:
        return self.config_dir / "accounts.yaml"

    @property
    def taxonomy_path(self) -> Path:
        return self.config_dir / "taxonomy.yaml"


def load_accounts(path: Path) -> list[Account]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [Account.from_dict(entry) for entry in raw["accounts"]]
