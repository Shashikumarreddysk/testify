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

## Check a website without a repository

Start from a URL you are authorized to test. The CLI reads visible headings
and controls from the running page. The site does not need a version endpoint
or an app-specific adapter. For example, with the local Vikunja releases:

```text
python -m qa_engine.cli inspect http://127.0.0.1:3457/api/v1/docs
python -m qa_engine.cli check http://127.0.0.1:3457/api/v1/docs --against http://127.0.0.1:3456/api/v1/docs --go-to Permissions --expect Permissions --output evidence/permissions.docx
```

Use --go-to for a named link, menu item or tab. Testify can open a unique
navigation menu when the destination is hidden. Repeat --via ROLE:NAME for
reviewed steps. Use --search "searchbox:Search" "blue" to test a filter,
--width 390 for a narrow viewport, and --watch for a live preview.
Each check uses an isolated browser. The report includes failure screenshots
and explains blocked checks. Choose a new output path for each run.

Use **Tasks: Run Task** in VS Code to inspect a URL, check visible text or
watch the demo. In Copilot Chat, use **/testify** with a goal and expectation.
For Codex and Copilot, install the shared skill using the commands below.
The host can use VS Code browser tools when available, and otherwise use
the CLI. See the [website workflow](src/qa_engine/skill/references/website.md).

Website checks restrict requests to same-origin GET and HEAD. Login, external
content, write operations, ambiguous controls, closed shadow roots and
canvas-only views may need a person or a reviewed app-specific journey.
Checking two URLs compares observable results. A verified deployment comparison
still requires the paired workflow and build identity checks.

## Token usage

See [the local measurements and comparison procedure](docs/token-usage.md).
Use `inspect URL --focus NAME`, `query --run CASE SYMBOL --limit 8` and
`review-input --run COMPARISON --brief` to limit agent context. These options
preserve local evidence and do not require a model API key.

## VS Code browser tabs

Install the local companion extension once from the checkout.

```text
python vscode/package_extension.py
code --install-extension build/testify-tabs-0.1.4.vsix
```

Choose **Testify: Preview Demo in Browser Tabs** in the Command Palette or
run `python -m qa_engine.cli preview` in the VS Code terminal to open two interactive
demo tabs. Enter **demo** in the Account field. Press Ctrl+C to stop both
servers. For existing environments use **Testify: Open Builds in Browser
Tabs** in the Command Palette and select environment.json.

A reviewed run launched from the VS Code workspace requests the same two
tabs. The automated checks use separate headless sessions so manual clicks
do not interfere with the run. The tabs are interactive views of the builds,
not a replay of the automated steps. Use isolated test accounts and avoid
changing the fixtures while a run is in progress. If the companion is missing,
the checks still run in the background. No external browser window is opened.

## Watch navigation and typing in VS Code

Run either command in the Testify workspace with the companion extension
installed. The second requires the local Vikunja test server on port 3457
and creates a disposable account and project in that test instance.

```text
python -m qa_engine.cli demo --controls 1 --watch --output demo-watch
python examples/vikunja_watch.py
```

Open **Testify | Live test**. The read-only tab shows the actual Playwright
page, a blue pointer, clicks and typed characters. The interactive app tab
has a separate session. The live view is available only during the run.
The Vikunja example starts after login and verifies task search, Kanban and
persistence. Use `--port 3456` for the previous build.

Add `--watch` to a reviewed run for a local preview of the approved steps.
Use it only with test data. The viewer hides recognized password and code
fields. It runs on loopback and does not save a video. The visible typing
deliberately slows input and can trigger per-keystroke validation.

## Review differences together

In VS Code run **Tasks: Run Task** and choose **Testify: Compare builds and
pause for review**, or use a new report folder from the terminal.

```text
python -m qa_engine.cli demo --controls 1 --review --output evidence/review-demo
python -m qa_engine.cli run --run ../private-case --review --brief
```

The **Testify | Compare builds** tab shows the previous and current browser
sessions side by side after each step. The runner pauses at a failed check
or unexpected visual or functional change. Matched and pre-approved checks
continue automatically. Small image-only shifts below 0.1% of the viewport
do not trigger a pause. The raw comparison remains available for review.

Each build shows the exact page address at the current checkpoint, including
its path, search parameters and fragment. Click a link, use **Copy**, or
select **Open both** for separate interactive tabs. The tabs use the browser's
own session. Sign in again if needed. The panel hides sensitive addresses
and links outside the approved build. Demo addresses work while the demo runs.

The local panel and VS Code notification identify the step and the type of
difference. Choose **Confirm issue**, **Expected change** or **Unsure**.
After five minutes without a decision, the result stays pending. Decisions
are separate from the automated check and its exit code. An expected change
does not turn a failed assertion into a pass.

**Test manually** lets you click either paused session or enter synthetic
text in an active field. Use it only on isolated test builds. The original
screenshots are preserved. After manual testing, remaining steps are blocked
to prevent testing against altered state. Start a fresh run to continue.

The panel runs on loopback. It sends no screenshots or review decisions to
a model. The wait requires no calls to an agent. When an agent starts the
CLI, its tool timeout and any final response depend on the host.
Use --review for the paired panel or --watch for the single live viewer.

## When a person needs to act

Testify asks before a step marked for permission. Choose **Allow once** in
VS Code for that build and step. If permission is denied or unavailable,
the action stops. When a login or verification field requires you, enter it
directly in the browser tab. Keep passwords and codes out of chat and plans.
A manual login in a preview tab stays in that tab. Testify marks the dependent
automated steps as blocked and explains what needs manual verification.

## Full-stack pilot with Flaskr

The [Flask tutorial application](https://github.com/pallets/flask/tree/3.1.3/examples/tutorial)
provides a small blog with real registration, login, post ownership and SQLite.
Use a separate local Flask checkout and Python environment with Flask 3.1.3
and Testify installed. From the Testify checkout run

```text
python examples/flaskr_pilot.py ../testify-flaskr --base 3.1.3 --head HEAD --output flaskr-report
```

The script runs backend checks for registration, login, logout, post creation,
validation, ownership, deletion and a missing post. It compares a clean
control and a candidate using disposable databases. The browser edit journey
starts with a seeded author session. Open **flaskr-report/issues.docx**.
Use a fresh output folder each time. Add `--preview` for two fresh interactive
tabs with normal registration and login. Press Ctrl+C to close the servers.

A local candidate that omits the body from the post update should produce
one issue on reload. The upstream 3.1.3 release is the clean baseline.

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
python -m qa_engine.cli install --agent codex --scope project
python -m qa_engine.cli install --agent copilot --scope project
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
