source /etc/profile.d/paper1-env.sh
export PAPER1_CAMPAIGN_ID=nvidia-campaign-v4-pilot
cd /opt/paper1 && source environment/nvidia/session.env
echo start $(date -u +%FT%TZ) > /workspace/c4-logs/c5-preflight3.rc
paper1ctl preflight --campaign "$PAPER1_CAMPAIGN_ID" --root "$PAPER1_REMOTE_CAMPAIGN_ROOT" --release "$PAPER1_RELEASE_MANIFEST" > /workspace/c4-logs/c5-preflight3.out 2> /workspace/c4-logs/c5-preflight3.err < /dev/null
echo rc=$? $(date -u +%FT%TZ) >> /workspace/c4-logs/c5-preflight3.rc
