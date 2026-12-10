// The admin screen. Two roles are used, as in the design:
// knowledge_admin manages documents; platform_admin manages flags, the cache and usage.
const PLATFORM = "demo-platform-admin";
const KNOWLEDGE = "demo-knowledge-admin";
const $ = (id) => document.getElementById(id);
let editing = null;  // the document open in the editor, or {} for a new one

const tile = (colour, key, value) => el("div", { class: `tile ${colour}` }, el("div", { class: "k" }, key), el("div", { class: "v" }, value));
const row = (cells, tag = "td") => el("tr", {}, cells.map((cell) => {
  const isNumber = cell && cell.num !== undefined;
  return el(tag, { class: isNumber ? "num" : "" }, isNumber ? cell.num : cell);
}));
const guard = (work) => async (...args) => {
  try { await work(...args); } catch (error) { toast(error.message, true); }
};

function start() {
  const bar = topbar("/admin");
  $("top").replaceWith(bar);
  bar.append(el("span", { class: "mode" }, "signed in as the demo admins"));
  $("clear-cache").addEventListener("click", guard(async () => {
    const result = await call("POST", "/admin/cache/invalidate", { token: PLATFORM, body: { target: "all", reason: "Cleared from the admin screen." } });
    toast(`Cleared ${result.matched_entries} saved answer(s).`);
    loadCache();
  }));
  $("new-doc").addEventListener("click", () => openEditor({}));
  $("doc-save").addEventListener("click", guard(saveDocument));
  $("doc-reindex").addEventListener("click", guard(async () => {
    await call("POST", `/admin/documents/${editing.id}/reindex`, { token: KNOWLEDGE, body: { reason: "Requested from the admin screen." } });
    toast("Indexed again.");
    loadDocuments();
  }));
  $("doc-archive").addEventListener("click", guard(async () => {
    await call("DELETE", `/admin/documents/${editing.id}`, { token: KNOWLEDGE });
    toast("Archived. The assistant no longer uses this document.");
    $("editor").hidden = true;
    loadDocuments();
  }));
  $("doc-cancel").addEventListener("click", () => ($("editor").hidden = true));
  refresh();
  setInterval(() => { loadUsage(); loadCache(); loadGateway(); }, 5000);
}

function refresh() {
  loadUsage(); loadCache(); loadGateway(); loadFlags(); loadDocuments();
}

const loadUsage = guard(async () => {
  const usage = await call("GET", "/admin/usage", { token: PLATFORM });
  $("usage-tiles").replaceChildren(
    tile("door", "Messages", usage.totals.messages),
    tile("obs", "Tokens", (usage.totals.prompt_tokens + usage.totals.completion_tokens).toLocaleString("en-IN")),
    tile("model", "Cost", rupees(usage.totals.cost_inr)),
    tile("model", "Cost per message", rupees(usage.totals.cost_per_message_inr)),
    tile("cache", "Spent today", `${rupees(usage.spend.today_inr)} of ${rupees(usage.spend.daily_hard_cap_inr)} cap`),
    tile("know", "Month so far", `${rupees(usage.spend.month_to_date_inr)} of ${rupees(usage.spend.monthly_budget_inr)}`),
  );
  $("tiers").replaceChildren(
    row(["Tier", { num: "Replies" }, { num: "Share" }, { num: "Cost" }], "th"),
    ...usage.by_tier.map((tier) => row([
      el("span", { class: `badge ${tier.tier}` }, TIER_NAMES[tier.tier] || tier.tier),
      { num: tier.messages }, { num: `${Math.round(tier.share * 100)}%` }, { num: rupees(tier.cost_inr) }])),
  );
});

const loadCache = guard(async () => {
  const stats = await call("GET", "/admin/cache/stats", { token: PLATFORM });
  $("cache-tiles").replaceChildren(
    tile("cache", "Saved answers", stats.entries_active),
    tile("cache", "Hit rate", `${Math.round(stats.hit_rate * 100)}%`),
    tile("obs", "Lookups", stats.lookups),
    tile("obs", "Cleared", stats.invalidated),
  );
  $("scopes").replaceChildren(
    row(["Language", "Intent", { num: "Saved" }, { num: "Lookups" }, { num: "Hits" }], "th"),
    ...stats.by_scope.map((scope) => row([scope.locale, scope.intent, { num: scope.entries_active }, { num: scope.lookups }, { num: scope.hits }])),
  );
});

