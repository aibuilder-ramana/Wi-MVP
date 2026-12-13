# ComingSoon

One tab of the expert area that is not open yet. Not used by any screen today: it was built for D42 (Chats, Twin and
Calendar hidden in onboarding v2) and kept for the next tab that needs it after D44 opened those three again.

- A 56px `tint-blue` circle with the tab's own icon in `brand-blue`, the tab title as `h1` (`display`), then **"Coming soon."** in `body-lg` and **"We'll let you know when it's ready."** in `caption`.
- Centered in the content area, one screen per tab; the header and the tab bar stay (the four tabs are still visible).
- The screen makes no API calls of the hidden feature and opens no realtime stream. Only the session (`useSession`) is read, because the tab bar comes from it.
- Never a disabled button, a fake empty list or a date: it is a promise, not a broken feature.
