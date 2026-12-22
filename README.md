# ForgetProof AI

**Deletion is a promise. Prove it survived.**

ForgetProof is a reproducible, synthetic-data AI memory-deletion debugging lab built for the DEV Sentry Agent Tracing Challenge. It compares three intentionally unsafe agent/storage patterns with an epoch-fenced, fail-closed implementation. The dashboard is a measured trace investigator, not a replacement for Sentry.

## Why it matters

Memory agents can delete an original record but continue retrieving derived copies, or a background job can write old data after deletion. A tool can also fail while an agent incorrectly acknowledges success. These are concrete engineering bugs: [Mem0 #7452](https://github.com/mem0ai/mem0/issues/7452) reports retained session messages fed back to a model; [#7226](https://github.com/mem0ai/mem0/issues/7226) reports stale entity links; [#6627](https://github.com/mem0ai/mem0/issues/6627) reports incomplete bulk deletion returning success. These reports motivate the controlled lab; this repository does not claim to reproduce those particular libraries or their current versions. Existing products such as [Lethe Delete](https://lethe-delete.com/) address verifiable scoped erasure. Our differentiator is an instrumented counterexample and before/after regression harness for the timing of memory resurrection and false acknowledgement, not a claim of invention of deletion certificates.

## Run it

Python 3.10+.
 
```sh
python -m unittest discover -s tests -v
python -m forgetproof.lab --trials 25 --out evidence/benchmark.json
python -m forgetproof.server
```

Open http://127.0.0.1:8000. Select scenarios, variants, trials and spans, see actual timings and raw attributes, and rerun five trials per variant using the local button. The hosted site is a replay of measured results; local mode executes the actual Python/SQLite benchmark. No real customer data is needed.

### Real open-weight model, no API account required

```sh
python -m pip install -r requirements-local.txt
mkdir -p models
curl -fL https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf -o models/qwen.gguf
export FP_LOCAL_MODEL_PATH="$PWD/models/qwen.gguf"
python -m forgetproof.lab --live --trials 1 --out evidence/live-model.json
```

The local adapter runs Qwen2.5-0.5B-Instruct through llama.cpp. The first actual inference is a grammar-constrained selection of the single allowed tool, read_memory. The second inference answers using only the actual tool response; no prior answer is supplied. This is deliberately a small constrained harness, not a general autonomous agent. Actual prompt/completion counts come from llama.cpp. A real LLM may fail the positive recall control; do not classify that run as verified. No API charge; machine and electricity costs are not measured. The model is not bundled; download it from the model's official repository and observe its license.

### Hosted model alternative

```sh
export OPENAI_API_KEY=... # use your secret manager, not a committed file
export OPENAI_MODEL=gpt-4o-mini
# optional real provider rates from its current pricing page:
export MODEL_INPUT_USD_PER_MTOK=...
export MODEL_OUTPUT_USD_PER_MTOK=...
python -m forgetproof.lab --live --trials 1 --out evidence/live-model.json
```

Remove FP_LOCAL_MODEL_PATH for hosted mode. The OpenAI-compatible adapter is implemented but was not exercised against a hosted API in this build. Price estimates are optional, not actual invoices; if omitted then cost is unknown. An unsuccessful request fails rather than synthesizing token usage.

### Sentry real cloud traces

Install `requirements.txt` (SDK 2.x). Create an isolated Python Sentry project and export its DSN, using a secret manager or shell environment rather than commiting it. Run the above real model command with SENTRY_DSN set. The SDK sends traces and invariant error events. 100% sampling is appropriate only for this low-volume synthetic lab; use appropriate sampling in production.

Inspect AI Agents → Overview, Models, Tools, then Trace Explorer and Conversations. Locate trace IDs recorded in the JSON. Model calls and tools have sibling spans beneath the agent span; queue work is correlated under the same agent. Opaque conversation IDs, operation names, status, redacted model messages, actual usage, and span durations are sent. Raw canaries, real user identifiers, credentials, and provider response errors are not intentionally emitted. Sentry logs are not enabled; errors and traces are configured.

The SDK test captures actual serialized spans using a **local recording transport**, not Sentry SaaS. The project remains **not ready to submit** until live Sentry cloud ingestion and screenshots are verified.

## Architecture

```
                     ForgetProof agent invocation
           ┌───────────────┼────────────────┐
        model call     execute tool       background worker
           │                │            capture source + epoch
           └─ read_memory ──┴─ SQLite ──── wait for deletion
                              │
                 BEGIN IMMEDIATE transaction
                   epoch++ + revoked + purge
                              │
                    verify → acknowledge
                              │
                   stale worker write check
                   reject old epoch atomically
                              │
                      audit + model probe
```

- Storage is actual SQLite, with independent databases for each trial/variant.
- The worker uses thread events for a deterministic happens-before schedule; the race is not dependent on arbitrary sleeps.
- A transactional epoch fence guards the late writer; a revoked owner is filtered on read.
- An injected transaction failure rolls back, and the fixed agent refuses to confirm it.
- Each run checks an unrelated control record, exact random positive canary recall and never-exposed negative control.
- `VERIFIED` is scoped to the tested stores/paths, not legal erasure or a cryptographic deletion certificate.
- `REJECTED` is not a successful deletion. `INCONCLUSIVE` means a prerequisite control failed. `VIOLATION` means confirmed success despite retained data or a leaked answer.

## Evidence

| Experiment | Unsafe runs | Guarded runs |
|---|---:|---:|
| Residual memory | 25/25 violations | 25/25 verified |
| Stale writer | 25/25 violations | 25/25 verified |
| Failed deletion | 25/25 violations | 25/25 rejected |
| Unrelated record | 75/75 preserved | 75/75 preserved |

- `evidence/benchmark.json`: 150 deterministic experiments; timestamps, operation spans, outcomes; **zero LLM calls in this dataset**.
- `evidence/live-model.json`: six actual Qwen runs, 22 model calls, 957 total tokens. Three unsafe storage violations, one actual output leak; two guarded successful-storage cases were inconclusive due to pre-deletion recall failure; one guarded failed deletion was correctly rejected. All six control records survived.
- `evidence/sdk-live-source-only.json`, `sdk-live-guarded.json`: a second pair with model reset before each inference, both positive controls passed; unsafe variant violated, guarded verified. Eight additional actual model calls and 370 total tokens. SDK serialization via local transport only.
- `evidence/sdk-contract.json`: 8 real chat spans with token attributes, captured by official Sentry Python SDK local transport. Not cloud trace evidence.
- `evidence/tests.log`: eight passing automated tests including SDK envelope schema and parent trace checks.
- `docs/DEV_SUBMISSION_DRAFT.md`: official headings and actual numbers; mandatory cloud screenshot placeholders.
- `docs/JUDGE_RUNBOOK.md`: reproduce, verify, capture, submit.
- `dist/`: static interactive dashboard, with two recorded datasets.

## Privacy and limitations

Only generated test records are used. SQLite is a lab approximation of source, index, summary and cache, not four distributed vendors. The fixture deliberately injects bugs; prevalence and real production error rates are not estimated from this lab. The local model is small and can fail to copy exact tokens; use a stronger model or more trials for external validity. Exact canary retrieval cannot rule out semantic reconstruction, model weights, unregistered backups, independent queues or external systems. This is not a legal compliance guarantee. We do not make a world-first claim. Sentry remains the authoritative observability surface; the UI replay makes the local benchmark accessible.

AI assistance was used in building and testing this entry. Referenced software and research are credited in this README.
