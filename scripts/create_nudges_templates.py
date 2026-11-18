"""Submit the five Nudges WhatsApp message templates to Meta for approval.

Covers: wi_nudge_todo_v1, wi_nudge_event_v1, wi_deadline_suggestion_v2,
wi_commitment_suggestion_v1, wi_commitment_generic_v1.

wi_deadline_suggestion_v2 replaces the older wi_deadline_suggestion_v1 (3
body variables and 2 buttons now, instead of 2 variables and 3 buttons) -
the send-side code in wi_consumers/wi_nudges/deadlines still targets v1 and
needs a follow-up change (extra variable, dropped DETAILS button) before
NUDGES_TEMPLATE_DEADLINE_SUGGESTION can be pointed at v2. Submitting ahead of
that code change is fine - Meta's review is independent of what sends it.

Run where META_WHATSAPP_ACCESS_TOKEN is set (e.g. inside wi-super-root):
  python scripts/create_nudges_templates.py --waba-id <ID> [--dry-run]
"""
import argparse
import json
import os

import httpx

GRAPH = "https://graph.facebook.com/v24.0"

TEMPLATES = [
    {
        "name": "wi_nudge_todo_v1",
        "language": "en",
        "category": "UTILITY",
        "components": [
            {
                "type": "BODY",
                "text": "Reminder: {{1}}. Tap below to mark it done or move it.",
                "example": {"body_text": [["call Mom"]]},
            },
            {
                "type": "BUTTONS",
                "buttons": [
                    {"type": "QUICK_REPLY", "text": "Done"},
                    {"type": "QUICK_REPLY", "text": "Snooze"},
                    {"type": "QUICK_REPLY", "text": "Ask Wi"},
                ],
            },
        ],
    },
    {
        "name": "wi_nudge_event_v1",
        "language": "en",
        "category": "UTILITY",
        "components": [
            {
                "type": "BODY",
                "text": "Heads up: {{1}}. Tap below to acknowledge it or move it.",
                "example": {"body_text": [["dentist at 3pm"]]},
            },
            {
                "type": "BUTTONS",
                "buttons": [
                    {"type": "QUICK_REPLY", "text": "Got it"},
                    {"type": "QUICK_REPLY", "text": "Snooze"},
                    {"type": "QUICK_REPLY", "text": "Ask Wi"},
                ],
            },
        ],
    },
    {
        "name": "wi_deadline_suggestion_v2",
        "language": "en",
        "category": "UTILITY",
        "components": [
            {
                "type": "BODY",
                "text": "Wi here. An email from {{1}} says you have {{2}}. Want a reminder {{3}}? Tap below, or reply YES or NO.",
                "example": {
                    "body_text": [[
                        "Xfinity",
                        "a payment of $84.20 due Wednesday, November 18",
                        "on Tuesday, November 17 at 9:00 AM",
                    ]]
                },
            },
            {
                "type": "BUTTONS",
                "buttons": [
                    {"type": "QUICK_REPLY", "text": "Yes, remind me"},
                    {"type": "QUICK_REPLY", "text": "No thanks"},
                ],
            },
        ],
    },
    {
        "name": "wi_commitment_suggestion_v1",
        "language": "en",
        "category": "UTILITY",
        "components": [
            {
                "type": "BODY",
                "text": "Wi here. On {{1}} you emailed {{2}}: {{3}} Want a reminder {{4}}? Tap below, or reply YES or NO.",
                "example": {
                    "body_text": [[
                        "Thu, Oct 29",
                        "Sarah Chen",
                        "\"I'll send the proposal by Monday.\"",
                        "on Sunday, November 1 at 9:00 AM",
                    ]]
                },
            },
            {
                "type": "BUTTONS",
                "buttons": [
                    {"type": "QUICK_REPLY", "text": "Yes, remind me"},
                    {"type": "QUICK_REPLY", "text": "No thanks"},
                    {"type": "QUICK_REPLY", "text": "Don't suggest again"},
                ],
            },
        ],
    },
    {
        "name": "wi_commitment_generic_v1",
        "language": "en",
        "category": "UTILITY",
        "components": [
            {
                "type": "BODY",
                "text": "Wi here. An email you sent says you'd do something by {{1}}. Want a reminder {{2}}? Tap below, or reply YES or NO.",
                "example": {
                    "body_text": [[
                        "Monday, November 2",
                        "on Sunday, November 1 at 9:00 AM",
                    ]]
                },
            },
            {
                "type": "BUTTONS",
                "buttons": [
                    {"type": "QUICK_REPLY", "text": "Yes, remind me"},
                    {"type": "QUICK_REPLY", "text": "No thanks"},
                    {"type": "QUICK_REPLY", "text": "Don't suggest again"},
                ],
            },
        ],
    },
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--waba-id", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.dry_run:
        for body in TEMPLATES:
            print(json.dumps(body, indent=2))
        return

    token = os.environ["META_WHATSAPP_ACCESS_TOKEN"]
    for body in TEMPLATES:
        response = httpx.post(
            f"{GRAPH}/{args.waba_id}/message_templates",
            headers={"Authorization": f"Bearer {token}"},
            json=body,
            timeout=30,
        ).json()
        print(body["name"], "->", json.dumps(response))


if __name__ == "__main__":
    main()
