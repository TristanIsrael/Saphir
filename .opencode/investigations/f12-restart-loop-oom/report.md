# F12 — ESET LXC restart-loop → OOM: revised investigation report (phase 2)

Status: COMPLETED (static analysis + field data; no appliance access)
Branch: `fix/sshfs-remount-lxc-bind` (HEAD `1dc8356`, fix commit `b33e484`)
Evidence: `ps ax` capture (`docs/testing/free-test-sshfs-remount-lxc-bind.md`, 494 procs), controller code (`python/libsaphir/src/libsaphir/_eea_antivirus_controller.py`), packaging (`setup/packages/saphir/saphir-container-eset/`), user field report.

## 1. Problem statement
After the restart-on-remount mechanism (commit `b33e484`) is deployed on domain `saphir-av-eset`, the domain enters a non-converging restart loop exhausting memory (OOM kills). Field data: a **manual `lxc-start saphir-container-eset` triggers the loop**; once active, **`lxc-stop` cannot stop it**; the loop is **independent of mount status**. The capture shows 30 `av-controller.py` processes, 33 parallel domain stacks, 31 live `lxc-stop` processes, 32 `lxc-start` processes, and **zero ESET engine processes**.

## 2. Confirmed facts
- Capture census (EXP-002/`verify_counts.py`): 33× domain stack (mosquitto, restart-monitor `svc-rest`, syslogd, socat, direct-mount, vchan), 30 av-controller, 31 lxc-stop, 32 lxc-start each paired with a `/sbin/init`, 1 sshfs, 0 EEA engine, 0 container-internal processes. No STAT/PPID/WCHAN columns; capture is a live-process snapshot (returned/exited `lxc-stop` invisible).
- lxc-stop timeline: 3 isolated early stops, flood of 28 (PIDs 8467–11588), then ZERO while ~19 more full stacks + container starts spawn.
- Packaged container config ships **without `lxc.rootfs.path`** (see §3).
- Controller facts: foreground `lxc-start` (no `-d`) under `subprocess.run(timeout=60)` (L873); `lxc-stop` with no `-t`/`-k` escalation, all outcomes tolerated, start proceeds anyway (L685–725); flap guard 3/60s per-process with sticky give-up (L90–103, L640–666); insurance restart fires once per instance when state == RUNNING and no remount event seen (L775–812); openrc initd stops controller with `kill -9` (av-controller.initd L19).
- Domain budget: 2100 MB RAM + 1024 MB swap for the whole DomU (topology.json L38–46) — 33 stacks exhaust it.

## 3. Root cause analysis

### PRIMARY — defective container config (PROBABLE, not confirmed)
`setup/packages/saphir/saphir-container-eset/APKBUILD`:
- L129 appends `lxc.rootfs.path = dir:/mnt/merged` (runtime overlay rootfs).
- L133 removes network config (correct sed).
- **L135–136: comment says "Remove network configuration in the lxc" but the sed deletes `lxc.rootfs.path` — a mislabeled copy-paste of the L133 sed that deletes the line just added at L129.** (Build-time path added at L47 is deleted too.)
- `package()` (L153) installs this config ⇒ shipped config has **no rootfs**.
- `saphir-container-eset.post-install` only mounts squashfs→`/mnt/rootfs` + overlay→`/mnt/merged`; it never edits the config.
- The CI step that would set rootfs.path correctly (`.github/actions/create-eset-container/action.yml` L250–252) is `if: false` (disabled).
- Repo-wide grep: nothing else re-adds rootfs.path at runtime.

Consequence (mechanism, partially inferred): a container whose rootfs is undefined/ambiguous has an inconsistent lifecycle — it cannot boot a functional init/EEA engine (capture: zero engine and zero container-internal processes across 32 starts), and shutdown cannot complete cleanly, which fits `lxc-stop` hanging and `lxc-info` reporting an ambiguous/RUNNING state. **Contradiction to resolve on the appliance:** the user observed the container RUNNING despite the missing rootfs — possible explanations: LXC default-rootfs directory exists (stale), an `lxc.include` supplies a rootfs (template not vendored), config manually edited, or stale state file. LXC-version-specific behavior when rootfs is missing is unverifiable from this repo.

