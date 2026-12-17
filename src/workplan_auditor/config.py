from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "rules.yaml"


def load_rules_config(path: Path | None = None) -> dict[str, Any]:
    cfg_path = path or Path(os.getenv("RULES_CONFIG_PATH", str(DEFAULT_CONFIG_PATH)))
    with cfg_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def get_ai_settings() -> dict[str, Any]:
    base_url = os.getenv("AI_BASE_URL", "").strip()
    api_key = os.getenv("AI_API_KEY", "").strip()
    model = os.getenv("AI_MODEL", "Qwen/Qwen2.5-32B-Instruct").strip()
    timeout = float(os.getenv("AI_TIMEOUT_SECONDS", "45"))
    return {
        "enabled": bool(base_url),
        "base_url": base_url.rstrip("/"),
        "api_key": api_key or "not-needed",
        "model": model,
        "timeout": timeout,
    }


def get_default_term() -> str:
    return os.getenv("DEFAULT_TERM", "winter_2027").strip()
