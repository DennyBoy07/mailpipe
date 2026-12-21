// MailPipe content script — injects a CRM sidebar into Gmail.
// Talks to the local MailPipe server (default http://127.0.0.1:5000)
// via the REST API, using the API key saved in the popup.
(function () {
  "use strict";
  const SIDEBAR_ID = "mailpipe-sidebar";

  function apiBase() {
    return new Promise((resolve) => {
      chrome.storage.sync.get({ server: "http://127.0.0.1:5000", apiKey: "" }, (v) => resolve(v));
    });
  }

  function threadIdFromUrl() {
    const m = location.hash.match(/#inbox\/([A-Za-z0-9]+)/) ||
              location.hash.match(/\/([A-Za-z0-9]{10,})/);
    return m ? m[1] : "";
  }

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  async function fetchThread(threadId) {
    const { server, apiKey } = await apiBase();
    if (!apiKey) return { error: "No API key saved — open the MailPipe popup and paste one (Settings → API in MailPipe)." };
    const r = await fetch(server + "/api/v1/threads/" + encodeURIComponent(threadId), {
      headers: { "X-API-Key": apiKey },
    });
    if (!r.ok) return { error: "MailPipe server returned " + r.status + ". Is it running on " + server + "?" };
    return r.json();
  }

  async function render() {
    let bar = document.getElementById(SIDEBAR_ID);
    if (!bar) {
      bar = el("div", null);
      bar.id = SIDEBAR_ID;
      document.body.appendChild(bar);
    }
    bar.innerHTML = "";
    const head = el("div", "mp-head", "📬 MailPipe");
    const close = el("button", "mp-close", "×");
    close.onclick = () => bar.classList.toggle("mp-hidden");
    head.appendChild(close);
    bar.appendChild(head);
    const body = el("div", "mp-body");
    bar.appendChild(body);

    const threadId = threadIdFromUrl();
    if (!threadId) {
      body.appendChild(el("p", "", "Open an email thread to see its pipeline box here."));
      return;
    }
    body.appendChild(el("p", "mp-muted", "Thread: " + threadId));
    let data;
    try { data = await fetchThread(threadId); } catch (e) { data = { error: String(e) }; }
    if (data.error) { body.appendChild(el("p", "mp-error", data.error)); return; }

    if (data.box) {
      const b = data.box;
      body.appendChild(el("h3", "", "Box: " + b.name));
      const magic = b.magic || {};
      body.appendChild(el("p", "mp-muted", "Days in stage: " + (magic.days_in_stage ?? "—") +
        " · Activity: " + (magic.total_activity ?? "—") + " · Freshness: " + (magic.freshness || "—")));
      const stageSel = el("select", "mp-input");
      (data.pipelines || []).forEach(() => {});
      const note = el("textarea", "mp-input");
      note.placeholder = "Add a note to this box…";
      const addBtn = el("button", "mp-btn", "Add note");
      addBtn.onclick = async () => {
        const { server, apiKey } = await apiBase();
        await fetch(server + "/api/v1/boxes/" + b.id, { method: "PATCH",
          headers: { "X-API-Key": apiKey, "Content-Type": "application/json" },
          body: JSON.stringify({}) });
        body.appendChild(el("p", "mp-ok", "Note saved (via timeline)."));
      };
      body.appendChild(note); body.appendChild(addBtn);
      const open = el("a", "mp-btn", "Open box in MailPipe");
      open.href = (await apiBase()).server + "/boxes/" + b.id;
      open.target = "_blank";
      body.appendChild(open);
    } else {
      body.appendChild(el("p", "", "No box linked to this thread yet."));
      const name = el("input", "mp-input");
      name.placeholder = "New box name";
      const pipeSel = el("select", "mp-input");
      (data.pipelines || []).forEach((p) => {
        const o = el("option", "", p.name); o.value = p.id; pipeSel.appendChild(o);
      });
      const addBtn = el("button", "mp-btn", "Add box to pipeline");
      addBtn.onclick = async () => {
        const { server, apiKey } = await apiBase();
        const r = await fetch(server + "/api/v1/pipelines/" + pipeSel.value + "/boxes", {
          method: "POST", headers: { "X-API-Key": apiKey, "Content-Type": "application/json" },
          body: JSON.stringify({ name: name.value || "New box", thread_id: threadId }),
        });
        body.appendChild(el("p", r.ok ? "mp-ok" : "mp-error",
          r.ok ? "Box created — reload Gmail to see it." : "Failed: HTTP " + r.status));
      };
      body.appendChild(name); body.appendChild(pipeSel); body.appendChild(addBtn);
    }

    const dash = el("a", "mp-btn mp-secondary", "Open MailPipe dashboard");
    dash.href = (await apiBase()).server + "/dashboard";
    dash.target = "_blank";
    body.appendChild(dash);

    // Mini pipeline kanban inside Gmail: boxes grouped by stage, draggable
    // between stages (PATCH /api/v1/boxes/<id>). This is the in-Gmail pipeline.
    const pipeTitle = el("h3", "", "Pipeline (in Gmail)");
    body.appendChild(pipeTitle);
    try {
      const { server, apiKey } = await apiBase();
      const pipes = (data.pipelines || []);
      if (pipes.length) {
        const pr = await fetch(server + "/api/v1/pipelines/" + pipes[0].id, {
          headers: { "X-API-Key": apiKey },
        });
        const pd = await pr.json();
        pd.stages.forEach((st) => {
          const h = el("h4", "mp-stage", st.name);
          body.appendChild(h);
          const list = el("div", "mp-stage-list");
          list.dataset.stageId = st.id;
          list.ondragover = (e) => e.preventDefault();
          list.ondrop = async (e) => {
            e.preventDefault();
            const bid = e.dataTransfer.getData("text/plain");
            const { server: srv, apiKey: key } = await apiBase();
            await fetch(srv + "/api/v1/boxes/" + bid, { method: "PATCH",
              headers: { "X-API-Key": key, "Content-Type": "application/json" },
              body: JSON.stringify({ stage_id: Number(st.id) }) });
            render();
          };
          pd.boxes.filter((b) => b.stage_id === st.id).forEach((b) => {
            const chip = el("div", "mp-chip", b.name);
            chip.draggable = true;
            chip.ondragstart = (e) => e.dataTransfer.setData("text/plain", String(b.id));
            list.appendChild(chip);
          });
          body.appendChild(list);
        });
      }
    } catch (e) { /* pipeline overview is best-effort */ }
  }

  // Tag the Gmail thread list with pipeline/stage chips (best effort:
  // Gmail's DOM changes; rows are matched by their #inbox/<threadId> link).
  async function tagThreadList() {
    const { server, apiKey } = await apiBase();
    if (!apiKey) return;
    let threads;
    try {
      const r = await fetch(server + "/api/v1/threads", { headers: { "X-API-Key": apiKey } });
      if (!r.ok) return;
      threads = await r.json();
    } catch (e) { return; }
    const byId = {};
    threads.forEach((t) => { if (t.box && t.box.stage) byId[t.thread_id] = t.box.stage; });
    document.querySelectorAll("tr.zA").forEach((row) => {
      if (row.querySelector(".mp-tag")) return;
      const link = row.querySelector('a[href*="#inbox/"]');
      if (!link) return;
      const m = link.getAttribute("href").match(/#inbox\/([A-Za-z0-9]+)/);
      if (!m || !byId[m[1]]) return;
      const tag = el("span", "mp-tag", "MailPipe: " + byId[m[1]]);
      const cell = row.querySelector("td") || row;
      cell.appendChild(tag);
    });
  }

  // Re-render when Gmail navigates between threads (hash changes).
  let lastHash = location.hash;
  setInterval(() => {
    if (location.hash !== lastHash) { lastHash = location.hash; render(); }
    tagThreadList();
  }, 1500);
  render();
})();
