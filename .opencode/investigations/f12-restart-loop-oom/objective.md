# Objective — F12 restart-loop OOM (static investigation)

Determine why the ESET LXC container restart-on-remount mechanism (commit `b33e484`, branch `fix/sshfs-remount-lxc-bind`) enters a non-converging restart loop on domain `saphir-av-eset`, exhausting memory (OOM kills), given field data:
- Manual `lxc-start saphir-container-eset` triggers the loop.
- Once active, `lxc-stop` cannot stop it.
- Loop is independent of mount status.

Constraints: static analysis only (no appliance access); do NOT modify product code, tests, or `docs/memory/*`; no fix implementation.

Environment: Saphir repo, Alpine-based Safecor appliance; domain `saphir-av-eset` (2100 MB RAM + 1024 MB swap DomU); container `saphir-container-eset` (Debian-based, privileged, built from `safecor-container-debian` template).

Deliverable: revised `report.md` (trigger + primary root cause with confidence, amplifier defects, fix options, appliance evidence list) + concise Coordinator summary.
