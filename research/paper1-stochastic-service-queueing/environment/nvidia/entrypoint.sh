#!/usr/bin/env bash
set -euo pipefail

mkdir -p /run/sshd /var/run/sshd /root/.ssh /workspace/campaigns /workspace/hf-cache /workspace/logs /workspace/exports
chmod 700 /root/.ssh

if [[ -n "${AUTHORIZED_KEYS_B64:-}" ]]; then
  printf '%s' "${AUTHORIZED_KEYS_B64}" | base64 -d > /root/.ssh/authorized_keys
elif [[ -n "${AUTHORIZED_KEYS:-}" ]]; then
  printf '%s\n' "${AUTHORIZED_KEYS}" > /root/.ssh/authorized_keys
elif [[ -n "${PUBLIC_KEY:-}" ]]; then
  printf '%s\n' "${PUBLIC_KEY}" > /root/.ssh/authorized_keys
elif [[ -n "${SSH_PUBLIC_KEY:-}" ]]; then
  printf '%s\n' "${SSH_PUBLIC_KEY}" > /root/.ssh/authorized_keys
fi

if [[ -f /root/.ssh/authorized_keys ]]; then
  chmod 600 /root/.ssh/authorized_keys
fi

ssh-keygen -A

cat >/etc/ssh/sshd_config.d/paper1-hardening.conf <<'EOF'
PermitRootLogin prohibit-password
PasswordAuthentication no
KbdInteractiveAuthentication no
ChallengeResponseAuthentication no
PubkeyAuthentication yes
X11Forwarding no
AllowTcpForwarding yes
ClientAliveInterval 30
ClientAliveCountMax 6
EOF

cat >/etc/profile.d/paper1-env.sh <<'EOF'
export PAPER1_RELEASE_ROOT="/opt/paper1"
export PAPER1_UPSTREAM_PYTHON="/usr/bin/python3"
export PAPER1_HARNESS_VENV="/opt/paper1-harness-venv"
export TRANSFORMERS_OFFLINE="1"
export HF_HUB_OFFLINE="1"
export PATH="/opt/paper1-harness-venv/bin:${PATH}"
EOF
chmod 0644 /etc/profile.d/paper1-env.sh

if [[ $# -gt 0 ]]; then
  exec "$@"
fi

/usr/sbin/sshd -t
exec /usr/sbin/sshd -D -e
