const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const CHANGE = { v1: "Delete removes the saved fact", v2: "Tool calls stay in chat history", v3: "Summary and cache deleted too", v4: "Source messages cleaned, late writes refused", v5: "Typed-out calls run, own replies cleaned", v6: "Code checks every delete claim" };
const STORES = { facts: "Saved facts", summary: "Summary", vectors: "Search index", transcript: "Transcript", cache: "Prompt cache" };
const NAMES = { "invoke_agent Mira": "Agent turn", "search_memory": "Load memory", "publish summarize": "Queue summary job", "summarize memory": "Background summarizer", "snapshot transcript": "Read transcript", "upsert_memory": "Write summary" };
const spanName = s => NAMES[s.name] || (s.op === "gen_ai.chat" ? (s.x["gen_ai.agent.name"] === "Summarizer" ? "Summarizer model call" : "Model call") : s.name.replace("execute_tool ", "Tool: "));
const kind = s => s.op === "gen_ai.chat" ? "llm" : s.op === "gen_ai.execute_tool" ? "tool" : s.op === "queue.process" ? "work" : "";
const dur = s => { const d = s.b - s.a; return d < 1 ? Math.max(1, Math.round(d * 1000)) + " ms" : d.toFixed(1) + " s"; };
const title = w => { const t = w.replace(/_/g, " ").replace("ex partner", "ex-partner"); return t[0].toUpperCase() + t.slice(1); };
function mark(text, needles) { const p = needles.map(n => esc(n).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|"); return esc(text).replace(new RegExp(`(${p})`, "gi"), "<mark>$1</mark>"); }
function tree(spans) { const by = {}, depth = {}, out = []; spans.forEach(s => by[s.id] = s); (function walk(p) { spans.filter(s => p === null ? !by[s.p] : s.p === p).forEach(s => { depth[s.id] = p === null ? 0 : depth[p] + 1; out.push([s, depth[s.id]]); walk(s.id); }); })(null); return out; }
