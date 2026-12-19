# User Governance Decisions Log

> **Scope**: User governance decisions that establish project workflow and policy.
> **Rule**: Each entry records the date, branch/work context, decision, and rationale. These decisions are binding on project governance.

---

## Version Bump Timing (2026-12-19)

**Date**: 2026-12-19  
**Context**: During the N-6 fix discussion on branch `feat/batch-analysis`  
**Decision**: Package/component versions (`pyproject.toml` and APKBUILD `pkgver`/`pkgrel`) are bumped **ONLY** when cutting a new branch from `main`. Working within the same branch, or within a branch derived from another branch, does NOT trigger version bumps.  
**Rationale**: Version bumps are branch-start actions, not per-commit actions. This prevents unnecessary version churn during active development on feature branches.  
**Interaction with existing rules**: The coherence requirement (pyproject.toml ↔ APKBUILD versions must match) still applies whenever a bump does happen. The existing MAJOR.MINOR.PATCH scheme (patch = bug fix, minor = new feature, major = maintainer only) remains unchanged.  
**Original statement (French, verbatim intent)**: "Globalement il n'y a pas de raison de bumper les versions lorsqu'on travaille sur une même branche ou une branche dérivée d'une branche. On ne bumpera les versions que lorsqu'on tire une branche depuis main."

**Implementation status**: The branch-timing rule has been added to the AGENTS.md "Build" section (pending commit). No source code or package configuration was modified.

**Affected documentation**:
- `AGENTS.md` — Build section (timing rule added)
- `docs/development/building.md` §6 — existing versioning rules unchanged; the branch-timing rule governs when to apply them
