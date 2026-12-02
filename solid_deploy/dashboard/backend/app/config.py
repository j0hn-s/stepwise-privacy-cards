"""Dashboard backend settings.

Settings are read from environment variables (`FLTA_*` prefix) with
sensible defaults that point at the repository checkout's local layout.
A test fixture can override settings by setting environment variables
before `app.main:app` is imported, or by passing a config to the route
classes directly.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


# Default repo root: two parents above this file (.../solid_deploy/dashboard/backend/app/).
DEFAULT_REPO = Path(__file__).resolve().parents[4]


@dataclass(frozen=True)
class Settings:
    """Immutable application settings.

    Attributes:
      repo_root            — absolute path to the stepwise-privacy-cards checkout
      pods_dir             — where the pod federation lives
      hashchain_dir        — where coordinator-side chain blocks land
      coordinator_pubkey   — path to the published coordinator public key
      card_path            — the worked-example card JSON
      results_dir          — root for SQ-* result records
      css_instance_urls    — base URLs of running CSS instances (for online mode)
      cors_origins         — origins allowed by FastAPI's CORS middleware
      sse_keepalive_s      — SSE keepalive interval (seconds)
    """
    repo_root: Path = field(default_factory=lambda: Path(os.environ.get("FLTA_REPO", str(DEFAULT_REPO))))
    css_instance_urls: tuple[str, ...] = field(default_factory=lambda: tuple(
        os.environ.get("FLTA_CSS_URLS",
                       "http://localhost:3000,http://localhost:3001,http://localhost:3002")
        .split(",")
    ))
    cors_origins: tuple[str, ...] = field(default_factory=lambda: tuple(
        os.environ.get("FLTA_CORS_ORIGINS", "http://localhost:5173,http://localhost:3000")
        .split(",")
    ))
    sse_keepalive_s: float = float(os.environ.get("FLTA_SSE_KEEPALIVE_S", "15"))

    @property
    def pods_dir(self) -> Path:
        return self.repo_root / "pods"

    @property
    def hashchain_dir(self) -> Path:
        return self.repo_root / "results" / "hashchain"

    @property
    def coordinator_pubkey(self) -> Path:
        return self.repo_root / "solid_deploy" / "coordinator_pubkey.json"

    @property
    def populated_manifest_path(self) -> Path:
        """Written by solid_deploy/populate.py — absent until someone has
        run it against a live CSS federation. Callers must treat a
        missing file as "not yet provisioned", not an error."""
        return self.repo_root / "solid_deploy" / "populated_manifest.json"

    @property
    def card_path(self) -> Path:
        return self.repo_root / "card" / "example_chain.json"

    @property
    def results_dir(self) -> Path:
        return self.repo_root / "results"


_cached: Settings | None = None


def get_settings() -> Settings:
    """Singleton accessor — instantiates once per process."""
    global _cached
    if _cached is None:
        _cached = Settings()
    return _cached


def override_settings(s: Settings) -> None:
    """Test-only: replace the cached singleton."""
    global _cached
    _cached = s
