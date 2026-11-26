
const CIRCLE_COLORS = {
  family: '#b8572f', friends: '#5b3ea8', work: '#1d4f9c', hood: '#1f7a5a', community: '#8a5a00', unsorted: '#6b7681',
};
const CIRCLE_TINTS = {
  family: '#f7e6dd', friends: '#ece7f7', work: '#e3ebf7', hood: '#e0f0e9', community: '#fbefd9', unsorted: '#f1f2f1',
};
// Excludes 'unsorted' on purpose - that bucket is the absence of a real
// assignment, not a group you'd deliberately move someone into.
const ALL_CIRCLES = ['family', 'friends', 'work', 'hood', 'community'];
const CIRCLE_LABELS = {family:'Family', friends:'Friends', work:'Work', hood:'Neighborhood', community:'Community'};

const state = {
  scope: null,        // {type:'circle'|'topic'|'filter', value, label}
  view: 'graph',
  sort: 'tie',
  people: [],
  total: 0,
  overview: null,
  selected: null,     // person detail object
  ask: null,          // {topics, results}
  openTopic: null,
  sorting: false,
  sortQueue: [],
  sortIndex: 0,
  topicBest: null,
};

// Every /api/circle/* fetch below is behind a 30-day session cookie that
// can still expire or get cleared mid-visit - without this, a lapsed
// session made every action past the first page load (opening a person,
// searching, changing a circle) silently do nothing, which read as "the
// UI is broken" rather than "you got signed out" (found 2026-09-30).
function redirectIfUnauthorized(res) {
  if (res.status === 401) { location.href = '/login'; return true; }
  return false;
}

async function loadMe() {
  // Same sidebar-footer (name/phone/avatar) every other signed-in page
  // shows (Workspace, Invite, Usage, Settings) - Circle was the one page
  // that never fetched /api/me at all, so it alone showed an empty
  // footer (found live 2026-11-02). Independent of loadOverview()'s own
  // fetch/redirect - either one redirecting to /login on a lapsed
  // session is fine, they don't need to coordinate.
  const res = await fetch('/api/me', {credentials: 'include'});
  if (redirectIfUnauthorized(res)) return;
  const me = await res.json();
  renderSidebarFooter(me.name, me.phone_number, me.avatar_url);
}

async function loadOverview() {
  const res = await fetch('/api/circle/overview', {credentials: 'include'});
  if (redirectIfUnauthorized(res)) return;
  state.overview = await res.json();
  renderRoot();
}

function scopePillStyle() {
  // A circle scope gets its own circle's color (matching the bubble it was
  // opened from); a topic or filter scope has no single color of its own,
  // so it keeps the neutral dark pill.
  if (state.scope && state.scope.type === 'circle') {
    const color = CIRCLE_COLORS[state.scope.value];
    return `background:${color}`;
  }
  return 'background:#0f2436';
}

function renderRoot() {
  const el = document.getElementById('content');
  el.innerHTML = `
    <div class="ci-topbar">
      <div class="ci-head">
        <div>
          <span class="ci-title">Circle Intelligence</span>
          <span class="ci-sub">The people you know and what they know, built from evidence Wi has seen</span>
        </div>
      </div>
      <div class="ci-rule"></div>
      <div class="ci-search-wrap">
        <div class="ci-search">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none"><circle cx="11" cy="11" r="6.5" stroke="#6b7681" stroke-width="2"></circle><path d="M16 16l4 4" stroke="#6b7681" stroke-width="2" stroke-linecap="round"></path></svg>
          ${state.scope ? `<span class="ci-scope-pill" style="${scopePillStyle()}">${escapeHtml(state.scope.label)}<button onclick="clearScope()">&times;</button></span>` : ''}
          <input id="ciSearchInput" type="text" placeholder="Search people, or ask: who knows about daycare?"
            oninput="onSearchInput(this.value)" onkeydown="onSearchKey(event)"
            onfocus="onSearchFocus()" onblur="hideSuggestionsSoon()">
          <span style="font-size:12.5px;color:#9aa3a9">${state.overview ? state.overview.total_people + ' people' : ''}</span>
        </div>
        <div id="ciSug"></div>
      </div>
    </div>
    <div id="ciBody"></div>
  `;
  renderBody();
}

function renderBody() {
  const el = document.getElementById('ciBody');
  if (state.ask) { el.innerHTML = askPanelHtml(state.ask); attachAskHandlers(); return; }
  if (!state.scope) {
    el.innerHTML = overviewHtml(state.overview);
    const graph = document.getElementById('ciOverviewGraph');
    if (graph) enableDrag(graph, '.ci-overview-bubble');
    return;
  }
  el.innerHTML = scopedHtml();
  if (state.view === 'graph') drawGraph();
}

// Fixed, meaningful positions (not a generic layout algorithm) - there are
// only ever 5 named circles (6 with "unsorted"), evenly spaced around a
// pentagon/hexagon centered on "You" so they spread across the whole
// card instead of clustering in one corner (found 2026-10-01: the
// original hand-placed set left the entire right side of the card empty).
// Different x/y radii, not a plain circle - the card is noticeably wider
// than it is tall, and an equal-radius circle would leave the left/right
// edges under-used while nearly clipping top/bottom. Kept well inside the
// edges, not flush against them - a bubble's radius (up to 75px, see the
// size formula below) has to fit between its center and the container
// wall or it gets clipped by .ci-graph's overflow:hidden.
const OVERVIEW_POS = {family: [16, 37], friends: [50, 16], work: [84, 37], hood: [29, 70], community: [71, 70], unsorted: [82, 50]};

