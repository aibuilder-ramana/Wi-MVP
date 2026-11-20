"""Clusters a user's real topic names into alias groups, written to
topic_aliases - never renames or merges anything that already exists.

Companion to normalize_topic_categories.py, same two-call shape, but for
topic NAMES instead of categories, and for a different reason: category
assignment genuinely benefits from one fixed, closed vocabulary decided
up front. Topic names don't - the fix here is explicitly NOT to force one
canonical name (see topics/extractor.py's own docstring on why that was
tried and caused a worse failure than the fragmentation it fixed). This
script's whole point is to make several different real names for the
same subject discoverable together, without ever picking a winner that
the others get merged into or replaced by.

Production-grade requirement this script is held to: duplicate data is
fine (a topic with no alias at all - i.e. several separate, un-linked
names for what might really be one thing - is just the status quo, not
a failure); INCONSISTENT or INCORRECT data is not acceptable at any
stage, even transiently in this table. Two separate safeguards exist
because of that, each catching a different failure actually seen:

1. Two LLM calls, not one - first run (2026-10, 96 real topics, one-shot
   clustering) showed a one-shot grouping call makes exactly the mistake
   its own instructions explicitly forbade, at a much higher rate than
   smaller manual tests ever showed: 'Fitness' <- 'Health and Wellness',
   'Technology' <- 'Cloud Computing'/'Cloud Migration'/'Kubernetes', even
   'Project Management' <- 'Project Atlas' (a specific NAMED project
   generalized away into a generic bucket) - all INCORRECT, category-level
   merges, not "same specific real subject." Call 1 proposes candidate
   groups; call 2 is a narrow, separate verification pass over every
   candidate (canonical, alias) pair - same "keyword-to-category
   verification pass" shape already used in wi_super_root/query/
   helpers.py for the analogous problem on the query side - and only
   pairs it explicitly CONFIRMS survive to the next stage.

2. Explicit conflict detection before any write - the same first run
   also produced an INCONSISTENCY no per-pair check alone would catch:
   "Budgeting" appeared as the canonical name of one group (aliasing
   "Quarterly Budget Review") AND as an alias inside a different group
   (under "Personal Finance") - two different, contradictory claims
   about what "Budgeting" really is. The unique (user_id, alias)
   constraint silently let whichever insert happened to run first win,
   with no record anything was ever ambiguous - the kind of
   insert-order-dependent inconsistency a production system cannot
   tolerate even once. Fixed structurally, not by luckier ordering: every
   alias name is checked against every OTHER group's claims before any
   write; if a name is claimed by more than one distinct canonical, that
   name is dropped from every group entirely (logged, not silently
   resolved) - duplicate/un-aliased is an acceptable fallback, a
   coin-flip resolution of a genuine contradiction is not.

Idempotent and safe to re-run: existing alias rows are never deleted or
overwritten by this script - a human can always correct the table by
hand without this script fighting them on the next run.
"""
import argparse
import asyncio
import json
import uuid
from collections import defaultdict
from typing import Optional

from llm_gateway.clients import build_client

from llm_gateway.usage import Feature, LLMUsage
from sqlalchemy.dialects.postgresql import insert as pg_insert

from wi_common.config import get_settings
from wi_common.db.models import CalendarEvent, GmailMessage, IngestionDocument, SourceType, TopicAlias, TopicLink
from wi_common.storage import get_cold_storage
from wi_common.db.session import db_manager
from sqlalchemy import select

_CLUSTER_PROMPT = (
    "You will get a JSON list of real topic names from one person's "
    "personal-data knowledge graph (things their emails/calendar events "
    "are about). Group ONLY the names that are UNMISTAKABLY the same "
    "specific real-world subject - e.g. three differently-worded mentions "
    "of one specific upcoming trip, or a meeting title that's clearly the "
    "same recurring thing. Do NOT group names just because they're a "
    "similar KIND of thing or share a keyword/category (a car "
    "registration renewal is not the same topic as car loan refinancing; "
    "a team trip to one city is not the same topic as a team trip to a "
    "different city). When in doubt, leave a name out of every group - a "
    "name with no real duplicates should simply not appear in the output "
    "at all, not be forced into some group.\n\n"
    "Respond with a single JSON object, no markdown fences, no commentary:\n"
    '{"groups": [{"canonical": "<display name, exactly one of the input '
    'names>", "aliases": ["<other input name>", ...]}, ...]}\n'
    "Every string in \"aliases\", and every \"canonical\", must be copied "
    "EXACTLY from the input list - never reworded."
)

