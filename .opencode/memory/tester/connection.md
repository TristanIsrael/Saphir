# Connection procedure — Saphir test appliance

**Status as of 2026-12-12: PARTIAL — host reachable, authentication unresolved.**

## Known facts (verified 2026-12-12)

- Hostname `saphir` resolves via Tailscale/mDNS to
  `saphir.tail01428a.ts.net` → `100.95.130.25`; ICMP reachable (~100 ms RTT,
  consistent with remote tailnet node, not LAN).
- `~/.ssh/known_hosts` contains an entry for `saphir` (ssh-ed25519) → SSH was
  used against this hostname before.
- User shell history shows repeated `ssh admin@saphir` and `ping saphir`
  → established access user is `admin`.
- Tester agent permissions (`.opencode/agents/tester.md`, 2026-12-07) record
  user-approved tester autonomy on "the dedicated test appliance" with
  `ssh *` / `scp *` auto-allowed.

## Verified 2026-12-12 (this session)

- `tailscale status`: `saphir` = **linux** node on TristanIsrael's tailnet,
  idle, tx/rx traffic present; `tailscale ping` pong in ~168 ms. It is a real
  machine, not a VM alias.
- `ssh -o BatchMode=yes admin@saphir` → **Permission denied
  (publickey,password,keyboard-interactive)**.
  The Mac's agent key (`id_rsa`, SHA256:Y2YiCjDM7VLKrB7pCi4k6l7XohhkwYSBHeGAxmLb6xM)
  was offered and rejected. Server accepts publickey + password/keyboard-interactive.
- No `saphir` entry in `~/.ssh/config`; no entry in `/etc/hosts`
  (resolution is mDNS/Tailscale).
- Local tools available for follow-up: `sshpass`, `expect`, `tailscale` CLI.

## TODO once credentials are provided

1. Confirm `ssh admin@saphir` works; record auth method (key vs password) in
   this file WITHOUT the secret (password location: env var or operator prompt
   only — never in files).
2. Identify what the `saphir` tailnet node actually is: Dom0 of the appliance,
   or a jump host in front of it. Record hostname/OS/Xen presence
   (`xl list`).
3. Determine the access path to DomU `saphir-av-eset` from there:
   - `xl console <domid>` (serial console), or
   - network path if the testbed DomU has one (unlikely in production
     topology — DomUs have `vif=[]`).
4. Record container state check: `lxc-info -n saphir-container-eset`.
5. Determine USB disk presence and label (`ls /media/usb` on sys-usb / DomU).

## Prerequisites

- macOS host with Tailscale up (name resolution for `saphir`).
- SSH client; credentials per operator (NOT stored in this workspace).
- Physical operator on-site for USB replug (scenarios A/B/C) unless the
  testbed has automated USB switching (unverified — ask).

## Known problems

- Key auth rejected for `admin` as of 2026-12-12 15:5x UTC. Possible causes:
  key rotated/removed on appliance, password-only auth, or different user.
  **Do not guess credentials — ask the operator.**
