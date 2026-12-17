
let currentPhone = '';
let currentWaitlistPhone = '';
let resendTimer = null;

// [name, ISO 3166-1 alpha-2, E.164 calling code] - each flag is built out of
// the ISO code (two regional-indicator codepoints) rather than stored as an
// emoji literal, so this table is just data, not 195 hand-typed glyphs.
const COUNTRIES = [
  ["Afghanistan","AF","93"],["Albania","AL","355"],["Algeria","DZ","213"],["Andorra","AD","376"],
  ["Angola","AO","244"],["Argentina","AR","54"],["Armenia","AM","374"],["Australia","AU","61"],
  ["Austria","AT","43"],["Azerbaijan","AZ","994"],["Bahamas","BS","1"],["Bahrain","BH","973"],
  ["Bangladesh","BD","880"],["Barbados","BB","1"],["Belarus","BY","375"],["Belgium","BE","32"],
  ["Belize","BZ","501"],["Benin","BJ","229"],["Bhutan","BT","975"],["Bolivia","BO","591"],
  ["Bosnia and Herzegovina","BA","387"],["Botswana","BW","267"],["Brazil","BR","55"],
  ["Brunei","BN","673"],["Bulgaria","BG","359"],["Burkina Faso","BF","226"],["Burundi","BI","257"],
  ["Cambodia","KH","855"],["Cameroon","CM","237"],["Canada","CA","1"],["Cape Verde","CV","238"],
  ["Central African Republic","CF","236"],["Chad","TD","235"],["Chile","CL","56"],["China","CN","86"],
  ["Colombia","CO","57"],["Comoros","KM","269"],["Congo (DRC)","CD","243"],["Congo (Republic)","CG","242"],
  ["Costa Rica","CR","506"],["Croatia","HR","385"],["Cuba","CU","53"],["Cyprus","CY","357"],
  ["Czechia","CZ","420"],["Denmark","DK","45"],["Djibouti","DJ","253"],["Dominica","DM","1"],
  ["Dominican Republic","DO","1"],["Ecuador","EC","593"],["Egypt","EG","20"],["El Salvador","SV","503"],
  ["Equatorial Guinea","GQ","240"],["Eritrea","ER","291"],["Estonia","EE","372"],["Eswatini","SZ","268"],
  ["Ethiopia","ET","251"],["Fiji","FJ","679"],["Finland","FI","358"],["France","FR","33"],
  ["Gabon","GA","241"],["Gambia","GM","220"],["Georgia","GE","995"],["Germany","DE","49"],
  ["Ghana","GH","233"],["Greece","GR","30"],["Grenada","GD","1"],["Guatemala","GT","502"],
  ["Guinea","GN","224"],["Guinea-Bissau","GW","245"],["Guyana","GY","592"],["Haiti","HT","509"],
  ["Honduras","HN","504"],["Hong Kong","HK","852"],["Hungary","HU","36"],["Iceland","IS","354"],
  ["India","IN","91"],["Indonesia","ID","62"],["Iran","IR","98"],["Iraq","IQ","964"],
  ["Ireland","IE","353"],["Israel","IL","972"],["Italy","IT","39"],["Ivory Coast","CI","225"],
  ["Jamaica","JM","1"],["Japan","JP","81"],["Jordan","JO","962"],["Kazakhstan","KZ","7"],
  ["Kenya","KE","254"],["Kiribati","KI","686"],["Kosovo","XK","383"],["Kuwait","KW","965"],
  ["Kyrgyzstan","KG","996"],["Laos","LA","856"],["Latvia","LV","371"],["Lebanon","LB","961"],
  ["Lesotho","LS","266"],["Liberia","LR","231"],["Libya","LY","218"],["Liechtenstein","LI","423"],
  ["Lithuania","LT","370"],["Luxembourg","LU","352"],["Macau","MO","853"],["Madagascar","MG","261"],
  ["Malawi","MW","265"],["Malaysia","MY","60"],["Maldives","MV","960"],["Mali","ML","223"],
  ["Malta","MT","356"],["Marshall Islands","MH","692"],["Mauritania","MR","222"],["Mauritius","MU","230"],
  ["Mexico","MX","52"],["Micronesia","FM","691"],["Moldova","MD","373"],["Monaco","MC","377"],
  ["Mongolia","MN","976"],["Montenegro","ME","382"],["Morocco","MA","212"],["Mozambique","MZ","258"],
  ["Myanmar","MM","95"],["Namibia","NA","264"],["Nauru","NR","674"],["Nepal","NP","977"],
  ["Netherlands","NL","31"],["New Zealand","NZ","64"],["Nicaragua","NI","505"],["Niger","NE","227"],
  ["Nigeria","NG","234"],["North Korea","KP","850"],["North Macedonia","MK","389"],["Norway","NO","47"],
  ["Oman","OM","968"],["Pakistan","PK","92"],["Palau","PW","680"],["Palestine","PS","970"],
  ["Panama","PA","507"],["Papua New Guinea","PG","675"],["Paraguay","PY","595"],["Peru","PE","51"],
  ["Philippines","PH","63"],["Poland","PL","48"],["Portugal","PT","351"],["Puerto Rico","PR","1"],
  ["Qatar","QA","974"],["Romania","RO","40"],["Russia","RU","7"],["Rwanda","RW","250"],
  ["Saint Kitts and Nevis","KN","1"],["Saint Lucia","LC","1"],
  ["Saint Vincent and the Grenadines","VC","1"],["Samoa","WS","685"],["San Marino","SM","378"],
  ["Sao Tome and Principe","ST","239"],["Saudi Arabia","SA","966"],["Senegal","SN","221"],
  ["Serbia","RS","381"],["Seychelles","SC","248"],["Sierra Leone","SL","232"],["Singapore","SG","65"],
  ["Slovakia","SK","421"],["Slovenia","SI","386"],["Solomon Islands","SB","677"],["Somalia","SO","252"],
  ["South Africa","ZA","27"],["South Korea","KR","82"],["South Sudan","SS","211"],["Spain","ES","34"],
  ["Sri Lanka","LK","94"],["Sudan","SD","249"],["Suriname","SR","597"],["Sweden","SE","46"],
  ["Switzerland","CH","41"],["Syria","SY","963"],["Taiwan","TW","886"],["Tajikistan","TJ","992"],
  ["Tanzania","TZ","255"],["Thailand","TH","66"],["Timor-Leste","TL","670"],["Togo","TG","228"],
  ["Tonga","TO","676"],["Trinidad and Tobago","TT","1"],["Tunisia","TN","216"],["Turkey","TR","90"],
  ["Turkmenistan","TM","993"],["Tuvalu","TV","688"],["Uganda","UG","256"],["Ukraine","UA","380"],
  ["United Arab Emirates","AE","971"],["United Kingdom","GB","44"],["United States","US","1"],
  ["Uruguay","UY","598"],["Uzbekistan","UZ","998"],["Vanuatu","VU","678"],["Vatican City","VA","39"],
  ["Venezuela","VE","58"],["Vietnam","VN","84"],["Yemen","YE","967"],["Zambia","ZM","260"],
  ["Zimbabwe","ZW","263"],
];

