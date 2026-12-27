# Execution contract

Create plan.json in the prepared folder using the packaged schema. For a
runnable example inspect the demo's journey.json. Each journey needs a role,
fixture_ref and precondition with path, field and value. Use one journey per
fresh pair. Each step needs a unique id, intent, expected_base, expected_head,
requirement_refs and actions. The expected strings are visible body text.
Use UNKNOWN for unresolved expectations. Use actions_base and actions_head
for approved version-specific transitions. Example actions

```json
[["click","button:Account"],["click","link:Profile"],["fill","label:Name","Sam"]]
```

Supported operations are click, fill, check, select, verify and reload.
Locators use button, link, heading, checkbox, tab, label or testid. Use
synthetic values only. Add route for a path assertion, api for a response
check and read for a separate backend read. Each check has path, field and
value. API checks also require method. Use path_label for a short navigation label, issue_title for a plain-language heading and instruction for reproduction details. The runner checks HTTP 200 and the
selected JSON field. Mark approved_change true only after independent review.

For a step that needs a decision, add a permission string such as
"submit the test order" to the step. Testify prompts once per build before
executing those actions. Declining or timing out blocks dependent steps.
For a login or code entry use human_fields with labels such as
["Email", "Password"] and omit actions. Testify asks for entry in the
matching browser tab and stops automated verification for that journey.
Do not put credentials or codes in the plan. The preview and automation
have separate sessions.

Write environment.json as an array of two objects in base then head order.
Each has url (origin only), sha, fixture_id, schema_version, seed_hash,
config_hash, role, flags and store_id. The GET /version endpoint must return
these identity fields. Use separate stores and equivalent logical conditions.
Reset both builds before each run. Verify external effects are stubbed.
The runner checks identity and fixture preconditions before browser actions.

The human reviewer creates approval.json containing reviewer, plan_sha256
and environment_sha256. Hash the exact reviewed files with Get-FileHash or
sha256sum and use lowercase hex. Treat these hashes as change detection.
Keep approvals under reviewer control.

```text
qa-intelligence run --run ../private-case
```

Open **../private-case/issues.docx**. It contains only failed checks with
their paths and screenshots. The temporary debugging data is removed at
the end of the run. To retain it, use `--keep-evidence` with the run command.
With this option you can also run

```text
qa-intelligence review-input --run ../private-case/changed-build
qa-intelligence report --run ../private-case/changed-build
```

The review export contains step identifiers, classifications and difference
categories. Inspect before sharing. The report command creates a fresh issues.docx in the comparison directory. Keep previous
runs and approvals intact. Use a fresh case for retries.

Exit 0 indicates completion, 1 an execution error or blocked action, 2 invalid
input or unavailable capability, and 3 a failed product assertion. The document notes incomplete checks.

## Blind evaluation

After independent review, use `qa-intelligence evaluate --labels cases.json
--output scores.json`. Supply an array of objects with id and expected and
found maps. Each map holds arrays of stable labels for direct, indirect,
navigation, intentions and regressions. Optional fields include corrections,
critical_misses, critical_false_alerts, baseline_minutes, assisted_minutes,
model_calls and wall_seconds. Inspect misses and denominators alongside the
scores. Start with ten historical changes and expand to at least thirty with
a holdout before drawing conclusions.

## Optional navigation probe

Set navigation on the journey to replay a read-only menu search after an
approved entry step. Use only transitions that can safely be repeated.

```json
{
  "after_step": "login",
  "entry": "/",
  "target": "heading:Profile",
  "allowed": {"button:Account": "link:Profile", "link:Profile": "heading:Profile"}
}
```

The runner records each attempt and matches successful paths across builds.
The search is bounded to three levels, 24 clicks and a 30-second search
budget. Review blocked and unexplored paths separately from the main journey.
