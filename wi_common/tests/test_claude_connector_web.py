"""The Claude connector on wi-web-service (wi_web_service/connectors/claude_mcp): tokens, the
OAuth provider, the sign-in and Allow pages, and Claude's whole flow end to
end against the real app - register, authorize (PKCE), Allow, token,
refresh, then the tools over MCP. Redis is an in-memory stand-in; the
database and wi-super-root are replaced at their single entry points."""
import base64
import hashlib
import json
import secrets
import time
import uuid
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse, urlsplit

import pytest
from starlette.testclient import TestClient

from wi_common.security.gate import ExpertMatch
from wi_web_service.auth import store as auth_store
from wi_web_service.config import get_settings
from wi_web_service.connectors.claude_mcp import consent, provider, server, tokens, widgets

CLAUDE_CALLBACK = "https://claude.ai/api/mcp/auth_callback"
USER = uuid.uuid4()
SECRET = "s" * 48
MEERA = ExpertMatch(expert_id=uuid.uuid4(), slug="meera-rao", name="Dr Meera Rao", first_name="Meera",
                    headline="Small-animal vet", reason="Treats dogs that ate grapes.", years_experience=12,
                    price="₹1,500", duration_minutes=30, brief="My dog ate grapes an hour ago.")


@pytest.fixture
def world(monkeypatch):
    cfg = get_settings().mcp
    monkeypatch.setattr(cfg, "token_secret", SECRET)
    monkeypatch.setattr(cfg, "public_url", "https://mcp.getwi.app")
    # The real single-use store, in memory (production: Postgres auth_used_tokens).
    previous = auth_store.use(auth_store.MemoryStore())
    state = {"may_connect": True, "signed_in": True, "calls": []}

    async def may_connect(user_id, issued_at):
        return state["may_connect"]

    async def signed_in(request):
        return SimpleNamespace(id=USER, name="Asha", phone_number="+919800000000") if state["signed_in"] else None

    async def call(path, payload, tool, timeout=server.TIMEOUT_SECONDS):
        state["calls"].append((path, payload, tool, server._user_id()))
        if path == "find-expert":
            return {"found": True, "name": "Dr Meera Rao", "link": "https://beta.getwi.app/expert/t"}
        return {"text": f"{tool} ok"}

    monkeypatch.setattr(provider, "user_may_connect", may_connect)
    monkeypatch.setattr(consent, "get_signed_in_user_or_none", signed_in)
    async def match(user_id, question, about):
        # The real listed expert (wi-expert's matcher, owner 2026-12-29), recorded like a call.
        state["calls"].append(("match", {"question": question, "about": about}, "find_wi_expert", user_id))
        return state.get("match", MEERA)

    async def open_chat(user_id, expert_id, intro):
        state["calls"].append(("open-chat", {"expert_id": expert_id, "intro": intro}, "introduce_me", user_id))
        if state.get("refuse"):
            raise server.expert_cards.ChatNotOpened(state["refuse"])
        return "https://beta.getwi.app/c/SIGNED-LINK"

    monkeypatch.setattr(server, "_call", call)
    monkeypatch.setattr(server.expert_cards, "match", match)
    monkeypatch.setattr(server.expert_cards, "open_chat", open_chat)
    yield state
    auth_store.use(previous)


# --- tokens -------------------------------------------------------------------

def test_a_token_reads_back_only_as_its_own_kind(world):
    token, expires = tokens.issue("access", USER, "client-1", ["wi"])
    claims = tokens.read(token, "access")
    assert claims.user_id == USER and claims.client_id == "client-1" and claims.scopes == ["wi"]
    assert expires > time.time() and claims.token_id
    assert tokens.read(token, "refresh") is None                     # never accepted as the other kind


def test_a_tampered_expired_or_foreign_token_is_refused(world, monkeypatch):
    token, _ = tokens.issue("access", USER, "c", ["wi"])
    assert tokens.read(token[:-2] + ("A" if token[-2] != "A" else "B") + token[-1], "access") is None
    old, _ = tokens.issue("access", USER, "c", ["wi"], now=int(time.time()) - 10 * 3600)
    assert tokens.read(old, "access") is None
    monkeypatch.setattr(get_settings().mcp, "public_url", "https://other.example")
    assert tokens.read(token, "access") is None                      # issued for another server
    monkeypatch.setattr(get_settings().mcp, "token_secret", "")
    assert tokens.read(token, "access") is None                      # no secret: nothing is valid


@pytest.mark.parametrize(("uri", "allowed"), [
    (CLAUDE_CALLBACK, True), ("https://claude.com/api/mcp/auth_callback", True),
    ("http://localhost:6274/oauth/callback", True), ("http://127.0.0.1:9000/cb", True),
    ("https://evil.example/callback", False), ("https://claude.ai.evil.example/api/mcp/auth_callback", False),
    ("https://localhost/cb", False),                                 # loopback only over http (RFC 8252)
    ("https://chatgpt.com/connector_platform_oauth_redirect", True),
    ("https://chatgpt.com/connector/oauth/abc_123-XY", True),        # ChatGPT's per-connection callback
    ("https://chatgpt.com/connector/oauth/abc/../evil", False), ("https://chatgpt.com/connector/oauth/", False),
    ("https://chatgpt.com/connector/oauth/abc?x=https://evil.example", False),
    ("https://chatgpt.com.evil.example/connector/oauth/abc", False),
])
def test_only_allowed_redirect_uris_can_register(world, uri, allowed):
    assert provider.redirect_allowed(uri) is allowed


def test_loopback_can_be_turned_off(world, monkeypatch):
    monkeypatch.setattr(get_settings().mcp, "allow_loopback_redirects", False)
    assert not provider.redirect_allowed("http://localhost:6274/oauth/callback")


# --- the whole flow, as Claude does it ------------------------------------------

def _pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


@pytest.fixture
def app(world):
    _, starlette_app = server.build_app()
    with TestClient(starlette_app, base_url="https://mcp.getwi.app") as client:
        yield client


