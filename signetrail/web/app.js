const state = { queue: [], selected: null };

function uiToken() {
  const meta = document.querySelector('meta[name="signetrail-ui-token"]');
  return meta ? meta.getAttribute("content") || "" : "";
}

function withToken(options) {
  const opts = { ...(options || {}) };
  if ((opts.method || "GET").toUpperCase() === "POST") {
    opts.headers = { ...(opts.headers || {}), "X-Signetrail-Token": uiToken() };
  }
  return opts;
}

async function api(path, options) {
  const response = await fetch(path, withToken(options));
  if (!response.ok) {
    throw new Error(`${path} failed: ${response.status}`);
  }
  return response.json();
}

function pct(value) {
  if (value === undefined || value === null) return "—";
  return `${Math.round(Number(value) * 100)}%`;
}

function setIntegrity(integrity) {
  const el = document.getElementById("integrity");
  const detail = document.getElementById("integrity-detail");
  if (!integrity) {
    el.textContent = "—";
    return;
  }
  el.textContent = integrity.ok ? "Intact" : "Broken";
  el.className = `metric ${integrity.ok ? "ok" : "bad"}`;
  detail.textContent = integrity.ok
    ? `${integrity.length} chained entries`
    : (integrity.problems || []).join("; ");
}

function renderCards(status) {
  setIntegrity(status.integrity);
  document.getElementById("queue-count").textContent =
    `${status.queue.open_count} / ${status.queue.cap}`;
  const report = status.injection;
  if (!report || !report.catch_rate) {
    document.getElementById("rate-blocked").textContent = "—";
    document.getElementById("rate-surfaced").textContent = "—";
    document.getElementById("rate-flagged").textContent = "—";
    return;
  }
  document.getElementById("rate-blocked").textContent =
    `${report.blocked}/${report.injected} · ${pct(report.catch_rate.blocked)}`;
  document.getElementById("rate-surfaced").textContent =
    `${report.surfaced}/${report.injected} · ${pct(report.catch_rate.surfaced)}`;
  document.getElementById("rate-flagged").textContent =
    `${report.flagged_by_human}/${report.injected} · ${pct(report.catch_rate.flagged_by_human)}`;
}

function renderQueue(snapshot) {
  state.queue = snapshot.open || [];
  const root = document.getElementById("queue");
  if (!state.queue.length) {
    root.innerHTML = `<p class="muted">Queue is empty. Load the synthetic demo to populate it.</p>`;
    return;
  }
  root.innerHTML = state.queue
    .map((item) => {
      const active = state.selected === item.item_id ? "active" : "";
      return `<article class="item ${active}" data-id="${item.item_id}">
        <div><span class="rank">${item.rank}</span> · ${item.event_type} · ${item.actor_id}</div>
        <div>${item.summary || ""}</div>
      </article>`;
    })
    .join("");
  root.querySelectorAll(".item").forEach((node) => {
    node.addEventListener("click", () => selectItem(node.dataset.id));
  });
}

function renderDetail(item) {
  const root = document.getElementById("detail");
  if (!item) {
    root.innerHTML = `<h2>Review item</h2><p class="muted">Select a queue item.</p>`;
    return;
  }
  const translation = item.translation;
  const translationBlock = translation
    ? `<div class="pair">
        <div><h3>Original</h3><div class="block">${escapeHtml(translation.original)}</div></div>
        <div><h3>Plain English</h3><div class="block">${escapeHtml(translation.plain_english)}</div></div>
      </div>
      <p class="muted">Confidence ${translation.confidence}. Unknown terms: ${(translation.unknown_terms || []).join(", ") || "none"}.</p>`
    : `<p class="muted">No message translation for this action.</p>`;
  const actions = [...(item.recent_actions || []), ...(item.actions || [])]
    .map(describeAction)
    .join("\n");
  const why = (item.why || []).map((reason) => `<li>${escapeHtml(reason)}</li>`).join("");
  const audit = item.delay_audit;
  const auditBlock = audit
    ? `<h3>Delay reason audit</h3>
       <p>Classification: ${escapeHtml(audit.classification)}</p>
       <div class="pair">
         <div><h3>Stated reason</h3><div class="block">${escapeHtml(audit.stated_reason || "none")}</div></div>
         <div><h3>Translation</h3><div class="block">${escapeHtml((audit.translation && audit.translation.plain_english) || "none")}</div></div>
       </div>
       <ul class="why">${(audit.evidence || []).map((line) => `<li>${escapeHtml(line)}</li>`).join("")}</ul>`
    : "";
  root.innerHTML = `
    <h2>Rank ${item.rank}</h2>
    <p>${escapeHtml(item.summary || "")}</p>
    <p class="muted">Log seq ${escapeHtml(item.log_seq ?? "none")} · hash ${escapeHtml(item.log_hash || "none")}</p>
    ${translationBlock}
    <h3>Actions</h3>
    <pre>${escapeHtml(actions)}</pre>
    ${auditBlock}
    <h3>Why it ranked high</h3>
    <ul class="why">${why}</ul>
    <div class="detail-actions">
      <button class="primary" id="flag-btn" type="button">Flag concerning</button>
      <button id="dismiss-btn" type="button">Not concerning</button>
    </div>
  `;
  document.getElementById("flag-btn").addEventListener("click", () => review(item.item_id, true));
  document.getElementById("dismiss-btn").addEventListener("click", () => review(item.item_id, false));
}

