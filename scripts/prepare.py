#!/usr/bin/env python3
"""Prepare the evaluation environment end-to-end.

Run after `pip install -e .`. Produces the data partition, the pod
federation with real cryptographic identity, the coordinator key, and
the 16-chain composability battery — all reproducible from `--seed`.

Outputs:

  data/bloodmnist.npz + data/_manifest.json
        BloodMNIST + Dirichlet partition (50 pods by default)

  pods/persona_*/
        500-patient federation. Each pod carries:
          - private_key.ed25519 / public_key.ed25519 / webid.jsonld
          - consent.jws  (JWS-signed via the patient's key, real Ed25519)
          - consent.jsonld, withdrawal.jsonld, jurisdiction.jsonld,
            participation.jsonld, data.json, _pod.json
  pods/_manifest.json
        Federation index including which CSS-instance each pod is
        provisioned against (1..5 round-robin per --n-instances).

  solid_deploy/coordinator/
        Coordinator Ed25519 key + WebID document. Public key also
        copied to solid_deploy/coordinator_pubkey.json so the hash-chain
        verifier can be run against a fresh clone without standing up
        the live CSS instances.

  solid_deploy/fl_client_agent/
        FL-client-agent Ed25519 key + WebID document — the principal
        populate.py's pod ACL names for the data.json-specific read
        grant (distinct from the coordinator, and from the owner-vs-
        public grant that covers the rest of the pod).

  results/hashchain/
        Empty directory ready to receive per-round chain blocks.

  card/chains/<chain_id>.json + card/battery_manifest.json
        16-chain composability battery.

Bit-for-bit reproducible from `--seed` (default 20260603). All
cryptographic material is regenerated each run — the keys are
project-scoped simulated identities, not security-sensitive.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from flta_eval import chains, datasets, pods  # noqa: E402
from flta_eval.audit import derive_seed  # noqa: E402
from flta_eval.evidence import save_keypair  # noqa: E402


COORDINATOR_WEBID_FMT = "https://coordinator.flta.example.org/webid#me"
FL_CLIENT_AGENT_WEBID_FMT = "https://fl-client-agent.flta.example.org/webid#me"


def prepare_data(base: Path, seed: int, n_partition_pods: int) -> dict:
    data_dir = base / "data"
    print(f"[prepare] fetching BloodMNIST + building Dirichlet partition under {data_dir}")
    manifest = datasets.write_manifest(
        data_dir, n_pods=n_partition_pods, master_seed=seed,
    )
    print(f"  - dataset: {manifest['dataset']}; n_train={manifest['n_train']}, "
          f"n_test={manifest['n_test']}, n_classes={manifest['n_classes']}")
    print(f"  - npz sha256: {manifest['npz_sha256'][:16]}…")
    print(f"  - {manifest['n_pods']} partition pods; α={manifest['partition_alpha']}")
    sizes = sorted(manifest['pod_sizes'])
    print(f"  - pod sizes: min={sizes[0]}, median={sizes[len(sizes)//2]}, max={sizes[-1]}")
    return manifest


def prepare_pods(base: Path, seed: int, n_partition_pods: int, n_instances: int) -> dict:
    pods_dir = base / "pods"
    print(f"[prepare] building pod federation under {pods_dir}")
    print(f"          (500 patients with real Ed25519 keys + JWS consent receipts)")
    print(f"          (round-robin across {n_instances} simulated CSS instance(s))")

    # Wipe any prior federation. Keys are regenerated each run; an
    # in-place keep would leave dangling pods around the rim of any
    # change to POD_FEDERATION_SIZE or NEGATIVE_DISTRIBUTION.
    if pods_dir.exists():
        shutil.rmtree(pods_dir)

    manifest = pods.write_federation(
        pods_dir,
        master_seed=seed,
        n_partition_pods=n_partition_pods,
        n_instances=n_instances,
    )
    print(f"  - {manifest['size']} pods "
          f"({manifest['positive_count']} positive, {manifest['negative_count']} negative)")
    print(f"  - negative distribution: {manifest['negative_distribution']}")

    # Sanity check: walk a sample of positive pods and verify consent JWS
    # signatures resolve against the WebID documents on disk. This is
    # genuinely a real-cryptography check, not an assertion against a flag.
    from flta_eval.evidence.consent import (
        offline_resolver_from_pods_dir,
        ConsentVerifier,
    )
    verifier = ConsentVerifier(offline_resolver_from_pods_dir(pods_dir))
    sampled = [e for e in manifest["entries"] if e["expected_inclusion"]][:5]
    for entry in sampled:
        jws = (pods_dir / entry["subject_id"] / "consent.jws").read_text(encoding="utf-8").strip()
        verifier.verify(jws)
    print(f"  - sampled {len(sampled)} positive pods; all consent JWSs verified against WebIDs")
    return manifest


def prepare_coordinator(base: Path, seed: int) -> dict:
    """Generate the coordinator's Ed25519 key + WebID document.

    The coordinator key is what signs hash-chain blocks (see
    flta_eval.evidence.hashchain). The public key is published in two
    places per docs/specifications/EVIDENCE_SCAFFOLDING.md §Q-EVID-3:
    once in the coordinator's pod-shaped directory, once at the
    canonical top-level `solid_deploy/coordinator_pubkey.json` path the
    hash-chain verifier looks for by default.
    """
    sd_dir = base / "solid_deploy"
    coord_dir = sd_dir / "coordinator"
    print(f"[prepare] generating coordinator key under {coord_dir}")

    sd_dir.mkdir(parents=True, exist_ok=True)
    if coord_dir.exists():
        shutil.rmtree(coord_dir)

    # Deterministic generation: cryptography's Ed25519PrivateKey.generate()
    # is unseeded, so we derive 32 deterministic bytes from the master seed
    # via blake2b and feed them to from_private_bytes. The coordinator key
    # is therefore reproducible across `make prepare` runs at the same
    # master seed.
    import hashlib
    rng_seed = derive_seed(seed, "prepare.coordinator.ed25519.v1")
    key_bytes = hashlib.blake2b(
        f"flta-coordinator-{rng_seed}".encode("utf-8"),
        digest_size=32,
    ).digest()
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    sk = Ed25519PrivateKey.from_private_bytes(key_bytes)
    from flta_eval.evidence.keys import Ed25519KeyPair
    kp = Ed25519KeyPair(
        private_key=sk,
        public_key=sk.public_key(),
        webid=COORDINATOR_WEBID_FMT,
    )
    save_keypair(kp, coord_dir)

    # Copy the WebID document up to solid_deploy/coordinator_pubkey.json
    # for the hash-chain verifier's default search path.
    pubkey_target = sd_dir / "coordinator_pubkey.json"
    pubkey_target.write_text(
        (coord_dir / "webid.jsonld").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    print(f"  - coordinator WebID: {kp.webid}")
    print(f"  - public key published at: {pubkey_target.relative_to(base)}")

    return {
        "webid": kp.webid,
        "public_key_path": str(pubkey_target.relative_to(base)),
        "private_key_dir": str(coord_dir.relative_to(base)),
    }


def prepare_fl_client_agent(base: Path, seed: int) -> dict:
    """Generate the FL-client-agent's *symbolic* Ed25519 key + WebID
    document — a stable, deterministic, offline reference identity, not
    the one actually used to prove cross-instance trust.

    Distinct from the coordinator: the coordinator signs hash-chain
    blocks; this identity is a fallback populate.py's pod ACL can name
    when no live CSS federation exists to provision a real one against
    (e.g. inspecting a single pod's ACL structure without Docker
    running). The real proof needs a real, CSS-hosted, cross-instance
    identity — a symbolic one can't hold a valid access token, since CSS
    requires either HTTPS or a literal "localhost" WebID over plain HTTP,
    and separately requires proof of ownership to link any external
    WebID to an account (confirmed directly against the live server).
    See `solid_deploy/populate.py:provision_fl_client_agent` for the real
    one, generated fresh each `populate.py` run rather than here.
    """
    agent_dir = base / "solid_deploy" / "fl_client_agent"
    print(f"[prepare] generating FL-client-agent key under {agent_dir}")

    if agent_dir.exists():
        shutil.rmtree(agent_dir)

    import hashlib
    rng_seed = derive_seed(seed, "prepare.fl_client_agent.ed25519.v1")
    key_bytes = hashlib.blake2b(
        f"flta-fl-client-agent-{rng_seed}".encode("utf-8"),
        digest_size=32,
    ).digest()
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    sk = Ed25519PrivateKey.from_private_bytes(key_bytes)
    from flta_eval.evidence.keys import Ed25519KeyPair
    kp = Ed25519KeyPair(
        private_key=sk,
        public_key=sk.public_key(),
        webid=FL_CLIENT_AGENT_WEBID_FMT,
    )
    save_keypair(kp, agent_dir)
    print(f"  - FL-client-agent WebID: {kp.webid}")

    return {
        "webid": kp.webid,
        "private_key_dir": str(agent_dir.relative_to(base)),
    }


def prepare_hashchain_dir(base: Path) -> None:
    chain_dir = base / "results" / "hashchain"
    chain_dir.mkdir(parents=True, exist_ok=True)
    print(f"[prepare] hash-chain directory ready at {chain_dir.relative_to(base)}")


def prepare_battery(base: Path) -> None:
    card_dir = base / "card"
    chains_dir = card_dir / "chains"
    chains_dir.mkdir(parents=True, exist_ok=True)
    print(f"[prepare] building 16-chain composability battery in {chains_dir.relative_to(base)}")
    battery = chains.build_battery()
    battery_index: list[dict] = []
    for entry in battery:
        out = chains_dir / f"{entry['chain_id'].replace('/', '_')}.json"
        out.write_text(json.dumps(entry["card"], indent=2, sort_keys=True), encoding="utf-8")
        battery_index.append({
            "chain_id": entry["chain_id"],
            "label": entry["label"],
            "card_path": str(out.relative_to(base)),
        })
    (card_dir / "battery_manifest.json").write_text(
        json.dumps({"version": 2, "size": len(battery), "entries": battery_index},
                   indent=2, sort_keys=True),
        encoding="utf-8",
    )
    print(f"  - {len(battery)} chains (4 base stacks × 4 hazard variants)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20260603,
                        help="Master seed for all derived randomness (default 20260603).")
    parser.add_argument("--n-partition-pods", type=int, default=100,
                        help="Number of pods carrying a data partition for FL training. Default 100.")
    parser.add_argument("--n-instances", type=int, default=3,
                        choices=[1, 2, 3, 4, 5],
                        help="Number of CSS instances to round-robin patients across (1..5). Default 3 — the paper's headline instance count.")
    parser.add_argument("--base", type=Path, default=HERE.parent,
                        help="Repository root (default: parent of scripts/).")
    args = parser.parse_args()

    base = args.base
    print(f"[prepare] master seed: {args.seed}")
    print(f"[prepare] n_partition_pods: {args.n_partition_pods}, n_instances: {args.n_instances}")

    prepare_data(base, args.seed, args.n_partition_pods)
    prepare_pods(base, args.seed, args.n_partition_pods, args.n_instances)
    prepare_coordinator(base, args.seed)
    prepare_fl_client_agent(base, args.seed)
    prepare_hashchain_dir(base)
    prepare_battery(base)

    print("[prepare] done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
