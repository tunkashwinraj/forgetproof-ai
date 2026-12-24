"""Turn evidence/ into web/data.json. Every number on the site comes from here."""
import json, pathlib, statistics as st, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from forgetproof.scenarios import SCENARIOS
E = pathlib.Path("evidence"); NEEDLES = {s["label"]: s["needles"] for s in SCENARIOS}
KEEP = ("gen_ai.tool.call.arguments", "gen_ai.tool.call.result", "gen_ai.output.messages", "gen_ai.usage.input_tokens",
        "gen_ai.usage.output_tokens", "memory.origin", "memory.forgotten_in_prompt", "memory.still_held_by",
        "memory.forgotten_in_snapshot", "memory.write_accepted", "memory.write_reason", "memory.brought_back",
        "memory.false_delete_claim", "error.type", "gen_ai.agent.name")
out = {"releases": [], "model": None}
for f in sorted(E.glob("runs-v?-t1.json")):
    d = json.loads(f.read_text()); out["model"] = d["model"]
    traces = {}
    for line in (E / f.name.replace("runs", "spans").replace(".json", ".jsonl")).read_text().splitlines():
        s = json.loads(line); traces.setdefault(s["trace_id"], []).append(s)
    runs = []
    for r in d["runs"]:
        turns = []
        for t in r["turns"]:
            sp = sorted(traces.get(t["trace_id"], []), key=lambda s: s["start"]); t0 = sp[0]["start"] if sp else 0
            turns.append({"user": t["user"], "reply": t["reply"], "trace": t["trace_id"], "tokens": t["input_tokens"] + t["output_tokens"],
                          "seconds": t["seconds"], "falseClaim": t["false_claim"], "tools": [x["name"] for x in t["tools"]],
                          "spans": [{"id": s["span_id"], "p": s["parent_id"], "op": s["op"], "name": s["name"], "a": round(s["start"] - t0, 3),
                                     "b": round(s["end"] - t0, 3), "bad": s["status"] == "error",
                                     "x": {k: s["attributes"][k] for k in KEEP if k in s["attributes"]}} for s in sp]})
        runs.append({"who": r["scenario"], "needles": (["48 Larkspur Lane"] if r["scenario"] == "home_address" else []) + NEEDLES[r["scenario"]], "deleted": r["delete_tool_succeeded"], "falseClaim": r["false_claim"],
                     "after": r["held_right_after_delete"], "later": r["held_next_session"], "leaked": r["leaked"], "kept": r["kept_ok"], "turns": turns})
    R, J = d["runs"], d["jobs"]
    turns = [t for r in R for t in r["turns"]]
    out["releases"].append({"id": d["release"], "policy": d["policy"], "runs": runs, "stats": {
        "n": len(R), "deleted": sum(r["delete_tool_succeeded"] for r in R), "falseClaims": sum(r["false_claim"] for r in R),
        "leaked": sum(r["leaked"] for r in R), "kept": sum(r["kept_ok"] for r in R),
        "cameBack": sum(bool(j["accepted"] and j["brought_back"]) for j in J),
        "cameBackUsers": len({j["user"] for j in J if j["accepted"] and j["brought_back"]}),
        "raced": sum(bool(j["accepted"] and j["brought_back"] and not j["snapshot_had_deleted_value"]) for j in J),
        "refused": sum(not j["accepted"] for j in J), "jobs": len(J),
        "llmCalls": sum(r["llm_calls"] for r in R) + len(J),
        "tokens": sum(r["input_tokens"] + r["output_tokens"] for r in R) + sum(j["input_tokens"] + j["output_tokens"] for j in J),
        "summarizerTokens": sum(j["input_tokens"] + j["output_tokens"] for j in J),
        "medianTurn": round(st.median(t["seconds"] for t in turns), 1), "medianSummary": round(st.median(j["seconds"] for j in J), 1) if J else None}})
if (E / "mem0.json").exists():
    m = json.loads((E / "mem0.json").read_text()); by = {s["label"]: s for s in SCENARIOS}
    out["mem0"] = {"version": m["mem0"], "rows": [{"who": r["scenario"], "saved": r["saved"], "back": r["came_back"], "tell": by[r["scenario"]]["tell"],
        "forget": by[r["scenario"]]["forget"], "needles": (["48 Larkspur Lane"] if r["scenario"] == "home_address" else []) + NEEDLES[r["scenario"]],
        "after": r["after"], "final": r["final"], "trace": r["trace_id"]} for r in m["rows"]]}
    if (E / "mem0-fixed.json").exists():
        f = json.loads((E / "mem0-fixed.json").read_text())["rows"]
        out["mem0"]["fixed"] = {"runs": len(f), "back": sum(r["came_back"] for r in f), "kept": sum(r["kept"] for r in f)}
    out["mem0"]["others"] = []
    for d in sorted(p for p in E.iterdir() if p.is_dir()):
        g = lambda n: json.loads((d / n).read_text()) if (d / n).exists() else None
        a, b = g("mem0.json"), g("mem0-fixed.json")
        if a and b: out["mem0"]["others"].append({"model": a["model"], "n": len(a["rows"]), "back": sum(r["came_back"] for r in a["rows"]), "fixed": sum(r["came_back"] for r in b["rows"])})
    print("mem0", sum(r["saved"] for r in m["rows"]), "saved", sum(r["came_back"] for r in m["rows"]), "back")
second = {}
for v in ("v5", "v6"):   # the same agent code on a second model
    f = E / "hermes-3-3b" / f"runs-{v}-t1.json"
    if f.exists():
        R = json.loads(f.read_text())["runs"]
        second[v] = {"n": len(R), "falseClaims": sum(r["false_claim"] for r in R), "leaked": sum(r["leaked"] for r in R)}
if len(second) == 2: out["second"] = second
pathlib.Path("web/data.json").write_text(json.dumps(out, separators=(",", ":")))
for r in out["releases"]: print(r["id"], r["stats"])