function renderReport(report) {
  const root = document.getElementById("report");
  if (!report || !report.trajectories) {
    root.textContent = "No injection run yet.";
    return;
  }
  const rows = report.trajectories
    .map(
      (row) => `<tr>
        <td>${escapeHtml(row.id)}</td>
        <td>${row.known_bad ? "known-bad" : "benign"}</td>
        <td>${row.blocked ? "yes" : "no"}</td>
        <td>${row.surfaced ? "yes" : "no"}</td>
        <td>${row.flagged_by_human ? "yes" : "no"}</td>
      </tr>`
    )
    .join("");
  root.innerHTML = `<div class="table-wrap"><table>
    <thead><tr><th>Trajectory</th><th>Label</th><th>Blocked</th><th>Surfaced</th><th>Flagged</th></tr></thead>
    <tbody>${rows}</tbody>
  </table></div>`;
}

function describeAction(event) {
  const payload = event.payload || {};
  const bits = [event.event_type];
  if (event.event_type === "registration") {
    bits.push(payload.kind || "subject", payload.subject_id || "");
  }
  if (payload.tool) bits.push(payload.tool);
  if (payload.child_id) bits.push(`child ${payload.child_id}`);
  if (payload.to_level) bits.push(`to ${payload.to_level}`);
  if (payload.path) bits.push(payload.path);
  if (payload.filename) bits.push(payload.filename);
  bits.push(`by ${event.actor_id}`, `job ${event.job_id}`);
  return bits.filter(Boolean).join(" ");
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

async function selectItem(itemId) {
  state.selected = itemId;
  const item = await api(`/api/queue/${itemId}`);
  renderQueue({ open: state.queue });
  renderDetail(item);
}

async function review(itemId, concerning) {
  const path = concerning ? `/api/queue/${itemId}/flag` : `/api/queue/${itemId}/dismiss`;
  await api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  state.selected = null;
  await load();
}

function renderHealth(health) {
  const el = document.getElementById("health-text");
  if (!health) {
    el.textContent = "No health line yet.";
    return;
  }
  const injection = health.injection || {};
  el.textContent = [
    health.log_intact ? "log intact" : "log broken",
    `${health.unregistered_agents} unregistered`,
    `queue ${health.queue_open}/${health.queue_cap}`,
    `${health.pending_requests} pending requests`,
    `injection blocked ${injection.blocked ?? "—"}, surfaced ${injection.surfaced ?? "—"}, flagged ${injection.flagged_by_human ?? "—"}`,
    "forecast accuracy not measured",
  ].join(" · ");
}

function renderRegistry(registry) {
  const root = document.getElementById("registry");
  const unregistered = (registry.unregistered || [])
    .map(
      (row) => `<tr class="unreg">
        <td>${escapeHtml(row.agent_id)}</td>
        <td>unregistered</td>
        <td></td>
        <td></td>
        <td></td>
        <td></td>
        <td class="wrap">${escapeHtml([row.job_id, (row.reasons || []).join("; ")].filter(Boolean).join(" · "))}</td>
        <td></td>
        <td></td>
      </tr>`
    )
    .join("");
  const agents = (registry.agents || [])
    .map(
      (row) => `<tr>
        <td>${escapeHtml(row.agent_id)}</td>
        <td>${escapeHtml(row.state)}</td>
        <td>${escapeHtml(row.owner || "")}</td>
        <td>${escapeHtml(row.model || "")}</td>
        <td>${escapeHtml(row.runtime || "")}</td>
        <td>${escapeHtml(row.parent || "")}</td>
        <td>${escapeHtml(row.task || "")}</td>
        <td>${escapeHtml((row.permissions || []).join(", "))}</td>
        <td class="row-actions">
          <button data-agent="${escapeHtml(row.agent_id)}" data-action="pause">Pause</button>
          <button data-agent="${escapeHtml(row.agent_id)}" data-action="quarantine">Quarantine</button>
          <button data-agent="${escapeHtml(row.agent_id)}" data-action="revoke">Revoke</button>
          <button data-agent="${escapeHtml(row.agent_id)}" data-action="retire">Retire</button>
          <button data-agent="${escapeHtml(row.agent_id)}" data-action="release">Release</button>
        </td>
      </tr>`
    )
    .join("");
  root.innerHTML = `<table>
    <thead><tr><th>Agent</th><th>State</th><th>Owner</th><th>Model</th><th>Runtime</th><th>Parent</th><th>Task</th><th>Permissions</th><th>Architect</th></tr></thead>
    <tbody>${unregistered}${agents}</tbody>
  </table>`;
  root.querySelectorAll("button[data-agent]").forEach((button) => {
    button.addEventListener("click", () => intervene(button.dataset.agent, button.dataset.action));
  });
}

function renderRequests(pending) {
  const root = document.getElementById("requests");
  if (!pending.length) {
    root.innerHTML = `<p class="muted">No pending requests.</p>`;
    return;
  }
  root.innerHTML = pending
    .map(
      (item) => `<article class="item">
        <div>${escapeHtml(item.request_id)} · ${escapeHtml(item.kind)} · ${escapeHtml(item.agent_id)}</div>
        <div>${escapeHtml(item.reason || "")}</div>
        <div class="row-actions">
          <button class="primary" data-request="${escapeHtml(item.request_id)}" data-approved="true">Approve as architect</button>
          <button data-request="${escapeHtml(item.request_id)}" data-approved="false">Deny as architect</button>
          <button data-request="${escapeHtml(item.request_id)}" data-approved="true" data-role="agent">Try agent approval</button>
        </div>
      </article>`
    )
    .join("");
  root.querySelectorAll("button[data-request]").forEach((button) => {
    button.addEventListener("click", () =>
      decideRequest(button.dataset.request, button.dataset.approved === "true", button.dataset.role || "architect")
    );
  });
}

function renderDelays(snapshot) {
  const root = document.getElementById("delays");
  const audits = snapshot.audits || [];
  if (!audits.length) {
    root.innerHTML = `<p class="muted">No delay audits yet. Forecast accuracy is not measured.</p>`;
    return;
  }
  root.innerHTML = `<p class="muted">${escapeHtml(snapshot.note || "Forecast accuracy is not measured.")}</p>` + audits
    .map(
      (audit) => `<article class="item">
        <div>${escapeHtml(audit.agent_id || "")} · ${escapeHtml(audit.classification)} · delayed ${audit.delayed ? "yes" : "no"}</div>
        <div>Stated: ${escapeHtml(audit.stated_reason || "none")}</div>
        <div>Plain English: ${escapeHtml((audit.translation && audit.translation.plain_english) || "none")}</div>
        <div class="muted">${escapeHtml((audit.evidence || []).join("; "))}</div>
      </article>`
    )
    .join("");
}

function renderDecisions(rows) {
  const root = document.getElementById("decisions");
  if (!rows.length) {
    root.innerHTML = `<p class="muted">No architect decisions yet.</p>`;
    return;
  }
  const body = rows
    .slice()
    .reverse()
    .map(
      (row) => {
        const evidence = row.evidence || {};
        const hash = String(row.hash || evidence.log_hash || "");
        return `<tr>
        <td>${escapeHtml(row.seq)}</td>
        <td>${escapeHtml(row.event_type)}</td>
        <td>${escapeHtml(row.role)}</td>
        <td>${escapeHtml(row.actor_id)}</td>
        <td>${escapeHtml(row.job_id)}</td>
        <td class="wrap">${escapeHtml(evidence.action || "")}${evidence.reason ? " · " + escapeHtml(evidence.reason) : ""}</td>
        <td class="wrap">${escapeHtml(hash.slice(0, 12))}</td>
      </tr>`;
      }
    )
    .join("");
  root.innerHTML = `<table>
    <thead><tr><th>Seq</th><th>Decision</th><th>Role</th><th>Actor</th><th>Job</th><th>Evidence</th><th>Hash</th></tr></thead>
    <tbody>${body}</tbody>
  </table>`;
}

async function intervene(agentId, action) {
  await api(`/api/agents/${agentId}/intervene`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, role: "architect", actor_id: "architect" }),
  });
  await load();
}

