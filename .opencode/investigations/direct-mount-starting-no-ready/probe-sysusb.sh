#!/usr/bin/env bash
# Probe sys-usb console (domid 1) from Dom0, read-only diagnostics.
# Usage: ./probe-sysusb.sh 'cmd1' 'cmd2' ...
set -u
CMDS=("$@")
(
  sleep 3
  printf '\n'
  sleep 1
  for c in "${CMDS[@]}"; do
    printf '%s\n' "$c"
    sleep 1
  done
  sleep 2
  printf 'exit\n'
) | timeout 60 script -qec "xl console 1" /dev/null 2>/dev/null | sed 's/\r//g'
