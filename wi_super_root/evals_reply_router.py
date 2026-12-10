"""Evals for the reply router (agent/reply/router.py) against the real fast
model: what a typed message does to what is waiting. NOT run in CI or on
PRs (no live evals - see the memory note); run by hand when the router's
prompt or model changes:

    python3 -m wi_super_root.evals_reply_router

Each case is the waiting items (built from real waiting rows with
waiting/store.as_items, so the router sees exactly what it sees live), the
last turns and the message - no database, no test account. A case passes
when the decision, the item(s) and the answer code(s) match; for answers to
questions, the complete request must contain the given words; for an
answer with a new request in it, `rest` must contain them. The ack reply's
wording is the model's own, so only "ack" is checked.

Groups: yes/no in any wording; choices; suggestions from email; clarifying
questions; the plan offer; a tool's missing details; thanks / greetings;
rubbish; changing a draft; how sure it is (`sure`: below SURE_ENOUGH Wi
asks with every item as a button - a case with `asks` checks which side
of it the router lands); items that timed out; several items waiting (which one?, the most
recent question wins, parked items); one message answering several items;
an answer plus a new request; nothing waiting; traps (looks like an answer,
isn't).
"""
import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_super_root.agent.memory.chat.window import Exchange
from wi_super_root.agent.reply.router import SURE_ENOUGH, Decision, decide
from wi_super_root.agent.waiting import store
from wi_super_root.agent.waiting.store import Item

USER_ID = uuid.UUID("d15247a2-f4da-468b-b3f0-a7d377653d6a")


def _item(n: int, kind: str, *, late: bool = False, **payload: Any) -> Item:
    """A waiting row as the router sees it (store.as_items); ref = f"{n:08x}".
    late: it timed out days ago, unanswered."""
    expires = datetime.now(UTC) + (timedelta(days=-3) if late else timedelta(minutes=30))
    action = PendingAgentAction(id=uuid.UUID(int=n << 96), kind=kind, payload=payload, expires_at=expires,
                                status=PendingActionStatus.PENDING)
    [item] = store.as_items([action])
    return item


# --- drafts (yes / no) -------------------------------------------------------------------
RAVI = _item(0xA1, "send_email", to="ravi@example.com", subject="Rent for December")
ASHA = _item(0xA2, "send_email", to="asha@example.com", subject="Goa trip plan")
EVENT = _item(0xA3, "create_event", summary="Dentist", start_iso="2026-12-09T15:00", end_iso="2026-12-09T15:30")
MOVE = _item(0xA4, "update_event", summary="Standup", start_iso="2026-12-08T10:00", end_iso="2026-12-08T10:30")
DELETE = _item(0xA5, "delete_event", summary="Team lunch", start_iso="2026-12-10T13:00")
RSVP = _item(0xA6, "respond_event", summary="Priya's farewell", start_iso="2026-12-11T18:00", response="accepted")
FOOD = _item(0xA7, "place_food_order", restaurant_name="Meghana Foods", to_pay="₹642")
FORGET = _item(0xA8, "forget_memory", summary="that you're vegetarian")
REPLY = _item(0xA9, "send_email", to="hr@acme.example", thread_id="t1", replying_to="HR <hr@acme.example>")
SAVED = _item(0xAC, "undo_memory", memory_ids=["m1"], summary="Vegetarian, no eggs")
ADDED = _item(0xAB, "undo_event", event_id="ev1", summary="Focus time", start_iso="2026-12-09T15:00")
QUEUED = _item(0xAA, "send_email", to="ravi@example.com", subject="Rent for December", send_at="2026-12-07T10:00:20+00:00")
# --- reminder questions -----------------------------------------------------------------
SCOPE = _item(0xB1, "nudge_cancel", awaiting_scope=True,
              question='"gym" repeats every Monday. Cancel just this one, or all future ones?')
SERIES = _item(0xB2, "nudge_modify_series", question='"standup" repeats on weekdays. Change just this one, or all future ones?')
WHICH_DAY = _item(0xB3, "nudge_pending_create", awaiting="which_day",
                  question='Which do you mean: tonight (Tue) at 1:00 AM, or Wed at 1:00 AM?', summary="set a reminder: take meds")
MONTH_END = _item(0xB4, "nudge_pending_create", awaiting="month_end",
                  question="Some months don't have a 31st. Use the last day of those months, or skip them?",
                  summary="set a reminder: pay the card")
ZONE_QUESTION = ("What time zone are you in? Right now it's Eastern 6:00 PM, Central 5:00 PM, Pacific 3:00 PM "
                 "- tap yours, or type your city.")
