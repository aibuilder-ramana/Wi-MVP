# Wi agent: issues log

Every problem we've seen with Wi (the agent, the services around it, and how we ship), from 9 Nov 2026 on: what happened, why, what we did about it, and where it stands. It's a living list: **every PR that fixes or finds an issue updates its row in the same PR.**

- **IDs never change.** Open issues are W-0xx, fixed ones W-1xx. A new issue gets the next free number. A fixed one keeps its number and moves to *Fixed*.
- **What happened:** what the user saw, in their words where we have them. Otherwise, what the PR that found it describes.
- **Status:** `Open` (not started), `In PR #n` (fix written, not live), `Fixed #n (date)` (live), `Unconfirmed` (seen once, cause not proven).

Last updated: 2026-12-11 (every row has a solution; causes not recorded at the time say so; similar issues clubbed in *Grouped*).

---

## Grouped: the same problem, one fix

Similar issues are clubbed here: what kept going wrong, and the fix that now covers the whole group. The rows further down keep each case's details. 69 issues since 9 Nov, in 19 groups. Groups 1-11 are wi-super-root (the agent itself); 12-19 are the services around it and how we ship.

### wi-super-root

| # | Group | Issues | What kept going wrong | What fixes it now | Still open |
|---|---|---|---|---|---|
| 1 | **A reply taken for the wrong thing** | W-101, W-020, W-021, W-010, W-114, W-023 | One model guessed whether a message answered something Wi was waiting on, and which item. A new request became an email's text ("i have a acne problem…", "i want to prepare for ias exam"); a reminder became a "yes" to the plan offer; a tap hit another item; two judges disagreed; skipped items were forgotten | Certain signals first: buttons carry their item's id, a swipe-reply goes to its item. Otherwise one judge, the reply router, says how sure it is: 90+ acts, below that Wi asks with every waiting item as a button plus [Something new]. Free text for someone else (an email's body) gets a second narrow look. A skipped item is offered back, at most twice. Every ask and answer is logged | Tune the 90 cut-off from the logs; a second independent judge (Jev) later |
| 2 | **Clarifying questions: missing, repeated or stale** | W-009, W-111, W-116 | No questions for "itchy scalp" because questions from an earlier day counted as just asked; several rounds of questions, or questions after the user had answered; a high-stakes question answered on one reading | Clarification only inside `get_answer`, one set per turn; the router alone decides whether a message answers them; symptoms ask how long / how bad / what else; high-stakes questions get a second reading | - |
| 3 | **Choices had to be typed; old buttons died** | W-104, W-105, W-103 | Options, "which one?" and the time-zone question needed typing; a button tapped later said "not open any more" | A button for every choice (a list for more than three); timed-out items are kept, and a tap reopens them; typing still works for every question | - |
| 4 | **Calendar couldn't see or do enough** | W-001, W-002, W-003, W-004, W-005, W-006, W-022, W-012 | Only future events, so a meeting that just passed was "not found"; "same people" invited nobody; guests couldn't be added; invites never emailed; raw timestamps; Gmail invitations not checked; no sign of whether you'd answered an invite; only one Google account used | `find_events` 30 days back to 60 ahead, with guests; copy people from a named meeting; add or remove guests; `sendUpdates="all"`; readable times; Gmail searched for invitations; your own reply on every invite; every connected Google account, each item says which | One Google account per Wi account, and choosing the primary (next schema batch) |
| 5 | **"No meetings" when there were some** | W-007 | Seen once; likely a lapsed Google connection; logs gone | A lapsed connection gets a reconnect prompt; every tool call is now logged (group 9) so the next case can be traced | Unconfirmed - waiting for it to happen again |
| 6 | **Messages handled out of order, twice, or lost** | W-008, W-115, W-106, W-107, W-108, W-117 | A split message got two replies; two messages ran at once; a restart mid-reply broke the chat; an apology after the answer had gone; a double "yes" could act twice; a first message was lost behind the welcome | One turn at a time per person; messages sent close together answered as one; interrupted turns repaired and recovered; drafts claimed under a row lock (exactly once); signup in plain code, then the first message answered | - |
| 7 | **Reminder times and dates read wrong** | W-102, W-118, W-119, W-120, W-121, W-122, W-123 | 7:25 at 7 PM became 7:25 AM; impossible dates moved silently; "next week monday" not understood; wrong time zone; a reschedule changed the date; the deadline flow and payment nudges misfired | A bare hour means the next time the clock reads it; impossible dates are refused and asked; one narrow model call reads times, checked in code; one time zone per user for the agent and reminders; reschedules keep the event's date | - |
| 8 | **Actions that couldn't be taken back or weren't safe** | W-109, W-125, W-127 | An email's text could plant recipients; a sent email couldn't be stopped; a wrongly saved fact couldn't be undone | Email and invite text is data, planted recipients flagged; a "yes" sends after 20 s with [Undo]; [Undo] on every new memory, each fact records its source message | - |
| 9 | **We couldn't see what happened** | W-017, W-015, W-131 | No record of which tool ran; logs seemed to vanish on deploy; errors swallowed | One `tools used` line per turn (no content); logs kept 14 days in Loki (Grafana); every broad except logs its traceback | - |
| 10 | **The agent broke on a failing part** | W-110, W-129, W-130, W-133 | Endless tool loops; no start without Neo4j; Swiggy errors corrupted the thread; slow under load | At most 10 tool rounds; starts without Neo4j; tool errors caught; async model calls | - |
| 11 | **Chats grew forever** | W-128 | Every turn kept | 30 days kept, older turns summarised, expired threads deleted | - |

### Around the agent

| # | Group | Issues | What kept going wrong | What fixes it now | Still open |
|---|---|---|---|---|---|
| 12 | **Sign-in and accounts** | W-011, W-013, W-014 | ChatGPT/Claude users without a Wi account were turned away; phone-code sign-in only; a WhatsApp user signing in with Google would get a second account | Google sign-in built (off, phone code kept); expert links will carry sign-in instead of the connector | Turn Google sign-in on; link accounts; drop the connector's sign-in (parked by the owner) |
| 13 | **Security gaps** | W-135, W-136, W-137, W-138, W-139 | Open llm-gateway routes; a cross-user leak; email bodies stored; sign-in weaknesses; inline scripts | Service token everywhere; user filters; email content never stored; CASA/ZAP fixes; strict CSP | - |
| 14 | **Model spend** | W-113, W-140 | Live evals drained production credits; no cap | $5/day cap; evals never run automatically; new model paths stubbed in tests | - |
| 15 | **Deploys that could ship the wrong code** | W-134, W-141, W-146 | Old code on a newer database; a stale commit deployed; a deploy from the old main during a merge race | Schema guard; deploy only the latest main; check the PR is MERGED before `make deploy` | - |
| 16 | **CI and tests** | W-016, W-144, W-145, W-018, W-019 | Actions blocked by billing; a flaky race test; grounding tests not in CI; the local DB and Python couldn't run everything | Local CI (ruff, mypy, bandit, pytest, gitleaks) before every merge; the test fixed; grounding tests in CI; pgvector test DB and a venv with production's versions | Fix GitHub billing (owner) |
| 17 | **Process** | W-142, W-124 | Others' PRs merged without their go-ahead; reminders moved to Cloud Tasks against the owner's wish | Only our own PRs are merged; back to Wi's own worker | - |
| 18 | **Claude connector** | W-112 | Failed in production | Library rename, no Redis, return by link | - |
| 19 | **Tools around the agent** | W-126, W-132, W-143 | Wi Expert sent a bare link; the outbox relay died on a DB blip; Grafana sign-in broke | Expert cards as a template; relay survives blips; SameSite=lax | - |

---

## Open

### Calendar

| ID | Issue | What happened | Cause | Solution | Status |
|---|---|---|---|---|---|
| W-007 | "No meetings" when Google access has probably lapsed | 9 Dec, 2:18 PM: "Upcoming meetings" → none; 7:15 PM "You're connected! ✅"; 7:32 PM the same question lists meetings | Likely the connection needed reconnecting. Logs from that time are gone (W-015). | Check the connection state in that answer path; say "reconnect Google" with the button, never "none" | Unconfirmed - a lapsed connection already gets a reconnect prompt, so a bare "none" points to an empty or different calendar; the next case will show in the `tools used` log (W-017) |

### Conversation

| ID | Issue | What happened | Cause | Solution | Status |
|---|---|---|---|---|---|

### Accounts and sign-in

| ID | Issue | What happened | Cause | Solution | Status |
|---|---|---|---|---|---|
| W-011 | The ChatGPT/Claude connector turns away new people | Someone who picks ChatGPT on the welcome page has no Wi account, and the connector's sign-in refuses them | The consent page accepts existing accounts only | Agreed: no sign-in in the connector. The expert card carries a unique link; Google sign-in happens there and links the profile | Open - needs Google sign-in on (W-013), a migration (a recommendation without a user yet) and removing sign-in from the live connector |
| W-012 | Only one Google account is ever used | A user with work and personal Gmail: Wi used whichever connection came first, in no set order | Tools took `.first()` of the connections, unordered | Done in this PR: the earliest-connected account is the primary; upcoming events, find meetings, recent and searched emails, and free slots cover every account and say which one; new emails and events take `from_account` and the draft names it; replies go from the account that got the email; changes to a meeting are made on the account that has it; "add my work gmail" is understood and Google shows its account picker. Still open: one Google account belongs to one Wi account (a database rule, next schema batch) and choosing a different primary | Partly fixed #311 (10 Dec) - the one-account-per-Wi rule waits for the schema batch |
| W-013 | Website sign-in by phone code | Codes cost a message each, can go missing, and need typing | The website had only phone-code sign-in | Continue with Google (identity only); welcome page shows ChatGPT and WhatsApp | Live #293 (10 Dec) with the phone code kept until Google sign-in is on; to switch it on, add `https://beta.getwi.app/auth/google/callback` in Google Cloud Console, then `GOOGLE_SIGNIN_MODE=live`. Web-first: with it on, visitors get 3 free messages at / (guest account), Google is the only login, and WhatsApp is added later from Channels (merging with an existing WhatsApp account) |
| W-014 | A WhatsApp-only user who signs in with Google gets a second, empty account | Expected once Google sign-in is on: someone who only ever used WhatsApp signs in with Google on the website | Nothing links that Google account to their phone yet | Combine accounts when the same person shows up both ways, after a one-tap confirm | Open - needs Google sign-in on (W-013) |

### Operations

| ID | Issue | What happened | Cause | Solution | Status |
|---|---|---|---|---|---|
| W-016 | GitHub Actions blocked by billing | Since 30 Nov every merge needs local checks and a hand deploy | Account payment issue | Fix billing; until then, local CI and `make deploy` | Open (not code) |
| W-018 | The local test database can't run all tests | Every DB test errored: `extension "vector" is not available` | `twin_chunks` (#291) needs pgvector; the local image was plain `postgres:16-alpine` | CI already runs on `pgvector/pgvector:pg16` (059245b). Locally the same image, from `mirror.gcr.io` (Docker Hub's login has expired here) | Open (local setup only) |
| W-019 | This Mac's Python can't import the newest expert-chats code | `ImportError: cannot import name 'distinct_on'` when collecting `test_retention.py` | Local SQLAlchemy is 2.0.52; production pins 2.1.9 (`requirements.lock`) | Use a venv with the locked versions (`python3 -m venv --system-site-packages`, then `pip install SQLAlchemy==2.1.9`) | Worked around: tests and mypy run in a throwaway venv with SQLAlchemy 2.1.9 (the two old mypy errors in `expert_onboarding/internal.py` were this too) |

