# Wi-MVP — Project Criteria

**Status: binding.** This document is the standing technical decision record for Wi-MVP. Every
future feature, refactor, or new module in this project must follow it. If a change requires
deviating from something here, update this file in the same change — don't silently drift.

## 1. Purpose

Wi is a personal AI assistant app ("We" + "AI" → "Wi"). The defining constraint on the whole
stack is **privacy-by-architecture**: a user's messages, contacts, chat history, and anything
derived from them (embeddings included) live only on their device. No layer of this system may
be designed in a way that requires that data to leave the phone.

## 2. Stack

| Layer | Technology | Scope |
|---|---|---|
| Mobile UI | **Kotlin**, Jetpack Compose | Android app, today. See §3 for the iOS plan. |
| Applications | **Python** (`applications/wi_agent`) | LLM prompt orchestration, retrieval over imported personal data, brief generation, import/ingestion pipeline. Runs **embedded on-device inside the Android process via Chaquopy** — not as a network service. See §4. |
| Backend services | **Java** (Spring Boot, `services/backend`) | Only the handful of things that structurally cannot run on-device. See §5. |
| Storage | **SQLite** | The single on-device database file is the only place user data is persisted. Room is the Android access layer. No cloud sync of user content in this MVP. |
| Vector indexing | **sqlite-vec** | Loaded as an extension into the same on-device SQLite file. Used for local RAG over imported messages/contacts. Embeddings never leave the device. |

## 3. Mobile: Android now, iOS later

The mobile app is a plain, single-module Android Compose app — not scaffolded as Kotlin
Multiplatform today. When iOS work actually starts, restructure into a KMP project (shared
`commonMain` module for UI via Compose Multiplatform + state/business logic, `androidApp` and
`iosApp` targets) rather than writing a second, separate implementation. Until then, don't add
speculative multiplatform abstractions — build straightforward Android Compose code.

## 4. Applications layer (Python / Chaquopy)

- Lives in `applications/wi_agent`, a standalone, independently testable Python package (real
  `pyproject.toml`, real `pytest` suite — it must be runnable and tested without Android).
- Integrated into the Android app via the **Chaquopy** Gradle plugin, called from Kotlin through
  `mobile/android/app/.../ai/PythonBridge.kt`. It runs in-process inside the app; it is never
  exposed as a localhost server or external API.
- Owns: the "Wi" system prompt, per-brief prompt construction, markdown-cleanup of model output,
  the sqlite-vec read/write layer (`vector_store.py`), and the (currently simulated) import
  pipeline (`importer.py`).
- The actual LLM call is behind a pluggable interface (`llm_client.py`) with a deterministic
  offline template responder as the default, and a documented path to call a real model API when
  a key is configured. Never hardcode a model call that silently fails offline.

## 5. Backend services (Java / Spring Boot)

`services/backend` is intentionally minimal. It owns only:
- Triggering push notifications (the OS push gateways require a server-side sender).
- Serving remote config (feature flags, non-personal copy/content updates).

It must **never** receive, store, log, or transit user content — no message text, contact data,
chat history, embeddings, or anything derived from them. If a future feature seems to need the
backend to see user content, that's a signal the feature needs an on-device design instead, not
a reason to widen this service's scope.

## 6. Design source of truth

The product UI is designed in Claude Design (claude.ai/design), project id
`31ef2842-e2b8-4fa6-9860-7ede3d684b20`. `design/Wi-MVP.dc.html` is a reference copy as imported —
**do not hand-edit it**. When the mockup changes, re-pull it via the DesignSync tool / design-sync
workflow, diff against the current copy, and port the delta into the Compose screens; don't let
the two drift silently.

## 7. Asset provenance

Mascot, logo, icon, and animation source files are kept in `~/Documents/Wi-Resources`. The design
project's own copies of some assets exceed the design tool's file-read cap (256 KiB) and come
back truncated, so the canonical source for those is Wi-Resources, not a re-fetch from the design
tool. Current mapping (also recorded in `design/assets/`):

| In-app asset | Source file in Wi-Resources | Notes |
|---|---|---|
| `wi_logo` | `Blue_green_logo_202606240028.jpeg` | Wi wordmark |
| `wi_wave` | cropped from `WhatsApp Image 2026-08-06 at 1.43.16 AM.jpeg` | waving pose, cropped out of a 3×2 pose sheet — no standalone source file exists yet |
| `wi_thumbsup` | `WhatsApp Image 2026-08-06 at 2.14.36 AM.jpeg` | direct match |
| `wi_zoom` | `ChatGPT Image Aug 6, 2026, 11_54_46 AM copy.png` | direct match, pre-cropped |
| `wi_transition` (splash gif) | `WeAi_to_Wi_transition_lite.gif` | direct match |

If a standalone "wave" mascot pose is ever exported from Wi-Resources, replace the cropped
version with it.

## 8. Conventions

- Package roots: `com.wi.app` (Android), `com.wi.backend` (Java service), `wi_agent` (Python).
- When porting a new screen or interaction from the design file: port the state shape from the
  `.dc.html` script block first (1:1, including field names where reasonable), then build the
  Compose UI against that state. Don't invent new state shapes that only coincidentally match the
  mockup's behavior.
- Anything the mockup fakes for demo purposes (e.g. simulated import progress, simulated SMS)
  should be called out explicitly in `docs/screens.md` as simulated, with a note on what real
  implementation it's standing in for — not silently presented as if it were real.
