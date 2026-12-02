"""RunSpec — the single source of truth for an evaluation run.

Both the Jupyter notebooks and the dashboard backend construct a `RunSpec` and
call a `run_<sq>` runner. Because the config dict and the seed namespace are
*derived* from the spec in exactly one place here, identical sliders produce
identical `config_hash_sha256` and therefore byte-identical result records
(modulo `timestamp_utc`). A discrepancy between the dashboard and `make eval`
is then a bug, not a different computation (DASHBOARD_DESIGN §6).

The spec carries the cross-silo topology knobs (see
`docs/specifications/CROSS_SILO_TOPOLOGY.md`). DP is reported *both* ways
(resolved open question O1): a silo-level analytic ε alongside the empirical
per-record/subject metric, the latter being the headline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import json

from flta_eval import audit, silos
from flta_eval.fl import FLConfig

# Paper-scale statistical budget (per METHODOLOGY §1). Tutorial scale is the
# dataclass default; `paper_scale=True` swaps these in.
PAPER_SCALE = {"n_targets": 60, "n_shadow": 128, "n_bootstrap": 1000}
DELTA = 1e-5


def _prv_epsilon(sigma: float, sample_rate: float, steps: int, delta: float) -> float:
    """(ε at δ) for `steps` DP-SGD steps at noise multiplier `sigma` and lot
    sampling rate `sample_rate`, via the Opacus PRV accountant [Gopi et al.
    NeurIPS 2021] (RDP fallback). Matches the per-example mechanism in
    `flta_eval.fl` — see docs/specifications/DP_MECHANISM.md."""
    if sigma <= 0.0 or steps <= 0:
        return float("inf")
    try:
        from opacus.accountants import create_accountant
        acc = create_accountant(mechanism="prv")
    except Exception:
        from opacus.accountants import RDPAccountant
        acc = RDPAccountant()
    for _ in range(steps):
        acc.step(noise_multiplier=sigma, sample_rate=sample_rate)
    try:
        return float(acc.get_epsilon(delta=delta))
    except Exception:
        # PRV can overflow for very small sigma; fall back to RDP.
        from opacus.accountants import RDPAccountant
        rdp = RDPAccountant()
        for _ in range(steps):
            rdp.step(noise_multiplier=sigma, sample_rate=sample_rate)
        return float(rdp.get_epsilon(delta=delta))


@dataclass(frozen=True)
class RunSpec:
    """Everything that determines an evaluation run's outcome.

    The dashboard VariablePanel maps onto the deployment knobs directly; the
    statistical-scale fields are bumped by `paper_scale`.
    """

    sq: str
    repo_root: Path

    # ── deployment knobs (dashboard sliders) ────────────────────────────────
    n_patients: int = 500              # identity-federation size (recorded; not an FL input)
    n_partition_pods: int = 100        # patients carrying an FL data slice
    n_silos: int = 3                   # cross-silo client count (1–5)
    size_distribution: str = "preset"  # 'preset' (50/30/20 for 3) | 'equal' | 'custom'
    size_weights: tuple[float, ...] | None = None
    device_mix: dict[str, float] | None = None  # None ⇒ silos.DEFAULT_DEVICE_MIX
    noise_multiplier: float = 1.1      # σ
    clip_norm: float = 1.0
    # T and client_steps are grounded empirically (scripts/convergence_probe.py,
    # results/convergence_probe.json): accuracy plateaus ~0.62–0.65 by T≈150–200
    # at 8 local steps, with worst-silo ε≈2.4 — far past the inherited T=20
    # (≈0.28, badly under-trained). Adjustable in the dashboard to test rigour.
    n_rounds: int = 200                # T
    client_lr: float = 0.05
    client_steps: int = 8
    client_batch_size: int = 32
    secure_aggregation: bool = False
    threat_profile: str = "honest-but-curious-server"
    # Probability that an entire silo (trust/CSS instance) is offline for a
    # round — a network-availability effect distinct from per-record device
    # dropout. >0 produces partial rounds, which the hash chain marks
    # (EVIDENCE_SCAFFOLDING Q-EVID-5). Default 0 keeps full participation.
    silo_outage_rate: float = 0.0
    # Device heterogeneity is the SQ-7 *treatment*: when False (the default) all
    # silos train under the base config (controlled baseline for SQ-1/5, and the
    # shadow pool's single config keeps shadow-target parity); SQ-7 sets it True
    # to apply each silo's blended device profile.
    apply_device_profiles: bool = False

    # ── statistical scale ───────────────────────────────────────────────────
    n_targets: int = 8
    n_shadow: int = 16
    n_bootstrap: int = 500
    fpr_targets: tuple[float, ...] = (1e-3, 1e-2)
    meta_classifier: str = "lira"

    # ── reproducibility spine ───────────────────────────────────────────────
    master_seed: int = 20260603
    paper_scale: bool = False

    # ── SQ-6 TEE (used only by the TEE runner) ──────────────────────────────
    tee_enabled: bool = False
    tee_mode: str = "sim"              # 'sim' | 'mock' | 'nitro'

    # filled lazily; excluded from equality/hash
    _cache: dict = field(default_factory=dict, compare=False, repr=False)

    # ── derived configuration ───────────────────────────────────────────────

    def scaled(self) -> "RunSpec":
        """Return a copy with paper-scale statistical budgets applied."""
        if not self.paper_scale:
            return self
        from dataclasses import replace
        return replace(self, **PAPER_SCALE, paper_scale=False)

    def base_fl_config(self) -> FLConfig:
        """The deployment-level FLConfig (before per-silo device blending)."""
        return FLConfig(
            n_rounds=self.n_rounds,
            client_lr=self.client_lr,
            client_steps=self.client_steps,
            client_batch_size=self.client_batch_size,
            clip_norm=self.clip_norm,
            noise_multiplier=self.noise_multiplier,
            secure_aggregation=self.secure_aggregation,
        )

    def silo_plan(self) -> silos.SiloPlan:
        """Deterministic silo plan. Uses a *fixed* planning namespace (not the
        config-derived one) so `canonical_config` can include the plan summary
        without a circular dependency on the hash."""
        if "silo_plan" not in self._cache:
            self._cache["silo_plan"] = silos.plan_silos(
                n_partition_pods=self.n_partition_pods,
                n_silos=self.n_silos,
                base_config=self.base_fl_config(),
                size_distribution=self.size_distribution,
                size_weights=list(self.size_weights) if self.size_weights else None,
                device_mix=self.device_mix,
                master_seed=self.master_seed,
                namespace=f"{self.sq}.silos.plan.v1",
            )
        return self._cache["silo_plan"]

    def canonical_config(self) -> dict[str, Any]:
        """The one config dict fed to `audit.config_hash`. Deterministic and
        JSON-able; excludes timestamps and bulky index lists."""
        return {
            "sq": self.sq,
            "topology": self.silo_plan().canonical_summary(),
            "deployment": {
                "n_patients": self.n_patients,
                "n_partition_pods": self.n_partition_pods,
                "n_silos": self.n_silos,
                "noise_multiplier": self.noise_multiplier,
                "clip_norm": self.clip_norm,
                "n_rounds": self.n_rounds,
                "client_lr": self.client_lr,
                "client_steps": self.client_steps,
                "client_batch_size": self.client_batch_size,
                "secure_aggregation": self.secure_aggregation,
                "threat_profile": self.threat_profile,
                "apply_device_profiles": self.apply_device_profiles,
                "silo_outage_rate": self.silo_outage_rate,
            },
            "statistics": {
                "n_targets": self.n_targets,
                "n_shadow": self.n_shadow,
                "n_bootstrap": self.n_bootstrap,
                "fpr_targets": list(self.fpr_targets),
                "meta_classifier": self.meta_classifier,
            },
            "tee": {"enabled": self.tee_enabled, "mode": self.tee_mode},
            "master_seed": self.master_seed,
        }

    def config_hash(self) -> str:
        return audit.config_hash(self.canonical_config())

    def derived_namespace(self) -> str:
        """Seed namespace for FL training, shadows, and attacks — a pure
        function of the config, so notebooks and the dashboard cannot drift."""
        return f"{self.sq}.{self.config_hash()[:16]}"

    def analytic_epsilon(self) -> dict[str, Any]:
        """Sound per-example (ε, δ) from the Opacus PRV accountant, matched to
        the per-example DP-SGD mechanism in `flta_eval.fl`.

        Each record lives in exactly one silo, and cross-silo FedAvg averaging is
        post-processing, so a record's guarantee is its silo's local DP-SGD ε:
        `steps = client_steps × n_rounds` DP-SGD steps at noise multiplier σ and
        lot sampling rate `batch / silo_records`. We report the worst (largest ε)
        silo as the headline analytic number plus the per-silo breakdown. Device
        dropout / silo outage only reduce participation, so this is a
        conservative upper bound. See docs/specifications/DP_MECHANISM.md (and O1:
        this is reported *alongside* the empirical worst-record TPR headline)."""
        plan = self.silo_plan()
        manifest = json.loads((self.repo_root / "data" / "_manifest.json").read_text())
        pod_sizes = manifest["pod_sizes"]

        # Under SQ-7 device heterogeneity each silo trains under its blended
        # device-profile config (`plan.silo_configs`), so its DP-SGD step count
        # (client_steps × T) and lot sampling rate (batch / records) — and hence
        # its ε — differ per silo. Off the SQ-7 treatment every silo uses the base
        # config, so this collapses to the single deployment-level ε (RIGOUR_AUDIT
        # B3: the ε column is now arm-specific, not a constant across device mixes).
        per_silo: list[dict[str, Any]] = []
        for sid, members in enumerate(plan.silo_members):
            records = int(sum(pod_sizes[p] for p in members))
            cfg = plan.silo_configs[sid] if self.apply_device_profiles else None
            sigma = cfg.noise_multiplier if cfg else self.noise_multiplier
            batch = cfg.client_batch_size if cfg else self.client_batch_size
            csteps = cfg.client_steps if cfg else self.client_steps
            clip = cfg.clip_norm if cfg else self.clip_norm
            steps_sid = csteps * self.n_rounds
            q = min(batch, records) / max(records, 1)
            per_silo.append({
                "silo": sid,
                "records": records,
                "sample_rate": q,
                "client_steps": csteps,
                "steps": steps_sid,
                "noise_multiplier": sigma,
                "clip_norm": clip,
                "epsilon": _prv_epsilon(sigma, q, steps_sid, DELTA),
            })
        worst = max((s["epsilon"] for s in per_silo), default=float("inf"))
        return {
            "unit": "per-example (silo-local DP-SGD)",
            "accountant": "opacus-prv",
            "epsilon": worst,                 # worst-silo ε; the scalar SQ-5 ranks by
            "epsilon_worst_silo": worst,
            "arm_specific": self.apply_device_profiles,
            "per_silo": per_silo,
            "delta": DELTA,
            # Deployment-level reference values; the realised per-silo numbers
            # (which can differ under device profiles) are in `per_silo`.
            "steps": self.client_steps * self.n_rounds,
            "noise_multiplier": self.noise_multiplier,
            "clip_norm": self.clip_norm,
            "note": (
                "Per-example (ε, δ) via Opacus PRV over each silo's local DP-SGD; a record "
                "is in one silo and FedAvg averaging is post-processing, so this is the "
                "record's guarantee. Under SQ-7 device heterogeneity ε is computed per silo "
                "from its blended config (steps, lot rate), so the worst-silo ε is "
                "arm-specific. Reported alongside the empirical worst-record TPR (the "
                "headline). Dropout/outage only weaken participation ⇒ upper bound."
            ),
        }
