"""The single cross-silo FL release-training entry point.

Every runner that needs a trained "released" model (per-record MIA, subject-MIA,
SQ-5, SQ-6, SQ-7, gradient inversion) goes through `train_release` so the model,
the per-round records (which the hash-chain commits), and the silo topology are
produced identically regardless of caller.
"""

from __future__ import annotations

from dataclasses import dataclass

from flta_eval import fl, silos
from flta_eval.runners.data import build_silos
from flta_eval.runners.spec import RunSpec


@dataclass
class ReleaseRun:
    model: fl.TinyCNN
    round_records: list[fl.RoundRecord]
    plan: silos.SiloPlan
    silo_data: silos.SiloData
    ds: dict


def train_release(spec: RunSpec) -> ReleaseRun:
    """Train the released global model under the cross-silo topology.

    Each silo is one Flower client trained under its blended device-profile
    config (`configs_per_client`); the coordinator does cross-silo FedAvg.
    """
    plan, data, ds = build_silos(spec)
    ns = spec.derived_namespace()

    model = fl.TinyCNN(n_classes=ds["n_classes"], input_dim=ds["input_dim"])
    model.init_from_seed(spec.master_seed, ns + ".init")

    # Device profiles + per-round device dropout (O4) are the SQ-7 treatment;
    # off by default so SQ-1/5 use a single config with full participation (and
    # the shadow pool keeps shadow-target parity).
    configs_per_client = data.configs_per_client if spec.apply_device_profiles else None
    dropout_rates = data.dropout_rate_per_record if spec.apply_device_profiles else None

    trained, records = fl.federated_train(
        model=model,
        pod_data=data.pod_data,
        configs_per_client=configs_per_client,
        dropout_rates_per_client=dropout_rates,
        silo_outage_rate=spec.silo_outage_rate,
        X_test=ds["X_test"],
        y_test=ds["y_test"],
        config=spec.base_fl_config(),
        master_seed=spec.master_seed,
        namespace=ns + ".train",
    )
    return ReleaseRun(model=trained, round_records=records, plan=plan, silo_data=data, ds=ds)
