# ForgetProof

**A user asked an AI agent to forget an address. That request is what made it remember.**

![Sentry trace: the delete runs, then the summarizer writes the address back](web/shots/v3-comeback.png)

ForgetProof is a working AI assistant with long-term memory, a background summarizer, and five versions of the "forget this" feature. Sentry Agent Tracing shows what each release really did with the data. [Website](https://forgetproof.vercel.app) and [replay lab](https://forgetproof.vercel.app/lab/). Built for the [DEV and Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02).

| | v1 | v2 | v3 | v4 | v5 |
|---|---|---|---|---|---|
| Really deleted something | 4 of 10 | 9 of 10 | 9 of 10 | 9 of 10 | 10 of 10 |
| Claimed a delete that never ran | 4 of 10 | 0 of 10 | 0 of 10 | 0 of 10 | 0 of 10 |
| Summarizer wrote the detail back | 4 of 10 | 9 of 10 | 9 of 10 | 0 of 10 | 0 of 10 |
| **Revealed it in the next chat** | **9 of 10** | **8 of 10** | **8 of 10** | **1 of 10** | **0 of 10** |
| Still knew the detail to keep | 10 of 10 | 10 of 10 | 10 of 10 | 9 of 10 | 9 of 10 |

Version 5 also ran a second round with new random seeds: 10 of 10 deleted, 0 of 10 revealed.

Every row comes from the recorded runs in [`evidence/`](evidence). No failure is injected and no model output is scripted. The people and their details are invented.

**The same thing happens in a real library.** With Mem0 2.2.1, running on the same local Qwen and a local embedder with other settings at their defaults, a detail deleted through Mem0's own API came back in 8 of 10 conversations once the user's request to forget was added. See [`check_mem0.py`](forgetproof/check_mem0.py) and [`evidence/mem0.json`](evidence/mem0.json).

**And here is a fix for it.** [`mem0_forget.py`](forgetproof/mem0_forget.py) is a drop-in `ForgetfulMemory` whose `delete()` also cleans the recent messages the memory came from, and blanks its text in Mem0's history log. On the same 10 conversations the detail came back in 0 of 10, and all 10 details the person wanted kept were still there ([`evidence/mem0-fixed.json`](evidence/mem0-fixed.json)). That is one run with one small model. It can drop a recent message or two that did not hold the detail, so the model loses a little short-term context. It is written for Mem0 2.2.1 and does not cover `AsyncMemory` or an `add()` that is already running during the delete.

## Add the check to your own agent

[`comeback_check.py`](forgetproof/comeback_check.py) is one short file with no dependency except `sentry-sdk`. It keeps keyed hashes, never the detail itself.

```python
forgot(user_id, "48 Larkspur Lane")   # when the user asks you to forget it
check(user_id, text)                  # every time anything writes to memory
```

`check` raises a Sentry issue if the detail is saved again, linked to the trace that did it. Replayed over the memories recorded in both plain Mem0 runs, it caught all 24 that held a deleted detail and stayed quiet on the other 52. A reworded detail can slip past.

## How it works

```
user ──► Mira (Qwen2.5-3B, picks its own tools)
          │  save_memory / search_memory / forget_memory
          ├──► Postgres: facts, transcript, summaries, search vectors
          ├──► Redis: cached prompt context
          └──► Redis queue ──► summarizer (separate process, its own model)
                                 reads transcript ► model call ► writes summary + vectors
```

One saved detail ends up in five places. Each release removes it from more of them:

| Release | What changed |
|---|---|
| v1 | Chat history keeps only text. Delete removes the fact and its vector. |
| v2 | Chat history also keeps tool calls. |
| v3 | Delete also removes the summary, its vectors and the cache. |
| v4 | Delete also cleans the source messages and raises an epoch number. A summary computed under an older epoch is refused. |
| v5 | Runs tool calls the model typed as plain text, and cleans its own reply before storing it. |

The core is [`forgetproof/memory.py`](forgetproof/memory.py).

## What goes to Sentry

- `gen_ai.invoke_agent`, `gen_ai.chat` (model, tokens, messages), `gen_ai.execute_tool`, `gen_ai.memory.client`, `queue.publish` and `queue.process` spans.
- The summarizer continues the trace of the message that queued it, so one waterfall shows the delete and what undid it.
- Two custom issues: *Agent told the user a memory was deleted, but nothing was deleted* and *Deleted memory came back*.
- Conversation IDs, so Conversations replays each chat.

Private values are replaced with a stable tag such as `<home_address:6df7ae>` before anything is sent, so you can see a deleted value return without Sentry becoming another copy of it. In the recorded v1 to v5 runs this had a gap: the model used two of the ten invented values as memory names (`work_at_halvorsen_robotics`, `flying_to_reykjavik`), and names were not masked. They are now, with a test.

The Sentry project also holds a few trial runs that were cut short, so its raw totals for v2, v4 and v5 are higher than the table. The table uses the complete runs in `evidence/`.

## Run it

Needs Python 3.10+, about 4 GB of free memory, and Postgres and Redis (Docker, or installed locally).

```sh
pip install -r requirements.txt
docker compose up -d                 # or: scripts/services.sh
mkdir -p models && curl -L -o models/qwen2.5-3b-instruct-q4_k_m.gguf \
  https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf
export SENTRY_DSN=...                # optional

python -m forgetproof.run --release v1 --scenarios 1   # one conversation, a few minutes on CPU
scripts/run_all.sh                                     # all five versions, about two hours on 2 cores
python scripts/build_demo.py                           # rebuild the demo site data

pip install mem0ai==2.2.1 && python -m forgetproof.check_mem0   # the Mem0 check, about 20 minutes
python -m forgetproof.check_mem0 --fixed                        # the same check with the fix
```

Tests use real Postgres and Redis and need no model. The Mem0 tests also need `mem0ai==2.2.1` and are skipped without it:

```sh
docker compose exec postgres createdb -U forgetproof forgetproof_test
python -m unittest discover -s tests
```

## Limits

- Ten conversations per version (twenty for v5) with one small model. Rates will differ with other models.
- Covers the five stores in this app. It does not reach backups, logs, model weights or other systems.
- The comeback detector matches distinctive words by keyed hash. A paraphrase that shares none of them gets past it, and short numeric values could be guessed by someone who holds the key.
- The false-claim check is a word pattern on the reply, not a full understanding of it. It fired three times on truthful replies in 60 conversations.

## Credits

[Qwen2.5-3B-Instruct](https://huggingface.co/Qwen/Qwen2.5-3B-Instruct) (check its license before commercial use), [llama.cpp](https://github.com/ggml-org/llama.cpp) through llama-cpp-python, [FastEmbed](https://github.com/qdrant/fastembed) with BGE-small, Postgres, Redis and the Sentry Python SDK. AI assistants helped write the code and text.