function flagEmoji(iso2) {
  return String.fromCodePoint(...[...iso2.toUpperCase()].map(c => 0x1F1E6 + c.charCodeAt(0) - 65));
}

let selectedDial = '91';

function renderCountryList(filter) {
  const list = document.getElementById('ccList');
  const q = (filter || '').trim().toLowerCase();
  const matches = COUNTRIES.filter(([name, iso2, dial]) =>
    name.toLowerCase().includes(q) || dial.includes(q)
  );
  if (!matches.length) { list.innerHTML = '<div class="cc-empty">No matches</div>'; return; }
  list.innerHTML = matches.map(([name, iso2, dial]) => `
    <div class="cc-item" onclick="selectCountry(${jsArg(dial)},${jsArg(iso2)})">
      <span>${flagEmoji(iso2)}</span>
      <span class="cc-name">${name}</span>
      <span class="cc-dial">+${dial}</span>
    </div>`).join('');
}

function selectCountry(dial, iso2) {
  selectedDial = dial;
  document.getElementById('ccTriggerLabel').textContent = `${flagEmoji(iso2)} +${dial}`;
  closeCountryList();
  document.getElementById('phoneInput').focus();
}

function openCountryList() {
  document.getElementById('ccPanel').hidden = false;
  const search = document.getElementById('ccSearch');
  search.value = '';
  renderCountryList('');
  search.focus();
}

function closeCountryList() {
  document.getElementById('ccPanel').hidden = true;
}

function toggleCountryList() {
  document.getElementById('ccPanel').hidden ? openCountryList() : closeCountryList();
}

function filterCountries() {
  renderCountryList(document.getElementById('ccSearch').value);
}

document.addEventListener('click', (e) => {
  if (!document.getElementById('ccPicker').contains(e.target)) closeCountryList();
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeCountryList();
});

function fullPhone() {
  const digits = document.getElementById('phoneInput').value.replace(/\D/g, '');
  return '+' + selectedDial + digits;
}

function setError(id, message) {
  const el = document.getElementById(id);
  el.textContent = message;
  el.style.display = message ? 'block' : 'none';
}

function inviteCodeFromUrl() {
  return new URLSearchParams(location.search).get('invite') || null;
}

function showWaitlist(phone, reason) {
  currentWaitlistPhone = phone;
  document.getElementById('phoneStep').style.display = 'none';
  document.getElementById('waitlistStep').style.display = 'block';
  document.getElementById('waitlistReason').textContent = reason || "Wi is invite-only right now.";
}

function backToPhoneFromWaitlist() {
  document.getElementById('waitlistStep').style.display = 'none';
  document.getElementById('phoneStep').style.display = 'block';
}

