# ScreenHeader

The top of every onboarding screen: the 28px Wi logo, the header label and a progress bar.

- Label in `header-title` / `ink`. Don't repeat the label as the page title.
  - "Join Wi as an expert": mobile number and code.
  - "Building Your Wi": from Google through the AI twin.
  - Then the step's own name: "Set your consultations", "Your profile is ready", "Get verified", "Get paid".
  - "Expert area": the expert's hub after onboarding (no progress bar).
  - **Title only, no logo** (`logo={false}` in React): the tab screens of the chats area, "Twin", "Profile", "Settings". The Wi logo goes only in the chat list's own header (ChatListHeader).
- **Back arrow** (`onBack`): replaces the logo with a 44px arrow (`aria-label` "Back" by default); the expert's profile uses it to go back to the chat. Title only, like the tab screens.
- **⋮ menu** (`menuItems`): a 44px `Menu` on the right, at the end of the title line. No items, no ⋮. It is never the screen's main action and never a state (see Menu).
- Progress bar: 6px, `border-subtle` track, `brand-blue` fill, rounded. No "02 / 10" counters.
- Sits under a white bar with a close (×) button and the address (beta.getwi.app/signup) in mockups.
