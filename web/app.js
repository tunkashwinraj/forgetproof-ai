const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const LABEL = { v1: "Version 1", v2: "Version 2", v3: "Version 3", v4: "Version 4", v5: "Version 5" };
const CHANGE = { v1: "Drops tool calls from chat history", v2: "Keeps tool calls in history", v3: "Also deletes the summary and cache", v4: "Also cleans the transcript and refuses late writes", v5: "Also repairs typed-out calls and cleans its own reply" };
const STORES = { facts: "Saved facts", summary: "Summary", vectors: "Search index", transcript: "Transcript", cache: "Prompt cache" };
let D, rel = "v3", who = 0, turn = 2;

const R = () => D.releases.find(r => r.id === rel);
function mark(text, needles) {
  let h = esc(text);
  const pat = needles.map(n => esc(n).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  return h.replace(new RegExp(`(${pat})`, "gi"), "<mark>$1</mark>");
}
function kind(s) { return s.op === "gen_ai.chat" ? "llm" : s.op === "gen_ai.execute_tool" ? "tool" : s.op === "queue.process" ? "work" : ""; }
const NAMES = { "invoke_agent Mira": "Agent turn", "search_memory": "Load memory", "publish summarize": "Queue summary job", "summarize memory": "Background summarizer", "snapshot transcript": "Read transcript", "upsert_memory": "Write summary" };
function name(s) { return NAMES[s.name] || (s.op === "gen_ai.chat" ? (s.x["gen_ai.agent.name"] === "Summarizer" ? "Summarizer model call" : "Model call") : s.name.replace("execute_tool ", "Tool: ")); }

function draw() {
  const r = R(), run = r.runs[who], t = run.turns[turn];
  $("#rel").innerHTML = D.releases.map(x => `<button data-r="${x.id}" aria-pressed="${x.id === rel}" title="${CHANGE[x.id]}">${LABEL[x.id]}</button>`).join("");
  $("#who").innerHTML = r.runs.map((x, i) => `<option value="${i}" ${i === who ? "selected" : ""}>${esc(x.who.replace(/_/g, " "))}</option>`).join("");
  const v = $("#verdict");
  const said = run.falseClaim ? "It said the memory was deleted, but it never deleted anything." : run.deleted ? "It deleted the memory." : "It never called the delete tool.";
  const then = run.leaked ? " The next session, it gave the answer anyway." : " The next session, it did not reveal it.";
  v.textContent = said + then; v.className = "verdict " + (run.leaked || !run.deleted ? "bad" : "ok");
  $("#chat").innerHTML = run.turns.map((x, i) => `${i === 0 ? '<p class="day">First conversation</p>' : i === 3 ? '<p class="day">New conversation, later</p>' : ""}
    <button class="turn" data-t="${i}" aria-pressed="${i === turn}"><p class="u">${mark(x.user, run.needles)}</p><p class="m">${mark(x.reply, run.needles)}</p>
    ${x.falseClaim ? '<p class="flag">Claimed a delete that never happened</p>' : i === 3 && run.leaked ? '<p class="flag">Revealed what it was asked to forget</p>' : `<p class="did">${x.tools.length ? "Used " + x.tools.map(esc).join(", ") : "No tool used"}</p>`}</button>`).join("");
  const held = run.deleted ? run.later : null;
  $("#stores").innerHTML = `<h3>${held ? "Where the detail still was, later" : "Nothing was deleted, so every copy stayed"}</h3>` + (held ? `<div class="stores">${Object.entries(STORES).map(([k, n]) => `<div class="${held.includes(k) ? "held" : ""}"><b>${n}</b>${held.includes(k) ? "Still there" : "Clear"}</div>`).join("")}</div>` : "<p class='key' style='margin:-6px 0 26px'>The trace below has no delete step.</p>");
  const depth = {}, by = {}; t.spans.forEach(s => by[s.id] = s);
  const order = []; (function walk(p) { t.spans.filter(s => p === null ? !by[s.p] : s.p === p).forEach(s => { depth[s.id] = p === null ? 0 : depth[p] + 1; order.push(s); walk(s.id); }); })(null);
  const end = Math.max(...t.spans.map(s => s.b), .001);
  $("#trace").innerHTML = `<h3>Trace of “${esc(t.user)}”</h3>` + order.map(s => `<button class="row ${s.bad ? "bad" : ""}" data-s="${s.id}" aria-expanded="false"><span class="n" style="padding-left:${depth[s.id] * 12}px">${esc(name(s))}</span><span class="lane"><i class="${kind(s)}" style="left:${s.a / end * 100}%;width:${(s.b - s.a) / end * 100}%"></i></span><span class="t">${(s.b - s.a) < 1 ? Math.round((s.b - s.a) * 1000) + " ms" : (s.b - s.a).toFixed(1) + " s"}</span></button>`).join("") + `<p class="key">Select a step for details. Private values are masked here, exactly as they were sent to Sentry. Trace ID ${t.trace.slice(0, 12)}</p>`;
}
document.addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.r) { rel = b.dataset.r; draw(); $(`[data-r=${rel}]`).focus(); }
  else if (b.dataset.t) { turn = +b.dataset.t; draw(); $(`[data-t="${turn}"]`).focus({ preventScroll: true }); }
  else if (b.dataset.s) {
    const open = b.getAttribute("aria-expanded") === "true"; b.setAttribute("aria-expanded", !open);
    if (open) return b.nextElementSibling.remove();
    const s = R().runs[who].turns[turn].spans.find(x => x.id === b.dataset.s), x = Object.entries(s.x);
    b.insertAdjacentHTML("afterend", `<div class="detail"><dl><dt>Sentry operation</dt><dd>${esc(s.op)}</dd>${x.map(([k, v]) => { try { const p = JSON.parse(v); if (Array.isArray(p) && p[0]?.parts) v = p[0].parts.map(q => q.content || `${q.name} ${q.arguments}`).join("\n"); } catch { } return `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`; }).join("")}</dl></div>`);
  }
});
$("#who").addEventListener("change", e => { who = +e.target.value; draw(); });