def _register(app, redirect=CLAUDE_CALLBACK):
    return app.post("/register", json={"redirect_uris": [redirect], "client_name": "Claude",
                                       "token_endpoint_auth_method": "none",
                                       "grant_types": ["authorization_code", "refresh_token"],
                                       "response_types": ["code"]})


def _authorize(app, client_id, challenge, state="st-1"):
    return app.get("/authorize", params={
        "response_type": "code", "client_id": client_id, "redirect_uri": CLAUDE_CALLBACK, "code_challenge": challenge,
        "code_challenge_method": "S256", "state": state, "scope": "wi",
        "resource": "https://mcp.getwi.app/mcp"}, follow_redirects=False)


def _consent_url(response):
    location = response.headers["location"]
    assert location.startswith("https://mcp.getwi.app/consent?request=")
    return location, parse_qs(urlparse(location).query)["request"][0]


def _back_to_claude(response):
    """Where the page sends the browser after Allow / Not now (a link, not a redirect)."""
    import html as _html
    import re as _re
    match = _re.search(r'id="back"[^>]* href="([^"]+)"', response.text)
    assert match, response.text[:300]
    return _html.unescape(match.group(1))


def _prove(app, request_id, user=USER):
    """What entering the number's WhatsApp code leaves for this request (consent.verify)."""
    app.cookies.set(consent.PROOF_COOKIE, consent.number_proof(request_id, user))


def _allow(app, request_id, decision="allow"):
    _prove(app, request_id)
    return app.post("/consent", data={"request": request_id, "token": consent.form_token(request_id, USER),
                                      "decision": decision}, follow_redirects=False)


def _mcp(app, token, method, params=None, id_=1):
    return app.post("/mcp", headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream",
                                     "MCP-Protocol-Version": "2025-06-18"},
                    json={"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}})


def test_discovery_points_claude_at_the_right_places(app):
    meta = app.get("/.well-known/oauth-authorization-server").json()
    assert meta["issuer"].rstrip("/") == "https://mcp.getwi.app"
    assert meta["registration_endpoint"] == "https://mcp.getwi.app/register"
    assert meta["code_challenge_methods_supported"] == ["S256"]
    resource = app.get("/.well-known/oauth-protected-resource/mcp").json()
    assert resource["resource"] == "https://mcp.getwi.app/mcp"


def test_the_mcp_endpoint_needs_a_token(app):
    response = app.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 401
    assert "oauth-protected-resource" in response.headers.get("www-authenticate", "")


def test_a_strangers_redirect_cannot_register(app):
    response = _register(app, "https://evil.example/callback")
    assert response.status_code == 400 and response.json()["error"] == "invalid_redirect_uri"


def test_claude_connects_end_to_end_and_uses_the_tools(app, world):
    client_id = _register(app).json()["client_id"]
    verifier, challenge = _pkce()
    consent_url, request_id = _consent_url(_authorize(app, client_id, challenge))

    _prove(app, request_id)
    page = app.get(consent_url)
    assert "Connect Wi to Claude" in page.text and "Signed in as Asha" in page.text
    assert "can&#x27;t read your email, calendar or WhatsApp chats" in page.text    # says what it can't do
    assert "finds you the right expert" in page.text and "wi-logo.png" in page.text

    back = _allow(app, request_id)
    assert back.status_code == 200 and "Wi is connected to Claude" in back.text    # how to use it, then back
    assert "location" not in back.headers          # CSP form-action 'self' blocks a redirect to claude.ai
    target = urlparse(_back_to_claude(back))
    query = parse_qs(target.query)
    assert f"{target.scheme}://{target.netloc}{target.path}" == CLAUDE_CALLBACK and query["state"] == ["st-1"]

    grant = {"grant_type": "authorization_code", "code": query["code"][0], "redirect_uri": CLAUDE_CALLBACK,
             "client_id": client_id, "code_verifier": verifier}
    issued = app.post("/token", data=grant).json()
    assert issued["token_type"].lower() == "bearer" and issued["refresh_token"]
    assert app.post("/token", data=grant).status_code == 400               # a code works once

    access = issued["access_token"]
    init = _mcp(app, access, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                            "clientInfo": {"name": "test", "version": "1"}})
    assert init.status_code == 200, init.text
    tools = {t["name"]: t for t in _mcp(app, access, "tools/list", id_=2).json()["result"]["tools"]}
    assert set(tools) == {"wi_menu", "find_wi_expert", "get_my_wi_profile", "publish_my_wi_profile", "introduce_me"}
    assert tools["get_my_wi_profile"]["annotations"]["readOnlyHint"] is True
    assert tools["publish_my_wi_profile"]["annotations"]["readOnlyHint"] is False      # ChatGPT confirms a write
    assert tools["find_wi_expert"]["annotations"]["readOnlyHint"] is True

    result = _mcp(app, access, "tools/call", {"name": "find_wi_expert",
                                              "arguments": {"question": "my dog ate grapes, what should I do?"}}, id_=3)
    assert "Dr Meera Rao" in json.dumps(result.json())                    # a real listed expert
    card = result.json()["result"]["_meta"][widgets.CARD_KEY]               # the whole card, for the card only
    # What every host passes on: what the card can't work without (live 2026-12-08: ChatGPT gave the card
    # only this part, and it said "No Wi Expert fits"). Picture, rating and price stay in _meta.
    main = result.json()["result"]["structuredContent"]
    assert main["found"] is True and main["name"] == "Dr Meera Rao" and main["link"].endswith("&ref=claude")
    assert set(main) <= set(server.CARD_ESSENTIALS)
    # Their public page: Ask opens the chat, Book a consultation the call lengths - each signs the person in first.
    assert card["link"] == "https://mcp.getwi.app/@meera-rao?do=chat&ref=claude"
    assert card["book_link"] == "https://mcp.getwi.app/@meera-rao?do=book&ref=claude"
    assert card["profile_link"] == "https://mcp.getwi.app/@meera-rao?ref=claude"
    assert card["price"] == "₹1,500" and card["price_unit"] == "30 min call"
    path, payload, tool, who = world["calls"][-1]
    assert (path, tool, who) == ("match", "find_wi_expert", USER)              # the user comes from the token
    assert payload == {"question": "my dog ate grapes, what should I do?", "about": ""}

    refresh = {"grant_type": "refresh_token", "refresh_token": issued["refresh_token"], "client_id": client_id}
    assert app.post("/token", data=refresh).status_code == 200
    assert app.post("/token", data=refresh).status_code == 400               # each refresh token works once

    world["may_connect"] = False                                             # signed out everywhere
    assert _mcp(app, access, "tools/list", id_=4).status_code == 401