_VERIFY_PROMPT = (
    "You will get a JSON list of (canonical, alias) topic-name pairs "
    "proposed from a personal-data knowledge graph, EACH with a real "
    "content snippet of something actually said about it - use the "
    "snippets as your real evidence, not just how similar the two names "
    "sound. For EACH pair, decide: do the two snippets describe the SAME "
    "specific real-world occurrence/subject? Look for shared identifying "
    "context - the same named organization, case, project, event, or "
    "person, especially an explicit cross-reference from one snippet to "
    "the other (e.g. \"as we discussed by email\", \"following up on\"). "
    "Two snippets reporting DIFFERENT or even CONTRADICTING details (a "
    "date, a status, a decision) about that SAME identifying context are "
    "still the SAME subject - a later update reversing an earlier one is "
    "the normal, expected shape of real information changing over time, "
    "not evidence of being two different things (found live, 2026-10: an "
    "email reporting a USCIS interview 'pushed to next quarter' and a "
    "later calendar update reporting the same interview 'confirmed for "
    "THIS quarter, not next quarter as discussed by email' were wrongly "
    "rejected as different subjects purely because they disagreed about "
    "the date - they're a textbook same-subject status update, and the "
    "second snippet even explicitly references the first). Only reject "
    "when the snippets share no real identifying context at all, or are "
    "merely a similar KIND of thing/category rather than the one real "
    "subject.\n\n"
    "Respond with a single JSON object, no markdown fences, no commentary:\n"
    '{"verdicts": [{"canonical": "...", "alias": "...", "same_subject": true or false}, ...]}\n'
    "Include every pair given, in the same wording."
)


async def _read_snippet(content_location: Optional[str], fallback: str) -> str:
    if not content_location:
        return fallback
    try:
        storage = get_cold_storage()
        content = await storage.get_text(content_location)
        body = content.split("\n\n", 1)
        body = body[1] if len(body) > 1 else body[0]
        snippet = " ".join(body.split())[:200]
        return snippet or fallback
    except Exception:
        return fallback


async def _sample_snippet(topic: str) -> str:
    """One real content snippet naming this exact topic - whatever the
    LLM proposing/verifying alias groups actually has to go on, since the
    bare topic name string alone was confirmed (2026-10) too thin to
    correctly judge some genuinely-true matches (an "Immigration Filing"
    email and an "Immigration Case Review" calendar event, both
    describing the identical real situation, were wrongly rejected when
    only the two name strings were shown - neither name alone implies
    the other, only their actual content does).

    Checks Gmail first, then CalendarEvent (mirroring topics.py's own
    _topic_details_from_topic_links / _topic_details_from_calendar_
    topic_links split) - confirmed necessary, not hypothetical: the
    Immigration Case Review case above is calendar-only, and a
    Gmail-only version of this function returned an empty snippet for
    it, which the verification prompt (correctly, per its own
    instructions) then treated as missing evidence and rejected rather
    than guessed at.
    """
    async with db_manager.session() as session:
        gmail_row = (await session.execute(
            select(GmailMessage.subject, IngestionDocument.content_location)
            .join(TopicLink, TopicLink.raw_item_id == GmailMessage.google_message_id)
            .outerjoin(
                IngestionDocument,
                (IngestionDocument.source_id == GmailMessage.id)
                & (IngestionDocument.source_type == SourceType.GMAIL_MESSAGE.value),
            )
            .where(TopicLink.topic == topic, TopicLink.connector_type == "gmail")
            .limit(1)
        )).first()
    if gmail_row:
        subject, content_location = gmail_row
        return await _read_snippet(content_location, subject or "")

    async with db_manager.session() as session:
        calendar_row = (await session.execute(
            select(CalendarEvent.title, IngestionDocument.content_location)
            .join(TopicLink, TopicLink.raw_item_id == CalendarEvent.google_event_id)
            .outerjoin(
                IngestionDocument,
                (IngestionDocument.source_id == CalendarEvent.id)
                & (IngestionDocument.source_type == SourceType.CALENDAR_EVENT.value),
            )
            .where(TopicLink.topic == topic, TopicLink.connector_type == "calendar")
            .limit(1)
        )).first()
    if calendar_row:
        title, content_location = calendar_row
        return await _read_snippet(content_location, title or "")

    return ""


