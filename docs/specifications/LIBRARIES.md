# LIBRARIES — design rationale per dependency

A specification document for the third-party libraries this artefact depends on. Each entry records: why this library was chosen, what it does in our harness, the academic anchor that justifies the choice, and what we would lose by replacing it.

A reviewer reading the paper's §IV.A (deployment) should be able to look up any library named in the body and find here exactly why it was selected and what it contributes to the empirical claims.

---

## Federated learning substrate

### Flower

- **Version pin**: 1.10+ (current: 1.10.x).
- **What it does in our harness**: The FL substrate. Coordinates clients, runs FedAvg, handles round timing, and uses the `Mod` interface for Opacus DP-SGD integration. Used by `flta_eval/fl.py` via `flwr.simulation` for fast deterministic local runs and via `flwr.client.start_client` / `flwr.server.start_server` for the cross-IdP Solid federation experiment.
- **Why chosen**: Flower is the canonical FL research framework with the most active deployment-pattern coverage in 2025–2026. It is the framework used in the published Flower-vs-FLARE-vs-Substra medical-imaging benchmark [Gupta et al., arXiv:2511.00037 (2025) §4], which anchors our numbers to the current FL benchmarking conversation rather than asking reviewers to trust a bespoke implementation.
- **Academic anchors**:
  - **Beutel et al., "Flower: A Friendly Federated Learning Research Framework," arXiv:2007.14390 (2020)** — canonical Flower citation. Establishes the framework's design goals (language- and ML-framework-agnostic, lightweight, prototype-friendly).
  - **Gupta et al., "Benchmarking Federated Learning Frameworks for Medical Imaging Deployment," arXiv:2511.00037 (2025) §4** — head-to-head on PathMNIST showing Flower is appropriate for medical-imaging research deployments at our scale.
  - **Roth et al., "Supercharging Federated Learning with Flower and NVIDIA FLARE," arXiv:2407.00031 (2024)** — interoperability bridge between research-grade Flower and production-grade FLARE.
- **What we would lose by replacing**: (a) the published-comparison anchor to medical-imaging FL benchmarking; (b) the `ClientApp` abstraction that decouples transport from training and lets us swap a CPU backend for an MPS/GPU backend without rewriting orchestration; (c) interoperability with future FLARE-pinned deployments without re-implementing the FL loop.

---

## Differential privacy

### Opacus

- **Version pin**: 1.5+.
- **What it does in our harness**: DP-SGD clipping and noise injection per-client during Tier B FL training. Integrated with Flower via the `Mod` interface. Used by `flta_eval/fl_torch.py`.
- **Why chosen**: Opacus is the production-grade DP-SGD implementation that Flower's Mod interface natively supports. The Flower + Opacus path is the documented combination in Flower's official examples and in the medical-imaging benchmarking literature.
- **Academic anchors**:
  - **Yousefpour et al., "Opacus: User-Friendly Differential Privacy Library in PyTorch," arXiv:2109.12298 (2021)** — canonical Opacus citation.
  - **The Flower + Opacus integration is documented at flower.ai/docs/framework/how-to-use-differential-privacy** (latest accessed at submission).
- **What we would lose by replacing**: hand-rolling DP-SGD reopens the per-paper risk that someone discovers a clipping or noise-budgeting bug we had not caught. Opacus has been independently audited and is the SOTA implementation reference; using it eliminates a class of attack-surface bugs by construction.

### dp_accounting (Google's library)

- **What it does**: Provides the PRV accountant [Gopi, Lee, Wutschitz, NeurIPS 2021] used alongside the RDP envelope [Mironov, CSF 2017] for the `risk_calibration.accountant` block on the card.
- **Why both accountants**: Reporting both surfaces the gap between the looser RDP bound (ε≈44.6 on our worked example) and the tighter PRV bound (ε≈24.9) — same configuration, different ε values, both correct, both important for the operational interpretation. Cited explicitly in the paper §III.
- **Academic anchors**:
  - **Mironov, "Rényi Differential Privacy," IEEE CSF (2017)** — RDP foundation.
  - **Gopi, Lee, Wutschitz, "Numerical Composition of DP," NeurIPS (2021)** — PRV accountant.

---

## Empirical privacy auditing

### Custom shadow-pool LiRA / RMIA / subject-MIA / canary-audit harness (in-tree)

