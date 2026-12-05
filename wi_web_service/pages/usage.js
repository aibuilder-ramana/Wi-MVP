
let topUpAmount = 10;
let topUpCustom = false;
let latestUsage = null;
let activityFilter = 'all';

function toggleActivityMenu() {
  const menu = document.getElementById('activityFilterMenu');
  if (menu) menu.classList.toggle('open');
}
function closeActivityMenu() {
  const menu = document.getElementById('activityFilterMenu');
  if (menu) menu.classList.remove('open');
}
function pickActivityFilter(key) {
  activityFilter = key;
  if (latestUsage) render(latestUsage);
}
document.addEventListener('click', closeActivityMenu);

async function loadUsage() {
  const meRes = await fetch('/api/me', {credentials: 'include'});
  if (meRes.status === 401) { location.href = '/login'; return; }
  const me = await meRes.json();
  renderSidebarFooter(me.name, me.phone_number, me.avatar_url);

  const res = await fetch('/api/usage', {credentials: 'include'});
  const usage = await res.json();
  latestUsage = usage;
  render(usage);
  renderTopUpAmounts();
  document.getElementById('refillAmountVal').textContent = `$${usage.auto_refill_amount.toFixed(2)}`;
  document.getElementById('refillTriggerVal').textContent = `Below $${usage.auto_refill_trigger.toFixed(2)}`;
  document.getElementById('refillCardVal').textContent = `•••• ${usage.payment_method_last4}`;
}

const CATS = {
  query:    {color: '#5b8f13', bg: '#eaf3d6'},
  brief:    {color: '#2d6fdb', bg: '#dfeaf7'},
  custom:   {color: '#e0a400', bg: '#fff5d6'},
  find:     {color: '#7d3fc0', bg: '#ede0f5'},
  research: {color: '#0e8c79', bg: '#dceceb'},
  other:    {color: '#7d818a', bg: '#eceeec'},
};
const ICONS = {
  query: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none"><path d="M4 6.5A2.5 2.5 0 016.5 4h8A2.5 2.5 0 0117 6.5v4A2.5 2.5 0 0114.5 13H9l-3.5 3v-3H6.5A2.5 2.5 0 014 10.5v-4z" stroke="{c}" stroke-width="1.8" stroke-linejoin="round"></path></svg>',
  brief: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none"><path d="M7 3.5h7l4 4V19a1.5 1.5 0 01-1.5 1.5h-9A1.5 1.5 0 016 19V5A1.5 1.5 0 017 3.5z" stroke="{c}" stroke-width="1.7" stroke-linejoin="round"></path><path d="M9.5 12h6M9.5 15.5h4" stroke="{c}" stroke-width="1.5" stroke-linecap="round"></path></svg>',
  custom: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none"><line x1="4" y1="7.5" x2="20" y2="7.5" stroke="{c}" stroke-width="1.7" stroke-linecap="round"></line><circle cx="15" cy="7.5" r="2.2" fill="#fff" stroke="{c}" stroke-width="1.7"></circle><line x1="4" y1="15.5" x2="20" y2="15.5" stroke="{c}" stroke-width="1.7" stroke-linecap="round"></line><circle cx="9" cy="15.5" r="2.2" fill="#fff" stroke="{c}" stroke-width="1.7"></circle></svg>',
  find: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none"><path d="M12 3l1.6 4.4L18 9l-4.4 1.6L12 15l-1.6-4.4L6 9l4.4-1.6L12 3z" fill="{c}"></path></svg>',
  research: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none"><path d="M12 4l8 4.5-8 4.5-8-4.5L12 4z" stroke="{c}" stroke-width="1.6" stroke-linejoin="round"></path><path d="M4 13l8 4.5 8-4.5" stroke="{c}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"></path></svg>',
  other: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none"><circle cx="6" cy="12" r="1.8" fill="{c}"></circle><circle cx="12" cy="12" r="1.8" fill="{c}"></circle><circle cx="18" cy="12" r="1.8" fill="{c}"></circle></svg>',
};
function iconFor(key) {
  const cat = CATS[key] || CATS.other;
  return (ICONS[key] || ICONS.other).split('{c}').join(cat.color);
}

