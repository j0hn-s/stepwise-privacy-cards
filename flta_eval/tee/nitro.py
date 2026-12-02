"""Real Nitro attestation: in-enclave aggregation server + host bridge.

This is the full SQ-6 path (operator asked for a real attestation server, not
dev-mode). It has two halves that talk over **vsock** (the only channel a Nitro
enclave has):

  * `run_enclave_server()` runs *inside* the enclave. It receives clipped+noised
    silo updates from the host, aggregates them, asks the Nitro Security Module
    (NSM) for an **attestation document** whose `user_data` field is bound to the
    SHA-256 of the aggregate, and returns (aggregate, attestation_doc).
  * `aggregate_via_enclave()` runs on the *host* (parent EC2). It ships the
    updates to the enclave and returns what the enclave produced.

The document is verified by `flta_eval.tee.verify_attestation.verify_nitro_document`
against the AWS Nitro root certificate and the pinned PCR0 before a round is
committed (a failure is a hard error).

IMPORTANT: vsock + the NSM only exist on a Nitro-enabled EC2 host/enclave, so this
module cannot be exercised off-Nitro. It is deployed and validated on the host
(see docs/TEE_RUNBOOK.md). Off-Nitro development uses tee_mode='mock' (no vsock).
"""

from __future__ import annotations

import hashlib
import io
import json
import socket
import struct

import numpy as np

ENCLAVE_PORT = 5005           # vsock port the enclave server listens on
VMADDR_CID_ANY = 0xFFFFFFFF   # host listens to "any" CID
_HDR = struct.Struct("!I")    # 4-byte big-endian length prefix


# ─── wire framing ─────────────────────────────────────────────────────────────

def _send(conn, obj: dict, arrays: dict[str, np.ndarray] | None = None) -> None:
    """Length-prefixed frame: JSON header + optional npz blob."""
    blob = b""
    if arrays is not None:
        buf = io.BytesIO(); np.savez(buf, **{k: arrays[k] for k in sorted(arrays)}); blob = buf.getvalue()
    head = json.dumps({**obj, "_blob_len": len(blob)}).encode()
    conn.sendall(_HDR.pack(len(head)) + head + blob)


def _recvall(conn, n: int) -> bytes:
    out = b""
    while len(out) < n:
        chunk = conn.recv(n - len(out))
        if not chunk:
            raise ConnectionError("vsock peer closed")
        out += chunk
    return out


def _recv(conn) -> tuple[dict, dict[str, np.ndarray]]:
    (hlen,) = _HDR.unpack(_recvall(conn, _HDR.size))
    head = json.loads(_recvall(conn, hlen).decode())
    arrays: dict[str, np.ndarray] = {}
    blob_len = head.pop("_blob_len", 0)
    if blob_len:
        npz = np.load(io.BytesIO(_recvall(conn, blob_len)))
        arrays = {k: npz[k] for k in npz.files}
    return head, arrays


def _aggregate_sha256(agg: dict[str, np.ndarray]) -> str:
    """Content hash of the aggregate, bound into the attestation `user_data`.

    Deliberately NOT `np.savez` based: the host (verifier) and the enclave run in
    separate environments with independently-pinned numpy, and the .npz ZIP
    container is not guaranteed byte-stable across numpy versions. Hashing the
    raw IEEE bytes + dtype + shape per key (sorted) depends only on the array
    contents, so the host's recomputed hash matches the enclave's binding as long
    as the *values* agree — which is the property we actually need."""
    h = hashlib.sha256()
    for k in sorted(agg):
        arr = np.ascontiguousarray(agg[k])
        h.update(k.encode("utf-8"))
        h.update(str(arr.dtype).encode("utf-8"))
        h.update(repr(arr.shape).encode("utf-8"))
        h.update(arr.tobytes())
    return h.hexdigest()


# ─── NSM attestation (inside the enclave) ────────────────────────────────────