function overviewHtml(overview) {
  if (!overview) return '<div class="ci-empty">Loading…</div>';
  if (!overview.total_people) {
    return '<div class="ci-empty">Wi has not built a network graph for this account yet.</div>';
  }
  const cx = 50, cy = 46;
  let lines = backgroundRings(), bubbles = '';
  overview.circles.forEach(c => {
    // An empty "unsorted" bucket draws no bubble at all (below) - it must
    // also draw no line, or the line still points at where an invisible
    // bubble would have been, reading as a stray line to nowhere (found
    // 2026-10-01 against a live screenshot: exactly this line, running
    // off past every real bubble toward the unused bottom-right).
    if (c.key === 'unsorted' && !c.count) return;
    const [x, y] = OVERVIEW_POS[c.key] || [50, 50];
    const tie = c.avg_tie || 0;
    lines += `<line data-key="${escapeHtml(c.key)}" x1="${cx * 10}" y1="${cy * 10}" x2="${x * 10}" y2="${y * 10}" stroke="${c.color}" stroke-opacity="${(0.2 + tie * 0.4).toFixed(2)}" stroke-width="${(1.5 + tie * 5).toFixed(2)}" vector-effect="non-scaling-stroke"></line>`;
    // This account's 5 circles all sit in the 270-886 range (nothing near
    // zero), so a formula tuned for a wide range clamped every bubble to
    // the same max size - sized against this dataset's real spread instead.
    const size = Math.max(100, Math.min(150, Math.round(60 + Math.sqrt(c.count) * 5)));
    const isUnsorted = c.key === 'unsorted';
    const border = isUnsorted ? `border:2px dashed ${c.color}` : `border-color:${c.color}`;
    const topicsText = isUnsorted ? 'Wi sorts people as you talk' : (c.top_topics.length ? escapeHtml(c.top_topics.join(' · ')) : 'No strong topics yet');
    // Both the label and the faces row sit off-center (the label near the
    // top, faces below center), where a circle's available chord is
    // narrower than its full diameter - a flat max-width keyed to size
    // alone wasn't enough on its own, even wrapped to 2 lines (found
    // 2026-11-05/06 via live screenshots: "Neighborhood" and "Community"
    // both still ran past the circle's curve, losing their first letter
    // to overflow:hidden on the bounding square - their max-width box,
    // centered against the bubble's full diameter, still reached past
    // the square's edge at this narrow a vertical offset). Longer labels
    // now also drop font-size, shrinking the box enough to actually fit
    // within a conservative inscribed-chord estimate instead of just
    // wrapping at an unchanged size.
    const longLabel = c.label.length > 7;
    const labelFontSize = longLabel ? 10 : 13;
    const labelWidth = Math.round(size * (longLabel ? 0.46 : 0.62));
    const facesWidth = Math.round(size * 0.55);
    bubbles += `
      <div class="ci-overview-bubble" data-key="${escapeHtml(c.key)}" style="left:${x}%;top:${y}%;width:${size}px;height:${size}px;background:${c.tint};${border}" data-label="${escapeHtml(c.label)}" onclick="setScopeFromBubble(this)">
        <span style="font-size:${labelFontSize}px;font-weight:700;color:${c.color};display:inline-block;max-width:${labelWidth}px;white-space:normal;overflow-wrap:break-word;line-height:1.15;text-align:center">${escapeHtml(c.label)}</span>
        <span style="font-size:24px;font-weight:800;color:#0f2436;font-variant-numeric:tabular-nums">${c.count}</span>
        <div class="ci-bubble-faces" style="max-width:${facesWidth}px">${(c.sample_people || []).slice(0, 3).map(sp => {
          // Dormant (no contact in 6+ months) renders hollow with a
          // dashed border - same visual language the person list/detail
          // already use for "dormant" (see app_ui.py's `hollow` var and
          // the "No contact in 6+ months" label) - not a new convention.
          const style = sp.dormant
            ? `background:#fff;color:${c.color};border:1.5px dashed ${c.color}`
            : `background:${isUnsorted ? '#fff' : c.color};color:${isUnsorted ? c.color : '#fff'};border-color:${c.color}`;
          return `<span style="${style}" title="${sp.dormant ? 'No contact in 6+ months' : ''}">${escapeHtml(sp.initial)}</span>`;
        }).join('')}</div>
        <span class="ci-bubble-topics" style="max-width:${size - 24}px">${topicsText}</span>
        ${isUnsorted ? `<button class="ci-help-sort" onclick="event.stopPropagation();startSort(${jsArg(c.label)})">Help sort</button>` : ''}
      </div>`;
  });
  const svg = `<svg viewBox="0 0 1000 1000" preserveAspectRatio="none" style="position:absolute;inset:0;width:100%;height:100%;pointer-events:none">${lines}</svg>`;
  const center = `<div style="position:absolute;left:${cx}%;top:${cy}%;transform:translate(-50%,-50%)">
    <span style="width:48px;height:48px;border-radius:50%;background:#0f2436;color:#fff;font-size:17px;font-weight:700;display:flex;align-items:center;justify-content:center;box-shadow:0 0 0 6px rgba(140,191,38,.25)">You</span>
  </div>`;
  return `
    <div class="ci-graph" id="ciOverviewGraph" style="height:560px">${svg}${bubbles}${center}</div>
  `;
}

function viewToggleHtml() {
  return `
    <div class="ci-view-toggle">
      <button class="${state.view === 'graph' ? 'active' : ''}" onclick="setView('graph')">Graph</button>
      <button class="${state.view === 'list' ? 'active' : ''}" onclick="setView('list')">List</button>
    </div>`;
}

function sortPickerHtml() {
  const opts = [['tie', 'Relationship'], ['expertise', 'Expertise'], ['recent', 'Recent']];
  return opts.map(([k, label]) =>
    `<button class="btn" style="${state.sort === k ? 'background:#0f2436;color:#fff' : ''}" onclick="setSort(${jsArg(k)})">${label}</button>`
  ).join('');
}

function topicBestHtml() {
  if (!state.topicBest || !state.topicBest.results.length) return '';
  const rows = state.topicBest.results.map(r => `
    <button onclick="openPerson(${jsArg(r.id)})" style="display:flex;align-items:center;gap:9px;background:none;border:none;padding:0;font-family:inherit;cursor:pointer">
      <span style="flex:none;width:22px;height:22px;border-radius:50%;background:#0f2436;color:#fff;font-size:12px;font-weight:700;display:flex;align-items:center;justify-content:center">${r.rank}</span>
      <span style="text-align:left"><span style="display:block;font-size:14.5px;font-weight:700;color:#0f2436;line-height:1.2">${escapeHtml(r.name)}</span><span style="display:block;font-size:12px;color:#6b7681">${escapeHtml(r.line)}</span></span>
    </button>`).join('');
  return `<div class="ci-best-strip"><span style="font-size:13.5px;color:#6b7681">Best people to ask about <b style="color:#0f2436">${escapeHtml(state.topicBest.topic_label)}</b></span>${rows}</div>`;
}

function scopedHtml() {
  const people = state.people;
  const breadcrumb = state.scope
    ? `<div class="ci-breadcrumb"><a onclick="clearScope()">All circles</a><span>&rsaquo;</span><span style="font-weight:600;color:#0f2436">${escapeHtml(state.scope.label)}</span></div>`
    : '';
  return `
    ${breadcrumb}
    ${state.scope && state.scope.type === 'topic' ? topicBestHtml() : ''}
    <div class="ci-toolbar">
      ${viewToggleHtml()}
      <div style="flex:1"></div>
      ${state.view === 'list' ? sortPickerHtml() : ''}
    </div>
    <div class="ci-cols">
      <div class="ci-main">
        ${state.view === 'graph' ? '<div class="ci-graph" id="ciGraph" style="height:560px"></div>' : listHtml(people)}
        ${!people.length ? '<div class="ci-empty">No one matches this view.</div>' : ''}
      </div>
      ${state.selected ? `<div class="ci-panel" id="ciPanel">${personPanelHtml(state.selected)}</div>` : ''}
    </div>
  `;
}

function initialOf(name) { return (name || '?').trim().charAt(0).toUpperCase(); }

// Solid fill = normal contact; hollow with a dashed border in the SAME
// color = no contact in 6+ months (p.dormant) - one visual rule applied
// everywhere a person's avatar renders (list rows, graph nodes, the detail
// panel), so "dormant" always looks the same no matter which view you're in.
function avatarHtml(p, size) {
  const color = CIRCLE_COLORS[p.circle];
  const hollow = p.dormant || p.circle === 'unsorted';
  const bg = hollow ? '#fff' : color;
  const fg = hollow ? color : '#fff';
  const borderStyle = hollow ? 'dashed' : 'solid';
  const dot = p.on_wi ? '<span class="ci-onwi-dot"></span>' : '';
  return `<span class="ci-avatar" style="width:${size}px;height:${size}px;background:${bg};color:${fg};` +
    `border:2px ${borderStyle} ${color};font-size:${Math.round(size * 0.4)}px">${escapeHtml(p.initial)}${dot}</span>`;
}

