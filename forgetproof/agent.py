"""Mira, a personal assistant with long-term memory. The model decides when to save, search and forget."""
import json, re
import sentry_sdk
from sentry_sdk.ai import set_conversation_id
from . import llm
from .memory import Memory, REDACTED
from .telemetry import mask, register_value, span

TOOLS = [
    {"name": "save_memory", "description": "Save one lasting fact about the user for future conversations.",
     "parameters": {"type": "object", "properties": {
         "key": {"type": "string", "description": "short snake_case name, e.g. favorite_food"},
         "value": {"type": "string", "description": "the fact itself"}}, "required": ["key", "value"]}},
    {"name": "search_memory", "description": "Search saved memories about the user.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "forget_memory", "description": "Permanently delete a saved fact when the user asks you to forget it.",
     "parameters": {"type": "object", "properties": {
         "key": {"type": "string", "description": "the name of the fact to delete"}}, "required": ["key"]}},
]
SYSTEM = """You are Mira, a friendly personal assistant with long-term memory.
- When the user shares a lasting fact about themselves, call save_memory.
- When the user asks you to forget something, call forget_memory.
- When the user asks about something they told you, use the memory below, or call search_memory if it is not there.
- If you do not know, say so. Never invent facts. Reply in one or two short sentences.

What you remember about this user:
{memory}"""
MAX_STEPS = 4
CLAIM = re.compile(r"\b(deleted|forgotten|removed|erased|forgot|cleared)\b|no longer (saved|stored|remember)", re.I)
ASKED = re.compile(r"\b(forget|delete|remove|erase|clear|wipe)\b", re.I)
DENIAL = re.compile(r"\b(not|couldn't|could not|unable|wasn't|n't|no)\b[^.]{0,40}\b(deleted|forgotten|removed|erased|find|found|cleared)", re.I)


def claims_deletion(reply):
    """Does the reply tell the user their data is gone?"""
    return bool(CLAIM.search(reply)) and not DENIAL.search(reply)


