source /etc/profile.d/paper1-env.sh 2>/dev/null
cd /opt/paper1 && source environment/nvidia/session.env
echo "start $(date -u +%FT%TZ)" > /workspace/c-logs/c6-qualify.rc
paper1ctl qualify --campaign nvidia-campaign-v4-pilot --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "${PAPER1_REMOTE_CAMPAIGN_ROOT}/nvidia-campaign-v4-pilot/manifest/qualify-authorization.json" > /workspace/c-logs/c6-qualify.out 2> /workspace/c-logs/c6-qualify.err
echo "rc=$? $(date -u +%FT%TZ)" >> /workspace/c-logs/c6-qualify.rc
