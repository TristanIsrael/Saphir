# Objective: AV engine capabilities investigation (ESET odscan + ClamAV clamdscan)

## Problem statement
Inform an architectural redesign of Saphir's AV scanning layer (batch/multi-file scans
and whole-directory scan targets). Determine what the two AV engines' CLI tools can do
on the production appliance.

## Scope
- T1: ESET `odscan` with a DIRECTORY target (whole-disk/partition scenario) in DomU
  `saphir-av-eset` / LXC `saphir-container-eset`.
- T2: ClamAV DomU (`saphir-av-clamav`) state (containers, clamd running?, USB visible?).
- T3: `clamdscan` CLI capabilities (multi-file, directory, list-file, output formats,
  exit codes, daemon vs standalone).
- T4: `clamdscan` functional tests (timing, output, exit codes, abort behavior,
  concurrency) on the USB corpus (read-only) or tiny /tmp copies.
- T5: Structured summary report.

## Environment
- Appliance `saphir` (Alpine host, multi-VM Safecor), up ~16h, no reboot.
- USB disk READ-ONLY at `/media/usb/EASYROMS` inside `saphir-av-eset` DomU;
  corpus `/media/usb/EASYROMS/amiga` = 192 .zip files, ~459 MB.
- ESET odscan license "Not activated" but returns verdicts.
- av-controller.py in saphir-av-eset DomU is KILLED with no supervisor — DO NOT restart.
- Known ESET facts (do NOT re-test): multi-file batch works, rc 0/1/10, lslog CSV
  attribution, ~0.066 s/file marginal, max 5 concurrent scan procs, one deterministic
  damaged archive ("Advanced Dungeons & Dragons - DragonStrike ... (v1.0).zip").

## Constraints
- NON-DESTRUCTIVE. Temp artifacts only in local exp dir and /tmp on appliance.
- No product code/config/doc/memory changes. No pytest on workstation.
- No reboots. av-controller stays killed. EICAR files must be deleted after tests.

## Investigation dir
.opencode/investigations/av-engine-capabilities/
Long logs: /private/var/folders/ph/ckhh2rkx24dcxpb7mbs6002r0000gn/T/opencode/exp/