const loadGateway = guard(async () => {
  let state;
  try {
    state = await call("GET", "/dev/gateway", { token: PLATFORM });
  } catch {
    $("gateway").replaceChildren(row(["The demo helpers are switched off."]));
    return;
  }
  $("provider").textContent = `provider: ${state.provider}`;
  $("gateway").replaceChildren(
    row(["Alias", "Points at", "Backup", "Breaker", "Pretend outage"], "th"),
    ...state.aliases.map((alias) => {
      const box = el("input", { type: "checkbox" });
      box.checked = alias.simulated_outage;
      box.addEventListener("change", guard(async () => {
        await call("POST", "/dev/outage", { token: PLATFORM, body: { alias: alias.alias, down: box.checked } });
        toast(`${alias.alias}: pretend outage ${box.checked ? "on" : "off"}.`);
        loadGateway();
      }));
      return row([alias.alias, `${alias.provider} / ${alias.model}`, alias.fallback || "none",
        el("span", { class: `badge ${alias.circuit_open ? "urgent" : "normal"}` }, alias.circuit_open ? "open" : "closed"),
        el("label", { class: "switch" }, box, el("span"))]);
    }),
  );
});

const loadFlags = guard(async () => {
  const flags = (await call("GET", "/admin/flags", { token: PLATFORM })).data;
  const change = async (flag, value) => {
    try {
      await call("PUT", `/admin/flags/${flag.key}`, { token: PLATFORM, body: { value, reason: "Changed from the admin screen." } });
      toast(`${flag.key} is now ${value}.`);
    } catch (error) {
      toast(error.message, true);
    }
    loadFlags();
  };
  $("flags").replaceChildren(
    row(["Flag", "What it does", "Value"], "th"),
    ...flags.map((flag) => {
      let control;
      if (typeof flag.value === "boolean") {
        const box = el("input", { type: "checkbox" });
        box.checked = flag.value;
        box.addEventListener("change", () => change(flag, box.checked));
        control = el("label", { class: "switch" }, box, el("span"));
      } else {
        control = el("input", { type: "number", step: "any", value: flag.value });
        control.addEventListener("change", () => change(flag, Number(control.value)));
      }
      return row([el("code", {}, flag.key), flag.description, control]);
    }),
  );
});

const loadDocuments = guard(async () => {
  const documents = (await call("GET", "/admin/documents?limit=100", { token: KNOWLEDGE })).data;
  $("documents").replaceChildren(
    row(["Title", "Type", "Language", "Status", ""], "th"),
    ...documents.map((document) => row([
      document.title, document.doc_type, document.locale,
      el("span", { class: "badge T3" }, document.status),
      el("button", { class: "btn small", type: "button", onclick: guard(() => openEditor(document)) }, "Open")])),
  );
});

async function openEditor(document) {
  editing = document;
  $("editor").hidden = false;
  $("doc-title").value = document.title || "";
  $("doc-type").value = document.doc_type || "policy";
  $("doc-type").disabled = Boolean(document.id);
  $("doc-reindex").hidden = $("doc-archive").hidden = !document.id;
  $("doc-content").value = "";
  $("doc-info").textContent = document.id ? "" : "new document";
  if (document.id) {
    const [detail, text] = await Promise.all([
      call("GET", `/admin/documents/${document.id}`, { token: KNOWLEDGE }),
      call("GET", `/dev/documents/${document.id}/content`, { token: KNOWLEDGE }),
    ]);
    $("doc-content").value = text.content;
    $("doc-info").textContent = `version ${detail.versions[0].version_no} · ${detail.versions[0].ingest_status}`;
  }
  $("editor").scrollIntoView({ behavior: "smooth" });
}

async function saveDocument() {
  const body = { title: $("doc-title").value, content: $("doc-content").value };
  if (editing.id) {
    const detail = await call("PUT", `/admin/documents/${editing.id}`, { token: KNOWLEDGE, body });
    toast(`Saved as version ${detail.versions[0].version_no}. Cached answers from this document were cleared.`);
  } else {
    editing = await call("POST", "/admin/documents", { token: KNOWLEDGE, body: { ...body, doc_type: $("doc-type").value, locale: "en-IN" } });
    toast("Document added and indexed.");
  }
  await openEditor(editing);
  loadDocuments();
  loadCache();
}

start();
