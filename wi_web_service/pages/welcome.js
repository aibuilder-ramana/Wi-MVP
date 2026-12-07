var CHATGPT_APP_URL = @@chatgpt_app_url@@;   // "" until Wi is listed: show the setup steps

function choose(which) {
  if (which === 'chatgpt' && CHATGPT_APP_URL) {         // Wi's ChatGPT app listing: install there
    window.open(CHATGPT_APP_URL, '_blank', 'noopener');
    return;
  }
  ['chatgpt', 'whatsapp'].forEach(function (name) {
    var key = name.charAt(0).toUpperCase() + name.slice(1);
    var open = name === which && document.getElementById('panel' + key).hidden;
    document.getElementById('panel' + key).hidden = !open;
    document.getElementById('choice' + key).classList.toggle('open', open);
  });
}

function copyMcpUrl() {
  var text = document.getElementById('mcpUrl').textContent;
  var done = function () { document.getElementById('copyBtn').textContent = 'Copied'; };
  if (navigator.clipboard) { navigator.clipboard.writeText(text).then(done, function () {}); }
}