---

## Fixed

### Calendar (shipped 9 Dec)

| ID | Issue | What happened | Cause | Solution | Fixed |
|---|---|---|---|---|---|
| W-001 | Past meetings are invisible | 9 Dec, 10:21 PM: "can you again send this invite to all people for tomorrow 8:30 … online skin care specialist" → "I couldn't find the event" | Every calendar lookup started at now (`timeMin=now`). The meeting at 9 PM had passed. | New `find_events`: by name, person or place, 30 days back to 60 ahead, each marked (past), with who was invited | Fixed #303 (9 Dec) |
| W-002 | "Send it to the same people" invites nobody | Same thread: a meeting was created with no attendees | Wi couldn't read the old meeting (W-001) and couldn't copy its people | `draft_create_event(same_people_as=…)`: code copies the people of the named meeting. If it can't tell which meeting, it says so | Fixed #303 (9 Dec) |
| W-003 | Can't add people to a meeting; asks the time again | "did you add other people." → "When should it be - which day and time?" (a second time) | `draft_update_event` couldn't change attendees, so the agent drafted a new event without a time | `draft_update_event(add_attendees, remove_attendees)`, keeping existing guests' replies; the prompt forbids a new event for this | Fixed #303 (9 Dec) |
| W-004 | Invites not sent | Meetings with people were created without anyone getting an email | `events.insert` / `patch` didn't pass `sendUpdates`, so Google sends nothing | `sendUpdates="all"`; drafts say "inviting X (they get an email invite)" | Fixed #303 (9 Dec) |
| W-005 | Raw machine timestamps in replies | "Added to your calendar: …, 2026-12-10T08:30:00+05:30 to 2026-12-10T09:00:00+05:30." | ISO strings printed as they are | `when_text`: "Thu 10 Dec, 8:30-9:00 AM" in every calendar reply | Fixed #303 (9 Dec) |
| W-006 | "Check the meetings from Gmail" doesn't look in Gmail | 9 Dec, 2:18 PM: → "There are no upcoming meetings on your Google Calendar either" | The agent re-read the calendar only | Prompt: for meetings "in my Gmail", also `search_emails` for the invitation | Fixed #303 (9 Dec) |

