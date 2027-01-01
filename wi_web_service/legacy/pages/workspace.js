
async function loadWorkspace() {
  const res = await fetch('/api/workspace', {credentials: 'include'});
  if (res.status === 401) { location.href = '/login'; return; }
  const ws = await res.json();
  render(ws);
}

const PHONE_ICON = '<svg width="13" height="13" viewBox="0 0 24 24" fill="#fff"><path d="M6.62 10.79a15.05 15.05 0 0 0 6.59 6.59l2.2-2.2a1 1 0 0 1 1.02-.24c1.12.37 2.33.57 3.57.57a1 1 0 0 1 1 1V20a1 1 0 0 1-1 1C10.61 21 3 13.39 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.24.2 2.45.57 3.57a1 1 0 0 1-.25 1.02l-2.2 2.2z"/></svg>';

const CONNECTOR_ICONS = {
  google: '<svg width="18" height="18" viewBox="0 0 48 48"><path fill="#4285F4" d="M45.12 24.5c0-1.56-.14-3.06-.4-4.5H24v8.51h11.84c-.51 2.75-2.06 5.08-4.39 6.64v5.52h7.11c4.16-3.83 6.56-9.47 6.56-16.17z"/><path fill="#34A853" d="M24 46c5.94 0 10.92-1.97 14.56-5.33l-7.11-5.52c-1.97 1.32-4.49 2.1-7.45 2.1-5.73 0-10.58-3.87-12.31-9.07H4.34v5.7C7.96 41.07 15.4 46 24 46z"/><path fill="#FBBC05" d="M11.69 28.18C11.25 26.86 11 25.45 11 24s.25-2.86.69-4.18v-5.7H4.34C2.85 17.09 2 20.45 2 24s.85 6.91 2.34 9.88l7.35-5.7z"/><path fill="#EA4335" d="M24 10.75c3.23 0 6.13 1.11 8.41 3.29l6.31-6.31C34.91 4.18 29.93 2 24 2 15.4 2 7.96 6.93 4.34 14.12l7.35 5.7c1.73-5.2 6.58-9.07 12.31-9.07z"/></svg>',
  sms: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none"><rect x="2" y="4" width="20" height="14" rx="3" stroke="#0f2436" stroke-width="1.8"/><path d="M6 9h12M6 13h7" stroke="#0f2436" stroke-width="1.8" stroke-linecap="round"/></svg>',
};

function connectorRow(c) {
  const icon = CONNECTOR_ICONS[c.key] || escapeHtml(c.name[0]);
  if (c._importing) {
    return `
      <div class="connector">
        <span class="connector-tile">${icon}</span>
        <span style="flex:1;min-width:0">
          <span class="row-label">${escapeHtml(c.name)}</span>
          <span class="row-sub">Importing messages&hellip;</span>
        </span>
        <button class="btn" disabled style="opacity:.6;cursor:default">Connecting&hellip;</button>
      </div>`;
  }
  if (c.connected) {
    // LinkedIn shows the profile link it has on file instead of an
    // account email - otherwise behaves exactly like Google Workspace's
    // own connected row, same Disconnect button and endpoint shape.
    // Strip tracking params (?utm_source=... etc, whatever the LinkedIn
    // app's own "Share profile" link added) for display only - the href
    // below keeps the full stored URL, this just trims what's SHOWN to
    // the clean profile link.
    const linkedinCleanUrl = c.linkedin_url ? c.linkedin_url.split('?')[0] : '';
    const desc = c.key === 'linkedin'
      ? (c.linkedin_url
          ? `Connected &middot; <a href="${safeUrl(c.linkedin_url)}" target="_blank" rel="noopener">${escapeHtml(linkedinCleanUrl)}</a>`
          : 'Connected')
      : `Connected as ${escapeHtml(c.google_email || '')}${c.is_demo ? ' <span class="pill ok" style="margin-left:6px">Demo</span>' : ''}`;
    return `
      <div class="connector">
        <span class="connector-tile">${icon}</span>
        <span style="flex:1;min-width:0">
          <span class="row-label">${escapeHtml(c.name)}</span>
          <span class="row-sub">${desc}</span>
        </span>
        <button class="btn" onclick="disconnectConnector(${jsArg(c.key)})">Disconnect</button>
      </div>`;
  }
  // LinkedIn's "Connect" has no website OAuth flow to send the user
  // through - it asks for the profile link right here instead, then
  // posts it to the same lookup+persist path WhatsApp's connect_linkedin
  // tool uses (see POST /api/connectors/linkedin/connect in workspace.py).
  const connect = c.key === 'linkedin'
    ? '<button class="btn" onclick="connectLinkedin()">Connect</button>'
    : '<a class="btn" href="/connect/google">Connect</a>';
  return `
    <div class="connector">
      <span class="connector-tile">${icon}</span>
      <span style="flex:1;min-width:0">
        <span class="row-label">${escapeHtml(c.name)}</span>
        <span class="row-sub">Not connected</span>
      </span>
      ${connect}
    </div>`;
}

