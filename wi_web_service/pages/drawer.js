
function toggleDrawer(){document.getElementById('drawer').classList.toggle('open');}
function closeDrawer(){document.getElementById('drawer').classList.remove('open');}
function logOut(){fetch('/auth/logout',{method:'POST'}).then(()=>{location.href='/login';});}
function connectGoogle(){location.href='/connect/google';}
function hideSuggestionsSoon(){setTimeout(()=>hideSuggestions(),150);}
function renderSidebarFooter(name, phone, avatarUrl) {
  const el = document.getElementById('sidebarFooter');
  if (!el) return;
  const avatar = avatarUrl ? `<img class="sidebar-avatar" src="${safeUrl(avatarUrl)}" alt="">` : '';
  el.innerHTML = `<div class="sidebar-footer-row">${avatar}<div>` +
    (name ? `<div>${escapeHtml(name)}</div>` : '') +
    (phone ? `<div>${escapeHtml(phone)}</div>` : '') +
    `</div></div>`;
}

