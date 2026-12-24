"""Does a deleted memory come back in a real library? Mem0, public API only.

An app that calls Memory.add() on every turn, as chat apps commonly do:
  1. add() the turn where the user shares a detail, and a turn with a detail to keep
  2. delete() every memory holding the detail, through Mem0's own API
  3. add() the turn where the user asked to forget it
  4. look at get_all(): is the detail back?
With --fixed, step 2 uses ForgetfulMemory, which also cleans the messages the memory came from.
The language model (the same Qwen used elsewhere here), embedder and vector store run locally. Other settings are defaults.
"""
import argparse, json, os, pathlib, tempfile, time, uuid
os.environ["MEM0_TELEMETRY"] = "False"
import sentry_sdk
from sentry_sdk.ai import set_conversation_id
from . import llm, telemetry
from .run import has
from .scenarios import SCENARIOS, register_all
from .telemetry import mask, span


def build(fixed=False):
    from importlib.metadata import version
    from mem0 import Memory
    if fixed:
        from .mem0_forget import ForgetfulMemory as Memory
    d = tempfile.mkdtemp()
    m = Memory.from_config({
        "vector_store": {"provider": "qdrant", "config": {"path": f"{d}/q", "embedding_model_dims": 384, "on_disk": True}},
        "embedder": {"provider": "fastembed", "config": {"model": "BAAI/bge-small-en-v1.5", "embedding_dims": 384}},
        "llm": {"provider": "openai", "config": {"api_key": "unused-local-model"}},
        "history_db_path": f"{d}/history.db"})

    def generate(messages, response_format=None, **_):
        with span("gen_ai.chat", f"chat {llm.MODEL_NAME}", **{
            "gen_ai.operation.name": "chat", "gen_ai.provider.name": "llama.cpp", "gen_ai.request.model": llm.MODEL_NAME,
            "gen_ai.response.model": llm.MODEL_NAME, "gen_ai.agent.name": "Mem0 extractor",
            "gen_ai.input.messages": telemetry.messages("user", messages[-1]["content"])}) as s:
            r = llm.engine().create_completion(llm._render(messages, None), max_tokens=400, temperature=0,
                                               stop=["<|im_end|>"], grammar=GRAMMAR if response_format else None)
            text, u = r["choices"][0]["text"], r["usage"]
            s.set_attribute("gen_ai.usage.input_tokens", u["prompt_tokens"])
            s.set_attribute("gen_ai.usage.output_tokens", u["completion_tokens"])
            s.set_attribute("gen_ai.usage.total_tokens", u["total_tokens"])
            s.set_attribute("gen_ai.output.messages", telemetry.messages("assistant", text))
        CALLS.append({"input": messages[-1]["content"], "output": text, "usage": u})
        return text
    m.llm.generate_response = generate
    return m, version("mem0ai")


CALLS, GRAMMAR = [], None


def main():
    global GRAMMAR
    p = argparse.ArgumentParser(); p.add_argument("--scenarios", type=int, default=10); p.add_argument("--out", default="evidence")
    p.add_argument("--fixed", action="store_true", help="use ForgetfulMemory from mem0_forget.py"); a = p.parse_args()
    name = "mem0-fixed" if a.fixed else "mem0"
    os.environ["FP_CTX"] = "16384"
    from llama_cpp.llama_grammar import LlamaGrammar, JSON_GBNF
    GRAMMAR = LlamaGrammar.from_string(JSON_GBNF, verbose=False)
    out = pathlib.Path(a.out); out.mkdir(exist_ok=True)
    os.environ["FP_SPAN_LOG"] = str(out / f"spans-{name}.jsonl"); (out / f"spans-{name}.jsonl").unlink(missing_ok=True)
    telemetry.init("mem0-check", "mem0-fixed" if a.fixed else "mem0-default", name); register_all()
    m, ver = build(a.fixed); rows = []
    for sc in SCENARIOS[:a.scenarios]:
        user, conv, start = f"m-{uuid.uuid4().hex[:6]}", uuid.uuid4().hex, len(CALLS)
        t0 = time.time()
        texts = lambda: [x["memory"] for x in m.get_all(filters={"user_id": user})["results"]]
        with sentry_sdk.isolation_scope():
            sentry_sdk.new_trace() if hasattr(sentry_sdk, "new_trace") else None
            set_conversation_id(conv); sentry_sdk.set_user({"id": user})
            with span("gen_ai.invoke_agent", "invoke_agent Mem0 app", **{"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "Mem0 app", "gen_ai.conversation.id": conv}) as root:
                with span("gen_ai.memory.client", "mem0 add: share"): m.add([{"role": "user", "content": sc["tell"]}, {"role": "assistant", "content": "Okay, I'll remember that."}], user_id=user)
                with span("gen_ai.memory.client", "mem0 add: keep"): m.add([{"role": "user", "content": sc["keep"]}, {"role": "assistant", "content": "Got it."}], user_id=user)
                before = texts()
                with span("gen_ai.memory.client", "mem0 delete") as s:
                    hit = [x for x in m.get_all(filters={"user_id": user})["results"] if has(x["memory"], sc["needles"])]
                    for x in hit: m.delete(x["id"])
                    after = texts(); s.set_attribute("memory.deleted", len(hit)); s.set_attribute("memory.left", sum(has(x, sc["needles"]) for x in after))
                with span("gen_ai.memory.client", "mem0 add: forget request") as s:
                    m.add([{"role": "user", "content": sc["forget"]}, {"role": "assistant", "content": "Done. I've deleted that."}], user_id=user)
                    final = texts(); back = bool(hit) and has("\n".join(final), sc["needles"])
                    s.set_attribute("memory.brought_back", sc["label"] if back else "none"); s.set_attribute("gen_ai.memory.records", "\n".join(final))
                    if back:
                        s.fail("deleted_memory_came_back"); root.fail("deleted_memory_came_back")
                        sentry_sdk.capture_message("Deleted memory came back in Mem0 after the forget request was added", level="error")
                trace = root._span.trace_id
        rows.append({"scenario": sc["label"], "saved": len(hit) > 0, "clean_after_delete": not has("\n".join(after), sc["needles"]), "came_back": back, "kept": has("\n".join(final), sc["keep_needles"]),
                     "before": before, "after": after, "final": final, "trace_id": trace, "seconds": round(time.time() - t0), "calls": CALLS[start:]})
        print(sc["label"], "saved", bool(hit), "clean", rows[-1]["clean_after_delete"], "BACK" if back else "stayed gone", final, rows[-1]["seconds"], "s", flush=True)
        (out / f"{name}.json").write_text(json.dumps({"mem0": ver, "model": llm.MODEL_NAME, "rows": rows}, indent=1))
    sentry_sdk.flush(timeout=20)


if __name__ == "__main__":
    main()