- **What it does in our harness**: The attack stack — `flta_eval/attacks.py` contains LiRA [Carlini et al. S&P 2022], RMIA [Zarifzadeh et al. ICML 2024], subject-MIA [Suri et al. PoPETs 2023], gradient-inversion [Geiping et al. NeurIPS 2020 cosine variant], and canary auditing (one-run [Steinke, Nasr, Jagielski NeurIPS 2023] with CANIFE-crafted canaries [Maddock et al. ICLR 2023]). Bootstrap CIs and Clopper-Pearson bounds applied per-target and per-class.
- **Why kept custom rather than offloaded to a library**: There is no published library that ships LiRA, RMIA, subject-MIA, and canary-audit together in a single shadow-pool harness with consistent CIs. Each attack has reference implementations from its original authors; combining them into a coherent calibration record requires the harness anyway. Flower does not ship MIA evaluation; neither does Opacus. We build this regardless of upstream library choice.
- **Academic anchors per attack**:
  - **LiRA**: Carlini, Chien, Nasr, Song, Terzis, Tramèr, "Membership Inference Attacks From First Principles," IEEE S&P (2022) §3 — per-target Gaussian likelihood-ratio attack at low FPR.
  - **RMIA**: Zarifzadeh, Liu, Shokri, "Low-Cost High-Power Membership Inference Attacks (RMIA)," ICML (2024) — reference-based attack tighter at small shadow budgets.
  - **Subject-MIA**: Suri, Kaushik et al., "Subject Membership Inference Attacks in Federated Learning," PoPETs (2023) §3.
  - **Gradient inversion**: Geiping, Bauermeister, Dröge, Moeller, "Inverting Gradients: How easy is it to break privacy in federated learning?," NeurIPS (2020) §3.1 — cosine-similarity reconstruction.
  - **Canary audit (one-run)**: Steinke, Nasr, Jagielski, "Privacy Auditing with One (1) Training Run," NeurIPS Outstanding Paper (2023).
  - **CANIFE canaries**: Maddock, Sablayrolles, Stock, "CANIFE: Crafting Canaries for Empirical Privacy Measurement in Federated Learning," ICLR (2023) §4.

---

## Solid pod federation

### Community Solid Server (CSS)

- **Version pin**: 7.x.
- **What it does in our harness**: Solid pod hosting. Each CSS instance hosts a subset of the patient pods; the cross-IdP federation experiment runs 1, 2, or 3 CSS instances. WebID-OIDC authentication, WAC/ACP access control, per-pod resource provisioning.
- **Why chosen**: CSS is the reference implementation of the Solid protocol; it is the canonical local-development substrate cited in the Solid Project documentation. No other Solid implementation is at comparable maturity for development workloads.
- **Academic anchors**:
  - **Sambra et al., "Solid: a platform for decentralized social applications based on linked data," MIT/W3C tech report (2016)** — canonical Solid reference.
  - **Verborgh et al., Community Solid Server (2020–)** — reference implementation.
  - **Esposito et al., "The Implementation of Federated Digital Identifiers in Health Care: Rapid Review," JMIR Medical Informatics (2024)** — establishes federated digital identifiers (and by extension multi-pod federations) as a legitimate research direction in healthcare deployments.

### Docker Compose

- **What it does**: Orchestrates 1, 2, or 3 CSS instances + IdP services for the SQ-2 cross-IdP federation experiment. See `solid_deploy/docker-compose.yml`.
- **Why chosen**: Standard. No alternative considered.

---

## TEE substrate

### AWS Nitro Enclaves

- **What it does in our harness**: Cloud-TEE substrate for the SQ-6 TEE ablation. The aggregator runs inside a Nitro Enclave; per-round attestation documents are written to `results/sq6/`.
- **Why cloud-TEE rather than hardware-TEE**: Hardware-TEE (Intel SGX, ARM TrustZone) is not feasible at the scale the experiment needs; we acknowledge this honestly and confine the TEE claim to cloud-TEE evidence properties. The cloud-TEE limitations are articulated in `docs/TEE_ABLATION.md` and in paper §VI.
- **Academic anchors**:
  - **Casella, "A performance analysis of VM-based Trusted Execution Environments for Confidential Federated Learning," arXiv:2501.11558 (2025) §4** — VM-TEE overhead bounded at ≤1.5× across three DL models on three datasets; supports our overhead expectations.
  - **Guo, Vaswani, Paverd, Pietzuch, "VerifiableFL," arXiv:2412.10537 (2024) §3** — attested data-flow graphs in FL using exclaves; the closest prior art on attestation-as-evidence.
  - **Trail of Bits, "A few notes on AWS Nitro Enclaves" (2024)** — practical walkthrough of Nitro attestation document structure; cited as the practical reference for what Nitro attestation establishes vs what reviewers may assume.
  - **Li, Hei Li et al., "tee.fail: A DDR5 row-buffer timing side-channel on TEEs" (2024) §3** — physical-layer side channels affecting SGX/TDX/SEV-SNP; cited to acknowledge that VM-TEEs do not protect against all attack classes.
  - **Mo et al., "OLIVE: Oblivious Federated Learning on Trusted Execution Environment against the risk of sparsification," VLDB (2023)** — closest healthcare-FL-with-TEE prior work.