function meterColor(balance, trigger) {
  if (balance >= trigger * 1.2) return '#5b8f13';
  if (balance >= trigger) return '#e0a400';
  return '#d64545';
}
function meterTrack(color) {
  return color === '#5b8f13' ? '#dce8c4' : (color === '#e0a400' ? '#f5e3b0' : '#f5c9c9');
}

function showDay(el) {
  const day = el.dataset.day, amount = el.dataset.amount;
  const cap = document.getElementById('trendCaption');
  if (cap) cap.textContent = `Sep ${day} · $${Number(amount).toFixed(2)}`;
  document.querySelectorAll('.us-bar-col').forEach(c => {
    c.querySelector('.us-bar').style.opacity = (c === el) ? '1' : '.5';
  });
}
function clearDayHover() {
  const cap = document.getElementById('trendCaption');
  if (cap) cap.textContent = 'Daily spend · last 29 days';
  document.querySelectorAll('.us-bar').forEach(b => { b.style.opacity = '1'; });
}

function pickTopUp(amount) { topUpAmount = amount; topUpCustom = false; renderTopUpAmounts(); }
function pickTopUpCustom() { topUpCustom = true; renderTopUpAmounts(); }

function renderTopUpAmounts() {
  const el = document.getElementById('topUpAmounts');
  if (!el) return;
  const options = [5, 10, 25].map(n => {
    const selected = !topUpCustom && topUpAmount === n;
    return `<button class="us-amount-btn${selected ? ' selected' : ''}" onclick="pickTopUp(${Number(n)})">$${n}</button>`;
  }).join('');
  const customSelected = topUpCustom ? ' selected' : '';
  el.innerHTML = options + `<button class="us-amount-btn${customSelected}" onclick="pickTopUpCustom()">Custom</button>`;
  const confirm = document.getElementById('topUpConfirm');
  if (confirm) confirm.textContent = topUpCustom ? 'Enter a custom amount' : `Add $${topUpAmount} in credits`;
}

function openModal(id) { document.getElementById(id).classList.add('open'); }
function closeModal(id) { document.getElementById(id).classList.remove('open'); }

