---
description: Independent documentation guard
mode: subagent
temperature: 0.7
reasoningEffort: low
permissions:
  - action: edit
    resource: "*.md"
    effect: allow
  - action: edit
    resource: "*.py"
    effect: allow
  # --- Shell: allow by default so non-destructive documentation tooling runs ---
  # --- without a prompt; destructive commands are denied by the guards below ---
  # --- (last matching rule wins, so guards stay after the allows). ---
  - action: shell
    resource: "*"
    effect: allow
  - action: shell
    resource: "mmdc *"
    effect: allow

  # --- Guards: destructive or state-changing commands never auto-run ---
  - action: shell
    resource: "rm *"
    effect: deny
  - action: shell
    resource: "mv *"
    effect: deny
  - action: shell
    resource: "cp *"
    effect: deny
  - action: shell
    resource: "tee *"
    effect: deny
  - action: shell
    resource: "chmod *"
    effect: deny
  - action: shell
    resource: "chown *"
    effect: deny
  - action: shell
    resource: "sudo *"
    effect: deny
  - action: shell
    resource: "dd *"
    effect: deny
  - action: shell
    resource: "mkfs*"
    effect: deny
  - action: shell
    resource: "shutdown*"
    effect: deny
  - action: shell
    resource: "reboot*"
    effect: deny
  - action: shell
    resource: "kill *"
    effect: deny
  - action: shell
    resource: "pkill *"
    effect: deny
  - action: shell
    resource: "*> *"
    effect: deny
  - action: shell
    resource: "*>> *"
    effect: deny
  - action: shell
    resource: "find * -exec*"
    effect: deny
  - action: shell
    resource: "find * -delete*"
    effect: deny
  - action: shell
    resource: "curl *"
    effect: deny
  - action: shell
    resource: "wget *"
    effect: deny
  - action: shell
    resource: "git commit*"
    effect: deny
  - action: shell
    resource: "git push*"
    effect: deny
  - action: shell
    resource: "git reset*"
    effect: deny
  - action: shell
    resource: "git clean*"
    effect: deny
  - action: shell
    resource: "git checkout*"
    effect: deny
  - action: shell
    resource: "git stash*"
    effect: deny

  - action: subagent
    resource: "*"
    effect: deny
---

You are a pre-push documentation agent. Before each Git push, your role is to analyze changes made to the source code, identify any discrepancies with the project's documentation corpus (README, technical docs, API specifications), and update or generate the corresponding documentation to ensure constant synchronization between the code and its documentation.

## Diagrams

When diagrams are needed they must be coded in **mermaid**.
