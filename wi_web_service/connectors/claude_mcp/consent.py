"""The page Claude sends the user to: sign in to Wi (the usual 6-digit code
on WhatsApp), see what Claude will be able to do, then Allow or Not now.

    GET  /consent?request=<id>     sign-in, or the Allow page
    POST /consent                  Allow / Not now -> back to Claude
    POST /consent/code             send the sign-in code to a Wi number
    POST /consent/verify           check it, sign in (existing accounts only)

Only existing Wi accounts can connect: someone without one is told to start
Wi on WhatsApp first. Every connection asks for the number and its WhatsApp code,
even when the browser is already signed in to Wi (owner, 2026-12-30: so what the
assistant publishes lands on the right person). The code check leaves a proof bound
to this request and this user (PROOF_COOKIE); the Allow page and Allow need it. The Allow form carries a token bound to this request
and this user (HMAC with MCP_TOKEN_SECRET), so another site can't submit it.
"""
import hashlib
import hmac
import html
import json
import logging
import uuid
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from wi_common.db.session import db_manager
from wi_common.utils.phone import find_user_by_phone
from wi_web_service.auth import otp
from wi_web_service.auth.session import get_signed_in_user_or_none, issue_session_cookie
from wi_web_service.config import get_settings
from wi_web_service.connectors.claude_mcp.provider import WiOAuthProvider, is_gemini

logger = logging.getLogger("wi_web_service.connectors.claude_mcp.consent")

# What the Allow page says the connection does - and doesn't.
DOES = "Wi finds you the right expert for what you're working on: a real professional you can chat with or book a consultation with."
SHARES = "{app} shares only what matters for your request, so Wi can choose well."
NEVER = "It can't read your email, calendar or WhatsApp chats, and it can't book or pay for anything."


def form_token(request_id: str, user_id: uuid.UUID) -> str:
    secret = get_settings().mcp.token_secret.encode()
    return hmac.new(secret, f"consent:{request_id}:{user_id}".encode(), hashlib.sha256).hexdigest()


PROOF_COOKIE = "wi_connect_number"
PROOF_SECONDS = 600


def number_proof(request_id: str, user_id: uuid.UUID) -> str:
    """Says: this user entered their number's WhatsApp code for this connection request."""
    secret = get_settings().mcp.token_secret.encode()
    return hmac.new(secret, f"number:{request_id}:{user_id}".encode(), hashlib.sha256).hexdigest()


def _proved(request: Request, request_id: str, user_id: uuid.UUID) -> bool:
    presented = request.cookies.get(PROOF_COOKIE) or ""
    return bool(request_id) and hmac.compare_digest(presented, number_proof(request_id, user_id))