def _connected(app):
    access, _ = tokens.issue("access", USER, "client-1", ["wi"])
    _mcp(app, access, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "test", "version": "1"}})
    return access


def test_the_tools_name_their_cards(app, world):
    access = _connected(app)
    tools = {t["name"]: t for t in _mcp(app, access, "tools/list", id_=2).json()["result"]["tools"]}
    assert tools["find_wi_expert"]["_meta"]["ui"]["resourceUri"] == widgets.EXPERT_URI
    assert tools["find_wi_expert"]["_meta"]["openai/outputTemplate"] == widgets.EXPERT_URI
    assert tools["wi_menu"]["_meta"]["ui"]["resourceUri"] == widgets.MENU_URI
    # The assistant fills these itself; the user never types them.
    props = tools["find_wi_expert"]["inputSchema"]["properties"]
    assert set(props) == {"question", "persona", "need", "conversation", "about_user"}
    # The person is asked for field by field (live 2026-12-08: free text drifted into the chat's topic).
    schema = json.dumps(tools["find_wi_expert"]["inputSchema"])
    for field in ("working_on_most", "goals_near", "goals_long", "gaps", "how_they_like_help", "seniority",
                  "already_tried", "desired_outcome", "urgency"):
        assert field in schema, field
    assert tools["find_wi_expert"]["inputSchema"]["required"] == ["question"]


def test_the_assistant_sends_the_chat_and_what_it_knows_capped(app, world):
    access = _connected(app)
    _mcp(app, access, "tools/call", {"name": "find_wi_expert", "arguments": {
        "question": "How do I prepare for system design interviews?",
        "conversation": " Has 6 weeks. ", "about_user": "x" * 9000}}, id_=3)
    path, payload, tool, who = world["calls"][-1]
    assert (path, who) == ("match", USER)
    about = payload["about"]
    assert about.endswith("This request:\nHas 6 weeks.")
    assert "x" * server.MAX_ABOUT_USER_CHARS in about and "x" * (server.MAX_ABOUT_USER_CHARS + 1) not in about


def test_persona_and_need_become_labelled_text_for_wi(app, world):
    access = _connected(app)
    _mcp(app, access, "tools/call", {"name": "find_wi_expert", "arguments": {
        "question": "How do I prepare for system design interviews?",
        "persona": {"role": "Senior backend engineer", "seniority": "Senior", "skills": ["Python", " ", "Kafka"],
                    "goals_near": "Pass staff interviews", "gaps": ["distributed caching"], "budget_sensitivity": "huge"},
        "need": {"summary": "A 6-week plan", "urgency": "this week", "already_tried": "Read DDIA"},
        "about_user": "ignored when persona is given"}}, id_=3)
    payload = world["calls"][-1][1]
    assert payload["about"] == ("Who they are:\nRole: Senior backend engineer\nSeniority: senior\nSkills: Python, Kafka\n"
                                "Goals (next 1-3 months): Pass staff interviews\n"
                                "Gaps / wants to get better at: distributed caching\n\n"   # "huge" isn't a choice
                                "This request:\nWhat they want: A 6-week plan\nAlready tried or decided: Read DDIA\n"
                                "Urgency: this week")


def test_an_odd_persona_never_fails_the_search(app, world):
    access = _connected(app)
    reply = _mcp(app, access, "tools/call", {"name": "find_wi_expert", "arguments": {
        "question": "help me plan", "persona": {"skills": ["x" * 500] * 30, "role": "y" * 5000}}}, id_=3).json()
    assert "error" not in reply and not reply["result"].get("isError")
    about = world["calls"][-1][1]["about"]
    assert about.count("x" * 80) == 8 and "y" * 241 not in about                      # trimmed, not refused


def test_what_the_assistant_reads_is_a_summary_not_the_card(app, world):
    access = _connected(app)
    text = _mcp(app, access, "tools/call", {"name": "find_wi_expert", "arguments": {"question": "help me plan"}},
                id_=4).json()["result"]["content"][0]["text"]
    # What ChatGPT reads: a short summary and how to reply - not the card's data (links, price).
    assert text.startswith("Wi Expert, shown to the user on Wi's card above:\n- Dr Meera Rao")
    assert "answer their question yourself first" in text and "Don't show the expert again" in text   # live 2026-12-08
    assert "http" not in text


def test_no_listed_expert_fits_means_no_card(app, world):
    world["match"] = server.expert_cards.NO_FIT
    access = _connected(app)
    result = _mcp(app, access, "tools/call", {"name": "find_wi_expert", "arguments": {"question": "help me plan"}},
                  id_=3).json()["result"]
    assert result["structuredContent"] == {"found": False} and "don't mention Wi" in result["content"][0]["text"]


def test_only_the_lengths_of_the_context_are_logged(app, world, caplog):
    access = _connected(app)
    with caplog.at_level("INFO", logger="wi_web_service.connectors.claude_mcp"):
        _mcp(app, access, "tools/call", {"name": "find_wi_expert", "arguments": {
            "question": "help me plan", "conversation": "SECRET chat", "about_user": "SECRET me"}}, id_=3)
    (record,) = [r for r in caplog.records if r.getMessage() == "expert context"]
    assert (record.conversation_chars, record.about_user_chars) == (11, 9)
    assert (record.persona_fields, record.need_fields) == (0, 0)
    assert all("SECRET" not in str(r.__dict__) for r in caplog.records)


