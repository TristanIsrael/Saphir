# Hypotheses register — F12 restart-loop OOM (phase 2, revised)

| ID | Statement | Status | Evidence |
|----|-----------|--------|----------|
| H-H | **PRIMARY**: shipped container config lacks `lxc.rootfs.path` ⇒ inconsistent container lifecycle (no functional boot, stop never completes cleanly) | PROBABLE (not confirmed — appliance contradiction: user saw RUNNING) | APKBUILD L129 adds / L136 deletes (mislabeled "network" comment); post-install never edits config; CI fix `if: false`; zero EEA/container-internal procs across 32 starts in capture |
| H-T | Trigger: manual out-of-band `lxc-start` leaves container in a state outside domain management | CONFIRMED (user field report) | User: manual start triggers loop; lxc-stop cannot stop it; independent of mounts |
| H-A | Loop self-perpetuating: each respawned controller re-triggers restart (insurance restart fires on state==RUNNING) | CONFIRMED (amplifier) | 30 avc PIDs / 33 stacks; insurance restart L775–812 fires once per instance when RUNNING + no remount event |
| H-B | Flap guard (3/60s, sticky) is per-process ⇒ never trips across respawns | CONFIRMED (amplifier) | Guard state in-memory L90–103/L640–666; `kill -9` controller stop (av-controller.initd L19) wipes it |
| H-C | sshfs bind teardown blocks lxc-stop | REFUTED as trigger; possible secondary aggravator only | Field: loop independent of mount status; single sshfs proc in capture |
| H-D | Remount generation feedback loop | REJECTED (disfavored) | Generation coalescing + bound_generation check (L544–561) prevents unbounded generations; loop continues without remounts |
| H-E | Crash-loop inside container; PID 1 ignores shutdown ⇒ lxc-stop hangs; memory growth ⇒ OOM | WEAKENED / partially subsumed by H-H | Zero container-internal procs in capture suggests container never boots functional init at all (broken/missing rootfs) rather than engine crash-loop; D-state PID 1 still unresolvable without STAT column |
| H-F | Safecor restart-monitor respawns domain stacks (cycles 12–29 zero-stop respawns) | PLAUSIBLE / unverifiable from repo | 33 restart-monitor procs (svc-rest); monitor NOT vendored; no lifecycle docs in repo (safecor-divergences.md silent); capture lacks PPID |
| H-G | Manager conflict: manual instance vs Safecor/Saphir manager over same container name | PLAUSIBLE | Consistent with H-T trigger; no repo code for out-of-band start detection |

Superseded readings:
- EXP-001 parser (59 PIDs) — arithmetic error; `verify_counts.py` ground truth (30 PIDs).
- "Cycles 12–29 never call lxc-stop" — capture is a live-proc snapshot; returned/exited stops are invisible.
- Phase-1 primary cause (sshfs teardown blocking stop) — demoted per field data.

Evidence gaps (appliance-side): actual config content + includes, LXC version/rootfs-missing behavior, `lxc-info`/`lxc-ls -f`, lxc-stop exit code + stderr, `ps -eo pid,ppid,stat,wchan`, dmesg OOM, restart-monitor source, /mnt/merged state.
