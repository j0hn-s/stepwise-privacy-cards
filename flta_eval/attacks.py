"""FL-native attack implementations.

Two attacks, both directly targeted at the FL pipeline (not at aggregate-
query release surfaces):

- **Gradient inversion** [Zhu et al., NeurIPS 2019; Geiping et al.,
  NeurIPS 2020; Yin et al., CVPR 2021]: given an observed client gradient,
  recover the input. The optimiser is the SOTA recipe — the input is
  optimised with Adam under **second-order autograd** (the gradient-matching
  loss is differentiated w.r.t. the input via `create_graph=True`), with a
  configurable matching loss (`cosine` direction [Geiping], `l2` exact
  magnitude [Zhu/DLG], or `both`), anisotropic Total-Variation prior, a box
  constraint, and random restarts. On the TinyCNN this reconstructs a
  recognisable image (>15 dB PSNR) from a clean single-example gradient and
  degrades to noise as the DP-SGD σ grows — the empirical basis for the
  COMP-GRADINV-001 threshold. (The earlier scipy/finite-difference variant
  could not optimise a 2352-dim input and is replaced.)

- **Per-record membership inference** [Carlini et al., IEEE S&P 2022]
  against the FL-released model. Three meta-classifier modes:
    - `"logistic"` (default): univariate logistic over confidence-in-true-class.
    - `"lira"`: the **Likelihood Ratio Attack** of Carlini et al. (S&P 2022,
      Algorithm 1), which fits per-target Gaussians to the IN / OUT shadow-
      logit distributions.
    - `"rmia"`: the **Reference-Member Inference Attack** of Zarifzadeh,
      Liu, Shokri (ICML 2024). Offline variant: per-target score is the
      released model's confidence on the target divided by the released
      model's confidence on reference samples for the same label; the
      shadow IN/OUT distribution of that ratio gives the threshold.
      Empirically tighter than LiRA at small shadow-model budgets.

The MIA returns bootstrap confidence intervals on each per-target TPR
estimate and on the worst-record TPR (Carlini §3.3 recipe). The result
also stratifies by class so the worst stratum is auditable separately
from the worst individual record.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import torch
import torch.nn.functional as F
from scipy import optimize
from scipy.stats import norm as _norm

from flta_eval.audit import derive_seed
from flta_eval.fl import DEVICE, TinyCNN, _flatten


def _tv_torch(x_flat: torch.Tensor, image_shape: tuple[int, int, int]) -> torch.Tensor:
    """Anisotropic total variation of a flat image tensor [Geiping §3.1]."""
    h, w, c = image_shape
    img = x_flat.reshape(h, w, c)
    dh = (img[1:, :, :] - img[:-1, :, :]).abs().sum()
    dw = (img[:, 1:, :] - img[:, :-1, :]).abs().sum()
    return dh + dw


# ─── Gradient inversion (Geiping cosine-similarity variant) ─────────────────


@dataclass
class GradInversionResult:
    target_image: np.ndarray         # ground-truth input (1, input_dim)
    target_label: int
    reconstructed: np.ndarray        # (1, input_dim) — recovered input
    cosine_distance: float           # final loss value
    pixel_l2: float                  # ||recon - target||₂
    pixel_psnr_db: float             # PSNR vs target


def _cosine_distance(g1: dict[str, np.ndarray], g2: dict[str, np.ndarray]) -> float:
    f1 = _flatten(g1)
    f2 = _flatten(g2)
    return 1.0 - float(np.dot(f1, f2) / (np.linalg.norm(f1) * np.linalg.norm(f2) + 1e-12))


def _tv_anisotropic(x_flat: np.ndarray, image_shape: tuple[int, int, int] | None) -> float:
    """Anisotropic Total-Variation regulariser on an image-shaped input.

    Definition follows Geiping et al. (NeurIPS 2020) §3.1:
        TV(x) = Σ |x[i+1,j] - x[i,j]| + Σ |x[i,j+1] - x[i,j]|
    summed over channels. Returns 0 when image_shape is None (treat input
    as opaque feature vector, no spatial prior).
    """
    if image_shape is None:
        return 0.0
    H, W, C = image_shape
    x = x_flat.reshape(H, W, C)
    dh = np.abs(x[1:, :, :] - x[:-1, :, :]).sum()
    dw = np.abs(x[:, 1:, :] - x[:, :-1, :]).sum()
    return float(dh + dw)


def gradient_inversion(
    *,
    model: TinyCNN,
    target_grad: dict[str, np.ndarray],
    target_label: int,
    target_image: np.ndarray,
    max_iter: int = 4000,
    tv_weight: float = 1e-2,
    image_shape: tuple[int, int, int] | None = None,
    lr: float = 0.1,
    restarts: int = 2,
    loss_mode: Literal["cosine", "l2", "both"] = "both",
    master_seed: int = 20260525,
    namespace: str = "attacks.grad_inversion.v1",
) -> GradInversionResult:
    """Recover a single training input from an observed client gradient.

    Implements the cosine-similarity-based inversion of Geiping *et al.*
    (NeurIPS 2020). The label is assumed known (the standard
    "label-known" attack setting; see Geiping §3.2); reconstruction is
    by L-BFGS optimisation of the input pixels to match the observed
    gradient signature.

    For image-shaped inputs set `image_shape=(H, W, C)` and `tv_weight > 0`
    to enable anisotropic Total-Variation regularisation (Geiping §3.1) —
    this is the cheapest move toward the GradInversion-class state of the
    art (Yin et al., CVPR 2021) without taking on a full image prior.

    Single-sample batch + 2-layer MLP is the cleanest demonstration
    setting; larger batches and CNN architectures demand stronger priors
    (Yin 2021; Hatamizadeh 2023).
    """
    # Optimise the input with Adam under second-order autograd: we match the
    # candidate gradient to the observed one via Geiping's cosine loss, taking
    # the gradient of that matching loss w.r.t. the input by double-backprop
    # (`create_graph=True`). This is the SOTA recipe [Geiping et al. NeurIPS
    # 2020; Yin et al. CVPR 2021] — the previous scipy/finite-difference variant
    # could not make progress over a 2352-dim input and is replaced here.
    device = next(model.parameters()).device
    model.eval()
    input_dim = int(target_image.size)
    params = list(model.parameters())

    names = [n for n, _ in model.named_parameters()]
    target_flat = torch.cat([
        torch.tensor(np.asarray(target_grad[n]).reshape(-1), dtype=torch.float32, device=device)
        for n in names
    ])
    target_gnorm = target_flat.norm() + 1e-12
    y_t = torch.tensor([int(target_label)], dtype=torch.long, device=device)

    best_x: torch.Tensor | None = None
    best_loss = float("inf")
    for r in range(max(1, restarts)):
        seed = derive_seed(master_seed, f"{namespace}.restart.{r}") % (2 ** 31 - 1)
        gen = torch.Generator()
        gen.manual_seed(seed)
        x = (0.5 + 0.1 * torch.randn(1, input_dim, generator=gen)).clamp(0.0, 1.0).to(device)
        x.requires_grad_(True)
        opt = torch.optim.Adam([x], lr=lr)
        final_loss = float("inf")
        for _ in range(max_iter):
            opt.zero_grad(set_to_none=True)
            logits = model(x)
            ce = F.cross_entropy(logits, y_t)
            grads = torch.autograd.grad(ce, params, create_graph=True)
            gflat = torch.cat([g.reshape(-1) for g in grads])
            cos = 1.0 - (gflat @ target_flat) / (gflat.norm() * target_gnorm + 1e-12)
            if loss_mode == "cosine":
                match = cos
            elif loss_mode == "l2":
                # DLG-style exact gradient matching [Zhu et al. NeurIPS 2019];
                # pins gradient magnitude (not just direction), which recovers
                # shallow nets more precisely. Normalised by target norm².
                match = (gflat - target_flat).pow(2).sum() / (target_gnorm ** 2)
            else:  # both — cosine direction + magnitude anchor
                match = cos + 0.1 * (gflat - target_flat).pow(2).sum() / (target_gnorm ** 2)
            tv = _tv_torch(x[0], image_shape) if (tv_weight > 0 and image_shape) else x.new_zeros(())
            rec_loss = match + tv_weight * tv
            rec_loss.backward()
            opt.step()
            with torch.no_grad():
                x.clamp_(0.0, 1.0)
            final_loss = float(rec_loss.detach().cpu())
        if final_loss < best_loss:
            best_loss = final_loss
            best_x = x.detach().clone()

    recon = best_x.detach().cpu().numpy().reshape(1, input_dim).astype(np.float32)
    y = np.array([target_label], dtype=np.int64)
    target_flat_img = target_image.reshape(1, input_dim).astype(np.float32)
    pixel_l2 = float(np.linalg.norm(recon - target_flat_img))
    mse = float(((recon - target_flat_img) ** 2).mean()) + 1e-12
    psnr = 10.0 * np.log10(1.0 / mse)

    # Recompute cosine on the final point against the *actual* gradient
    _, final_g = model.loss_and_grad(recon, y)
    cos = _cosine_distance(final_g, target_grad)

    return GradInversionResult(
        target_image=target_flat_img,
        target_label=target_label,
        reconstructed=recon,
        cosine_distance=cos,
        pixel_l2=pixel_l2,
        pixel_psnr_db=float(psnr),
    )


# ─── Membership inference against the FL-released model ─────────────────────


@dataclass
class ShadowModel:
    """One element of the shadow pool.

    Each shadow is itself a full FL training run on a random subset of
    the pod federation. Carrying the pod_ids subset along with the
    trained model is what gives per-target LiRA IN/OUT splits: for a
    target at pod P, shadow s is "IN" iff P ∈ pod_ids.
    """
    model: object                        # has .predict_proba(X) -> np.ndarray
    pod_ids: frozenset[int]              # which pods this shadow trained on
    config_namespace: str                # for audit


@dataclass
class MIAResult:
    n_targets_swept: int
    worst_record_tpr_at_fpr: float       # worst-record TPR at the lowest FPR
    worst_record_tpr_ci_lower: float     # bootstrap 2.5 percentile
    worst_record_tpr_ci_upper: float     # bootstrap 97.5 percentile
    median_tpr_at_fpr: float
    fpr_target: float
    worst_target_pod: int
    worst_target_index_in_pod: int
    per_target: list[dict]
    per_class: dict[int, dict]           # {class_id: {worst_tpr, mean_tpr, n_targets}}
    meta_classifier: str


def _shadow_features(model: TinyCNN, X: np.ndarray) -> np.ndarray:
    """Per-sample feature vector for the meta-classifier: full softmax probabilities."""
    return model.predict_proba(X)


def _lira_tpr(in_logits: np.ndarray, out_logits: np.ndarray, fpr: float) -> float:
    """Closed-form LiRA TPR at the given FPR — Carlini et al. Algorithm 1."""
    mu_in, sd_in = float(in_logits.mean()), float(in_logits.std() + 1e-9)
    mu_out, sd_out = float(out_logits.mean()), float(out_logits.std() + 1e-9)
    thr = mu_out + sd_out * _norm.ppf(1.0 - fpr)
    return float(1.0 - _norm.cdf((thr - mu_in) / sd_in))


def _bootstrap_tpr_ci(
    in_arr: np.ndarray, out_arr: np.ndarray, fpr: float,
    *, n_bootstrap: int, rng: np.random.Generator,
    transform: Literal["logit", "log", "none"] = "logit",
) -> tuple[float, float, float]:
    """Bootstrap CI on per-target TPR. Returns (point_estimate, ci_lower, ci_upper).

    Per Carlini et al. (IEEE S&P 2022) §3.3: resample the shadow IN and OUT
    signals (with replacement), refit the per-target Gaussian, recompute
    the closed-form TPR. CI is percentiles of the bootstrap distribution.

    Transform options
    -----------------
    "logit" — log(x / (1 - x)); the LiRA convention for confidence
              probabilities x ∈ (0, 1) [Carlini §4]. Inputs are clipped
              to [eps, 1-eps] for numerical stability.
    "log"   — natural log of the input; the correct choice for
              likelihood-ratio scores (RMIA-style; Zarifzadeh §3) which
              are strictly positive and not confined to [0, 1]. Inputs
              are clipped at eps from below only.
    "none"  — pass inputs through as-is; assumes the caller has already
              applied an appropriate transform.
    """
    eps = 1e-7
    if transform == "logit":
        in_logits = np.log(in_arr.clip(eps, 1 - eps) / (1 - in_arr).clip(eps, 1 - eps))
        out_logits = np.log(out_arr.clip(eps, 1 - eps) / (1 - out_arr).clip(eps, 1 - eps))
    elif transform == "log":
        in_logits = np.log(np.maximum(in_arr, eps))
        out_logits = np.log(np.maximum(out_arr, eps))
    else:
        in_logits, out_logits = in_arr, out_arr

    point = _lira_tpr(in_logits, out_logits, fpr)

    boot_tprs = np.empty(n_bootstrap, dtype=np.float64)
    n_in, n_out = len(in_logits), len(out_logits)
    for b in range(n_bootstrap):
        bi = rng.integers(0, n_in, size=n_in)
        bo = rng.integers(0, n_out, size=n_out)
        boot_tprs[b] = _lira_tpr(in_logits[bi], out_logits[bo], fpr)
    return point, float(np.quantile(boot_tprs, 0.025)), float(np.quantile(boot_tprs, 0.975))


# ─── SHADOW-POOL MIA: shadow-target FL parity ────────────────────────────────
#
# Carlini-style architecture: train K shadow models once, reuse across
# all targets. The IN/OUT split per target is determined by pod
# membership — shadow s is "IN" for target T at pod P iff P was sampled
# into shadow s's training subset.
#
# Crucially: each shadow is a *full FL training run*, not plain SGD on
# a random data slice. This makes the shadow distribution a faithful
# proxy for the target model's output distribution — the central
# assumption of LiRA [Carlini §4] and RMIA [Zarifzadeh §3].


def build_shadow_pool(
    *,
    pod_data: list[tuple[np.ndarray, np.ndarray]],
    X_test: np.ndarray,
    y_test: np.ndarray,
    fl_train_fn,                          # callable: (pod_data_subset, **kwargs) -> trained model
    fl_config,                            # FLConfig (or fl_torch.FLConfig)
    n_shadows: int = 64,
    pod_fraction: float = 0.5,
    configs_per_client: list | None = None,       # per-silo configs (SQ-7 parity)
    dropout_rates_per_client: list | None = None, # per-silo dropout (SQ-7 parity)
    silo_outage_rate: float = 0.0,
    master_seed: int = 20260525,
    namespace: str = "attacks.shadow_pool.v1",
    progress: bool = False,
) -> list[ShadowModel]:
    """Train K shadow FL models on random pod subsets.

    Each shadow trains on a fresh random subset of ~`pod_fraction` of
    the pods. The trained model + the pod_id subset are stored, ready
    for per-target IN/OUT lookup in `per_record_mia_pool`.
    """
    rng = np.random.default_rng(derive_seed(master_seed, namespace))
    n_pods = len(pod_data)
    pool: list[ShadowModel] = []

    for s in range(n_shadows):
        n_sample = max(2, int(round(n_pods * pod_fraction)))
        subset = rng.choice(n_pods, size=n_sample, replace=False)
        subset_sorted = sorted(int(i) for i in subset)
        pod_subset_data = [pod_data[i] for i in subset_sorted]
        shadow_ns = f"{namespace}.shadow.{s}"
        # Shadow-target parity (SQ-7): each shadow trains its silo subset under
        # the SAME per-silo device configs + dropout as the released model, so
        # the LiRA IN/OUT distributions are calibrated to the same mechanism.
        sub_configs = ([configs_per_client[i] for i in subset_sorted]
                       if configs_per_client is not None else None)
        sub_dropout = ([dropout_rates_per_client[i] for i in subset_sorted]
                       if dropout_rates_per_client is not None else None)
        trained = fl_train_fn(
            pod_data=pod_subset_data,
            X_test=X_test, y_test=y_test, config=fl_config,
            master_seed=master_seed, namespace=shadow_ns,
            configs_per_client=sub_configs,
            dropout_rates_per_client=sub_dropout,
            silo_outage_rate=silo_outage_rate,
        )
        # Some fl_train_fn returns (model, records); we just want the model
        if isinstance(trained, tuple):
            trained = trained[0]
        pool.append(ShadowModel(
            model=trained,
            pod_ids=frozenset(subset_sorted),
            config_namespace=shadow_ns,
        ))
        if progress and (s + 1) % max(1, n_shadows // 10) == 0:
            print(f"  shadow pool: {s + 1}/{n_shadows} trained")
    return pool


def per_record_mia_pool(
    *,
    federated_model,                      # released model — has .predict_proba
    pod_data: list[tuple[np.ndarray, np.ndarray]],
    shadow_pool: list[ShadowModel],
    n_targets: int = 60,
    fpr_targets: tuple[float, ...] = (0.001, 0.01),
    meta_classifier: Literal["logistic", "lira", "rmia"] = "lira",
    n_bootstrap: int = 1000,
    master_seed: int = 20260525,
    namespace: str = "attacks.mia_pool.v1",
) -> MIAResult:
    """Per-record MIA against the FL-released model with a shadow pool.

    Differences vs `per_record_mia`:
      - Each shadow is a *full FL training run* on a pod subset (shadow-
        target parity) — built once via `build_shadow_pool` and reused.
      - IN/OUT split per target is by pod membership in the shadow's
        training subset, the FL-native analog of Carlini's record-IN/OUT.
      - `meta_classifier="rmia"` uses the *online* RMIA variant [Zarifzadeh
        et al. ICML 2024 §3]: per-target score is the released model's
        signal divided by the mean OUT-shadow signal on the same target,
        thresholded by the IN/OUT shadow distribution of the same ratio.

    Bootstrap CIs, per-class stratification, audit fields are the same
    shape as `per_record_mia`.
    """
    rng = np.random.default_rng(derive_seed(master_seed, namespace))
    boot_rng = np.random.default_rng(derive_seed(master_seed, namespace + ".bootstrap"))

    pool: list[tuple[int, int, np.ndarray, int]] = []
    for pod_id, (Xp, yp) in enumerate(pod_data):
        for i, (xi, yi) in enumerate(zip(Xp, yp)):
            pool.append((pod_id, i, xi, int(yi)))

    target_choices = rng.choice(len(pool), size=min(n_targets, len(pool)), replace=False)
    targets = [pool[i] for i in target_choices]

    # Precompute each shadow's signal on every target — vectorised.
    target_X = np.stack([t[2] for t in targets]).astype(np.float32)
    target_y = np.array([t[3] for t in targets], dtype=np.int64)
    n_t = len(targets)
    n_s = len(shadow_pool)

    shadow_signals = np.empty((n_s, n_t), dtype=np.float64)
    for s_i, sh in enumerate(shadow_pool):
        probs = sh.model.predict_proba(target_X)
        shadow_signals[s_i] = probs[np.arange(n_t), target_y]

    released_probs = federated_model.predict_proba(target_X)
    released_signals = released_probs[np.arange(n_t), target_y]

    per_target: list[dict] = []
    fpr_lowest = min(fpr_targets)
    eps = 1e-7

    for ti, (pod_id, in_pod_idx, _, y_target) in enumerate(targets):
        # IN/OUT split by pod membership in shadow's training subset.
        in_mask = np.array([pod_id in sh.pod_ids for sh in shadow_pool])
        in_arr = shadow_signals[in_mask, ti]
        out_arr = shadow_signals[~in_mask, ti]
        released_signal = float(released_signals[ti])

        if len(in_arr) == 0 or len(out_arr) == 0:
            continue

        if meta_classifier == "lira":
            tpr_estimate, ci_lo, ci_hi = _bootstrap_tpr_ci(
                in_arr, out_arr, fpr_lowest,
                n_bootstrap=n_bootstrap, rng=boot_rng, transform="logit",
            )
            out_logits = np.log(out_arr.clip(eps, 1 - eps) /
                                (1 - out_arr).clip(eps, 1 - eps))
            thr = float(out_logits.mean() + (out_logits.std() + 1e-9) *
                        _norm.ppf(1.0 - fpr_lowest))
            rsig = max(min(released_signal, 1 - eps), eps)
            released_hit = int(np.log(rsig / (1 - rsig)) >= thr)
        elif meta_classifier == "rmia":
            # RMIA-style scoring [Zarifzadeh §3]: per-target score is the
            # confidence divided by the OUT-shadow mean — a likelihood
            # ratio against the per-target reference baseline. LR scores
            # are strictly positive (not confined to [0, 1]); the natural
            # transform when fitting the per-target Gaussian is therefore
            # the natural log, not the logit. (This is the corrected
            # transform; the prior version logit-transformed the LR and
            # introduced clip artefacts.)
            out_mean = float(out_arr.mean()) + eps
            in_score = in_arr / out_mean
            out_score = out_arr / out_mean
            tpr_estimate, ci_lo, ci_hi = _bootstrap_tpr_ci(
                in_score, out_score, fpr_lowest,
                n_bootstrap=n_bootstrap, rng=boot_rng, transform="log",
            )
            out_score_log = np.log(np.maximum(out_score, eps))
            thr = float(out_score_log.mean() + (out_score_log.std() + 1e-9) *
                        _norm.ppf(1.0 - fpr_lowest))
            released_score = released_signal / out_mean
            released_hit = int(np.log(max(released_score, eps)) >= thr)
        else:
            thr = float(np.quantile(out_arr, 1 - fpr_lowest))
            tpr_estimate = float((in_arr >= thr).mean())
            boot_tprs = np.empty(n_bootstrap)
            for b in range(n_bootstrap):
                bi = boot_rng.integers(0, len(in_arr), size=len(in_arr))
                bo = boot_rng.integers(0, len(out_arr), size=len(out_arr))
                boot_tprs[b] = float((in_arr[bi] >= float(np.quantile(out_arr[bo], 1 - fpr_lowest))).mean())
            ci_lo, ci_hi = float(np.quantile(boot_tprs, 0.025)), float(np.quantile(boot_tprs, 0.975))
            released_hit = int(released_signal >= thr)

        per_target.append({
            "target_index": ti, "pod_id": pod_id,
            "in_pod_index": in_pod_idx, "class_id": int(y_target),
            "n_shadow_in": int(in_mask.sum()), "n_shadow_out": int((~in_mask).sum()),
            "released_signal": released_signal,
            "shadow_in_mean": float(in_arr.mean()),
            "shadow_out_mean": float(out_arr.mean()),
            "threshold_at_fpr": float(thr),
            "tpr_at_fpr": tpr_estimate,
            "tpr_ci_lower": ci_lo, "tpr_ci_upper": ci_hi,
            "released_model_hit": released_hit,
            "meta_classifier": meta_classifier,
        })

    if not per_target:
        return MIAResult(0, 0.0, 0.0, 0.0, 0.0, fpr_lowest, -1, -1, [], {}, meta_classifier)

    tprs = np.array([t["tpr_at_fpr"] for t in per_target])
    ci_lo_arr = np.array([t["tpr_ci_lower"] for t in per_target])
    ci_hi_arr = np.array([t["tpr_ci_upper"] for t in per_target])
    worst_idx = int(np.argmax(tprs))
    worst = per_target[worst_idx]

    per_class: dict[int, dict] = {}
    for t in per_target:
        c = t["class_id"]
        bucket = per_class.setdefault(c, {"tprs": []})
        bucket["tprs"].append(t["tpr_at_fpr"])
    for c, bucket in per_class.items():
        arr = np.array(bucket["tprs"])
        bucket["worst_tpr"] = float(arr.max())
        bucket["mean_tpr"] = float(arr.mean())
        bucket["n_targets"] = int(len(arr))
        del bucket["tprs"]

    return MIAResult(
        n_targets_swept=len(per_target),
        worst_record_tpr_at_fpr=float(tprs.max()),
        worst_record_tpr_ci_lower=float(ci_lo_arr.max()),
        worst_record_tpr_ci_upper=float(ci_hi_arr.max()),
        median_tpr_at_fpr=float(np.median(tprs)),
        fpr_target=fpr_lowest,
        worst_target_pod=worst["pod_id"],
        worst_target_index_in_pod=worst["in_pod_index"],
        per_target=per_target,
        per_class={int(k): v for k, v in per_class.items()},
        meta_classifier=meta_classifier,
    )


# ─── Subject-level MIA (SQ-1d) ───────────────────────────────────────────────
#
# Per-record MIA asks: "is this exact record in the training set?".
# Subject-MIA [Suri et al. PoPETs 2023 §3] asks: "is this subject's data
# in the training set?" — a different operational question, the right
# one when the unit of disclosure is the patient (not the record).
#
# For our pod federation, "subject" = "pod" = "one patient's data slice".
# The shadow-pool architecture supports this almost directly: each
# shadow's `pod_ids` already encodes the per-subject IN/OUT split. The
# signal is the per-subject aggregate across the subject's records —
# we use the mean confidence on the subject's records' true labels,
# which is the simplest aggregate that matches Suri's "signal pooling"
# convention.


@dataclass
class SubjectMIAResult:
    """Result record for SQ-1d (subject-level MIA against the FL release).

    Fields mirror MIAResult where appropriate; the difference is that
    `worst_subject_tpr_at_fpr` is the worst-case subject (not record).
    """
    n_subjects_swept: int
    worst_subject_tpr_at_fpr: float
    worst_subject_tpr_ci_lower: float
    worst_subject_tpr_ci_upper: float
    median_subject_tpr_at_fpr: float
    fpr_target: float
    worst_target_pod: int
    per_target: list[dict]
    meta_classifier: str


def per_subject_mia_pool(
    *,
    federated_model,                      # released model — has .predict_proba
    pod_data: list[tuple[np.ndarray, np.ndarray]],
    shadow_pool: list[ShadowModel],
    subject_units: list[int] | None = None,
    n_targets: int = 60,
    max_records_per_subject: int | None = 64,
    fpr_targets: tuple[float, ...] = (0.001, 0.01),
    meta_classifier: Literal["lira", "rmia"] = "lira",
    n_bootstrap: int = 1000,
    master_seed: int = 20260603,
    namespace: str = "attacks.mia_subject_pool.v1",
) -> SubjectMIAResult:
    """Per-subject MIA against the FL-released model using the shadow pool.

    Each target is a *subject* (pod); the signal is the mean confidence
    on the subject's records' true labels. The IN/OUT split per subject
    is by pod membership in each shadow's training subset.

    `subject_units` decouples the subject from the shadow training unit. Under
    cross-silo pooling a shadow trains on *silos*, but the subject we care about
    is the *patient*: pass `pod_data` indexed per patient and `subject_units[i]`
    = the silo index that patient `i` belongs to, so IN/OUT is decided by the
    patient's silo while the signal is still computed on the patient's own
    records. Default (None) keeps the legacy behaviour (subject index == unit).

    Subject-MIA results are reported separately from per-record MIA;
    they live in `results/sq1_subject/` and are referenced from the card
    as a `required_artefact`. See `docs/specifications/SUBJECT_MIA_DESIGN.md`
    for the design decision and its literature anchors.
    """
    rng = np.random.default_rng(derive_seed(master_seed, namespace))
    boot_rng = np.random.default_rng(derive_seed(master_seed, namespace + ".bootstrap"))

    # Candidate target subjects = pods with at least one record. Sample
    # up to n_targets of them.
    candidate_pods = [pi for pi, (Xp, _) in enumerate(pod_data) if len(Xp) > 0]
    n_t = min(n_targets, len(candidate_pods))
    chosen = sorted(rng.choice(candidate_pods, size=n_t, replace=False).tolist())

    n_s = len(shadow_pool)
    shadow_signals = np.empty((n_s, n_t), dtype=np.float64)
    released_signals = np.empty(n_t, dtype=np.float64)

    for ti, pod_id in enumerate(chosen):
        Xp, yp = pod_data[pod_id]
        # Optionally cap records per subject (deterministic — sorted indices).
        if max_records_per_subject is not None and len(Xp) > max_records_per_subject:
            sel = sorted(rng.choice(len(Xp), size=max_records_per_subject, replace=False).tolist())
            Xp_eval, yp_eval = Xp[sel], yp[sel]
        else:
            Xp_eval, yp_eval = Xp, yp
        Xp_eval = np.asarray(Xp_eval, dtype=np.float32)
        yp_eval = np.asarray(yp_eval, dtype=np.int64)

        # Per-shadow: aggregate confidence on the subject's records.
        for s_i, sh in enumerate(shadow_pool):
            probs = sh.model.predict_proba(Xp_eval)
            shadow_signals[s_i, ti] = float(probs[np.arange(len(yp_eval)), yp_eval].mean())

        rp = federated_model.predict_proba(Xp_eval)
        released_signals[ti] = float(rp[np.arange(len(yp_eval)), yp_eval].mean())

    per_target: list[dict] = []
    fpr_lowest = min(fpr_targets)

    for ti, pod_id in enumerate(chosen):
        unit = pod_id if subject_units is None else subject_units[pod_id]
        in_mask = np.array([unit in sh.pod_ids for sh in shadow_pool])
        in_arr = shadow_signals[in_mask, ti]
        out_arr = shadow_signals[~in_mask, ti]
        released_signal = float(released_signals[ti])

        if len(in_arr) == 0 or len(out_arr) == 0:
            continue

        if meta_classifier == "lira":
            tpr_estimate, ci_lo, ci_hi = _bootstrap_tpr_ci(
                in_arr, out_arr, fpr_lowest,
                n_bootstrap=n_bootstrap, rng=boot_rng, transform="logit",
            )
            mu_out = float(out_arr.mean())
            sd_out = float(out_arr.std() + 1e-9)
            thr = mu_out + sd_out * _norm.ppf(1.0 - fpr_lowest)
            released_hit = int(released_signal >= thr)
        elif meta_classifier == "rmia":
            ratios_in = in_arr / (out_arr.mean() + 1e-9)
            ratios_out = out_arr / (out_arr.mean() + 1e-9)
            tpr_estimate, ci_lo, ci_hi = _bootstrap_tpr_ci(
                ratios_in, ratios_out, fpr_lowest,
                n_bootstrap=n_bootstrap, rng=boot_rng, transform="log",
            )
            thr = float(np.quantile(ratios_out, 1.0 - fpr_lowest))
            r = released_signal / (out_arr.mean() + 1e-9)
            released_hit = int(r >= thr)
        else:
            raise ValueError(f"Unsupported meta_classifier {meta_classifier!r}")

        per_target.append({
            "target_pod_id": pod_id,
            "n_records_used": int(min(
                len(pod_data[pod_id][0]),
                max_records_per_subject or len(pod_data[pod_id][0]),
            )),
            "released_signal": released_signal,
            "released_hit": released_hit,
            "in_signal_mean": float(in_arr.mean()),
            "out_signal_mean": float(out_arr.mean()),
            "tpr_at_fpr": tpr_estimate,
            "tpr_ci_lower": ci_lo,
            "tpr_ci_upper": ci_hi,
            "fpr": fpr_lowest,
        })

    if not per_target:
        raise RuntimeError("per_subject_mia_pool: no targets produced valid IN/OUT splits")

    tprs = np.array([t["tpr_at_fpr"] for t in per_target])
    worst_i = int(np.argmax(tprs))
    return SubjectMIAResult(
        n_subjects_swept=len(per_target),
        worst_subject_tpr_at_fpr=float(tprs.max()),
        worst_subject_tpr_ci_lower=float(per_target[worst_i]["tpr_ci_lower"]),
        worst_subject_tpr_ci_upper=float(per_target[worst_i]["tpr_ci_upper"]),
        median_subject_tpr_at_fpr=float(np.median(tprs)),
        fpr_target=fpr_lowest,
        worst_target_pod=int(per_target[worst_i]["target_pod_id"]),
        per_target=per_target,
        meta_classifier=meta_classifier,
    )


# ─── One-run CANIFE-style canary audit (SQ-1c) ────────────────────────────────
#
# Steinke, Nasr & Jagielski (NeurIPS 2023 Outstanding Paper) — single
# training run with K independent canaries; the empirical ε lower bound
# follows from a Clopper-Pearson confidence interval on the (TPR, FPR)
# pair under the canaries.
#
# Maddock, Sablayrolles & Stock (CANIFE, ICLR 2023 §4) — craft canaries
# that maximise the per-round membership-inference signal, yielding
# tighter empirical ε bounds at a given audit budget.
#
# The implementation below adopts the one-run structure from Steinke
# 2023 and uses a *gradient-norm-maximising* canary crafting that
# captures the CANIFE spirit while remaining tractable for the
# CPSIoTSec submission. Full bilevel CANIFE optimisation [Maddock §4]
# is named as the next iteration in docs/specifications/SPEC_GAPS.md.


@dataclass
class CanaryAuditResult:
    method: str                            # "canary-one-run"
    n_canaries: int
    n_detected: int
    n_false_positives: int
    tpr_lower_clopper_pearson: float       # 95% Clopper-Pearson lower
    fpr_upper_clopper_pearson: float       # 95% Clopper-Pearson upper
    epsilon_lower_bound: float             # closed-form ε lower from (TPR_l, FPR_u, δ)
    delta: float
    canary_crafting: str                   # "random-noise" | "gradient-norm-max"
    detection_threshold: float


def _clopper_pearson_lower(k: int, n: int, alpha: float = 0.05) -> float:
    """Lower bound of the Clopper-Pearson confidence interval for k/n at level (1-alpha)."""
    from scipy.stats import beta
    if k == 0:
        return 0.0
    return float(beta.ppf(alpha / 2, k, n - k + 1))


def _clopper_pearson_upper(k: int, n: int, alpha: float = 0.05) -> float:
    """Upper bound of the Clopper-Pearson confidence interval for k/n at level (1-alpha)."""
    from scipy.stats import beta
    if k == n:
        return 1.0
    return float(beta.ppf(1 - alpha / 2, k + 1, n - k))


def _empirical_epsilon_lower(tpr_l: float, fpr_u: float, delta: float) -> float:
    """Closed-form ε lower bound from a one-run audit.

    Following Steinke et al. 2023 Theorem 5, the empirical ε lower bound
    given Clopper-Pearson tpr_l and fpr_u is:

        ε ≥ max(0, log((tpr_l - δ) / fpr_u),  log((1 - fpr_u - δ) / (1 - tpr_l)))

    Returns 0 when the audit cannot falsify the design target at this
    shadow budget (the dominant case at CPSIoTSec scale).
    """
    if tpr_l <= delta or fpr_u >= (1.0 - delta):
        return 0.0
    eps_a = np.log((tpr_l - delta) / max(fpr_u, 1e-12))
    eps_b = np.log((1 - fpr_u - delta) / max(1 - tpr_l, 1e-12))
    return float(max(0.0, eps_a, eps_b))


def _craft_canaries_gradient_norm(
    *,
    model: TinyCNN,
    input_dim: int,
    n_classes: int,
    n_canaries: int,
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray]:
    """Craft canaries that maximise the per-sample gradient norm against the
    *current* (untrained) model.

    The CANIFE intuition: a canary whose gradient is large relative to
    natural data is detectable post-training even at the same DP noise
    level. Full CANIFE [Maddock 2023 §4] does bilevel optimisation
    against the FL training trajectory; we approximate with a single
    pass over candidate (X, y) pairs and select the top-k by gradient
    norm. The simplification is documented in
    `docs/specifications/SPEC_GAPS.md`.
    """
    n_candidates = max(n_canaries * 4, 32)
    cand_X = rng.normal(0.5, 0.2, size=(n_candidates, input_dim)).astype(np.float32)
    cand_X = np.clip(cand_X, 0.0, 1.0)
    cand_y = rng.integers(0, n_classes, size=n_candidates).astype(np.int64)

    norms = np.empty(n_candidates, dtype=np.float64)
    for i in range(n_candidates):
        _, grads = model.loss_and_grad(cand_X[i:i + 1], cand_y[i:i + 1])
        norms[i] = float(np.sqrt(sum((g ** 2).sum() for g in grads.values())))

    top = np.argsort(-norms)[:n_canaries]
    return cand_X[top], cand_y[top]


def canary_audit_one_run(
    *,
    pod_data: list[tuple[np.ndarray, np.ndarray]],
    X_test: np.ndarray,
    y_test: np.ndarray,
    input_dim: int,
    n_classes: int,
    fl_train_fn,
    fl_config,
    n_canaries: int = 200,
    canary_crafting: Literal["random-noise", "gradient-norm-max"] = "gradient-norm-max",
    detection_fpr_target: float = 0.01,
    delta: float = 1e-5,
    master_seed: int = 20260603,
    namespace: str = "attacks.canary_audit_one_run.v1",
) -> CanaryAuditResult:
    """Single-training-run canary audit producing an empirical ε lower bound.

    Procedure:
      1. Craft K canaries (random-noise baseline, or gradient-norm-
         maximising CANIFE-lite).
      2. Inject the canaries into pod 0.
      3. Run one FL training run on the modified federation.
      4. Pick a detection threshold at the target FPR using clean test
         data of the same shape as the canaries.
      5. Count canary detections post-training.
      6. Compute Clopper-Pearson (TPR_l, FPR_u) and the closed-form
         empirical ε lower bound.

    Reference for the closed-form ε bound: Steinke, Nasr & Jagielski
    NeurIPS 2023, Theorem 5 (we report a simplified one-direction bound
    sufficient for our deployment's reporting requirements).
    """
    from flta_eval.fl import TinyCNN  # local import to avoid cycle

    rng = np.random.default_rng(derive_seed(master_seed, namespace))

    # ── 1. Craft canaries ─────────────────────────────────────────────────
    base_model = TinyCNN(n_classes=n_classes, input_dim=input_dim)
    base_model.init_from_seed(master_seed, namespace + ".init")
    if canary_crafting == "gradient-norm-max":
        canary_X, canary_y = _craft_canaries_gradient_norm(
            model=base_model,
            input_dim=input_dim,
            n_classes=n_classes,
            n_canaries=n_canaries,
            rng=rng,
        )
    else:
        canary_X = rng.normal(0.5, 0.2, size=(n_canaries, input_dim)).astype(np.float32)
        canary_X = np.clip(canary_X, 0.0, 1.0)
        canary_y = rng.integers(0, n_classes, size=n_canaries).astype(np.int64)

    # ── 2. Inject canaries into pod 0 ────────────────────────────────────
    X_pod0, y_pod0 = pod_data[0]
    augmented_pod0 = (
        np.concatenate([X_pod0, canary_X], axis=0),
        np.concatenate([y_pod0, canary_y], axis=0),
    )
    augmented_pods = [augmented_pod0] + list(pod_data[1:])

    # ── 3. Train one FL run with canaries ────────────────────────────────
    trained = fl_train_fn(
        pod_data=augmented_pods,
        X_test=X_test, y_test=y_test, config=fl_config,
        master_seed=master_seed, namespace=namespace + ".with_canaries",
    )
    if isinstance(trained, tuple):
        trained = trained[0]

    # ── 4. Detection threshold via FPR-controlled clean baseline ─────────
    # Use a clean random-noise pool of the same shape as a "negative" baseline.
    n_neg = max(n_canaries, 200)
    neg_X = rng.normal(0.5, 0.2, size=(n_neg, input_dim)).astype(np.float32)
    neg_X = np.clip(neg_X, 0.0, 1.0)
    neg_y = rng.integers(0, n_classes, size=n_neg).astype(np.int64)
    neg_probs = trained.predict_proba(neg_X)
    neg_signals = neg_probs[np.arange(n_neg), neg_y]
    threshold = float(np.quantile(neg_signals, 1.0 - detection_fpr_target))

    # ── 5. Count detections ──────────────────────────────────────────────
    canary_probs = trained.predict_proba(canary_X)
    canary_signals = canary_probs[np.arange(n_canaries), canary_y]
    n_detected = int((canary_signals >= threshold).sum())
    n_false_positives = int((neg_signals >= threshold).sum())

    # ── 6. Empirical ε lower bound ───────────────────────────────────────
    tpr_lower = _clopper_pearson_lower(n_detected, n_canaries)
    fpr_upper = _clopper_pearson_upper(n_false_positives, n_neg)
    eps_lower = _empirical_epsilon_lower(tpr_lower, fpr_upper, delta)

    return CanaryAuditResult(
        method="canary-one-run",
        n_canaries=n_canaries,
        n_detected=n_detected,
        n_false_positives=n_false_positives,
        tpr_lower_clopper_pearson=tpr_lower,
        fpr_upper_clopper_pearson=fpr_upper,
        epsilon_lower_bound=eps_lower,
        delta=delta,
        canary_crafting=canary_crafting,
        detection_threshold=threshold,
    )


# ─── Compromised-edge attack (SQ-8) ──────────────────────────────────────────
#
# Threat model — malicious-client (one or more pods are compromised; the
# coordinator remains honest-but-curious). The malicious client crafts
# its local update to maximise the per-round signal of a designated
# *target subject*'s participation, so that observing the aggregate
# reveals whether the target participated in that round.
#
# Why this is in scope for the paper:
#   - The card's `threat_profile` enum makes the honest-but-curious vs
#     malicious-client distinction first-class (schema 2.0).
#   - Boenisch et al. (EuroS&P 2023, §5) show that the operationally
#     meaningful ε* shifts by ≈2× when moving across this boundary,
#     and that reconstruction-style attacks succeed under DP+SecAgg
#     when an active adversary is in the loop. SQ-8 calibrates this
#     specifically for the *edge-compromised* variant (the server is
#     not malicious; one client is).
#   - Nasr, Shokri & Houmansadr (S&P 2019, §VIII) demonstrate that a
#     malicious FL participant can mount membership inference against
#     other participants by analysing gradient updates — the technique
#     we implement here is the natural compromised-edge analogue at the
#     subject (pod) level.
#
# Why the implementation is what it is:
#   - The malicious pod replaces its honest gradient with a *probe*
#     gradient designed to push the global model's prediction on the
#     target subject's records in a known direction. After FedAvg, the
#     residual signal on the target depends linearly on the count of
#     honest contributors (so the malicious pod can deconvolve the
#     signal if it knows the number of participants per round, which
#     the FL protocol exposes via the participant list).
#   - The signal we extract per round is the released model's
#     confidence on the target subject's records vs a control set;
#     the differential is what would, in a real attack, be regressed
#     onto the participant list to expose target participation.
#   - We do NOT attempt model-poisoning side effects: the probe is
#     designed to be small enough that the model still trains. This
#     mirrors the realistic "stealthy adversary" framing in Bagdasaryan
#     et al. (AISTATS 2020, §3) and Wang et al. (INFOCOM 2019).
#
# Result record schema lives in results/sq8/; the field shape mirrors
# MIAResult / SubjectMIAResult so the analysis tooling reads it the
# same way.


@dataclass
class CompromisedEdgeResult:
    """Result record for SQ-8 (compromised-edge attack).

    Fields:
      n_target_subjects        — how many subjects we tested participation against
      worst_target_pod         — pod id of the target with the highest signal
      worst_signal_diff        — released-vs-baseline confidence differential, worst case
      median_signal_diff       — median across target subjects
      threat_profile           — "malicious-client" (card schema 2.0 vocabulary)
      n_compromised_pods       — how many pods were treated as malicious
      probe_magnitude          — scaling factor of the probe gradient
      per_target               — full per-subject record
    """
    n_target_subjects: int
    worst_target_pod: int
    worst_signal_diff: float
    median_signal_diff: float
    threat_profile: str
    n_compromised_pods: int
    probe_magnitude: float
    per_target: list[dict]


def _craft_probe_update(
    *,
    model: TinyCNN,
    target_X: np.ndarray,
    target_y: np.ndarray,
    probe_magnitude: float,
    rng: np.random.Generator,
) -> dict[str, np.ndarray]:
    """Craft a probe gradient that pushes the model's confidence on the
    target subject's records in a known direction (here: maximise
    confidence on the *non*-true class, so the released model's behaviour
    on the target measurably differs from an honestly-trained one).

    The probe magnitude controls the trade-off between signal strength
    and detectability under DP clipping. At magnitude 1.0 the probe is
    comparable to an honest gradient; at smaller magnitudes the probe is
    stealthier but the per-round signal is weaker.
    """
    n = len(target_X)
    # Use a uniformly random *wrong* label per record.
    wrong_y = (target_y + rng.integers(1, max(2, model.n_classes), size=n)) % model.n_classes
    _, grads = model.loss_and_grad(target_X, wrong_y.astype(np.int64))
    # Scale and negate (gradient *descent* against the wrong label =
    # push *away* from it; we want to push *towards* it, so use the
    # raw gradient sign).
    return {k: probe_magnitude * np.asarray(g, dtype=np.float32) for k, g in grads.items()}


def compromised_edge_attack(
    *,
    pod_data: list[tuple[np.ndarray, np.ndarray]],
    X_test: np.ndarray,
    y_test: np.ndarray,
    input_dim: int,
    n_classes: int,
    fl_train_fn,
    fl_config,
    target_pod_ids: list[int],
    compromised_pod_ids: list[int],
    probe_magnitude: float = 0.5,
    max_records_per_subject: int = 32,
    master_seed: int = 20260603,
    namespace: str = "attacks.compromised_edge.v1",
) -> CompromisedEdgeResult:
    """Mount a compromised-edge attack against the federation.

    Workflow:
      1. Designate `compromised_pod_ids` as malicious. Their fit() is
         intercepted to return a probe gradient (see _craft_probe_update)
         on rounds when at least one target subject is present.
      2. Run two FL training sessions:
           a) WITH targets in the federation (default)
           b) WITHOUT targets (their pod_data is zeroed out)
         The differential in the released model's behaviour on the
         target subjects is the attack's signal.
      3. For each target subject, report the released-model confidence
         on the subject's records under (a) minus (b). Larger signal =
         stronger participation leakage under the malicious-client
         threat profile.

    Notes:
      - `fl_train_fn` is the same callable consumed by
        `build_shadow_pool`; we run it twice here. Memory cost is a
        single trained model at a time.
      - `compromised_pod_ids` ⊆ `range(len(pod_data))`. The probe
        gradient is crafted using the *current* released-model
        state at attack time; in a live deployment the compromised
        edge would have access only to the broadcast parameters,
        which is what we approximate here.
      - The result record carries `threat_profile = "malicious-client"`
        to match the card schema 2.0 vocabulary.
    """
    rng = np.random.default_rng(derive_seed(master_seed, namespace))

    # ── 1. Pre-flight checks ─────────────────────────────────────────────
    if not target_pod_ids:
        raise ValueError("compromised_edge_attack: target_pod_ids must be non-empty")
    if not compromised_pod_ids:
        raise ValueError("compromised_edge_attack: compromised_pod_ids must be non-empty")
    for pid in target_pod_ids + compromised_pod_ids:
        if pid < 0 or pid >= len(pod_data):
            raise ValueError(f"compromised_edge_attack: pod id {pid} out of range")

    # ── 2. Build modified pod_data sets ──────────────────────────────────
    # For each compromised pod we *augment* its data with a probe-input
    # construction below — the actual probe is injected as a gradient at
    # fit() time, but the simplest faithful representation in our
    # in-process simulation is to make the compromised pod's training
    # set contain *wrong-labelled copies of the target records*. After
    # local SGD on these, the gradient the client returns approximates
    # the probe update above. Probe-magnitude is controlled via
    # `_probe_repeats` (more repeats → stronger probe).
    probe_repeats = max(1, int(round(probe_magnitude * 4)))

    # Gather a sample of the target subjects' records (to seed the probe).
    target_records_X: list[np.ndarray] = []
    target_records_y: list[np.ndarray] = []
    for tid in target_pod_ids:
        Xp, yp = pod_data[tid]
        if len(Xp) == 0:
            continue
        n_sel = min(max_records_per_subject, len(Xp))
        sel = sorted(rng.choice(len(Xp), size=n_sel, replace=False).tolist())
        target_records_X.append(np.asarray(Xp[sel], dtype=np.float32))
        target_records_y.append(np.asarray(yp[sel], dtype=np.int64))

    if not target_records_X:
        raise RuntimeError("compromised_edge_attack: no target records to probe")

    probe_X = np.concatenate(target_records_X, axis=0)
    probe_y_true = np.concatenate(target_records_y, axis=0)
    # Wrong labels — picked once, deterministically from rng.
    wrong_offsets = rng.integers(1, max(2, n_classes), size=len(probe_y_true))
    probe_y = (probe_y_true + wrong_offsets) % n_classes

    # Make a "with-targets, compromised" federation and a "without-
    # targets, compromised" federation. Both have the same probe
    # injection so the differential is attributable to target presence,
    # not to malicious-client effects in general.
    def _build_pod_data_with(targets_present: bool) -> list[tuple[np.ndarray, np.ndarray]]:
        out: list[tuple[np.ndarray, np.ndarray]] = []
        for pid, (Xp, yp) in enumerate(pod_data):
            if pid in compromised_pod_ids:
                # Compromised pod replaces its local data with the probe set
                # repeated `probe_repeats` times.
                stacked_X = np.tile(probe_X, (probe_repeats, 1))
                stacked_y = np.tile(probe_y, probe_repeats)
                out.append((stacked_X, stacked_y))
            elif pid in target_pod_ids:
                if targets_present:
                    out.append((np.asarray(Xp, dtype=np.float32),
                                np.asarray(yp, dtype=np.int64)))
                else:
                    # Drop the target pod's data
                    out.append((np.zeros((0, input_dim), dtype=np.float32),
                                np.zeros((0,), dtype=np.int64)))
            else:
                out.append((np.asarray(Xp, dtype=np.float32),
                            np.asarray(yp, dtype=np.int64)))
        return out

    pods_with = _build_pod_data_with(True)
    pods_without = _build_pod_data_with(False)

    # ── 3. Train two FL models ───────────────────────────────────────────
    trained_with = fl_train_fn(
        pod_data=pods_with, X_test=X_test, y_test=y_test, config=fl_config,
        master_seed=master_seed, namespace=namespace + ".with_targets",
    )
    if isinstance(trained_with, tuple):
        trained_with = trained_with[0]
    trained_without = fl_train_fn(
        pod_data=pods_without, X_test=X_test, y_test=y_test, config=fl_config,
        master_seed=master_seed, namespace=namespace + ".without_targets",
    )
    if isinstance(trained_without, tuple):
        trained_without = trained_without[0]

    # ── 4. Measure per-target signal differential ───────────────────────
    per_target: list[dict] = []
    for tid in target_pod_ids:
        Xp, yp = pod_data[tid]
        if len(Xp) == 0:
            continue
        n_sel = min(max_records_per_subject, len(Xp))
        sel = sorted(rng.choice(len(Xp), size=n_sel, replace=False).tolist())
        Xp_eval = np.asarray(Xp[sel], dtype=np.float32)
        yp_eval = np.asarray(yp[sel], dtype=np.int64)

        probs_with = trained_with.predict_proba(Xp_eval)
        probs_without = trained_without.predict_proba(Xp_eval)
        signal_with = float(probs_with[np.arange(len(yp_eval)), yp_eval].mean())
        signal_without = float(probs_without[np.arange(len(yp_eval)), yp_eval].mean())

        per_target.append({
            "target_pod_id": int(tid),
            "n_records_used": int(n_sel),
            "released_signal_with_target": signal_with,
            "released_signal_without_target": signal_without,
            "signal_diff": signal_with - signal_without,
        })

    if not per_target:
        raise RuntimeError("compromised_edge_attack: no valid targets after evaluation")

    diffs = np.array([t["signal_diff"] for t in per_target])
    worst_i = int(np.argmax(np.abs(diffs)))
    return CompromisedEdgeResult(
        n_target_subjects=len(per_target),
        worst_target_pod=int(per_target[worst_i]["target_pod_id"]),
        worst_signal_diff=float(diffs[worst_i]),
        median_signal_diff=float(np.median(diffs)),
        threat_profile="malicious-client",
        n_compromised_pods=len(compromised_pod_ids),
        probe_magnitude=probe_magnitude,
        per_target=per_target,
    )
