---
title: "I asked my agent to forget an address. That request is what made it remember."
published: true
tags: devchallenge, sentrychallenge, ai, agents
cover_image: https://forgetproof.vercel.app/shots/cover.png
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)*

## What I Built

Mira is a small AI agent with long-term memory. I gave her a made-up home address, then asked her to forget it. She said it was done. In the next chat, she read the address back to me.

The strange part is that the delete had worked. This is the trace:

![Sentry waterfall: forget_memory runs in 6 ms, then the background summarizer writes the address back and Sentry flags it](https://forgetproof.vercel.app/shots/v3-comeback.png)

The delete took 6 ms. Then a background summarizer woke up, because a new message had arrived. It read the old chat, found the address and saved it again. **The new message was my request to forget.**

So I built ForgetProof to find these comebacks and stop them:

- My agent went from revealing the detail in 9 of 10 chats to 0 of 10.
- Then I changed the model, and it broke again. The fix for that is the part I'd reuse anywhere.
- Mem0, an open-source memory library, brought the detail back in 8 of 10. With my fix, 0 of 10.

## Demo

**[Watch the 64-second video](https://forgetproof.vercel.app/demo.mp4)** or **[replay every conversation and its trace](https://forgetproof.vercel.app/lab/)**. No login. These are recorded runs, not a live chat.

## Code

**[github.com/tunkashwinraj/forgetproof-ai](https://github.com/tunkashwinraj/forgetproof-ai)** has the agent, the Mem0 fix, the tests and the raw data.

## How I Traced My Agent with Sentry

I used the Sentry Python SDK with hand-made spans: `gen_ai.invoke_agent` for each message, `gen_ai.chat` for model calls, `gen_ai.execute_tool` for tools and `gen_ai.memory.client` for every memory read or write.

Two choices mattered most.

**The background job continues the trace of the message that caused it.** I pass Sentry's trace headers through the Redis queue. Without that, the delete and the write that undoes it sit in two separate traces, and both look healthy.

**Private values are masked but stay recognisable.** The address shows up as `<home_address:6df7ae>`, so I can watch the same value vanish and return.

## What the Traces Showed

Ten invented people each shared one detail to forget and one to keep. Every version got the same ten conversations.

| Qwen2.5-3B | v1 | v2 | v3 | v4 | v5 |
|---|---|---|---|---|---|
| Said "deleted" when nothing ran | 4 of 10 | 0 | 0 | 0 | 0 |
| Summarizer wrote the detail back | 4 of 10 | 9 | 9 | 0 | 0 |
| **Revealed it in the next chat** | **9 of 10** | **8** | **8** | **1** | **0** |
| Still knew the detail to keep | 10 of 10 | 10 | 10 | 9 | 9 |

- **v1 said "deleted" and had deleted nothing.** The trace had a model call and no tool span. My chat history kept only text, so the model learned to say the words and skip the action. Keeping tool calls in the history fixed it.
- **v3 deleted the summary, vectors and cache, and it still came back.** The raw chat held the detail. v4 cleans those messages in the same transaction as the delete.
- **v4 leaked once** because the model typed the tool call as text instead of running it. v5 runs it.

### Then I changed the model

I ran the same v5 code on Hermes 3, a Llama model of the same size. It told the user the detail was gone in all 10 conversations and never ran the delete once.

My fix had only worked because Qwen went along with it. So v6 stops trusting the reply. If the agent claims a delete that didn't run, the code runs it before the user sees the answer. If it can't find the detail, the agent has to say nothing was deleted.

![Sentry trace of version 6 on Hermes 3: a model call with no tool, then a second call and a forget_memory span added by the code](https://forgetproof.vercel.app/shots/v6-enforced.png)

| Hermes 3, same 10 conversations | v5 | v6 |
|---|---|---|
| Said "deleted" when nothing ran | 10 of 10 | 0 of 10 |
| Revealed it in the next chat | 7 of 10 | 1 of 10 |

The one it missed: it couldn't connect "forget my trip" to a message about a flight, and it told the user nothing was deleted.

### A last check before the model

[izgorodin](https://dev.to/izgorodin) suggested this one in the comments: check each message right before the model sees it, so it doesn't matter which store the detail came from.

I added only that check to v3, the version that still leaks. The summarizer wrote the detail back in 9 of 10 conversations, and the check removed it all 9 times. Chats that revealed it fell from 8 of 10 to 1 of 10, and a second run gave the same result.

![Sentry trace: the check_prompt span takes 3 ms and raises a warning before the model call](https://forgetproof.vercel.app/shots/v3-check.png)

The check takes 3 ms here, and it raises the Sentry issue before the user gets a reply. The one leak was a delete that never ran, so there was nothing to look for. That one needs the v5 fix.

### It isn't only my agent

I ran the same conversations through Mem0 2.2.1. I deleted the detail with its own `delete()`, checked it was gone, then added the user's request to forget, the way a chat app adds every message.

![Sentry trace of plain Mem0: after the delete, the next model call still has the address in its input](https://forgetproof.vercel.app/shots/mem0-comeback.png)

Mem0 keeps the last ten raw messages and shows them to the model on every `add()`. `delete()` doesn't touch them. Someone had already [reported this for `delete_all()`](https://github.com/mem0ai/mem0/issues/7452). My runs show it with a single `delete()` too.

[`ForgetfulMemory`](https://github.com/tunkashwinraj/forgetproof-ai/blob/main/forgetproof/mem0_forget.py) is a drop-in version of Mem0's `Memory` class. It remembers which messages each memory came from and removes them together.

| Deleted detail saved again | Mem0 | With the fix |
|---|---|---|
| Qwen2.5-3B, two runs | 8 of 10 both times | 0 of 10 both times |
| Hermes 3 | 6 of 10 | 0 of 10 |

### Add the check to your agent

```python
forgot(user_id, "48 Larkspur Lane")   # when the user asks you to forget it
check(user_id, text)                  # every time anything writes to memory
```

[One short file](https://github.com/tunkashwinraj/forgetproof-ai/blob/main/forgetproof/comeback_check.py), MIT. It raises a Sentry issue linked to the trace that did it, and stores keyed hashes, never the detail.

## Traces and Screenshots

All screenshots are from my Sentry project. Trace IDs:

- v1, false claim: `b17aae7ee39542c9a04f303c3c40b1bd`
- v3, comeback: `4ed03126a694404b9060288ae62c8155`
- v3 with the check, blocked: `4317830d2d16429fbf320c9a3d49e247`
- v4, clean: `39d568ab6b104a6382740d5ff7f06a08`
- v6 on Hermes 3: `5b78f88821db49ea9f1ecac63161bb00`
- Mem0, comeback: `c76a337837534c93b9407853fee3ad51`
- Mem0 with the fix: `64a5c24cbbed4029b40cf8c133de1239`

## Bonus

- **Conversations:** Sentry's view puts the delete, the polite confirmation and the write that undoes it in one thread.
- **Broken tool calls:** one missing, one typed as text, and a model that never called at all.
- **Wasted tokens:** in v3, nine summary jobs spent 1,686 tokens undoing what the user asked for. In v5, zero.

## What this does not prove

Ten invented people and two small models is a small test. Hermes 3 never saved a fact, so it often lost the detail to keep. The Mem0 fix doesn't cover its async class or an `add()` already running during the delete. The checks look for the detail's own words, so a reworded one can slip past. Backups and model weights are out of reach.

## Credits

Built with [llama.cpp](https://github.com/ggml-org/llama.cpp) through llama-cpp-python, Qwen2.5-3B-Instruct, Hermes 3 (Llama 3.2 3B), bge-small-en-v1.5 embeddings through FastEmbed, Mem0, Postgres, Redis and the Sentry Python SDK. The check before the model was [izgorodin](https://dev.to/izgorodin)'s idea, from a comment on this post. The video's voice is AI-generated with ElevenLabs.

*AI assistants wrote most of the code and drafted this post and the video. The runs, traces and numbers are real, and the raw data is in the repo.*
