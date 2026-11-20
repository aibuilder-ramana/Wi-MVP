"""Runs golden_dataset.json against the real, live query pipeline and
grades each answer - the piece that makes the golden set an actual test
instead of just a written spec. Run this on the wi-super-root container
(needs wi_super_root.query + Postgres access), AFTER the staged data has
actually been ingested - before that, every case will correctly fail
since there's nothing in the graph yet.

Usage: python3 run_golden_tests.py [--limit N]

Deliberately uses plain relative paths (not the source_data/output
layout the local build_*.py scripts use) - this file gets transferred
standalone to /tmp on the container (matching this session's established
transfer pattern), so golden_dataset.json needs to be copied alongside
it into that same /tmp directory, not nested in subfolders that won't
exist remotely.

Two grading paths:
  - "ingestion_noise_check" cases: checked directly against
    ingestion_item_events (was this raw_item skipped or not), no LLM
    judge needed - it's a factual DB lookup.
  - everything else: calls answer_query() for real (repeat_count times
    if set, else once), then an LLM judge compares the answer(s) against
    expected/pass_criteria. Repeated cases also get a consistency
    verdict, since one correct run doesn't prove the pipeline is
    reliable - the whole reason this session added repeat testing.
"""
import asyncio
import json
import sys
import uuid

from sqlalchemy import text

from wi_common.db.session import db_manager
from wi_rag.answer import answer_query

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")

_JUDGE_SYSTEM_PROMPT = (
    "You are grading a personal assistant's answer against a known-correct expectation. "
    "You will be given the question, the expected facts, the pass criteria, and the actual "
    "answer(s) the assistant gave (possibly more than one, from repeated identical calls).\n\n"
    "The PASS CRITERIA is the only pass/fail rule - grade strictly and only against what it "
    "actually says. The EXPECTED FACTS are supporting reference data to check the answer's "
    "factual accuracy against (e.g. confirming a paraphrase isn't fabricated or wrong) - they "
    "are not a checklist of fields the answer must literally contain. If the pass criteria "
    "doesn't mention a detail (a date, an exact quote, a specific number), the answer omitting "
    "that detail is NOT a failure reason, even if that detail happens to appear in the expected "
    "facts. Never invent an additional requirement the pass criteria doesn't state.\n\n"
    "Judge two things:\n"
    "1. CORRECTNESS: does each answer satisfy the pass criteria, exactly as written? Partial "
    "credit is not a pass - missing a fact the pass criteria actually requires, or including a "
    "fabricated one, is a FAIL.\n"
    "2. CONSISTENCY (only if more than one answer is given): do the answers substantively agree "
    "with each other (same core facts), or do they meaningfully diverge?\n\n"
    "Respond with a single JSON object, no markdown fences: "
    '{"verdict": "PASS" or "FAIL" or "PARTIAL", "consistent": true or false or null (null if only '
    'one answer was given), "reason": "one short sentence"}'
)


async def _judge(question: str, expected: dict, pass_criteria: str, answers: list) -> dict:
    from llm_gateway.clients import build_client
    from llm_gateway.usage import Feature, LLMUsage
    from wi_rag.answer.config import get_settings

    cfg = get_settings().llm
    client = build_client(cfg.provider, cfg.fast_model or cfg.model, cfg.api_key, cfg.base_url, usage=LLMUsage(Feature.INTERNAL_SCRIPT))
    prompt = (
        f"Question asked: {question}\n\n"
        f"Expected facts: {json.dumps(expected)}\n\n"
        f"Pass criteria: {pass_criteria}\n\n"
        f"Actual answer(s) received ({len(answers)} call(s)):\n"
        + "\n---\n".join(f"[{i+1}] {a}" for i, a in enumerate(answers))
    )
    result = await asyncio.to_thread(
        client.complete, _JUDGE_SYSTEM_PROMPT, prompt, 200, {"type": "json_object"}, 0.0,
    )
    try:
        return json.loads(result.strip())
    except Exception:
        return {"verdict": "FAIL", "consistent": None, "reason": f"judge returned unparseable output: {result[:200]}"}


async def _check_ingestion_noise(case: dict) -> dict:
    """Positive check first: does the graph actually contain an episode
    with this exact amount + merchant (proof it was ingested, not just
    absence of a SKIPPED row - item_title's exact format for a
    successfully-ingested item isn't guaranteed to equal the raw
    message ID, so a title-based lookup alone would be unreliable for
    the pass case, only for confirming a skip).
    """
    raw_item_id = case["expected"]["raw_item_id"]
    merchant = case["expected"]["merchant"]
    amount = case["expected"]["amount"]

    from wi_rag.graph import get_graph_service
    from wi_rag.graph.service import group_id_for_user

    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (ep:Episodic {group_id: $group_id}) "
        "WHERE toLower(ep.content) CONTAINS toLower($merchant) AND ep.content CONTAINS $amount "
        "RETURN count(ep) AS c",
        group_id=group_id, merchant=merchant, amount=f"{amount:.2f}",
    )
    found_in_graph = records[0]["c"] > 0
    # Do NOT close gs here - it's a shared singleton (get_graph_service()),
    # closing it breaks every later case that needs the graph (crashed the
    # whole run once already: "Driver closed" on the very next noise-check
    # case). The connection is closed once at the very end of main().

    async with db_manager.session() as session:
        skipped_rows = (await session.execute(text(
            "SELECT error_message FROM ingestion_item_events "
            "WHERE user_id = :uid AND status = 'SKIPPED' AND item_title = :raw_id"
        ), {"uid": USER_ID, "raw_id": raw_item_id})).mappings().all()

    if found_in_graph:
        return {"verdict": "PASS", "reason": "found in graph - was ingested, not skipped"}
    if skipped_rows:
        return {"verdict": "FAIL", "reason": f"wrongly SKIPPED: {skipped_rows[0]['error_message']}"}
    return {"verdict": "FAIL", "reason": "not found in graph and no matching SKIPPED record either - inconclusive, check manually"}


