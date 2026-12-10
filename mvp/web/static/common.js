// Helpers shared by the three screens.
const API = "/api/v1";

function newKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
}

// Call the API. Every POST gets a fresh Idempotency-Key, as the API requires.
async function call(method, path, { token, body } = {}) {
  const headers = { Authorization: `Bearer ${token}` };
  if (method === "POST") headers["Idempotency-Key"] = newKey();
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(API + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) {
    const error = new Error((data && data.detail) || response.statusText);
    error.status = response.status;
    error.code = data && data.code;
    throw error;
  }
  return data;
}

// Read a Server-Sent Events reply from fetch(), one event at a time.
async function* readEvents(response) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += decoder.decode(value, { stream: true });
    let cut;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
      }
      if (data) yield { event, data: JSON.parse(data) };  // heartbeats (": ping") carry no data and are skipped
    }
  }
}

// Build a DOM element. Text always goes in as text, never as HTML.
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child == null || child === false) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

function clockTime(iso) {
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function rupees(value) {
  return "₹" + Number(value).toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

let toastTimer;
function toast(message, bad = false) {
  let node = document.querySelector(".toast");
  if (!node) document.body.append((node = el("div", { class: "toast" })));
  node.textContent = message;
  node.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (node.className = "toast"), 3500);
}

const TIER_NAMES = {
  T0: "T0 · fixed rule", T1: "T1 · rules + tools", T3: "T3 · documents + small model",
  T4: "T4 · large model", T5: "T5 · human",
};

function topbar(here) {
  const pages = [["/", "Customer chat"], ["/agent", "Agent console"], ["/admin", "Admin"]];
  return el("div", { class: "topbar" },
    el("div", { class: "brand" }, "Shop Support Assistant"),
    el("nav", {}, pages.map(([href, name]) => el("a", { href, class: href === here ? "here" : "" }, name))),
    el("div", { class: "spacer" }),
  );
}
