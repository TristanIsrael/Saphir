# T4 — ROOT CAUSE IDENTIFIED: OOM-killer SIGKILL (#290)

Date: 2026-12-16 · Branch fix-290 · Package safecor-sys-usb 2.0-r5 (instrumented)

## Conclusion
The sys-usb controller is killed by the kernel **OOM killer** at boot (t≈13s),
deterministically on every boot (reproduced 2/2). NOT a Python exception (no
traceback — SIGKILL is not catchable), NOT a native crash (no core dump —
SIGKILL produces no core). Instrumentation worked: it ruled out both modes and
dmesg pinpoints the OOM.

## Evidence (sys-usb DomU dmesg, kernel 6.18.63-0-safecor-virt)
Boot 1 (domid 5):
    [13.095316] start-stop-daem invoked oom-killer ...
    oom-kill:...global_oom,task=python3,pid=2642,uid=1001
    Out of memory: Killed process 2642 (python3) ... UID:1001
Boot 2 (domid 6):
    [13.609070] python3 invoked oom-killer ...
    oom-kill:...global_oom,task=python3,pid=2640,uid=1001
    Out of memory: Killed process 2640 (python3) total-vm:62544kB anon-rss:20536kB ... UID:1001

PID match: controller log "started (pid 2642)" / "started (pid 2640)".
uid 1001 = svc-sys-usb-controller (confirmed via `id` + `getent passwd 1001`).

## Memory context (why OOM)
- xl list: sys-usb Mem=511MB; guest `free`: total 402MB, available 0, NO swap.
- min_free_kbytes=102400 (100MB watermark) — **baseline constant**: already in
  place during earlier iterations where the controller ran (user-confirmed), so
  NOT a recent change. High relative to guest RAM, but constant => not the
  differentiating factor by itself.
- tmpfs root: shared/shmem ~119MB (unreclaimable).
- At t=13s: 5 concurrent python3 (controller + restart-monitor + DMM), each ~20-28MB;
  active_anon ~229MB. OOM killer picks the controller. all_unreclaimable: yes.

## Instrumentation validation
- /var/log/safecor/sys-usb-controller.log: "started (pid N)" then killed; no traceback.
- /var/log/safecor/cores/: empty (no core — consistent with SIGKILL).
- SEC-001 keep-latest-3 retention + ulimit in place; no core because SIGKILL.

## Secondary observation
- restart-monitor (pid 3115, oom_score 712) survives but did NOT restart the dead controller.
- DMM stuck: "Channel for saphir-av-clamav is dead, restarting" -> #290 symptom reproduced.

## Impact on fix direction
Root cause = boot-time memory pressure, NOT controller code. Candidate fixes
(separate issue, architectural decision needed): DomU memory sizing,
min_free_kbytes tuning, add swap, stagger service startup, oom_score_adj protection
for the controller, tmpfs/shmem reduction, and/or controller respawn/watchdog.

## Open question raised by user correction
The 100MB watermark is baseline (unchanged since iterations where the controller
ran). So the differentiator between "controller worked" and "controller OOM-killed"
is NOT the watermark but an **increase in memory demand** since then. To pin down:
compare process count / per-process RSS / shmem between a working boot and a failing
boot (candidates: restart-monitor presence, DMM footprint, extra services, larger
tmpfs). Until then, "memory pressure" is the mechanism but the *delta* is unproven.