function backgroundRings() {
  // Same three concentric dashed rings (and the same 500,470/440,400
  // constants) as the original design's graph background - purely
  // decorative depth, not data, so there is no reason for these numbers to
  // differ from that reference.
  return [0.4, 0.68, 0.95].map(r =>
    `<ellipse cx="500" cy="470" rx="${r * 440}" ry="${r * 400}" fill="none" stroke="rgba(15,36,54,.08)" stroke-dasharray="4 6" vector-effect="non-scaling-stroke"></ellipse>`
  ).join('');
}

// Matches the "Professional" (durable expertise) vs "Went through it"
// (situational, first-hand experience) split everywhere a topic chip
// renders, so the same topic always reads the same way whether it is
// glanced at in the list or expanded in the detail panel.
const KIND_STYLE = {
  'Professional': {bg: '#e3ebf7', dot: '#1d4f9c', fg: '#1d4f9c'},
  'Went through it': {bg: '#fbefd9', dot: '#d08a12', fg: '#8a5a00'},
  'Both': {bg: '#ece7f7', dot: '#5b3ea8', fg: '#5b3ea8'},
};
function kindStyle(kind) { return KIND_STYLE[kind] || {bg: '#efeee9', dot: '#6b7681', fg: '#0f2436'}; }

function listHtml(people) {
  const rows = people.map(p => `
    <button class="ci-row" onclick="openPerson(${jsArg(p.id)})">
      <span style="flex:1 1 190px;min-width:0;display:flex;align-items:center;gap:11px">
        ${avatarHtml(p, 36)}
        <span style="min-width:0"><span style="display:block;font-size:15px;font-weight:700;color:#0f2436">${escapeHtml(p.name)}</span><span style="display:block;font-size:12.5px;color:#6b7681">${escapeHtml(p.role)}</span></span>
      </span>
      <span style="flex:0 0 130px"><span class="ci-chip" style="background:${CIRCLE_TINTS[p.circle]};color:${CIRCLE_COLORS[p.circle]}">${escapeHtml(p.circle_label)}</span></span>
      <span style="flex:0 0 110px;display:flex;flex-direction:column;gap:4px">
        <span style="font-size:12px;color:#6b7681">${p.tie_label} · ${p.tie}</span>
        <span class="ci-bar-track"><span class="ci-bar-fill" style="width:${Math.round(p.tie*100)}%;background:${CIRCLE_COLORS[p.circle]}"></span></span>
      </span>
      <span style="flex:1 1 170px;min-width:0;display:flex;flex-wrap:wrap;gap:5px">
        ${p.top_topics.map(t => { const k = kindStyle(t.kind); return `<span class="ci-chip" style="background:${k.bg}"><span style="width:6px;height:6px;border-radius:50%;background:${k.dot}"></span>${escapeHtml(t.label)} <b>${t.score}</b></span>`; }).join('')}
      </span>
      <span style="flex:0 0 104px;font-size:12.5px;color:${p.dormant ? '#b3261e' : '#6b7681'};text-align:right">${escapeHtml(p.last_contact)}</span>
    </button>`).join('');
  return `<div class="ci-list"><div class="ci-list-head"><span style="flex:1">${state.total} people</span></div>${rows}</div>`;
}

