"""Cross-silo federation topology.

A *silo* is a hospital or trust that holds many patients and participates in
cross-silo federated learning as a single Flower client (see
`docs/specifications/CROSS_SILO_TOPOLOGY.md`). This module turns the flat
Dirichlet partition (one slice per patient-with-data, recorded in
`data/_manifest.json`) into a small number of silos with:

  * unequal patient counts (a large teaching hospital alongside smaller
    district trusts), and
  * a per-silo device-class mix (`hospital-server` / `edge-gateway` /
    `wearable-simulator`) that determines the silo's local-compute profile.

The output is silo-pooled `pod_data` plus one `FLConfig` per silo, which feed
`flta_eval.fl.federated_train` directly (each `pod_data` entry is one silo).
Planning (`plan_silos`) is pure and cheap — the dashboard and the config-hash
use it; data assembly (`build_silo_pod_data`) does the NPZ IO.

Everything is a deterministic function of `(master_seed, namespace, n_silos,
size_distribution, device_mix)`; no hand-tuning. Open modelling questions
(DP-accounting unit, the pinned paper preset, per-round dropout) are tracked in
`docs/STATUS_OPEN_QUESTIONS.md`.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Sequence

import numpy as np

from flta_eval import datasets
from flta_eval.audit import derive_seed
from flta_eval.device_heterogeneity import (
    DEFAULT_PROFILES,
    DEVICE_CLASSES,
    DeviceProfile,
    assign_device_classes,
)
from flta_eval.fl import FLConfig

MAX_SILOS = 5

# Realistic descending trust-size weights, indexed by silo count. These are
# placeholders pending the pinned paper preset (open question Q2); they encode
# "one large teaching hospital, then smaller district trusts".
PRESET_SIZE_WEIGHTS: dict[int, list[float]] = {
    1: [1.0],
    2: [0.60, 0.40],
    3: [0.50, 0.30, 0.20],
    4: [0.40, 0.30, 0.20, 0.10],
    5: [0.35, 0.25, 0.20, 0.12, 0.08],
}

# Default device mix applied across patients unless overridden per silo. Also a
# placeholder pending Q2 (should larger silos be more hospital-server-heavy?).
DEFAULT_DEVICE_MIX: dict[str, float] = {
    "hospital-server": 0.5,
    "edge-gateway": 0.3,
    "wearable-simulator": 0.2,
}


def _largest_remainder(weights: Sequence[float], total: int) -> list[int]:
    """Apportion `total` integer units across `weights` (sum-preserving)."""
    raw = [w * total for w in weights]
    floors = [int(np.floor(r)) for r in raw]
    remainder = total - sum(floors)
    # Hand the leftover units to the largest fractional parts, deterministically.
    order = sorted(range(len(weights)), key=lambda i: (raw[i] - floors[i], i), reverse=True)
    for i in order[:remainder]:
        floors[i] += 1
    return floors


def _silo_sizes(n_partition_pods: int, n_silos: int, size_distribution: str) -> list[int]:
    if size_distribution == "equal":
        weights = [1.0 / n_silos] * n_silos
    elif size_distribution == "preset":
        weights = PRESET_SIZE_WEIGHTS[n_silos]
    else:
        raise ValueError(
            f"size_distribution must be 'equal' or 'preset' (or pass explicit "
            f"weights via plan_silos); got {size_distribution!r}"
        )
    sizes = _largest_remainder(weights, n_partition_pods)
    if any(s == 0 for s in sizes):
        raise ValueError(
            f"size_distribution {size_distribution!r} produced an empty silo "
            f"for n_partition_pods={n_partition_pods}, n_silos={n_silos}"
        )
    return sizes


def _blend_config(
    base: FLConfig,
    classes: Sequence[str],
    profiles: dict[str, DeviceProfile],
) -> FLConfig:
    """A silo's local-compute config = mix-weighted blend of its members'
    device-class multipliers applied to the base config."""
    if not classes:
        return base
    steps_m = float(np.mean([profiles[c].local_steps_multiplier for c in classes]))
    batch_m = float(np.mean([profiles[c].batch_size_multiplier for c in classes]))
    clip_m = float(np.mean([profiles[c].clip_norm_multiplier for c in classes]))
    return replace(
        base,
        client_steps=max(1, int(round(base.client_steps * steps_m))),
        client_batch_size=max(1, int(round(base.client_batch_size * batch_m))),
        clip_norm=base.clip_norm * clip_m,
    )


@dataclass(frozen=True)
class SiloPlan:
    """A deterministic assignment of partition pods (patients-with-data) to
    cross-silo FL clients, with per-silo device mix and local-compute config."""

    n_silos: int
    n_partition_pods: int
    size_distribution: str
    silo_sizes: list[int]
    silo_members: list[list[int]]          # partition-pod indices per silo
    device_class_per_pod: list[str]        # length n_partition_pods
    silo_device_counts: list[dict[str, int]]
    silo_configs: list[FLConfig]           # blended local-compute, one per silo
    base_config: FLConfig
    device_mix: dict[str, float]
    master_seed: int
    namespace: str

    def canonical_summary(self) -> dict:
        """JSON-able summary for config-hashing / result records. Excludes the
        bulky per-pod index lists; includes everything that changes outcomes."""
        return {
            "topology": "cross-silo",
            "n_silos": self.n_silos,
            "n_partition_pods": self.n_partition_pods,
            "size_distribution": self.size_distribution,
            "silo_sizes": list(self.silo_sizes),
            "device_mix": {k: self.device_mix[k] for k in sorted(self.device_mix)},
            "silo_device_counts": [
                {k: c.get(k, 0) for k in DEVICE_CLASSES} for c in self.silo_device_counts
            ],
            "silo_local_steps": [c.client_steps for c in self.silo_configs],
            "silo_batch_sizes": [c.client_batch_size for c in self.silo_configs],
            "silo_clip_norms": [round(c.clip_norm, 6) for c in self.silo_configs],
        }


def plan_silos(
    *,
    n_partition_pods: int,
    n_silos: int,
    base_config: FLConfig,
    size_distribution: str = "preset",
    size_weights: Sequence[float] | None = None,
    device_mix: dict[str, float] | None = None,
    profiles: dict[str, DeviceProfile] | None = None,
    master_seed: int = 20260603,
    namespace: str = "silos.plan.v1",
) -> SiloPlan:
    """Plan the silo topology (pure; no dataset IO).

    Patients (partition pods) are shuffled deterministically and chunked into
    `n_silos` silos of unequal size. Device classes are assigned across all
    patients per `device_mix`, then each silo's local-compute `FLConfig` is the
    mix-weighted blend of its members' device-class multipliers.
    """
    if not 1 <= n_silos <= MAX_SILOS:
        raise ValueError(f"n_silos must be in [1, {MAX_SILOS}]; got {n_silos}")
    if n_silos > n_partition_pods:
        raise ValueError(
            f"n_silos ({n_silos}) cannot exceed n_partition_pods ({n_partition_pods})"
        )
    profiles = profiles or DEFAULT_PROFILES
    device_mix = device_mix or DEFAULT_DEVICE_MIX

    if size_weights is not None:
        if len(size_weights) != n_silos:
            raise ValueError(f"size_weights has {len(size_weights)} entries for n_silos={n_silos}")
        sizes = _largest_remainder(size_weights, n_partition_pods)
        size_distribution = "custom"
    else:
        sizes = _silo_sizes(n_partition_pods, n_silos, size_distribution)

    # Deterministic patient → silo assignment: shuffle pod indices, then chunk.
    rng = np.random.default_rng(derive_seed(master_seed, namespace + ".assign"))
    pod_order = rng.permutation(n_partition_pods).tolist()
    members: list[list[int]] = []
    cursor = 0
    for s in sizes:
        members.append(sorted(pod_order[cursor:cursor + s]))
        cursor += s

    # Device classes across all patients, independent of silo assignment.
    device_class_per_pod = assign_device_classes(
        n_partition_pods, device_mix, master_seed=master_seed, namespace=namespace + ".devices"
    )

    silo_device_counts: list[dict[str, int]] = []
    silo_configs: list[FLConfig] = []
    for member_ids in members:
        classes = [device_class_per_pod[i] for i in member_ids]
        counts = {c: classes.count(c) for c in DEVICE_CLASSES}
        silo_device_counts.append(counts)
        silo_configs.append(_blend_config(base_config, classes, profiles))

    return SiloPlan(
        n_silos=n_silos,
        n_partition_pods=n_partition_pods,
        size_distribution=size_distribution,
        silo_sizes=list(sizes),
        silo_members=members,
        device_class_per_pod=list(device_class_per_pod),
        silo_device_counts=silo_device_counts,
        silo_configs=silo_configs,
        base_config=base_config,
        device_mix=dict(device_mix),
        master_seed=master_seed,
        namespace=namespace,
    )


@dataclass
class SiloData:
    """Silo-pooled training data plus a record locator for the attacks.

    `pod_data[s]` is silo s's pooled (X, y), ready for `federated_train`.
    `subject_locator[p] = (silo_id, start, end)` locates patient `p`'s records
    inside that silo's pooled arrays, so per-record / per-subject MIA can find a
    target without changing its statistics.
    `dropout_rate_per_record[s]` carries each pooled record's device-class
    per-round dropout probability, so the FL client can apply realistic
    per-round device availability (SQ-7 / O4). A record's rate is its patient's
    device class's `dropout_rate` (`device_heterogeneity.DEFAULT_PROFILES`).
    """

    pod_data: list[tuple[np.ndarray, np.ndarray]]
    configs_per_client: list[FLConfig]
    subject_locator: dict[int, tuple[int, int, int]]
    dropout_rate_per_record: list[np.ndarray] = field(default_factory=list)
    silo_sizes_records: list[int] = field(default_factory=list)


def build_silo_pod_data(plan: SiloPlan, data_dir: Path) -> SiloData:
    """Assemble silo-pooled `pod_data` from the central NPZ + partition manifest."""
    ds = datasets.load_bloodmnist(data_dir)
    manifest = datasets.load_partition(data_dir)
    pod_indices = manifest["pod_indices"]
    if plan.n_partition_pods > len(pod_indices):
        raise ValueError(
            f"plan expects {plan.n_partition_pods} partition pods but the manifest "
            f"has {len(pod_indices)}; re-run scripts/prepare.py with a matching "
            f"--n-partition-pods"
        )

    X_train, y_train = ds["X_train"], ds["y_train"]
    profiles = DEFAULT_PROFILES
    pod_data: list[tuple[np.ndarray, np.ndarray]] = []
    subject_locator: dict[int, tuple[int, int, int]] = {}
    dropout_rate_per_record: list[np.ndarray] = []
    record_sizes: list[int] = []

    for silo_id, member_ids in enumerate(plan.silo_members):
        Xs: list[np.ndarray] = []
        ys: list[np.ndarray] = []
        drops: list[np.ndarray] = []
        offset = 0
        for p in member_ids:
            idx = np.asarray(pod_indices[p], dtype=np.int64)
            Xp, yp = X_train[idx], y_train[idx]
            subject_locator[p] = (silo_id, offset, offset + len(idx))
            offset += len(idx)
            Xs.append(Xp)
            ys.append(yp)
            rate = profiles[plan.device_class_per_pod[p]].dropout_rate
            drops.append(np.full(len(idx), rate, dtype=np.float64))
        if Xs:
            Xcat = np.concatenate(Xs, axis=0)
            ycat = np.concatenate(ys, axis=0)
            dcat = np.concatenate(drops, axis=0)
        else:
            Xcat = np.empty((0, ds["input_dim"]), dtype=np.float32)
            ycat = np.empty((0,), dtype=np.int64)
            dcat = np.empty((0,), dtype=np.float64)
        pod_data.append((Xcat, ycat))
        dropout_rate_per_record.append(dcat)
        record_sizes.append(int(offset))

    return SiloData(
        pod_data=pod_data,
        configs_per_client=list(plan.silo_configs),
        subject_locator=subject_locator,
        dropout_rate_per_record=dropout_rate_per_record,
        silo_sizes_records=record_sizes,
    )
