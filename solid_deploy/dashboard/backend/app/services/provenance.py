"""Provenance / reproducibility service.

Turns the dashboard from a results *viewer* into a reproducibility *surface*: it
indexes the committed, audit-trailed result records (each carrying the config hash
a re-run must reproduce) and serves the precomputed curves the dashboard cannot
re-derive live (gradient-inversion reconstruction distance vs σ). The point: a
reviewer sees exactly which artefacts are reproducible, by what config hash, and
can check their own re-run against them — the bit-for-bit guarantee made visible.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.config import Settings, get_settings

# SQ result directories we index (hash-chain + probes excluded — not SQ records).
_SQ_DIRS = ["sq1", "sq1_subject", "sq2", "sq3", "sq5", "sq6", "sq7", "sq8"]


class ProvenanceService:
    def __init__(self, settings: Settings | None = None) -> None:
        self._s = settings or get_settings()

    @property
    def _results(self) -> Path:
        return self._s.repo_root / "results"

    def list_records(self) -> dict:
        """Index the committed result records — the reproducible artefacts.

        One row per (attack, variant), latest timestamp wins, so the list shows the
        current reproducible set without historical clutter."""
        rows: dict[tuple, dict] = {}
        for sq in _SQ_DIRS:
            d = self._results / sq
            if not d.is_dir():
                continue
            for path in d.glob("*.json"):
                try:
                    rec = json.loads(path.read_text())
                except Exception:
                    continue
                variant = rec.get("variant") or ""
                # Only the current SQ-named records; skip superseded legacy ones
                # (e.g. B-LiRA / GI from the pre-runner naming).
                if not variant.startswith("SQ-"):
                    continue
                result = rec.get("result", {}) or {}
                metric = result.get("headline_metric")
                value = result.get(metric) if metric else None
                # keep JSON-able scalars only for the headline value
                if isinstance(value, (dict, list)):
                    value = None
                row = {
                    "sq": sq,
                    "attack": rec.get("attack"),
                    "variant": rec.get("variant"),
                    "threat_profile": rec.get("threat_profile"),
                    "config_hash": (rec.get("config", {}) or {}).get("config_hash_sha256"),
                    "headline_metric": metric,
                    "headline_value": value,
                    "timestamp_utc": rec.get("timestamp_utc"),
                    "harness_commit": rec.get("harness_commit"),
                    "path": str(path.relative_to(self._s.repo_root)),
                }
                key = (rec.get("attack"), rec.get("variant"))
                prev = rows.get(key)
                if prev is None or (row["timestamp_utc"] or "") > (prev["timestamp_utc"] or ""):
                    rows[key] = row
        records = sorted(rows.values(), key=lambda r: (r["sq"], r["variant"] or ""))
        return {
            "records": records,
            "note": (
                "Each record is audit-trailed (harness commit, config hash, seed "
                "namespace, timestamp). A re-run at the same config reproduces the "
                "same config hash and — because the harness is bit-for-bit "
                "deterministic — the same result, so you can verify a reproduction "
                "by comparing hashes, not eyeballing numbers."
            ),
        }

    def match_config(self, config) -> dict:
        """Given a dashboard RoundConfig, return its config hash and whether its
        *deployment knobs* match any committed record.

        The full config hash includes the `sq` field, so a dashboard run never
        hash-matches an SQ record exactly. What is meaningful — and what makes the
        reproducibility story tangible — is whether the deployment knobs (σ, clip,
        T, steps, batch, topology, threat) match: dial in the paper's operating
        point and you see "✓ matches SQ-1a's deployment". We compare a hash of the
        canonical `deployment` sub-block, which both sides build identically."""
        from flta_eval import audit
        from app.services.harness import HarnessService

        spec = HarnessService(self._s)._spec(config)
        canonical = spec.canonical_config()
        full_hash = spec.config_hash()
        dep_hash = audit.config_hash(canonical.get("deployment", {}))

        matches = []
        for row in self.list_records()["records"]:
            path = self._s.repo_root / row["path"]
            try:
                rec = json.loads(path.read_text())
            except Exception:
                continue
            dep = (rec.get("config", {}) or {}).get("deployment")
            if dep and audit.config_hash(dep) == dep_hash:
                matches.append({"variant": row["variant"], "sq": row["sq"],
                                "headline_metric": row["headline_metric"],
                                "headline_value": row["headline_value"]})
        return {
            "config_hash": full_hash,
            "deployment_hash": dep_hash,
            "matches": matches,
            "note": ("Full hash fingerprints this exact run; the deployment hash matches "
                     "any committed record sharing these knobs (σ, clip, T, topology, …). "
                     "Dial in the paper's operating point to see it line up."),
        }

    def gradient_inversion_curve(self) -> dict:
        """Latest SQ-1b reconstruction-distance-vs-σ curve.

        The 'distance between an attacker's reconstruction and the actual input':
        cosine distance (scale-invariant, the standard for gradient-inversion
        reconstruction) and PSNR recognisability, by DP noise σ. Distance → 1 as σ
        rises means reconstruction is defeated. Precomputed (SQ-1b) because it needs
        a full inversion optimisation per target — not a live dashboard operation."""
        cands = sorted((self._results / "sq1").glob("gradient_inversion__*.json"))
        if not cands:
            return {"available": False,
                    "note": "No SQ-1b record yet — run scripts/run_sq.py sq1b."}
        rec = json.loads(max(cands, key=lambda p: p.stat().st_mtime).read_text())
        r = rec.get("result", {})
        cos = r.get("cosine_distance_by_sigma") or {}
        psnr = r.get("psnr_by_sigma_db") or {}
        sigmas = sorted({float(s) for s in list(cos) + list(psnr)})
        points = [
            {"sigma": s,
             "cosine_distance": cos.get(str(s)) if str(s) in cos else cos.get(s),
             "psnr_db": psnr.get(str(s)) if str(s) in psnr else psnr.get(s)}
            for s in sigmas
        ]
        return {
            "available": True,
            "points": points,
            "cosine_success_threshold": r.get("cosine_success_threshold"),
            "recognisability_threshold_db": r.get("recognisability_threshold_db"),
            "max_sigma_reconstructs_cosine": r.get("max_sigma_reconstructs_cosine"),
            "config_hash": (rec.get("config", {}) or {}).get("config_hash_sha256"),
            "note": (
                "Cosine distance between reconstruction and the real input vs DP "
                "noise σ. Low distance = leakage; it jumps toward 1 (no recovery) "
                "once σ≥0.5 — gradient inversion is defeated by modest DP. This is "
                "the empirical anchor for the rule engine's COMP-GRADINV-001."
            ),
        }
