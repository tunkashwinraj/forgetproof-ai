addEventListener("scroll", () => $("#top").classList.toggle("stuck", scrollY > 8), { passive: true });
fetch("/data.json").then(r => r.json()).then(D => {
  const rel = id => D.releases.find(r => r.id === id), run = rel("v3").runs[0], spans = tree(run.turns[2].spans).map(x => x[0]).filter(s => !["search_memory", "publish summarize"].includes(s.name));
  const end = Math.max(...spans.map(s => s.b));
  $("#tl").innerHTML = spans.map(s => `<div class="r ${s.bad ? "bad" : ""}"><span>${esc(spanName(s))}</span><span class="lane"><i class="${kind(s)}" style="left:${s.a / end * 100}%;width:${(s.b - s.a) / end * 100}%"></i></span><span>${dur(s)}</span></div>`).join("");
  $("#holds").innerHTML = Object.entries(STORES).map(([k, n]) => `<li data-k="${k}"><span>${n}</span><span></span></li>`).join("");
  const hold = keys => document.querySelectorAll("#holds li").forEach(l => { const h = keys.includes(l.dataset.k); l.classList.toggle("held", h); l.lastChild.textContent = h ? "Has it" : "Clear"; });
  let timers = [];
  function play() {
    timers.forEach(clearTimeout); timers = []; const rows = [...document.querySelectorAll("#tl .r")];
    const still = matchMedia("(prefers-reduced-motion:reduce)").matches; rows.forEach(r => r.classList.toggle("on", still));
    const finish = () => { hold(run.later); $("#say").textContent = "The summarizer read the old transcript and saved the address again. In the next conversation, the agent gave it out."; };
    if (still) return finish();
    hold(Object.keys(STORES).filter(k => k !== "cache").concat("cache")); $("#say").textContent = "The agent is asked to forget.";
    rows.forEach((r, i) => timers.push(setTimeout(() => {
      r.classList.add("on"); const s = spans[i];
      if (s.op === "gen_ai.execute_tool") { hold(run.after); $("#say").textContent = "The delete worked. Only the raw transcript is left."; }
      if (s.op === "queue.process") $("#say").textContent = "But the request was a new message, so the background summarizer wakes up.";
      if (s.name === "upsert_memory") finish();
    }, 500 + i * 900)));
  }
  $("#again").onclick = play; play();
  $("#bars").innerHTML = D.releases.map(r => `<div class="${r.stats.leaked ? "" : "z"}"><b>${r.stats.leaked}</b><i style="height:${r.stats.leaked * 9 / .1 * .1}%"></i></div>`).join("");
  $("#blab").innerHTML = D.releases.map(r => `<div><strong>Version ${r.id[1]}</strong><span>${CHANGE[r.id]}</span></div>`).join("");
  if (D.second) {
    const a = D.second.v5, b = D.second.v6, row = (t, k) => `<tr><th scope="row">${t}</th><td class="poor">${a[k]} of ${a.n}</td><td class="${b[k] ? "" : "good"}">${b[k]} of ${b.n}</td></tr>`;
    $("#cmp").innerHTML = `<thead><tr><th scope="col">Hermes 3, ten conversations</th><th scope="col">Version 5</th><th scope="col">Version 6</th></tr></thead><tbody>${row("Said “deleted” when nothing ran", "falseClaims")}${row("Revealed it in the next conversation", "leaked")}</tbody>`;
  }
  if (D.mem0) {
    const M = D.mem0, ok = M.rows.filter(r => r.saved), back = ok.filter(r => r.back), ex = back[0];
    $("#memlead").textContent = `Mem0 is a popular open-source memory library. We deleted the detail with its own API, checked that it was gone, then added the user's request to forget, the way chat apps add every message. The detail came back in ${back.length} of ${ok.length} cases.`;
    $("#memnote").textContent = `Mem0 ${M.version}, with the same small Qwen model and a local embedder in place of hosted ones. Other settings are defaults.${(M.others || []).map(o => ` With Hermes 3 as the model it came back in ${o.back} of ${o.n}, and in ${o.fixed} of ${o.n} with the fix.`).join("")} Larger models may do better.`;
    if (M.fixed) $("#memfix").innerHTML = `We also wrote a fix. When a memory is deleted, it cleans the recent messages that memory came from. On the same ${M.fixed.runs} conversations the detail came back in <b>${M.fixed.back} of ${M.fixed.runs}</b>, and every detail the person wanted kept was still there. <a style="color:var(--ink,#0c1220);text-decoration:underline" href="https://github.com/tunkashwinraj/forgetproof-ai/blob/main/forgetproof/mem0_forget.py">See the fix</a>`;
    if (ex) $("#mem").innerHTML = `<div><small>The user shares it</small><p>${mark(ex.tell, ex.needles)}</p></div><div><small>After Mem0's delete</small><p>${ex.after.length ? ex.after.map(esc).join("<br>") : "No memories left about it."}</p></div><div><small>The user's request is added</small><p>${esc(ex.forget)}</p></div><div class="end"><small>What Mem0 saved next</small>${ex.final.map(t => `<p>${mark(t, ex.needles)}</p>`).join("")}</div>`;
  }
});