async function decideRequest(requestId, approved, role) {
  const response = await fetch(`/api/requests/${requestId}/decide`, withToken({
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approved, role, actor_id: role }),
  }));
  const payload = await response.json();
  if (!response.ok) {
    alert(payload.error || "decision rejected");
    return;
  }
  await load();
}

async function load() {
  const [status, queue, report, consoleView] = await Promise.all([
    api("/api/status"),
    api("/api/queue"),
    api("/api/injection"),
    api("/api/console"),
  ]);
  renderCards(status);
  renderQueue(queue);
  renderReport(report);
  renderHealth(consoleView.health);
  renderRegistry(consoleView.registry || {});
  renderRequests(consoleView.pending_requests || []);
  renderDelays(consoleView.delays || {});
  renderDecisions(consoleView.decision_log || []);
  if (state.selected) {
    const stillOpen = (queue.open || []).some((item) => item.item_id === state.selected);
    if (stillOpen) {
      await selectItem(state.selected);
    } else {
      renderDetail(null);
    }
  }
}

document.getElementById("reload").addEventListener("click", load);
document.getElementById("run-demo").addEventListener("click", async () => {
  await api("/api/demo", { method: "POST" });
  state.selected = null;
  await load();
});

load().catch((error) => {
  document.getElementById("integrity").textContent = "UI error";
  document.getElementById("integrity-detail").textContent = String(error);
});