async def main(user_id: uuid.UUID):
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(TopicLink.topic).where(TopicLink.user_id == user_id).distinct()
        )).scalars().all()
    topics = sorted(set(rows))
    print(f"Found {len(topics)} distinct real topic names.")
    if not topics:
        print("Nothing to do.")
        return

    cfg = get_settings().llm
    client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=LLMUsage(Feature.INTERNAL_SCRIPT))

    # --- Call 1: propose candidate groups ---
    propose_result = await asyncio.to_thread(
        client.complete, _CLUSTER_PROMPT, json.dumps(topics), 4000, {"type": "json_object"}, 0.0,
    )
    try:
        groups = json.loads(propose_result.strip()).get("groups") or []
    except json.JSONDecodeError:
        print("Proposal call returned truncated/invalid JSON (likely hit its token budget) - "
              "nothing was written. Safe to just re-run.")
        return

    topics_lower = {t.lower(): t for t in topics}
    candidate_pairs = []
    for group in groups:
        canonical = group.get("canonical")
        aliases = group.get("aliases") or []
        if not canonical or canonical.lower() not in topics_lower:
            continue
        canonical = topics_lower[canonical.lower()]
        for alias in aliases:
            if alias.lower() in topics_lower:
                candidate_pairs.append((canonical, topics_lower[alias.lower()]))

    if not candidate_pairs:
        print("No candidate groups proposed - nothing to verify or write.")
        return
    print(f"\n{len(candidate_pairs)} candidate pair(s) proposed - verifying each...")

    # --- Call 2: verify every candidate pair in its OWN isolated call,
    # using a real content snippet per name as evidence, not the bare
    # name strings. One call per pair, not one batched call for all of
    # them - confirmed necessary, not just more expensive-for-its-own-
    # sake: the SAME prompt, tested on the Immigration Filing/Immigration
    # Case Review pair alone, correctly confirmed it - batched together
    # with 36 other pairs in one call, that exact pair was wrongly
    # rejected again, and a genuinely different wrong pair (Immigration
    # Case Review/Immigration Law, a category-level mismatch) was wrongly
    # confirmed instead. That's cross-contamination between judgments
    # inside one batched call, not a wording problem - "judge each pair
    # independently" in the instructions does not actually make a single
    # model call treat them independently in practice. Isolating each
    # pair into its own call removes that risk structurally rather than
    # trusting a batching instruction to hold.
    names_needing_snippets = sorted({name for pair in candidate_pairs for name in pair})
    snippets = {name: await _sample_snippet(name) for name in names_needing_snippets}

    async def _verify_one(canonical: str, alias: str) -> bool:
        canonical_detail = snippets.get(canonical, "")
        alias_detail = snippets.get(alias, "")
        # Reject outright, before ever asking the LLM, when both snippets
        # are the SAME string - found live (2026-10): "Sales"/"Sales
        # Workshop" and "Technology"/"Technology Workshop" each got
        # literally identical evidence back (a bare, generic subject
        # line this session's much earlier synthetic test batch repeats
        # across many different real senders/contexts, e.g. "Discussion:
        # Sales"), and the model confirmed both pairs anyway - it has no
        # real way to judge "same specific subject" from two inputs it
        # cannot actually tell apart, and defaulted toward confirming
        # rather than refusing. Judging sameness from indistinguishable
        # evidence isn't a real verification, it's a coin flip wearing a
        # verification's clothes - reject it the same as missing evidence.
        if canonical_detail and canonical_detail == alias_detail:
            return False
        # Reject outright, same reasoning, when EITHER snippet (even if
        # the two differ) is a bare, generic placeholder rather than real
        # content - found live (2026-10): "Personal Finance" <- "Budgeting"
        # and "Technology" <- "Cloud Migration" both got confirmed even
        # though one side's real content ("moved 15k from the brokerage
        # into the money market fund"; a real Nimbus Cloud vendor-
        # migration note) was clearly unrelated to the other side's bare
        # "Discussion: Personal Finance"/"Discussion: Technology"
        # placeholder - a thin, generic snippet reads as compatible with
        # ANYTHING to the model rather than correctly being treated as
        # not enough evidence to confirm anything. Same known pattern
        # topics.py's own docstring already flagged independently ("a
        # bare subject...still read as too thin").
        if not canonical_detail or canonical_detail == f"Discussion: {canonical}":
            return False
        if not alias_detail or alias_detail == f"Discussion: {alias}":
            return False
        pair_input = [{
            "canonical": canonical, "canonical_detail": canonical_detail,
            "alias": alias, "alias_detail": alias_detail,
        }]
        try:
            result = await asyncio.to_thread(
                client.complete, _VERIFY_PROMPT, json.dumps(pair_input), 500, {"type": "json_object"}, 0.0,
            )
            verdicts = json.loads(result.strip()).get("verdicts") or []
            return bool(verdicts) and bool(verdicts[0].get("same_subject"))
        except Exception:
            return False

    verdict_results = await asyncio.gather(*(_verify_one(c, a) for c, a in candidate_pairs))
    confirmed_pairs = [pair for pair, ok in zip(candidate_pairs, verdict_results) if ok]
    rejected = [pair for pair, ok in zip(candidate_pairs, verdict_results) if not ok]
    for c, a in rejected:
        print(f"  REJECTED (not the same specific subject): {a!r} vs {c!r}")

    if not confirmed_pairs:
        print("\nNo pair survived verification - nothing to write.")
        return

    # --- Consistency check: an alias claimed by >1 distinct canonical is
    # a contradiction, not a judgment call - drop it from every group
    # rather than silently picking one side. ---
    canonicals_by_alias = defaultdict(set)
    for canonical, alias in confirmed_pairs:
        canonicals_by_alias[alias].add(canonical)
    conflicting_aliases = {alias for alias, cs in canonicals_by_alias.items() if len(cs) > 1}
    for alias in conflicting_aliases:
        print(f"  CONFLICT (claimed by multiple canonicals: {sorted(canonicals_by_alias[alias])!r}) - dropping {alias!r} entirely")

    final_pairs = [(c, a) for c, a in confirmed_pairs if a not in conflicting_aliases]

    # A canonical name itself must never be dropped as someone else's
    # alias either - same contradiction, just the other direction.
    all_canonicals = {c for c, _ in final_pairs}
    final_pairs = [(c, a) for c, a in final_pairs if a not in all_canonicals or a == c]

    if not final_pairs:
        print("\nEverything that survived verification was also conflicting - nothing to write.")
        return

    rows_to_insert = []
    seen_aliases = set()
    by_canonical = defaultdict(list)
    for canonical, alias in final_pairs:
        by_canonical[canonical].append(alias)
    for canonical, aliases in sorted(by_canonical.items()):
        print(f"  CONFIRMED: {canonical!r} <- {sorted(aliases)!r}")
        for name in [canonical] + aliases:
            if name in seen_aliases:
                continue
            seen_aliases.add(name)
            rows_to_insert.append({
                "user_id": user_id, "canonical_topic": canonical, "alias": name,
                "created_by": "normalize_topic_names",
            })

    async with db_manager.session() as session:
        for row in rows_to_insert:
            stmt = pg_insert(TopicAlias).values(**row).on_conflict_do_nothing(
                index_elements=["user_id", "alias"],
            )
            await session.execute(stmt)
        await session.commit()
    print(f"\nWrote {len(rows_to_insert)} alias row(s) across {len(by_canonical)} confirmed group(s).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cluster a user's real topic names into alias groups.")
    parser.add_argument("user_id", type=uuid.UUID, help="The user's UUID to run this for.")
    args = parser.parse_args()
    asyncio.run(main(args.user_id))
