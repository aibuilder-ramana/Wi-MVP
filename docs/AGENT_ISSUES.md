# Wi agent: issues log

Every problem we've seen with Wi (the agent, the services around it, and how we ship), from 9 Nov 2026 on: what happened, why, what we did about it, and where it stands. It's a living list: **every PR that fixes or finds an issue updates its row in the same PR.**

- **IDs never change.** Open issues are W-0xx, fixed ones W-1xx. A new issue gets the next free number. A fixed one keeps its number and moves to *Fixed*.
- **What happened:** what the user saw, in their words where we have them. Otherwise, what the PR that found it describes.
- **Status:** `Open` (not started), `In PR #n` (fix written, not live), `Fixed #n (date)` (live), `Unconfirmed` (seen once, cause not proven).

Last updated: 2026-12-11 (every row has a solution; causes not recorded at the time say so).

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
| W-013 | Website sign-in by phone code | Codes cost a message each, can go missing, and need typing | The website had only phone-code sign-in | Continue with Google (identity only); welcome page shows ChatGPT and WhatsApp | Live #293 (10 Dec) with the phone code kept until Google sign-in is on; to switch it on, add `https://beta.getwi.app/auth/google/callback` in Google Cloud Console, then `GOOGLE_SIGNIN_MODE=live` |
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

---

## How to add an issue

1. Take the next free ID (open W-0xx, fixed W-1xx).
2. Write what happened, ideally the user's exact words, the time, and the log line (`decision=`, `asked_before=`…).
3. Write the cause only once it's proven; otherwise mark it `Unconfirmed`.
4. When a PR fixes it, fill in *Solution* and move the row to *Fixed* in that same PR.
