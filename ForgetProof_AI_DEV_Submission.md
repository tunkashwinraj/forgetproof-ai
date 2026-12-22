---
title: "ForgetProof AI: My agent said it forgot. The trace proved otherwise."
published: false
tags: devchallenge, sentrychallenge, ai, agents
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02).*

> PRE-PUBLICATION GATE: Replace the Sentry placeholders below with verified cloud trace links and authentic screenshots, and confirm the judge demo is publicly accessible. The current experiments and SDK envelope tests are real; the SDK contract was captured locally, not ingested by Sentry SaaS. Do not publish this draft before filling the required evidence.

## What I Built

A memory agent can respond “I forgot that” while a summary, cache, or asynchronously generated memory still contains the information. I built ForgetProof AI to investigate this class of failure with controlled counterexamples and trace-backed regression tests.

A real issue in an AI memory framework illustrates the risk: [Mem0 #7452](https://github.com/mem0ai/mem0/issues/7452) reports retained messages being supplied to a later model call; [#7226](https://github.com/mem0ai/mem0/issues/7226) reports stale entity-index links. These inspire the harness rather than being direct reproductions of the libraries.

ForgetProof runs an isolated SQLite memory store, a summary worker, a constrained open-weight Qwen2.5-0.5B-Instruct agent via llama.cpp, and an invariant evaluator. Target users are developers who maintain persistent AI memory, especially the teams responsible for effects across tools and background jobs. Existing verifiable-erasure work such as [Lethe Delete](https://lethe-delete.com/) focuses on scoped deletion and certificates; I focus on detecting and debugging failure ordering, false acknowledgements, and regression prevention.

## Demo

[ForgetProof AI interactive lab](https://forgetproof-ai-lab.plumpig512.chatgpt.site) — currently owner-private; make public before submitting. Select **Stale writer**, compare baseline and guarded, then select the worker and delete spans in the measured waterfall. Switch evidence sets between 150 storage trials and six actual LLM runs. The local executable also runs fresh tests.

## Code

[Insert verified GitHub public repository URL if published; optional under contest rules.]
The project can be reproduced with Python, SQLite, llama.cpp, and the Sentry Python SDK. See README for commands, evidence files and limitations.

## How I Traced My Agent with Sentry

The integration uses Sentry Python SDK 2.x with one manual producer. At the root is the agent invocation; each actual model request has a separate chat span, each tool call a separate execution span, with correlated worker/SQL spans. The attributes include the requested/returned model, actual input and output token counts, elapsed time, opaque conversation ID and error state. Synthetic references are redacted from emitted messages. Failed deletion invariants generate error events.

I validated the SDK locally with a recording transport, inspecting the SDK's own serialized AI spans. In a two-run smoke test it produced 22 AI spans, including eight actual chat spans with measured token counts. **Before publishing:** configure the real project DSN, run the model benchmark, verify it in AI Agents and Trace Explorer, and replace this local-only qualification with the specific verified cloud results.

## What the Traces Showed

The first unsafe trace deletes the original memory but leaves summary, index and cache. The second is more subtle: a background worker captures the source and epoch before deletion. The delete reports zero stored rows, then the worker saves a stale summary. The third fails the delete transaction, rolls back, and still returns a false acknowledgement.

The fix is atomic: revoke the owner, increment its epoch, purge the known copies, verify, and only acknowledge on successful commit and zero registered rows. The late writer compares the captured epoch with the current one under its own write transaction. If the owner is revoked or the epoch changed, it rejects the write. A failed deletion reports rejection instead of success.

### Reproducible storage measurements

| Failure | Unsafe baseline | Guarded |
|---|---:|---:|
| Residual memory | 25 violations / 25 | 25 verified / 25 |
| Resurrection | 25 violations / 25 | 25 verified / 25 |
| Tool failure | 25 violations / 25 | 25 rejected / 25 |

All 150 unrelated control records were preserved. These controlled SQLite tests use synthetic canaries and deterministic thread barriers, not LLM-generated data.

### Real-model results

Six local Qwen experiments produced 22 calls and 957 actual tokens. Each unsafe variant violated the storage invariant; one output contained the deleted reference. The two guarded successful-storage cases were **inconclusive**, because positive recall failed before deletion; the failed-delete case correctly rejected the request. A follow-up positive-control-validated pair, resetting local model state before each request, produced eight more calls and 370 tokens: source-only was a violation and the guarded case verified. No per-token API charge for local inference; hardware/power cost was not measured. The raw JSON contains actual run and span latencies. These are small-sample results, not production reliability claims.

[Replace/add confirmed cloud model timing and Sentry cost view; attach actual evidence.]

## Traces and Screenshots

**Required — do not publish with placeholders:**

1. Sentry AI Agents overview with genuine model/tool/token metrics.
2. Unsafe resurrection trace waterfall: worker snapshot, delete, zero-row verification, late persistence.
3. Guarded resurrection trace: stale write rejected and zero final rows.
4. Failed tool trace with the error status and false-success issue.
5. Real model call trace including tokens, latency and model identity.
6. Conversations view (if indexed and available).
7. Public-access judge demo link or screen recording.

[Embed actual Sentry screenshots and link verified trace IDs here. The lab dashboard is not a Sentry screenshot.]

## Bonus

- Broken tool calls: the failed transaction returns an error; the unsafe flow wrongly acknowledges deletion. The fixed flow explicitly rejects it.
- Wasted tokens: in the first real-model pair for failed deletion, the unsafe path made two post-delete requests and spent 86 tokens. The guarded path stopped before those calls, spending zero post-delete tokens. This is a single paired measurement; not a general savings claim.
- Conversation grouping: opaque conversation identifiers are present on the generated spans. Verify Sentry's Conversations view before claiming this bonus.

AI assistance was used in the implementation and documentation. The benchmark is a controlled prototype; it does not establish deletion of model weights, backups, unregistered stores or all semantic reconstruction.