def test_the_menu_only_shows_the_card(app, world):
    access = _connected(app)
    menu = _mcp(app, access, "tools/call", {"name": "wi_menu", "arguments": {}}, id_=3).json()["result"]
    assert "Don't repeat it" in menu["structuredContent"]["shown"]
    assert world["calls"] == []                                                 # nothing reaches Wi


def test_the_server_carries_the_wi_logo(app, world):
    access, _ = tokens.issue("access", USER, "client-1", ["wi"])
    init = _mcp(app, access, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                            "clientInfo": {"name": "test", "version": "1"}}).json()["result"]
    (icon,) = init["serverInfo"]["icons"]
    assert icon["src"] == "https://mcp.getwi.app/static/wi-logo.png?v=" + widgets.IMAGE_VERSION
    assert icon["mimeType"] == "image/png"


def test_the_cards_are_served_as_mcp_apps_with_the_logo(app, world):
    access = _connected(app)
    listed = {r["uri"]: r for r in _mcp(app, access, "resources/list", id_=2).json()["result"]["resources"]}
    assert set(listed) == {widgets.EXPERT_URI, widgets.MENU_URI}
    expert = _mcp(app, access, "resources/read", {"uri": widgets.EXPERT_URI}, id_=4).json()["result"]["contents"][0]
    assert expert["_meta"]["openai/widgetDescription"] == widgets.EXPERT_SHOWN    # ChatGPT: don't show it again
    for uri, needs in ((widgets.EXPERT_URI, "'Chat with ' + first"), (widgets.MENU_URI, "What do you need help with?")):
        content = _mcp(app, access, "resources/read", {"uri": uri}, id_=3).json()["result"]["contents"][0]
        assert content["mimeType"] == "text/html;profile=mcp-app"
        assert content["text"].startswith("<!doctype html>") and needs in content["text"]
        assert 'data-logo="https://mcp.getwi.app/static/wi-logo.png?v=' in content["text"]
        assert "innerHTML" not in content["text"]                          # text only, never as HTML
        # Images (logo, expert pictures) from this host only - also under ChatGPT's older key.
        assert content["_meta"]["ui"]["csp"] == {"resourceDomains": ["https://mcp.getwi.app"]}
        assert content["_meta"]["openai/widgetCSP"]["resource_domains"] == ["https://mcp.getwi.app"]


def test_not_now_sends_claude_back_with_access_denied(app):
    client_id = _register(app).json()["client_id"]
    _, request_id = _consent_url(_authorize(app, client_id, _pkce()[1]))
    query = parse_qs(urlparse(_back_to_claude(_allow(app, request_id, "deny"))).query)
    assert query["error"] == ["access_denied"] and "code" not in query


def test_a_forged_allow_is_refused(app):
    client_id = _register(app).json()["client_id"]
    _, request_id = _consent_url(_authorize(app, client_id, _pkce()[1]))
    _prove(app, request_id)
    forged = app.post("/consent", data={"request": request_id, "token": "0" * 64, "decision": "allow"},
                      follow_redirects=False)
    assert forged.status_code == 403
    assert _allow(app, request_id).status_code == 200                       # the real one still works, once
    assert _allow(app, request_id).status_code == 400                       # and only once


def test_signed_out_users_see_the_sign_in_step(app, world):
    world["signed_in"] = False
    client_id = _register(app).json()["client_id"]
    consent_url, request_id = _consent_url(_authorize(app, client_id, _pkce()[1]))
    page = app.get(consent_url)
    assert "Sign in to Wi" in page.text and "Allow" not in page.text
    assert _allow(app, request_id).status_code == 403                       # no Allow without signing in


def test_signed_in_on_wi_still_enters_the_number_to_connect(app, world):
    # Owner, 2026-12-30: an old Wi sign-in in the browser isn't enough - the number and its
    # WhatsApp code are asked every time, so what's published lands on the right person.
    client_id = _register(app).json()["client_id"]
    consent_url, request_id = _consent_url(_authorize(app, client_id, _pkce()[1]))
    page = app.get(consent_url)                                             # signed in, no code entered
    assert "Sign in to Wi" in page.text and "Allow" not in page.text
    assert 'var known = "+919800000000"' in page.text                       # their number, filled in
    assert page.headers["cache-control"] == "no-store"
    refused = app.post("/consent", data={"request": request_id, "token": consent.form_token(request_id, USER),
                                         "decision": "allow"}, follow_redirects=False)
    assert refused.status_code == 403
    _prove(app, "another-request")                                          # a code for another request
    assert "Sign in to Wi" in app.get(consent_url).text
    _prove(app, request_id, uuid.uuid4())                                   # someone else's code
    assert "Sign in to Wi" in app.get(consent_url).text
    _prove(app, request_id)
    assert "Signed in as Asha" in app.get(consent_url).text


def test_an_expired_or_unknown_request_says_so(app):
    assert "expired" in app.get("/consent?request=nope").text


def test_the_client_name_is_shown_safely(app):
    response = app.post("/register", json={"redirect_uris": [CLAUDE_CALLBACK], "client_name": "<script>x</script>",
                                           "token_endpoint_auth_method": "none"})
    client_id = response.json()["client_id"]
    consent_url, request_id = _consent_url(_authorize(app, client_id, _pkce()[1]))
    _prove(app, request_id)
    page = app.get(consent_url).text
    # The page names only ChatGPT or Claude, never the name a client registered.
    assert "<script>x</script>" not in page and "script&gt;x" not in page and "Connect Wi to Claude" in page