---

## Visualisation

### Streamlit (or equivalent) for the cross-IdP dashboard

- **What it does**: Hosts the interactive dashboard in `solid_deploy/dashboard/`. Step-by-step FL round visualisation across 1/2/3 CSS instances; live variable manipulation (σ, clip-norm, T, threat profile); ties to the live CSS instances and the in-tree result records.
- **Why chosen** *(decision pending — see DASHBOARD_DESIGN.md when finalised)*: Streamlit's strengths are rapid prototyping and tight integration with Python data-science backends. The dashboard is a teaching artefact, not a production application, so Streamlit's deployment limits do not bite. The alternative is FastAPI + a thin JS frontend; this is more flexible but slower to build. We default to Streamlit unless the live-instance integration forces FastAPI.
- **Academic anchors**: None — Streamlit is implementation choice, not a research-relevant dependency.

---

## Audit-trail and reproducibility

### Custom audit-trail discipline (in-tree)

- **What it does**: `flta_eval/audit.py` — deterministic seed derivation (blake2b namespace hash), config hashing (SHA-256 over canonical JSON), git-commit tracking, timestamp recording. Every result record carries these five fields.
- **Why kept custom**: This is small and load-bearing. No third-party library does this in the shape we need. The five-field record is what makes the `evidence_class: reproducible-record` claim defensible — a reviewer can recompute any number on the card from the record alone.
- **Academic anchors**: lineage of FactSheets [Hind et al. IBM JRD 2019] and the in-toto attestation framework [used in IBM Atlas 2025] — both establish the "evidence is what the auditor needs, not policy text" principle the audit trail instantiates.

---

## Reference list (libraries side)

A consolidated reference list of all libraries and the academic anchors for their use, intended for cross-checking against the paper's bibliography:

| Library | Anchor | Reference |
|---|---|---|
| Flower | Canonical | Beutel et al., arXiv:2007.14390 (2020) |
| Flower (medical) | Benchmark | Gupta et al., arXiv:2511.00037 (2025) §4 |
| Flower + FLARE | Interop | Roth et al., arXiv:2407.00031 (2024) |
| Opacus | Canonical | Yousefpour et al., arXiv:2109.12298 (2021) |
| dp_accounting (PRV) | Canonical | Gopi et al., NeurIPS (2021) |
| RDP | Canonical | Mironov, IEEE CSF (2017) |
| LiRA | Canonical | Carlini et al., IEEE S&P (2022) §3 |
| RMIA | Canonical | Zarifzadeh et al., ICML (2024) |
| Subject-MIA | Canonical | Suri et al., PoPETs (2023) §3 |
| Gradient inversion | Canonical | Geiping et al., NeurIPS (2020) §3.1 |
| One-run canary audit | Canonical | Steinke, Nasr, Jagielski, NeurIPS Outstanding (2023) |
| CANIFE | Canonical | Maddock et al., ICLR (2023) §4 |
| Solid | Canonical | Sambra et al., MIT/W3C (2016) |
| CSS | Canonical | Verborgh et al., CSS (2020–) |
| Federated identity in healthcare | Anchor | Esposito et al., JMIR Med Inf (2024) |
| AWS Nitro Enclaves | Performance anchor | Casella, arXiv:2501.11558 (2025) §4 |
| VerifiableFL | Closest TEE-FL attestation prior art | Guo et al., arXiv:2412.10537 (2024) §3 |
| Nitro attestation practical limits | Practical reference | Trail of Bits (2024) |
| TEE side-channel acknowledgement | Limitation | tee.fail (2024) §3 |
| Healthcare-FL TEE precedent | Anchor | Mo et al., OLIVE, VLDB (2023) |

---

*Last updated: 2026-06-03. Update when adding a library, removing a library, or changing version pins. The paper's §IV.A imports from this document; do not let the paper diverge from this list.*
