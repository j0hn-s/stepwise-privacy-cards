"""Device-class heterogeneity simulation for SQ-7.

The CPSIoTSec paper claims that scalar (ε, δ) reporting is insufficient
because two FL deployments with the same (ε, δ) can offer materially
different privacy when their participating devices differ. SQ-7
tests this: we run the same FL configuration with three device classes
mixed in different proportions and measure how per-record MIA outcomes
shift.

Three device classes, calibrated against the CPS/IoT literature:

  hospital-server  — Full compute, low latency, large local batch.
                     Models a hospital's on-prem inference server
                     contributing to a multi-site FL consortium.
                     Anchored to Pati et al. (Nat. Commun. 2022, FeTS)
                     where institutional clients are essentially full
                     workstations.

  edge-gateway     — Moderate compute, moderate latency, smaller batch
                     and lower local-step budget. Models an in-clinic
                     edge box (e.g. a NUC-class machine on the hospital
                     LAN aggregating from a department's imaging
                     equipment). Anchored to Mo et al. (DarkneTZ,
                     MobiSys 2020, §5) — the ARM-TrustZone-equipped
                     edge box class.

  wearable-simulator — Low compute, high dropout, small batch,
                     aggressive clipping. Models a patient-worn device
                     contributing telemetry-class signals (heart-rate,
                     activity, glucose). Anchored to Rieke et al. (npj
                     Digital Medicine 2020, §2) which sketches FL
                     across wearable and edge devices in healthcare.

The literature note in `docs/specifications/SPEC_GAPS.md` §G-SCALE
captures the limit: device heterogeneity at this fidelity is a
simulation, not a hardware study. Future work would replace the
class-specific compute budgets with real device measurements.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Literal

import numpy as np

from flta_eval.audit import derive_seed
from flta_eval.fl import FLConfig


DEVICE_CLASSES = ("hospital-server", "edge-gateway", "wearable-simulator")
DeviceClass = Literal["hospital-server", "edge-gateway", "wearable-simulator"]


@dataclass(frozen=True)
class DeviceProfile:
    """Per-class FL training parameters.

    These differ from the deployment-level `FLConfig` in that they are
    *per-pod* overrides, applied at the client level. The values below
    are not pinned to any specific paper; they are calibrated such that
    they (a) preserve the hospital-server class as the FLConfig
    baseline, (b) introduce realistic differences for the other classes
    (smaller local-step budget, aggressive clipping, dropout), and
    (c) keep training tractable end-to-end on a CPU.
    """
    device_class: str
    local_steps_multiplier: float          # × FLConfig.client_steps
    batch_size_multiplier: float           # × FLConfig.client_batch_size
    clip_norm_multiplier: float            # × FLConfig.clip_norm
    dropout_rate: float                    # probability a sampled round drops this client


# Defaults — see module docstring for the rationale.
DEFAULT_PROFILES: dict[str, DeviceProfile] = {
    "hospital-server": DeviceProfile(
        device_class="hospital-server",
        local_steps_multiplier=1.0,
        batch_size_multiplier=1.0,
        clip_norm_multiplier=1.0,
        dropout_rate=0.0,
    ),
    "edge-gateway": DeviceProfile(
        device_class="edge-gateway",
        local_steps_multiplier=0.5,        # half the local steps
        batch_size_multiplier=0.5,         # half the local batch
        clip_norm_multiplier=1.0,
        dropout_rate=0.10,                 # 10% per-round dropout
    ),
    "wearable-simulator": DeviceProfile(
        device_class="wearable-simulator",
        local_steps_multiplier=0.25,
        batch_size_multiplier=0.25,
        clip_norm_multiplier=0.5,          # aggressive clipping
        dropout_rate=0.30,                 # 30% per-round dropout
    ),
}


def assign_device_classes(
    n_pods: int,
    mix: dict[str, float],
    *,
    master_seed: int = 20260603,
    namespace: str = "device_heterogeneity.assign.v1",
) -> list[str]:
    """Assign each pod a device class according to the supplied mix.

    `mix` is a dict mapping device-class name → proportion (must sum to 1).
    Returns a deterministic per-pod assignment driven by the master seed.

    Example:
        assign_device_classes(50, {"hospital-server": 0.4,
                                     "edge-gateway": 0.4,
                                     "wearable-simulator": 0.2})

    Mix proportions are honoured exactly up to integer rounding. The
    assignment is shuffled (deterministically, via the master seed) so
    that consecutive pods do not cluster in one class — this matters
    because the SQ-2 cross-IdP federation distributes pods round-robin
    across CSS instances, and clustered device classes would alias the
    instance comparison.
    """
    if not 0.99 <= sum(mix.values()) <= 1.01:
        raise ValueError(f"mix must sum to 1.0; got {sum(mix.values())}")
    for k in mix:
        if k not in DEFAULT_PROFILES:
            raise ValueError(f"unknown device class {k!r}; expected one of {DEVICE_CLASSES}")

    rng = np.random.default_rng(derive_seed(master_seed, namespace))
    assignment: list[str] = []
    remaining = n_pods
    sorted_mix = sorted(mix.items(), key=lambda kv: kv[0])
    for i, (cls, frac) in enumerate(sorted_mix):
        if i == len(sorted_mix) - 1:
            count = remaining
        else:
            count = int(round(frac * n_pods))
            count = min(count, remaining)
        assignment.extend([cls] * count)
        remaining -= count
    rng.shuffle(assignment)
    return assignment


def configs_per_pod(
    n_pods: int,
    base_config: FLConfig,
    device_classes_per_pod: list[str],
    profiles: dict[str, DeviceProfile] | None = None,
) -> list[FLConfig]:
    """Build per-pod FLConfig overrides given the assignment + profiles.

    Each pod's config is the base_config with the device-class
    multipliers applied. The result is a list of n_pods FLConfig
    instances, indexed in the same order as `pod_data`.
    """
    if len(device_classes_per_pod) != n_pods:
        raise ValueError(
            f"device_classes_per_pod has {len(device_classes_per_pod)} entries "
            f"for n_pods={n_pods}"
        )
    profiles = profiles or DEFAULT_PROFILES
    out: list[FLConfig] = []
    for cls in device_classes_per_pod:
        p = profiles[cls]
        out.append(replace(
            base_config,
            client_steps=max(1, int(round(base_config.client_steps * p.local_steps_multiplier))),
            client_batch_size=max(1, int(round(base_config.client_batch_size * p.batch_size_multiplier))),
            clip_norm=base_config.clip_norm * p.clip_norm_multiplier,
        ))
    return out


@dataclass
class HeterogeneityResult:
    """Outcome record for SQ-7."""
    mix: dict[str, float]                  # the requested mix
    n_pods_per_class: dict[str, int]       # the realised assignment counts
    rounds_completed: int                  # may be < n_rounds if dropout high
    test_accuracy_final: float
    test_accuracy_per_round: list[float]
    dropout_log: list[list[str]] = field(default_factory=list)


def simulate_dropout(
    device_classes_per_pod: list[str],
    *,
    profiles: dict[str, DeviceProfile] | None = None,
    rng: np.random.Generator,
) -> list[bool]:
    """For each pod, decide whether it participates in *this* round given
    its class's dropout rate. Returns a boolean mask in pod order."""
    profiles = profiles or DEFAULT_PROFILES
    return [
        bool(rng.random() >= profiles[cls].dropout_rate)
        for cls in device_classes_per_pod
    ]
