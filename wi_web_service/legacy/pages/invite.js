
async function loadInvite() {
  const meRes = await fetch('/api/me', {credentials: 'include'});
  if (meRes.status === 401) { location.href = '/login'; return; }
  const me = await meRes.json();
  renderSidebarFooter(me.name, me.phone_number, me.avatar_url);

  const res = await fetch('/api/me/invite', {credentials: 'include'});
  const invite = await res.json();
  render(invite);
}

function inviteUrl(code) {
  return `${location.origin}/login?invite=${code}`;
}

function render(invite) {
  const el = document.getElementById('content');
  const url = inviteUrl(invite.invite_code);
  const countLabel = invite.invited_count === 1 ? '1 person has joined' : `${invite.invited_count} people have joined`;
  el.innerHTML = `
    <div>
      <span class="page-title">Invite people</span>
      <span class="page-sub">Share your link - anyone who has it can join, for as long as Wi has room.</span>
    </div>
    <div class="section">
      <div class="box" style="display:flex;align-items:center;gap:10px">
        <input type="text" id="inviteLinkInput" value="${url}" readonly
          style="flex:1;border:none;background:transparent;font-family:inherit;font-size:13.5px;color:#0f2436;outline:none">
        <button class="btn btn-primary" id="copyBtn" onclick="copyInviteLink()">Copy</button>
      </div>
      <span class="row-sub" style="margin-top:2px">${countLabel} using your link.</span>
    </div>
  `;
}

async function copyInviteLink() {
  const input = document.getElementById('inviteLinkInput');
  const btn = document.getElementById('copyBtn');
  try {
    await navigator.clipboard.writeText(input.value);
  } catch (e) {
    input.select();
    document.execCommand('copy');
  }
  const original = btn.textContent;
  btn.textContent = 'Copied';
  setTimeout(() => { btn.textContent = original; }, 1500);
}

loadInvite();
