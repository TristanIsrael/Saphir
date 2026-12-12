# Objective — ESET LXC container never starts (USB mount readiness)

Explain why `saphir-container-eset` never starts in Saphir:
`saphir-av-eset.post-install` polls `/proc/mounts` for ` /media/usb ` for only
60 s then `exit 1`, with no retry and no boot-time service.

## Scope / constraints

- STRICTLY read-only static analysis; no modifications to Saphir or Safecor
  trees (investigation workspace writes only).
- No appliance access. Sources: Saphir `version-4` (this tree) and Safecor
  `version-2` (`/Users/tristanisrael/Documents/Sources/Safecor`).
- Cite evidence as file path + line numbers; distinguish confirmed facts from
  hypotheses.
- Prefer Saphir-side-only fixes (Safecor is a consumed dependency); state if a
  Safecor-side change is unavoidable/better.
- Deliver: `/media/usb` readiness timeline, available readiness signals,
  boot-time startup reality, evaluation of fix options A–D, recommendation,
  open questions.

## Deliverables

- `findings.md` — evidence base F1–F12 with citations.
- `hypotheses.md` — hypothesis register H1–H5 + option matrix.
- `report.md` — final report for the Coordinator.