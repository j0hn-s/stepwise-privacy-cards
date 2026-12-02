"""Pod-federation queries.

Reads from `pods/_manifest.json` and per-pod resource files. The
service is stateless; each request reads the manifest fresh so that
edits via `make prepare` are picked up without restarting the dashboard.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.config import Settings, get_settings
from app.models.pod import PodDetail, PodSummary


class PodsService:
    def __init__(self, settings: Settings | None = None) -> None:
        self._s = settings or get_settings()

    # ── Internals ────────────────────────────────────────────────────────

    def _manifest(self) -> dict:
        manifest_path = self._s.pods_dir / "_manifest.json"
        if not manifest_path.exists():
            raise FileNotFoundError(
                f"Pod federation manifest not found at {manifest_path}. "
                f"Run `make prepare` first."
            )
        return json.loads(manifest_path.read_text())

    def _live_pod_entry(self, subject_id: str) -> dict | None:
        """The matching entry in populate.py's output manifest, if that
        script has been run against a live CSS federation. None (not an
        error) if populate.py hasn't been run, or this subject wasn't
        among the pods it provisioned."""
        path = self._s.populated_manifest_path
        if not path.exists():
            return None
        try:
            entries = json.loads(path.read_text()).get("entries", [])
        except Exception:
            return None
        return next(
            (e for e in entries if e.get("subject_id") == subject_id and "error" not in e),
            None,
        )

    # ── Public API ───────────────────────────────────────────────────────

    def list_summaries(
        self,
        *,
        instance_index: int | None = None,
        expected_inclusion: bool | None = None,
        limit: int | None = None,
    ) -> list[PodSummary]:
        """List pods with optional instance / inclusion filters."""
        entries = self._manifest()["entries"]
        out: list[PodSummary] = []
        for e in entries:
            if instance_index is not None and e["instance_index"] != instance_index:
                continue
            if expected_inclusion is not None and e["expected_inclusion"] != expected_inclusion:
                continue
            out.append(PodSummary(
                subject_id=e["subject_id"],
                webid=e["webid"],
                pod_index=e["pod_index"],
                instance_index=e["instance_index"],
                expected_inclusion=e["expected_inclusion"],
                expected_firings=e["expected_firings"],
                consent_jws_valid=e.get("consent_jws_valid", True),
            ))
            if limit is not None and len(out) >= limit:
                break
        return out

    def detail(self, subject_id: str) -> PodDetail:
        """Detail view for one pod. Loads the JSON-LD resources from disk
        and the live cryptographic verification of consent.jws against
        the WebID document."""
        from flta_eval import pods as pods_module     # local import — heavy

        pod_dir = self._s.pods_dir / subject_id
        if not pod_dir.exists():
            raise KeyError(f"No pod {subject_id!r}")
        loaded = pods_module.load_pod(pod_dir)
        manifest_entry = next(
            (e for e in self._manifest()["entries"] if e["subject_id"] == subject_id),
            None,
        )
        if manifest_entry is None:
            raise KeyError(f"Pod {subject_id!r} not in federation manifest")
        live = self._live_pod_entry(subject_id)
        return PodDetail(
            subject_id=manifest_entry["subject_id"],
            webid=manifest_entry["webid"],
            pod_index=manifest_entry["pod_index"],
            instance_index=manifest_entry["instance_index"],
            expected_inclusion=manifest_entry["expected_inclusion"],
            expected_firings=manifest_entry["expected_firings"],
            consent_jws_valid=manifest_entry.get("consent_jws_valid", True),
            consent=loaded["consent"],
            withdrawal=loaded["withdrawal"],
            jurisdiction=loaded["jurisdiction"],
            participation=loaded["participation"],
            data=loaded["data"],
            consent_signature_valid_at_load=loaded["consent_signature_valid"],
            pod_url=live.get("pod_url") if live else None,
            resource_urls=live.get("resources", {}) if live else {},
        )

    def federation_size(self) -> int:
        return self._manifest()["size"]
