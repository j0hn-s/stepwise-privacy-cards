# Enclave image for the SQ-6 aggregator (AWS_DEPLOYMENT.md §3).
#
# On the Nitro host this image is converted to an enclave image file (.eif):
#     docker build -f flta_eval/tee/aggregate.dockerfile -t flta-tee-aggregate .
#     nitro-cli build-enclave --docker-uri flta-tee-aggregate \
#         --output-file /var/lib/flta_eval/enclave/aggregate.eif
# The PCR0 that `build-enclave` reports is pinned in card/example_chain.json
# (pet_components[...].parameters.attestation_pcr0_pinned) and re-checked by
# flta_eval/tee/verify_attestation.py against the AWS-signed attestation document.
#
# A plain `docker run` of this image is NOT a real enclave (no Nitro hypervisor,
# no hardware-rooted attestation) — it only confirms the image is well-formed.
# For local development use the in-process mock path instead: `make tee-mock`
# (runs SQ-6 with tee_mode=mock, no Docker, no AWS). Real attestation requires
# the EC2 Nitro host provisioned by `flta_eval/tee/aws.py` (`make tee-up`).
#
# Pinned base digest keeps the build (and therefore PCR0) reproducible — update
# deliberately, and re-pin PCR0 when you do.
FROM python:3.13-slim

# Only the deps the aggregator + attestation need — no torch/Flower in the enclave.
# cbor2 is for the NSM attestation document; libnsm (the Nitro Security Module
# library) must be present in the image to request attestations — on a Nitro
# host this comes from `aws-nitro-enclaves-nsm-api`. On this slim base, copy
# libnsm.so in during the host-side build (see docs/TEE_RUNBOOK.md §"full server"),
# or base this image on amazonlinux where the package is available.
RUN pip install --no-cache-dir numpy==2.4.6 cryptography==46.0.7 cbor2==5.6.5

WORKDIR /enclave
ENV PYTHONPATH=/enclave PYTHONHASHSEED=0

# The enclave carries only the aggregation + attestation surface.
COPY flta_eval/__init__.py            /enclave/flta_eval/__init__.py
COPY flta_eval/tee/                   /enclave/flta_eval/tee/
COPY flta_eval/evidence/__init__.py   /enclave/flta_eval/evidence/__init__.py
COPY flta_eval/evidence/keys.py       /enclave/flta_eval/evidence/keys.py

# The enclave runs the real attestation server: it reads clipped+noised silo
# updates over vsock, aggregates them, requests an NSM attestation document bound
# to the aggregate hash, and returns both (flta_eval/tee/nitro.py).
ENTRYPOINT ["python", "-m", "flta_eval.tee.nitro"]
