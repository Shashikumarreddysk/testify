# Historical QA workflow

Use the packaged plan.schema.json. Record schema_version 1, base_sha and
target_sha from the manifest. Give every change an ID, source_refs such as
head:src/profile.py:42, old_behavior, new_behavior and disposition test,
exclude or gap. Explain exclusions and gaps. Link surfaces to change_ids,
route, DIRECT or INFERRED status and reason. Cover risk, roles and fixtures.

For each journey include role, priority, data, real entry point and ordered
steps with intent, expected_base, expected_head and requirement_refs.
Cover boundaries, permissions, persistence, API results and controls.
Use UNKNOWN for unsupported expectations. Record unexplored surfaces in gaps.
Do not inspect later history or withheld QA notes. Record reviewer corrections,
elapsed time, misses and unsupported claims after the blind review.

Start with endpoint hunks and query --limit 8. Expand when a dependency or
source reference is unresolved. Do not truncate the approved scope.

Only execute approved actions. Keep raw screenshots and traces local. Never
include credentials, personal data or arbitrary browser scripts in plans.
Use the manual checklist for any unresolved paths. Request independent review
of critical findings before any release decision.
