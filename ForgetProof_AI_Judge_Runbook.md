# Judge and submission runbook

## Goal and mandatory gate

The challenge awards three $1,000 prizes. Official challenge: https://dev.to/challenges/sentry-2026-12-02. Deadline December 27, 2026, 11:59 PM PST. DEV template requires actual traces, model calls, tool calls, token counts, screenshots, write-up and demo. GitHub public source is optional but valuable for reproducibility.

**Do not submit until every mandatory item is confirmed.**

- [x] Real problem supported by issue reports.
- [x] Original, reproducible agent failure harness.
- [x] 150 actual SQLite experiments, eight automated tests.
- [x] 30 actual local-model requests (22 initial, 8 follow-up), 1,327 exact measured tokens.
- [x] SDK-generated AI span envelopes and local contract test.
- [x] Hosted private review dashboard.
- [ ] User approval to create separate Sentry project.
- [ ] Set DSN and run real model trace benchmark, confirm cloud receipt.
- [ ] Screenshot Sentry's actual AI Agents, model/token details and waterfalls.
- [ ] Public demo permission, release, anonymous/access verification or record a video.
- [ ] Optional public GitHub repo, verify README and CI; code is packaged locally.
- [ ] Review DEV post's actual trace links and screenshots, remove placeholders.
- [ ] Publish one English entry with the required sentrychallenge tag.

## Cloud verification

Create an isolated project named forgetproof-ai in ashwin-5c (team ashwin) only after approval. Configure SENTRY_DSN via runtime environment. Use the local Qwen model file and execute:

```sh
python -m pip install -r requirements-local.txt
export FP_LOCAL_MODEL_PATH="$PWD/models/qwen.gguf"
# Set SENTRY_DSN through a secret manager or environment
python -m forgetproof.lab --live --trials 1 --out evidence/sentry-live.json
```

Allow time for ingestion, search the project for gen_ai.invoke_agent and gen_ai.chat. Verify trace IDs from the run output, check model usage and tool spans, and open the full waterfall. If ingestion is absent, investigate SDK/DSN/network without claiming success. Confirm Conversation grouping and capture actual screenshots; never substitute a simulated dashboard. No need to publish account-private trace links as accessible to judges: screenshots must contain only synthetic data and demonstrate the actual Sentry surface. Record links for reproducibility.

## Two-minute demo script

0:00–0:15 — “Deleting a memory is not a guarantee that a future agent response cannot retrieve it.” Open dashboard.

0:15–0:40 — Select stale writer. Show baseline immediate zero and final one; click worker snapshot and persist operations; explain the actual concurrent ordering.

0:40–1:00 — Switch guarded. Point to the blocked late write, zero final rows, and preserved unrelated record. Explain atomic revocation and write fence.

1:00–1:25 — Open Sentry AI Agents and the verified cloud trace (once captured), model span token counts, timeline and failed delete tool.

1:25–1:45 — Switch the dashboard to real-model evidence. Discuss actual model tokens, no API charges, inconclusive positive-control cases, and follow-up test. Show the failed tool skips post-delete calls.

1:45–2:00 — Explain the 150-run deterministic benchmark, all 75 false successes unsafe vs zero guarded, 50 verified and 25 rejected. Scope the claim to registered paths and synthetic trials; give link to reproducible code.

## Judging alignment

- Meaningful Sentry use: real trace events with model, tool, storage, queue and evaluation spans; errors and token counts—not logo placement.
- Clear explanation: two paired waterfalls and direct trace-linked root cause; precise definitions of verified, rejected and inconclusive.
- Originality: a memory-deletion temporal invariant instead of a generic LLM monitoring dashboard. No novelty guarantee.
- Bonus: broken tools, actual token waste and conversation grouping; claim only verified capabilities.

## Before publishing

Confirm eligibility, the one-entry rule and contest terms personally. Verify every screenshot and link, and make sure a judge without your session can use the demo. Do not include personal records, raw credentials, or unverified cost estimates. Publish via official template and add tags. No one can guarantee winning.
