// Shared by every page (app_ui._app_page puts it ahead of the page's own script).
//
// Output encoding, one helper per context (CASA 5.1.7). Every value that came
// from the server or the user goes through one of these before it is put in
// HTML we build as a string:
//   escapeHtml(s)  element text and quoted attribute values: & < > " ' become entities
//   jsArg(s)       a string argument of an inline handler, e.g. openPerson(${jsArg(id)})
//                  - a JSON string literal, then HTML-escaped for the attribute it sits in
//   safeUrl(u)     an href or src: only https:// or a same-site path, then HTML-escaped;
//                  anything else (javascript:, data:, //other.site) becomes ''
// Text set with textContent / .value needs none of these: the DOM never parses it.
function escapeHtml(s) {
  const map = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => map[c]);
}
function jsArg(s) {
  return escapeHtml(JSON.stringify(String(s == null ? '' : s)));
}
function safeUrl(u) {
  const s = String(u == null ? '' : u).trim();
  return /^https:\/\//i.test(s) || /^\/(?![\/\\])/.test(s) ? escapeHtml(s) : '';
}