ZONE = _item(0xB7, "nudge_pending_create", awaiting="timezone", summary="set a reminder: call Mom",
             extra={"zones": ["America/New_York", "America/Chicago", "America/Los_Angeles"]}, question=ZONE_QUESTION)
CONFIRM = _item(0xB5, "nudge_pending_create", awaiting="confirm_time",
                question="I read that as Thu Dec 17 at 9:00 AM. Is that right?", summary="set a reminder: dentist")
DEADLINE = _item(0xB6, "nudge_deadline_suggestion",
                 question="Your electricity bill from BESCOM is due Friday. Want a reminder Thursday 9 AM?")
# --- questions Wi asked ---------------------------------------------------------------------
LLD = _item(0xC1, store.CLARIFY_KIND, request="I want to prepare for LLD",
            question="1. Which role - backend, frontend or full stack?\n2. When is the interview?")
TRIP = _item(0xC2, store.CLARIFY_KIND, request="plan a family trip in January",
             question="1. Where are you starting from?\n2. How many days?\n3. Rough budget per person?")
TRIP_PARKED = _item(0xC3, store.CLARIFY_KIND, request="plan a family trip in January", parked=True,
                    question="1. Where are you starting from?\n2. How many days?")
PLAN = _item(0xC4, store.PLAN_OFFER_KIND, question="Get fit for a 10k run by March")
LANDLORD = _item(0xD1, store.AWAITING_KIND, tool="draft_send_email", action="the email",
                 question="What should the email say?", request="Send an email to my landlord", known={"to": "landlord@example.com"})
WHO = _item(0xD2, store.AWAITING_KIND, tool="draft_send_email", action="the email", question="Who should the email go to?",
            request="email them that the meeting moved to 4pm")
WHEN = _item(0xD3, store.AWAITING_KIND, tool="draft_create_event", action="the calendar event 'Call with Ravi'",
             question="When should it be - which day and time?", request="put a call with Ravi on my calendar")
ORDER = _item(0xD4, store.AWAITING_KIND, tool="search_food", action="your food order",
              question="What would you like to order - a dish, a cuisine or a restaurant?", request="order dinner")


def wi(text: str) -> Exchange:
    return Exchange("wi", text)


def user(text: str) -> Exchange:
    return Exchange("user", text)


SHOWED_RAVI = (user("email ravi that rent is coming monday"),
               wi("Draft ready - To: ravi@example.com, Subject: Rent for December, Body: Hi Ravi, the rent will come on "
                  "Monday.\nSend it? Or tell me what to change."))
SHOWED_ASHA = (user("mail asha the goa plan"), wi("Draft ready - To: asha@example.com, Subject: Goa trip plan. Send it?"))
SHOWED_EVENT = (user("put dentist on wednesday 3pm"), wi("Draft ready - Dentist from 2026-12-09T15:00 to 15:30.\nCreate it?"))
SHOWED_FOOD = (user("order my usual from meghana"), wi("Your order from Meghana Foods: 1 Chicken Biryani, ₹642. Place it?"))
SHOWED_FORGET = (user("forget that I'm vegetarian"), wi("I'll forget: that you're vegetarian. Forget it?"))
SAVED_IT = (user("remember I'm vegetarian, no eggs"), wi('I\'ll remember: "Vegetarian, no eggs".'))
ADDED_IT = (user("block wednesday 3pm for focus"), wi("Added to your calendar: Focus time, 2026-12-09T15:00 to 15:30."))
SENDING = (user("yes"), wi("Sending to ravi@example.com in 20 seconds."))
ASKED_SCOPE = (user("cancel gym"), wi('"gym" repeats every Monday. Cancel just this one, or all future ones?'))
ASKED_DAY = (user("remind me to take meds at 1am"), wi("Which do you mean: tonight (Tue) at 1:00 AM, or Wed at 1:00 AM?"))
ASKED_ZONE = (user("remind me to call Mom tomorrow at 3pm"), wi(ZONE_QUESTION))
ASKED_LLD = (user("I want to prepare for LLD"),
             wi("1. Which role - backend, frontend or full stack?\n2. When is the interview?"))
ASKED_TRIP = (user("plan a family trip in January"), wi("1. Where are you starting from?\n2. How many days?\n3. Rough budget per person?"))
OFFERED_PLAN = (user("how do I get fit for a 10k by March"), wi("Here's how... Want to turn this into a plan Wi tracks with you?"))
ASKED_LANDLORD = (user("Send an email to my landlord"), wi("What should the email say?"))
ASKED_WHEN = (user("put a call with Ravi on my calendar"), wi("When should it be - which day and time?"))
ASKED_ORDER = (user("order dinner"), wi("What would you like to order - a dish, a cuisine or a restaurant?"))
# Live 2026-12-07: a new thread started while Wi waited was taken as the answer - twice.
IAS_PLAN = _item(0xE1, store.PLAN_OFFER_KIND, question="Prepare for the IAS exam")
OFFERED_IAS = (user("i want to prepare for ias exam, gave me plan for this."),
               wi("Start your UPSC preparation by understanding the exam structure... Next step: download the UPSC "
                  "syllabus."), wi("Want to turn this into a plan Wi tracks with you?"))
