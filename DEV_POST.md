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

- **An agent that forgets.** Over five versions, conversations that revealed the deleted detail went from 9 of 10 to 0 of 10.
- **A test of Mem0,** an open-source memory library. The deleted detail came back in 8 of 10.
- **A fix for Mem0.** Same conversations, 0 of 10.
- **A short check you can copy** that raises a Sentry issue when a forgotten detail is saved again.

This isn't only a problem in small projects. In [a study published this month](https://arxiv.org/abs/2612.16892), ChatGPT was asked to forget 24 personal details and then used 16 of them to fill in a form.

## Demo

**[Replay every conversation and its trace](https://forgetproof.vercel.app/lab/)**. No login. These are recorded runs of the real agent, not a live chat.

## Code

**[github.com/tunkashwinraj/forgetproof-ai](https://github.com/tunkashwinraj/forgetproof-ai)** has the agent, the Mem0 fix, the tests and the raw data from every run.

The model is Qwen2.5-3B, running locally on two CPU cores. Memory lives in Postgres and Redis. The summarizer is a separate process.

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
| Median reply | 12.5 s | 17.4 s | 14.0 s | 15.9 s | 17.3 s |

Replies are slow because the model shares two CPU cores with the summarizer. It runs locally, so there is no cost per call.

**1. It said "deleted" and had deleted nothing.** The trace had a model call and no tool span.

![Sentry trace with a model call and no tool span](https://forgetproof.vercel.app/shots/v1-no-tool-call.png)

My chat history kept only text, so the model had learned to say the words and skip the action. Keeping tool calls in the history fixed it, for 29% more tokens.

**2. The comeback.** In version 3 I also deleted the summary, its vectors and the cache. It came back for 9 of 10 anyway, because the raw chat still held the detail. The Conversations view shows it in order:

![Sentry conversation: the agent confirms the delete, then the summarizer writes the address again](https://forgetproof.vercel.app/shots/v3-conversation.png)

The fix was to clean the original messages in the same transaction as the delete.

**3. Two leaks that version 4 missed.** Once, the model typed `forget_memory(key="landlord_name")` as text instead of running it. Another time every store was clean, and then the agent replied: "I have deleted that your daughter goes to Wrenfield Academy." That reply went into the transcript. Version 5 handles both.

### It isn't only my agent

I ran the same ten conversations through Mem0 2.2.1, with the same local model. Each time I deleted the detail with Mem0's own `delete()` and checked that it was gone. Then I added the user's request to forget, the way a chat app adds every message.

In 8 of 10 the detail was saved again, and a second full run gave the same 8. The trace shows the address still sitting in the model's input after the delete:

![Sentry trace of plain Mem0: after the delete, the next model call still has the address in its input](https://forgetproof.vercel.app/shots/mem0-comeback.png)

Mem0 keeps the last ten raw messages and shows them to the model on every `add()`. `delete()` doesn't touch them.

So I wrote [`ForgetfulMemory`](https://github.com/tunkashwinraj/forgetproof-ai/blob/main/forgetproof/mem0_forget.py), a drop-in version of Mem0's `Memory` class. It remembers which messages each memory came from. When you delete the memory, those messages go too.

| Same 10 conversations | Mem0 | With the fix |
|---|---|---|
| Deleted detail still in the model's next input | 10 of 10 | 0 of 10 |
| Deleted detail saved again | 8 of 10 | 0 of 10 |
| Detail to keep still there | 10 of 10 | 10 of 10 |

![Sentry trace with the fix: the recent messages are gone from the model's input and there are no issues](https://forgetproof.vercel.app/shots/mem0-fixed.png)

### Add the check to your agent

```python
import hashlib, hmac, os, re, sentry_sdk

KEY = os.environ["FORGET_KEY"].encode()
forgotten = {}   # keep this in your database

def prints(user, text):
    words = re.findall(r"\w{3,}", text.lower().replace(",", ""))
    return {hmac.new(KEY, f"{user}|{w}".encode(), hashlib.sha256).hexdigest() for w in words}

def forgot(user, value):   # when the user asks you to forget it
    forgotten.setdefault(user, []).append(prints(user, value))

def check(user, text):     # every time anything writes to memory
    seen = prints(user, text)
    if any(p and 2 * len(p & seen) >= len(p) for p in forgotten.get(user, [])):
        sentry_sdk.capture_message("A forgotten detail came back", level="error")
```

The [full file](https://github.com/tunkashwinraj/forgetproof-ai/blob/main/forgetproof/comeback_check.py) is in the repo. It stores keyed hashes, never the detail. Call it inside your write span and the issue links to the trace that did it. On the memories recorded in both plain Mem0 runs, it caught all 24 that held a deleted detail and stayed quiet on the other 52.

## Traces and Screenshots

All screenshots are from my Sentry project. Trace IDs:

- Version 1, false claim: `b17aae7ee39542c9a04f303c3c40b1bd`
- Version 3, comeback: `4ed03126a694404b9060288ae62c8155`
- Version 4, clean: `39d568ab6b104a6382740d5ff7f06a08`
- Mem0, comeback: `c76a337837534c93b9407853fee3ad51`
- Mem0 with the fix: `64a5c24cbbed4029b40cf8c133de1239`

## Bonus

- **Conversations:** the easiest place to see the comeback, with the delete, the polite confirmation and the write that undoes it in one thread.
- **Broken tool calls:** the missing call and the one typed out as text.
- **Wasted tokens:** in version 3, nine summary jobs spent 1,686 tokens undoing what the user asked for. In version 5 that is zero.

## What this does not prove

Ten invented people and one 3B model is a small test, and a larger model may do better with plain Mem0. I ran the Mem0 fix once. It covers Mem0 2.2.1, but not its async class or an `add()` already running during the delete, and it can drop a recent message that didn't hold the detail. None of this reaches backups or model weights. The check looks for the detail's own words, so a reworded one can slip past.

If your agent has memory, try this: ask it to forget something, wait a minute, then ask again.

*AI assistants wrote most of the code and drafted this post. The runs, traces and numbers are real, and the raw data is in the repo.*
