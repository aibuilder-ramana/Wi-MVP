var CHATGPT_APP_URL = @@chatgpt_app_url@@;   // "" until Wi is listed: show the setup steps
var WHATSAPP_LINK = @@whatsapp_link_js@@;     // wa.me link to Wi, "Hi Wi" typed in

function onPhone() {
  return /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent);
}

function drawWhatsappQr() {
  var box = document.getElementById('waQr');
  if (box.firstChild || typeof qrcode !== 'function') return;
  var qr = qrcode(0, 'M');
  qr.addData(WHATSAPP_LINK);
  qr.make();
  box.innerHTML = qr.createSvgTag({cellSize: 5, margin: 0, scalable: true});
}

function choose(which) {
  if (which === 'chatgpt' && CHATGPT_APP_URL) {         // Wi's ChatGPT app listing: install there
    window.open(CHATGPT_APP_URL, '_blank', 'noopener');
    return;
  }
  if (which === 'whatsapp' && onPhone()) {             // a phone: straight into the WhatsApp app
    window.location.href = WHATSAPP_LINK;
    return;
  }
  if (which === 'whatsapp') drawWhatsappQr();          // a computer: the QR to scan with the phone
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