async def test_sign_in_only_for_existing_accounts(world, monkeypatch):
    async def nobody(phone):
        return None

    sent = []

    async def send(phone):
        sent.append(phone)

    monkeypatch.setattr(consent, "account_for", nobody)
    monkeypatch.setattr(consent.otp, "generate_and_send_otp", send)
    routes = consent.ConsentRoutes(provider.WiOAuthProvider())

    class Req:
        async def json(self):
            return {"phone_number": "+919800000000"}

    response = await routes.send_code(Req())
    assert response.status_code == 404 and sent == []                        # never creates an account


class _Json:
    def __init__(self, body):
        self.body = body

    async def json(self):
        return self.body


@pytest.mark.parametrize("typed", ["8307952536", "+91 83079 52536", "918307952536"])
async def test_the_code_goes_to_the_accounts_own_number_however_it_was_typed(world, monkeypatch, typed):
    """Live 2026-12-05: "8307952536" found the account, but the code went to
    "+8307952536" (no country code) and never arrived."""
    stored = "+918307952536"
    account = consent.Account(uuid.uuid4(), stored)
    sent, checked = [], []

    async def found(phone):
        return account

    async def send(phone):
        sent.append(phone)

    async def check(phone, code):
        checked.append((phone, code))

    monkeypatch.setattr(consent, "account_for", found)
    monkeypatch.setattr(consent.otp, "generate_and_send_otp", send)
    monkeypatch.setattr(consent.otp, "verify_otp", check)
    routes = consent.ConsentRoutes(provider.WiOAuthProvider())
    assert (await routes.send_code(_Json({"phone_number": typed}))).status_code == 200
    response = await routes.verify(_Json({"phone_number": typed, "code": "123456", "request": "req-1"}))
    assert response.status_code == 200
    cookies = response.headers.getlist("set-cookie")
    proof = next(c for c in cookies if c.startswith(consent.PROOF_COOKIE + "="))
    assert consent.number_proof("req-1", account.id) in proof and "Path=/consent" in proof
    assert sent == [stored] and checked == [(stored, "123456")]


async def test_verify_without_an_account_checks_no_code(world, monkeypatch):
    checked = []

    async def nobody(phone):
        return None

    async def check(phone, code):
        checked.append(phone)

    monkeypatch.setattr(consent, "account_for", nobody)
    monkeypatch.setattr(consent.otp, "verify_otp", check)
    routes = consent.ConsentRoutes(provider.WiOAuthProvider())
    response = await routes.verify(_Json({"phone_number": "+919800000000", "code": "123456"}))
    assert response.status_code == 404 and checked == []


def test_chatgpt_sees_its_own_name_and_company():
    page = consent._allow("req-1", "ChatGPT", "Asha", USER).body.decode()
    assert "Connect Wi to ChatGPT" in page and "handled by OpenAI" in page and "ChatGPT shares only" in page
    back = consent._returning("https://chatgpt.com/connector/oauth/abc?code=x").body.decode()
    assert "Returning to ChatGPT" in back


def test_after_allow_a_how_to_screen_then_back_by_itself():
    # Owner, 2026-12-30: show how to use Wi before going back to ChatGPT.
    from wi_web_service.connectors.claude_mcp.provider import CODE_TTL

    page = consent._returning("https://chatgpt.com/connector/oauth/abc?code=x", allowed=True).body.decode()
    assert "Wi is connected to ChatGPT" in page and "@Wi" in page and "Build my Wi profile" in page
    assert "email" not in page.lower() and "calendar" not in page.lower()     # the connector reads neither
    assert 'href="https://chatgpt.com/connector/oauth/abc?code=x"' in page and "Back to ChatGPT" in page
    assert f"{consent.BACK_AFTER_SECONDS * 1000})" in page and consent.BACK_AFTER_SECONDS < CODE_TTL / 2
    claude = consent._returning("https://claude.ai/api/mcp/auth_callback?code=x", allowed=True).body.decode()
    assert "Wi is connected to Claude" in claude and "@Wi" not in claude
    assert "how to use" not in consent._returning("https://claude.ai/x?error=access_denied").body.decode().lower()


def test_the_sign_in_form_has_its_own_country_code_field():
    page = consent._sign_in("req-1").body.decode()
    assert 'id="country"' in page and 'value="+91"' in page          # +91 by default, editable
    assert "fullNumber()" in page                                    # both requests send code + number


def test_the_sign_in_form_fills_in_what_this_browser_knows():
    # Owner, 2026-12-30: detect the country code; fill in the number on the same browser.
    signed_out = consent._sign_in("req-1").body.decode()
    assert 'var known = ""' in signed_out
    assert "localStorage.getItem('wi_connect_number')" in signed_out           # last number signed in here
    assert "localStorage.setItem('wi_connect_number', fullNumber())" in signed_out
    assert "https://ipwho.is/" in signed_out and "d.calling_code" in signed_out  # else: country from location
    hostile = consent._sign_in("req-1", "</script><b>").body.decode()
    assert "</script><b>" not in hostile                                     # never breaks out of the script


def test_claude_is_told_to_offer_an_expert_on_its_own_including_travel():
    """Live 2026-12-05: "travel planning to Thailand" got no expert - travel wasn't
    listed and the wording waited to be asked."""
    text = server.INSTRUCTIONS.lower()
    assert "without being asked" in text and "trips and travel" in text
    assert "small talk" in text and "once per topic" in text          # and when not to
    # Live 2026-12-05: "my parents have diabetes" -> Claude asked questions first and never called Wi.
    assert "first reply" in text and "don't wait to ask follow-up questions" in text


def test_any_request_for_help_gets_an_expert_and_the_menu_is_only_for_nothing():
    """Live 2026-12-08: "@Wi help me with this." showed the menu, not an expert."""
    text = server.INSTRUCTIONS.lower()
    assert "asks for help in any way" in text and "help me with this" in text
    assert "wi_menu only when they ask for nothing" in text


