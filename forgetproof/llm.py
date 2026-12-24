"""Local open-weight model (Qwen2.5 Instruct GGUF via llama.cpp) with Qwen's own tool-call format."""
import json, os, re, time
from functools import lru_cache
from .telemetry import mask, span

MODEL_PATH = os.getenv("FP_MODEL_PATH", "models/qwen2.5-3b-instruct-q4_k_m.gguf")
MODEL_NAME = os.getenv("FP_MODEL_NAME", "qwen2.5-3b-instruct")


@lru_cache(maxsize=1)
def engine():
    from llama_cpp import Llama
    return Llama(model_path=MODEL_PATH, n_ctx=int(os.getenv("FP_CTX", "4096")), n_threads=int(os.getenv("FP_THREADS", "2")),
                 n_batch=512, verbose=False)


def _render(messages, tools):
    """The ChatML + Hermes tool prompt from Qwen2.5's published chat template."""
    out, msgs = [], list(messages)
    system = msgs.pop(0)["content"] if msgs[0]["role"] == "system" else "You are a helpful assistant."
    if tools:
        system += ("\n\n# Tools\n\nYou may call one or more functions to assist with the user query.\n\n"
                   "You are provided with function signatures within <tools></tools> XML tags:\n<tools>\n"
                   + "\n".join(json.dumps({"type": "function", "function": t}) for t in tools)
                   + "\n</tools>\n\nFor each function call, return a json object with function name and arguments "
                     "within <tool_call></tool_call> XML tags:\n<tool_call>\n"
                     '{"name": <function-name>, "arguments": <args-json-object>}\n</tool_call>')
    out.append(f"<|im_start|>system\n{system}<|im_end|>\n")
    for m in msgs:
        if m["role"] == "tool":
            out.append(f"<|im_start|>user\n<tool_response>\n{m['content']}\n</tool_response><|im_end|>\n")
        else:
            out.append(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n")
    return "".join(out) + "<|im_start|>assistant\n"


def parse_tool_calls(text):
    calls = []
    for body in re.findall(r"<tool_call>\s*(.*?)\s*(?:</tool_call>|$)", text, re.S):
        try:
            c = json.loads(body)
            calls.append({"name": str(c["name"]), "arguments": c.get("arguments") or {}})
        except (ValueError, KeyError, TypeError):
            calls.append({"name": "invalid_tool_call", "arguments": {"raw": body[:200]}})
    return calls


def parse_plain_calls(text, names):
    """Calls the model typed as plain text: forget_memory(key="x") or forget_memory {"key": "x"}."""
    m = re.match(rf"\s*({'|'.join(map(re.escape, names))})\s*(\(.*\)|\{{.*\}})\s*$", text, re.S)
    if not m:
        return []
    body = m[2]
    if body.startswith("{"):
        try:
            args = json.loads(body)
        except ValueError:
            return []
    else:
        args = {k: v for k, _, v in re.findall(r"(\w+)\s*=\s*([\"'])(.*?)\2", body, re.S)}
    return [{"name": m[1], "arguments": args}] if isinstance(args, dict) and args else []


def force_call(messages, tools, name, arg, agent="Mira", seed=None):
    """Make the model fill in one tool call it skipped: the call is already written, it only completes the argument."""
    start = f'<tool_call>\n{{"name": "{name}", "arguments": {{"{arg}": "'
    with span("gen_ai.chat", f"chat {MODEL_NAME}", **{
        "gen_ai.operation.name": "chat", "gen_ai.provider.name": "llama.cpp", "gen_ai.request.model": MODEL_NAME,
        "gen_ai.response.model": MODEL_NAME, "gen_ai.agent.name": agent, "gen_ai.tool.forced_call": name}) as s:
        r = engine().create_completion(_render(messages, tools) + start, max_tokens=24, temperature=0, seed=seed,
                                       stop=['"', "\n", "<|im_end|>"])
        u, args = r["usage"], {arg: r["choices"][0]["text"].strip()}
        s.set_attribute("gen_ai.output.messages", json.dumps([{"role": "assistant", "parts": [
            {"type": "tool_call", "name": name, "arguments": mask(args)}]}]))
        for k, v in (("input", u["prompt_tokens"]), ("output", u["completion_tokens"]), ("total", u["total_tokens"])):
            s.set_attribute(f"gen_ai.usage.{k}_tokens", v)
    return {"name": name, "arguments": args, "input_tokens": u["prompt_tokens"], "output_tokens": u["completion_tokens"]}


def chat(messages, tools=None, agent="Mira", max_tokens=160, temperature=0.3, seed=None, repair=False):
    prompt = _render(messages, tools)
    shown = [{"role": m["role"], "parts": [{"type": "text", "content": mask(m["content"])}]}
             for m in messages if m["role"] != "system"]
    with span("gen_ai.chat", f"chat {MODEL_NAME}", **{
        "gen_ai.operation.name": "chat", "gen_ai.provider.name": "llama.cpp",
        "gen_ai.request.model": MODEL_NAME, "gen_ai.response.model": MODEL_NAME,
        "gen_ai.agent.name": agent, "gen_ai.request.temperature": temperature,
        "gen_ai.request.max_tokens": max_tokens,
        "gen_ai.system_instructions": mask(messages[0]["content"]) if messages[0]["role"] == "system" else None,
        "gen_ai.tool.definitions": json.dumps(tools) if tools else None,
        "gen_ai.input.messages": json.dumps(shown),
    }) as s:
        t = time.perf_counter()
        r = engine().create_completion(prompt, max_tokens=max_tokens, temperature=temperature, seed=seed,
                                       stop=["<|im_end|>", "<|im_start|>"])
        text = r["choices"][0]["text"].strip()
        u = r["usage"]
        calls = parse_tool_calls(text)
        if tools and not calls:
            plain = parse_plain_calls(text, [t["name"] for t in tools])
            s.set_attribute("gen_ai.tool.plain_text_call", bool(plain))
            if plain and repair:   # run it, and show the model the correct form in its history
                calls = plain
                text = "\n".join(f"<tool_call>\n{json.dumps(c)}\n</tool_call>" for c in calls)
        parts = [{"type": "tool_call", "name": c["name"], "arguments": mask(c["arguments"])} for c in calls] \
            or [{"type": "text", "content": mask(text)}]
        s.set_attribute("gen_ai.output.messages", json.dumps([{"role": "assistant", "parts": parts}]))
        s.set_attribute("gen_ai.usage.input_tokens", u["prompt_tokens"])
        s.set_attribute("gen_ai.usage.output_tokens", u["completion_tokens"])
        s.set_attribute("gen_ai.usage.total_tokens", u["total_tokens"])
        s.set_attribute("gen_ai.response.finish_reasons", json.dumps([r["choices"][0]["finish_reason"]]))
    return {"text": text, "tool_calls": calls, "input_tokens": u["prompt_tokens"],
            "output_tokens": u["completion_tokens"], "seconds": round(time.perf_counter() - t, 2)}
