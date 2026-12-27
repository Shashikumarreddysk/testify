# Testify

Testify compares two Git revisions and runs reviewed QA journeys on isolated
web builds. It runs locally with Python, Git, tar and Playwright. The CLI
uses no model API. An optional [Agent Skill](src/qa_engine/skill/SKILL.md)
helps a coding agent plan tests from a restricted historical export.

## Quick start

Use Python 3.10 or newer in a virtual environment.

```text
python -m pip install .
python -m playwright install chromium
qa-intelligence doctor
qa-intelligence demo --output demo-report
```

The CLI also supports installed Chrome or an explicit executable via
`--chromium PATH`. Use a fresh output directory each time. The synthetic demo
runs three same-build controls and one comparison. Set `--controls 20` for
the longer repeatability check. Each server has its own in-memory store.

Open **demo-report/issues.docx** in Word. It contains the failed step, the
path to reproduce it, what happened, and the screenshot. The demo catches
a profile update that appears to save but disappears on reload.

The default output contains only the Word document. Use `--keep-evidence`
when debugging to retain the underlying screenshots, browser traces, and
step records in the details folder. The demo exits 0 when all acceptance
checks pass, including detection of the seeded failure.

## Historical QA planning

Choose an authorized repository and an already-tested change. Use the full
commit hashes and requirements available at the time. Keep the QA results
with the reviewer until the plan is complete.

```text
qa-intelligence prepare --repo ../app --base BASE_SHA --head HEAD_SHA --requirements ../requirements.md --output ../private-case
qa-intelligence query --run ../private-case ProfileForm
qa-intelligence validate-plan --run ../private-case
```

Use a new folder under a private parent outside the source repository.
Inspect both archives and the diff for secrets, sensitive data, submodules,
LFS pointers and archive exclusions. Grant the planning agent access only
to the reviewed export. The plan must cite existing lines and explain gaps.

For optional graph retrieval install `graphifyy==0.9.134` and add `--graph`
to query. It uses local code-only extraction and caches results by tree,
version and commit. Confirm inferred edges against source. The source search
also works without Graphify.

## Skill installation

```text
qa-intelligence install --agent all --scope project --dry-run
qa-intelligence install --agent all --scope project
```

Choose copilot, antigravity, codex, claude or all. Personal scope uses the
home directory. The installer refuses existing destinations and writes hashes.
For a skill-only setup copy the skill directory and plan.schema.json together.
Install paths are implemented. Host discovery and invocation require separate
verification in each client.

## Reviewed execution

See [execution contract](docs/execution.md). Use synthetic accounts, approved
origins, separate seeded stores and controlled external integrations. Keep
raw evidence local. The current runner supports one reviewed journey per
fresh pair. It needs a compatible version endpoint and precondition read.
The demo exercises bounded menu discovery on its own UI. General framework
route discovery, automatic environment provisioning and migration testing
need application-specific adapters.

## Verification status

Local checks used Windows, Python 3.13, Chrome 158, Playwright 1.62.0 and
Pillow 13.0.0. The demo passed 20 unchanged-build repetitions and detected
the deliberate persistence defect. This is synthetic evidence. Real-app
accuracy, blind reviewer scores, cross-platform runs and host compatibility
are pending. See [contributing](CONTRIBUTING.md) and [security](SECURITY.md).
