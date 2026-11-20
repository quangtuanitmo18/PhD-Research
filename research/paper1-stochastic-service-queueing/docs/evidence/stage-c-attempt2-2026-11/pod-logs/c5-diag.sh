source /etc/profile.d/paper1-env.sh
cd /opt/paper1 && source environment/nvidia/session.env
/opt/paper1-harness-venv/bin/python /workspace/c5-diag.py --probe > /workspace/c4-logs/c5-diag.out 2>&1
echo rc=$? >> /workspace/c4-logs/c5-diag.out