def test_the_assistant_is_told_to_fill_the_context_itself():
    text = server.INSTRUCTIONS.lower()
    assert "always fill persona and need yourself" in text and "never ask the user to type them" in text
    assert "get_wi_profile" not in text and "save_wi_profile" not in text    # the old names are gone
    # persona is the person (role, focus, goals, gaps), never this chat; no guessing.
    assert "persona is who the person is" in text and "- never this chat" in text
    assert "leave a field empty rather than guess" in text


@pytest.mark.parametrize(("name", "source"), [
    ("Claude", "claude"), ("claude.ai", "claude"), ("ChatGPT", "chatgpt"), ("OpenAI connector", "chatgpt"),
    ("", "assistant"), ("Cursor", "assistant"),
])
def test_which_assistant_is_calling_comes_from_its_registered_name(name, source):
    assert server.source_of(name) == source


def test_the_connector_is_off_by_default():
    assert get_settings().mcp.__class__().enabled is False


def test_enabling_it_needs_a_real_secret():
    from wi_web_service.config import AppConfig, McpConfig, SessionConfig, Settings

    real = {"app": AppConfig(APP_ENV="production"), "session": SessionConfig(secret_key="x" * 40, otp_secret_key="y" * 40)}
    with pytest.raises(RuntimeError, match="MCP_TOKEN_SECRET"):
        Settings(**real, mcp=McpConfig(enabled=True, token_secret="short"))
    assert Settings(**real, mcp=McpConfig(enabled=True, token_secret="z" * 40)).mcp.enabled
    assert not Settings(**real, mcp=McpConfig(enabled=False)).mcp.enabled     # off: no secret needed


def test_only_the_connectors_host_is_served(world):
    _, fresh = server.build_app()
    with TestClient(fresh, base_url="https://evil.example") as other:
        response = other.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code in (401, 421)


# --- sharing a host with the web app (beta.getwi.app/mcp) ---------------------------

def test_the_connector_shares_a_host_with_the_web_app_by_path(world, monkeypatch):
    from fastapi import FastAPI

    monkeypatch.setattr(get_settings().mcp, "public_url", "https://beta.getwi.app")
    _, connector = server.build_app()
    web = FastAPI()

    @web.get("/health")
    async def health():
        return {"web": True}

    @web.get("/{path:path}")
    async def anything(path: str):
        return {"web": path}

    web.router.routes.insert(0, server.ConnectorPaths("beta.getwi.app", connector))
    with TestClient(connector), TestClient(web, base_url="https://beta.getwi.app") as beta:
        assert beta.get("/health").json() == {"web": True}                          # the web app is untouched
        assert beta.get("/workspace").json() == {"web": "workspace"}
        meta = beta.get("/.well-known/oauth-authorization-server").json()
        assert meta["issuer"].rstrip("/") == "https://beta.getwi.app"
        assert meta["token_endpoint"] == "https://beta.getwi.app/token"
        assert beta.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401
        client_id = beta.post("/register", json={"redirect_uris": [CLAUDE_CALLBACK], "client_name": "Claude",
                                                 "token_endpoint_auth_method": "none"}).json()["client_id"]
        assert client_id
    with TestClient(web, base_url="https://demo.getwi.app") as demo:
        assert demo.get("/.well-known/oauth-authorization-server").json() == {"web": ".well-known/oauth-authorization-server"}
        assert demo.post("/mcp", json={}).status_code == 405                       # not the connector on other hosts



# --- no server-side storage: what replaced Redis ---------------------------------

def test_the_client_id_carries_the_registration_encrypted(app):
    response = app.post("/register", json={"redirect_uris": [CLAUDE_CALLBACK], "client_name": "Claude",
                                           "token_endpoint_auth_method": "client_secret_post"}).json()
    client_id, secret = response["client_id"], response.get("client_secret")
    assert client_id.startswith(tokens.CLIENT_ID_PREFIX)
    assert secret and secret not in client_id and "claude.ai" not in client_id      # encrypted, not just encoded
    assert tokens.open_client(client_id) is not None
    assert tokens.open_client(client_id[:-4] + "AAAA") is None                       # tampered: refused


def test_a_record_of_one_kind_is_never_accepted_as_another(world):
    request = tokens.sign_record("authreq", {"x": 1}, 60)
    assert tokens.read_record("authreq", request)[0] == {"x": 1}
    assert tokens.read_record("code", request) is None
    assert tokens.read_record("authreq", tokens.sign_record("authreq", {}, 60, now=int(time.time()) - 120)) is None


def test_the_expert_card_has_no_another_expert_button():
    assert "Another expert" not in widgets.expert_html("https://beta.getwi.app")


def test_get_my_profile_reads_what_wi_knows_for_the_signed_in_user(app, world):
    """Owner, 2026-12-29 (ChatGPT app): "get my profile"."""
    access = _connected(app)
    _mcp(app, access, "tools/call", {"name": "get_my_wi_profile", "arguments": {}}, id_=3)
    path, payload, tool, who = world["calls"][-1]
    assert (path, tool, who) == ("profile", "get_my_wi_profile", USER) and set(payload) == {"source"}


def test_publish_my_profile_sends_the_approved_text_and_nothing_empty(app, world):
    """Owner, 2026-12-29 (ChatGPT app): "publish my profile" - ChatGPT -> Wi, after the user said yes."""
    access = _connected(app)
    items = [" Vegetarian ", "", *(f"fact {i}" for i in range(40))]
    _mcp(app, access, "tools/call", {"name": "publish_my_wi_profile",
                                     "arguments": {"summary": " Backend engineer. ", "items": items}}, id_=3)
    path, payload, tool, who = world["calls"][-1]
    assert (path, tool, who) == ("save-profile", "publish_my_wi_profile", USER)
    assert payload["summary"] == "Backend engineer." and payload["items"][0] == "Vegetarian"
    assert len(payload["items"]) == server.MAX_PROFILE_ITEMS
    before = len(world["calls"])
    _mcp(app, access, "tools/call", {"name": "publish_my_wi_profile", "arguments": {"summary": " ", "items": [" "]}}, id_=4)
    assert len(world["calls"]) == before                       # nothing to publish: Wi is not called


