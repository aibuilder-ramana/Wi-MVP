# ChangeNotice

One thing that changed and needs the expert's eyes: "Your twin now answers something differently. Check it."

- Card: `surface-card`, `border-subtle`, `radius-xl`, `shadow-lift`, 16px padding. A 44px `tint-blue` icon tile with a
  `SparkleIcon` in `brand-blue`, the title in `label` / `ink`, the detail (the question, the source) in `body` /
  `text-secondary`, and one quiet `TextAction` ("Check it").
- One card per change; newest first. The action is quiet, not a filled button: checking is a suggestion, not the
  screen's main job.
- Not a Callout (privacy or consent) and not an InfoCard (empty screen). It is only for a change the expert's twin
  produced after learning something new, and it goes away once the expert confirms or corrects it.
