"""Federated-learning training loop — Flower + Opacus + PyTorch CNN.

The single FL substrate the harness uses end-to-end. There is no
secondary "tutorial" path; everything runs on the same code so the
results in the paper, the dashboard, and any reproduction by an
independent reviewer come from the same software.

Two deployment modes are supported (see
docs/specifications/FLOWER_DEPLOYMENT.md):

  * `federated_train(...)` — in-process simulation via
    `flwr.simulation.start_simulation`. Used by `make eval`, multi-seed
    campaigns, and any deterministic re-run. All clients live in one
    process; client identity is a logical label. Bit-for-bit reproducible
    on the same hardware.

  * `start_client_process(...)` / `start_server_process(...)` — multi-
    process deployment for the cross-IdP Solid federation experiment.
    Each client is a separate process talking gRPC to a server, exercising
    the network path and the per-CSS-instance auth chain.

Methodological discipline (see FLOWER_DEPLOYMENT.md):
  - Strategy-level client selection is seeded via `derive_seed`.
  - Client updates are sorted by `cid` before aggregation; FedAvg's
    commutativity is enforced as a sorted reduce rather than relied on.
  - Per-client gradient clipping + Gaussian noise [Abadi CCS 2016] is
    applied at the client; the strategy never sees pre-clip gradients.
  - Per-round records capture exactly what an honest-but-curious
    coordinator observes (full per-client gradient unless
    `secure_aggregation=True`, in which case only the aggregate).
  - The Opacus PRV accountant ([Gopi NeurIPS 2021]) is used for
    composition tracking; the RDP envelope ([Mironov CSF 2017]) is
    reported alongside via `rdp_epsilon` for backward-compatibility.
"""

from __future__ import annotations

import os
import random
from dataclasses import dataclass
from typing import Callable, Iterable

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from flwr.client import NumPyClient
from flwr.common import Context, FitRes, NDArrays, Parameters, ndarrays_to_parameters, parameters_to_ndarrays
from flwr.server import ServerConfig
from flwr.server.client_proxy import ClientProxy
from flwr.server.strategy import FedAvg
from flwr.simulation import start_simulation

from flta_eval.audit import derive_seed


def _select_device() -> torch.device:
    """Pick the torch device for the in-process simulation.

    Defaults to CPU. The Flower simulation runs clients inside Ray worker
    actors, and PyTorch-on-MPS deadlocks inside those forked workers on Apple
    Silicon (the simulation hangs at the first round). For the ~25k-param
    TinyCNN, MPS gives no speed-up over CPU anyway, so CPU is both faster to
    start and far more robust. Set `FLTA_DEVICE=mps` (or `cuda`) to override
    for single-process code paths that do not go through Ray.
    """
    pref = os.environ.get("FLTA_DEVICE", "cpu").lower()
    if pref == "mps" and torch.backends.mps.is_available():
        return torch.device("mps")
    if pref == "cuda" and torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


DEVICE = _select_device()


def _ray_init_args() -> dict:
    """Ray init args for the in-process Flower simulation — hardened for the
    minimal `ray` install (not `ray[default]`).

    Without `ray[default]` (aiohttp/opencensus) the per-node dashboard agent
    loads zero modules and never signals "ready", so the GCS server blocks ~30s
    in `MetricsAgentClient.WaitForServerReadyWithRetry` and then wedges actor
    scheduling — the simulation hangs at the first round with every actor idle
    (observed: SQ-1a/SQ-1d "0.1 %% CPU" deadlocks). Disabling the dashboard
    removes that dependency entirely; we don't need the web UI for headless FL.

    `num_cpus` is pinned so repeated `start_simulation` calls (the shadow-pool
    loop trains `n_shadows` models, each a fresh `ray.init`) get a deterministic,
    bounded cluster rather than autodetecting and oversubscribing. Override the
    count with `FLTA_RAY_NUM_CPUS`; override the whole dict is not exposed on
    purpose so every SQ shares one Ray configuration (replicability spine).
    """
    # A cross-silo sim runs at most `n_silos` (≤5) clients, each at num_cpus=1,
    # and shadows train one at a time — so a big autodetected cluster (e.g. 12
    # CPUs) is pure waste, and rebuilding it per sim thrashes the machine
    # (observed load avg ~17 from spawning/killing 12 workers ~1000×). Cap it
    # small by default; override with FLTA_RAY_NUM_CPUS.
    n_cpus = int(os.environ.get("FLTA_RAY_NUM_CPUS", "4"))
    return {
        "include_dashboard": False,   # ← removes the dashboard/metrics agent hang
        "log_to_driver": False,       # keep the per-shadow loop quiet
        "configure_logging": False,
        "ignore_reinit_error": True,
        "num_cpus": n_cpus,
    }


