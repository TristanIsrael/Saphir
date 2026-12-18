# Plan

1. [x] Verify appliance SSH + console-interact availability
2. [x] T1.1 odscan directory target — rc=10, ~32 s (192 zips/1306 objects)
3. [x] T1.2 lslog per-file attribution via log_name — CONFIRMED
4. [x] T1.3 throughput vs 8.45 s batch baseline — dir ~3.8x slower
5. [x] T1.4 nonexistent path — rc=100
6. [x] T1.5 profiles — @In-depth scan, @Smart scan
7. [x] T1b timing stability (31.8 s) + /tmp shared DomU/container
8. [x] T1c EICAR in dir — rc=1, auto-clean "Cleaned by deleting"
9. [x] T2 ClamAV DomU state — clamd direct in DomU, 1.4.7/28208, USB at /media/usb
10. [x] T3 clamdscan CLI matrix — --file-list/--multiscan/--stdout/stdin; rc 0/1/2
11. [x] T4a functional matrix — batch 3.15 s, EICAR rc=1, damaged zip rc=0
12. [x] T4b dir scan (23.2 s, single OK line), abort SIGTERM rc=143, 3-way concurrency
13. [x] T4c permissions probe — clamav in safecor group; root cp copies denied
14. [x] T4d 8-way concurrency (0.35 s), killall -9 abort (clamd survives), id clamav
15. [x] T6 lslog mid-scan — v2/v3/v4; CONFIRMED: log_name at ~2 s, NO partial
    per-file results mid-scan ("Invalid response"), full results only at end (2 runs)
16. [x] T7 lxc-attach ARG_MAX — DomU 131072/container 2097152; ~10k paths OK,
    13k fails rc=126; single arg 100 KB OK / 200 KB fails (MAX_ARG_STRLEN 128 KB)
17. [~] T5 final report + cleanup — report.md next, then appliance /tmp cleanup

Status: all experiments done; finalizing report + cleanup.