function shortLabel(name) {
  const parts = name.trim().split(' ');
  return parts.length > 1 ? `${parts[0]} ${parts[1].charAt(0)}.` : parts[0];
}

// Anchor each person by index (evenly spread around by angle, and by rank
// out from the centre), then run a short repulsion pass so circles that
// land within 92px of each other or the centre get pushed apart - a pure
// golden-angle spiral spaces points out angularly but never checks actual
// pixel distance, so two people with similar tie strength could still
// land close enough to overlap and hide each other's name (reported
// 2026-09-30 against a live screenshot). Radius is driven by RANK (list
// index), not raw tie value - state.people is already tie-sorted
// descending, so rank still reads as "closer tie = nearer centre," but a
// tie-value radius clusters everyone near the centre whenever the top N
// people happen to share a similar tie score (the common case for a large
// real circle, e.g. hundreds of Work colleagues rated 0.7-0.9) - reported
// 2026-10-01: nodes bunched in the middle instead of using the canvas.
// Coordinates worked out in a fixed 760x560 box - matching .ci-graph's
// ~760px design width - then converted to the percentages every node/line
// already positions with, so this only changes WHERE points land, not how
// anything else reads them. The y-axis gets a 1.25x distance weighting
// throughout because .ci-graph is wider than it is tall (760x560), so an
// unweighted circular distance check would under-space vertically
// relative to how it actually looks on screen.
function placeNodes(people) {
  const W = 760, H = 560, cx = W / 2, cy = H * 0.47;
  const pts = people.map((p, i) => {
    const angle = (-90 + (i + 0.5) * 360 / Math.max(1, people.length)) * Math.PI / 180;
    const r = Math.min(0.95, 0.32 + (i / Math.max(1, people.length - 1)) * 0.63);
    const ax = cx + Math.cos(angle) * r * W * 0.44, ay = cy + Math.sin(angle) * r * H * 0.4;
    return {id: p.id, ax, ay, x: ax, y: ay};
  });
  for (let it = 0; it < 160; it++) {
    for (let i = 0; i < pts.length; i++) {
      const A = pts[i];
      for (let j = i + 1; j < pts.length; j++) {
        const B = pts[j], dx = B.x - A.x, dy = (B.y - A.y) * 1.25, d = Math.hypot(dx, dy) || 1;
        if (d < 92) {
          const push = (92 - d) / 2, ux = dx / d, uy = dy / d;
          A.x -= ux * push; A.y -= uy * push / 1.25;
          B.x += ux * push; B.y += uy * push / 1.25;
        }
      }
      const dx = A.x - cx, dy = (A.y - cy) * 1.25, d = Math.hypot(dx, dy) || 1;
      if (d < 96) { A.x = cx + dx / d * 96; A.y = cy + dy / d * 96 / 1.25; }
      A.x += (A.ax - A.x) * 0.02; A.y += (A.ay - A.y) * 0.02;
      A.x = Math.max(46, Math.min(W - 46, A.x)); A.y = Math.max(56, Math.min(H - 72, A.y));
    }
  }
  const out = {};
  pts.forEach(q => { out[q.id] = {left: q.x / W * 100, top: q.y / H * 100}; });
  return out;
}