def _nsm_attestation_document(user_data: bytes) -> bytes:
    """Request an attestation document from /dev/nsm, binding `user_data`.

    Uses the AWS Nitro NSM library (libnsm) via ctypes. The enclave image must
    bundle libnsm (the aggregate.dockerfile installs aws-nitro-enclaves-nsm-api).
    Returns the raw CBOR/COSE attestation document the host then verifies.
    """
    import ctypes
    lib = ctypes.CDLL("libnsm.so")
    fd = lib.nsm_lib_init()
    if fd < 0:
        raise RuntimeError("nsm_lib_init failed (is /dev/nsm present? are we in an enclave?)")
    # nsm_get_attestation_doc(fd, user_data, user_data_len, nonce, nonce_len,
    #     public_key, public_key_len, att_doc_buf, att_doc_len*)
    buf = ctypes.create_string_buffer(16 * 1024)
    out_len = ctypes.c_uint32(len(buf))
    rc = lib.nsm_get_attestation_doc(
        fd, user_data, ctypes.c_uint32(len(user_data)),
        None, ctypes.c_uint32(0), None, ctypes.c_uint32(0),
        buf, ctypes.byref(out_len))
    lib.nsm_lib_exit(fd)
    if rc != 0:
        raise RuntimeError(f"nsm_get_attestation_doc rc={rc}")
    return buf.raw[: out_len.value]


# ─── enclave-side server ──────────────────────────────────────────────────────

def run_enclave_server(port: int = ENCLAVE_PORT) -> None:
    """Run inside the enclave: aggregate updates, return aggregate + attestation.

    Protocol per round: host sends {"op":"aggregate","weights":[...],"names":[...]}
    plus an npz of each silo's flattened delta; the enclave returns
    {"op":"result","aggregate_sha256":...,"attestation_b64":...} + the aggregate npz.
    """
    import base64

    s = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
    s.bind((VMADDR_CID_ANY, port)); s.listen(8)
    while True:
        conn, _ = s.accept()
        try:
            head, arrays = _recv(conn)
            if head.get("op") != "aggregate":
                _send(conn, {"op": "error", "msg": "unknown op"}); continue
            names = head["names"]; weights = np.asarray(head["weights"], dtype=np.float64)
            weights = weights / weights.sum()
            # arrays["silo_{i}"] is silo i's flattened delta; reshape via shapes.
            shapes = head["shapes"]
            n_silos = len(weights)
            agg: dict[str, np.ndarray] = {}
            for ni, name in enumerate(names):
                stacked = np.stack([arrays[f"silo_{i}"][_slice(shapes, ni)].reshape(shapes[ni][1])
                                    for i in range(n_silos)], axis=0)
                agg[name] = np.average(stacked, axis=0, weights=weights)
            doc = _nsm_attestation_document(bytes.fromhex(_aggregate_sha256(agg)))
            _send(conn, {"op": "result", "aggregate_sha256": _aggregate_sha256(agg),
                         "attestation_b64": base64.b64encode(doc).decode()}, arrays=agg)
        finally:
            conn.close()


def _slice(shapes, ni):  # helper: index into a per-silo concatenated vector
    start = sum(int(np.prod(shapes[k][1])) for k in range(ni))
    return slice(start, start + int(np.prod(shapes[ni][1])))


# ─── host-side bridge ─────────────────────────────────────────────────────────

def aggregate_via_enclave(
    *, per_silo_deltas: list[dict[str, np.ndarray]], weights: list[float],
    enclave_cid: int, port: int = ENCLAVE_PORT,
) -> tuple[dict[str, np.ndarray], bytes]:
    """Host: send silo deltas to the enclave, return (aggregate, attestation_doc)."""
    import base64

    names = list(per_silo_deltas[0].keys())
    shapes = [(n, list(per_silo_deltas[0][n].shape)) for n in names]
    flat = {f"silo_{i}": np.concatenate([per_silo_deltas[i][n].reshape(-1) for n in names])
            for i in range(len(per_silo_deltas))}
    s = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
    s.connect((enclave_cid, port))
    try:
        _send(s, {"op": "aggregate", "names": names, "shapes": shapes, "weights": list(weights)}, arrays=flat)
        head, arrays = _recv(s)
        if head.get("op") != "result":
            raise RuntimeError(f"enclave error: {head}")
        return arrays, base64.b64decode(head["attestation_b64"])
    finally:
        s.close()


if __name__ == "__main__":
    # Entry point when the enclave image is run.
    run_enclave_server()