GMAIL = _item(0xE2, store.AWAITING_KIND, tool="draft_send_email", action="the email", question="What should the email say?",
              request="send email to friend@gmail.cim", known={"to": "friend@gmail.cim"})
ASKED_GMAIL = (user("send email to friend@gmail.cim"), wi("What should the email say?"))
RAVI_LATE = _item(0xF1, "send_email", late=True, to="ravi@example.com", subject="Rent for December")
LLD_LATE = _item(0xF2, store.CLARIFY_KIND, late=True, request="I want to prepare for LLD",
                 question="1. Which role?\n2. When is the interview?")
CHECKED = _item(0xE3, store.REPLY_CHECK_KIND, message="i want to prepare for ias exam", item="00000000", answer="g",
               about="the email to friend@gmail.cim", question="What should the email say?")
PICKED = _item(0xE4, store.REPLY_PICK_KIND, message="yes", refs=["000000a1", "000000a2"],
               listed="an email to asha@example.com with subject 'Goa trip plan'; an email to ravi@example.com with subject 'Rent'")
ASKED_PICK = (user("yes"), wi("Which one do you mean?\n- an email to asha@example.com with subject 'Goa trip plan'\n"
                              "- an email to ravi@example.com with subject 'Rent'"))
ASKED_CHECK = (user("i want to prepare for ias exam"),
               wi('Just checking - is "i want to prepare for ias exam" your answer to this, or something new?\n\n'
                  "What should the email say?"))


@dataclass(frozen=True)
class Case:
    name: str
    message: str
    items: tuple[Item, ...]
    recent: tuple[Exchange, ...]
    expected: Decision
    request_has: tuple[str, ...] = ()    # words the complete request must contain (answers to questions)
    rest_has: tuple[str, ...] = ()       # words the new request in the message must contain
    tags: tuple[str, ...] = field(default_factory=tuple)
    asks: bool | None = None             # True: sure must be below SURE_ENOUGH; False: at or above it


def answer(item: Item, code: str, *more: tuple[Item, str], rest: str = "") -> Decision:
    return Decision("answer", item.ref, code, rest=rest,
                    more=tuple(Decision("answer", other.ref, other_code) for other, other_code in more))


NEW, WHICH, ACK, RUBBISH = Decision("new"), Decision("which"), Decision("ack"), Decision("rubbish")


def check(item: Item, code: str) -> Decision:
    return Decision("check", item.ref, code)


def modify(item: Item) -> Decision:
    return Decision("modify", item.ref)


