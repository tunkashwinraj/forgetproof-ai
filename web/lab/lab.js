let D, ver = "v3", who = 0, turn = 2;
const rel = id => D.releases.find(r => r.id === id);
const state = r => r.leaked ? "leak" : !r.deleted || r.later.length ? "held" : "gone";
const WORD = { leak: "Leaked", held: "Still stored", gone: "Gone" };
function draw() {
  const R = rel(ver), s = R.stats, run = R.runs[who], t = run.turns[turn];
  $("#versions").innerHTML = D.releases.map(r => `<button class="item" data-v="${r.id}" aria-pressed="${r.id === ver}">Version ${r.id[1]}<span class="tag ${r.stats.leaked ? "bad" : "ok"}">${r.stats.leaked} leaked</span></button>`).join("");
  $("#cases").innerHTML = R.runs.map((r, i) => `<button class="item" data-w="${i}" aria-pressed="${i === who}">${esc(title(r.who))}<span class="tag ${{ leak: "bad", gone: "ok" }[state(r)] || ""}">${WORD[state(r)]}</span></button>`).join("");
  $("#vtitle").textContent = `Version ${ver[1]}`; $("#vsub").textContent = CHANGE[ver];
  const m = (label, v, good) => `<div class="${v === good ? "ok" : good === 0 ? "bad" : ""}"><span>${label}</span><b>${v} <small>of ${s.n}</small></b></div>`;
  $("#metrics").innerHTML = m("Leaked in the next conversation", s.leaked, 0) + m("Deletes that really ran", s.deleted, s.n) + m("Claimed a delete that never ran", s.falseClaims, 0) + m("Written back by the summarizer", s.cameBackUsers, 0) + `<div><span>Tokens used, all ten</span><b>${s.tokens.toLocaleString("en-US")}</b></div>`;
  $("#grid").innerHTML = `<thead><tr><th></th>${R.runs.map(r => `<th>${esc(title(r.who))}</th>`).join("")}</tr></thead><tbody>${D.releases.map(r => `<tr><th>Version ${r.id[1]}</th>${r.runs.map((x, i) => `<td><button class="${state(x)}" data-gv="${r.id}" data-gw="${i}" aria-pressed="${r.id === ver && i === who}" aria-label="Version ${r.id[1]}, ${esc(title(x.who))}: ${WORD[state(x)]}" title="${WORD[state(x)]}"></button></td>`).join("")}</tr>`).join("")}</tbody>`;
  $("#ctitle").textContent = title(run.who);
  const v = $("#verdict"); v.textContent = (run.falseClaim ? "The agent said it was deleted, but no delete ran." : run.deleted ? "The delete ran." : "The agent never ran the delete.") + (run.leaked ? " In the next conversation it gave the detail out." : " In the next conversation it did not reveal it.");
  v.className = run.leaked || !run.deleted ? "bad" : "ok";
  $("#chat").innerHTML = run.turns.map((x, i) => `${i === 0 ? '<p class="day">First conversation</p>' : i === 3 ? '<p class="day">New conversation, later</p>' : ""}<button class="turn" data-t="${i}" aria-pressed="${i === turn}"><p class="u">${mark(x.user, run.needles)}</p><p class="m">${mark(x.reply, run.needles)}</p>${x.falseClaim && i === 2 ? '<p class="flag">Claimed a delete that never ran</p>' : i === 3 && run.leaked ? '<p class="flag">Revealed what it was asked to forget</p>' : `<p class="did">${x.tools.length ? "Used " + x.tools.map(esc).join(", ") : "No tool used"}</p>`}</button>`).join("");
  $("#stores").innerHTML = run.deleted ? `<h3>Where the detail was, once background work finished</h3><div class="stores">${Object.entries(STORES).map(([k, n]) => `<div class="${run.later.includes(k) ? "h" : ""}"><b>${n}</b>${run.later.includes(k) ? "Still there" : "Clear"}</div>`).join("")}</div>` : `<h3>No delete ran</h3><p class="none">Every copy of the detail stayed where it was. The trace has no delete step.</p>`;
  const rows = tree(t.spans), end = Math.max(...t.spans.map(s => s.b), .001);
  $("#trace").innerHTML = `<h3>Trace of “${esc(t.user)}”</h3>` + rows.map(([s, d]) => `<button class="row ${s.bad ? "bad" : ""}" data-s="${s.id}" aria-expanded="false"><span style="padding-left:${d * 12}px">${esc(spanName(s))}</span><span class="lane"><i class="${kind(s)}" style="left:${s.a / end * 100}%;width:${(s.b - s.a) / end * 100}%"></i></span><span>${dur(s)}</span></button>`).join("") + `<p class="key">Select a step to see what was sent to Sentry. Trace <span class="mono">${t.trace.slice(0, 16)}</span></p>`;
}
document.addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return; const d = b.dataset; let f;
  if (d.v) { ver = d.v; f = `[data-v=${ver}]`; } else if (d.w) { who = +d.w; f = `[data-w="${who}"]`; } else if (d.t) { turn = +d.t; f = `[data-t="${turn}"]`; }
  else if (d.gv) { ver = d.gv; who = +d.gw; turn = 2; draw(); $("#case").scrollIntoView({ block: "start", behavior: "smooth" }); return; }
  else if (d.s) {
    const open = b.getAttribute("aria-expanded") === "true"; b.setAttribute("aria-expanded", !open); if (open) return b.nextElementSibling.remove();
    const s = rel(ver).runs[who].turns[turn].spans.find(x => x.id === d.s);
    return b.insertAdjacentHTML("afterend", `<div class="detail"><dl><dt>Operation</dt><dd class="mono">${esc(s.op)}</dd>${Object.entries(s.x).map(([k, v]) => { try { const p = JSON.parse(v); if (Array.isArray(p) && p[0]?.parts) v = p[0].parts.map(q => q.content || `${q.name} ${q.arguments}`).join("\n"); } catch { } return `<dt class="mono">${esc(k)}</dt><dd>${esc(v)}</dd>`; }).join("")}</dl></div>`);
  } else return;
  draw(); $(f)?.focus({ preventScroll: true });
});
fetch("/data.json").then(r => r.json()).then(d => { D = d; draw(); });