### TRIGGER — out-of-band manual start (CONFIRMED by field report)
Manual `lxc-start` outside Safecor domain management puts the container in a state the manager/controller did not create or expect; subsequent automated stop/start cycles conflict with it (H-G manager conflict), and the loop persists regardless of mounts (H-C refuted as trigger).

### AMPLIFIERS — confirmed code defects (necessary for non-convergence, not the trigger)
1. Per-process flap guard: `kill -9` controller respawn resets `__restart_timestamps`/`__degraded` ⇒ guard never trips across respawns (H-B).
2. Insurance restart re-fires per fresh instance whenever state reads RUNNING (H-A self-perpetuation).
3. `__stop_eea_container` tolerates every outcome and starts anyway (L685–725).
4. No stop timeout escalation (`lxc-stop` without `-t`/`-k`); foreground `lxc-start` + 60 s subprocess timeout kills the starter while the container may keep running.
5. Domain respawns (restart-monitor, H-F plausible/unverifiable) start new stacks without stopping old ones ⇒ 33 parallel stacks in a 2100 MB DomU ⇒ OOM.

## 4. Hypotheses final statuses
See `hypotheses.md`. Summary: H-H PROBABLE (primary), H-T CONFIRMED (trigger), H-A/H-B CONFIRMED (amplifiers), H-C REFUTED as trigger, H-D REJECTED, H-E WEAKENED (subsumed by H-H), H-F/H-G PLAUSIBLE (unverifiable from repo).

## 5. Remaining uncertainties
- Why the container is RUNNING without rootfs (appliance config/includes/LXC default behavior).
- Whether lxc-stop hangs in D-state (no STAT/WCHAN in capture).
- restart-monitor semantics (not vendored; no repo lifecycle docs).
- Whether OOM kills were observed (dmesg not inspected on appliance).

## 6. Recommended fix options (ordered)
1. **Fix APKBUILD L135–136**: delete the mislabeled sed (or correct it to remove network lines only); keep L129 rootfs.path. Re-verify packaged config contains `lxc.rootfs.path = dir:/mnt/merged`.
2. Persist the flap/degradation guard outside the process (file/state) so respawns inherit it.
3. Stop escalation: `lxc-stop -t <timeout> -k` (SIGKILL fallback) and treat stop failure as fatal for the restart path (do not start anyway).
4. Single ownership: make out-of-band/manual starts detectable (state file/lock) or documented as unsupported; align controller and restart-monitor.
5. Add `lxc.timeout`/stop-timeout and proper init signal handling in the container template (Safecor-side gap).
6. Restart-monitor cooldown/backoff (Safecor-side, needs their repo).

## 7. Appliance evidence still needed (ordered)
1. `cat /var/lib/lxc/saphir-container-eset/config` (+ any `lxc.include` target) — confirm missing rootfs and includes.
2. `lxc-ls -f` / `lxc-info -n saphir-container-eset -s -p` — state, PID, stale state?
3. `lxc-start -n saphir-container-eset` stderr on a clean stop — what rootfs does LXC resolve/complain about? + `lxc-version`.
4. `ls -la /var/lib/lxc/saphir-container-eset/rootfs /mnt/merged /mnt/rootfs` — default-rootfs dir? overlay mounted?
5. Timed `lxc-stop -n saphir-container-eset; echo $?` — hang vs exit code.
6. `ps -eo pid,ppid,stat,wchan:32,cmd | grep -E 'lxc|av-controller|restart-monitor'` — PPIDs (monitor↔stop parentage), D-state.
7. `dmesg | grep -iE 'oom|killed process'` — OOM confirmation.
8. `/var/log/lxc/saphir-container-eset.log` + container console.
9. `cat /usr/lib/safecor/bin/start-restart-monitor.py` — monitor loop semantics (H-F).

## 8. Artifacts
`objective.md`, `plan.md`, `hypotheses.md`, `findings.md`, `commands.md`, `logs/` (EXP-001..005 scripts/outputs) in this directory.
