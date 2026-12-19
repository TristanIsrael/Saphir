# Saphir Project Memory Index

> **Purpose**: Persistent knowledge base maintained by the Memory Manager subagent.
> **Scope**: Verified facts, lessons learned, and open questions extracted from investigation sessions and development work.
> **Constraint**: This directory is agent-maintained memory. It **references** — never duplicates — the authoritative documentation under `docs/architecture/`, `docs/development/`, `docs/specifications/`, and `docs/plans/`. Investigation artifacts live in `.opencode/investigations/` and are referenced by path, not copied.

## Files

| File | Concern |
|------|---------|
| [`current.md`](current.md) | Recent verified fixes, active work, package/CI impact, links to authoritative docs |
| [`lessons-learned.md`](lessons-learned.md) | Verified reusable patterns, procedures, and anti-patterns |
| [`unresolved.md`](unresolved.md) | Open questions, untested hypotheses, backlog items — explicitly NOT confirmed |
| [`decisions.md`](decisions.md) | User governance decisions that establish project workflow and policy |

## Related Authoritative Documentation

| Concern | Location |
|---------|----------|
| Architecture decisions (ADR) | [`../architecture/decisions/`](../architecture/decisions/) |
| Component references | [`../architecture/components/`](../architecture/components/) |
| Configuration management (boot services, lazy start) | [`../architecture/configuration-management.md`](../architecture/configuration-management.md) |
| Development guides (build, CI, testing) | [`../development/`](../development/) |
| Migration plan (v2) | [`../plans/migration-safecor-v2.md`](../plans/migration-safecor-v2.md) |
| Project status & backlog | [`../project-status.md`](../project-status.md) |
| Security model | [`../security/security-model.md`](../security/security-model.md) |
| Security audit (SPH-101, SPH-201/202) | [`../security/audits/security-2026-12-09/`](../security/audits/security-2026-12-09/) |
| Investigation artifacts | `.opencode/investigations/` (referenced by path only) |
