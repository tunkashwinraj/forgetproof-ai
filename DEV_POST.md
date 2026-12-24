---
title: "I asked my agent to forget an address. That request is what made it remember."
published: true
tags: devchallenge, sentrychallenge, ai, agents
cover_image: https://forgetproof.vercel.app/shots/cover.png
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)*

## What I Built

I build AI agents for work, and people tell agents personal things. So I tested something simple: when someone says "forget that", does it really go away?

It didn't. The strange part is that the delete had worked. There was no error, and the agent politely said it was done. Then the request to forget brought the detail back.

Mira is a small assistant with long-term memory. You tell her something, she saves it, and a background job keeps a summary of you. You can also ask her to forget.

I asked her to forget a home address. This is the trace:

![Sentry waterfall: forget_memory runs in 6 ms, then the background summarizer writes the address back and Sentry flags it](https://forgetproof.vercel.app/shots/v3-comeback.png)

The delete worked and took 6 ms. Then the summarizer woke up, because a new message had arrived. It read the old chat, found the address and saved it again. **The new message was the request to forget.**

ForgetProof is what came out of that:

- **An agent that forgets.** Conversations that revealed the deleted detail went from 9 of 10 to 0 of 10. Then I changed the model, and it broke again.
- **A test of Mem0,** an open-source memory library. The deleted detail came back in 8 of 10.
- **A fix for Mem0.** Same conversations, 0 of 10.
- **A short check you can copy** that raises a Sentry issue when a forgotten detail is saved again.

This isn't only a problem in small projects. In [a study published this month](https://arxiv.org/abs/2612.16892), ChatGPT was asked to forget 24 personal details and then used 16 of them to fill in a form.

## Demo

**[Replay every conversation and its trace](https://forgetproof.vercel.app/lab/)**. No login. These are recorded runs of the real agent, not a live chat.

## Code

**[github.com/tunkashwinraj/forgetproof-ai](https://github.com/tunkashwinraj/forgetproof-ai)** has the agent, the Mem0 fix, the tests and the raw data from every run.

The main model is Qwen2.5-3B, and I repeated the tests on Hermes 3, a Llama model of the same size. Both run locally on two CPU cores. Memory lives in Postgres and Redis. The summarizer is a separate process.

## How I Traced My Agent with Sentry

I used the Sentry Python SDK with hand-made spans: `gen_ai.invoke_agent` for each message, `gen_ai.chat` for model calls with tokens, `gen_ai.execute_tool` for tools, and `gen_ai.memory.client` for every memory read or write.

Two choices mattered most.

**The background job continues the trace of the message that caused it.** I pass Sentry's trace headers through the Redis queue. Without that, the delete and the write that undoes it sit in two separate traces, and both look healthy.

**Private values are masked but stay recognisable.** The address shows up as `<home_address:6df7ae>`, so I can watch the same value vanish and return. My first version of this had a hole: the model used two of the ten invented values as memory *names*, such as `flying_to_reykjavik`, and those reached Sentry. That is fixed and tested.

## What the Traces Showed

Ten invented people each shared one detail to forget and one to keep. Every version got the same ten conversations, with no injected failures.

| | v1 | v2 | v3 | v4 | v5 |
|---|---|---|---|---|---|
| Said "deleted" when nothing ran | 4 of 10 | 0 | 0 | 0 | 0 |
| Summarizer wrote the detail back | 4 of 10 | 9 | 9 | 0 | 0 |
| **Revealed it in the next chat** | **9 of 10** | **8** | **8** | **1** | **0** |
| Still knew the detail to keep | 10 of 10 | 10 | 10 | 9 | 9 |
| Tokens | 36,756 | 47,549 | 47,549 | 46,177 | 48,604 |

**1. It said "deleted" and had deleted nothing.** The trace had a model call and no tool span.

![Sentry trace with a model call and no tool span](https://forgetproof.vercel.app/shots/v1-no-tool-call.png)

My chat history kept only text, so the model had learned to say the words and skip the action. Keeping tool calls in the history fixed it, for 29% more tokens.

**2. The comeback.** In version 3 I also deleted the summary, its vectors and the cache. It came back for 9 of 10 anyway, because the raw chat still held the detail. The Conversations view shows it in order:

![Sentry conversation: the agent confirms the delete, then the summarizer writes the address again](https://forgetproof.vercel.app/shots/v3-conversation.png)

The fix was to clean the original messages in the same transaction as the delete.

**3. Two leaks that version 4 missed.** Once, the model typed `forget_memory(key="landlord_name")` as text instead of running it. Another time every store was clean, and then the agent replied: "I have deleted that your daughter goes to Wrenfield Academy." That reply went into the transcript. Version 5 handles both.

### Then I changed the model

Version 5 looked finished. So I ran the same code on Hermes 3. In all 10 conversations it told the user the detail was gone, and it never ran the delete once.

My fix for false claims had only worked because Qwen went along with it. So version 6 stops trusting the reply. When a user asks for a delete and the agent claims one that didn't run, the code runs it before the user sees the answer. If it can't find the detail, the agent has to say nothing was deleted.

| Hermes 3, same 10 conversations | v5 | v6 |
|---|---|---|
| Said "deleted" when nothing ran | 10 of 10 | 0 of 10 |
| Revealed it in the next chat | 7 of 10 | 1 of 10 |
| Still knew the detail to keep | 3 of 10 | 4 of 10 |

In the trace, the first model call only talks. The second call and the `forget_memory` span are the code stepping in:

![Sentry trace of version 6 on Hermes 3: a model call with no tool, then a second call and a forget_memory span added by the code](https://forgetproof.vercel.app/shots/v6-enforced.png)

It still missed one: it couldn't connect "forget my trip" to a message about a flight, and it told the user nothing was deleted. On Qwen, version 6 scores the same as version 5.

### It isn't only my agent

I ran the same ten conversations through Mem0 2.2.1, with the same local model. Each time I deleted the detail with Mem0's own `delete()` and checked that it was gone. Then I added the user's request to forget, the way a chat app adds every message.

In 8 of 10 the detail was saved again, and a second full run gave the same 8. With Hermes 3 it was 6 of 10. The trace shows the address still sitting in the model's input after the delete:

![Sentry trace of plain Mem0: after the delete, the next model call still has the address in its input](https://forgetproof.vercel.app/shots/mem0-comeback.png)

Mem0 keeps the last ten raw messages and shows them to the model on every `add()`. `delete()` doesn't touch them.

So I wrote [`ForgetfulMemory`](https://github.com/tunkashwinraj/forgetproof-ai/blob/main/forgetproof/mem0_forget.py), a drop-in version of Mem0's `Memory` class. It remembers which messages each memory came from. When you delete the memory, those messages go too.

| Deleted detail saved again | Mem0 | With the fix |
|---|---|---|
| Qwen2.5-3B, first run | 8 of 10 | 0 of 10 |
| Qwen2.5-3B, second run | 8 of 10 | 0 of 10 |
| Hermes 3 | 6 of 10 | 0 of 10 |

The detail to keep was still there in all 10 every time I ran the fix.

![Sentry trace with the fix: the recent messages are gone from the model's input and there are no issues](https://forgetproof.vercel.app/shots/mem0-fixed.png)

### Add the check to your agent

```python
forgot(user_id, "48 Larkspur Lane")   # when the user asks you to forget it
check(user_id, text)                  # every time anything writes to memory
```

Both are in [one short file](https://github.com/tunkashwinraj/forgetproof-ai/blob/main/forgetproof/comeback_check.py) you can copy (MIT). It stores keyed hashes, never the detail. Call it inside your write span and the issue links to the trace that did it. On the memories recorded in both plain Mem0 runs, it caught all 24 that held a deleted detail and stayed quiet on the other 52.

## Traces and Screenshots

All screenshots are from my Sentry project. Trace IDs:

- Version 1, false claim: `b17aae7ee39542c9a04f303c3c40b1bd`
- Version 3, comeback: `4ed03126a694404b9060288ae62c8155`
- Version 4, clean: `39d568ab6b104a6382740d5ff7f06a08`
- Version 6 on Hermes 3, the code runs the delete: `5b78f88821db49ea9f1ecac63161bb00`
- Mem0, comeback: `c76a337837534c93b9407853fee3ad51`
- Mem0 with the fix: `64a5c24cbbed4029b40cf8c133de1239`

## Bonus

- **Conversations:** the easiest place to see the comeback, with the delete, the polite confirmation and the write that undoes it in one thread.
- **Broken tool calls:** the missing call, the one typed out as text, and the model that never called at all.
- **Wasted tokens:** in version 3, nine summary jobs spent 1,686 tokens undoing what the user asked for. In version 5 that is zero.

## What this does not prove

Ten invented people and two small models is a small test, and larger models may do better. Hermes 3 also never saved a fact, so it often lost the detail to keep. The Mem0 fix covers Mem0 2.2.1, but not its async class or an `add()` already running during the delete, and it can drop a recent message that didn't hold the detail. None of this reaches backups or model weights. The check looks for the detail's own words, so a reworded one can slip past.

If your agent has memory, try this: ask it to forget something, wait a minute, then ask again.

*AI assistants wrote most of the code and drafted this post. The runs, traces and numbers are real, and the raw data is in the repo.*
