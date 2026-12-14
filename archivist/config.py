"""Settings, read from environment variables (or CLI flags, which set the same variables)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    value = os.environ.get(name, "").strip()
    return value or default


@dataclass(frozen=True)
class Settings:
    kb_dir: Path = field(default_factory=lambda: Path(_env("ARCHIVIST_KB_DIR", str(ROOT / "data" / "kb"))))
    state_dir: Path = field(default_factory=lambda: Path(_env("ARCHIVIST_STATE_DIR", str(ROOT / "data" / "state"))))
    # Who this server acts for, and what that identity may do: reader, contributor or reviewer.
    role: str = field(default_factory=lambda: _env("ARCHIVIST_ROLE", "contributor").lower())
    actor: str = field(default_factory=lambda: _env("ARCHIVIST_ACTOR", "ai-agent"))
    # Below this share of the query's weight matched, search reports found=false instead of guessing.
    min_relevance: float = field(default_factory=lambda: float(_env("ARCHIVIST_MIN_RELEVANCE", "0.45")))
    max_results: int = 10
    # Only used by the HTTP transport.
    http_token: str = field(default_factory=lambda: _env("ARCHIVIST_HTTP_TOKEN", ""))
