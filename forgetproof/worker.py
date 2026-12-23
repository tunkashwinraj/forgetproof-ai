"""The background summarizer: its own process and its own model instance, like a real job worker."""
import argparse, json, os, signal, sys, time
import sentry_sdk
from sentry_sdk.ai import set_conversation_id
from . import llm, telemetry
from .memory import Memory
from .scenarios import register_all
from .telemetry import mask, span

PROMPT = """You maintain a short profile of the user from their chat transcript.
Write one line per lasting fact about the user, as "- fact". Keep exact names and numbers.
Only use facts the user stated. If there are none, write "- none"."""


def process(m, job):
    user = job["user"]
    set_conversation_id(job["conversation"])
    sentry_sdk.set_user({"id": user})
    with span("queue.process", "summarize memory", **{
        "messaging.destination.name": "fp:summaries", "gen_ai.conversation.id": job["conversation"]}) as root:
        with span("db.query", "snapshot transcript") as s:
            epoch, msgs = m.snapshot(user)
            s.set_attribute("memory.epoch", epoch)
            stale = m.comeback(user, "\n".join(c for _, c in msgs))
            s.set_attribute("memory.forgotten_in_snapshot", ",".join(stale) or "none")
        text = "\n".join(f"{r}: {c}" for r, c in msgs)
        r = llm.chat([{"role": "system", "content": PROMPT}, {"role": "user", "content": text}],
                     agent="Summarizer", max_tokens=120, temperature=0)
        with span("gen_ai.memory.client", "upsert_memory", **{
            "gen_ai.operation.name": "upsert_memory", "gen_ai.memory.store.id": "summary",
            "gen_ai.memory.records": mask(r["text"])}) as s:
            ok, reason = m.commit_summary(user, epoch, r["text"])
            back = m.comeback(user, r["text"])
            s.set_attribute("memory.write_accepted", ok)
            s.set_attribute("memory.write_reason", reason)
            s.set_attribute("memory.brought_back", ",".join(back) or "none")
            if ok and back:
                s.fail("deleted_memory_came_back")
                root.fail("deleted_memory_came_back")
                with sentry_sdk.new_scope() as scope:
                    scope.fingerprint = ["deleted-memory-came-back", m.policy]
                    scope.set_tag("memory.key", mask(back[0]))
                    scope.set_context("memory", {
                        "written_by": "summarizer", "snapshot_epoch": epoch,
                        "snapshot_taken": "after the delete" if stale else "before the delete"})
                    sentry_sdk.capture_message(f"Deleted memory came back: summarizer rewrote it ({m.policy})", level="error")
        if not ok:
            m.enqueue(job | {"retry": job.get("retry", 0) + 1}) if job.get("retry", 0) < 2 else None
    return {"accepted": ok, "reason": reason, "brought_back": back, "seconds": r["seconds"],
            "input_tokens": r["input_tokens"], "output_tokens": r["output_tokens"],
            "snapshot_had_deleted_value": bool(stale)}


def main():
    p = argparse.ArgumentParser(); p.add_argument("--policy", required=True); p.add_argument("--release", default="dev"); p.add_argument("--log", required=True)
    a = p.parse_args()
    telemetry.init("summarizer", a.policy, a.release); register_all()
    m = Memory(a.policy); llm.engine(); m.search("warmup", "x")
    m.r.set("fp:worker_ready", a.policy)
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    while not stop:
        job = m.next_job()
        if not job:
            continue
        try:
            with sentry_sdk.isolation_scope():
                sentry_sdk.continue_trace({"sentry-trace": job["trace"], "baggage": job["baggage"]})
                out = process(m, job)
            with open(a.log, "a") as f:
                f.write(json.dumps({"user": job["user"], "at": time.time(), **out}) + "\n")
        except Exception as e:
            sentry_sdk.capture_exception(e)
            print("worker error:", type(e).__name__, e, file=sys.stderr, flush=True)
        finally:
            m.job_done()
    sentry_sdk.flush(timeout=20)


if __name__ == "__main__":
    main()
