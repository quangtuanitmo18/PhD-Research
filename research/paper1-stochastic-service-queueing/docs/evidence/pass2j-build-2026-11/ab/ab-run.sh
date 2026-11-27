#!/bin/bash
# A1 (reviewer 2026-11-27): preflight -> qualify segment, FAKED vcpu/ram/disk, local only. Arg: run label.
cd /workspace/t3
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3:/t3-pylib PYTHONDONTWRITEBYTECODE=1 T3_LOCAL_FAKE_HARDWARE=1
BT=/workspace/ab-$1
/opt/paper1-harness-venv/bin/python -m pytest -q --tb=line -p no:cacheprovider -rfE --gate --basetemp=$BT \
  "tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine" > /workspace/ab-$1.log 2>&1
echo "pytest_rc=$?" >> /workspace/ab-$1.log
