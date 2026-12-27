---
name: qa-intelligence
description: Plan manual QA for a historical Git change using an isolated Testify export.
---

# QA change planning

Work only in the supplied case folder. Read manifest.json, requirements.md,
files.txt and change.diff. Inspect both source trees without executing code.
Trace changed and deleted symbols to routes, callers, permissions, API consumers
and tests. Identify shared dependencies and relevant unchanged controls.

Produce plan.json and a manual checklist. Include schema_version 1, base_sha
and target_sha from the manifest, and arrays named changes, surfaces, journeys
and gaps. Give each change an ID, old and new behavior and side-specific
path and line references. Link each surface to change IDs and explain direct
or inferred impact, risk and affected roles.

For each journey specify role, fixtures, priority and steps from a real entry
point. Include expected_base, expected_head and requirement_refs per step.
Cover negative cases, boundaries, persistence, API checks and evidence to
collect. Mark unsupported expectations UNKNOWN and record missing coverage.
Keep predictions distinct from observations.