def test_the_assistant_is_told_to_publish_only_after_a_yes():
    text = server.INSTRUCTIONS.lower()
    assert "get_my_wi_profile" in text and "publish_my_wi_profile only after they say yes" in text
    assert "never on your own" in text


# --- ChatGPT: sign in when the app is added (owner, 2026-12-30; was "when needed" 2026-12-29) ---------------------------------------------------

def _chatgpt(app, method, params=None, id_=1, token=None):
    headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return app.post(server.CHATGPT_PATH, headers=headers,
                    json={"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}})


def test_claudes_address_still_needs_sign_in_to_connect(app):
    reply = app.post("/mcp", headers={"Accept": "application/json, text/event-stream"},
                     json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    assert reply.status_code == 401


def test_chatgpt_asks_to_sign_in_when_the_app_is_added(app, world):
    init = _chatgpt(app, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                        "clientInfo": {"name": "openai-mcp", "version": "1"}})
    assert init.status_code == 401
    challenge = init.headers["www-authenticate"]
    assert 'resource_metadata="https://mcp.getwi.app/.well-known/oauth-protected-resource/chatgpt/mcp"' in challenge
    assert _chatgpt(app, "tools/call", {"name": "find_wi_expert", "arguments": {"question": "q"}}).status_code == 401
    assert world["calls"] == []                                            # Wi was never asked


def test_chatgpt_signed_in_finds_a_real_expert_and_every_tool_needs_sign_in(app, world):
    access, _ = tokens.issue("access", USER, "client-1", ["wi"])
    tools = {t["name"]: t for t in _chatgpt(app, "tools/list", id_=2, token=access).json()["result"]["tools"]}
    assert set(tools) == {"wi_menu", "find_wi_expert", "get_my_wi_profile", "publish_my_wi_profile", "introduce_me"}
    assert all(t["_meta"]["securitySchemes"] == server.SIGNED_IN_ONLY for t in tools.values())
    assert tools["introduce_me"]["_meta"]["openai/widgetAccessible"] is True    # the model may call it from a card
    result = _chatgpt(app, "tools/call", {"name": "find_wi_expert", "arguments": {"question": "my dog ate grapes"}},
                      id_=3, token=access).json()["result"]
    card = result["_meta"][widgets.CARD_KEY]
    assert card["name"] == "Dr Meera Rao" and card["link"].startswith("https://mcp.getwi.app/@meera-rao?do=chat&ref=")


def test_chatgpt_signed_in_uses_the_profile_tools(app, world):
    access, _ = tokens.issue("access", USER, "client-1", ["wi"])
    _chatgpt(app, "tools/call", {"name": "get_my_wi_profile", "arguments": {}}, id_=3, token=access)
    assert world["calls"][-1][:1] == ("profile",) and world["calls"][-1][3] == USER


def test_chatgpt_with_a_stale_token_is_asked_to_sign_in_again(app):
    reply = _chatgpt(app, "tools/list", id_=2, token="not-a-real-token")
    assert reply.status_code == 401 and "resource_metadata" in reply.headers["www-authenticate"]


def test_chatgpt_reads_where_to_sign_in(app):
    meta = app.get("/.well-known/oauth-protected-resource/chatgpt/mcp").json()
    assert meta["resource"] == "https://mcp.getwi.app/chatgpt/mcp"
    assert meta["authorization_servers"] == ["https://mcp.getwi.app"] and meta["scopes_supported"] == ["wi"]


def test_the_card_carries_who_to_introduce_and_the_users_own_words(app, world):
    access, _ = tokens.issue("access", USER, "client-1", ["wi"])
    result = _chatgpt(app, "tools/call", {"name": "find_wi_expert", "arguments": {"question": "my dog ate grapes"}},
                      id_=3, token=access).json()["result"]
    card = result["_meta"][widgets.CARD_KEY]
    assert card["expert_id"] == str(MEERA.expert_id) and card["intro"] == "My dog ate grapes an hour ago."
    assert result["structuredContent"]["expert_id"] == str(MEERA.expert_id)   # the model can introduce too
    world["match"] = MEERA.model_copy(update={"brief": ""})
    card = _chatgpt(app, "tools/call", {"name": "find_wi_expert", "arguments": {"question": " my dog ate grapes "}},
                    id_=4, token=access).json()["result"]["_meta"][widgets.CARD_KEY]
    assert card["intro"] == "my dog ate grapes"                                 # no summary: their question


def test_introduce_me_opens_the_chat_and_only_the_card_sees_the_link(app, world):
    access, _ = tokens.issue("access", USER, "client-1", ["wi"])
    result = _chatgpt(app, "tools/call", {"name": "introduce_me", "arguments": {
        "expert_id": str(MEERA.expert_id), "intro": "  My dog ate grapes.\n What now? "}}, id_=3, token=access).json()["result"]
    path, payload, tool, who = world["calls"][-1]
    assert (path, tool, who) == ("open-chat", "introduce_me", USER)
    assert payload == {"expert_id": MEERA.expert_id, "intro": "My dog ate grapes. What now?"}
    assert result["_meta"][widgets.CARD_KEY] == {"found": True, "introduced": True,
                                                 "chat_link": "https://beta.getwi.app/c/SIGNED-LINK"}
    assert "SIGNED-LINK" not in json.dumps(result["content"]) + json.dumps(result["structuredContent"])


@pytest.mark.parametrize(("expert_id", "intro", "refuse", "says"), [
    ("not-an-id", "hi", None, "isn't an expert from Wi's card"),
    (str(MEERA.expert_id), "   ", None, "Write the introduction first"),
    (str(MEERA.expert_id), "hi", "own_expert", "your own expert profile"),
    (str(MEERA.expert_id), "hi", "gate_down", "couldn't start the chat"),
])
def test_introduce_me_says_why_it_could_not(app, world, expert_id, intro, refuse, says):
    world["refuse"] = refuse
    access, _ = tokens.issue("access", USER, "client-1", ["wi"])
    result = _chatgpt(app, "tools/call", {"name": "introduce_me", "arguments": {
        "expert_id": expert_id, "intro": intro}}, id_=3, token=access).json()["result"]
    assert result["isError"] is True and says in result["content"][0]["text"]


def test_the_card_has_one_button_that_opens_the_profile():
    """Owner, 2026-12-30: no Introduce me + Profile, one "Chat with {first name}" to their Wi page."""
    page = widgets.expert_html("https://beta.getwi.app")
    assert "'Chat with ' + first" in page and "Wi.openLink(r.link || r.profile_link)" in page
    assert "callTool('introduce_me'" not in page and "'Profile'" not in page and "Book a consultation" not in page
    assert "Open chat with" in page                       # introduce_me asked for in words still shows the chat


def test_the_cards_have_no_border_and_the_reason_has_its_own_label():
    # Owner, 2026-12-30: "no border line require, have proper text, dont congested text".
    from wi_web_service.connectors.claude_mcp import widgets

    assert widgets.resource_meta("https://beta.getwi.app")["ui"]["prefersBorder"] is False
    script = widgets._EXPERT_SCRIPT  # noqa: SLF001
    assert "el('p', 'label', 'Why for you')" in script and "'Why for you: '" not in script


def test_the_wi_card_offers_build_my_profile_with_the_prompt():
    # Owner, 2026-12-30: give users a prompt that gets their assistant to write a detailed
    # profile, which they check and then publish.
    page = widgets._MENU_PAGE  # noqa: SLF001
    assert "Build my Wi profile" in page and "__PROFILE_PROMPT__" not in page
    assert json.dumps(widgets.PROFILE_PROMPT) in page
    prompt = widgets.PROFILE_PROMPT
    for part in ("Work:", "Goals:", "How I like to be helped", "only after I say yes", "passwords"):
        assert part in prompt
    text = server.INSTRUCTIONS
    assert "Build my Wi profile" in text and "publish_my_wi_profile only after they say yes" in text


# --- the connector on both of Wi's domains (owner, 2026-12-30: "askwi.ai mcp server should be also there") ---

def test_the_connector_answers_on_beta_and_askwi(world, monkeypatch):
    from starlette.applications import Starlette

    from wi_web_service.connectors.claude_mcp import site

    monkeypatch.setattr(get_settings().mcp, "public_url", "https://beta.getwi.app")
    assert site.all_public_urls() == ["https://beta.getwi.app", "https://askwi.ai"]
    web = Starlette()
    for url in site.all_public_urls():
        _, asgi = server.build_app(url)
        web.router.routes.insert(0, server.ConnectorPaths(urlsplit(url).hostname, asgi, url))
    with TestClient(web) as client:
        for url in site.all_public_urls():
            host = urlsplit(url).hostname
            meta = client.get("/.well-known/oauth-authorization-server", headers={"host": host}).json()
            assert meta["issuer"].rstrip("/") == url and meta["authorization_endpoint"] == f"{url}/authorize"
            resource = client.get("/.well-known/oauth-protected-resource/chatgpt/mcp", headers={"host": host}).json()
            assert resource["resource"] == f"{url}/chatgpt/mcp" and resource["authorization_servers"] == [url]
            reply = client.post("/chatgpt/mcp", headers={"host": host, "Accept": "application/json, text/event-stream"},
                                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
            assert reply.status_code == 401 and f'{url}/.well-known/oauth-protected-resource/chatgpt/mcp' in \
                reply.headers["www-authenticate"]
    # A token works only on the domain that gave it out.
    with site.serving("https://askwi.ai"):
        askwi_token, _ = tokens.issue("access", USER, "c", ["wi"])
        assert tokens.read(askwi_token, "access") is not None
    with site.serving("https://beta.getwi.app"):
        assert tokens.read(askwi_token, "access") is None


def test_a_dev_address_gets_no_extra_domains(world):
    from wi_web_service.connectors.claude_mcp import site

    assert site.all_public_urls() == ["https://mcp.getwi.app"]


GEMINI_CALLBACK = "https://oauth-redirect.googleusercontent.com/r/user_bound_custom-mcp-1234567890-askwi_ai"


def test_gemini_can_connect_and_the_pages_say_gemini(app):
    # Owner, 2026-12-30: "do for gemini also". Gemini's per-person callback registers; other
    # Google relays don't.
    from wi_web_service.connectors.claude_mcp import provider
    from wi_web_service.connectors.claude_mcp.server import source_of

    assert provider.redirect_allowed(GEMINI_CALLBACK)
    assert not provider.redirect_allowed("https://oauth-redirect.googleusercontent.com/r/some-actions-project")
    assert not provider.redirect_allowed(GEMINI_CALLBACK + "/../x") and not provider.redirect_allowed(
        GEMINI_CALLBACK.replace("googleusercontent.com", "googleusercontent.com.evil.example"))
    registered = app.post("/register", json={"client_name": "", "redirect_uris": [GEMINI_CALLBACK],
                                             "token_endpoint_auth_method": "none",
                                             "grant_types": ["authorization_code", "refresh_token"],
                                             "response_types": ["code"]})
    assert registered.status_code == 201 and registered.json()["client_name"] == "Gemini"
    assert source_of(registered.json()["client_name"]) == "gemini"
    page = consent._allow("req-1", "Gemini", "Asha", USER).body.decode()
    assert "Connect Wi to Gemini" in page and "handled by Google" in page
    done = consent._returning(GEMINI_CALLBACK + "?code=x&state=s", allowed=True).body.decode()
    assert "Wi is connected to Gemini" in done and "Back to Gemini" in done and "@Wi" not in done