### Conversation and replies

| ID | Issue | What happened | Cause | Solution | Fixed |
|---|---|---|---|---|---|
| W-008 | A message split in two gets two replies | 9 Dec, 10:21 PM: "…8:30 meet this online skin care specialist" + "ist time." (7 s apart) → two near-identical replies | Each WhatsApp message was its own turn | Messages sent close together are answered as one (a turn starts after a 1.5 s pause, at most 6 s); messages that arrive while Wi is answering are taken together by the next turn; a message that came in before the previous reply went out is marked as its follow-up, and the agent answers only what it adds (`whatsapp/inbox.py`) | Fixed #306 (9 Dec) |
| W-009 | Clarifying questions skipped because of old questions | 9 Dec: "I have a itchy scalp. is it something to be concerned?" → no questions (log: `asked_before=true asked=0 assumed=0`) | The clarify step looked back 3 turns with no time limit; questions from an earlier day counted as just asked. It also listed nothing missing for a symptom. | Only questions from the last 2 hours count; for a symptom, how long / how bad / what else are facts to ask | Fixed #301 (9 Dec) |
| W-010 | Two separate checks decide "is this a reply to Wi's questions?" | W-009: the router said `decision="new"`, the clarify step overruled it | The router (#277) and the clarify step's own model (`answers_wis_questions`) each judged it | With open items on (production), the clarify step ignores its model's judgement: only the router decides, and an answer reaches it as `answered` | Fixed #308 (10 Dec) |
| W-017 | Tool calls aren't logged | For W-001 to W-003 the log shows routing, not which calendar tool ran | Only routing, clarify and criticality decisions were logged | One `tools used` line per turn: each tool, its result kind (connect prompt, draft, questions…), result size and failure - never content (`graph.log_tools_used`) | Fixed #309 (10 Dec) |
| W-015 | Logs seemed to disappear on every deploy | W-007 and W-009 couldn't be traced back from `railway logs` | `railway logs` shows one deployment only; every service also sends its logs to Loki, kept 14 days, which wasn't used | Search older logs in Grafana (Explore → Loki, `{service_name="wi-super-root"}`), not `railway logs`. Reading Loki from Claude Code needs the owner's OK each time | Not a defect - live since #142 (20 Nov) |
| W-020 | A question for Wi went into an email as its text | 10 Dec, 1:16 AM: "What should the email say?" → "i have a acne problem what should i do with that." → "Draft ready - … Body: I have an acne problem. What should I do about it?" - the health question was never answered | The reply router (one long prompt for every kind of waiting item) read it as the email's text; its "check" decision for exactly this case didn't fire, as with "i want to prepare for ias exam" earlier | A second, narrow model call whenever an answer would fill free text (an email's text): content → the email as before; a question or request for Wi → answered as a new message, the email keeps waiting; either → "Is this for the email, or something new?" with buttons. Any failure keeps the router's reading (`agent/reply/second_look.py`) | Fixed #314 (10 Dec) |
| W-021 | Wi acted on its best guess of which waiting item a reply was for, and stopped seeing items after they timed out | Same night as W-020: one router read every reply and acted on its pick, even when two readings fitted; a "yes" or an answer typed after an item's 15-30 minutes was never matched to it | One model call, no measure of how sure it was; items left the router's list the moment they timed out | The router says how sure it is (0-100). 90 or more: acted on. Less, or "which one?", or answer-vs-new, or an item that timed out: Wi asks - every waiting item as a button (a list when more than two) and [Something new]; the pick is read again with only that item. Every unanswered item is a candidate, however old (until retention deletes it). A swipe-reply to an item's message goes straight to that item (its WhatsApp id is saved when sent). Each ask and its answer are logged (reason, sure, whether the router's first guess was right) (`agent/reply/handle.py`, `router.py`, `waiting/store.py`) | Fixed #319 (11 Dec) |
| W-022 | Wi couldn't tell which invites you hadn't answered | 10 Dec: asked whether an invite Wi can see but the user hasn't accepted shows up - it did, but nothing said it was still unanswered (or declined) | Event lines carried title, time and guests, not the user's own reply (`attendees[self].responseStatus`) | Every listed invite from someone else now says who it's from and the user's answer: "you haven't replied yet", "you declined", "you said maybe" or "you accepted" (`calendar_tool.own_reply`) | Fixed #320 (11 Dec) |
| W-023 | A waiting item the user moved past was silently left open | A draft or question waited; the user asked something else; nothing ever came back to it (only parked questions were offered back, once) | The offer to finish covered parked questions only | When the user sends something new while items wait (or taps [Something new]), the newest one is offered back after the answer - "Email to Ravi is still waiting for your answer - want to finish it?" [Finish it] [Drop it] - at most twice per item, only when the reply asked nothing itself. [Finish it] on a draft shows it again with its buttons (`waiting/open_items.mark_skipped`, `resume_offer`) | Fixed #321 (11 Dec) |
| W-101 | A new request taken as the answer to a waiting question | "reminde me on 7:25 ist to call mom" after the IAS plan offer → the IAS answer came again; "i want to prepare for ias exam" became an email's body | The reply router read new messages as answers to whatever was waiting | A per-answer `words` check; unclear → "Can't tell?" with [For that] [Something new] buttons | #277 (7 Dec) |
| W-103 | Old buttons stopped working | Tapping a button later → "That question isn't open any more - just ask me again" | Timed-out waiting items were deleted | Kept inactive, not deleted; a tap still answers them (and reopens them) | #278 (7 Dec) |
| W-104 | Choices had to be typed | Clarify options, missing details and "which one?" needed typing | No buttons on those questions | Buttons wherever Wi asks a choice (max 3, ≤20 characters) | #279 (7 Dec) |
| W-106 | A restart mid-reply broke the chat or lost the answer | A deploy during a turn left the thread broken | The interrupted turn wasn't recoverable | Thread repair plus a recovery sweep; Railway drains for 200 s | #184 (29 Nov) |
| W-107 | An apology for an answer already sent | Wi apologised for a failure after its answer had reached the user | The error path didn't know the reply had gone | It checks whether the reply was sent first | #185 (29 Nov) |
| W-108 | The same action could happen twice | A double "yes" or a re-sent webhook | No lock when carrying out a draft | Drafts claimed under a row lock; turns locked across processes | #265 (6 Dec) |
| W-110 | Endless tool loops | A turn kept calling tools | No cap | At most 10 tool rounds, then Wi's own message | #239 (5 Dec) |
| W-111 | Several rounds of clarifying questions, or asking after the user answered | Questions asked again after an answer | Clarify ran in several places | Clarification only inside `get_answer`; one set per turn; only a real answer ends the asking | #207, #209, #210 (4 Dec) |
| W-114 | A tap answered a different waiting item; interrupted questions were left hanging | Tapping a button on one question acted on another | Taps didn't carry their item's id | Taps carry their item's id; [Finish it] [Drop it] for parked questions | #219, #220 (4 Dec) |
| W-115 | Two messages from one person handled at the same time | Messages close together ran as parallel turns | No per-person ordering | One turn at a time per person, a "still working" note, a time limit | #170 (26 Nov) |
| W-116 | Ambiguous high-stakes questions answered on a guess | "is 5 mg enough for her?" could be read several ways | One reading of the question | A second reading for high-stakes questions, adding the facts the readings disagree on | #275 (7 Dec) |
| W-117 | A new number's first message got only the welcome | "remind me to call mom at 6" as a first message was lost behind the welcome | Signup ran a separate one-tool agent | Signup in plain code; the first message is then answered normally | #253 (6 Dec) |

### Reminders and time

| ID | Issue | What happened | Cause | Solution | Fixed |
|---|---|---|---|---|---|
| W-102 | An evening time set for the next morning | "remind me on 7:25" at 7 PM → 7:25 AM tomorrow | A bare hour defaulted to AM | A bare hour means the next time the clock reads it (late-night hours excepted) | #277 (7 Dec) |
| W-105 | The time-zone question had no buttons | "What time zone are you in?" for a +1 number | Nothing offered | The phone country's main zones as buttons, with the time there now | #280 (7 Dec) |
| W-118 | Impossible dates silently moved | A date like 31 Feb was quietly changed to another day | The time grammar rolled it over | Refused and asked instead | #121 (19 Nov) |
| W-119 | Named days not understood | "next week monday", "by Friday" | The grammar didn't know them | Read; later replaced by one narrow model call with code checks (no regexes) | #58 (10 Nov), #257 (6 Dec) |
| W-120 | Times read in the wrong time zone | The agent read times in UTC; reminders and the agent could disagree on the zone | Several zone sources | One zone per user (`users.timezone`), user > calendar > phone; the agent and reminders use the same rule | #84, #88 (17 Nov), #259 (6 Dec) |
| W-121 | A reschedule landed on the wrong date | Moving a meeting's time changed its date | — (reported in #90) | Fixed in #90; later `new_start_time` keeps the event's own date and length | #90 (18 Nov) |
| W-122 | The deadline question flow was broken | Answers, timing, stale emails, time zone and date all misbehaved | Several bugs in one flow | Fixed together | #53 (9 Nov) |
| W-123 | False payment alarms | Nudges about payments that didn't need one | Not recorded in #55 | Only failed, overdue and due-today payments, with fewer false alarms | #55 (9 Nov) |
| W-124 | Reminders moved to Google Cloud Tasks, which the user didn't want | Reminders were fired by Google Cloud Tasks instead of Wi's own worker (#144) | A design choice the user rejected | Back to the worker polling and sending | #144 → #147 (22 Nov) |

### Calendar and email

| ID | Issue | What happened | Cause | Solution | Fixed |
|---|---|---|---|---|---|
| W-109 | An email could plant recipients into a draft | Addresses in an email ended up as recipients | Tool results were trusted | Email and invite text is data; planted recipients are flagged; changed drafts close the old one | #267 (6 Dec) |
| W-125 | A sent email couldn't be taken back | A "yes" sent immediately | No delay | A yes sends after 20 seconds, with [Undo] until then | #269 (6 Dec) |
| W-126 | Wi Expert sent a bare link | Users got a URL instead of expert cards | Not recorded in #66 | Always cards, as an approved WhatsApp template | #65, #66 (10 Nov) |

### Memory

| ID | Issue | What happened | Cause | Solution | Fixed |
|---|---|---|---|---|---|
| W-127 | A wrongly saved fact couldn't be undone easily | "I'll remember: X" with no way back | `remember` saved at once, with no way back and no record of which message it came from | [Undo] on every new memory; each fact records the message it came from | #273 (6 Dec), #281 (7 Dec) |
| W-128 | Chats grew forever | Every turn was kept | No retention | 30 days kept, older turns summarised; fully expired threads deleted; one bad thread can't stop the sweep | #154 (25 Nov), #179 (28 Nov) |

### Reliability

| ID | Issue | What happened | Cause | Solution | Fixed |
|---|---|---|---|---|---|
| W-112 | The Claude connector failed in production | The connector didn't load; sign-in redirect blocked | A folder name hid the MCP library; no Redis in production; a blocked redirect | Renamed (#214); no Redis needed (#216); return by link (#224) | 4 Dec |
| W-129 | wi-super-root wouldn't start without Neo4j | A Neo4j outage took the agent down | Startup required it | Starts anyway | #100 (18 Nov) |
| W-130 | Swiggy errors corrupted the conversation | A failing food tool broke the thread | Exceptions escaped the tool | Caught in the tools | #104, #105 (19 Nov) |
| W-131 | Errors swallowed silently | Failures left no trace | Bare `except` | Every broad except logs the traceback or says why not | #93, #96 (18 Nov) |
| W-132 | The outbox relay died on a database blip | Ingestion stopped after a short outage | No retry | Survives the blip; volume alert added | #152 (24 Nov) |
| W-133 | Model calls held threads | Slow replies under load | Sync SDK calls | Async SDK calls, shared clients, load metrics | #180 (28 Nov) |
| W-134 | Code older than the database could deploy | Risk of old code on a newer schema | No check | A schema guard refuses it; `make deploy`; CI refuses a migration since the last deploy | #76 (12 Nov), #104 (19 Nov) |

### Security and privacy

| ID | Issue | What happened | Cause | Solution | Fixed |
|---|---|---|---|---|---|
| W-135 | llm-gateway `/v1` routes open to the internet | Anyone could call the model through it | No auth on those routes | Closed; service token on all services | #110 (19 Nov) |
| W-136 | One user's topic labels could show to another | A cross-user leak in the website's topics | Missing user filter | Filtered by user | #128 (19 Nov) |
| W-137 | Email content stored | Email bodies were kept in the database | Ingestion stored them | Never stored: sent inside a Kafka event kept for 1 hour | #57 (10 Nov), #70 (12 Nov) |
| W-138 | Sign-in weaknesses found before CASA | ZAP findings; sign-out only client-side; reusable codes; 500 on too many code attempts | Found by the OWASP ZAP scan and the CASA review | ZAP fixes, server-side sign-out, Secure cookies, single-use codes and links, CSRF check, token redaction | #113, #133, #134 (19 Nov), #148 (22 Nov), #157 (25 Nov) |
| W-139 | Scripts could run inline on the website | CSP allowed `unsafe-inline` | The website's Content-Security-Policy allowed `unsafe-inline` scripts | Strict script CSP with nonces | #75 (12 Nov) |

### Cost and operations

| ID | Issue | What happened | Cause | Solution | Fixed |
|---|---|---|---|---|---|
| W-113 | Production OpenAI credits drained | Live evals during PR work used up the credits (4 Dec) | Evals ran against the production key | Evals are never run automatically; the budget stays at $5 a day; every new model path is stubbed in tests | 4 Dec |
| W-140 | No cap on model spend | Spend could run away | No limit | $5 a day cap in llm_gateway | #63 (10 Nov) |
| W-141 | CI deployed a commit main had moved past; CI red on a library release | A stale deploy; opentelemetry 1.46 broke CI | The deploy job didn't check whether main had moved on; CI installed the newest opentelemetry release, which broke the build | Deploy only the latest main; test production's exact versions | #227, #231, #232 (4–5 Dec) |
| W-142 | Other people's PRs merged without their go-ahead | #146, #173 and #78 were merged | Process | Reverted; only GouravSingal-code's PRs are merged by us | #233 (5 Dec) |
| W-143 | Grafana Google sign-in broke | Couldn't sign in to Grafana | Cookie SameSite setting | SameSite=lax | #153 (24 Nov) |
| W-144 | A flaky test in the yes/no race check | `test_a_yes_and_a_no_at_once_do_one_of_them` failed now and then | The assertion depended on which of two parallel answers finished first | The test accepts either valid outcome (`ALREADY_SETTLED` or the one that won) | #274 (7 Dec) |
| W-145 | Grounding tests had gone stale and weren't run in CI | The wi_rag answer grounding tests failed locally and nobody saw it | Their folder wasn't in CI's test list; fakes no longer matched the code | Fakes updated (`user_id`, the default client), and `wi_consumers/wi_rag/answer/tests` added to CI | #276 (7 Dec) |
| W-146 | A deploy ran from the old main during a migration | P11, 7 Dec: GitHub refused the merge ("base branch was modified"), the deploy built the previous main, and wi-super-root refused to start for about two minutes - the old deployment kept serving | The merge and the deploy were chained; the deploy didn't check the merge had landed | The schema guard did its job (old code never ran on the new database). Since then: check the PR state is MERGED and `git log` shows it before `make deploy` | 7 Dec (process) |
| W-147 | Connect prompts went to WhatsApp from a web chat | Owner, 15 Dec: asking a career question on the website sent "connect LinkedIn" as a WhatsApp template; Google's connect button did the same | `send_linkedin_connect_prompt` and `send_connect_prompt` always sent on WhatsApp, whatever channel the turn was on | On a web turn (`threads.on_web()`) nothing is sent on WhatsApp: the link is the web reply, in the chat where the user asked | fix/web-connect-prompts (15 Dec) |
| W-148 | "... is still waiting for your answer - want to finish it?" [Finish it] [Drop it] after answers | Owner, 15 Dec: "Plan: I need carrier couch is still waiting for your answer" shown under an unrelated answer; "don't show this" | After an answer that asked nothing, `open_items.resume_offer` appended the newest parked or skipped item | Removed the offer (resume_offer, mark_skipped, MAX_OFFERS): waiting items stay on the waiting list (website's Waiting on you) until answered, dropped or expired | fix/no-waiting-offer (15 Dec) |
| W-149 | The web chat showed the WhatsApp connect link (token in the URL) for Google | Owner, 15 Dec: "You haven't connected your Google account yet - connect here: https://…/connect/whatsapp#…" in the web chat; "show the button, not a link" | On the website no WhatsApp button is sent (W-147), so the plain-text fallback with the WhatsApp token link became the web reply | On a web turn, `not_connected_message` and `connect_account` reply with a Connect Google button (`url`: the site's own /connect/google); buttons may carry a `url` the website opens. WhatsApp unchanged | fix/web-connect-google-button (15 Dec) |
| W-150 | An email was drafted and "sent" with no Google account connected | Owner, 16 Dec: "Sending to … in 20 seconds" while Connectors showed no Google account | `make_draft` and `draft_create_event` drafted without checking for a Google connection; only the send failed | `connections.google.connect_first`: with no active Google account, an email or a new event is the Connect Google prompt, never a draft | fix/guest-chat-appends (16 Dec) |
| W-151 | A failed queued email told the user again every minute | Same case: the send returned the connect prompt but left the email waiting | `undo_send.send_due` left a not-sent email PENDING, so the minute sweep sent it (and its message) again until it expired | A send that doesn't go is cancelled (`payload.failed`) and the user is told once | fix/guest-chat-appends (16 Dec) |
| W-152 | "send now" got "Sorry, I didn't get that" right after an email request | Owner, 16 Dec: "send gmail to …" (connect prompt), then "send now" | The reply router read it as rubbish and `reply/handle.py` answered in code, so the agent (which has the conversation) never saw it | Rubbish goes to the agent with the conversation; only thanks/ok are answered in code | fix/web-replay-and-rubbish (16 Dec) |
| W-153 | After connecting Google on the website, the request waiting for it didn't run | Same case: connected Google from the web chat, nothing happened | The replay after Google connects (`internal_api.google_connected`) only looked at and answered the WhatsApp conversation | Back from Google the web chat opens with ?connected=google and runs the request that was waiting in that chat (`/internal/web/replay`, same rule: only a turn that ended in the connect prompt) | fix/web-replay-and-rubbish (16 Dec) |
| W-154 | A pasted LinkedIn link became the body of an old waiting email | Owner, 18 Dec (web): "help me switch to technical program manager", then pasted their LinkedIn link while an older "What should the email say?" waited; Wi asked "your answer, or something new?", the user sent the link again, and it went into the email | The second look (`reply/second_look.py`) didn't know a bare link is shared with Wi, not text to send; a resend after the check was read as [For the email] | The second look: a reply that is only a link is "request" unless Wi asked for a link; `handle._check_answer`: the same words sent again after the check mean [Something new] (eval cases in `evals_second_look.py`) | fix/reply-router-new-vs-answer (18 Dec) |
| W-155 | A career question got only "connect your LinkedIn", no help | Same case: "I want to switch to technical program manager, can you help?" -> "Please connect your LinkedIn profile by sharing the URL" | `career_context` with nothing on file sent the connect prompt as the whole reply (by design since 5 Nov) | `career_context` with nothing on file tells the agent to answer now and offer LinkedIn in one closing line; the system prompt says the same; pasting the link still replays a tailored answer | fix/reply-router-new-vs-answer (18 Dec) |
| W-156 | Past web conversations couldn't be seen, and a new topic ran on in the old conversation | Owner, 29 Dec (web, screenshot of "What should my child major in?" answered with a nature-journaling plan): "we are not able to see the past conversations, we are not able to see when conversation diverge to some other topic" | Since 15 Dec (a1e9d41d) the website had one chat for everything: the menu listed none, the page always opened the latest chat, and every topic went into one thread, so the chat's name and Wi's recent turns were about something else. (The wrong answer itself was fixed by #473 on 21 Dec; the screenshot was from before it.) | Reverted the same day at the owner's word ("single conversation should continue ... no button for new conversation ... whatsapp and web independent"): the website keeps one conversation that continues; Wi's answer is built from that conversation (summary of older turns + the last 10) and all four memory types (soul, identity, preferences, memories). No topic split, no conversation list, no New conversation. Kept: Wi's questions asked above the message box. Also fixed: a question Wi asked on WhatsApp could be answered from the website and vice versa; each waiting item now records its channel (`waiting/store.py`) and is answered only there (older items: both) | fix/web-one-conversation (29 Dec) |
| W-157 | A career question got no clarifying questions, research or expert | Owner, 29 Dec (web): "i am looking to switch my career" was answered at once with generic steps; "why it didnot ask me questions?" | Logs: after Something new, the agent called `career_context` and answered itself - the prompt said "answer the question anyway" - so get_answer (clarification, research, expert) never ran | `career_context` first, then `get_answer` with it in details (prompt + tool text). And when Wi asks nothing because it already knows them, the answer opens by saying what it knew (clarify `from_profile`, owner: "make user feel like we know about you"). Eval `career_question_goes_through_get_answer` | fix/career-through-answer (29 Dec) |
| W-158 | Only the LinkedIn headline reached most answers | Owner, 29 Dec: "every question read your background - without it how will we define personalized answers"; "we have not asked clarification questions, tell me that" | Every message had location, time zone, the LinkedIn headline, preferences and matching memories; the rest of LinkedIn waited for a career question, and the approved "about me" for "what do you know about me" | `user_attributes.background` (LinkedIn work/education/skills/summary + approved "about me", short, no name) in the agent prompt and the helpers every message, never in `profile` (web search). When nothing is asked (not a plain fact, not right after their answers), the answer opens saying so: what Wi knew and used, what it assumed. Eval `no_questions_says_what_wi_knew` | fix/career-through-answer (29 Dec) |
| W-159 | The expert card had its own, lower score line | Owner, 29 Dec: "expert card + deep research should go hand in hand, dont have a separate score for expert card" | Since 19 Dec the card showed at score >= EXPERT_CARD_THRESHOLD (0.45, not set in prod) without research; research needed RESEARCH_THRESHOLD (0.60 in prod) | One line: the card shows exactly when Wi researches (score >= RESEARCH_THRESHOLD, a plan, or a possible emergency). EXPERT_CARD_THRESHOLD and gate.expert_follows removed | fix/expert-card-with-research (29 Dec) |
| W-160 | At most 3 clarifying questions, even for a goal | Owner, 29 Dec: "for clarification questions, add a count of max 10" (chose: big asks only) | A goal or a plan got at most 3 questions; the model could list at most 6 missing facts | Up to 10 whatever the size (owner, same day: "max 10, don't limit it to simple question, plan or goal"; a plain fact asks nothing); still only facts that flip the answer with a wrong guess costing at least medium (ASK_FROM). The model may list 12 missing facts; output cap 1800 tokens. Eval `a_goal_can_get_up_to_ten_questions` | feat/clarify-up-to-10 + feat/clarify-ten-for-all (29 Dec) |
| W-161 | Clarifying options cut off; one pick only; "quick question" header | Owner, 29 Dec: "options are truncated (why is that)", "user can select multiple options", "tell me a little more instead of quick question" | Options were cut at 20 characters (WhatsApp's button limit) everywhere, "Mentorship opportuni"; the web panel took one pick and said "A quick question" | Options kept whole up to 40 characters (cut at a word), only WhatsApp button titles shortened; web panel: pick any number plus your own words, sent as "a, b"; header "Tell me a little more" | feat/clarify-panel-multi-full-options (29 Dec) |

---

## How to add an issue

1. Take the next free ID (open W-0xx, fixed W-1xx).
2. Write what happened, ideally the user's exact words, the time, and the log line (`decision=`, `asked_before=`…).
3. Write the cause only once it's proven; otherwise mark it `Unconfirmed`.
4. When a PR fixes it, fill in *Solution* and move the row to *Fixed* in that same PR.
5. Add its ID to the matching group in *Grouped* (or a new group), and update that group's fix.
