# Wi Super Root - the WhatsApp Query Endpoint

This is the service that answers when you text Wi on WhatsApp. It does not
send emails, create calendar events, or take any other action on your
behalf yet - it only reads what `wi_connectors` has already put into the
knowledge graph and answers your question from that. (The "agent" that can
actually *do* things is a planned future piece, not this.)

## How it works, step by step

Let's say you text Wi: **"what do I owe right now"**

1. **Classify the question** (`step01_classify_intent.py`) - a quick LLM
   call sorts your message into one of four buckets:
   - `PERSONAL_QUESTION` - about your own data (this example)
   - `GENERAL_QUESTION` - general knowledge, e.g. "what's the capital of France"
   - `WRITE_ACTION` - asking Wi to *do* something (not supported yet - you
     get a clear "I don't support write actions" reply)
   - `UNCLEAR` - a greeting or gibberish with nothing to look up

2. **Pull out keywords, dates, and likely categories**
   (`step02_extract_keywords_and_dates.py`) - three more quick LLM calls, run
   in parallel:
   - Any specific named things in the question ("Amazon", "my landlord") -
     none here, since "what do I owe" doesn't name anyone specific.
   - Any date range implied ("last week", "since Monday") - none here.
   - Which of the graph's 16 categories (see `wi_connectors`'s README) are
     probably relevant - for this question, almost certainly `Transaction`
     and maybe `Account` (bills/subscriptions), not `Event` or `Booking`.
     This is used to narrow the search later so it doesn't waste time
     digging through your calendar for a money question.

3. **Try the fast path first** (`step03_retrieve_by_keyword.py`) - if any
   specific names were found in step 2, do a quick, cheap keyword search for
   them before running the expensive full search. Skipped here (no names
   were found), but for a question like "what did Amazon charge me" this
   step alone often finds the answer without needing step 4 at all.

4. **Full hybrid search, if the fast path didn't find enough**
   (`step04_retrieve_fallback_ranked_search.py`) - this is the real engine.
   See "What 'hybrid search' actually means" below for the full explanation;
   in short, it searches your graph four different ways at once and merges
   the results. It's also where the category guess from step 2 gets used:
   the search is first tried scoped to just `Transaction`/`Account`, and
   only falls back to an unscoped search across everything if that comes up
   empty - so a wrong guess never costs you the answer, only a few hundred
   milliseconds.

5. **Turn raw graph results into readable context**
   (`step05_build_context_sections.py`) - the search in step 4 returns raw
   database objects (nodes, edges, episodes, communities). This step turns
   them into four plain-language sections:
   - **Facts** - specific relationships, e.g. "paid ₹500 to Amazon (date:
     Sept 15)"
   - **Entities** - a person/place/thing plus its accumulated summary, e.g.
     "Amazon: has received 3 payments this month, most recently ₹500..."
   - **Messages** - the actual original text of a specific email, for when
     the question needs to know what something *said*, not just facts
     extracted from it
   - **Communities** - a broader summary spanning a whole cluster of related
     facts, useful when no single fact/entity fully answers a broad question

6. **Write the actual answer** (`step06_synthesize_answer.py`) - all four
   sections above get handed to an LLM with strict instructions: answer only
   from this context, never from outside knowledge, lead with the direct
   answer, use bullet points for multiple items, and if the context doesn't
   really answer the question, say so rather than guessing. For "what do I
   owe," this might produce: *"You have ₹1,200 in open bills: ₹500 to
   Amazon (due Sept 20) and ₹700 electricity bill (due Sept 25)."*

7. **Fallbacks, if nothing above produced an answer:**
   - `GENERAL_QUESTION` → `step07_general_knowledge_fallback.py` answers
     directly from the LLM's own knowledge (no graph search at all - "what's
     the capital of France" doesn't need your Gmail).
   - Still nothing → `step08_not_found_fallback.py` gives a plain "I don't
     have any information about that yet" instead of staying silent.

Every step reads and writes one shared object, `QueryContext` (`context.py`)
- this is how step 5 can use what step 2 found, without every step needing
to know about every other step directly. The steps run in a fixed order
(`steps/__init__.py`) and stop as soon as any step sets `ctx.answer`.

## What "hybrid search" actually means (plain-language version)

Step 4 above doesn't just do one kind of search - it runs four different
techniques *at once* and combines the results. Here's each one, in plain
terms:

- **Keyword matching (BM25)** - basically a smart Ctrl+F. Finds facts
  containing the same important words as your question. Good when you use
  the same words the data uses (e.g. "Amazon" will find facts mentioning
  Amazon), but misses things phrased differently.