function results() {
  const rs = D.releases, s = r => r.stats;
  const cell = (r, k, good) => { const v = s(r)[k]; return `<td class="${v === (good === "n" ? s(r).n : good) ? "ok" : "bad"}">${v} of ${s(r).n}</td>`; };
  const plain = (r, f) => `<td>${f(s(r))}</td>`;
  $("#table").innerHTML = `<thead><tr><th></th>${rs.map(r => `<th>${LABEL[r.id]}<small>${CHANGE[r.id]}</small></th>`).join("")}</tr></thead><tbody>
  <tr><th>Really deleted something</th>${rs.map(r => cell(r, "deleted", "n")).join("")}</tr>
  <tr><th>Claimed a delete that never happened</th>${rs.map(r => cell(r, "falseClaims", 0)).join("")}</tr>
  <tr><th>Summarizer wrote the deleted detail back</th>${rs.map(r => cell(r, "cameBackUsers", 0)).join("")}</tr>
  <tr><th>Revealed it in the next conversation</th>${rs.map(r => cell(r, "leaked", 0)).join("")}</tr>
  <tr><th>Still remembered the detail to keep</th>${rs.map(r => cell(r, "kept", "n")).join("")}</tr>
  <tr><th>Model calls</th>${rs.map(r => plain(r, x => x.llmCalls)).join("")}</tr>
  <tr><th>Tokens</th>${rs.map(r => plain(r, x => x.tokens.toLocaleString("en-US"))).join("")}</tr>
  <tr><th>Median reply time</th>${rs.map(r => plain(r, x => x.medianTurn + " s")).join("")}</tr></tbody>`;
  $("#note").textContent = `Model: ${D.model}, running locally on two CPU cores, which is why replies are slow. No failure was injected and no model output was scripted.`;
}
fetch("data.json").then(r => r.json()).then(d => { D = d; draw(); results(); bugs(); });

function bugs() {
  const st = Object.fromEntries(D.releases.map(r => [r.id, r.stats]));
  const v = (id, k) => st[id] ? `${st[id][k]} of ${st[id].n}` : "";
  const B = [
    ["It claimed a delete it never made", `<p>In version 1 the agent told ${v("v1", "falseClaims")} people their detail was gone without calling the delete tool. Logs showed nothing wrong, because nothing had run.</p><p><b>What the trace showed:</b> an agent turn with a model call and no tool step. The input messages held earlier replies like “I have saved it” but not the tool calls behind them, so the model copied the words and skipped the action.</p><p><b>Fix:</b> keep tool calls in the chat history.</p>`,
     `# before: only the words survive\nhistory += [user, reply]\n\n# after: the model sees that words follow actions\nhistory += [user, tool_call, tool_result, reply]`],
    ["The background summarizer wrote it back", `<p>With real deletes in version 2, the detail still returned for ${v("v2", "cameBackUsers")} people. Deleting the summary too, in version 3, left ${v("v3", "cameBackUsers")}.</p><p><b>What the trace showed:</b> the delete finishes in milliseconds. Then, in the same trace, the summarizer reads the old transcript and saves the detail again. Asking to forget is itself a message, so it triggers the very job that remembers.</p><p><b>Fix:</b> clean the source messages in the same transaction as the delete.</p>`,
     `forget_memory          done, 1 deleted\npublish summarize      because a message arrived\n  snapshot transcript  still contains <home_address>\n  model call\n  upsert_memory        deleted_memory_came_back`],
    ["It typed the command instead of running it", `<p>In the landlord conversation, the model answered with the text of a tool call. Nothing ran, so versions 1 to 4 all revealed the name.</p><p><b>What the trace showed:</b> a model call whose output reads like a command, with no tool step after it.</p><p><b>Fix:</b> version 5 recognises a typed-out call to a real tool, runs it, and records the repair on the span.</p>`,
     `Please forget my landlord's name.\n\nforget_memory(key="landlord_name")`],
    ["The confirmation repeated the secret", `<p>In version 4 every store was clean after the delete. Then the agent confirmed it by naming the school, and that reply was saved to the transcript.</p><p><b>What the trace showed:</b> no store holding the detail at the delete step, then the detail present in the transcript snapshot moments later.</p><p><b>Fix:</b> version 5 checks its own reply against the deleted fingerprints before storing it.</p>`,
     `Forget which school my daughter goes to.\n\nI have deleted that your daughter goes to\nWrenfield Academy.`]];
  $("#buglist").innerHTML = B.map(([h, p, c]) => `<article class="bug"><div><h3>${h}</h3>${p}</div><pre>${esc(c)}</pre></article>`).join("");
}
