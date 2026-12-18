# Commands — clamav sshfs df-hang

**Phase 1 (E1–E12):** read-only Dom0 diagnostics via `./ssh-run.sh <<'EOF' ... EOF`
(sudo bash -s, 6-try retry wrapper).
**Phase 2 (E13–E16): instrumented active reproduction** (public mission, test appliance,
debug mode, user-authorized). Same SSH wrapper but driving the **sys-usb / DomU serial
consoles** with the validated pty pattern
`( sleep 3; printf 'root\n'; sleep 2; printf '<cmd>\n'; sleep N ) | timeout T script -qec "xl console <dom>" /dev/null | sed … | grep -vE …`.
sys-usb and DomU consoles reachable as `root` with no password (debug). E13–E16 open/close
**synthetic sftp sessions** on `vchan-saphir-av-clamav.sock` (bounded, self-cleaning via
`EXEC:"sleep N"` / `kill`); alters appliance runtime state transiently but is non-persistent
(reboot clears) and verified clean afterwards (E16). Outputs summarized here; full logs under
`logs/` when saved via the write tool.

| ID | Command (abridged) | Result | Evidence |
|----|--------------------|--------|----------|
| E1 | `xl list`; `sudo xenstore ls /local/system/vchan` (per-domain children); read `create-vchan-tunnels.py` | 5 domains running; vchan map extracted; sftp not proxied by Dom0 | findings F1 |
| E2 | `sudo grep -aE "direct-mount\|DISK_STATE\|sshfs\|SFTP\|list_disks\|energy" /var/log/safecor/messages.log \| head/tail` | Boot timeline 18:34:21–18:34:50; idle since | findings F2 |
| E3 | `sudo grep -a "fusermount3" /var/log/safecor/messages.log`; tail of direct-mount/state | rc=1 unmount warnings only on sys-usb/gui; no post-boot mount events | findings F3 |
| E4 | `DOM=3 sudo python3 console_run.py` (pty xl console); same DOM=4; `xl dmesg 3`; read provision-domain.sh | consoles non-interactive (PVH, no getty); dmesg = hypervisor only | findings F4 |
| E5 | `rg -n "statfs\|disk_usage\|\bdf\b" python/` (local repo) | no matches → df is manual diagnostic | findings F5 |
| E6 | `sudo ss -ltnp \| grep 1883`; `which mosquitto_sub` | mosquitto :1883 pid 3646; mosquitto_sub present | findings F6 |
| E7 | `python3 -c "import safecor; print(path)"`; `grep -n` on `_direct_mount_manager.py` (outline, docstring, `__sshfs_opts`, `__watchdog`, `__restart_sshfs`) | safecor at `/usr/lib/python3.14/site-packages/safecor` (Py3.14); no-reconnect opts; watchdog=process-death only; recovery via DISK_STATE | findings F7,F8 |
| E8 | `grep -n` on `_sys_usb_controller.py` (outline; `sftp_server_args`; `sftp_channel_alive` L384; `__start_direct_mount_channels` L1305; `__channel_supervisor` L1450; `__reconcile_channels`/`__is_channel_alive` L1560-1760); `grep health/restart.monitor` (empty) | per-session sandboxed sftp-server; health checks = socat+vchan pidfile+socket ONLY; no sftp-server monitor; no e2e round-trip check | findings F9 |
| E9 | `uptime`; `cat /proc/stat \| grep btime`; `date`; `grep '"component": "sys-usb"' messages.log \| grep system/events`; `find /var/log -name "messages*"` | boot ~18:33 (btime 1797356007); clamav chan 18:34:14 / eset 18:34:20 / READY 18:34:21; messages.log NOT rotated | findings F10 |
| E10 | `grep -aoE topic$ messages.log \| uniq -c`; `awk` non-energy events after 18:35 | only `system/energy/state` heartbeats + one gui i18n msg @20:08:47 since boot; no disk/mount/error events | findings F10 |
| E11 | `mosquitto_sub -t '#' -C` retained + 12 s live scan | retained = only `system/energy/state`; live = energy only; system idle | findings F10 |
| E12 | `DOM=3` pty console probe (base64-embedded, 3 CRs / 45 s) | 0 chars — no getty on clamav console; console path unusable | findings F11 |
| E13 | sys-usb console (pty `script`+printf, root no-pass): `grep MemFree\|MemAvailable\|Shmem\|Cached\|Committed_AS\|CommitLimit /proc/meminfo`; `ps -eo pid,ppid,stat,rss,etime,comm \| grep bwrap\|sftp\|socat\|setpriv`; cgroup memory.current/max | Baseline: MemFree 134968, **MemAvailable 0**, **Shmem 121540**, Committed_AS 205720/205840; **2 sftp-server** (5012/5013, etime 18:30=20:54 remount); bwrap sandbox tmpfs namespaced (not in host); no cgroup-v2 mem files; **no drift/leak over 2h39** | findings F12 |
| E14 | sys-usb console: `cat /proc/sys/vm/overcommit_memory`; `grep Slab\|SReclaimable\|SUnreclaim`; `df -k / /dev/shm /run`; `ls /var/run/safecor/direct-mount/`; sftp count | **overcommit=0** (heuristic); Slab 23756 (SReclaim 4908); **`/` tmpfs 121224 used ≈ Shmem** (static OS root); sockets+wrappers+pidfiles present; nsftp=2 | findings F12 |
| E15a | sys-usb console: open 1 synthetic session `socat UNIX-CONNECT:vchan-saphir-av-clamav.sock EXEC:"sleep 10" &`, sample DURING, `kill $CP`, sample POST | +1 session → sftp-server PID 5166 state `S` RSS 592 kB (**spawns healthy, no stall**); **Shmem unchanged 121540**; MemFree −112 kB; Committed_AS +5760 kB; **clean teardown** (count/Committed_AS back to baseline) | findings F12, H8 |
| E15b | sys-usb console: 5× `timeout 3 socat UNIX-CONNECT:<clamav.sock> EXEC:"sleep 2"` (foreground open/close), meminfo+count sampled between | all **rc=0**; **Shmem pinned 121540**; **nsftp pinned 2**; MemFree 133844→132784 (~1 MB, noise); Committed_AS oscillates 206008–208624 → ~208032; **no accumulation, no stall** | findings F12, H8 |
| E16 | clamav DomU console (root shell): `mount \| grep media/usb`; `timeout 6 df -k /media/usb`; `timeout 6 stat -f /media/usb` | mount healthy `fuse.sshfs(ro,...)`; **df rc=0** (instant, no hang); stat rc=0; df shows root-tmpfs stats (no-disk fallback) ⇒ **appliance clean, no live hang** | findings F12 |

## Notes
- Log timestamps: `[YYYY-mm-dd HH:MM:SS]` host-local; embedded `"datetime"` JSON ~1h earlier.
- `xenstore ls -R` invalid on this host; iterate children manually.
- Vchan keys under `/local/system/vchan/<domain>/<channel>`.
- Plan-Mode: no shell redirects; persistence via write tool.