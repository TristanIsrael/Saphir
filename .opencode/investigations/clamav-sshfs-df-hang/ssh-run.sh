#!/usr/bin/env bash
# Read-only SSH runner for the Saphir appliance Dom0.
# Usage: ./ssh-run.sh <<'EOF' ... commands ... EOF   (reads stdin as the remote script)
# Retries up to 6 times with 4s sleep, branches on remote exit status.
set -u
export SSHPASS='admin'
REMOTE_CMD="sudo bash -s"
tries=0
max=6
while :; do
  tries=$((tries+1))
  out=$(sshpass -e ssh -o StrictHostKeyChecking=accept-new -o ConnectTimeout=8 \
    -o NumberOfPasswordPrompts=1 -o PreferredAuthentications=password \
    -o PubkeyAuthentication=no admin@saphir "$REMOTE_CMD" 2>&1)
  rc=$?
  if [ $rc -eq 0 ]; then
    printf '%s\n' "$out"
    exit 0
  fi
  # ssh-level failures (255) or non-zero remote script: retry on connection trouble
  if [ $rc -eq 255 ] && [ $tries -lt $max ]; then
    sleep 4
    continue
  fi
  # non-zero from the remote script itself: report and stop
  printf '%s\n' "$out"
  echo "[ssh-run] remote exit rc=$rc after $tries try(s)" >&2
  exit "$rc"
done
