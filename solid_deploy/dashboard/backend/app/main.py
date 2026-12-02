"""FastAPI application entrypoint.

Boots the FastAPI app, configures CORS, and registers each class-based
view router. The app is intentionally small: business logic lives in
the services layer; routes are thin adapters; configuration is
environment-driven via app.config.Settings.

Run locally:
    uvicorn app.main:app --reload --port 8001

Test mode:
    pytest backend/tests/
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routes.card import CardRouter
from app.routes.chain import ChainRouter
from app.routes.pods import PodsRouter
from app.routes.provenance import ProvenanceRouter
from app.routes.round import RoundRouter
from app.routes.rules import RulesRouter
from app.routes.saturation import SaturationRouter


def build_app() -> FastAPI:
    """Factory — used by both production boot and tests."""
    settings = get_settings()
    app = FastAPI(
        title="CPSIoTSec stepwise-privacy-cards dashboard",
        description=(
            "Backend for the interactive cross-IdP federation dashboard. "
            "Exposes the FL harness, pod federation, rule engine, hash "
            "chain, and saturation curve to the React frontend."
        ),
        version="0.1.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register each route module
    PodsRouter().attach(app)
    ChainRouter().attach(app)
    RulesRouter().attach(app)
    CardRouter().attach(app)
    SaturationRouter().attach(app)
    RoundRouter().attach(app)
    ProvenanceRouter().attach(app)

    @app.get("/api/health", tags=["meta"])
    def health() -> dict:
        return {
            "status": "ok",
            "service": "flta-dashboard-backend",
            "version": app.version,
        }

    return app


app = build_app()
