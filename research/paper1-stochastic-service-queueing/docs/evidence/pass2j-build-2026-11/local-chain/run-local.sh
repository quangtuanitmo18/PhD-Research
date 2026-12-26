#!/bin/bash
# Local in-image T3 run on image 2j (X4(b)), FAKED HARDWARE: T3_LOCAL_FAKE_HARDWARE=1 answers vcpu,
# ram_gb and free_disk_gb as on a pod (the Mac's Docker VM is below the release minimum). Not a T9.
cd /workspace/t3
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3:/t3-pylib PYTHONDONTWRITEBYTECODE=1 T3_LOCAL_FAKE_HARDWARE=1
date -u +%FT%TZ > /workspace/t3-evidence/started_utc
/opt/paper1-harness-venv/bin/python -m pytest -q --tb=long -p no:cacheprovider -rfEs --gate --junitxml=/workspace/t3-evidence/junit.xml --basetemp=/workspace/t3-tmp tests/test_t3_rental_day_chain.py tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py > /workspace/t3-evidence/pytest.log 2>&1
echo "rc=$?" > /workspace/t3-evidence/rc
date -u +%FT%TZ > /workspace/t3-evidence/ended_utc
