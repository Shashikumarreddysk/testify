# Testify

Testify is a local QA tool for reviewing changes between two Git commits. It aims to help reviewers identify affected screens and services, plan user journeys, and compare evidence from two application builds.

## Development status

The CLI exports a historical case for the [QA planning skill](skills/qa-intelligence/SKILL.md). Plan validation, paired browser execution, comparison reports, and navigation discovery are planned.

## Prepare a case

Install Git, tar and Python 3.10 or newer. From this checkout run the following with your own paths and full commit IDs.

```text
python -m pip install .
qa-intelligence prepare --repo ../app --base BASE_SHA --head HEAD_SHA --requirements ../requirements.md --output ../private-case
```

Use a new folder under a private parent outside the source repository. Inspect the exported trees and diff for sensitive material, missing submodules, LFS pointers and archive exclusions before sharing. Restrict the planning agent to the reviewed export.

## First pilot

Choose an authorized repository and a previously tested change. Collect the full base and head commit IDs and the requirements available at the time. Keep historical QA results with the reviewer until the plan is complete. Record missed cases and unsupported assumptions during review.

For browser testing, use synthetic data and independent stores or a verified reset between runs.

## Requirements

Git and Python 3.10 or newer. The planned browser stage uses Playwright and Chromium.