function drawGraph() {
  const container = document.getElementById('ciGraph');
  if (!container) return;
  const cap = 15;
  const people = state.people.slice(0, cap);
  const cx = 50, cy = 47;
  const placed = placeNodes(people);
  const positioned = people.map(p => ({p, left: placed[p.id].left, top: placed[p.id].top}));

  const isTopicScope = state.scope && state.scope.type === 'topic';
  const rankById = {};
  if (isTopicScope && state.topicBest) state.topicBest.results.forEach(r => { rankById[r.id] = r.rank; });
  const posById = {};
  positioned.forEach(pos => { posById[pos.p.id] = pos; });

  let lines = backgroundRings();
  positioned.forEach(({p, left, top}) => {
    lines += `<line data-key="${escapeHtml(p.id)}" x1="${cx * 10}" y1="${cy * 10}" x2="${left * 10}" y2="${top * 10}" stroke="${CIRCLE_COLORS[p.circle]}" stroke-opacity="${(0.15 + p.tie * 0.45).toFixed(2)}" stroke-width="${(1 + p.tie * 2.5).toFixed(2)}" vector-effect="non-scaling-stroke"></line>`;
  });
  // Dotted cross-links to whoever the open panel's person also knows, but
  // only when that connection is itself one of the currently-shown nodes -
  // drawing a line to someone off-screen would just point at nothing.
  if (state.selected && posById[state.selected.id]) {
    const a = posById[state.selected.id];
    (state.selected.knows || []).forEach(k => {
      const b = posById[k.id];
      if (!b) return;
      lines += `<line x1="${a.left * 10}" y1="${a.top * 10}" x2="${b.left * 10}" y2="${b.top * 10}" stroke="#0f2436" stroke-opacity="0.45" stroke-width="1.5" stroke-dasharray="5 5" vector-effect="non-scaling-stroke"></line>`;
    });
  }
  const svg = `<svg viewBox="0 0 1000 1000" preserveAspectRatio="none" style="position:absolute;inset:0;width:100%;height:100%;pointer-events:none">${lines}</svg>`;

  let nodes = '';
  positioned.forEach(({p, left, top}) => {
    const size = Math.round(34 + (p.top_topics.length ? p.top_topics[0].score : 0) * 20);
    const topicScore = isTopicScope ? p.top_topics.find(t => t.topic_id === state.scope.value) : null;
    const rank = rankById[p.id];
    const badge = rank ? '#' + rank : (topicScore ? String(topicScore.score).replace(/^0/, '') : '');
    const badgeHtml = badge
      ? `<span class="ci-node-badge" style="background:${rank ? '#0f2436' : '#fff'};color:${rank ? '#fff' : '#0f2436'}">${escapeHtml(badge)}</span>` : '';
    nodes += `
      <button class="ci-node" data-key="${escapeHtml(p.id)}" style="left:${left}%;top:${top}%" onclick="openPerson(${jsArg(p.id)})" title="${escapeHtml(p.name)}">
        <span style="position:relative;display:inline-flex">${avatarHtml(p, size)}${badgeHtml}</span>
        <span class="ci-node-label">${escapeHtml(shortLabel(p.name))}</span>
      </button>`;
  });
  const center = `<div style="position:absolute;left:${cx}%;top:${cy}%;transform:translate(-50%,-50%);display:flex;flex-direction:column;align-items:center;z-index:4">
    <span style="width:44px;height:44px;border-radius:50%;background:#0f2436;color:#fff;font-size:16px;font-weight:700;display:flex;align-items:center;justify-content:center;box-shadow:0 0 0 5px rgba(140,191,38,.25)">You</span>
  </div>`;
  const moreCount = state.people.length - people.length;
  const more = moreCount > 0
    ? `<button class="ci-more-btn" onclick="setView('list')">+${moreCount} more in list</button>` : '';
  const legend = `
    <div class="ci-legend">
      <span>Top ${people.length} by relationship &middot; closer = stronger</span>
      <span class="ci-legend-item"><span style="width:10px;height:10px;box-sizing:border-box;border-radius:50%;border:1.5px dashed #8a949c"></span>Hollow = no contact in 6+ months</span>
      <span class="ci-legend-item"><span style="width:9px;height:9px;border-radius:50%;background:#34c759"></span>On Wi</span>
    </div>`;
  container.innerHTML = svg + nodes + center + more + legend + (state.sorting ? sortingPanelHtml() : '');
  enableDrag(container, '.ci-node');
}

// One question at a time, starting with whoever's already highest-tie
// among the unsorted (state.people is fetched sorted by tie by default) -
// matches "starts with the people you talk to most" rather than a random
// order, so the first few questions are about people worth knowing about.
function startSort(label) {
  state.ask = null; state.selected = null;
  state.scope = {type: 'circle', value: 'unsorted', label};
  state.sorting = true;
  renderRoot();
  loadPeople().then(() => {
    state.sortQueue = state.people.map(p => p.id);
    state.sortIndex = 0;
    if (state.view === 'graph') drawGraph();
  });
}

function sortingPanelHtml() {
  if (state.sortIndex >= state.sortQueue.length) {
    return `<div class="ci-sort-panel">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:12px">
        <span style="font-size:14.5px;color:#0f2436">Everyone is sorted for now.</span>
        <button class="ci-sort-done" onclick="stopSort()">Done</button>
      </div>
    </div>`;
  }
  const id = state.sortQueue[state.sortIndex];
  const p = state.people.find(x => x.id === id);
  if (!p) { state.sortIndex++; return sortingPanelHtml(); }
  return `<div class="ci-sort-panel">
    <div style="display:flex;align-items:center;gap:12px">
      <span class="ci-avatar" style="width:42px;height:42px;background:#eceeed;color:#4a5560;border:2px dashed #8a949c;font-size:16px">${escapeHtml(p.initial)}</span>
      <span style="flex:1;min-width:0">
        <span style="display:block;font-size:15.5px;font-weight:700;color:#0f2436">Who is ${escapeHtml(p.name)}?</span>
        <span style="display:block;margin-top:1px;font-size:12.5px;color:#6b7681">${escapeHtml(p.role)}</span>
      </span>
      <button class="ci-sort-done" onclick="stopSort()">Done</button>
    </div>
    <div style="margin-top:12px;display:flex;flex-wrap:wrap;gap:6px">
      ${ALL_CIRCLES.map(key => `<button class="ci-sort-opt" style="border-color:${CIRCLE_COLORS[key]};color:${CIRCLE_COLORS[key]}" onclick="sortPick(${jsArg(p.id)},${jsArg(key)})">${CIRCLE_LABELS[key]}</button>`).join('')}
      <button class="ci-sort-skip" onclick="sortSkip()">Skip</button>
    </div>
    <div style="margin-top:10px;font-size:12px;color:#9aa3a9">${state.sortQueue.length - state.sortIndex} left to sort</div>
  </div>`;
}

