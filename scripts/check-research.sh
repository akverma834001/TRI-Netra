#!/usr/bin/env bash
# Repeatable local regression suite. This does not contact hosting or use real patient data.
set -eu
cd "$(dirname "$0")/.."
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
unset TRINETRA_DATABASE_URL TRINETRA_MODEL_CHECKPOINT TRINETRA_PUBLIC_DEMO TRINETRA_REQUIRE_AUTH
export TRINETRA_DATA_DIR="$work/local"
python -c 'from backend.app.main import on_startup; on_startup()'
python -m pytest -q backend/tests/test_api.py backend/tests/test_pipeline.py backend/tests/test_realtime.py backend/tests/test_workflow_state.py backend/tests/test_public_demo_policy.py backend/tests/test_repair_regressions.py backend/tests/test_research_v2.py backend/tests/test_research_v3.py backend/tests/test_accuracy_upgrade.py backend/tests/test_highres_research.py
TRINETRA_PUBLIC_DEMO=1 TRINETRA_DATA_DIR="$work/demo" python -m pytest -q backend/tests/test_hosted_repair.py
TRINETRA_REQUIRE_AUTH=1 TRINETRA_DATA_DIR="$work/auth" python -m pytest -q backend/tests/test_strict_research_auth.py
(cd frontend && npm ci && npm run build)
