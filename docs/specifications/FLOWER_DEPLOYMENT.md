# Flower deployment — modes and methodological considerations

A short specification covering the two deployment modes the Flower-based harness uses (`flwr.simulation` and `flwr.client.start_client` / `flwr.server.start_server`), the reasoning for using both, and the methodological caveats a privacy engineer or an experienced Flower or Solid developer would point out.

## 1. The two modes

### 1.1 In-process simulation — `flwr.simulation`

Used by `make eval` and the deterministic reproducibility runs. All FL clients are simulated in a single Python process; client identity is a logical label, not a separate runtime. Strategy callbacks, client sampling, and aggregation all run in the same interpreter as the test harness.

- **Strengths**: deterministic given a seed; fast; easy to debug; bit-for-bit reproducible across runs on the same hardware.
- **Weaknesses**: does not exercise the network path, the OIDC / WebID authentication chain, or per-instance ACL semantics. The cross-IdP federation experiment cannot be run in this mode.

### 1.2 Multi-process / cross-host — `start_client` / `start_server`

Used by the dashboard, SQ-2 cross-IdP federation experiment, and any test that requires real CSS interaction. Each FL client runs in its own process (and, optionally, on its own container or host) and talks to the coordinator through Flower's gRPC transport.

- **Strengths**: exercises the network path, the authentication chain, and the per-CSS-instance ACL semantics. This is the production-faithful path.
- **Weaknesses**: slower; non-deterministic in client arrival order; harder to write fully deterministic tests for (the strategy must be explicitly seeded and client sampling made deterministic).

## 2. Why both modes are used

The two modes answer different questions. `flwr.simulation` answers: *is the per-record privacy result reproducible across a 64-shadow LiRA calibration?* — a question whose answer must be deterministic to be a research claim. `start_client / start_server` answers: *does the per-subject metadata fidelity (SQ-2) hold across 1, 2, 3 CSS instances with real cross-IdP authentication?* — a question whose answer must exercise the live Solid stack to be meaningful.

A single-mode harness would either compromise the per-record reproducibility claim or compromise the cross-IdP claim. The two-mode design lets each experiment use the mode that is right for its question.

## 3. Methodological caveats — what a privacy engineer or Flower / Solid developer would flag

### 3.1 Network determinism

When `start_client / start_server` is used, client arrival order is non-deterministic; Flower's default strategy resolves this with random sampling. **A privacy engineer would point out that this random sampling must be explicitly seeded** — otherwise a "deterministic" rerun of the same configuration can produce different selected-client subsets across runs, and the per-record MIA result is no longer reproducible across configurations.

**Mitigation**: the harness's strategy class explicitly seeds `random.Random` with `derive_seed(config_hash, "strategy_client_selection")` (the same derivation scheme `flta_eval/audit.py` already uses for shadow-pool generation). Strategy-level client selection is therefore deterministic given the config hash.

### 3.2 gRPC timing affecting DP-SGD step ordering

In multi-process mode, the order in which client gradient submissions arrive at the coordinator is determined by network timing, not by client identity. **A Flower developer would point out that this is a known source of non-determinism for any aggregation that is order-sensitive** — FedAvg-style mean aggregation is not order-sensitive in principle (commutative under floating-point modulo rounding), but `secure_aggregate` strategies are.

**Mitigation**: the coordinator sorts received client updates by `client_id` before aggregation. This forces a canonical order independent of arrival time, at the cost of holding all updates in memory before aggregating (which is fine at our scale of 500 patients × 5 instances).

### 3.3 OIDC token freshness across runs

In multi-process mode against live CSS instances, each client must hold a valid OIDC token. **A Solid developer would point out that tokens expire** (typical default lifetime: 60 minutes in CSS); a long-running evaluation can have a client's token expire mid-experiment, producing a "401" failure that masquerades as a participation drop.

**Mitigation**: the FL-client wrapper re-authenticates against the CSS instance at the start of each round if the token's remaining lifetime is less than 5 minutes. This is implemented in `flta_eval/clients/solid_client.py` (forthcoming) and exercised in the integration tests.

### 3.4 Process-level resource isolation

If multiple Flower clients are run on the same host in different processes, **a privacy engineer would point out that L1/L2 cache and DRAM bandwidth are shared**, and that this can in principle leak information across processes via timing side channels. This is the same family of concerns as the cloud-TEE side-channel discussion in §VII.

**Mitigation**: the cross-IdP federation experiment runs each CSS instance and its attached FL clients in a separate Docker container with default network namespace isolation. This does not defend against hardware side channels (the containers still share underlying silicon), but it removes the shared-process attack surface. The hardware side channels are acknowledged as a limitation in `docs/EVIDENCE_LIMITS.md` and in §VII.

### 3.5 Logging and operational visibility

In multi-process mode, per-client logs are written to separate files (`logs/client_${WEBID}_${ROUND}.log`). **A Solid developer would point out that per-client logs can incidentally contain patient-identifying data** — model gradients are not directly identifying but log lines like "client patient-127 timed out on round 12" are. For a research deployment this is fine; for an operational deployment it would need to be scrubbed at log-rotation time.

**Mitigation**: not done at the research-deployment level. Named in `docs/specifications/SPEC_GAPS.md` as a production-readiness gap.

### 3.6 Reproducibility under multi-process across machines

If the cross-IdP federation is ever extended to genuinely-different physical machines, **BLAS-backend determinism cannot be assumed**. The `numpy/scipy/BLAS/torch` tuple that `flta_eval/audit.py` pins is per-machine; SQ-5 ordering claims are invariant across BLAS backends but absolute values are not. This is acknowledged in the limitations section.

**Mitigation**: the integration tests run on a single host with Docker, where the BLAS backend is consistent. Multi-machine extensions are out of scope for the CPSIoTSec submission.

## 4. Summary

| Mode | When | Determinism | Test discipline |
|---|---|---|---|
| `flwr.simulation` | `make eval`, multi-seed campaigns, deterministic re-runs | Bit-for-bit on same machine | unit + integration tests |
| `start_client / start_server` (multi-process, single host, Docker) | Dashboard, SQ-2 cross-IdP experiment | Strategy-level deterministic given seeded sampling + sorted aggregation | integration tests against live CSS stack |
| Multi-host | Out of scope for submission | N/A | N/A |

The methodological caveats above are recorded once here and referenced from `docs/specifications/SPEC_GAPS.md`. They are not surprises if any of them surfaces in review.

## 5. References

- **Flower documentation** — strategy class behaviour, simulation vs distributed deployment.
- **Abadi et al., CCS 2016** — DP-SGD; the noise + clip operation that must be deterministic per-config-hash.
- **Solid CG / WebID-OIDC spec** — OIDC token lifetimes and refresh patterns.

---

*Last updated: 2026-06-03. Update when the Flower deployment patterns change or when a new methodological caveat is identified.*
