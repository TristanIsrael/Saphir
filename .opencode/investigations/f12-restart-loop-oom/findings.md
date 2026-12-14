# Findings — F12 restart-loop OOM (static)

## Observed facts (capture `docs/testing/free-test-sshfs-remount-lxc-bind.md`)
- 494 procs parsed; 30 `av-controller.py` PIDs (one per cycle); 33 parallel full domain stacks alive.
- Census: python3=94, socat=62, init=33, syslogd=33, mosquitto=33, `[lxc-start]`=32, lxc-stop=31, vchan-socket-proxy=30.
- Cycles 0–7: single clean stack. 8–11: overlapping `lxc-stop` floods (PIDs up to 11588). 12–29: clean full-stack respawns, ZERO `lxc-stop` ⇒ external respawn driver.
- All vchan paths → `saphir-av-eset` only. One sshfs (3413) + one vchan-sftp (3416), cycle 0 only. Zero ESET engine processes anywhere.
- Capture not a consistent snapshot (ps at 349/494; 145 higher PIDs spawned during scan). No STAT/PPID/WCHAN. Zero zombies.

## Code facts (`_eea_antivirus_controller.py`)
- Flap guard (≥3/60s, `__restart_burst_max`, `__restart_timestamps`, `__degraded`) is per-process in-memory ⇒ empty on every respawn ⇒ never trips across respawns.
- `__stop_eea_container` tolerates every `lxc-stop` outcome and starts anyway (L719–725).
- No `restart_domain`/MQTT calls; only subprocess `lxc-stop`/`lxc-start`.

## Phase 2 — field data + container config lifecycle

### User field facts (drive revision)
- Manual `lxc-start saphir-container-eset` TRIGGERS the loop; once active `lxc-stop` cannot stop it; loop independent of mount status.
- Appliance observation: config has NO rootfs; container reported RUNNING; av-controller running (in domain).

### Container config lifecycle (repo-verified)
- APKBUILD L43 deletes template rootfs.path; L47 adds build-time path; L129 adds runtime `dir:/mnt/merged`; **L136 `sed -i '/^lxc\.rootfs\.path/d'` DELETES it — comment at L135 says "Remove network configuration" (copy-paste of L133 network sed) ⇒ mislabeled + harmful**.
- Packaged config (L153) therefore ships with NO `lxc.rootfs.path`.
- post-install: ONLY mounts squashfs→/mnt/rootfs + overlay→/mnt/merged; never touches config.
- CI fix that would set rootfs.path correctly (.github/actions/create-eset-container/action.yml L250–252) is `if: false` (DISABLED).
- No other repo script re-adds rootfs.path (repo-wide grep: only APKBUILD L47/L129 + disabled CI step).
- Base template `safecor-container-debian` + `start-restart-monitor.py` NOT vendored ⇒ appliance-side gap (could an include file supply rootfs? unverified).

### Capture census (verify_counts ground truth)
- 33× domain stack (mosquitto/restart-monitor/init), 30 av-controller, 31 lxc-stop, 32 lxc-start (+32 /sbin/init pairs), 1 sshfs, ZERO ESET engine procs, ZERO container-internal procs.
- lxc-stop timeline: 3 isolated early (1232/2526/5176), flood of 28 (PIDs 8467–11588), then ZERO while ~19 more stacks+starts spawn (rmonitor→31875).
- No STAT/PPID/WCHAN columns, zero `defunct` ⇒ parentage and D-state UNRESOLVABLE from capture.
- Capture is a snapshot of LIVE procs: short-lived/returned lxc-stops invisible ⇒ "no stop in cycles 12–29" ≠ "no stop called".

### Controller loop drivers (code)
- Insurance restart (L775–812): fires ONCE per instance when container state == RUNNING AND no remount event seen ⇒ schedules guarded stop→start. Re-armed after completion (L661/667 + L867) but flap guard caps 3/60s then STICKY give-up.
- Event-driven remount restart: same guarded path. Stop tolerates all outcomes (L685–725), start proceeds anyway.
- av-controller killed with `kill -9` by openrc initd ⇒ no cleanup, flap guard + insurance state lost on every respawn.

## Conclusions (revised)
- PRIMARY (probable, not confirmed): shipped container config lacks `lxc.rootfs.path` (APKBUILD L136 bug; CI fix disabled) ⇒ container lifecycle inconsistent: can't boot functional init/EEA (zero engine procs across 32 starts), stop can't complete cleanly.
- Trigger per field report: manual out-of-band `lxc-start` puts container in state monitor/controller didn't manage.
- Amplifiers CONFIRMED: per-process flap guard, tolerated lxc-stop, foreground lxc-start + 60s subprocess timeout, no stop escalation, kill -9 controller, respawn without stopping old stack.
- restart-monitor as loop driver: PLAUSIBLE, unverifiable from repo (not vendored).
- sshfs-teardown as stop blocker: REFUTED as trigger (field: loop independent of mounts); possible secondary aggravator only.

See `report.md` for the full revised diagnosis and fix options.
