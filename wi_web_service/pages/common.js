// Shared by every page (app_ui._app_page puts it ahead of the page's own script).
function escapeHtml(s) {
  const d = document.createElement('div'); d.innerText = s || ''; return d.innerHTML;
}
