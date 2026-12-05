
async function loadMe() {
  const res = await fetch('/api/me', {credentials: 'include'});
  if (res.status === 401) { location.href = '/login'; return; }
  const me = await res.json();
  render(me);
}

function render(me) {
  renderSidebarFooter(me.name, me.phone_number, me.avatar_url);
  const el = document.getElementById('content');
  el.innerHTML = `
    <div>
      <span class="page-title">Settings</span>
      <span class="page-sub">Manage your account and how Wi uses your data</span>
    </div>
    <div class="section">
      <span class="section-title">Data controls</span>
      <span class="section-hint">Control how your data is used</span>
      <div class="box" style="display:flex;align-items:flex-start;justify-content:space-between;gap:14px">
        <span style="flex:1;min-width:0">
          <span class="row-label">Improve Wi for everyone</span>
          <span class="row-sub" style="display:block;margin-top:4px">Lets Wi use your conversations with Wi to improve it. Data from your Google account (Gmail, Calendar) is never used for this, whatever you choose.</span>
        </span>
        <label class="switch">
          <input type="checkbox" id="improveToggle" ${improveWithData(me) ? 'checked' : ''} onchange="toggleImprove()">
          <span class="switch-track"></span>
        </label>
      </div>
    </div>

    <div class="section">
      <span class="section-title">Time zone</span>
      <div class="box" style="display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap">
        <span style="flex:1;min-width:200px">
          <span class="row-label">Your time zone</span>
          <span class="row-sub" id="tzHint" style="display:block;margin-top:4px"></span>
        </span>
        <select id="tzSelect" onchange="saveTimezone(this.value)" style="max-width:100%;padding:8px 10px;border-radius:8px">
          ${timezoneOptions(me)}
        </select>
      </div>
    </div>

    <div class="section">
      <span class="section-title">Account management</span>
      <span class="section-hint">Manage your account and associated data</span>
      <div class="box" style="display:flex;align-items:center;justify-content:space-between;gap:14px">
        <span style="flex:1;min-width:0">
          <span class="row-label">Delete account</span>
          <span class="row-sub" style="display:block;margin-top:4px">Permanently delete your account and associated data.</span>
        </span>
        <button class="btn btn-danger" onclick="deleteAccount()">Delete</button>
      </div>
    </div>
  `;
}

function browserTimezone() {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { return ''; }
}

function timezoneOptions(me) {
  const current = me.timezone || '';
  let zones = [];
  try { zones = Intl.supportedValuesOf('timeZone'); } catch (e) { zones = []; }
  const browser = browserTimezone();
  if (browser && !zones.includes(browser)) zones.unshift(browser);
  if (current && !zones.includes(current)) zones.unshift(current);
  const none = current ? '' : '<option value="" selected disabled>Choose your time zone</option>';
  return none + zones.map(z =>
    '<option value="' + escapeHtml(z) + '"' + (z === current ? ' selected' : '') + '>' + escapeHtml(z.replace(/_/g, ' ')) + '</option>'
  ).join('');
}

async function saveTimezone(zone) {
  if (!zone) return;
  const hint = document.getElementById('tzHint');
  const res = await fetch('/api/me', {
    method: 'PATCH', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({timezone: zone}),
  });
  hint.textContent = res.ok ? 'Saved.' : 'Could not save - try again.';
}

function improveWithData(me) {
  return !me.preferences || me.preferences.improve_with_data !== false;
}

async function toggleImprove() {
  const checked = document.getElementById('improveToggle').checked;
  await fetch('/api/me', {
    method: 'PATCH', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({preferences: {improve_with_data: checked}}),
  });
}

async function deleteAccount() {
  if (!confirm('Permanently delete your account and all associated data? This cannot be undone.')) return;
  // A fresh WhatsApp code confirms it is really you (not just a signed-in browser).
  const sent = await fetch('/api/me/delete-code', {method: 'POST', credentials: 'include'});
  if (!sent.ok) { alert(await errorText(sent, 'Could not send a confirmation code - try again shortly')); return; }
  const code = prompt('We sent a 6-digit code to your WhatsApp. Enter it to delete your account:');
  if (!code) return;
  const res = await fetch('/api/me', {
    method: 'DELETE', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({code: code.trim()}),
  });
  if (res.ok) { location.href = '/login'; } else { alert(await errorText(res, 'Could not delete account - try again shortly')); }
}

async function errorText(res, fallback) {
  try { const body = await res.json(); return typeof body.detail === 'string' ? body.detail : fallback; }
  catch (e) { return fallback; }
}

loadMe();
