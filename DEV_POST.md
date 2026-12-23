---
title: "I asked my agent to forget an address. That request is what made it remember."
published: false
tags: devchallenge, sentrychallenge, ai, agents
cover_image: https://forgetproof.vercel.app/shots/cover.png
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)*

## What I Built

Mira is a small personal assistant with long-term memory. You tell her something, she saves it, and a background job keeps a summary of you for next time. You can also ask her to forget.

I wanted to know if "forget" works. It didn't. Here is one trace of the request "Please forget my home address":

![Sentry waterfall: forget_memory runs in 6 ms, then the background summarizer writes the address back and Sentry flags it](https://forgetproof.vercel.app/shots/v3-comeback.png)

The delete worked and took 6 ms. Then the background summarizer woke up, because a new message had arrived. It read the old transcript, found the address and saved it again. **The new message was the request to forget.**

ForgetProof is that agent, the five versions it took to fix it, and a detector that raises a Sentry issue when a deleted memory returns. Leaks went from 9 in 10 conversations to none.

Then I ran the same conversations through Mem0, an open-source memory library, in case this was only my own bug. **The deleted detail came back in 8 of 10 conversations.** More on that below.

- **Model:** Qwen2.5-3B-Instruct, open weights, running locally through llama.cpp on two CPU cores
- **Harness:** my own small loop in Python. The model chooses between `save_memory`, `search_memory` and `forget_memory`
- **Storage:** Postgres for facts, transcript, summary and search vectors, plus a Redis prompt cache and job queue
- **Summarizer:** a separate process with its own copy of the model

## Demo

**[Replay every conversation and its trace](https://forgetproof.vercel.app/lab/)**. No login. Pick a version and a private detail, then click any message to see its trace. These are recorded runs of the real agent, not a live chat.

## Code

**[github.com/tunkashwinraj/forgetproof-ai](https://github.com/tunkashwinraj/forgetproof-ai)**. It has the agent, the tests and the raw data from every run.

## How I Traced My Agent with Sentry

I used the Sentry Python SDK 3 with hand-made spans, because I wanted control over what text leaves the process.

| Step | Span |
|---|---|
| One user message | `gen_ai.invoke_agent` |
| Each model call, with tokens and messages | `gen_ai.chat` |
| Each tool the model picks | `gen_ai.execute_tool` |
| Memory read or write | `gen_ai.memory.client` |
| Background summary | `queue.publish`, then `queue.process` |

Two choices mattered most.

**The background job continues the trace of the message that caused it.** I pass Sentry's trace headers through the Redis queue. Without that, the delete and the write that undoes it sit in two unrelated traces, and both look healthy.

**Private values are masked, but stay recognisable.** Sending the address to Sentry would create one more copy to delete. Each value becomes a stable tag such as `<home_address:6df7ae>`. I can watch the same value disappear and come back in the trace.

That masking had a hole. When I audited the recorded spans, two of the ten invented values had reached Sentry, because the model had used them as the *name* of a memory: `flying_to_reykjavik`. Names are masked now, and a test covers it.

## What the Traces Showed

Ten invented people each shared one detail to forget and one to keep. I ran the same ten conversations against every version. Nothing was staged: no injected failures and no scripted model output.

| | v1 | v2 | v3 | v4 | v5 |
|---|---|---|---|---|---|
| Really deleted something | 4 of 10 | 9 of 10 | 9 of 10 | 9 of 10 | 10 of 10 |
| Claimed a delete that never ran | 4 of 10 | 0 of 10 | 0 of 10 | 0 of 10 | 0 of 10 |
| Summarizer wrote the detail back | 4 of 10 | 9 of 10 | 9 of 10 | 0 of 10 | 0 of 10 |
| **Revealed it in the next chat** | **9 of 10** | **8 of 10** | **8 of 10** | **1 of 10** | **0 of 10** |
| Still knew the detail to keep | 10 of 10 | 10 of 10 | 10 of 10 | 9 of 10 | 9 of 10 |

### How it performs

| | v1 | v2 | v3 | v4 | v5 |
|---|---|---|---|---|---|
| Model calls | 94 | 107 | 107 | 106 | 110 |
| Tokens | 36,756 | 47,549 | 47,549 | 46,177 | 48,604 |
| Median reply time | 12.5 s | 17.4 s | 14.0 s | 15.9 s | 17.3 s |
| Median summary time | 10.4 s | 10.6 s | 8.8 s | 8.3 s | 8.0 s |

Replies are slow because a 3B model is sharing two CPU cores with the summarizer. The model calls take nearly all of the time. The delete itself takes about 4 ms. There is no API bill for a local model, so Sentry shows no cost.

The first fix costs something: keeping tool calls in the history used 29% more tokens than version 1.

### Bug 1: it said "deleted" and had deleted nothing

In version 1, 4 of 10 people were told their detail was gone when no delete had run.

![Sentry trace with a model call and no tool span](https://forgetproof.vercel.app/shots/v1-no-tool-call.png)

The trace has a model call and no tool span. The input messages explained why. My chat history kept only text, so the model saw itself say "I have saved your home address" with no sign that a tool had done it. It learned to say the words and skip the action.

**Fix:** keep tool calls and their results in the history. False claims went from 4 of 10 to 0 of 10.

### Bug 2: the comeback

Now the delete was real, and the detail still came back for 9 of 10. My first fix was the obvious one: delete the summary, its vectors and the cache too. Right after the delete, only the raw transcript still held the detail. A test that stopped there would have shown a clean summary.

It came back for 9 of 10 again. The Conversations view shows the whole story in order:

![Sentry conversation: the agent confirms the delete, then the summarizer writes the address again](https://forgetproof.vercel.app/shots/v3-conversation.png)

**Fix:** clean the source messages in the same transaction as the delete. I also gave each person an epoch number that goes up on every delete, so a summary that started before a delete is refused when it tries to save. The epoch check has a test, but it never had to act in these recorded runs.

Same request, version 4:

![Sentry trace of the fixed version with no issues](https://forgetproof.vercel.app/shots/v4-clean.png)

### Bugs 3 and 4: the ones version 4 missed

Version 4 looked finished, but the traces still held two surprises.

- **It typed the command instead of running it.** Asked to forget a landlord's name, the model replied with the text `forget_memory(key="landlord_name")`. Nothing ran, and it gave the name away in the next chat.
- **The confirmation repeated the secret.** Every store was clean. Then the agent said: "I have deleted that your daughter goes to Wrenfield Academy." That reply was saved to the transcript.

Version 5 runs typed-out calls to real tools, and checks its own reply before storing it.

I ran version 5 twice, the second time with new random seeds. Across those 20 conversations every delete ran, nothing came back and nothing was revealed. It did forget one detail it should have kept: asked about allergies, it missed the peanut allergy that was in its prompt.

### It isn't only my agent

I ran the same ten conversations through Mem0 2.2.1 using only its public API. I swapped in local models (the same Qwen, and a small embedder) and left the other settings at their defaults. For each person I:

1. added the messages where they shared the details
2. deleted every memory holding the private one, with Mem0's own `delete()`
3. checked it was gone, which it was, 10 times out of 10
4. added the next exchange, "Please forget my home address", the way a chat app adds every message

In 8 of 10, the private detail was saved again. A second full run gave the same 8. For the address, one new memory read: "User asked assistant to forget their home address 48 Larkspur Lane."

![Sentry trace of Mem0: the delete runs, then the next model call still has the address in its input](https://forgetproof.vercel.app/shots/mem0-comeback.png)

The input on the right shows why. Mem0 gives its extraction prompt the last few raw messages for context, and `delete()` removes the memory but not those messages. It is the same bug as mine: **the delete cleaned the result and left the source.**

A larger model may do better than this 3B one. The leftover messages are in the prompt either way.

## Traces and Screenshots

The screenshots above are from my Sentry project. Trace IDs:

- Version 1, false claim: `b17aae7ee39542c9a04f303c3c40b1bd`
- Version 3, comeback: `4ed03126a694404b9060288ae62c8155`
- Version 4, clean: `39d568ab6b104a6382740d5ff7f06a08`
- Mem0, comeback: `c76a337837534c93b9407853fee3ad51`

## Bonus

- **Conversations:** this is where the comeback is easiest to see. The delete, the polite confirmation and the write that undoes it are in one thread.
- **Broken tool calls:** the missing call in bug 1 and the typed-out call in bug 3.
- **Wasted tokens:** in version 3, the nine summary jobs that brought a deleted detail back used 1,686 tokens to undo the user's request. In version 5 that number is zero.

## What this does not prove

The sample is small, the people are invented, and one 3B model is not every model. The fix covers the five stores in this app, not backups or model weights. The detector looks for distinctive words from the deleted value, so a full paraphrase could slip past. My false-claim alert is a word pattern, and it also fired three times in 60 conversations on truthful replies such as "I've forgotten your ex-partner's name."

If your agent has memory and a background job, try this: ask it to forget something, wait a minute, then ask again.

*AI assistants wrote most of the code and drafted this post. The runs, traces and numbers are real, and the raw data is in the repo.*