function render(u) {
  const el = document.getElementById('content');
  const meterColorVal = meterColor(u.balance, u.auto_refill_trigger);
  const trackVal = meterTrack(meterColorVal);
  const scaleMax = 15;
  const pct = Math.max(0, Math.min(u.balance / scaleMax, 1) * 100);
  const triggerPct = Math.max(0, Math.min(u.auto_refill_trigger / scaleMax, 1) * 100);

  const maxDay = Math.max(...u.daily_spend.map(d => d.amount));
  const bars = u.daily_spend.map(d => {
    const heightPct = Math.max((d.amount / maxDay) * 100, 6);
    const isMax = d.amount === maxDay;
    return `
      <div class="us-bar-col" data-day="${d.day}" data-amount="${d.amount}" onmouseenter="showDay(this)">
        ${isMax ? `<span class="us-bar-maxlabel">$${d.amount.toFixed(2)}</span>` : ''}
        <div class="us-bar" style="height:${heightPct}%"></div>
      </div>`;
  }).join('');

  const highestDay = u.daily_spend.find(d => d.amount === maxDay);
  const avgDay = u.daily_spend.reduce((s, d) => s + d.amount, 0) / u.daily_spend.length;
  const projected = avgDay * 30;

  const activityFilterRow = u.activity_breakdown.find(r => r.key === activityFilter);
  const activityFilterLabel = activityFilterRow ? activityFilterRow.name : 'All activities';
  const filteredActivity = activityFilter === 'all'
    ? u.activity_breakdown
    : u.activity_breakdown.filter(r => r.key === activityFilter);
  const filteredToday = activityFilter === 'all'
    ? u.today_activity
    : u.today_activity.filter(t => t.key === activityFilter);
  const filteredActivityCount = filteredActivity.reduce((s, r) => s + r.count, 0);
  const filteredActivityTotal = filteredActivity.reduce((s, r) => s + r.total, 0);
  const filteredTodayTotal = filteredToday.reduce((s, t) => s + t.cost, 0);

  const activityMenuItems = [{key: 'all', name: 'All activities'}, ...u.activity_breakdown].map(row => {
    const cat = row.key === 'all' ? null : (CATS[row.key] || CATS.other);
    const selected = activityFilter === row.key ? ' selected' : '';
    const dotColor = cat ? cat.color : '#0f2436';
    return `
      <button class="us-dropdown-item${selected}" onclick="pickActivityFilter(${jsArg(row.key)})">
        <span class="us-dropdown-dot" style="background:${dotColor}"></span>${escapeHtml(row.name)}
      </button>`;
  }).join('');

  const activityRows = filteredActivity.map(row => {
    const cat = CATS[row.key] || CATS.other;
    return `
      <div class="us-activity-row">
        <span class="us-act-icon" style="background:${cat.bg}">${iconFor(row.key)}</span>
        <span style="flex:1;min-width:0">
          <div class="us-act-name">${escapeHtml(row.name)}</div>
          <div class="us-act-sub">$${row.unit_price.toFixed(2)} / use &middot; ${row.count} uses</div>
        </span>
        <span class="us-act-total">$${row.total.toFixed(2)}</span>
      </div>`;
  }).join('');

  const todayRows = filteredToday.length ? filteredToday.map(t => {
    const cat = CATS[t.key] || CATS.other;
    return `
      <div class="us-today-row">
        <span class="us-today-icon" style="background:${cat.bg}">${iconFor(t.key)}</span>
        <span style="flex:1;min-width:0">
          <span class="us-today-time">${escapeHtml(t.time)}</span><span class="us-today-activity">${escapeHtml(t.activity)}</span>
          <div class="us-today-desc">&ldquo;${escapeHtml(t.description)}&rdquo;</div>
        </span>
        <span class="us-today-cost">$${t.cost.toFixed(2)}</span>
      </div>`;
  }).join('') : '<div style="padding:14px 0;font-size:13px;color:#8a949c">No activity in this category today.</div>';

  el.innerHTML = `
    <div>
      <span class="page-title">Usage &amp; credits</span>
      <span class="page-sub">Exactly where your Wi credits go - updated as you use Wi.</span>
    </div>
    <div class="us-cols">
      <div class="us-main">
        <div class="us-filters">
          <span class="us-filter-chip">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none"><rect x="3" y="5" width="18" height="16" rx="2.5" stroke="#5f6b74" stroke-width="1.8"></rect><path d="M3 9.5h18M8 3v4M16 3v4" stroke="#5f6b74" stroke-width="1.8" stroke-linecap="round"></path></svg>
            Sep 1 &ndash; Sep 29
          </span>
          <div class="us-filter-wrap">
            <button class="us-filter-chip us-filter-btn" onclick="event.stopPropagation();toggleActivityMenu()">
              ${escapeHtml(activityFilterLabel)}
              <svg width="11" height="8" viewBox="0 0 12 8" fill="none"><path d="M1 1.5L6 6.5L11 1.5" stroke="#8a949c" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"></path></svg>
            </button>
            <div class="us-dropdown" id="activityFilterMenu" onclick="event.stopPropagation()">${activityMenuItems}</div>
          </div>
        </div>

        <div class="us-card">
          <div class="us-card-headrow">
            <span class="us-card-title">Usage trend</span>
            <span style="font-size:11px;color:#8a949c;font-weight:600">Daily</span>
          </div>
          <div class="us-trend-caption" id="trendCaption">Daily spend &middot; last 29 days</div>
          <div class="us-bars" onmouseleave="clearDayHover()">${bars}</div>
          <div class="us-bars-axis"><span>Sep 1</span><span>Sep 29</span></div>
          <div class="us-trend-footer">
            <div><div class="us-trend-stat-label">Average / day</div><div class="us-trend-stat-value">$${avgDay.toFixed(2)}</div></div>
            <div><div class="us-trend-stat-label">Highest day</div><div class="us-trend-stat-value">Sep ${highestDay.day} &middot; $${highestDay.amount.toFixed(2)}</div></div>
            <div><div class="us-trend-stat-label">Projected / month</div><div class="us-trend-stat-value">~$${projected.toFixed(2)}</div></div>
          </div>
        </div>

        <div class="us-card">
          <span class="us-card-title">Usage by activity</span>
          ${activityRows}
          <div class="us-activity-total">
            <span style="color:#6b7681;font-weight:700">Total &middot; ${filteredActivityCount} activities</span>
            <span style="font-weight:800;color:#0f2436">$${filteredActivityTotal.toFixed(2)}</span>
          </div>
        </div>

        <div class="us-card">
          <div class="us-card-headrow">
            <span class="us-card-title">Today's activity</span>
            <span style="font-size:12.5px;color:#8a949c;font-weight:700">$${filteredTodayTotal.toFixed(2)}</span>
          </div>
          ${todayRows}
        </div>
      </div>

      <div class="us-panel">
        <div class="us-hero">
          <div class="us-hero-label">Remaining Wi credits</div>
          <div class="us-hero-balance">$${u.balance.toFixed(2)}</div>
          <div class="us-meter-track" style="background:${trackVal}">
            <div class="us-meter-fill" style="width:${pct}%;background:${meterColorVal}"></div>
            <div class="us-meter-tick" style="left:${triggerPct}%"></div>
          </div>
          <div class="us-meter-caption">Auto-refill adds $${u.auto_refill_amount.toFixed(2)} when your balance drops below $${u.auto_refill_trigger.toFixed(2)}</div>
          <div class="us-hero-actions">
            <button class="btn-primary" onclick="openModal('topUpModal')">+ Top up credits</button>
            <button class="btn" onclick="openModal('refillModal')">Manage auto-refill</button>
          </div>
        </div>

        <div class="us-card">
          <button class="us-refill-row" onclick="openModal('refillModal')">
            <span class="us-refill-icon">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none"><path d="M4 12a8 8 0 0113.6-5.7M20 5v5h-5M20 12a8 8 0 01-13.6 5.7M4 19v-5h5" stroke="#5b8f13" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"></path></svg>
            </span>
            <span style="flex:1;min-width:0">
              <span class="us-refill-title">Auto-refill <span class="pill ok">ON</span></span>
              <div class="us-refill-sub">Adds $${u.auto_refill_amount.toFixed(2)} below $${u.auto_refill_trigger.toFixed(2)} &middot; card &bull;&bull;&bull;&bull; ${u.payment_method_last4}</div>
            </span>
            <span class="chevron">&rsaquo;</span>
          </button>
        </div>

        <div class="us-stats">
          <div class="us-stat"><div class="us-stat-label">Today</div><div class="us-stat-value">$${u.today_total.toFixed(2)}</div></div>
          <div class="us-stat"><div class="us-stat-label">Last 7 days</div><div class="us-stat-value">$${u.last_7_days_total.toFixed(2)}</div></div>
          <div class="us-stat"><div class="us-stat-label">This month</div><div class="us-stat-value">$${u.month_total.toFixed(2)}</div></div>
          <div class="us-stat"><div class="us-stat-label">Previous month</div><div class="us-stat-value">$${u.previous_month_total.toFixed(2)}</div></div>
        </div>
      </div>
    </div>
  `;
}

loadUsage();