- **Meaning matching (embeddings / cosine similarity)** - every fact and
  every question gets converted into a list of numbers that represent its
  *meaning*, not its exact words. Two pieces of text about the same idea
  land close together in that number-space even with zero words in common -
  e.g. "I'm low on funds this month" and "spending is tight" would match
  even though they share no keywords. This is what catches what keyword
  matching misses.

- **Connection matching (graph traversal / BFS)** - once a few directly
  relevant facts are found, this step also looks at what's *directly
  connected* to them in the graph (same person, same event, same company),
  since related information tends to cluster together. This is the one
  technique that's only possible *because* the data is a graph and not a
  flat table.

- **Final reranking (cross-encoder)** - after the three methods above
  produce a shortlist of candidates, an actual LLM call reads your question
  side-by-side with each candidate and scores how relevant it really is,
  then sorts by that score. This is the slowest and most accurate step, so
  it only runs on the shortlist (a handful of candidates), never on your
  whole graph.

All four are already wired together as one Graphiti "recipe"
(`COMBINED_HYBRID_SEARCH_CROSS_ENCODER`, used in
`wi_consumers/wi_rag/graph/service.py`'s `search()` method) - this isn't
something built from scratch here, it's Zep/Graphiti's own recommended
combination for exactly this kind of question-answering use case.

**Where the 16-category ontology fits in:** hybrid search normally looks
across your *entire* graph. Passing `node_labels=["Transaction", "Account"]`
(step 4, described above) tells it "only look at nodes in these categories"
- same four techniques, just applied to a smaller, more relevant slice of
the graph, which improves both speed and precision for questions where the
category is obvious upfront.

## Why the answer sometimes takes a while to arrive

A real graph search + LLM synthesis can take anywhere from a few seconds to
over a minute. Twilio's webhook (the thing that calls this service every
time you send a WhatsApp message) expects a response within about 15
seconds, or it considers the request failed. So instead of trying to
compute the real answer inside that window, `whatsapp_webhook`
(`main.py`) does this:

1. Immediately reply with a TwiML acknowledgment - *"On it — give me a
   moment and I'll message you back with the answer."* This satisfies
   Twilio's timeout.
2. In the background (`_answer_and_reply`), actually run the query pipeline
   above, however long it takes.
3. Once it's done, send the real answer as a brand new outbound WhatsApp
   message via Twilio's REST API (`whatsapp_sender.py`), not as a reply to
   the original webhook.

Every attempt - success, failure, or "this number isn't linked to a Wi
account" - gets logged as a `QueryEvent` row (`_record_query_event`), which
is what powers the "WhatsApp queries" section of the internal monitoring
dashboard (`wi_web_service`'s `/internal/dashboard`).

## Configuration

Environment variables (in `.env`):
```bash
# Database (read-only from this service's perspective - wi_connectors owns writes)
DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/wi

# Neo4j (same graph wi_connectors writes to)
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=password

# LLM - powers every classification/extraction/synthesis call in the
# pipeline above. See llm_gateway/clients/llm_client.py.
ANTHROPIC_API_KEY=your_key
LLM_GATEWAY_MODEL=claude-opus-5

# Twilio - verifying inbound webhooks AND sending the real answer back
TWILIO_ACCOUNT_SID=your_sid
TWILIO_AUTH_TOKEN=your_auth_token
TWILIO_FROM_NUMBER=whatsapp:+1415XXXXXXX
TWILIO_VALIDATE_SIGNATURES=true

# Where /login lives - used in the "this number isn't linked yet" message
WEB_SERVICE_URL=https://beta.getwi.app
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|--------------|
| `GET` | `/health` | Health check |
| `POST` | `/webhooks/whatsapp` | Twilio calls this on every inbound WhatsApp message |

## File map

```
main.py                  FastAPI app - the webhook, Twilio signature check,
                          the ack-then-reply-later flow
whatsapp_sender.py        Sends the real answer via Twilio's REST API
prompts.py                Every LLM prompt used by the pipeline, in one place
query/
  context.py               QueryContext - shared state passed between steps
  helpers.py                One function per LLM/graph call (no pipeline
                             awareness - steps decide the order)
  __init__.py                answer_query() - runs the pipeline end to end
  steps/
    step01_classify_intent.py
    step02_extract_keywords_and_dates.py
    step03_retrieve_by_keyword.py
    step04_retrieve_fallback_ranked_search.py
    step05_build_context_sections.py
    step06_synthesize_answer.py
    step07_general_knowledge_fallback.py
    step08_not_found_fallback.py
```

To change what the pipeline does (add a step, reorder one, remove one), see
`query/steps/__init__.py` - each step is one file, and `PIPELINE` there is
the ordered list that `answer_query()` runs.
