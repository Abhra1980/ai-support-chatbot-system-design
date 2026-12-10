// The agent console: the handover queue on the left, one conversation on the right.
const TOKEN = "demo-agent";
const REASONS = {
  cancel_order: "Wants to cancel an order", dispute: "Payment dispute", user_request: "Asked for a person",
  negative_sentiment: "Upset customer", low_confidence: "The assistant could not solve it",
  policy_limit: "Needs a person to approve", guardrail: "Safety check asked for a person",
};
const view = { tab: "queued", selected: null, stream: null, seen: new Set() };
const $ = (id) => document.getElementById(id);

function start() {
  const bar = topbar("/agent");
  $("top").replaceWith(bar);
  bar.append(el("span", { class: "mode" }, "signed in as the demo agent"));
  for (const tab of ["queued", "claimed", "resolved"]) {
    $(`tab-${tab}`).addEventListener("click", () => { view.tab = tab; refresh(); });
  }
  $("claim").addEventListener("click", claim);
  $("back").addEventListener("click", () => resolve(false));
  $("close").addEventListener("click", () => resolve(true));
  $("composer").addEventListener("submit", reply);
  refresh();
  setInterval(refresh, 3000);
}

async function refresh() {
  for (const tab of ["queued", "claimed", "resolved"]) $(`tab-${tab}`).classList.toggle("on", tab === view.tab);
  const mine = view.tab === "queued" ? "" : "&assigned_to=me";
  let page;
  try {
    page = await call("GET", `/agent/handoffs?status=${view.tab}${mine}&limit=50`, { token: TOKEN });
  } catch (error) {
    return toast(error.message, true);
  }
  $("count").textContent = `${page.data.length} shown`;
  const rows = page.data.map((handoff) => el("button", {
      class: "item" + (view.selected && view.selected.id === handoff.id ? " selected" : ""), type: "button",
      onclick: () => select(handoff),
    },
    el("div", { class: "top" },
      el("span", { class: `badge ${handoff.priority}` }, handoff.priority),
      REASONS[handoff.reason_code] || handoff.reason_code,
      handoff.queue_position ? el("span", { class: "badge plain" }, `#${handoff.queue_position} in queue`) : null),
    el("div", { class: "sub" }, `${clockTime(handoff.queued_at)} · ${handoff.summary || "no summary"}`)));
  $("list").replaceChildren(...(rows.length ? rows : [el("div", { class: "empty" }, "Nothing here right now.")]));
}

function select(handoff) {
  view.selected = handoff;
  if (view.stream) view.stream.abort();
  view.seen = new Set();
  $("title").textContent = REASONS[handoff.reason_code] || handoff.reason_code;
  $("tags").replaceChildren(el("span", { class: `badge ${handoff.priority}` }, handoff.priority), " ",
    el("span", { class: "badge plain" }, handoff.status));
  $("summary").hidden = false;
  $("summary").textContent = `Summary for you: ${handoff.summary || "none"}`;
  $("claim").hidden = handoff.status !== "queued";
  $("back").hidden = $("close").hidden = $("composer").hidden = handoff.status !== "claimed";
  $("messages").replaceChildren(handoff.status === "queued"
    ? el("div", { class: "empty" }, "Claim this handover to read the conversation and reply.")
    : el("div", { class: "empty" }, "Loading the conversation…"));
  if (handoff.status !== "queued") follow(handoff);
  refresh();
}

// Read the conversation so far and then every new message, over one open connection.
async function follow(handoff) {
  const control = new AbortController();
  view.stream = control;
  try {
    const response = await fetch(`${API}/agent/handoffs/${handoff.id}/events`, {
      headers: { Authorization: `Bearer ${TOKEN}`, Accept: "text/event-stream" }, signal: control.signal,
    });
    if (!response.ok) throw new Error((await response.json()).detail);
    $("messages").replaceChildren();
    for await (const { event, data } of readEvents(response)) {
      if (event === "message.created") show(data.data);
      if (event === "handoff.updated" && view.selected && view.selected.id === data.data.id) {
        view.selected = data.data;
        $("tags").replaceChildren(el("span", { class: `badge ${data.data.priority}` }, data.data.priority), " ",
          el("span", { class: "badge plain" }, data.data.status));
      }
    }
  } catch (error) {
    if (error.name !== "AbortError") toast(error.message, true);
  }
}

function show(message) {
  if (view.seen.has(message.id)) return;
  view.seen.add(message.id);
  // On this screen the agent's own messages sit on the right.
  const side = { user: "assistant", agent: "user", assistant: "assistant", system: "system" }[message.role];
  const who = { user: "Customer", assistant: "Assistant" }[message.role];
  const node = el("div", { class: `bubble ${side}` }, who ? el("div", { class: "who" }, who) : null, message.content);
  $("messages").append(node);
  node.scrollIntoView({ block: "end" });
}

async function claim() {
  try {
    const handoff = await call("POST", `/agent/handoffs/${view.selected.id}/claim`, { token: TOKEN });
    view.tab = "claimed";
    select(handoff);
    toast("Claimed. The customer can see that you joined.");
  } catch (error) {
    toast(error.message, true);
    refresh();
  }
}

async function reply(event) {
  event.preventDefault();
  const content = $("input").value.trim();
  if (!content) return;
  $("input").value = "";
  try {
    await call("POST", `/agent/handoffs/${view.selected.id}/messages`, { token: TOKEN, body: { content } });
  } catch (error) {
    toast(error.message, true);
  }
}

async function resolve(closeConversation) {
  try {
    const handoff = await call("POST", `/agent/handoffs/${view.selected.id}/resolve`, {
      token: TOKEN, body: { resolution_note: "Handled in the agent console.", close_conversation: closeConversation },
    });
    toast(closeConversation ? "Finished. The chat is closed." : "Finished. The assistant has the chat again.");
    view.tab = "resolved";
    $("claim").hidden = $("back").hidden = $("close").hidden = $("composer").hidden = true;
    view.selected = handoff;
    refresh();
  } catch (error) {
    toast(error.message, true);
  }
}

start();
