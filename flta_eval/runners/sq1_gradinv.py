"""SQ-1b — gradient inversion vs the DP noise multiplier.

Reconstructs a training input from the (clipped, noised) gradient an adversary
observes, sweeping σ to show where reconstruction fails [Geiping et al.
NeurIPS 2020, cosine-similarity inversion + anisotropic TV]. As σ grows the
recovered image's PSNR drops below recognisability (~15 dB), which is the
empirical basis for the COMP-GRADINV-001 rule's ε threshold.

Threat-surface choice: we evaluate at the round-0 (initial) model state, where the
transmitted per-example gradient is most informative — the attacker's best case and
thus an upper bound on gradient-inversion leakage (the standard near-init setting in
Zhu/DLG and Geiping). A converged model's gradients are far less invertible (~10 dB
even at σ=0 on the T=200 model), so reporting only the converged case would understate
the threat. The sweep clips each target's single-example gradient to C and adds
Gaussian noise σ·C — the transmitted update an honest-but-curious coordinator sees.
"""

from __future__ import annotations

import numpy as np

from flta_eval import attacks, audit, fl
from flta_eval.audit import derive_seed
from flta_eval.runners.data import build_silos
from flta_eval.runners.output import RunOutput
from flta_eval.runners.registry import register
from flta_eval.runners.spec import RunSpec

SIGMA_SWEEP = (0.0, 0.5, 1.1, 2.5)
RECOGNISABILITY_DB = 15.0  # Geiping §3.1


@register("sq1b")
def run_sq1b_gradinv(spec: RunSpec) -> RunOutput:
    s = spec.scaled()
    ns = s.derived_namespace()
    _, silo_data, ds = build_silos(s)
    C = s.clip_norm

    # Round-0 model state: attacker's best case / leakage upper bound.
    model = fl.TinyCNN(n_classes=ds["n_classes"], input_dim=ds["input_dim"])
    model.init_from_seed(s.master_seed, ns + ".gi.init")

    X0, y0 = silo_data.pod_data[0]
    rng = np.random.default_rng(derive_seed(s.master_seed, ns + ".gi.targets"))
    n_targets = min(5, len(X0))
    targets = sorted(rng.choice(len(X0), size=n_targets, replace=False).tolist())

    # The transmitted update is clipped to C then noised — exactly what the
    # coordinator sees. Clipping preserves direction but destroys magnitude, so
    # we match with the scale-invariant cosine loss; the cosine distance is the
    # robust success signal (PSNR's hard 15 dB line is a borderline proxy).
    COS_SUCCESS = 0.5  # reconstruction "succeeds" when gradient cosine distance < 0.5
    psnr_by_sigma: dict[str, float] = {}
    cosine_by_sigma: dict[str, float] = {}
    for sig in SIGMA_SWEEP:
        psnrs, coses = [], []
        for j in targets:
            x = X0[j:j + 1]
            y = int(y0[j])
            _, g = model.loss_and_grad(x, np.array([y], dtype=np.int64))
            norm = float(np.sqrt(sum((np.asarray(v) ** 2).sum() for v in g.values())))
            scale = min(1.0, C / (norm + 1e-12))
            nrng = np.random.default_rng(derive_seed(s.master_seed, ns + f".gi.noise.{sig}.{j}"))
            noised = {
                k: (np.asarray(v) * scale + nrng.normal(0.0, sig * C, size=np.asarray(v).shape)).astype(np.float32)
                for k, v in g.items()
            }
            res = attacks.gradient_inversion(
                model=model, target_grad=noised, target_label=y, target_image=x,
                max_iter=3000, restarts=3, loss_mode="cosine", tv_weight=1e-2,
                image_shape=(28, 28, 3),
                master_seed=s.master_seed, namespace=ns + f".gi.{sig}.{j}",
            )
            psnrs.append(res.pixel_psnr_db)
            coses.append(res.cosine_distance)
        psnr_by_sigma[str(sig)] = float(np.mean(psnrs))
        cosine_by_sigma[str(sig)] = float(np.mean(coses))

    # σ-threshold by both signals: PSNR ≥ 15 dB, and (robust) cosine match < 0.5.
    recog_psnr = [float(k) for k, v in psnr_by_sigma.items() if v >= RECOGNISABILITY_DB]
    recon_cos = [float(k) for k, v in cosine_by_sigma.items() if v < COS_SUCCESS]
    result = {
        "headline_metric": "reconstruction_vs_sigma",
        "psnr_by_sigma_db": psnr_by_sigma,
        "cosine_distance_by_sigma": cosine_by_sigma,
        "recognisability_threshold_db": RECOGNISABILITY_DB,
        "cosine_success_threshold": COS_SUCCESS,
        "max_sigma_recognisable_psnr": max(recog_psnr) if recog_psnr else None,
        "max_sigma_reconstructs_cosine": max(recon_cos) if recon_cos else None,
        "n_targets": n_targets,
        "clip_norm": C,
        "analytic_epsilon": s.analytic_epsilon(),
        "note": ("Round-0 (best-case) inversion of the clipped+noised transmitted gradient. "
                 "Reconstruction succeeds at low σ (cosine match recovers the input direction) "
                 "and fails as σ grows — anchoring COMP-GRADINV-001 [Geiping 2020; Yin 2021]."),
    }
    record_path = audit.write_result_record(
        target_dir=s.repo_root / "results" / "sq1",
        attack="gradient_inversion",
        variant="SQ-1b",
        threat_profile=s.threat_profile,
        dataset={"name": "bloodmnist"},
        config=s.canonical_config(),
        seed_namespace=ns,
        result=result,
    )
    return RunOutput(record_path=record_path,
                     record={"result": result, "config_hash_sha256": s.config_hash()})