// Best-effort: guess the visitor's country from their IP so the dial code
// picker starts on a sane default instead of always showing India. Silently
// keeps the hardcoded default on any failure (blocked request, no match, etc).
async function detectCountryFromIP() {
  try {
    const res = await fetch('https://ipwho.is/');
    const data = await res.json();
    if (!data || data.success === false || !data.country_code) return;
    const match = COUNTRIES.find(([, iso2]) => iso2 === data.country_code);
    if (match) selectCountryQuiet(match[2], match[1]);
  } catch (e) {
    // ignore - keep default
  }
}

function selectCountryQuiet(dial, iso2) {
  selectedDial = dial;
  document.getElementById('ccTriggerLabel').textContent = `${flagEmoji(iso2)} +${dial}`;
}

detectCountryFromIP();

async function joinWaitlist() {
  const email = document.getElementById('waitlistEmailInput').value.trim();
  const btn = document.getElementById('waitlistBtn');
  setError('waitlistError', '');
  if (!email) { setError('waitlistError', 'Please enter your email.'); return; }
  btn.disabled = true;
  try {
    const res = await fetch('/waitlist', {
      method: 'POST', credentials: 'include',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({phone_number: currentWaitlistPhone, email}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) { setError('waitlistError', data.detail || 'Could not join the waitlist - try again shortly'); return; }
    document.getElementById('waitlistStep').innerHTML = `
      <h1>You're on the list</h1>
      <p class="login-sub">We'll email you at ${escapeHtml(email)} as soon as you're invited.</p>
    `;
  } finally {
    btn.disabled = false;
  }
}

async function sendCode() {
  const digits = document.getElementById('phoneInput').value.replace(/\D/g, '');
  setError('phoneError', '');
  if (digits.length !== 10) { setError('phoneError', 'Enter a valid 10-digit phone number.'); return; }
  const phone = fullPhone();
  const btn = document.getElementById('sendBtn');
  btn.disabled = true;
  try {
    const res = await fetch('/auth/otp/request', {
      method: 'POST', credentials: 'include',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({phone_number: phone, invite_code: inviteCodeFromUrl()}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (res.status === 403) { showWaitlist(phone, data.detail); return; }
      setError('phoneError', data.detail || 'Could not send the code');
      return;
    }
    currentPhone = phone;
    document.getElementById('codePhoneDisplay').textContent = phone;
    document.getElementById('phoneStep').style.display = 'none';
    document.getElementById('codeStep').style.display = 'block';
    const boxes = document.querySelectorAll('.code-boxes input');
    boxes.forEach(b => b.value = '');
    showCodeSentMessage();
    boxes[0].focus();
    startResendTimer();
  } finally {
    btn.disabled = false;
  }
}

function showCodeSentMessage() {
  // Real WhatsApp delivery (2026-10-26) - the backend never hands the
  // code back to this page at all, so there's nothing left to auto-fill
  // or auto-verify. Everyone reads the code off their own phone and
  // types it in.
  const hint = document.getElementById('devCodeHint');
  hint.textContent = 'We sent a code to your WhatsApp - enter it below.';
  hint.style.display = 'block';
}

function startResendTimer() {
  let seconds = 30;
  const link = document.getElementById('resendLink');
  link.classList.add('disabled');
  clearInterval(resendTimer);
  const tick = () => {
    if (seconds <= 0) {
      link.textContent = 'Resend code';
      link.classList.remove('disabled');
      clearInterval(resendTimer);
      return;
    }
    link.textContent = `Resend code in ${seconds}s`;
    seconds -= 1;
  };
  tick();
  resendTimer = setInterval(tick, 1000);
}

async function resendCode() {
  if (document.getElementById('resendLink').classList.contains('disabled')) return;
  const res = await fetch('/auth/otp/request', {
    method: 'POST', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({phone_number: currentPhone, invite_code: inviteCodeFromUrl()}),
  });
  if (res.ok) { showCodeSentMessage(); startResendTimer(); }
}

function backToPhone() {
  clearInterval(resendTimer);
  document.getElementById('codeStep').style.display = 'none';
  document.getElementById('phoneStep').style.display = 'block';
  document.getElementById('phoneInput').focus();
}

async function verifyCode(code) {
  setError('codeError', '');
  const res = await fetch('/auth/otp/verify', {
    method: 'POST', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({phone_number: currentPhone, code, invite_code: inviteCodeFromUrl()}),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    setError('codeError', data.detail || 'Incorrect code');
    document.querySelectorAll('.code-boxes input').forEach(b => b.value = '');
    document.querySelector('.code-boxes input').focus();
    return;
  }
  location.href = '/workspace';
}

document.querySelectorAll('.code-boxes input').forEach((box, i, all) => {
  box.addEventListener('input', () => {
    box.value = box.value.replace(/\D/g, '').slice(0, 1);
    if (box.value && i < all.length - 1) all[i + 1].focus();
    const code = Array.from(all).map(b => b.value).join('');
    if (code.length === 6) verifyCode(code);
  });
  box.addEventListener('keydown', (e) => {
    if (e.key === 'Backspace' && !box.value && i > 0) all[i - 1].focus();
  });
});

document.getElementById('phoneInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') sendCode();
});