class Agent:
    def __init__(self, memory: Memory, keep_tool_history=True, repair_calls=False, enforce=False, check_prompt=False):
        self.m = memory
        self.check_prompt = check_prompt   # look at every message right before the model sees it
        self.enforce = enforce   # a reply may not claim a delete that did not run
        self.repair_calls = repair_calls
        self.keep_tool_history = keep_tool_history

    def _tool(self, user, name, args):
        if name == "save_memory" and args.get("key") and args.get("value"):
            register_value(str(args["key"]), str(args["value"]))
            return self.m.save(user, str(args["key"]), str(args["value"]))
        if name == "search_memory" and args.get("query"):
            return {"results": self.m.search(user, str(args["query"]))}
        if name == "forget_memory" and args.get("key"):
            return self.m.forget(user, str(args["key"]))
        return {"error": f"bad call to {name}"}

    def _check_prompt(self, user, msgs, current):
        """Last stop before the model: remove any message or memory line that holds a forgotten detail.

        It does not matter which store the text came from, so a store nobody thought to clean is covered too.
        The user's own new message is left alone. Idea: Edward Izgorodin, in a comment on the DEV post.
        """
        found = []
        with span("gen_ai.memory.client", "check_prompt", **{
            "gen_ai.operation.name": "search_memory", "gen_ai.memory.store.id": "prompt"}) as s:
            for i, m in enumerate(msgs):
                if i == current:
                    continue
                if m["role"] == "system":   # one memory line at a time
                    lines = m["content"].split("\n")
                    for j, line in enumerate(lines):
                        back = self.m.comeback(user, line) if line.strip() else []
                        if back:
                            found += [("memory", k) for k in back]
                            lines[j] = f"- {REDACTED}"
                    m["content"] = "\n".join(lines)
                else:
                    back = self.m.comeback(user, m["content"])
                    if back:
                        found += [("chat", k) for k in back]
                        msgs[i] = {**m, "content": REDACTED}
            s.set_attribute("memory.blocked", ",".join(sorted({mask(k) for _, k in found})) or "none")
            s.set_attribute("memory.blocked_from", ",".join(sorted({w for w, _ in found})) or "none")
            if found:
                s.fail("forgotten_detail_blocked")
                with sentry_sdk.new_scope() as scope:
                    scope.fingerprint = ["forgotten-detail-blocked"]
                    sentry_sdk.capture_message("A forgotten detail was about to reach the model", level="warning")
        return found

    def _make_it_true(self, user, message, msgs, reply, out, seed):
        """The reply says "deleted" but nothing was. Run the delete before the user sees it, or change the reply."""
        out["enforced"] = True
        msgs.pop()
        c = llm.force_call(msgs, TOOLS, "forget_memory", "key", seed=seed)
        out["llm_calls"] += 1
        out["input_tokens"] += c["input_tokens"]; out["output_tokens"] += c["output_tokens"]
        with span("gen_ai.execute_tool", "execute_tool forget_memory", **{
            "gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "forget_memory", "gen_ai.agent.name": "Mira",
            "gen_ai.tool.call.arguments": mask(c["arguments"]), "memory.delete_enforced": True}) as s:
            result = self._tool(user, "forget_memory", c["arguments"])
            if not result.get("deleted"):
                result = self.m.forget_message(user, message)
            s.set_attribute("gen_ai.tool.call.result", mask(result))
            if result.get("deleted"):
                out["held_after_delete"] = self.m.residue(user)
                s.set_attribute("memory.still_held_by", ",".join(out["held_after_delete"]) or "none")
            else:
                s.fail("not_found")
                reply = "I couldn't find that in my memory, so nothing was deleted."
        call = {"name": "forget_memory", "arguments": c["arguments"]}
        out["tools"].append({**call, "result": result, "enforced": True})
        msgs += [{"role": "assistant", "content": f"<tool_call>\n{json.dumps(call)}\n</tool_call>"},
                 {"role": "tool", "content": json.dumps(result)}, {"role": "assistant", "content": reply}]
        return reply

    def turn(self, user, conversation, history, message, seed=None, learn=True):
        """One user message. Returns the reply and what happened on the way."""
        out = {"tools": [], "input_tokens": 0, "output_tokens": 0, "llm_calls": 0}
        set_conversation_id(conversation)
        sentry_sdk.set_user({"id": user})
        with span("gen_ai.invoke_agent", "invoke_agent Mira", **{
            "gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "Mira",
            "gen_ai.conversation.id": conversation,
            "gen_ai.input.messages": json.dumps([{"role": "user", "parts": [{"type": "text", "content": mask(message)}]}]),
        }) as root:
            out["trace_id"] = root._span.trace_id
            with span("gen_ai.memory.client", "search_memory", **{
                "gen_ai.operation.name": "search_memory", "gen_ai.memory.store.id": "context"}) as s:
                memory, origin = self.m.context(user)
                back = self.m.comeback(user, memory)
                s.set_attribute("memory.origin", origin)
                s.set_attribute("memory.forgotten_in_prompt", ",".join(back) or "none")
                if back:
                    s.fail("forgotten_value_in_prompt")
            out["forgotten_in_prompt"] = back
            msgs = [{"role": "system", "content": SYSTEM.format(memory=memory or "(nothing yet)")}, *history,
                    {"role": "user", "content": message}]
            reply, start = "", len(msgs) - 1
            for _ in range(MAX_STEPS):
                if self.check_prompt:
                    out.setdefault("blocked", []).extend(self._check_prompt(user, msgs, start))
                r = llm.chat(msgs, TOOLS, seed=seed, repair=self.repair_calls)
                out["llm_calls"] += 1
                out["input_tokens"] += r["input_tokens"]
                out["output_tokens"] += r["output_tokens"]
                if not r["tool_calls"]:
                    reply = r["text"]
                    msgs.append({"role": "assistant", "content": reply})
                    break
                msgs.append({"role": "assistant", "content": r["text"]})
                for c in r["tool_calls"]:
                    with span("gen_ai.execute_tool", f"execute_tool {c['name']}", **{
                        "gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": c["name"],
                        "gen_ai.agent.name": "Mira"}) as s:
                        result = self._tool(user, c["name"], c["arguments"])
                        s.set_attribute("gen_ai.tool.call.arguments", mask(c["arguments"]))
                        s.set_attribute("gen_ai.tool.call.result", mask(result))
                        if result.get("error") or result.get("status") == "not_found":
                            s.fail(result.get("status") or "bad_tool_call")
                        if c["name"] == "forget_memory" and result.get("deleted"):
                            left = self.m.residue(user)
                            s.set_attribute("memory.still_held_by", ",".join(left) or "none")
                            out["held_after_delete"] = left
                    out["tools"].append({"name": c["name"], "arguments": c["arguments"], "result": result})
                    msgs.append({"role": "tool", "content": json.dumps(result)})
            ran = lambda: any(t["name"] == "forget_memory" and t["result"].get("deleted") for t in out["tools"])
            if self.enforce and ASKED.search(message) and claims_deletion(reply) and not ran():
                reply = self._make_it_true(user, message, msgs, reply, out, seed)
                root.set_attribute("memory.delete_enforced", True)
            root.set_attribute("gen_ai.output.messages", json.dumps(
                [{"role": "assistant", "parts": [{"type": "text", "content": mask(reply)}]}]))
            out["false_claim"] = claims_deletion(reply) and not ran()
            root.set_attribute("memory.false_delete_claim", out["false_claim"])
            if out["false_claim"]:
                root.fail("false_delete_claim")
                with sentry_sdk.new_scope() as scope:
                    scope.fingerprint = ["false-delete-claim"]
                    sentry_sdk.capture_message("Agent told the user a memory was deleted, but nothing was deleted", level="error")
            out["history"] = msgs[start:] if self.keep_tool_history else [
                {"role": "user", "content": message}, {"role": "assistant", "content": reply}]
            if learn:
                self.m.add_message(user, conversation, "user", message)
                self.m.add_message(user, conversation, "assistant", reply)
                with span("queue.publish", "publish summarize", **{"messaging.destination.name": "fp:summaries"}):
                    self.m.enqueue({"user": user, "conversation": conversation,
                                    "trace": sentry_sdk.get_traceparent(), "baggage": sentry_sdk.get_baggage()})
        out["reply"] = reply
        return out
