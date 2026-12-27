# Testify token audit

Testify runs the browser, compares evidence and writes reports locally.
These operations make zero model calls. A host agent can spend tokens to
plan the test, choose actions, read results and explain findings. An agent
that runs its own Playwright script and returns a short result can also
keep its token use low.

## What was measured

These are text counts from local workflows, using tiktoken 0.14.0 and
o200k_base. Two audit runs reproduced the browser and review counts.
The counts cover only the named text, without message wrappers, prior
conversation, provider instructions, images, reasoning or answer generation.
They are not measured charges for any provider.

| Task | Broader text | Focused text | Verification |
| --- | ---: | ---: | --- |
| Find Permissions in both local Vikunja API documentation pages | 304,034 full accessibility trees | 701 default control lists, 39 matching control lines | Both versions navigated to the Permissions section and showed its heading at the top. |
| Compare the six-step profile journey on two builds | 416 across 12 accessibility snapshots | 62 brief review | Five equivalent passes, one regression on reload. |
| Review that same profile result | 9,854 across both run logs and the comparison | 342 sanitized findings, 62 brief review | The brief retained the failed step, both statuses, classification and difference categories. |
| Find the seeded Flaskr edit defect | 1,539 for two full source files | 166 for the endpoint diff | The update removed the body assignment. The browser and backend read verified the lost edit. |

The rows are alternative views of the same work. Do not add them together.
The large Vikunja tree was an intentionally broad example. It does not
represent what a specific assistant normally reads. A focused control list
is enough to select an already named destination. It cannot replace a full
accessibility audit.

The profile run created 42 PNGs locally. Opening the Word report locally
uses no model input. Attaching a screenshot to a model request adds visual
input, with a cost that depends on the model, resolution and detail. The
Word report has 61 text tokens excluding the image. The live browser
preview sends frames to the local viewer, not to an AI service.

The skill text measured 458 tokens, with 401 more for the website guide
or 246 for the historical guide. For a small one-off task, the setup can
exceed the text saved. A repeatable test can run locally without loading
these instructions again. Keep the instructions stable for caching.

## Provider differences

- **ChatGPT and Codex** use plan allowances. Credit rates for eligible
  Codex usage depend on model, speed, uncached input, cached input and
  output. Included usage can be shared depending on plan. See the
  [rate card](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business).
  ChatGPT subscriptions and [API billing](https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform)
  are separate.
- **Google Antigravity** has model-group quotas and eligible credit overages.
  Check /usage or /quota in the [Antigravity CLI](https://antigravity.google/docs/cli/commands/usage/).
  The [Gemini tokenizer and usage fields](https://ai.google.dev/gemini-api/docs/tokens)
  differ from this local text count.
- **GitHub Copilot** uses model-specific AI credits for eligible chat and
  agent work. One request can trigger multiple calls. Use the VS Code
  session information and Agent Debug Logs where available. See
  [GitHub billing](https://docs.github.com/en/copilot/concepts/billing-and-usage/individuals/billing)
  and [VS Code usage](https://code.visualstudio.com/docs/agents/guides/optimize-usage).
- **Testify** has no model billing of its own. Its optional agent uses the
  selected host's allowance. Count host instructions, tool definitions,
  history, user prompts, evidence, responses, reasoning and retries.
  [OpenAI token categories](https://help.openai.com/en/articles/4936856-understanding-and-counting-tokens)
  and [image inputs](https://developers.openai.com/api/docs/guides/images-vision)
  describe the distinction between text, reasoning and visual input.

A context meter measures how much fits in the active conversation. A
quota meter measures consumption against a plan. Cached input is a subset
of input, and reasoning is already part of output when reported that way.
Avoid double-counting either category.

## Efficient review

1. Prefer a known goal and exact expectation. Use `inspect URL --focus NAME`
   and broaden it when the candidate is absent or ambiguous.
2. For a Git change, read the endpoint diff and relevant source lines first.
   Use `query --run CASE SYMBOL --limit 8` and check the omitted count.
   Expand as needed to trace dependencies.
3. Execute reviewed tests locally. Use `run --run CASE --brief` to emit
   exceptions and the number of equivalent passes without saving raw logs.
   With retained evidence, use `review-input --run COMPARISON --brief`.
4. Keep the full issue Word document. Review the relevant screenshot and
   expectation when a verdict is uncertain. Do not infer intent from a
   pixel difference or suppress a blocked or unknown result.

## Reproduce locally

Use an environment with Testify and a compatible Chromium browser. Install
tiktoken only for this optional audit. The Vikunja option expects the two
local test builds on ports 3456 and 3457. The Flaskr option expects the local
pilot branch with the deliberately changed update query.

```text
python -m pip install tiktoken==0.14.0
python examples/token_audit.py --flaskr ../testify-flaskr --vikunja
```

Omit either option for a standalone profile audit. Pass `--demo-run PATH`
to reuse a demo created with `--keep-evidence`. Raw counts can vary with
timestamps, browser versions and changing page content.

To measure a host's total consumption, compare the same model, reasoning
setting, account, test fixture and expected result in separate fresh chats.
Run each scenario directly and with Testify at least three times, alternating
order. Record input, cached input, output, reasoning if available, tool calls,
credits or quota change, elapsed time and verified outcomes. Compare medians
only when both workflows found the same issues and reported the same gaps.
Record unavailable fields as unknown. Do not convert a quota percentage into
tokens or compare different providers' credits as if they were equivalent.
