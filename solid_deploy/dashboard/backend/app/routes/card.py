"""GET /api/card — the worked-example privacy card."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from app.config import Settings, get_settings


class CardRouter:
    def __init__(self, settings: Settings | None = None) -> None:
        self._s = settings or get_settings()
        self.router = APIRouter(prefix="/api/card", tags=["card"])
        self._register()

    def _settings_dep(self) -> Settings:
        return self._s

    def _register(self) -> None:
        @self.router.get("")
        def get_card(settings: Settings = Depends(self._settings_dep)) -> dict:
            path = settings.card_path
            if not path.exists():
                raise HTTPException(
                    status_code=503,
                    detail=f"card not found at {path}; run `make prepare` first",
                )
            return json.loads(path.read_text())

    def attach(self, app) -> None:
        app.include_router(self.router)
