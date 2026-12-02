# Stepwise privacy cards for federated learning

Companion artefact to the CPSIoTSec 2026 submission *Beyond scalar epsilon: stepwise privacy cards for medical-CPS federated learning*. An end-to-end, reproducible evaluation harness built on **Flower + Opacus + PyTorch**. A single substrate, configured at paper scale; everything in the paper is directly reproducible by re-running the harness on the same configuration. The harness runs on the **MedMNIST v2 BloodMNIST** benchmark, federated across 500 simulated patients distributed across 1–5 Community Solid Server instances (1/2/3 reported in the paper; up to 5 supported by the dashboard), and exercises five FL-native attack evaluations (per-record LiRA + RMIA, subject-MIA, gradient inversion, one-run canary audit with CANIFE-crafted canaries, and a compromised-edge attack adapted from Boenisch EuroS&P 2023), a TEE ablation (AWS Nitro Enclaves vs no-TEE baseline), a device-heterogeneity simulation, a deterministic rule engine, and a 16-chain composability battery cross-checked against hand-authored expectations.

This repo is the **instance** (C3 in the paper's contribution chain) complementing the **framework** (C2) in the parent [Privacy Explorer / YAPS](https://github.com/j0hn-s/privacy-explorer) project. See `yaps/FRAMEWORK_VS_INSTANCE.md` in that repo for the explicit distinction.

The card validates against YAPS **schema 2.0**. See `yaps/MIGRATION_NOTES.md` for the schema diff and the academic anchors that motivate each new field.

---

## Repository layout

Committed files are shown in plain text; generated or local-only files are noted with `[GITIGNORED]`. The structure mirrors what `ls` shows in the repo root.

```
stepwise-privacy-cards/
│
├── README.md                       This file
├── LICENSE
├── CITATION.cff
├── Makefile                        Tier A: prepare / eval / multi-seed; Tier B: install-sota / sota
├── pyproject.toml
├── requirements.txt
├── .gitignore                      Marks all generated artefacts + local-only files
│
├── flta_eval/                      The harness package
│   ├── datasets.py                 BloodMNIST loader + Dirichlet(α=0.5) partition
│   ├── fl.py                       FL substrate: Flower + Opacus + PyTorch CNN
│   ├── attacks.py                  Shadow-pool LiRA, RMIA, subject-MIA, gradient inversion,
│   │                               one-run + CANIFE canary audit, compromised-edge attack
│   ├── audit.py                    Deterministic seed derivation + config hashing + 5-field record
│   ├── pods.py                     Pod generator — 500-patient federation
│   ├── rules.py                    In-tree rule-engine evaluator (validates schema 2.0 cards)
│   ├── chains.py                   16-chain composability battery generator
│   ├── tee/                        TEE ablation: Nitro Enclave entrypoint + attestation verify
│   └── evidence/                   JWS signing + coordinator-side hash-chain (W6)
│
├── notebooks/                      Walkthrough + per-SQ inspection notebooks
│   ├── 00_walkthrough.ipynb
│   ├── sq1-calibration/            01–05: per-record MIA, gradient inversion, canary audit,
│   │                                      shadow-pool calibration, subject-MIA
│   ├── sq2-metadata/               Per-subject fidelity across 1/2/3 CSS instance counts
│   ├── sq3-composability/          16-chain rule battery
│   ├── sq5-comparison/             Multi-seed scalar-vs-stepwise ordering
│   ├── sq6-tee-ablation/           TEE on/off comparison
│   ├── sq7-device-het/             Device-heterogeneity outcomes
│   └── sq8-compromised-edge/       Boenisch-variant attack against the federation
│
├── card/
│   ├── example_chain.json          The worked privacy card (schema 2.0)
│   ├── battery_expected.json       Hand-authored expected rule firings (SQ-3 ground truth)
│   └── chains/                     [GITIGNORED] 16 generated chains, built by prepare.py
│
├── scripts/
│   ├── prepare.py                  One-shot generator: BloodMNIST + partition + pods + battery
│   ├── compare_accountants.py      RDP envelope vs PRV side-by-side
│   └── multi_seed_sq5.py           Multi-seed ordering-stability runner
│
├── solid_deploy/                   Solid pod federation
│   ├── README.md
│   ├── docker-compose.yml          1, 2, or 3 CSS instances + IdPs
│   ├── populate.py                 500-patient pod provisioning
│   └── dashboard/                  Interactive cross-IdP federation dashboard (W3)
│
├── docs/
│   ├── METHODOLOGY.md              Two-tier evaluation methodology; variable-definition table
│   ├── SCHEMAS.md                  Pod resource classes + result-record format
│   ├── THREAT_MODEL.md             Threat profiles in scope and out of scope
│   ├── EVIDENCE_LIMITS.md          Tamper-evidence discussion (Naman Goel's concern)
│   ├── TEE_ABLATION.md             SQ-6 design + cloud-TEE limits discussion
│   ├── DEVICE_HETEROGENEITY.md     SQ-7 design + rationale per device class
│   ├── ENVIRONMENT.md              Setup, dependencies, mock vs real
│   ├── PRIVACY_EXPLORER_MAP.md     Per-module mapping into the parent Privacy Explorer repo
│   ├── SOTA_SCAN.md                [GITIGNORED] Working research scan, local-only
│   └── specifications/             Supplementary specifications
│       ├── LIBRARIES.md            Rationale + academic anchor per third-party dependency
│       └── FL_PROTOCOL.md          FL training protocol the card commits to (forthcoming)
│
├── data/                           [GITIGNORED] Generated by prepare.py
├── pods/                           [GITIGNORED] Generated by prepare.py
├── results/                        [GITIGNORED] Generated by notebooks/scripts
│   ├── sq1/                            Per-record MIA, gradient inversion, canary audit
│   ├── sq1_subject/                    Subject-MIA
│   ├── sq2/                            Per-subject fidelity across 1/2/3 CSS instances
│   ├── sq3/                            16-chain composability battery
│   ├── sq5/                            Multi-seed scalar-vs-stepwise ordering
│   ├── sq6/                            TEE ablation (attestation receipts + outcomes)
│   ├── sq7/                            Device-heterogeneity
│   ├── sq8/                            Compromised-edge attack
│   ├── hashchain/                      Coordinator-side hash-chain commitments per round
│   └── accountant_comparison.json      RDP vs PRV side-by-side
│
└── paper/                          [GITIGNORED] Manuscript iterated locally; not pushed
    └── (drafts, figures, LaTeX/Word artefacts)
└── BLOG_DRAFT.md                   [GITIGNORED] Plain-language summary draft
```

**What is committed vs generated:**

| Committed | Gitignored (generated or local-only) |
|---|---|
| `flta_eval/`, `notebooks/`, `scripts/`, `solid_deploy/` (code) | `data/`, `pods/`, `card/chains/`, `card/battery_manifest.json`, `results/sq*/`, `solid_deploy/css-data/` |
| `card/example_chain.json`, `card/battery_expected.json` (hand-authored) | `paper/*`, `BLOG_DRAFT.md` |
| `docs/` (specifications and methodology), `docs/specifications/` | `docs/SOTA_SCAN.md` (working research notes) |
| `Makefile`, `pyproject.toml`, `requirements.txt`, `README.md`, `LICENSE`, `CITATION.cff`, `.gitignore` | `.venv/`, `__pycache__/`, `*.egg-info/`, `.ipynb_checkpoints/`, OS scratch |

---

## Running the evaluation locally

The evaluation runs offline after a single dataset fetch (BloodMNIST is ~35 MB; cached on first use).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e .                    # Tier A core
python scripts/prepare.py           # BloodMNIST + partition + pods + battery
make eval                           # ~5 min at tutorial scale; runs Tier A notebooks (walkthrough + SQ-1a/b/c + SQ-2/3/5)
make install-sota && make sota      # optional: Tier B SOTA-faithful baseline (~10 min on Apple Silicon MPS)
```

`make eval` runs every Tier A notebook end-to-end via `jupyter nbconvert --execute --inplace`. Records are written to `results/sq1/`, `results/sq2/`, `results/sq3/`, `results/sq5/` as JSON, each carrying the five-field audit trail (`harness_commit`, `dataset.sha256`, `config.config_hash_sha256`, `seed_namespace`, `timestamp_utc`). Tier B records additionally include `config.device` and `config.model_class`.

### Step-through in Jupyter Lab

To inspect each notebook rather than batch-run:

```bash
make lab            # opens Jupyter Lab; the notebooks/ tree is in the file browser
```

Recommended order:

1. [`notebooks/00_walkthrough.ipynb`](notebooks/00_walkthrough.ipynb) — orientation; prints the dataset manifest, the example card, the pod federation, the chain battery.
2. [`notebooks/sq1-calibration/01_mia_per_record_sweep.ipynb`](notebooks/sq1-calibration/01_mia_per_record_sweep.ipynb) — SQ-1a per-record MIA against the FL-released model; default meta-classifier **LiRA** (Carlini 2022), with **RMIA-online** (Zarifzadeh 2024) as an ablation.
3. [`notebooks/sq1-calibration/02_gradient_inversion.ipynb`](notebooks/sq1-calibration/02_gradient_inversion.ipynb) — SQ-1b gradient inversion vs σ; default Total-Variation regularisation on, per Geiping 2020 §3.1.
4. [`notebooks/sq1-calibration/03_canary_audit.ipynb`](notebooks/sq1-calibration/03_canary_audit.ipynb) — SQ-1c held-out canary audit; produces an empirical ε lower bound (Jagielski 2020 / Nasr 2023).
5. [`notebooks/sq1-calibration/04_sota_calibration.ipynb`](notebooks/sq1-calibration/04_sota_calibration.ipynb) — **SQ-1d Tier B** SOTA-faithful baseline; CNN target + shadow-target FL parity + LiRA and RMIA-online side-by-side. Requires `make install-sota`.
6. [`notebooks/sq2-metadata/01_per_subject_fidelity.ipynb`](notebooks/sq2-metadata/01_per_subject_fidelity.ipynb) — 200-pod federation × the rule engine.
7. [`notebooks/sq3-composability/01_rule_battery.ipynb`](notebooks/sq3-composability/01_rule_battery.ipynb) — composability rules vs hand-authored expectations.
8. [`notebooks/sq5-comparison/01_scalar_vs_stepwise.ipynb`](notebooks/sq5-comparison/01_scalar_vs_stepwise.ipynb) — the head-to-head: scalar (ε, AUROC) ordering vs empirical worst-record TPR ordering.

### Tutorial scale vs paper scale

Each notebook has a `PAPER_SCALE` flag near the top of its config cell. Default is tutorial scale (small target counts, fewer shadow models, completes in seconds to a few minutes). Set the flag to `True` for the calibrated configuration (60 × 128 for MIA; 20 × 8 σ × 500 iter for gradient inversion) — 1–10 minutes per notebook.

### Tier A vs Tier B

The harness exposes two evaluation paths. **Tier A** ([notebooks/sq1-calibration/01_mia_per_record_sweep.ipynb](notebooks/sq1-calibration/01_mia_per_record_sweep.ipynb)) uses a numpy MLP target with plain-SGD shadows — ~45 s at paper scale on CPU, designed for one-command reproducibility without installing PyTorch. **Tier B** ([notebooks/sq1-calibration/04_sota_calibration.ipynb](notebooks/sq1-calibration/04_sota_calibration.ipynb)) uses a PyTorch CNN target with a 64-shadow pool where each shadow is itself a full FedAvg + DP-SGD federated run (the Carlini shadow-target parity convention), with LiRA and RMIA-online side-by-side and bootstrap CIs and per-class stratification on every TPR estimate — ~3.5 min on Apple Silicon MPS. Install via `pip install -e ".[sota]"` (~2 GB of wheels for torch + opacus; opt-in).

Both tiers write to the same audit-trailed result records under `results/sq1/`; the card's `evidence_ref` field may point at either or both.

### Optional: deploy the pod federation to a real Community Solid Server

```bash
make solid-up         # docker compose up -d  (Community Solid Server on :3000)
make solid-populate   # provisions 200 accounts + pods via WebID-OIDC + WAC
make solid-down       # tear down + remove the volume
```

See [`solid_deploy/README.md`](solid_deploy/README.md). The on-disk evaluation (`make eval`) does not require this — the CSS deployment is the runtime check for the Solid claims in the paper.

---

## What's committed vs generated

The repo commits **the generator, not the generated artefacts**. Everything under `data/`, `pods/`, `card/chains/`, and `results/` is built from a master seed at `prepare` time. This keeps the repo small and makes the audit trail meaningful — re-running `make prepare` on a fresh clone produces bit-for-bit identical files at the same seed.

| Committed | Generated by `make prepare` / `make eval` |
|---|---|
| `flta_eval/` — harness package | `data/bloodmnist.npz` + `data/_manifest.json` |
| `card/example_chain.json` — hand-authored card | `pods/persona_*/` + `pods/_manifest.json` |
| `card/battery_expected.json` — hand-authored expectations | `card/chains/*.json` + `card/battery_manifest.json` |
| `scripts/prepare.py`, `notebooks/`, `solid_deploy/`, docs | `results/sq{1,2,3,5}/*.json` |
| `Makefile`, `pyproject.toml`, `requirements.txt`, `LICENSE`, `CITATION.cff`, `.gitignore` | `.venv/`, `__pycache__/`, `flta_eval.egg-info/`, `.ipynb_checkpoints/` |

See [`.gitignore`](.gitignore) for the exact list.

---

## Working with the companion Privacy Explorer repo

A few documents in this repo reference the parent [Privacy Explorer / YAPS](https://github.com/j0hn-s/privacy-explorer) project — the YAPS schema, the base rule engine, the workshop materials. **The harness is self-contained** (no Python imports from privacy-explorer) — but if you want the relative-path links in [`docs/PRIVACY_EXPLORER_MAP.md`](docs/PRIVACY_EXPLORER_MAP.md) to resolve locally, check out the two repositories as siblings:

```
~/Documents/dev/
├── privacy-explorer/         # parent project (YAPS, workshops, survey paper)
└── stepwise-privacy-cards/   # this repo
```

Otherwise, follow the GitHub links in the docs.

---

## Citation

If you use this work, please cite both [`CITATION.cff`](CITATION.cff) (this repo) and the parent Privacy Explorer repository.
