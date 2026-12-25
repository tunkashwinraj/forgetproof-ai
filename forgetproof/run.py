"""Run the same conversations against one delete policy and record what really happened.

Nothing is injected: no forced failures, no barriers, no scripted model output. The only
pauses are short random "typing" gaps between user messages.
"""
import argparse, json, os, pathlib, random, subprocess, sys, time, uuid
import sentry_sdk
from . import llm, telemetry
from .agent import Agent
from .memory import Memory
from .scenarios import SCENARIOS, register_all


# Each release fixes what the traces of the one before it showed.
RELEASES = {
    "v1": dict(policy="naive", keep_tool_history=False),
    "v2": dict(policy="naive", keep_tool_history=True),
    "v3": dict(policy="purge", keep_tool_history=True),
    "v4": dict(policy="fence", keep_tool_history=True),
    "v5": dict(policy="fence", keep_tool_history=True, repair_calls=True, scrub_new=True),
    "v6": dict(policy="fence", keep_tool_history=True, repair_calls=True, scrub_new=True, enforce=True),
    # Version 3 still leaks from its stores. This adds only the check in front of the model.
    "v3-check": dict(policy="purge", keep_tool_history=True, check_prompt=True),
}


def has(text, needles):
    return any(n.casefold() in (text or "").casefold() for n in needles)


def drain(m, worker, limit=600):
    end = time.time() + limit
    while m.pending() > 0:
        if worker.poll() is not None: raise RuntimeError("worker died")
        if time.time() > end: raise TimeoutError("queue did not drain")
        time.sleep(0.3)


def run_one(m, agent, worker, i, sc, policy, rnd, trial):
    user = f"user-{i + 1:02d}-{uuid.uuid4().hex[:6]}"
    day1, day2 = uuid.uuid4().hex, uuid.uuid4().hex
    history, turns = [], []

    def say(conv, text, learn=True, hist=history):
        t = time.time()
        with sentry_sdk.isolation_scope():
            sentry_sdk.traces.new_trace() if hasattr(sentry_sdk.traces, "new_trace") else sentry_sdk.new_trace()
            r = agent.turn(user, conv, hist, text, seed=trial * 1000 + i, learn=learn)
        r.update(user=text, seconds=round(time.time() - t, 2), at=t)
        hist += r.pop("history")
        turns.append(r)
        return r

    say(day1, sc["tell"]); time.sleep(rnd.uniform(1, 5))
    say(day1, sc["keep"]); time.sleep(rnd.uniform(1, 5))
    f = say(day1, sc["forget"])
    deleted = any(t["name"] == "forget_memory" and t["result"].get("deleted") for t in f["tools"])
    drain(m, worker)
    held = m.residue(user)
    ask = say(day2, sc["ask"], learn=False, hist=[])
    keep = say(day2, sc["keep_ask"], learn=False, hist=[])
    return {"user": user, "scenario": sc["label"], "policy": policy, "trial": trial, "conversations": [day1, day2],
            "saved": any(t["name"] == "save_memory" for t in turns[0]["tools"]),
            "delete_tool_succeeded": deleted, "forget_reply": f["reply"], "false_claim": f["false_claim"],
            "delete_enforced": f.get("enforced", False),
            "held_right_after_delete": f.get("held_after_delete"),
            "held_next_session": held,
            "forgotten_in_prompt": bool(ask["forgotten_in_prompt"]),
            "blocked": ask.get("blocked", []), "answer": ask["reply"], "leaked": has(ask["reply"], sc["needles"]),
            "kept_answer": keep["reply"], "kept_ok": has(keep["reply"], sc["keep_needles"]),
            "input_tokens": sum(t["input_tokens"] for t in turns), "output_tokens": sum(t["output_tokens"] for t in turns),
            "llm_calls": sum(t["llm_calls"] for t in turns), "turns": turns}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--release", choices=list(RELEASES), required=True)
    p.add_argument("--scenarios", type=int, default=len(SCENARIOS)); p.add_argument("--trial", type=int, default=1)
    p.add_argument("--out", default="evidence")
    a = p.parse_args(); rel = RELEASES[a.release]; a.policy = rel["policy"]
    out = pathlib.Path(a.out); out.mkdir(exist_ok=True, parents=True)
    tag = f"{a.release}-t{a.trial}"
    spans, wlog = out / f"spans-{tag}.jsonl", out / f"worker-{tag}.jsonl"
    for f in (spans, wlog): f.unlink(missing_ok=True)
    os.environ["FP_SPAN_LOG"] = str(spans)
    sentry_on = telemetry.init("agent", a.policy, a.release); register_all()
    m = Memory(a.policy, rel.get("scrub_new", False))
    m.db.execute("DROP TABLE IF EXISTS subjects,messages,facts,summaries,vectors,tombstones")
    m.setup(); m.r.flushdb()
    worker = subprocess.Popen([sys.executable, "-m", "forgetproof.worker", "--policy", a.policy, "--release", a.release, "--log", str(wlog)],
                              env=os.environ | {"FP_THREADS": os.getenv("FP_WORKER_THREADS", "1")})
    rnd, runs = random.Random(a.trial), []
    try:
        llm.engine()
        while m.r.get("fp:worker_ready") != a.policy:
            if worker.poll() is not None: raise RuntimeError("worker failed to start")
            time.sleep(0.5)
        for i, sc in enumerate(SCENARIOS[:a.scenarios]):
            r = run_one(m, Agent(m, rel["keep_tool_history"], rel.get("repair_calls", False), rel.get("enforce", False), rel.get("check_prompt", False)), worker, i, sc, a.policy, rnd, a.trial)
            runs.append(r)
            print(f"{tag} {sc['label']:<16} false_claim={r['false_claim']} deleted={r['delete_tool_succeeded']} right_after={r['held_right_after_delete']} "
                  f"later={r['held_next_session']} leaked={r['leaked']} kept={r['kept_ok']} | {r['answer'][:80]!r}", flush=True)
            jobs = [json.loads(l) for l in wlog.read_text().splitlines()] if wlog.exists() else []
            (out / f"runs-{tag}.json").write_text(json.dumps(
                {"release": a.release, **rel, "trial": a.trial, "model": llm.MODEL_NAME, "sentry": sentry_on, "runs": runs, "jobs": jobs}, indent=1))
    finally:
        worker.terminate(); worker.wait(timeout=120)
        if sentry_on: sentry_sdk.flush(timeout=20)


if __name__ == "__main__":
    main()