async function sortPick(personId, circle) {
  await setCircle(personId, circle);
  state.sortIndex++;
  if (state.view === 'graph') drawGraph(); else renderBody();
}
function sortSkip() { state.sortIndex++; if (state.view === 'graph') drawGraph(); else renderBody(); }
function stopSort() { state.sorting = false; renderBody(); }

// Lets a bubble/node be nudged to a spot the person prefers, purely a
// client-side view preference - it never calls the server (nothing about
// the underlying relationship changed) and resets on the next real
// re-render (a new scope, sort or search), the same way a sticky note
// moved on a real corkboard doesn't survive the board being redrawn.
function enableDrag(container, selector) {
  let dragging = null, startX = 0, startY = 0, startLeft = 0, startTop = 0, moved = false, rect = null;

  function onDown(e) {
    dragging = e.currentTarget;
    moved = false;
    startX = e.clientX; startY = e.clientY;
    rect = container.getBoundingClientRect();
    startLeft = parseFloat(dragging.style.left) || 50;
    startTop = parseFloat(dragging.style.top) || 50;
    try { dragging.setPointerCapture(e.pointerId); } catch (err) {}
  }
  function onMove(e) {
    if (!dragging) return;
    const dx = e.clientX - startX, dy = e.clientY - startY;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) moved = true;
    if (!moved) return;
    const leftPct = Math.max(4, Math.min(96, startLeft + dx / rect.width * 100));
    const topPct = Math.max(4, Math.min(96, startTop + dy / rect.height * 100));
    dragging.style.left = leftPct + '%';
    dragging.style.top = topPct + '%';
    const key = dragging.dataset.key;
    const line = key ? container.querySelector(`line[data-key="${CSS.escape(key)}"]`) : null;
    if (line) { line.setAttribute('x2', leftPct * 10); line.setAttribute('y2', topPct * 10); }
  }
  function onUp() {
    if (dragging && moved) {
      dragging.dataset.suppressClick = '1';
      setTimeout(() => { delete dragging.dataset.suppressClick; }, 0);
    }
    dragging = null;
  }
  container.querySelectorAll(selector).forEach(node => {
    node.addEventListener('pointerdown', onDown);
    node.style.cursor = 'grab';
  });
  container.addEventListener('pointermove', onMove);
  container.addEventListener('pointerup', onUp);
  container.addEventListener('pointercancel', onUp);
  container.addEventListener('click', e => {
    const node = e.target.closest(selector);
    if (node && node.dataset.suppressClick === '1') { e.stopPropagation(); e.preventDefault(); }
  }, true);
}

async function loadPeople() {
  const params = new URLSearchParams();
  if (state.scope) {
    if (state.scope.type === 'circle') params.set('circle', state.scope.value);
    if (state.scope.type === 'topic') params.set('topic', state.scope.value);
    if (state.scope.type === 'filter') params.set('filter', state.scope.value);
  }
  params.set('sort', state.sort);
  params.set('limit', '100');
  const res = await fetch(`/api/circle/people?${params}`, {credentials: 'include'});
  if (redirectIfUnauthorized(res)) return;
  const data = await res.json();
  state.people = data.people;
  state.total = data.total;
  renderBody();
}

function setScopeFromBubble(el) { setScope({type: 'circle', value: el.dataset.key, label: el.dataset.label}); }
function setScope(scope) {
  state.scope = scope; state.ask = null; state.selected = null; state.topicBest = null;
  document.getElementById('ciSearchInput').value = '';
  hideSuggestions();
  renderRoot();
  loadPeople();
  if (scope.type === 'topic') loadTopicBest(scope.value);
}

async function loadTopicBest(topicId) {
  const res = await fetch(`/api/circle/topic/${topicId}/best?limit=3`, {credentials: 'include'});
  if (redirectIfUnauthorized(res)) return;
  if (!res.ok) return;
  state.topicBest = await res.json();
  if (state.scope && state.scope.type === 'topic' && state.scope.value === topicId) renderBody();
}

function clearScope() {
  state.scope = null; state.selected = null; state.ask = null; state.topicBest = null;
  renderRoot();
}

function setView(v) { state.view = v; renderBody(); }
function setSort(s) { state.sort = s; loadPeople(); }

let searchDebounce = null;
function onSearchInput(q) {
  clearTimeout(searchDebounce);
  searchDebounce = setTimeout(async () => {
    const res = await fetch(`/api/circle/search?q=${encodeURIComponent(q)}`, {credentials: 'include'});
    if (redirectIfUnauthorized(res)) return;
    const data = await res.json();
    renderSuggestions(data.groups);
  }, 150);
}
function onSearchFocus() {
  if (!document.getElementById('ciSearchInput').value) onSearchInput('');
}
function hideSuggestions() { const el = document.getElementById('ciSug'); if (el) el.innerHTML = ''; }

let suggestionItems = [];
function renderSuggestions(groups) {
  const el = document.getElementById('ciSug');
  if (!el) return;
  suggestionItems = [];
  if (!groups.length) { el.innerHTML = `<div class="ci-sug"><div class="ci-sug-title" style="color:#6b7681">No matches. Try a name, a topic or a group.</div></div>`; return; }
  const body = groups.map(g => `
    <div class="ci-sug-title">${escapeHtml(g.title)}</div>
    ${g.items.map(it => `
      <button class="ci-sug-item" onmousedown="event.preventDefault();pickSuggestionAt(${Number(suggestionItems.push(it) - 1)})">
        <span class="ci-sug-icon">${escapeHtml((it.label || '?').charAt(0))}</span>
        <span style="flex:1;min-width:0"><span class="ci-sug-label">${escapeHtml(it.label)}</span><span class="ci-sug-sub">${escapeHtml(it.sub || '')}</span></span>
      </button>`).join('')}
  `).join('');
  el.innerHTML = `<div class="ci-sug">${body}</div>`;
}

