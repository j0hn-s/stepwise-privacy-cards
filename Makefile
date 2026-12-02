.PHONY: install install-accountants prepare eval eval-paper test integration multi-seed clean lab help solid-up solid-down solid-populate dashboard-install dashboard-backend dashboard-frontend tee-mock tee-image tee-cost-estimate tee-scaffold tee-up tee-status tee-down

REPO_ROOT := $(shell git rev-parse --show-toplevel 2>/dev/null || pwd)
PY := .venv/bin/python
JUP := .venv/bin/jupyter

help:
	@echo "CPSIoTSec 2026 — stepwise-privacy-cards (Flower + Opacus + PyTorch substrate)"
	@echo ""
	@echo "Setup:"
	@echo "  make install             — pip install the harness in editable mode"
	@echo "  make install-accountants — additionally install the PRV accountant"
	@echo ""
	@echo "Pipeline:"
	@echo "  make prepare             — fetch BloodMNIST, build partition, pods (500 + real Ed25519),"
	@echo "                             coordinator key, hash-chain dir, 16-chain battery"
	@echo "  make integration         — fast end-to-end integration check (no Jupyter required)"
	@echo "  make test                — run the pytest evidence test suite"
	@echo "  make eval                — execute all notebooks end-to-end; write to results/"
	@echo "  make multi-seed          — multi-seed SQ-5 ordering stability (10 seeds × 3 configs)"
	@echo "  make accountants         — compare RDP envelope vs PRV (Gopi 2021)"
	@echo "  make lab                 — start Jupyter Lab"
	@echo ""
	@echo "Solid federation (Docker Compose; 1–5 CSS instances):"
	@echo "  make solid-up            — start the CSS stack (defaults to 3 instances at :3000-:3002)"
	@echo "  make solid-populate      — provision pods into the running CSS instances"
	@echo "  make solid-down          — stop the CSS stack and remove its volumes"
	@echo ""
	@echo "Interactive dashboard (two terminals):"
	@echo "  make dashboard-install   — one-time: pip the backend deps + npm install the frontend"
	@echo "  make dashboard-backend   — FastAPI backend at http://localhost:8001 (try /docs)"
	@echo "  make dashboard-frontend  — React UI at http://localhost:5173 (proxies /api to :8001)"
	@echo ""
	@echo "Utilities:"
	@echo "  make clean               — remove generated data, pods, battery, results"

install:
	$(PY) -m pip install -e . 2>/dev/null || python3 -m pip install -e .

install-accountants:
	$(PY) -m pip install -e ".[accountants]" 2>/dev/null || python3 -m pip install -e ".[accountants]"

prepare:
	$(PY) scripts/prepare.py

test:
	$(PY) -m pytest flta_eval/evidence/tests/ flta_eval/tests/ -v

integration:
	$(PY) scripts/integration_check.py

accountants:
	$(PY) scripts/compare_accountants.py

# Headline SQ-5 ordering-stability campaign over the canonical runner. Paper
# scale is ~5 h/seed (3 configs × 129 sims × ~50 s at T=200, with Ray reuse), so
# 5 seeds is ~25 h; SEEDS=3 (~15 h) is the usual overnight target. The first seed
# gives the disjoint-CI verdict. Override: `make multi-seed SEEDS=3`.
SEEDS ?= 5
multi-seed:
	$(PY) scripts/multi_seed_sq5.py --seeds $(SEEDS) --paper-scale

# Fast tutorial-scale notebook smoke. Only notebooks ported onto the shared
# runner (or that never used the removed per_record_mia API) are listed; the old
# 02_gradient_inversion / 03_canary_audit are pending port onto SQ-1b/1c
# (docs/STATUS_OPEN_QUESTIONS.md).
eval:
	$(JUP) nbconvert --to notebook --execute --inplace notebooks/00_walkthrough.ipynb
	$(JUP) nbconvert --to notebook --execute --inplace notebooks/sq1-calibration/01_mia_per_record_sweep.ipynb
	$(JUP) nbconvert --to notebook --execute --inplace notebooks/sq1-calibration/04_sota_calibration.ipynb
	$(JUP) nbconvert --to notebook --execute --inplace notebooks/sq2-metadata/01_per_subject_fidelity.ipynb
	$(JUP) nbconvert --to notebook --execute --inplace notebooks/sq3-composability/01_rule_battery.ipynb
	$(JUP) nbconvert --to notebook --execute --inplace notebooks/sq5-comparison/01_scalar_vs_stepwise.ipynb