def _run_simulation_resilient(records: list, sim_kwargs: dict) -> None:
    """Run `start_simulation` with a watchdog timeout + retry.

    `include_dashboard=False` (see `_ray_init_args`) removes the *known* Ray
    startup hang (the metrics agent), but an intermittent startup stall can still
    occur over the thousands of sequential simulations a paper-scale shadow-pool
    campaign runs. Unattended, that silently wedges the whole run (observed: a
    seed stuck at 0 %% CPU for over an hour on one sim). This watchdog bounds each
    simulation: on a timeout it forces `ray.shutdown()` and retries from a clean
    slate (`records` is cleared, and the run is deterministic, so a retry
    reproduces the same result). The SIGALRM watchdog only works on the main
    thread; off it (e.g. the dashboard's worker threads) we fall back to a plain
    call. Tunables: FLTA_SIM_TIMEOUT (s, default 360; 0 disables), FLTA_SIM_RETRIES."""
    import threading

    timeout_s = int(os.environ.get("FLTA_SIM_TIMEOUT", "360"))
    max_retries = int(os.environ.get("FLTA_SIM_RETRIES", "2"))
    if timeout_s <= 0 or threading.current_thread() is not threading.main_thread():
        start_simulation(**sim_kwargs)
        return

    import signal
    import time as _time

    class _SimTimeout(Exception):
        pass

    def _handler(signum, frame):
        raise _SimTimeout()

    for attempt in range(max_retries + 1):
        records.clear()                       # deterministic clean slate each attempt
        prev = signal.signal(signal.SIGALRM, _handler)
        signal.alarm(timeout_s)
        try:
            start_simulation(**sim_kwargs)
            return
        except _SimTimeout:
            try:
                import ray
                if ray.is_initialized():
                    ray.shutdown()
            except Exception:
                pass
            if attempt == max_retries:
                raise RuntimeError(
                    f"start_simulation hung >{timeout_s}s on {max_retries + 1} attempts "
                    f"(intermittent Ray startup stall)")
            _time.sleep(3)                     # let Ray fully tear down before re-init
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, prev)


# ─── Model ───────────────────────────────────────────────────────────────────