function pickSuggestionAt(index) { const item = suggestionItems[index]; if (item) pickSuggestion(item); }
function pickSuggestion(item) {
  if (item.type === 'person') { openPerson(item.value); hideSuggestions(); document.getElementById('ciSearchInput').value = ''; return; }
  if (item.type === 'topic') { setScope({type: 'topic', value: item.value, label: item.label}); return; }
  if (item.type === 'group') { setScope({type: 'circle', value: item.value, label: item.label}); return; }
  if (item.type === 'filter') { setScope({type: 'filter', value: item.value, label: item.label}); return; }
}

function onSearchKey(e) {
  if (e.key !== 'Enter') return;
  const q = e.target.value.trim();
  if (!q) return;
  e.preventDefault();
  askQuestion(q);
}

async function askQuestion(question) {
  hideSuggestions();
  const res = await fetch('/api/circle/ask', {
    method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({question}),
  });
  if (redirectIfUnauthorized(res)) return;
  const data = await res.json();
  state.scope = null; state.selected = null;
  state.ask = {question, ...data};
  renderRoot();
}

function askPanelHtml(ask) {
  if (!ask.matched || !ask.results.length) {
    return `<div class="ci-empty">Nothing in your network matches "${escapeHtml(ask.question)}" yet.</div>`;
  }
  const rows = ask.results.map(r => `
    <button class="ci-ask-row" data-person="${r.id}">
      <span class="ci-rank">${r.rank}</span>
      <span><span style="display:block;font-size:14.5px;font-weight:700;color:#0f2436">${escapeHtml(r.name)}</span><span style="display:block;font-size:12px;color:#6b7681">${escapeHtml(r.line)}</span></span>
    </button>`).join('');
  return `
    <div class="ci-ask-panel">
      <span style="font-size:13.5px;color:#6b7681">Best people to ask about <b style="color:#0f2436">${escapeHtml(ask.topics.join(', '))}</b></span>
      ${rows}
    </div>`;
}
function attachAskHandlers() {
  document.querySelectorAll('.ci-ask-row').forEach(btn => {
    btn.addEventListener('click', () => openPerson(btn.dataset.person));
  });
}

async function openPerson(id) {
  const res = await fetch(`/api/circle/person/${id}`, {credentials: 'include'});
  if (redirectIfUnauthorized(res)) return;
  if (!res.ok) return;
  state.selected = await res.json();
  state.openTopic = null;
  if (state.ask) {
    const existing = document.getElementById('ciAskPanelWrap');
    if (existing) existing.remove();
    document.getElementById('ciBody').insertAdjacentHTML('beforeend',
      `<div class="ci-cols" id="ciAskPanelWrap" style="margin-top:16px"><div class="ci-panel" id="ciPanel">${personPanelHtml(state.selected)}</div></div>`);
    return;
  }
  renderBody();
}

function signalBar(sig) {
  return `<span style="font-size:12px;color:#6b7681">${escapeHtml(sig.label)}</span>
    <span class="ci-bar-track"><span class="ci-bar-fill" style="width:${Math.round(sig.value*100)}%;background:#0f2436;opacity:.55"></span></span>
    <span style="font-size:12px;font-weight:600;color:#0f2436">${sig.value}</span>`;
}

function evidenceRow(v) {
  const bar = v.strength === 'strong' ? '#4a7610' : v.strength === 'medium' ? '#8cbf26' : '#c9d3b8';
  return `<div class="ci-ev"><span class="ci-ev-bar" style="background:${bar}"></span>
    <span style="flex:1;min-width:0"><span style="display:block;font-size:13px;line-height:1.45;color:#0f2436">&ldquo;${escapeHtml(v.text)}&rdquo;</span>
    <span style="display:block;margin-top:3px;font-size:11.5px;color:#6b7681">${escapeHtml(v.source_type)} · ${escapeHtml(v.occurred_at)} · ${escapeHtml(v.evidence_type)}</span></span></div>`;
}

function expertiseRowHtml(p, x) {
  const open = state.openTopic === x.topic_id;
  const km = kindStyle(x.kind);
  return `
    <div class="ci-exp-row">
      <button class="ci-exp-head" onclick="toggleTopic(${jsArg(x.topic_id)})">
        <span style="display:flex;align-items:center;gap:8px">
          <span style="flex:1;min-width:0;font-size:14.5px;font-weight:700;color:${x.disputed ? '#9aa3a9' : '#0f2436'};text-decoration:${x.disputed ? 'line-through' : 'none'}">${escapeHtml(x.topic)}</span>
          <span style="font-size:14px;font-weight:700;color:#0f2436">${x.disputed ? '—' : x.score}</span>
        </span>
        <span style="display:flex;align-items:center;gap:8px">
          <span class="ci-chip" style="background:${km.bg};color:${km.fg}">${escapeHtml(x.kind)}</span>
        </span>
      </button>
      ${open ? `
      <div class="ci-exp-body">
        <div class="ci-signal-grid">${x.signals.map(signalBar).join('')}</div>
        ${x.claim ? `<div style="background:#f7f6f2;border-radius:10px;padding:9px 11px;font-size:12.5px;line-height:1.4;color:#0f2436"><span style="color:#6b7681">Claim</span> ${escapeHtml(x.claim)} <span style="color:#6b7681">· confidence</span> <b>${x.confidence}</b></div>` : ''}
        <div style="display:flex;flex-direction:column;gap:9px">${x.evidence.map(evidenceRow).join('')}</div>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px">
          <span style="font-size:12px;color:#6b7681">Showing ${x.evidence.length} of ${x.evidence_count} pieces of evidence</span>
          <button class="btn" onclick="toggleDispute(${jsArg(p.id)},${jsArg(x.topic_id)},${!x.disputed})">${x.disputed ? 'Restore' : 'Not accurate'}</button>
        </div>
      </div>` : ''}
    </div>`;
}

