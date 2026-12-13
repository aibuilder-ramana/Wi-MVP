# ConnectionBanner

A thin strip right under the header of the chats area that says the live connection is down: "Connecting…".

- `caption` in `warning-ink` on `warning-tint`, a 12px spinner (`currentColor`), centred, full width, 1px `border-subtle` below.
- Shown while the realtime stream is not open (reconnecting, or stopped because too many tabs are open), after a short
  delay so a navigation or a quick reconnect doesn't flash it. Messages typed meanwhile keep their clock until they go out.
- `role="status"`: screen readers hear it once when it appears. One per screen, never inside the content.