class TinyCNN(nn.Module):
    """Small CNN: two 3×3 conv blocks + global FC head.

    ~25k params for 28×28×3 BloodMNIST. The same architecture class the
    FL-MIA literature targets [Hatamizadeh CVPR 2023; Boenisch USENIX 2023].
    """

    def __init__(self, n_classes: int = 8, input_dim: int = 2352):
        super().__init__()
        self.input_dim = input_dim
        self.n_classes = n_classes
        self.conv1 = nn.Conv2d(3, 16, kernel_size=3, padding=1)
        self.conv2 = nn.Conv2d(16, 32, kernel_size=3, padding=1)
        self.fc1 = nn.Linear(32 * 7 * 7, 64)
        self.fc2 = nn.Linear(64, n_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        if x.dim() == 2:
            x = x.reshape(-1, 28, 28, 3).permute(0, 3, 1, 2)
        x = F.relu(F.max_pool2d(self.conv1(x), 2))
        x = F.relu(F.max_pool2d(self.conv2(x), 2))
        x = x.flatten(1)
        x = F.relu(self.fc1(x))
        return self.fc2(x)

    @torch.no_grad()
    def predict_proba(self, X_np: np.ndarray) -> np.ndarray:
        self.eval()
        device = next(self.parameters()).device
        X = torch.from_numpy(np.asarray(X_np, dtype=np.float32)).to(device)
        return F.softmax(self.forward(X), dim=1).cpu().numpy()

    def accuracy(self, X_np: np.ndarray, y_np: np.ndarray) -> float:
        return float((self.predict_proba(X_np).argmax(axis=1) == y_np).mean())

    def init_from_seed(self, master_seed: int, namespace: str) -> None:
        seed = derive_seed(master_seed, namespace) % (2 ** 31 - 1)
        gen = torch.Generator()
        gen.manual_seed(seed)
        with torch.no_grad():
            for p in self.parameters():
                if p.dim() >= 2:
                    fan_in = p.shape[1] * (p.shape[2] * p.shape[3] if p.dim() == 4 else 1)
                    std = (2.0 / fan_in) ** 0.5
                    p.normal_(mean=0.0, std=std, generator=gen)
                else:
                    p.zero_()

    # ── numpy-friendly accessors (consumed by attacks.py) ────────────────────

    @property
    def params(self) -> dict[str, np.ndarray]:
        """Parameter dict by name, as numpy arrays. Mirrors the old MLP API
        the attack harness was written against."""
        return {n: p.detach().cpu().numpy() for n, p in self.named_parameters()}

    def set_params(self, p: dict[str, np.ndarray]) -> None:
        """Overwrite parameters from a name-indexed dict of numpy arrays."""
        with torch.no_grad():
            for n, param in self.named_parameters():
                if n not in p:
                    raise KeyError(f"Missing parameter {n!r} in set_params input")
                param.data.copy_(
                    torch.from_numpy(np.asarray(p[n], dtype=np.float32)).to(DEVICE)
                )

    def loss_and_grad(
        self, X: np.ndarray, y: np.ndarray
    ) -> tuple[float, dict[str, np.ndarray]]:
        """Cross-entropy loss and parameter gradients on (X, y).

        Returns (loss, grads) where grads is a name-indexed dict of numpy
        arrays. Consumed by the gradient-inversion routine in attacks.py.
        """
        self.eval()
        # Use the device the model parameters live on so callers don't have
        # to remember to `.to(DEVICE)` before invoking this method.
        device = next(self.parameters()).device
        Xb = torch.from_numpy(np.asarray(X, dtype=np.float32)).to(device)
        yb = torch.from_numpy(np.asarray(y, dtype=np.int64)).to(device)

        self.zero_grad(set_to_none=False)
        logits = self.forward(Xb)
        loss = F.cross_entropy(logits, yb)
        loss.backward()

        grads = {
            n: p.grad.detach().cpu().numpy().copy()
            for n, p in self.named_parameters()
        }
        return float(loss.item()), grads


# ─── Config and records ──────────────────────────────────────────────────────

@dataclass
class FLConfig:
    """Configuration for one federated training run.

    All fields are keyword-only at construction sites; `derive_seed` reads
    a canonical-JSON serialisation of this dataclass for reproducibility.
    """
    n_rounds: int = 5
    client_lr: float = 0.05
    client_steps: int = 1
    client_batch_size: int = 32
    clip_norm: float = 1.0
    noise_multiplier: float = 0.0          # 0 = no DP; > 0 = DP-SGD-style noise
    secure_aggregation: bool = False
    sample_clients_per_round: int | None = None   # None = all clients

    @property
    def has_dp(self) -> bool:
        return self.noise_multiplier > 0.0


@dataclass
class RoundRecord:
    """Per-round artefact: what an honest-but-curious coordinator observes.

    Under `secure_aggregation=True` the `per_client_grads` field is None
    and only the aggregate is recorded. Otherwise per-client (clipped,
    DP-noised) deltas are stored for downstream gradient-inversion and
    MIA analysis.
    """
    round_index: int
    sampled_clients: list[int]
    per_client_grads: list[dict[str, np.ndarray]] | None
    aggregate_grad: dict[str, np.ndarray]
    test_accuracy: float


# ─── Client ──────────────────────────────────────────────────────────────────

class _FltaClient(NumPyClient):
    """Flower client: one local SGD step, clip, add Gaussian noise, return delta.

    The client is constructed per FL round by the simulation runtime; it
    is stateless across rounds (the model weights are passed in by the
    server via `fit`).
    """

    def __init__(
        self,
        cid: str,
        X: np.ndarray,
        y: np.ndarray,
        config: FLConfig,
        master_seed: int,
        namespace: str,
        n_classes: int,
        input_dim: int,
        dropout_rates: np.ndarray | None = None,
        silo_outage_rate: float = 0.0,
    ):
        self.cid = cid
        self.X = X
        self.y = y
        self.config = config
        self.master_seed = master_seed
        self.namespace = namespace
        self.n_classes = n_classes
        self.input_dim = input_dim
        # Per-record per-round device-availability probabilities (SQ-7 / O4).
        # None ⇒ full participation every round.
        self.dropout_rates = dropout_rates
        # Probability this whole silo is offline for a round (O4). Decided here,
        # keyed on the stable partition-id, so it is reproducible regardless of
        # the runtime's client ordering.
        self.silo_outage_rate = silo_outage_rate

    def fit(self, parameters: NDArrays, config: dict) -> tuple[NDArrays, int, dict]:
        if len(self.X) == 0:
            return parameters, 0, {"cid": self.cid, "skipped": True}

        round_idx = int(config.get("round_idx", 0))

        # Silo-level availability: an entire trust/CSS instance offline for a
        # round (site connectivity), distinct from per-record device dropout.
        if self.silo_outage_rate > 0.0:
            s = derive_seed(
                self.master_seed,
                f"{self.namespace}.silo_availability.{self.cid}.round.{round_idx}",
            )
            if (s % 1_000_000) / 1_000_000.0 < self.silo_outage_rate:
                return parameters, 0, {"cid": self.cid, "skipped": True}

        # Per-round device dropout: each record's device class drops with its
        # class-specific probability (wearables most often). A silo whose
        # records all drop this round contributes nothing — the strategy then
        # records it as unavailable, which the hash chain marks as a partial
        # round (EVIDENCE_SCAFFOLDING §Q-EVID-5). Drawn from a dedicated seeded
        # RNG so the mask is reproducible.
        X, y = self.X, self.y
        if self.dropout_rates is not None:
            drop_rng = np.random.default_rng(derive_seed(
                self.master_seed,
                f"{self.namespace}.client.{self.cid}.round.{round_idx}.dropout",
            ))
            keep = drop_rng.random(len(self.X)) >= self.dropout_rates
            if not keep.any():
                return parameters, 0, {"cid": self.cid, "skipped": True}
            X, y = self.X[keep], self.y[keep]

        # Reconstruct the model from the server-broadcast parameters.
        model = TinyCNN(n_classes=self.n_classes, input_dim=self.input_dim).to(DEVICE)
        _set_torch_params(model, parameters)

        # Seed both numpy and torch RNGs deterministically from the round +
        # cid. This is the methodological discipline FLOWER_DEPLOYMENT.md
        # §3.1 calls out — without this, client_arrival_order non-
        # determinism produces non-reproducible runs.
        rng = np.random.default_rng(
            derive_seed(self.master_seed, f"{self.namespace}.client.{self.cid}.round.{round_idx}")
        )
        torch_seed = derive_seed(
            self.master_seed, f"{self.namespace}.client.{self.cid}.round.{round_idx}.torch"
        ) % (2 ** 31 - 1)
        torch_gen = torch.Generator()
        torch_gen.manual_seed(torch_seed)

        # Local SGD: client_steps gradient steps on a fresh lot each.
        local_lr = self.config.client_lr
        C = self.config.clip_norm
        model.train()

        if self.config.has_dp:
            # Genuine per-example DP-SGD [Abadi et al. CCS 2016]: clip *each
            # example's* gradient to L2 norm C, sum the clipped per-example
            # gradients, add Gaussian noise (std = σ·C), and divide by the lot
            # size. Per-example gradients come from Opacus's GradSampleModule.
            #
            # Clipping the batch-mean gradient (the previous implementation) does
            # NOT bound any single example's contribution, so the Abadi
            # per-example sensitivity bound — and therefore the RDP/PRV ε — does
            # not hold for it. Per-example clipping is what makes the ε a sound
            # (ε, δ) guarantee. See docs/specifications/DP_MECHANISM.md.
            from opacus import GradSampleModule

            sigma = self.config.noise_multiplier
            gsm = GradSampleModule(model)
            params = list(model.parameters())
            for _ in range(self.config.client_steps):
                bs = min(self.config.client_batch_size, len(X))
                idx = rng.choice(len(X), size=bs, replace=False)
                Xb = torch.from_numpy(np.asarray(X[idx], dtype=np.float32)).to(DEVICE)
                yb = torch.from_numpy(np.asarray(y[idx], dtype=np.int64)).to(DEVICE)

                gsm.zero_grad(set_to_none=True)
                F.cross_entropy(gsm(Xb), yb).backward()

                # Per-example global L2 norm across all parameters.
                sq = torch.zeros(bs, device=DEVICE)
                for p in params:
                    sq = sq + p.grad_sample.reshape(bs, -1).pow(2).sum(dim=1)
                clip_factor = (C / (sq.sqrt() + 1e-6)).clamp(max=1.0)  # [bs]

                with torch.no_grad():
                    for p in params:
                        gs = p.grad_sample                       # [bs, *shape]
                        cf = clip_factor.view(bs, *([1] * (gs.dim() - 1)))
                        clipped_sum = (gs * cf).sum(dim=0)        # sensitivity ≤ C
                        noise = torch.randn(
                            clipped_sum.shape, generator=torch_gen
                        ).to(DEVICE) * (sigma * C)
                        p.data -= local_lr * (clipped_sum + noise) / bs
            gsm.remove_hooks()
        else:
            # No DP: plain mini-batch SGD with gradient clipping for stability
            # (no privacy claim attaches to this path).
            for _ in range(self.config.client_steps):
                bs = min(self.config.client_batch_size, len(X))
                idx = rng.choice(len(X), size=bs, replace=False)
                Xb = torch.from_numpy(np.asarray(X[idx], dtype=np.float32)).to(DEVICE)
                yb = torch.from_numpy(np.asarray(y[idx], dtype=np.int64)).to(DEVICE)

                model.zero_grad(set_to_none=False)
                F.cross_entropy(model(Xb), yb).backward()
                grads = {n: p.grad.detach().clone() for n, p in model.named_parameters()}
                total_norm = sum((g ** 2).sum() for g in grads.values()).sqrt()
                scale = torch.clamp(C / (total_norm + 1e-12), max=1.0)
                with torch.no_grad():
                    for n_, p in model.named_parameters():
                        p.data -= local_lr * (grads[n_] * scale)

        # Return *delta* (new - initial) so the strategy's mean-of-deltas
        # is equivalent to FedAvg.
        new_params = _get_torch_params(model)
        delta = [new - old for new, old in zip(new_params, parameters)]
        return delta, len(X), {"cid": self.cid}

    def evaluate(self, parameters: NDArrays, config: dict) -> tuple[float, int, dict]:
        # Evaluation is centralised; this is required by the NumPyClient
        # interface but unused.
        return 0.0, 0, {}


def _get_torch_params(model: nn.Module) -> NDArrays:
    return [p.detach().cpu().numpy() for p in model.parameters()]


def _set_torch_params(model: nn.Module, parameters: NDArrays) -> None:
    with torch.no_grad():
        for p, new in zip(model.parameters(), parameters):
            p.data.copy_(torch.from_numpy(np.asarray(new, dtype=np.float32)).to(DEVICE))


# ─── Strategy ────────────────────────────────────────────────────────────────

class _RecordingFedAvg(FedAvg):
    """FedAvg with:
      - Deterministic client sampling (seeded `random.Random`)
      - Sorted aggregation by cid
      - Per-round record capture (for downstream MIA / gradient inversion)
    """

    def __init__(
        self,
        *,
        round_records: list[RoundRecord],
        secure_aggregation: bool,
        eval_fn: Callable[[NDArrays], float] | None,
        client_selection_rng: random.Random,
        sample_clients_per_round: int | None,
        n_clients: int,
        initial_parameters: Parameters,
        param_names: list[str],
    ):
        # We do client-side selection ourselves (see configure_fit) — set
        # fraction_fit to 1.0 so FedAvg's default sampling is a no-op
        # filter over the list we already chose.
        super().__init__(
            fraction_fit=1.0,
            fraction_evaluate=0.0,
            min_fit_clients=1,
            min_available_clients=1,
            initial_parameters=initial_parameters,
        )
        self._records = round_records
        self._secure_aggregation = secure_aggregation
        self._eval_fn = eval_fn
        self._rng = client_selection_rng
        self._sample_n = sample_clients_per_round
        self._n_clients = n_clients
        self._param_names = param_names
        # Save the parameters that were broadcast at round start so we can
        # recompute per-client deltas after aggregation.
        self._last_broadcast: NDArrays | None = None

    def configure_fit(self, server_round: int, parameters: Parameters, client_manager):
        # Wait for all clients to register before sampling.
        client_manager.wait_for(self._n_clients)
        all_clients = client_manager.all()
        # Deterministic sampling: sort cids, then seeded random.sample.
        cids = sorted(all_clients.keys())
        if self._sample_n is None or self._sample_n >= len(cids):
            sampled_cids = cids
        else:
            sampled_cids = sorted(self._rng.sample(cids, self._sample_n))

        # Silo-level availability (O4) is decided inside the client, keyed on
        # the stable partition-id, so it is reproducible regardless of the
        # runtime's client ordering. Unavailable silos return `skipped` and are
        # filtered in aggregate_fit.

        # Stash for record capture
        self._sampled_cids = sampled_cids
        self._last_broadcast = parameters_to_ndarrays(parameters)

        # Build per-client fit instructions. `round_idx` is broadcast in
        # the per-client config so each client can seed deterministically.
        from flwr.common import FitIns
        fit_ins = FitIns(parameters, {"round_idx": server_round})
        return [(all_clients[cid], fit_ins) for cid in sampled_cids]

    def aggregate_fit(
        self,
        server_round: int,
        results: list[tuple[ClientProxy, FitRes]],
        failures,
    ):
        # The Flower runtime assigns its own cid to each client process; the
        # pod index we actually care about is the partition-id the client
        # set in its FitRes metrics. Sort by that to enforce a canonical
        # aggregation order independent of arrival timing.
        def _pod_id(r):
            cid = r[1].metrics.get("cid")
            return int(cid) if cid is not None else -1

        # Keep only silos that actually trained this round; per-round device
        # dropout (O4) can leave a silo with no surviving records, in which
        # case it returns num_examples=0 / skipped=True and must not pollute
        # the mean-of-deltas.
        contributing = [
            (cp, fr) for (cp, fr) in (results or [])
            if fr.num_examples > 0 and not fr.metrics.get("skipped", False)
        ]

        if not contributing:
            # Fully partial round — no silo contributed. Keep parameters
            # unchanged and still record an (empty) round so the hash chain
            # stays gap-free and marks it partial (EVIDENCE_SCAFFOLDING Q-EVID-5).
            if self._last_broadcast is None:
                return None, {}
            zero_delta = [np.zeros_like(b) for b in self._last_broadcast]
            test_acc = float("nan") if self._eval_fn is None else float(self._eval_fn(self._last_broadcast))
            self._records.append(RoundRecord(
                round_index=server_round - 1,
                sampled_clients=[],
                per_client_grads=None if self._secure_aggregation else [],
                aggregate_grad=dict(zip(self._param_names, zero_delta)),
                test_accuracy=test_acc,
            ))
            return ndarrays_to_parameters(self._last_broadcast), {}

        results_sorted = sorted(contributing, key=_pod_id)

        per_client_deltas: list[NDArrays] = [
            parameters_to_ndarrays(fit_res.parameters) for _, fit_res in results_sorted
        ]
        pod_ids_sorted: list[int] = [_pod_id(r) for r in results_sorted]

        # Sample-weighted FedAvg [McMahan et al. AISTATS 2017]: weight each
        # silo's delta by its number of contributing examples this round, so the
        # global model optimises the population-weighted objective rather than
        # treating a 20-patient trust the same as a 50-patient one. The weight
        # uses the post-dropout count, so device dropout (O4) correctly reduces a
        # silo's influence. Rationale + SOTA alignment: docs/specifications/AGGREGATION.md.
        weights = np.array([fr.num_examples for _, fr in results_sorted], dtype=np.float64)
        weights = weights / weights.sum()
        agg_delta = [
            np.average(np.stack([d[i] for d in per_client_deltas], axis=0), axis=0, weights=weights)
            for i in range(len(per_client_deltas[0]))
        ]

        # New global parameters = broadcast + agg_delta
        new_params = [b + d for b, d in zip(self._last_broadcast, agg_delta)]

        # Capture the per-round record
        test_acc = float("nan") if self._eval_fn is None else float(self._eval_fn(new_params))
        per_client_grads_record: list[dict[str, np.ndarray]] | None
        if self._secure_aggregation:
            per_client_grads_record = None
        else:
            per_client_grads_record = [
                dict(zip(self._param_names, d)) for d in per_client_deltas
            ]
        agg_grad_record = dict(zip(self._param_names, agg_delta))

        self._records.append(RoundRecord(
            round_index=server_round - 1,
            sampled_clients=pod_ids_sorted,
            per_client_grads=per_client_grads_record,
            aggregate_grad=agg_grad_record,
            test_accuracy=test_acc,
        ))

        return ndarrays_to_parameters(new_params), {}


# ─── Entry point ─────────────────────────────────────────────────────────────

def federated_train(
    *,
    model: TinyCNN,
    pod_data: list[tuple[np.ndarray, np.ndarray]],
    X_test: np.ndarray,
    y_test: np.ndarray,
    config: FLConfig,
    configs_per_client: list[FLConfig] | None = None,
    dropout_rates_per_client: list[np.ndarray] | None = None,
    silo_outage_rate: float = 0.0,
    master_seed: int = 20260603,
    namespace: str = "fl.train.v2",
) -> tuple[TinyCNN, list[RoundRecord]]:
    """Run an in-process Flower simulation and return (final_model, records).

    Equivalent to the old numpy `federated_train`, but the trainer is now
    Flower + PyTorch end-to-end. The per-round records preserve the same
    shape so downstream code (MIA, gradient inversion, audit-trail) is
    unchanged.

    `configs_per_client` is an optional per-client (per-silo) override list of
    length `len(pod_data)`: each client trains under its own `FLConfig` so the
    cross-silo topology (`flta_eval.silos`) can give a wearable-heavy silo a
    different local-compute profile than a hospital-server-heavy one. When it is
    `None` (the default) every client uses `config`, so behaviour is identical
    to before — the seven non-silo callers are unaffected. Run-level fields
    (`secure_aggregation`, `sample_clients_per_round`) are always taken from
    `config`, never from the per-client overrides.
    """
    model = model.to(DEVICE)
    n_clients = len(pod_data)
    if configs_per_client is not None and len(configs_per_client) != n_clients:
        raise ValueError(
            f"configs_per_client has {len(configs_per_client)} entries for "
            f"{n_clients} clients"
        )
    if dropout_rates_per_client is not None and len(dropout_rates_per_client) != n_clients:
        raise ValueError(
            f"dropout_rates_per_client has {len(dropout_rates_per_client)} entries for "
            f"{n_clients} clients"
        )

    # Seeded client-selection RNG (FLOWER_DEPLOYMENT.md §3.1).
    client_selection_rng = random.Random(
        derive_seed(master_seed, namespace + ".strategy.client_selection")
    )

    # Parameter names (in the order PyTorch returns them) — kept once for
    # the strategy to label per-round records.
    param_names = [name for name, _ in model.named_parameters()]

    # Initial parameters
    initial_params = ndarrays_to_parameters(_get_torch_params(model))

    # Eval function the strategy will call after aggregation
    def _eval(params: NDArrays) -> float:
        eval_model = TinyCNN(n_classes=model.n_classes, input_dim=model.input_dim).to(DEVICE)
        _set_torch_params(eval_model, params)
        return eval_model.accuracy(X_test, y_test)

    # Records accumulator
    records: list[RoundRecord] = []

    # The Flower client factory — given a cid string, return a client.
    def client_fn(context: Context) -> _FltaClient:
        cid = context.node_config.get("partition-id")
        if cid is None:
            # Fallback for older Flower paths that pass cid via the
            # legacy `node_id` field.
            cid = str(context.node_id)
        else:
            cid = str(cid)
        idx = int(cid)
        X, y = pod_data[idx]
        client_config = config if configs_per_client is None else configs_per_client[idx]
        drop = None if dropout_rates_per_client is None else dropout_rates_per_client[idx]
        return _FltaClient(
            cid=cid, X=X, y=y, config=client_config,
            master_seed=master_seed, namespace=namespace,
            n_classes=model.n_classes, input_dim=model.input_dim,
            dropout_rates=drop, silo_outage_rate=silo_outage_rate,
        ).to_client()

    strategy = _RecordingFedAvg(
        round_records=records,
        secure_aggregation=config.secure_aggregation,
        eval_fn=_eval,
        client_selection_rng=client_selection_rng,
        sample_clients_per_round=config.sample_clients_per_round,
        n_clients=n_clients,
        initial_parameters=initial_params,
        param_names=param_names,
    )

    # Run the simulation. Flower's `start_simulation` is the canonical
    # in-process entry point; it spins up a Ray cluster under the hood
    # but with `client_resources={'num_cpus': 1}` and few clients this is
    # lightweight. `ray_init_args` disables the dashboard/metrics agent that
    # otherwise wedges the first round under the minimal `ray` install
    # (see `_ray_init_args`).
    # Each sim gets a FRESH Ray (Flower's default keep_initialised=False): the
    # shadow pool runs hundreds of sims back-to-back, and reusing one Ray session
    # bloats the object store (it is never cleared between sims) until it spills to
    # disk and per-sim data distribution slows to minutes — the run starts fast and
    # degrades. A clean teardown+init per sim keeps the store empty, so the rate is
    # *constant*. The `num_cpus=4` cap (see `_ray_init_args`) makes that per-sim
    # init cheap (~15 s spawning 4 workers, not 30 s+ for an autodetected 12), which
    # is what made the default affordable; the watchdog still guards startup stalls.
    _run_simulation_resilient(records, dict(
        client_fn=client_fn,
        num_clients=n_clients,
        config=ServerConfig(num_rounds=config.n_rounds),
        strategy=strategy,
        client_resources={"num_cpus": 1, "num_gpus": 0},
        ray_init_args=_ray_init_args(),
    ))

    # The strategy populated `records` and the last broadcast holds the
    # final parameters. Apply them to the caller's model.
    if records:
        # The final aggregated params are not directly exposed by Flower's
        # simulation result, so reconstruct from the strategy's last
        # broadcast + final delta. Cleaner alternative for a future
        # refactor: expose final_params via the strategy.
        # For now: run the eval model with the final state by re-applying
        # the records.
        final_params = _get_torch_params(model)  # initial
        for r in records:
            for i, name in enumerate(param_names):
                final_params[i] = final_params[i] + r.aggregate_grad[name]
        _set_torch_params(model, final_params)

    return model, records


# ─── RDP accountant (for backward compatibility) ─────────────────────────────

def rdp_epsilon(
    *,
    noise_multiplier: float,
    n_rounds: int,
    sample_rate: float,
    delta: float = 1e-5,
    orders: Iterable[float] = (1.5, 2, 2.5, 3, 4, 5, 6, 8, 16, 32, 64),
) -> float:
    """Single-α Rényi-DP envelope ε estimate. Conservative; for tighter
    accounting use `scripts/compare_accountants.py` which calls the Opacus
    PRV accountant [Gopi et al. NeurIPS 2021]."""
    if noise_multiplier <= 0.0:
        return float("inf")
    best = float("inf")
    for alpha in orders:
        eps_alpha = (alpha * sample_rate ** 2) / (noise_multiplier ** 2) * n_rounds
        eps = eps_alpha + np.log(1.0 / delta) / (alpha - 1.0)
        if eps < best:
            best = float(eps)
    return best


# ─── Numpy helpers exposed for the attack harness ────────────────────────────

def _flatten(grads: dict[str, np.ndarray]) -> np.ndarray:
    """Concatenate a name-indexed gradient dict into one flat array.

    Used by the gradient-inversion attack in `attacks.py` to compute
    cosine distance between candidate-input gradients and target
    gradients.
    """
    return np.concatenate([np.asarray(g).ravel() for g in grads.values()])


def _unflatten(flat: np.ndarray, template: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Inverse of `_flatten` given a template dict that fixes shapes."""
    out: dict[str, np.ndarray] = {}
    i = 0
    for k, t in template.items():
        n = t.size
        out[k] = flat[i:i + n].reshape(t.shape).astype(np.float32)
        i += n
    return out


# ─── Shadow-training factory (used by the attack harness) ────────────────────

def make_shadow_train_fn(input_dim: int, n_classes: int):
    """Return a closure that the shadow-pool builder calls per shadow.

    Each call instantiates a fresh TinyCNN, initialises it from the
    namespace-derived seed, runs the Flower FL loop on the supplied
    pod_data, and returns the trained model.
    """
    def train_fn(*, pod_data, X_test, y_test, config, master_seed, namespace,
                 configs_per_client=None, dropout_rates_per_client=None, silo_outage_rate=0.0):
        m = TinyCNN(n_classes=n_classes, input_dim=input_dim)
        m.init_from_seed(master_seed, namespace + ".init")
        trained, _ = federated_train(
            model=m,
            pod_data=pod_data,
            X_test=X_test,
            y_test=y_test,
            config=config,
            configs_per_client=configs_per_client,
            dropout_rates_per_client=dropout_rates_per_client,
            silo_outage_rate=silo_outage_rate,
            master_seed=master_seed,
            namespace=namespace + ".train",
        )
        return trained
    return train_fn