async function connectLinkedin() {
  const url = prompt('Paste your LinkedIn profile link:');
  if (!url) return;
  const res = await fetch('/api/connectors/linkedin/connect', {
    method: 'POST', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({linkedin_url: url}),
  });
  if (res.status === 401) { location.href = '/login'; return; }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    alert(err.detail || 'Could not connect that link - double check it and try again.');
    return;
  }
  render(await res.json());
}

// Google Workspace and LinkedIn (connectorRow above) are the only two real
// entries today - everything else, SMS included (2026-11-06: moved out of
// the real-connectors list, see workspace.py - it was already purely
// cosmetic), renders as a disabled placeholder via comingSoonRow below.
const COMING_SOON_SOURCES = ['SMS', 'Notion', 'Instagram', 'Import phone contacts'];

function comingSoonRow(name) {
  return `
    <div class="connector">
      <span class="connector-tile" style="background:#f3f4f2;color:#8a949c">${escapeHtml(name[0])}</span>
      <span style="flex:1;min-width:0">
        <span class="row-label">${escapeHtml(name)}</span>
        <span class="row-sub">Coming soon</span>
      </span>
      <button class="btn" disabled style="opacity:.45;cursor:default">Connect</button>
    </div>`;
}

const MESSAGES_ICON = '<svg width="13" height="13" viewBox="0 0 24 24" fill="#fff"><path d="M12 2C6.48 2 2 5.94 2 10.8c0 2.62 1.3 4.96 3.36 6.56L4 22l4.76-1.9c1.02.27 2.1.4 3.24.4 5.52 0 10-3.94 10-8.8S17.52 2 12 2z"/></svg>';

// Channels with no real integration yet - same "Coming soon" convention
// as comingSoonRow below for Sources, just in Contact's plain-list shape
// (no phone number/active-pill, since there's nothing live to show).
const COMING_SOON_CONTACTS = ['iMessage', 'ChatGPT'];

function comingSoonContactRow(label) {
  return `
    <div class="row">
      <span class="row-icon">${escapeHtml(label[0])}</span>
      <span style="flex:1;min-width:0">
        <span class="row-label">${escapeHtml(label)}</span>
        <span class="row-sub">Coming soon</span>
      </span>
    </div>`;
}

function contactRow(label, phoneNumber, channelKey, active) {
  // Messages (plain SMS, via /webhooks/sms + sms_sender.py) now has a real
  // delivery pipeline, same as WhatsApp - both render as an ordinary
  // clickable row.
  const trailing = active ? '<span class="pill ok">Active</span>' : '<span class="chevron">&rsaquo;</span>';
  const icon = channelKey === 'messages' ? MESSAGES_ICON : PHONE_ICON;
  return `
    <div class="row clickable" onclick="setChannel(${jsArg(channelKey)})">
      <span class="row-icon row-icon-whatsapp">${icon}</span>
      <span style="flex:1;min-width:0">
        <span class="row-label">${escapeHtml(label)}</span>
        <span class="row-sub">${phoneNumber ? escapeHtml(phoneNumber) : 'Not set'}</span>
      </span>
      ${trailing}
    </div>`;
}

let currentWs = null;