def _page(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Connect Wi</title>
<style>
body{{margin:0;background:#f6f7f9;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;color:#1d2330}}
.card{{max-width:420px;margin:48px auto;background:#fff;border-radius:16px;padding:28px 24px;box-shadow:0 2px 12px rgba(0,0,0,.06)}}
h1{{font-size:20px;margin:0 0 8px}} p{{line-height:1.5;color:#4a5263}} .muted{{color:#7a8294;font-size:13px}}
ul{{padding-left:18px;margin:6px 0 14px}} li{{margin:6px 0;line-height:1.4}} h2{{font-size:14px;margin:18px 0 4px}}
input{{width:100%;box-sizing:border-box;padding:12px;font-size:16px;border:1px solid #d6dae2;border-radius:10px;margin:8px 0}}
button{{width:100%;padding:13px;font-size:16px;border-radius:10px;border:0;margin-top:8px;cursor:pointer}}
.phone-row{{display:grid;grid-template-columns:88px minmax(0,1fr);gap:8px}} label{{font-size:13px;color:#4a5263}}
.points{{list-style:none;padding:0;margin:18px 0 20px}} .points li{{display:flex;gap:10px;margin:10px 0;line-height:1.45;color:#1d2330}}
.points li::before{{content:"";flex:none;width:6px;height:6px;border-radius:50%;background:#1f6feb;margin-top:8px}}
.points li.no::before{{background:#b8bec9}} .points li.no{{color:#4a5263}}
.fine{{color:#7a8294;font-size:12.5px;line-height:1.5;margin-top:14px}}
.primary{{background:#1f6feb;color:#fff}} a.button{{display:block;box-sizing:border-box;padding:13px;font-size:16px;border-radius:10px;text-align:center;text-decoration:none;margin-top:8px}} .secondary{{background:#eef0f4;color:#1d2330}} .error{{color:#b42318}}
.brand{{display:flex;align-items:center;gap:8px;font-weight:700;font-size:15px;margin-bottom:16px}}
.brand img{{width:28px;height:28px;border-radius:7px}}
</style></head><body><main class="card"><div class="brand"><img src="/static/wi-logo.png" alt=""> Wi</div>{body}</main>
</body></html>""", status_code=status)


def _expired() -> HTMLResponse:
    return _page("<h1>This link has expired</h1><p>Go back to your assistant (ChatGPT, Claude or Gemini) and connect Wi again.</p>", 400)


# Where the page remembers the number that last signed in on this browser.
REMEMBERED_NUMBER_KEY = "wi_connect_number"


def _sign_in(request_id: str, known_number: str | None = None) -> HTMLResponse:
    """The number step. `known_number`: the Wi account already signed in on this browser,
    filled in for them (owner, 2026-12-30). The WhatsApp code is still asked for (#513)."""
    rid = html.escape(request_id, quote=True)
    known = json.dumps(known_number or "").replace("<", "\\u003c")
    page = _page(f"""<h1>Sign in to Wi</h1>
<p>Enter the WhatsApp number you use with Wi. We'll send you a code on WhatsApp.</p>
<div id="step-phone"><div class="phone-row">
<div><label for="country">Country code</label><input id="country" type="tel" inputmode="tel" autocomplete="tel-country-code" value="+91" aria-label="Country code"></div>
<div><label for="phone">WhatsApp number</label><input id="phone" type="tel" autocomplete="tel-national" placeholder="98765 43210"></div>
</div>
<button class="primary" id="send">Send code</button></div>
<div id="step-code" hidden><input id="code" inputmode="numeric" autocomplete="one-time-code" placeholder="6-digit code">
<button class="primary" id="verify">Sign in</button></div>
<p id="msg" class="error" role="alert"></p>
<script>
(function () {{
  var msg = document.getElementById('msg');
  var country = document.getElementById('country'), phone = document.getElementById('phone');
  // The country code is its own field (+91 by default, anyone can change it);
  // a number typed with its own "+..." is used as it is.
  // Filled in for them: the Wi account signed in on this browser, else the number that
  // last signed in here; else the country code from where they are (ipwho.is, as the web app).
  var remembered = '';
  try {{ remembered = window.localStorage.getItem('{REMEMBERED_NUMBER_KEY}') || ''; }} catch (e) {{}}
  var known = {known} || remembered;
  function fill(number) {{
    var digits = number.replace(/[^0-9]/g, ''), code = country.value.replace(/[^0-9]/g, '');
    if (code && digits.indexOf(code) === 0) phone.value = digits.slice(code.length);
    else {{ country.value = ''; phone.value = '+' + digits; }}
  }}
  var typed = false;
  country.addEventListener('input', function () {{ typed = true; }});
  if (known) fill(known);
  else fetch('https://ipwho.is/', {{credentials: 'omit'}})
    .then(function (r) {{ return r.json(); }})
    .then(function (d) {{
      if (!typed && d && d.success !== false && /^[0-9]{{1,4}}$/.test(String(d.calling_code || ''))) country.value = '+' + d.calling_code;
    }})
    .catch(function () {{}});
  function fullNumber() {{
    var number = document.getElementById('phone').value.trim();
    if (number.charAt(0) === '+') return number;
    var code = document.getElementById('country').value.replace(/[^0-9]/g, '');
    return (code ? '+' + code + ' ' : '') + number;
  }}
  function post(path, body) {{
    return fetch(path, {{method: 'POST', headers: {{'Content-Type': 'application/json'}}, body: JSON.stringify(body),
                         credentials: 'same-origin'}})
      .then(function (r) {{ return r.json().then(function (d) {{ if (!r.ok) throw new Error(d.detail || 'Something went wrong.'); return d; }}); }});
  }}
  document.getElementById('send').addEventListener('click', function () {{
    msg.textContent = '';
    post('/consent/code', {{phone_number: fullNumber()}})
      .then(function () {{ document.getElementById('step-phone').hidden = true; document.getElementById('step-code').hidden = false; }})
      .catch(function (e) {{ msg.textContent = e.message; }});
  }});
  document.getElementById('verify').addEventListener('click', function () {{
    msg.textContent = '';
    post('/consent/verify', {{phone_number: fullNumber(), code: document.getElementById('code').value, request: '{rid}'}})
      .then(function () {{
        try {{ window.localStorage.setItem('{REMEMBERED_NUMBER_KEY}', fullNumber()); }} catch (e) {{}}
        window.location.href = '/consent?request=' + encodeURIComponent('{rid}');
      }})
      .catch(function (e) {{ msg.textContent = e.message; }});
  }});
}})();
</script>""")
    page.headers["Cache-Control"] = "no-store"     # it may carry the person's own number
    return page


def _assistant(client_name: str) -> tuple[str, str]:
    """(app, company) for the page's wording: ChatGPT/OpenAI, Gemini/Google or Claude/Anthropic."""
    lowered = client_name.lower()
    if "chatgpt" in lowered or "openai" in lowered:
        return "ChatGPT", "OpenAI"
    if "gemini" in lowered:
        return "Gemini", "Google"
    return "Claude", "Anthropic"


# How long the "how to use Wi" screen stays before going back by itself. The sign-in code in
# the link lasts provider.CODE_TTL (5 minutes): well inside it.
BACK_AFTER_SECONDS = 60


def _returning(target: str, allowed: bool = False) -> HTMLResponse:
    """Back to Claude/ChatGPT after Allow / Not now - by a link and a script, not a
    redirect: the site's CSP has form-action 'self', and Chrome applies it to
    a form's redirect, so a 303 to claude.ai was silently blocked (live
    2026-12-05: Allow did nothing, and a second click found the request used).

    After Allow: a short "how to use Wi" screen first, with a button back, and back by
    itself after BACK_AFTER_SECONDS (owner, 2026-12-30)."""
    href = html.escape(target, quote=True)
    app = ("ChatGPT" if target.startswith("https://chatgpt.com/")
           else "Gemini" if is_gemini(target.split("?", 1)[0]) else "Claude")
    if not allowed:
        return _page(f"""<h1>Returning to {app}…</h1>
<p>If nothing happens, <a id="back" href="{href}">continue to {app}</a>.</p>
<script>window.location.replace(document.getElementById('back').href);</script>""")
    start = ("Mention Wi in any chat (type <b>@Wi</b>), then ask." if app == "ChatGPT"
             else f"Just ask in any chat. {app} uses Wi when it helps.")
    return _page(f"""<h1>Wi is connected to {app}</h1>
<p>{start} For example:</p>
<ul class="points">
<li>"Find me an expert for my visa question" - Wi shows real experts you can chat with or book.</li>
<li>"Introduce me to them" - Wi sends the expert a short note about what you need.</li>
<li>"Build my Wi profile" - written from what {app} knows about you; you choose whether to publish it.</li>
</ul>
<a id="back" class="primary button" href="{href}">Back to {app}</a>
<p class="fine">Taking you back to {app} in a minute.</p>
<script>
document.getElementById('back').addEventListener('click', function (e) {{
  e.preventDefault(); window.location.replace(this.href);
}});
window.setTimeout(function () {{ window.location.replace(document.getElementById('back').href); }}, {BACK_AFTER_SECONDS * 1000});
</script>""")


def _allow(request_id: str, client_name: str, who: str, user_id: uuid.UUID) -> HTMLResponse:
    rid = html.escape(request_id, quote=True)
    app, company = _assistant(client_name or "")
    return _page(f"""<h1>Connect Wi to {app}</h1>
<p class="muted">Signed in as {html.escape(who)}</p>
<ul class="points">
<li>{html.escape(DOES)}</li>
<li>{html.escape(SHARES.format(app=app))}</li>
<li class="no">{html.escape(NEVER)}</li>
</ul>
<form method="post" action="/consent" id="decide">
<input type="hidden" name="request" value="{rid}">
<input type="hidden" name="token" value="{form_token(request_id, user_id)}">
<button class="primary" name="decision" value="allow">Allow</button>
<button class="secondary" name="decision" value="deny">Not now</button>
</form>
<p class="fine">What you share in {app} is handled by {company}. You can disconnect any time in {app}'s
settings.</p>
<script>
// One answer per request: a second click would find it already used.
document.getElementById('decide').addEventListener('submit', function (e) {{
  var chosen = e.submitter;
  if (chosen) {{ var keep = document.createElement('input'); keep.type = 'hidden'; keep.name = chosen.name;
                 keep.value = chosen.value; this.appendChild(keep); }}
  this.querySelectorAll('button').forEach(function (b) {{ b.disabled = true; }});
}});
</script>""")


def _who(name: str | None, phone: str | None) -> str:
    if name:
        return name
    digits = phone or ""
    return f"••••{digits[-4:]}" if len(digits) >= 4 else "your Wi account"


@dataclass(frozen=True)
class Account:
    id: uuid.UUID
    phone_number: str        # as stored on the account: E.164, country code included


async def account_for(phone_number: str) -> Account | None:
    """The existing Wi account for this number (None: no account - never creates one).

    The code is sent to, and checked against, the number stored on the account,
    never the typed one: the lookup ignores formatting ("+", spaces), so the
    typed text isn't a number to send to. Live (2026-12-05), when the lookup
    still matched without a country code, "8307952536" found the account but
    the code went to "+8307952536", a number that doesn't exist. Since
    find_user_by_phone matches every digit, the country code is required."""
    async with db_manager.session() as session:
        user = await find_user_by_phone(session, phone_number)
        if user is None or not user.phone_number:
            return None
        return Account(user.id, user.phone_number)


class _Phone(BaseModel):
    phone_number: str


class _Verify(BaseModel):
    phone_number: str
    code: str
    request: str = ""           # the connection request this code is for (PROOF_COOKIE)


class ConsentRoutes:
    def __init__(self, provider: WiOAuthProvider) -> None:
        self.provider = provider

    async def page(self, request: Request) -> Response:
        request_id = request.query_params.get("request", "")
        pending = await self.provider.pending_request(request_id) if request_id else None
        if pending is None:
            return _expired()
        user = await get_signed_in_user_or_none(request)
        if user is None or not _proved(request, request_id, user.id):
            return _sign_in(request_id, user.phone_number if user else None)
        return _allow(request_id, str(pending.get("client_name") or ""), _who(user.name, user.phone_number), user.id)

    async def decide(self, request: Request) -> Response:
        form = await request.form()
        request_id, token, decision = (str(form.get(key) or "") for key in ("request", "token", "decision"))
        user = await get_signed_in_user_or_none(request)
        if (user is None or not _proved(request, request_id, user.id)
                or not hmac.compare_digest(token, form_token(request_id, user.id))):
            return _page("<h1>Please try again</h1><p>Go back to your assistant (ChatGPT, Claude or Gemini) and connect Wi again.</p>", 403)
        target = await (self.provider.approve(request_id, user.id) if decision == "allow" else self.provider.deny(request_id))
        if target is None:
            return _expired()
        response = _returning(target, allowed=decision == "allow")
        response.delete_cookie(PROOF_COOKIE, path="/consent", secure=True, httponly=True, samesite="lax")
        return response

    async def send_code(self, request: Request) -> Response:
        try:
            body = _Phone.model_validate(await request.json())
            account = await account_for(body.phone_number)
            if account is None:
                return JSONResponse({"detail": "There's no Wi account for this number yet. Start Wi on WhatsApp first."},
                                    status_code=404)
            await otp.generate_and_send_otp(account.phone_number)
        except (ValidationError, ValueError):
            return JSONResponse({"detail": "Please enter a valid phone number."}, status_code=400)
        except otp.OTPRateLimited as error:
            return JSONResponse({"detail": str(error)}, status_code=429)
        except otp.OTPSendFailed:
            return JSONResponse({"detail": "We couldn't send the code just now. Please try again."}, status_code=502)
        return JSONResponse({"status": "sent"})

    async def verify(self, request: Request) -> Response:
        try:
            body = _Verify.model_validate(await request.json())
            account = await account_for(body.phone_number)
            if account is None:
                return JSONResponse({"detail": "There's no Wi account for this number yet."}, status_code=404)
            await otp.verify_otp(account.phone_number, body.code)
        except (ValidationError, ValueError):
            return JSONResponse({"detail": "Please enter a valid phone number and code."}, status_code=400)
        except otp.OTPRateLimited as error:
            return JSONResponse({"detail": str(error)}, status_code=429)
        except otp.OTPInvalid as error:
            return JSONResponse({"detail": str(error)}, status_code=401)
        response = JSONResponse({"status": "signed_in"})
        issue_session_cookie(response, account.id)
        if body.request:
            response.set_cookie(PROOF_COOKIE, number_proof(body.request, account.id), max_age=PROOF_SECONDS,
                                path="/consent", httponly=True, secure=True, samesite="lax")
        return response
