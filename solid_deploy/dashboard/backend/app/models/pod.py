"""Pod-related Pydantic shapes."""

from __future__ import annotations

from pydantic import BaseModel, Field


class PodSummary(BaseModel):
    """One row in the federation table."""
    subject_id: str
    webid: str
    pod_index: int
    instance_index: int
    expected_inclusion: bool
    expected_firings: list[str] = Field(default_factory=list)
    consent_jws_valid: bool


class PodDetail(PodSummary):
    """Pod summary + the resources held on disk (for the panel-detail view)."""
    consent: dict
    withdrawal: dict
    jurisdiction: dict
    participation: dict
    data: dict
    consent_signature_valid_at_load: bool
    # Populated only if solid_deploy/populate.py has provisioned this
    # subject on a live CSS instance; empty otherwise (not an error —
    # the on-disk pod data above is independent of whether it's ever
    # been pushed to a live server).
    pod_url: str | None = None
    resource_urls: dict[str, str] = Field(default_factory=dict)
