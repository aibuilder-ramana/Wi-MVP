"""Make all three Circle Intelligence node styles visible in the graph.

The graph (app_ui.py's renderGraph) draws only the top 15 people by
`relationship.relationship_strength`, and avatarHtml() gives each of them
one of three looks:

  1. solid circle                 - normal contact
  2. solid circle + green dot     - `on_wi`, i.e. ExpertisePerson.email
                                    matches some User.email (serialize.py's
                                    _on_wi_ids)
  3. hollow circle, dashed border - `dormant`, i.e. last_interaction_at is
                                    more than 180 days ago

Styles 2 and 3 are invisible in practice because the two signals behind
them anti-correlate with the one thing the graph sorts on: the strongest
ties are the ones you talked to recently (never dormant), and none of the
synthetic people have an email belonging to a real account (never on_wi).
So the top 15 comes out uniformly style 1.

This nudges the *data* rather than the view - the graph's "Top 15 by
relationship" label stays honest, it just now has people in it who
actually exercise the other two states:

  - dormant: of the top 15, the N whose last interaction is already the
    oldest get pushed past the 180-day line, so the people being marked
    "no contact in 6+ months" are the ones who were closest to it anyway.
  - on_wi: the N strongest ties that have an email get a User row created
    with that email. Those rows carry no phone_number, and phone+OTP is
    the only sign-in path (see wi_web_service/auth/otp.py), so they are
    not accounts anyone can log into - same arrangement, and the same
    reasoning, as seed_demo_roster.py's roster owner.

Dry run by default; nothing is written without --apply. Idempotent: a
second run sees the targets already met and plans no changes.

Usage:
    python3 curate_circle_node_states.py                 # show the plan
    python3 curate_circle_node_states.py --apply         # write it
    python3 curate_circle_node_states.py --user-id <uuid> --dormant 4 --on-wi 3
"""
import argparse
import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from wi_data_access.models import ExpertisePerson, User
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.phone import generate_unique_invite_code

# Matches renderGraph's `const cap = 15` - the slice of people that is
# actually drawn as nodes. Curating anyone outside it changes nothing on
# screen.
GRAPH_CAP = 15

DORMANT_DAYS = 180
# Comfortably past the line so "7 months ago" reads unambiguously dormant
# and stays dormant for a while without needing a re-run.
DORMANT_TARGET_DAYS = 215


def _days_since(iso_ts):
    """Same parse as wi_web_service/circle/serialize.py's _days_since, so
    this script's idea of "dormant" can't drift from the page's.
    """
    if not iso_ts:
        return None
    try:
        then = datetime.fromisoformat(str(iso_ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - then).days


def _strength(person):
    return (person.relationship or {}).get("relationship_strength", 0.0)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", default=os.environ.get("CIRCLE_DEMO_TEMPLATE_USER_ID", ""))
    parser.add_argument("--dormant", type=int, default=3, help="how many of the graph's nodes should be dormant")
    parser.add_argument("--on-wi", type=int, default=3, help="how many of the graph's nodes should be on Wi")
    parser.add_argument("--apply", action="store_true", help="write the changes (default is a dry run)")
    args = parser.parse_args()

    if not args.user_id:
        raise SystemExit("No --user-id and no CIRCLE_DEMO_TEMPLATE_USER_ID in the environment.")
    user_id = uuid.UUID(args.user_id)

    async with db_manager.session() as session:
        people = list((await session.execute(
            select(ExpertisePerson).where(ExpertisePerson.user_id == user_id)
        )).scalars().all())
        if not people:
            raise SystemExit(f"No expertise_persons rows for user {user_id}.")

        people.sort(key=_strength, reverse=True)
        shown = people[:GRAPH_CAP]

        existing_emails = set()
        emails = [p.email for p in shown if p.email]
        if emails:
            existing_emails = {
                e for (e,) in (await session.execute(select(User.email).where(User.email.in_(emails)))).all() if e
            }

        def is_dormant(p):
            return (_days_since((p.relationship or {}).get("last_interaction_at")) or 0) > DORMANT_DAYS

        def is_on_wi(p):
            return bool(p.email) and p.email in existing_emails

        print(f"user {user_id}: {len(people)} people, graph draws the top {len(shown)} by tie strength")
        print(f"  currently dormant in those {len(shown)}: {sum(1 for p in shown if is_dormant(p))}")
        print(f"  currently on Wi in those {len(shown)}:   {sum(1 for p in shown if is_on_wi(p))}")

        # Dormant: prefer whoever is already closest to the line, so the
        # smallest possible edit to the data produces the state.
        need_dormant = max(0, args.dormant - sum(1 for p in shown if is_dormant(p)))
        dormant_picks = sorted(
            (p for p in shown if not is_dormant(p)),
            key=lambda p: _days_since((p.relationship or {}).get("last_interaction_at")) or 0,
            reverse=True,
        )[:need_dormant]

        # On Wi: prefer the strongest ties (most plausible as real Wi
        # users), skipping anyone being marked dormant - a person who is
        # both reads as contradictory on screen.
        dormant_ids = {p.id for p in dormant_picks}
        need_on_wi = max(0, args.on_wi - sum(1 for p in shown if is_on_wi(p)))
        on_wi_picks = [
            p for p in shown
            if p.email and not is_on_wi(p) and p.id not in dormant_ids and not is_dormant(p)
        ][:need_on_wi]

        if not dormant_picks and not on_wi_picks:
            print("\nNothing to do - the graph already shows all three node styles.")
            return

        cutoff = datetime.now(timezone.utc) - timedelta(days=DORMANT_TARGET_DAYS)
        print(f"\nplan ({'APPLY' if args.apply else 'dry run'}):")
        for p in dormant_picks:
            was = (p.relationship or {}).get("last_interaction_at")
            print(f"  dormant  {p.name:<28} last_interaction_at {was} -> {cutoff.isoformat()}")
        for p in on_wi_picks:
            print(f"  on Wi    {p.name:<28} create User(email={p.email}, no phone_number)")

        if not args.apply:
            print("\nDry run - nothing written. Re-run with --apply to commit.")
            return

        for p in dormant_picks:
            # Reassign rather than mutate: SQLAlchemy does not track
            # in-place edits to a JSON/JSONB dict, so a mutated-in-place
            # relationship would silently never be written.
            p.relationship = {**(p.relationship or {}), "last_interaction_at": cutoff.isoformat()}

        for p in on_wi_picks:
            invite_code = await generate_unique_invite_code(session)
            session.add(User(name=p.name, email=p.email, invite_code=invite_code))

        await session.flush()
        print(f"\nApplied: {len(dormant_picks)} dormant, {len(on_wi_picks)} on Wi.")


asyncio.run(main())
