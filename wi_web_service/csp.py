"""Strict Content-Security-Policy for scripts: no 'unsafe-inline'.

Every HTML response gets a fresh random nonce. The middleware:
  1. adds nonce="<n>" to each <script> tag we serve, and sends
     script-src 'self' 'nonce-<n>' - so only our own scripts run, and an
     injected <script> or inline handler does not;
  2. renames inline handler attributes (onclick="fn('a')") to data-onclick,
     wherever they appear (in the HTML or inside JS that builds HTML);
  3. adds one small script (HANDLER_SHIM) that runs those data-on* handlers.

The shim never evaluates code. A handler must be one or more calls to a
global function with literal arguments, e.g. fn('a', 2, true, this, event,
this.value) or event.stopPropagation(); anything else is refused and logged
in the browser console.

Style attributes still rely on style-src 'unsafe-inline' (lower risk; not
part of this change).
"""
import re
import secrets
from collections.abc import AsyncIterator

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

_EVENTS = ("click", "change", "input", "keydown", "focus", "blur", "mousedown", "mouseenter", "mouseleave")
_HANDLER_ATTR = re.compile(r"(\s)on(" + "|".join(_EVENTS) + r')="')
_SCRIPT_TAG = re.compile(r"<script(?=[\s>])(?![^>]*\bnonce=)", re.IGNORECASE)

HANDLER_SHIM = r"""
(function () {
  // focus/blur and mouseenter/mouseleave do not bubble: they are caught via
  // focusin/focusout and mouseover/mouseout, scoped to the target element.
  var TYPES = {click: 'click', change: 'change', input: 'input', keydown: 'keydown', mousedown: 'mousedown',
               focusin: 'focus', focusout: 'blur', mouseover: 'mouseenter', mouseout: 'mouseleave'};
  function split(text, sep) {
    var out = [], cur = '', depth = 0, quote = null;
    for (var i = 0; i < text.length; i++) {
      var c = text[i];
      if (quote) { cur += c; if (c === '\\') { cur += text[++i] || ''; } else if (c === quote) { quote = null; } continue; }
      if (c === "'" || c === '"') { quote = c; cur += c; continue; }
      if (c === '(') depth++;
      if (c === ')') depth--;
      if (c === sep && depth === 0) { out.push(cur); cur = ''; continue; }
      cur += c;
    }
    if (cur.trim()) out.push(cur);
    return out;
  }
  function arg(a, el, ev) {
    a = a.trim();
    if (a === 'this') return el;
    if (a === 'event') return ev;
    if (a === 'this.value') return el.value;
    if (a === 'true') return true;
    if (a === 'false') return false;
    if (a === 'null') return null;
    if (/^-?\d+(\.\d+)?$/.test(a)) return Number(a);
    var q = a[0];
    if (q === '"' && a[a.length - 1] === q) return JSON.parse(a);   // from jsArg(): a JSON string
    if (q === "'" && a[a.length - 1] === q) return a.slice(1, -1).replace(/\\(.)/g, '$1');
    throw new Error('unsupported handler argument: ' + a);
  }
  function run(code, el, ev) {
    split(code, ';').forEach(function (stmt) {
      stmt = stmt.trim();
      if (stmt === 'event.stopPropagation()') { ev.stopPropagation(); return; }
      if (stmt === 'event.preventDefault()') { ev.preventDefault(); return; }
      var m = /^([A-Za-z_$][\w$]*)\(([\s\S]*)\)$/.exec(stmt);
      var fn = m && window[m[1]];
      if (typeof fn !== 'function') throw new Error('unsupported handler: ' + stmt);
      var args = m[2].trim() ? split(m[2], ',').map(function (a) { return arg(a, el, ev); }) : [];
      fn.apply(el, args);
    });
  }
  Object.keys(TYPES).forEach(function (type) {
    var attr = 'data-on' + TYPES[type];
    var focus = type === 'focusin' || type === 'focusout';
    var hover = type === 'mouseover' || type === 'mouseout';
    document.addEventListener(type, function (ev) {
      for (var node = ev.target; node && node.nodeType === 1; node = focus ? null : node.parentNode) {
        var code = node.getAttribute(attr);
        // mouseenter/mouseleave: only when the pointer crosses this element's edge
        if (code && hover && ev.relatedTarget && node.contains(ev.relatedTarget)) continue;
        if (code) {
          try { run(code, node, ev); } catch (err) { console.error(err); }
          if (ev.cancelBubble) break;
        }
      }
    }, true);
  });
})();
"""


def build_csp(nonce: str = "") -> str:
    scripts = f"'self' 'nonce-{nonce}'" if nonce else "'self'"
    return (
        "default-src 'self'; "
        f"script-src {scripts}; "
        "style-src 'self' 'unsafe-inline'; "
        "font-src 'self'; "
        "img-src 'self' data: https://*.googleusercontent.com; "
        "connect-src 'self' https://ipwho.is; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
    )


# Responses that are not HTML pages (JSON, static files) get no nonce.
NON_HTML_CSP = build_csp()


def harden_html(html: str, nonce: str) -> str:
    html = _HANDLER_ATTR.sub(r'\1data-on\2="', html)
    html = _SCRIPT_TAG.sub(f'<script nonce="{nonce}"', html)
    shim = f'<script nonce="{nonce}">{HANDLER_SHIM}</script>'
    if "</head>" in html:
        return html.replace("</head>", shim + "</head>", 1)
    return shim + html


class StrictCSPMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        if not response.headers.get("content-type", "").startswith("text/html"):
            response.headers["Content-Security-Policy"] = NON_HTML_CSP
            return response
        # call_next returns starlette's private _StreamingResponse, typed
        # as a plain Response; it always carries body_iterator.
        body_iterator: AsyncIterator[bytes] = response.body_iterator  # type: ignore[attr-defined]
        body = b"".join([chunk async for chunk in body_iterator])
        nonce = secrets.token_urlsafe(18)
        html = harden_html(body.decode("utf-8"), nonce)
        hardened = Response(content=html, status_code=response.status_code, media_type="text/html; charset=utf-8")
        # Copy raw headers: a dict would collapse repeated Set-Cookie headers.
        dropped = {b"content-length", b"content-type", b"content-security-policy"}
        hardened.raw_headers = [
            (k, v) for k, v in response.raw_headers if k.lower() not in dropped
        ] + [(k, v) for k, v in hardened.raw_headers if k.lower() in (b"content-length", b"content-type")]
        hardened.headers["Content-Security-Policy"] = build_csp(nonce)
        return hardened
