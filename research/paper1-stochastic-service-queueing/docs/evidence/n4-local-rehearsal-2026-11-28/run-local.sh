#!/bin/bash
# N4 (2026-11-28): local in-image full chain on image 2j, FAKED HARDWARE (T3_LOCAL_FAKE_HARDWARE=1, with the
# /paper1-local-runner marker mounted). Smoke only: its rehearsal export feeds Mac C8R6-C8R7. Not a T9.
cd /workspace/t3
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3:/t3-pylib PYTHONDONTWRITEBYTECODE=1 T3_LOCAL_FAKE_HARDWARE=1
date -u +%FT%TZ > /workspace/t3-evidence/started_utc
/opt/paper1-harness-venv/bin/python -m pytest -q --tb=long -p no:cacheprovider -rfEs --gate --junitxml=/workspace/t3-evidence/junit.xml --basetemp=/workspace/t3-tmp "tests/test_t3_rental_day_chain.py::test_full_rental_day_chain_on_linux" > /workspace/t3-evidence/pytest.log 2>&1
echo "rc=$?" > /workspace/t3-evidence/rc
date -u +%FT%TZ > /workspace/t3-evidence/ended_utc