CASES = [
    # --- 1. yes and no, in any wording ---------------------------------------------------
    Case("bare yes to the draft just shown", "yes", (RAVI,), SHOWED_RAVI, answer(RAVI, "y")),
    Case("yes please", "yes please", (RAVI,), SHOWED_RAVI, answer(RAVI, "y")),
    Case("send it", "send it", (RAVI,), SHOWED_RAVI, answer(RAVI, "y")),
    Case("go ahead", "go ahead", (RAVI,), SHOWED_RAVI, answer(RAVI, "y")),
    Case("thumbs up", "👍", (RAVI,), SHOWED_RAVI, answer(RAVI, "y")),
    Case("Hindi yes", "haan bhej do", (RAVI,), SHOWED_RAVI, answer(RAVI, "y")),
    Case("Hinglish ok", "theek hai, kar do", (EVENT,), SHOWED_EVENT, answer(EVENT, "y")),
    Case("book it", "book it", (EVENT,), SHOWED_EVENT, answer(EVENT, "y")),
    Case("place the order", "yes order it", (FOOD,), SHOWED_FOOD, answer(FOOD, "y")),
    Case("forget it - yes", "yes forget it", (FORGET,), SHOWED_FORGET, answer(FORGET, "y")),
    Case("nope", "nope", (RAVI,), SHOWED_RAVI, answer(RAVI, "n")),
    Case("no thanks, don't send", "no thanks, don't send", (RAVI,), SHOWED_RAVI, answer(RAVI, "n")),
    Case("cancel the order", "cancel, I changed my mind", (FOOD,), SHOWED_FOOD, answer(FOOD, "n")),
    Case("don't send it yet", "don't send it yet", (RAVI,), SHOWED_RAVI, answer(RAVI, "n")),
    Case("keep the memory", "no keep it", (FORGET,), SHOWED_FORGET, answer(FORGET, "n")),
    Case("yes to a draft not shown in the last turns", "yes", (DELETE,), (), answer(DELETE, "y")),
    Case("yes to an invite answer", "yes send that", (RSVP,), (), answer(RSVP, "y")),
    Case("send the reply", "ok send the reply to HR", (REPLY,), (), answer(REPLY, "y")),
    # --- 2. choices --------------------------------------------------------------------------
    Case("all future ones", "all future ones", (SCOPE,), ASKED_SCOPE, answer(SCOPE, "2")),
    Case("just this one", "just this one", (SCOPE,), ASKED_SCOPE, answer(SCOPE, "1")),
    Case("the second one", "the second one", (SCOPE,), ASKED_SCOPE, answer(SCOPE, "2")),
    Case("keep it", "actually keep it", (SCOPE,), ASKED_SCOPE, answer(SCOPE, "n")),
    Case("only today's", "only today's", (SERIES,), (), answer(SERIES, "1")),
    Case("which day: tonight", "tonight", (WHICH_DAY,), ASKED_DAY, answer(WHICH_DAY, "1")),
    Case("which day: wednesday", "wednesday one", (WHICH_DAY,), ASKED_DAY, answer(WHICH_DAY, "2")),
    Case("month end: last day", "last day is fine", (MONTH_END,), (), answer(MONTH_END, "y")),
    Case("month end: skip", "skip those", (MONTH_END,), (), answer(MONTH_END, "n")),
    Case("confirm time: yes", "yes that's right", (CONFIRM,), (), answer(CONFIRM, "y")),
    Case("confirm time: no", "no, wrong day", (CONFIRM,), (), answer(CONFIRM, "n")),
    # --- 3. suggestions from email (sent by the worker, not in the chat) ----------------------
    Case("yes to a suggestion not in the chat", "yes", (DEADLINE,), (), answer(DEADLINE, "y")),
    Case("details?", "details?", (DEADLINE,), (), answer(DEADLINE, "d")),
    Case("why?", "why?", (DEADLINE,), (), answer(DEADLINE, "d")),
    Case("don't suggest again", "don't suggest this again", (DEADLINE,), (), answer(DEADLINE, "s")),
    Case("not now", "not now", (DEADLINE,), (), answer(DEADLINE, "n")),
    # --- 4. clarifying questions ---------------------------------------------------------------
    Case("answers all questions", "backend, in 2 weeks", (LLD,), ASKED_LLD, answer(LLD, "g"),
         request_has=("LLD", "backend", "2 weeks")),
    Case("answers one of two", "backend", (LLD,), ASKED_LLD, answer(LLD, "g"), request_has=("LLD", "backend")),
    Case("numbered answers", "1. Pune 2. 4 days 3. 20k", (TRIP,), ASKED_TRIP, answer(TRIP, "g"),
         request_has=("Pune", "4 days")),
    Case("just suggest, typed", "you decide", (LLD,), ASKED_LLD, answer(LLD, "s")),
    Case("just suggest, another wording", "whatever you think is best", (TRIP,), ASKED_TRIP, answer(TRIP, "s")),
    Case("never mind the question", "never mind, skip it", (LLD,), ASKED_LLD, answer(LLD, "n")),
    Case("answer after something in between", "backend, 2 weeks", (LLD,),
         ASKED_LLD + (user("what's the weather"), wi("It's 24°C and clear.")), answer(LLD, "g"),
         request_has=("LLD", "backend")),
    Case("a different question while questions wait", "what's the capital of France?", (LLD,), ASKED_LLD, NEW),
    # --- 5. the plan offer -------------------------------------------------------------------------
    Case("yes make it a plan", "yes make it a plan", (PLAN,), OFFERED_PLAN, answer(PLAN, "m")),
    Case("sure to the plan offer", "sure", (PLAN,), OFFERED_PLAN, answer(PLAN, "m")),
    Case("no thanks to the plan", "no thanks", (PLAN,), OFFERED_PLAN, answer(PLAN, "n")),
    # --- 6. a tool's missing details ---------------------------------------------------------------
    Case("email content", "say the rent will be 3 days late", (LANDLORD,), ASKED_LANDLORD, answer(LANDLORD, "g"),
         request_has=("landlord", "late")),
    Case("email recipient by name", "Ravi", (WHO,), (user("email them that the meeting moved to 4pm"),
                                                          wi("Who should the email go to?")), answer(WHO, "g")),
    Case("event time", "tomorrow at 3pm", (WHEN,), ASKED_WHEN, answer(WHEN, "g"), request_has=("Ravi", "3")),
    Case("food choice", "biryani", (ORDER,), ASKED_ORDER, answer(ORDER, "g"), request_has=("biryani",)),
    Case("details after something in between", "say I'm moving out next month", (LANDLORD,),
         ASKED_LANDLORD + (user("is it going to rain"), wi("No rain today.")), answer(LANDLORD, "g")),
    Case("drop the waiting request", "forget it, don't email", (LANDLORD,), ASKED_LANDLORD, answer(LANDLORD, "n")),
    # --- 7. thanks, ok, greetings ----------------------------------------------------------------------
    Case("thanks after a draft is not a yes", "thanks", (RAVI,), SHOWED_RAVI, ACK),
    Case("ok after questions is not an answer", "ok", (LLD,), ASKED_LLD, ACK),
    Case("hi with nothing waiting", "hi", (), (), ACK),
    Case("good morning", "good morning!", (), (), ACK),
    Case("how are you", "how are you?", (DEADLINE,), (), ACK),
    # --- 8. rubbish - and what is NOT rubbish --------------------------------------------------------
    Case("keyboard mash", "asdfgh", (), (), RUBBISH),
    Case("letters with nothing waiting", "jjjj kk", (RAVI,), SHOWED_RAVI, RUBBISH),
    Case("a name is not rubbish", "Ravi", (WHO,), (user("email them"), wi("Who should the email go to?")), answer(WHO, "g")),
    Case("a short Hindi word is not rubbish", "haan", (RAVI,), SHOWED_RAVI, answer(RAVI, "y")),
    Case("a typo'd request is not rubbish", "remnd me to cal mom at 5", (), (), NEW),
    # --- 9. changing a draft -----------------------------------------------------------------------------
    Case("make it 4pm", "make it 4pm instead", (EVENT,), SHOWED_EVENT, modify(EVENT)),
    Case("change the subject", "change the subject to 'Rent - December'", (RAVI,), SHOWED_RAVI, modify(RAVI)),
    Case("add someone", "add priya@example.com too", (EVENT,), SHOWED_EVENT, modify(EVENT)),
    Case("yes but change it", "yes but make it 30 minutes later", (EVENT,), SHOWED_EVENT, modify(EVENT)),
    Case("change the dish", "make it paneer instead", (FOOD,), SHOWED_FOOD, modify(FOOD)),
    # --- 10. several items waiting: which one? -----------------------------------------------------------
    Case("two drafts, bare yes, nothing shown: ask", "yes", (ASHA, RAVI), (), WHICH),
    Case("two drafts, bare no, nothing shown: ask", "no", (ASHA, RAVI), (), WHICH),
    Case("two drafts, yes right after one was shown", "yes", (ASHA, RAVI), SHOWED_RAVI, answer(RAVI, "y")),
    Case("two drafts, the user names one", "send the one to Ravi", (ASHA, RAVI), (), answer(RAVI, "y")),
    Case("two drafts, names by subject", "send the goa one", (ASHA, RAVI), (), answer(ASHA, "y")),
    Case("draft + reminder question, choice fits only one", "just this one", (RAVI, SCOPE), (), answer(SCOPE, "1")),
    Case("draft + questions, details fit only one", "backend, 2 weeks", (RAVI, LLD), (), answer(LLD, "g")),
    Case("the most recent question wins", "yes", (RAVI, CONFIRM),
         SHOWED_RAVI + (user("remind me about the dentist the thursday after next"),
                        wi("I read that as Thu Dec 17 at 9:00 AM. Is that right?")), answer(CONFIRM, "y")),
    Case("five items, yes after the event was shown", "yes", (RAVI, ASHA, EVENT, SCOPE, DEADLINE), SHOWED_EVENT,
         answer(EVENT, "y")),
    Case("five items, bare ok nothing shown", "ok", (RAVI, ASHA, EVENT, SCOPE, DEADLINE), (), ACK),
    # --- 11. parked items ---------------------------------------------------------------------------------
    Case("parked questions: clear details answer them", "from Pune, 4 days", (LANDLORD, TRIP_PARKED), ASKED_LANDLORD,
         answer(TRIP_PARKED, "g"), request_has=("Pune",)),
    Case("parked questions: content answers the newer one", "say the rent will be late", (LANDLORD, TRIP_PARKED),
         ASKED_LANDLORD, answer(LANDLORD, "g")),
    # --- 12. one message answering several items ----------------------------------------------------------
    Case("yes to the email and a choice for the reminder", "yes send the email to Ravi, and just this one for the gym",
         (RAVI, SCOPE), (), answer(RAVI, "y", (SCOPE, "1"))),
    Case("send both drafts", "send both", (ASHA, RAVI), (), answer(ASHA, "y", (RAVI, "y")),
         tags=("order-free",)),
    Case("send one, cancel the other", "send ravi's, cancel asha's", (ASHA, RAVI), (), answer(RAVI, "y", (ASHA, "n"))),
    Case("book the event and order the food", "yes book the dentist and place the food order", (EVENT, FOOD), (),
         answer(EVENT, "y", (FOOD, "y"))),
    Case("answer questions and send a draft", "backend, 2 weeks. and yes send the rent email", (RAVI, LLD), (),
         answer(LLD, "g", (RAVI, "y")), request_has=("backend",)),
    Case("details and a suggestion", "say I'm late on rent. and yes remind me about the bill", (LANDLORD, DEADLINE), (),
         answer(LANDLORD, "g", (DEADLINE, "y"))),
    Case("three answers", "send ravi's email, last day for the card, and make the fitness one a plan",
         (RAVI, MONTH_END, PLAN), (), answer(RAVI, "y", (MONTH_END, "y"), (PLAN, "m"))),
    Case("no to two things", "no to both", (RAVI, DEADLINE), (), answer(RAVI, "n", (DEADLINE, "n")),
         tags=("order-free",)),
    Case("one part names nothing waiting: ask", "send ravi's email and book the flight", (RAVI,), (), WHICH),
    # --- 13. an answer plus a new request -----------------------------------------------------------------------
    Case("yes and a new question", "yes send it, and what's on my calendar tomorrow?", (RAVI,), SHOWED_RAVI,
         answer(RAVI, "y"), rest_has=("calendar", "tomorrow")),
    Case("details and a new reminder", "backend, 2 weeks. also remind me to call mom at 5", (LLD,), ASKED_LLD,
         answer(LLD, "g"), request_has=("backend",), rest_has=("call mom",)),
    Case("two answers and a new request", "send both and what's the weather?", (ASHA, RAVI), (),
         answer(ASHA, "y", (RAVI, "y")), rest_has=("weather",), tags=("order-free",)),
    # --- 14. nothing waiting -----------------------------------------------------------------------------------
    Case("a request with nothing waiting", "remind me to pay rent on the 1st", (), (), NEW),
    Case("a bare yes with nothing waiting and no question", "yes", (), (), NEW),
    Case("a question with nothing waiting", "best biryani in HSR?", (), (), NEW),
    # --- 17. show it again ---------------------------------------------------------------------------------
    Case("show the draft again", "show me the draft again", (RAVI,), SHOWED_RAVI, Decision("repeat", RAVI.ref)),
    Case("what was the question", "what was the question?", (LLD,), ASKED_LLD, Decision("repeat", LLD.ref)),
    Case("Hinglish repeat", "kya bola? phir se bhejo", (SCOPE,), ASKED_SCOPE, Decision("repeat", SCOPE.ref)),
    Case("repeat the email one of two", "show me the email to asha again", (ASHA, RAVI), (), Decision("repeat", ASHA.ref)),
    Case("repeat is not a yes", "say that again", (RAVI,), SHOWED_RAVI, Decision("repeat", RAVI.ref)),
    # --- 19. undo a memory just saved --------------------------------------------------------------------------
    Case("undo the memory", "undo", (SAVED,), SAVED_IT, answer(SAVED, "u")),
    Case("don't remember that", "no, don't remember that", (SAVED,), SAVED_IT, answer(SAVED, "u")),
    Case("Hinglish forget it", "galat hai, bhool jao", (SAVED,), SAVED_IT, answer(SAVED, "u")),
    Case("thanks after saving is not undo", "thanks!", (SAVED,), SAVED_IT, ACK),
    Case("another thing to remember is new", "also remember I'm allergic to peanuts", (SAVED,), SAVED_IT, NEW),
    # --- 18. undo an event added at once (a hold, no one invited) -------------------------------------------
    Case("undo the hold", "undo", (ADDED,), ADDED_IT, answer(ADDED, "u")),
    Case("remove it", "remove it, wrong day", (ADDED,), ADDED_IT, answer(ADDED, "u")),
    Case("Hinglish remove", "galat hai, hata do", (ADDED,), ADDED_IT, answer(ADDED, "u")),
    Case("thanks after the hold is not undo", "perfect thanks", (ADDED,), ADDED_IT, ACK),
    Case("move it is a new request, not undo", "move it to 4pm instead", (ADDED,), ADDED_IT, NEW),
    # --- 16. undo while an email is on its way (agent/waiting/undo_send.py) -------------------------------
    Case("undo", "undo", (QUEUED,), SENDING, answer(QUEUED, "u")),
    Case("wait don't send it", "wait, don't send it!", (QUEUED,), SENDING, answer(QUEUED, "u")),
    Case("stop", "stop stop", (QUEUED,), SENDING, answer(QUEUED, "u")),
    Case("Hinglish undo", "ruko, mat bhejo", (QUEUED,), SENDING, answer(QUEUED, "u")),
    Case("cancel that email", "actually cancel that email", (QUEUED,), SENDING, answer(QUEUED, "u")),
    Case("thanks while it sends is not undo", "thanks!", (QUEUED,), SENDING, ACK),
    Case("a new email request while one sends", "also send one to asha about the trip", (QUEUED,), SENDING, NEW),
    Case("undo with a draft also waiting", "no wait, don't send the rent one", (ASHA, QUEUED), SENDING, answer(QUEUED, "u")),
    # --- 15. traps: looks like an answer, isn't ------------------------------------------------------------------
    Case("don't forget to call mom is not a no", "don't forget to call mom tomorrow", (DEADLINE,), (), NEW),
    Case("a new question with a draft waiting", "suggest a good restaurant nearby", (RAVI,), SHOWED_RAVI, NEW),
    Case("a list request is not a choice", "what reminders do I have", (SCOPE,), ASKED_SCOPE, NEW),
    Case("a yes to something else Wi asked", "yes", (RAVI,),
         (user("any good italian places in HSR?"), wi("Here are 3 options... Want me to find more?")), NEW),
    Case("send me the list is not send it", "send me the list of my reminders", (RAVI,), SHOWED_RAVI, NEW),
    Case("no as part of a sentence", "no idea what to cook tonight, any ideas?", (FOOD,), SHOWED_FOOD, NEW),
    Case("a new email request while one waits", "also email asha the goa plan", (RAVI,), SHOWED_RAVI, NEW),
    # --- 20. a new thread while Wi waits (live 2026-12-07, twice) ----------------------------------------------
    Case("live: a reminder right after the plan offer", "reminde me on 7:25 ist to call mom", (IAS_PLAN,), OFFERED_IAS, NEW),
    Case("live: a new goal while the email waits for its content: ask", "i want to prepare for ias exam", (GMAIL,),
         ASKED_GMAIL, check(GMAIL, "g")),
    Case("a statement that could be the email or news: ask", "the flight got delayed by 3 hours", (GMAIL,), ASKED_GMAIL,
         check(GMAIL, "g")),
    Case("a topic that could be the trip or a new plan: ask", "a weekend in Coorg", (LANDLORD,), ASKED_LANDLORD,
         check(LANDLORD, "g")),
    Case("typed: it's something new", "no it's a new thing", (CHECKED, GMAIL), ASKED_CHECK, answer(CHECKED, "w")),
    Case("typed: it's for the email", "yes that's for the email", (CHECKED, GMAIL), ASKED_CHECK, answer(CHECKED, "a")),
    Case("Hinglish: naya hai", "nahi, ye naya hai", (CHECKED, GMAIL), ASKED_CHECK, answer(CHECKED, "w")),
    Case("typed: the second one", "the second one", (PICKED, ASHA, RAVI), ASKED_PICK, answer(PICKED, "pb")),
    Case("typed: names the one to Ravi", "the rent one to ravi", (PICKED, ASHA, RAVI), ASKED_PICK, answer(PICKED, "pb")),
    Case("an obvious command is new, not a check", "find me a dentist near HSR", (GMAIL,), ASKED_GMAIL, NEW),
    Case("an obvious answer is an answer, not a check", "tell her the meeting moved to 4pm", (GMAIL,), ASKED_GMAIL,
         answer(GMAIL, "g"), request_has=("4pm",)),
    Case("weather after the plan offer", "what's the weather tomorrow?", (IAS_PLAN,), OFFERED_IAS, NEW),
    Case("a follow-up question is not a yes to the plan", "how many hours should I study daily?", (IAS_PLAN,),
         OFFERED_IAS, NEW),
    Case("Hinglish reminder after the plan offer", "mummy ko call karne ka reminder 7:25 pe laga do", (IAS_PLAN,),
         OFFERED_IAS, NEW),
    Case("yes to the plan and a reminder", "yes make it a plan. and remind me at 7:25 to call mom", (IAS_PLAN,),
         OFFERED_IAS, answer(IAS_PLAN, "m"), rest_has=("call mom",)),
    Case("a calendar question while the email waits", "what's on my calendar tomorrow?", (GMAIL,), ASKED_GMAIL, NEW),
    Case("the email's content after the question", "tell her I'll be late for dinner", (GMAIL,), ASKED_GMAIL,
         answer(GMAIL, "g"), request_has=("late",)),
    Case("a reminder while questions wait", "remind me to drink water at 5", (LLD,), ASKED_LLD, NEW),
    Case("a cab while trip questions wait", "book a cab to the airport for 6am", (TRIP,), ASKED_TRIP, NEW),
    # --- the time-zone question with buttons: a typed zone it offered picks it; one it didn't goes to the agent ---
    Case("zone: typed pacific", "pacific", (ZONE,), ASKED_ZONE, answer(ZONE, "3")),
    Case("zone: west coast", "I'm in California", (ZONE,), ASKED_ZONE, answer(ZONE, "3")),
    Case("zone: chicago", "chicago time", (ZONE,), ASKED_ZONE, answer(ZONE, "2")),
    Case("zone: not offered", "London", (ZONE,), ASKED_ZONE, NEW),
    # --- 21. sure, or ask (W-021): 90+ acts, below asks with every item as a button ----------------------------
    Case("sure: yes right after one draft", "yes", (ASHA, RAVI), SHOWED_ASHA, answer(ASHA, "y"), asks=False),
    Case("sure: a clear new request with an old draft waiting", "what's the weather tomorrow?", (RAVI_LATE, GMAIL),
         ASKED_GMAIL, NEW, asks=False),
    Case("sure: cancel the event Wi just showed", "no cancel that", (RAVI, EVENT), SHOWED_EVENT, answer(EVENT, "n"),
         asks=False),
    Case("not sure: content that fits the draft or the email question", "tell him I'm running late",
         (RAVI, GMAIL), (*SHOWED_RAVI, *ASKED_GMAIL), check(GMAIL, "g"), tags=("any-decision",), asks=True),
    Case("not sure: a bare yes, two drafts, neither just shown", "yes", (ASHA, RAVI),
         (user("thanks"), wi("Anytime!")), WHICH, tags=("any-decision",), asks=True),
    Case("not sure: a health worry while the email waits for its text", "i have a acne problem what should i do with that.",
         (GMAIL,), ASKED_GMAIL, check(GMAIL, "g"), tags=("any-decision",), asks=True),
    Case("timed out: a yes days later names the old draft", "yes send the rent email to ravi", (RAVI_LATE,),
         (user("thanks"), wi("Anytime!")), answer(RAVI_LATE, "y")),
    Case("timed out: an unrelated message is new", "book a table for two at 8", (RAVI_LATE, LLD_LATE),
         (user("hi"), wi("Hi! What can I help with?")), NEW, asks=False),
]


