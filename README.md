# Wi-MVP

Wi — a personal AI assistant app ("We" + "AI" → "Wi"). This repo holds the whole project: the
Android app, the on-device AI layer, the minimal backend, and the design source it was built from.

**Start with [CRITERIA.md](CRITERIA.md).** It's the binding tech-stack decision record for this
project — every future change should follow it, and it explains *why* the stack is split the way
it is (short version: privacy-by-architecture — user data and its embeddings never leave the
phone).

## Layout

```
CRITERIA.md         Standing tech-stack rules — read this first
design/              As-imported copy of the Claude Design source (Wi-MVP.dc.html) — don't hand-edit
docs/screens.md       Screen-by-screen behavior spec, ported from the design file
storage/schema.sql    Canonical on-device SQLite schema (Room tables + the sqlite-vec table)
mobile/android/        Kotlin, Jetpack Compose — the Android app (see below)
applications/wi_agent/ Python — on-device AI layer, embedded into the app via Chaquopy
services/backend/      Java, Spring Boot — minimal backend (push trigger + remote config only)
```

## Mobile app (`mobile/android`)

A standard Gradle/Android Studio project — open `mobile/android/` directly in Android Studio.

- Requires an Android SDK. Android Studio will create `local.properties` (gitignored) pointing at
  it automatically on first open; alternatively set `ANDROID_HOME`.
- The Gradle wrapper is checked in (`./gradlew`), pinned to Gradle 8.9. Android Studio will likely
  suggest an AGP/Gradle/Kotlin upgrade on first open — accepting it is expected and safe (see the
  version-pinning note atop `mobile/android/build.gradle.kts`).
- The Chaquopy plugin embeds `applications/wi_agent` straight from its own directory
  (`chaquopy.defaultConfig.sourceSets`) — there's no separate copy to keep in sync.
- Implements all 10 screens/overlays in `docs/screens.md`, backed by Room (chat history, custom
  briefs, user profile persist across restarts — a real improvement over the design mockup's
  in-memory state).

## AI layer (`applications/wi_agent`)

A standalone Python package — testable without Android or an SDK:

```sh
cd applications/wi_agent
python3 -m venv .venv && source .venv/bin/activate   # see note below on which python3
pip install -e ".[dev]"
pytest
```

**Python interpreter note:** use a `python3` whose `sqlite3` build supports
`enable_load_extension()` (required by `sqlite-vec`) — e.g. Homebrew's or Anaconda's. The
python.org/framework build and macOS's `/usr/bin/python3` ship without loadable-extension support
and will fail inside `vector_store.connect()`. See the comment atop `pyproject.toml`.

The LLM call is routed by `llm_client.py`. A verified user BYOK credential uses its selected
Anthropic or OpenAI cloud provider; an absent, unverified, or failing BYOK route falls back to the
existing Wi Control Plane → paired desktop bridge path. Android keeps BYOK credentials in
Keystore-backed encrypted preferences rather than Room, BuildConfig, or source control.

## Backend (`services/backend`)

Maven/Spring Boot:

```sh
cd services/backend
mvn test    # or: mvn spring-boot:run
```

Deliberately thin — see CRITERIA.md §5 for what it's allowed to own.

## What's real vs. simulated

Chat history, custom briefs, and the user profile are genuinely persisted (Room) and the LLM path
is genuinely wired end-to-end (Kotlin → Chaquopy → wi_agent → verified BYOK cloud provider or the
Wi Control Plane/desktop bridge fallback).
OTP verification and the Messages/Contacts import pipeline are faithfully simulated, matching the
original design's own "Demo mockup" framing — see `docs/screens.md` §7 for the full list of what's
intentionally not real yet, and why.
