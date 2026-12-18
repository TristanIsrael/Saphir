# Plan

1. [x] Verify appliance SSH + console-interact availability
2. [x] T1.1 odscan with directory arg /media/usb/EASYROMS/amiga (single arg), timing via /proc/uptime — DONE: rc=10, ~32 s
3. [x] T1.2 lslog session queries on returned log_name — DONE: target=directory, Scanned=1306, NotScanned=3, per-URI attribution
4. [x] T1.3 throughput comparison vs 8.45 s / 192-file batch baseline — DONE: dir ~32 s vs batch 8.45 s (~3.8x slower)
5. [x] T1.4 negative test: nonexistent path — DONE: rc=100 + stderr message
6. [x] T1.5 odscan --list-profiles — DONE: @In-depth scan, @Smart scan
7. [x] T1b extra: 2nd dir scan (timing stability 31.8 s) + container/DomU /tmp shared (same fs)
8. [x] T1c extra: dir scan with EICAR → rc=1, detection attribution, auto-clean "Cleaned by deleting"
7. [~] T2 ClamAV DomU state (up? containers? clamd running? USB visible? versions) — in progress
8. [ ] T3 clamdscan --help / --version; capability matrix; product scan script inspection
9. [ ] T4.1 8-file single-invocation timing + output formats (default + --stdout)
10. [ ] T4.2 directory scan behavior (recursion, output, timing)
11. [ ] T4.3 exit codes: clean / EICAR (then delete) / damaged DragonStrike zip
12. [ ] T4.4 abort behavior: SIGINT/SIGTERM mid-scan on larger target
13. [ ] T4.5 concurrency quick check (2-3 parallel clamdscan)
14. [ ] T5 final report + cleanup confirmation

Status: step 1 done.