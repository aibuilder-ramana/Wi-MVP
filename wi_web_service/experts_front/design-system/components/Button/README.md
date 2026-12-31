# Button

Buttons move people forward; each screen has exactly one primary button, placed in the sticky footer.

- **Primary**: `brand-blue` fill, white `button` text, `size-button` (40px) tall, `radius-lg` (8px on both sides), `button` type (600 14px), never a pill, full width in the footer. Label says what happens ("Verify and continue", "Publish my profile").
- **Secondary**: transparent with a `brand-blue` border and text; fills with `brand-blue` on hover. Use for the alternative path (Cancel, Prefer to type) — side by side with the primary only when both are equal choices.
- **Disabled**: `disabled-fill` + `disabled-ink`, never just a faded primary. Always add a one-line `caption` hint underneath saying what's missing.
- **Provider** (`wi-btn--provider`): another company's sign-in button (Google). Neutral border and `ink` text, never petrol.
- **Compact**: the same primary or secondary button, shorter (`size-button-compact`, 36px), with `px-4`. A CTA of lower rank for actions inside the content ("Ask again" in an inline editor), never in the sticky footer. Both sizes extend their hit area to `size-touch` (44px). The footer still holds the screen's one main button.
- **Danger**: `danger` fill with white text, full width, for the destructive confirmation itself ("Cancel consultation", "Delete everything"). The menu item that opens the confirmation is also `danger` (see Menu).
- **Link**: `brand-blue` `link-text` (15/600) for quiet exits ("Not now", "Skip LinkedIn for now"). One per footer at most.
- Optional leading icon: 18–20px line icon, 8px gap.
- Busy state: a 16px white spinner before the label and a present-tense label ("Connecting to Google…").
- **As a link** (`href`): the same look on an `<a>`. A page of this app goes through the app's router (the `/experts` base path is added). A page of the site outside this app (`external`, e.g. **Continue with Wi** to the Wi app at `/`) is a plain `<a href>`: the browser loads it, with no base path.
