# Safecor divergences & anomalies tracker

> **Purpose**: track divergences and anomalies noticed in **Safecor** while working on
> Saphir (analysis / refactoring). These entries are to be **handled in the Safecor
> project** (doc, code, or behaviour), *not* in Saphir.
>
> Saphir keeps working around them; this file is the bridge back to Safecor.
> Do **not** resolve them here — just log them with enough context to act on them in Safecor.

## Entry format

```
### [YYYY-MM-DD] <short title>
- **Type**: doc | code | behaviour | protocol | topology
- **Where**: <file / section / line>
- **Description**: <what is wrong or unexpected>
- **Saphir impact**: <how it affects Saphir, if any>
- **Status**: open | resolved
```

## Open

### [2026-10-28] Obsolete `Python-api.md` wiki page
- **Type**: doc
- **Where**: `Saphir.wiki/Python-api.md`
- **Description**: The page is explicitly marked *"Obsolete / Work in progress"* and
  describes the old "panoptiscan" socket-based API (sockets under
  `/var/run/panoptiscan/*-msg.sock`, `global.conf`), not the current MQTT-based
  `safecor` API.
- **Saphir impact**: none for the refactoring, provided the current API is read from the
  repo code (`Saphir/python/lib/src/safecor/`). Risk of misleading readers.
- **Status**: open — consider archiving the page or replacing it with a pointer to the
  current API.

### [2026-12-03] v2 local broker unauthenticated (dev line)
- **Type**: behaviour
- **Where**: Safecor v2 test channels — local development broker (TCP `localhost:1883`,
  `allow_anonymous`)
- **Description**: the v2 local broker accepts anonymous, unauthenticated connections.
  Hardening is planned on the Safecor side. Already referenced by the
  `migration-safecor-v2.md` risk table (§7, "v2 local broker unauthenticated (dev line)")
  since the phase 0/5 planning (2026-11-24/25), but the entry was never written here.
- **Saphir impact**: none on the appliance (the platform broker is the production path);
  the DEVMODE test broker is local and single-user.
- **Status**: open — Safecor-side hardening (dev line only).

### [2026-12-03] `restart_domain` contract: non-forced restart of business domains refused
- **Type**: behaviour
- **Where**: Safecor `protocol.md` §`system/workflow/restart_domain` (2026-12-02) /
  `_dom0_controller.py`
- **Description**: since the 2026-12-02 Safecor docs update, a non-forced
  `restart_domain` is refused for **business** domains (only **core** domains
  self-restart; `forced=true` is the only way Dom0 reboots a business domain).
  Saphir's `reset()` issues a non-forced restart of the AV domains (business),
  which this contract breaks — the reset phase can no longer bring the AV
  domains back.
- **Saphir impact**: `ApplicationController.reset()` (non-forced restart of
  `sys-usb` + the AV domains) is broken at the contract level on the updated
  Safecor line (to be confirmed at runtime on the appliance in phase 6).
  Saphir keeps the non-forced calls; no Saphir workaround is applied.
- **Status**: open — classified as a Safecor-side interface regression; the fix
  is owned on the Safecor side (user-confirmed 2026-12-03). Once fixed, re-align
  Safecor run-20 §4 (simultaneous reboot scenario) and the `protocol.md` note.

## Resolved

_(none yet)_