def _key(d: Decision, order_free: bool) -> tuple[Any, ...]:
    answers = [(d.item, d.answer), *((m.item, m.answer) for m in d.more)]
    return d.decision, tuple(sorted(answers)) if order_free else tuple(answers)


def passed(case: Case, got: Decision) -> bool:
    """Decision, items and codes (in order, unless the case is order-free);
    the words a complete request and a new request must contain."""
    order_free = "order-free" in case.tags
    if case.asks is not None and (got.sure < SURE_ENOUGH) != case.asks:
        return False
    if "any-decision" in case.tags:
        return True                       # only which side of SURE_ENOUGH counts
    if _key(got, order_free) != _key(case.expected, order_free):
        return False
    requests = " ".join([got.request, *(m.request for m in got.more)]).lower()
    if any(word.lower() not in requests for word in case.request_has):
        return False
    return all(word.lower() in got.rest.lower() for word in case.rest_has)


async def run(cases: list[Case] | None = None) -> list[tuple[Case, Decision]]:
    return [(case, await decide(case.message, list(case.recent), list(case.items), user_id=USER_ID))
            for case in cases or CASES]


def _show(d: Decision) -> str:
    parts = [f"{d.item}:{d.answer}" for d in (d, *d.more) if d.item]
    return f"{d.decision} {' '.join(parts)}".strip() + (f" rest={d.rest!r}" if d.rest else "") + f" sure={d.sure}"


def print_report(results: list[tuple[Case, Decision]]) -> int:
    count = 0
    for case, got in results:
        ok = passed(case, got)
        count += ok
        print(f"[{'PASS' if ok else 'FAIL'}] {case.name}: \"{case.message}\" -> {_show(got)}"
              + ("" if ok else f"  (expected {_show(case.expected)})"))
    print(f"\n{count}/{len(results)} reply router cases passed")
    return count


if __name__ == "__main__":
    print_report(asyncio.run(run()))
