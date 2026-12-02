"""POST /api/round/run — execute an FL round set with user-supplied parameters.

Supports two response modes:
  - Standard JSON response (default).
  - text/event-stream when the caller sets Accept: text/event-stream.
    Each per-step event is streamed via SSE for the RoundStepper panel.

The streaming mode is the *interactive* path: the user dials in σ,
clip, T, instance count etc. via the VariablePanel, hits 'run', and
the RoundStepper updates step-by-step as the events arrive.
"""

from __future__ import annotations

import json
from fastapi import APIRouter, Depends, Request
from sse_starlette.sse import EventSourceResponse

from app.models.round import RoundConfig, RoundResult, RoundRunResponse, RoundStepRecord
from app.services.harness import HarnessService


class RoundRouter:
    def __init__(self, service: HarnessService | None = None) -> None:
        self._service = service or HarnessService()
        self.router = APIRouter(prefix="/api/round", tags=["round"])
        self._register()

    def _service_dep(self) -> HarnessService:
        return self._service

    def _register(self) -> None:
        @self.router.post("/run", response_model=RoundRunResponse)
        async def run(
            request: Request,
            config: RoundConfig,
            service: HarnessService = Depends(self._service_dep),
        ):
            accept = request.headers.get("accept", "")
            if "text/event-stream" in accept:
                async def _event_stream():
                    for step in service.iter_round_steps(config):
                        yield {
                            "event": step.step,
                            "data": json.dumps(step.model_dump()),
                        }
                return EventSourceResponse(_event_stream())

            # Standard JSON response path.
            result = service.run_rounds(config)
            return RoundRunResponse(
                config=config,
                rounds=[result],
                final_test_accuracy=result.test_accuracy,
            )

        @self.router.post("/convergence")
        async def convergence(
            config: RoundConfig,
            service: HarnessService = Depends(self._service_dep),
        ):
            """Per-round accuracy curve + worst-silo ε by T for the configured
            budget — so the UI can show how training budget changes utility and
            the DP cost (the T=20 → grounded-budget story)."""
            return service.convergence(config)

    def attach(self, app) -> None:
        app.include_router(self.router)