function render(ws) {
  currentWs = ws;
  renderSidebarFooter(ws.name, ws.phone_number, ws.avatar_url);
  const el = document.getElementById('content');
  el.innerHTML = `
    <div>
      <span class="page-title">Workspace</span>
      <span class="page-sub">Where Wi gets its context, and how to reach it</span>
    </div>
    <div class="section">
      <span class="section-title">Contact</span>
      <span class="section-hint">Ways to reach Wi directly</span>
      <div class="box rows">
        ${contactRow('WhatsApp', ws.phone_number, 'whatsapp', ws.reply_channel === 'whatsapp')}
        ${COMING_SOON_CONTACTS.map(comingSoonContactRow).join('')}
      </div>
    </div>
    <div class="section">
      <span class="section-title">Sources</span>
      <span class="section-hint">Tools your Wi agent can use</span>
      ${ws.connectors.map(c => connectorRow(c)).join('')}
      ${COMING_SOON_SOURCES.map(comingSoonRow).join('')}
    </div>
  `;
}

async function setChannel(channel) {
  // Safari only allows window.open() when it's still directly tied to the
  // user's click - one that fires after an await, even a fast one, gets
  // blocked ("pop-up window blocked"). Chrome is lenient about this gap,
  // which is why this worked there but not in Safari. Opening a blank tab
  // synchronously here, before any await, keeps it tied to the gesture;
  // the real wa.me URL gets written into it once the fetch response is
  // back. Deliberately no "noopener" on this open() call - that makes
  // window.open() return null in every browser per spec, which would
  // break the whatsappTab.location.href assignment below universally.
  const whatsappTab = channel === 'whatsapp' ? window.open('', '_blank') : null;
  const res = await fetch('/api/workspace/contact-channel', {
    method: 'PATCH', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({reply_channel: channel}),
  });
  if (!res.ok) { if (whatsappTab) whatsappTab.close(); return; }
  const ws = await res.json();
  render(ws);
  if (whatsappTab) openWhatsapp(whatsappTab, ws.wi_whatsapp_number, ws.wi_whatsapp_join_code);
  // sms: has no web fallback the way wa.me does (that's a real webpage;
  // this is a bare URI scheme) - it only does anything where the OS has
  // an SMS handler registered (a phone, or a Mac paired to an iPhone via
  // Continuity). A plain desktop browser with neither will see nothing
  // happen, same as clicking a tel: link with no softphone installed -
  // that's the browser/OS being correct, not this call failing. Same-tab
  // navigation, not a new tab: unlike wa.me there's no page to show if
  // the scheme isn't handled, so a popup here would just be left blank.
  if (channel === 'messages' && ws.wi_sms_number) {
    window.location.href = 'sms:' + ws.wi_sms_number;
  }
}

function openWhatsapp(whatsappTab, wiWhatsappNumber, joinCode) {
  // Wi's own WhatsApp Business number (direct Meta Graph API, 2026-10 -
  // Twilio removed) - this opens a chat *to* Wi, not to the signed-in
  // user's own number. joinCode is always empty now (no sandbox opt-in
  // step on a real WhatsApp Business number) - the param is kept only so
  // this function's signature doesn't need to change if a join-phrase
  // requirement ever comes back for some other reason.
  const digits = wiWhatsappNumber.replace(/\D/g, '');
  const url = joinCode
    ? `https://wa.me/${digits}?text=${encodeURIComponent('join ' + joinCode)}`
    : `https://wa.me/${digits}`;
  whatsappTab.location.href = url;
}

async function disconnectConnector(key) {
  if (!confirm('This will stop Wi from accessing this account and permanently delete everything Wi has learned from it. This cannot be undone.')) return;
  const res = await fetch(`/api/connectors/${key}/disconnect`, {method: 'POST', credentials: 'include'});
  if (res.ok) render(await res.json()); else alert('Could not disconnect');
}

// No real SMS integration exists behind this (see api/workspace.py's
// connect_sms docstring) - the delay below is purely so clicking Connect
// doesn't just instantly flip to Connected, which would look fake in the
// opposite direction. Mutates the in-memory connector entry directly
// (no server round-trip yet) so the "Importing messages..." state shows
// immediately on click, matching how a real import would feel.
async function connectSms() {
  if (!currentWs) return;
  const sms = currentWs.connectors.find(c => c.key === 'sms');
  if (!sms) return;
  sms._importing = true;
  render(currentWs);
  await new Promise(resolve => setTimeout(resolve, 1800));
  const res = await fetch('/api/connectors/sms/connect', {method: 'POST', credentials: 'include'});
  if (res.status === 401) { location.href = '/login'; return; }
  if (!res.ok) { sms._importing = false; render(currentWs); alert('Could not connect'); return; }
  render(await res.json());
}

loadWorkspace();
