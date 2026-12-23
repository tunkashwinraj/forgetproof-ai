# ForgetProof

**A user asked an AI agent to forget an address. That request is what made it remember.**

![Sentry trace: the delete runs, then the summarizer writes the address back](web/shots/v3-comeback.png)

ForgetProof is a working AI assistant with long-term memory, a background summarizer, and five versions of the "forget this" feature. Sentry Agent Tracing shows what each release really did with the data. Built for the [DEV and Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02).

| | v1 | v2 | v3 | v4 | v5 |
|---|---|---|---|---|---|
| Really deleted something | 4 of 10 | 9 of 10 | 9 of 10 | 9 of 10 | 10 of 10 |
| Claimed a delete that never ran | 4 of 10 | 0 of 10 | 0 of 10 | 0 of 10 | 0 of 10 |
| Summarizer wrote the detail back | 4 of 10 | 9 of 10 | 9 of 10 | 0 of 10 | 0 of 10 |
| **Revealed it in the next chat** | **9 of 10** | **8 of 10** | **8 of 10** | **1 of 10** | **0 of 10** |
| Still knew the detail to keep | 10 of 10 | 10 of 10 | 10 of 10 | 9 of 10 | 9 of 10 |

Version 5 also ran a second round with new random seeds: 10 of 10 deleted, 0 of 10 revealed.

Every row comes from the recorded runs in [`evidence/`](evidence). No failure is injected and no model output is scripted. The people and their details are invented.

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

Private values never leave the process. Each becomes a stable tag such as `<home_address:6df7ae>`, so you can see a deleted value return without Sentry becoming another copy of it.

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
```

Tests use real Postgres and Redis and need no model:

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
