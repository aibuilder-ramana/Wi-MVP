// Only show the signed-in user's wallet movements. No chat content or internal notes.
const usageRoot = document.getElementById("content");

function item(parent, tag, text, style) {
  const node = document.createElement(tag);
  if (style) node.className = style;
  if (text) node.textContent = text;
  parent.appendChild(node);
  return node;
}

function usageRow(parent, title, value, caption) {
  const row = item(parent, "div", "", "credit-row");
  const label = item(row, "div", title);
  if (caption) item(label, "small", caption);
  item(row, "strong", value);
}

async function usageData(before) {
  const response = await fetch("/api/usage" + (before ? "?before=" + encodeURIComponent(before) : ""), {cache: "no-store"});
  if (response.status === 401) location.href = "/login";
  if (!response.ok) throw new Error("Usage unavailable");
  return response.json();
}

function historyRows(parent, data) {
  for (const record of data.activity) {
    const date = new Date(record.at).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "short"});
    const channel = {whatsapp: "WhatsApp", web: "Web", expert: "Expert"}[record.channel];
    const amount = record.kind === "charge" ? record.credits : "+" + record.credits;
    usageRow(parent, record.label, amount, channel ? date + " · " + channel : date);
  }
  if (!data.next) return;
  const more = item(parent, "button", "Show more", "btn");
  more.onclick = async () => {
    more.disabled = true;
    try {
      const page = await usageData(data.next);
      more.remove();
      historyRows(parent, page);
    } catch {
      more.disabled = false;
      more.textContent = "Try again";
    }
  };
}

async function loadUsage() {
  const res = await fetch("/api/me");
  if (res.status === 401) { location.href = "/login"; return; }
  const me = await res.json();
  renderSidebarFooter(me.name, me.phone_number, me.avatar_url);
  const data = await usageData();
  usageRoot.replaceChildren();
  const page = item(usageRoot, "main", "", "credit-page");
  item(page, "h1", "Usage & credits");
  if (!data.enabled) {
    item(page, "p", "Wi Credits are not enabled for this account.");
    return;
  }
  const hero = item(page, "section", "", "us-hero");
  item(hero, "div", "Available balance", "us-hero-label");
  item(hero, "div", "◈ " + data.balance + " credits" + (data.low ? " · Running low" : ""), "us-hero-balance");
  item(hero, "p", "1 credit covers $0.01 of AI use. Credits never expire.");
  if (data.low) item(hero, "p", "Buying credits is coming soon. To get more now, contact us at " + data.support + ".");
  const columns = item(page, "div", "", "credit-columns");
  const total = item(columns, "section", "", "us-card");
  item(total, "h2", "All time");
  const labels = {welcome: "Welcome gift", added_by_wi: "Credits added by Wi", purchased: "Purchased", used: "Used"};
  for (const [key, label] of Object.entries(labels)) usageRow(total, label, data.totals[key]);
  const activity = item(columns, "section", "", "us-card");
  item(activity, "h2", "Last 30 days");
  for (const row of data.by_activity_30d) {
    usageRow(activity, row.key === "ai" ? "AI processing" : "Web research", row.credits);
  }
  if (!data.by_activity_30d.length) item(activity, "p", "No credits used yet.");
  const history = item(page, "section", "", "us-card");
  item(history, "h2", "Recent activity");
  historyRows(history, data);
}

loadUsage().catch(() => { usageRoot.textContent = "Wi couldn’t load your balance. Try again in a moment."; });