async def run_case(case: dict) -> dict:
    if case["type"] == "ingestion_noise_check":
        result = await _check_ingestion_noise(case)
        return {**case, "result": result, "answers": []}

    repeat_count = case.get("repeat_count", 1)
    answers = []
    for _ in range(repeat_count):
        try:
            answer = await answer_query(USER_ID, case["question"])
        except Exception as e:
            answer = f"ERROR: {type(e).__name__}: {e}"
        answers.append(answer)

    judged = await _judge(case["question"], case["expected"], case["pass_criteria"], answers)
    return {**case, "result": judged, "answers": answers}


async def main():
    limit = None
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    skip_special = "--skip-special-ingestion" in sys.argv

    with open("golden_dataset.json") as f:
        golden = json.load(f)

    # Runs exactly ONE case and prints its result as the last stdout line -
    # added so the whole suite can be driven case-by-case from outside
    # this container (each railway ssh call is short-lived and immune to
    # this container's own frequent restarts, unlike one long-running
    # background process whose /tmp progress file gets wiped along with
    # it every time - found the hard way, 2026-09).
    if "--case-id" in sys.argv:
        case_ids = sys.argv[sys.argv.index("--case-id") + 1].split(",")
        by_id = {c["id"]: c for c in golden}
        for case_id in case_ids:
            case = by_id.get(case_id)
            if case is None:
                print("RESULT_JSON:" + json.dumps({"id": case_id, "result": {"verdict": "FAIL", "reason": "no such case"}}))
                continue
            try:
                result = await run_case(case)
            except Exception as e:
                result = {**case, "result": {"verdict": "FAIL", "reason": f"CRASHED: {type(e).__name__}: {e}"}, "answers": []}
            print("RESULT_JSON:" + json.dumps(result, default=str), flush=True)
        from wi_rag.graph import get_graph_service
        await get_graph_service().close()
        return

    special_cases = [c for c in golden if c.get("requires_special_ingestion")]
    if special_cases:
        if skip_special:
            print(f"Skipping {len(special_cases)} cases needing special ingestion "
                  f"(--skip-special-ingestion passed).\n")
            golden = [c for c in golden if not c.get("requires_special_ingestion")]
        else:
            print(f"NOTE: {len(special_cases)} cases require ingest_reschedule_sequences.py "
                  "to have been run first (a separate, sequential ingestion step - see its "
                  "docstring). If that hasn't happened yet, these will fail for a reason "
                  "unrelated to the query pipeline itself. Pass --skip-special-ingestion to "
                  "exclude them from this run.\n")

    if limit:
        golden = golden[:limit]

    results = []
    for i, case in enumerate(golden, 1):
        print(f"[{i}/{len(golden)}] {case['id']} ({case['type']})...", flush=True)
        try:
            result = await run_case(case)
        except Exception as e:
            result = {**case, "result": {"verdict": "FAIL", "reason": f"CRASHED: {type(e).__name__}: {e}"}, "answers": []}
        results.append(result)
        print(f"  -> {result['result'].get('verdict')}: {result['result'].get('reason', '')[:120]}", flush=True)
        # Write after every case, not just at the end - one crash used to
        # silently discard all prior progress since this only ran once at
        # the very end.
        with open("golden_test_results.json", "w") as f:
            json.dump(results, f, indent=2, default=str)

    from wi_rag.graph import get_graph_service
    await get_graph_service().close()

    passed = sum(1 for r in results if r["result"].get("verdict") == "PASS")
    failed = [r for r in results if r["result"].get("verdict") != "PASS"]
    inconsistent = [r for r in results if r["result"].get("consistent") is False]

    print(f"\n=== SUMMARY: {passed}/{len(results)} passed ===")
    if failed:
        print(f"\nFAILURES ({len(failed)}):")
        for r in failed:
            print(f"  [{r['type']}] {r['id']}: {r['result'].get('reason', '')[:150]}")
    if inconsistent:
        print(f"\nINCONSISTENT ACROSS REPEATS ({len(inconsistent)}):")
        for r in inconsistent:
            print(f"  [{r['type']}] {r['id']}")
    print("\nFull results written to golden_test_results.json")


asyncio.run(main())