# Camera-ready campaign: every SQ runner at the paper budget, via the single
# entry point notebooks + the dashboard share. Slow (hours).
eval-paper:
	$(PY) scripts/run_sq.py sq2
	$(PY) scripts/run_sq.py sq3
	$(PY) scripts/run_sq.py sq1a --paper-scale
	$(PY) scripts/run_sq.py sq1b
	$(PY) scripts/run_sq.py sq1c --paper-scale
	$(PY) scripts/run_sq.py sq1d --paper-scale
	$(PY) scripts/run_sq.py sq5  --paper-scale
	$(PY) scripts/run_sq.py sq6
	$(PY) scripts/run_sq.py sq7  --paper-scale
	$(PY) scripts/run_sq.py sq8  --paper-scale

lab:
	$(JUP) lab

solid-up:
	cd solid_deploy && docker compose up -d

solid-populate:
	$(PY) solid_deploy/populate.py \
		--css-instances http://localhost:3000 http://localhost:3001 http://localhost:3002

solid-down:
	cd solid_deploy && docker compose down -v

# ── Interactive dashboard ────────────────────────────────────────────────────
DASH := solid_deploy/dashboard

dashboard-install:
	$(PY) -m pip install -e "$(DASH)/backend"
	cd $(DASH)/frontend && npm install

dashboard-backend:
	cd $(DASH)/backend && FLTA_REPO=$(REPO_ROOT) PYTHONPATH=. \
		$(REPO_ROOT)/.venv/bin/python -m uvicorn app.main:app --port 8001 --reload

dashboard-frontend:
	cd $(DASH)/frontend && npm run dev

# ── SQ-6 TEE: local mock (no AWS) + scripted Nitro deployment ─────────────────
# AWS commands are DRY-RUN by default; add APPLY=1 to actually call AWS
# (needs `aws configure` + `pip install boto3`). See docs/specifications/AWS_DEPLOYMENT.md.
tee-mock:                       ## run SQ-6 locally with a mock enclave (no AWS, no Docker)
	$(PY) scripts/run_sq.py sq6 --tee-mode mock --tee-enabled --n-rounds 20

tee-image:                      ## build the enclave image (source for the Nitro .eif)
	docker build -f flta_eval/tee/aggregate.dockerfile -t flta-tee-aggregate .

tee-cost-estimate:
	$(PY) -m flta_eval.tee.aws cost-estimate

tee-scaffold:
	$(PY) -m flta_eval.tee.aws scaffold $(if $(APPLY),--apply,)

tee-up:
	$(PY) -m flta_eval.tee.aws up $(if $(APPLY),--apply,) $(if $(SPOT),--spot,)

tee-status:
	$(PY) -m flta_eval.tee.aws status

tee-down:
	$(PY) -m flta_eval.tee.aws down $(if $(APPLY),--apply,)

# ── Experiments: parallel + hang-resilient (local or AWS) ─────────────────────
# Local parallel campaign (seeds concurrent, each OS-killable on stall + retry).
# WORKERS ≈ cores/4. Override SEEDS/WORKERS.
SEEDS ?= 5
parallel-sq5:
	$(PY) scripts/parallel_sq5.py --seeds $(SEEDS) --workers $(or $(WORKERS),3) --paper-scale

# Turnkey AWS: a clean high-core box runs the parallel campaign, uploads to S3,
# self-terminates. DRY-RUN until APPLY=1. Reuses `tee-scaffold` infra; set
# FLTA_TEE_REPO_URL to your clone URL. See docs/specifications/REPRODUCE_AWS.md.
compute-cost-estimate:
	$(PY) -m flta_eval.aws_compute cost-estimate
compute-up:
	$(PY) -m flta_eval.aws_compute up $(if $(APPLY),--apply,)
compute-status:
	$(PY) -m flta_eval.aws_compute status
compute-fetch:
	$(PY) -m flta_eval.aws_compute fetch
compute-down:
	$(PY) -m flta_eval.aws_compute down $(if $(APPLY),--apply,)

clean:
	rm -rf data/*.parquet data/*.npz data/_manifest.json
	rm -rf pods/persona_* pods/_manifest.json
	rm -rf card/chains card/battery_manifest.json
	rm -rf results/sq1/*.json results/sq1_subject/*.json results/sq2/*.json results/sq3/*.json results/sq5/*.json results/sq6/*.json results/sq7/*.json results/sq8/*.json
	rm -rf results/hashchain/*.json results/accountant_comparison.json
	rm -rf solid_deploy/coordinator solid_deploy/coordinator_pubkey.json
