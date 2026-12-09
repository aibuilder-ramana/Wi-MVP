# Wi agent: issues log

Every problem we've seen with the Wi agent, what the user saw, why it happened, and where it stands. It's a living list: **every PR that fixes or finds an issue updates its row in the same PR.**

- **IDs never change.** A new issue gets the next number. A fixed one moves to *Fixed*, with its PR and date.
- **Example:** what the user actually saw, in their words where we have them.
- **Status:** `Open` (not started), `In PR #n` (fix written, not live), `Fixed #n (date)` (live in production), `Unconfirmed` (seen once, cause not proven).

Last updated: 2026-12-09.

---

## Open

### Calendar

| ID | Issue | Example | Cause | Status |
|---|---|---|---|---|
| W-001 | Past meetings are invisible | 9 Dec, 10:21 PM: "can you again send this invite to all people for tomorrow 8:30 … online skin care specialist" → "I couldn't find the event" | Every calendar lookup searches only from now onward (`timeMin=now` in `calendar_tool.py`). The meeting was at 9 PM and had passed. There is no tool for past meetings. | Open |
| W-002 | "Send the invite to the same people" creates a meeting with nobody | The same thread: Wi created "Meeting with Online Skin Care Specialist" with no attendees | Wi couldn't read the old meeting (W-001), so it didn't know who was invited. It can't copy attendees from a meeting. | Open |
| W-003 | Can't add people to an existing meeting; asks the time again instead | "did you add other people." → "When should it be - which day and time?" (asked a second time) | `draft_update_event` changes title, time and place only, not attendees. The agent fell back to creating a new meeting without a time, and the create tool asked for it again. | Open |
| W-004 | A meeting meant to invite people was added silently as a private hold | "Added to your calendar: Meeting with Online Skin Care Specialist…": no Yes/No, no invites | A meeting with no attendees is added at once with [Undo] (#272). Because of W-002 it had no attendees, so the user's intent to invite was lost. | Open |
| W-005 | Raw machine timestamps in replies | "Added to your calendar: …, 2026-12-10T08:30:00+05:30 to 2026-12-10T09:00:00+05:30." | The confirmation prints the ISO strings instead of "Thu 10 Dec, 8:30–9:00 AM". | Open |
| W-006 | "Check the meetings from Gmail" doesn't look in Gmail | 9 Dec, 2:18 PM: "Check the meetings from gmail" → "There are no upcoming meetings on your Google Calendar either" | The agent re-read the calendar. It never searched Gmail for invitation emails. | Open |
| W-007 | "No meetings" when Google access has probably lapsed | 9 Dec, 2:18 PM: "Upcoming meetings" → "There are no upcoming meetings"; 7:15 PM "You're connected! ✅"; 7:32 PM the same question lists meetings | Likely the connection needed reconnecting, and Wi said "none" instead of "reconnect Google". The logs from that time are gone (they reset on each deploy), so this isn't proven. | Unconfirmed |

### Conversation

| ID | Issue | Example | Cause | Status |
|---|---|---|---|---|
| W-008 | A message split in two gets two replies | 9 Dec, 10:21 PM: "…8:30 meet this online skin care specialist" + "ist time." (7 s apart) → two near-identical "couldn't find the event" replies | Each WhatsApp message is its own turn. Quick follow-ups aren't merged. | Open |
| W-009 | Clarifying questions skipped because of old questions | 9 Dec: "I have a itchy scalp. is it something to be concerned?" → no questions (log: `asked_before=true asked=0 assumed=0`) | The clarify step looked back 3 turns with no time limit. Questions from an earlier day counted as just asked, and the model took the new message as their answer. It also listed nothing missing for a symptom. | In PR #301 (2-hour limit, symptom rule) |
| W-010 | Two separate checks decide "is this a reply to Wi's questions?" | W-009: the reply router said `decision="new"`, but the clarify step overruled it | The router (#277) and the clarify step each judge it, and they can disagree. Planned: the clarify step trusts the router. | Open |

### Accounts and sign-in

| ID | Issue | Example | Cause | Status |
|---|---|---|---|---|
| W-011 | The ChatGPT/Claude connector turns away new people | Someone who picks ChatGPT on the welcome page has no Wi account yet, so the connector's sign-in refuses them | The connector's consent page accepts existing accounts only. Agreed: the connector gets no sign-in, and Google sign-in happens on the expert link. | Open |
| W-012 | Only one Google account is ever used | A user with work and personal Gmail: Wi reads and sends from whichever connection comes up first | Gmail and Calendar tools use `.first()` on the user's connections (`agent/connections/google.py`). | Open |
| W-013 | Website sign-in by phone code | Codes are a paid message each, can go missing, and need typing | Replaced by Continue with Google. | In PR #293 (needs the redirect URI in Google Cloud and `GOOGLE_SIGNIN_MODE=live`) |
| W-014 | Google sign-in by someone who only used WhatsApp creates a second, empty account | A WhatsApp user who never connected Google signs in on the website | Nothing links that Google account to their phone yet. Planned: combine accounts when the same person shows up both ways. | Open (follows W-013) |

### Operations

| ID | Issue | Example | Cause | Status |
|---|---|---|---|---|
| W-015 | Logs disappear on every deploy | W-007 and W-009 couldn't be traced back | Railway keeps a deployment's logs only. The Grafana/Loki stack is built (#137–#141) but waits for a go-ahead. | Open |
| W-016 | GitHub Actions blocked by billing | Since 30 Nov: every merge needs local checks and a hand deploy (`make deploy`) | Account payment issue. | Open (not code) |
| W-017 | Tool calls aren't logged | For W-001 to W-003 the log shows the routing, not which calendar tool ran with what | Only routing, clarify and criticality decisions are logged per turn. | Open |

---

## Fixed

| ID | Issue | Example | Cause | Fixed |
|---|---|---|---|---|
| W-101 | A new request taken as the answer to a waiting question | "reminde me on 7:25 ist to call mom" after the IAS plan offer → the IAS answer came again; "i want to prepare for ias exam" taken as the body of a pending email | The reply router read the new message as an answer to whatever was waiting | #277 (7 Dec): new, or Wi asks "Can't tell?" with buttons |
| W-102 | A bare evening time set for the next morning | "remind me on 7:25" at 7 PM → 7:25 AM tomorrow | A bare hour defaulted to AM | #277 (7 Dec): the next time the clock reads it |
| W-103 | Old buttons stopped working | Tapping a button after a while → "That question isn't open any more - just ask me again" | Timed-out waiting items were deleted | #278 (7 Dec): kept inactive, taps still answer them |
| W-104 | Choices asked as typed text | Clarify options, missing details and "which one?" needed typing | No buttons on those questions | #279 (7 Dec) |
| W-105 | The time-zone question had no buttons | "What time zone are you in?" for a +1 number | Nothing offered | #280 (7 Dec): the country's main zones as buttons |
| W-106 | A restart mid-reply broke the chat or lost the answer | A deploy during a turn left the thread broken | The turn wasn't recoverable | #184 (29 Nov) |
| W-107 | An apology for an answer that had already gone out | Wi apologised for a failure after its answer had reached the user | The error path didn't know the reply was already sent | #185 (29 Nov) |
| W-108 | The same action could happen twice | A double "yes" or a re-sent webhook | No lock around carrying out a draft | #265 (6 Dec) |
| W-109 | An email could plant recipients into a draft | Addresses inside an email ended up as draft recipients | Tool results were trusted | #267 (6 Dec) |
| W-110 | Endless tool loops | A turn kept calling tools | No cap | #239 (5 Dec): at most 10 rounds |
| W-111 | Several clarifying rounds in one turn, and asking after the user had answered | Questions asked again after an answer | Clarify ran in several places | #207, #209, #210 (4 Dec) |
| W-112 | Claude connector failed in production | Connector didn't load; sign-in redirect blocked | MCP library hidden by a folder name (#214); no Redis in production (#216); blocked redirect (#224) | 4 Dec |
| W-113 | Production OpenAI credits drained | Live evals run during PR work used up the credits | Evals ran against the production key | 4 Dec: evals are never run automatically, and the daily budget stays at $5 |
| W-114 | A button tap answered an older waiting item instead of its own; interrupted questions were left hanging | Tapping a button on one question acted on a different waiting item | Taps didn't carry their item's id; parked questions had no way back | #219, #220 (4 Dec): taps carry their item's id; [Finish it] [Drop it] |

---

## How to add an issue

1. Take the next ID (open issues W-0xx, fixed W-1xx).
2. Fill in what the user saw, ideally their exact words, the time, and the log line (`decision=`, `asked_before=`…).
3. Write the cause only once it's proven; otherwise mark it `Unconfirmed`.
4. When a PR fixes it, move the row to *Fixed* in that same PR.