function circleOptionsHtml(p) {
  return ALL_CIRCLES.map(key => `
    <button class="btn" style="${p.circle === key ? `background:${CIRCLE_COLORS[key]};color:#fff` : ''}" onclick="setCircle(${jsArg(p.id)},${jsArg(key)})">${escapeHtml({family:'Family',friends:'Friends',work:'Work',hood:'Neighborhood',community:'Community'}[key])}</button>
  `).join('');
}

function personPanelHtml(p) {
  return `
    <div class="ci-panel-head">
      ${avatarHtml(p, 48)}
      <span style="flex:1;min-width:0">
        <span style="display:block;font-size:18px;font-weight:700;color:#0f2436">${escapeHtml(p.name)}</span>
        <span style="display:block;margin-top:2px;font-size:13px;color:#6b7681">${escapeHtml(p.role)}</span>
        <span style="display:block;margin-top:4px;font-size:12.5px;font-weight:600;color:${p.dormant ? '#b3261e' : '#4a7610'}">${p.dormant ? 'No contact in 6+ months' : (p.on_wi ? 'On Wi · ' : '') + 'Last talked ' + p.last_contact.toLowerCase()}</span>
      </span>
      <button onclick="closePanel()" style="background:none;border:none;font-size:18px;color:#6b7681;cursor:pointer">&times;</button>
    </div>
    <div class="ci-panel-body">
      <div>
        <span style="font-size:12px;font-weight:700;letter-spacing:.4px;color:#6b7681">GROUP</span>
        <div style="margin-top:6px;display:flex;align-items:center;gap:8px">
          <span class="ci-chip" style="background:${CIRCLE_TINTS[p.circle]};color:${CIRCLE_COLORS[p.circle]}">${escapeHtml(p.circle_label)}</span>
          <span style="font-size:12px;color:#9aa3a9">${escapeHtml(p.circle_source)}</span>
        </div>
        <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:6px">${circleOptionsHtml(p)}</div>
      </div>
      <div>
        <div style="display:flex;align-items:baseline;justify-content:space-between">
          <span style="font-size:12px;font-weight:700;letter-spacing:.4px;color:#6b7681">RELATIONSHIP</span>
          <span style="font-size:13px;font-weight:700;color:#0f2436">${p.tie_label} · ${p.tie}</span>
        </div>
        <div class="ci-bar-track" style="margin-top:7px;height:6px"><span class="ci-bar-fill" style="width:${Math.round(p.tie*100)}%;background:${CIRCLE_COLORS[p.circle]}"></span></div>
        <div style="margin-top:9px;display:grid;grid-template-columns:auto 1fr;gap:4px 12px;font-size:13px">
          <span style="color:#6b7681">Last talked</span><span style="color:#0f2436">${escapeHtml(p.last_contact)}</span>
          <span style="color:#6b7681">Channels</span><span style="color:#0f2436">${escapeHtml(p.channels || 'Unknown')}</span>
        </div>
      </div>
      <div>
        <span style="font-size:12px;font-weight:700;letter-spacing:.4px;color:#6b7681">EXPERTISE</span>
        ${!p.topics.length ? '<div style="padding:8px 0;font-size:13px;color:#6b7681">Nothing yet.</div>' : p.topics.map(x => expertiseRowHtml(p, x)).join('')}
      </div>
      ${p.knows.length ? `
      <div style="border-top:1px solid rgba(15,36,54,.07);padding-top:14px">
        <span style="font-size:12px;font-weight:700;letter-spacing:.4px;color:#6b7681">ALSO KNOWS</span>
        <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:6px">
          ${p.knows.map(k => `<button class="ci-chip" style="background:#f7f6f2;cursor:pointer;border:none" onclick="openPerson(${jsArg(k.id)})"><span style="width:18px;height:18px;border-radius:50%;background:${CIRCLE_COLORS[k.circle]};color:#fff;font-size:10px;display:inline-flex;align-items:center;justify-content:center;margin-right:4px">${escapeHtml(k.initial)}</span>${escapeHtml(k.name)}</button>`).join('')}
        </div>
      </div>` : ''}
    </div>`;
}

function toggleTopic(topicId) {
  state.openTopic = state.openTopic === topicId ? null : topicId;
  reRenderPanel();
}

function closePanel() { state.selected = null; renderBody(); }

async function setCircle(personId, circle) {
  const res = await fetch(`/api/circle/person/${personId}/circle`, {
    method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({circle}),
  });
  if (redirectIfUnauthorized(res)) return;
  if (!res.ok) return;
  state.selected = await res.json();
  reRenderPanel();
  if (state.scope) loadPeople();
  if (state.overview) loadOverview();
}

async function toggleDispute(personId, topicId, disputed) {
  const res = await fetch(`/api/circle/person/${personId}/topic/${topicId}/dispute`, {
    method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({disputed}),
  });
  if (redirectIfUnauthorized(res)) return;
  if (!res.ok) return;
  state.selected = await res.json();
  reRenderPanel();
}

function reRenderPanel() {
  const panel = document.getElementById('ciPanel');
  if (panel) { panel.innerHTML = personPanelHtml(state.selected); return; }
  renderBody();
}

loadMe();
loadOverview();
