# ToTeachRow

One thing the twin got wrong or has to review, in the **To teach** section at the top of Twin.

- `surface-card`, `radius-xl`, 1px `border-subtle`, 14px padding; the sentence in `body` / `ink`, the action at the right.
- The action is a `TextAction` (`brand-blue`, 13/600): **Teach** (open the correction sheet with that question), **Review** (open the source) or **Check** (open the changed-answer sheet).
- The full sentence carries the context; the row never truncates it to one line. Max three rows, one per item; the total count is the Twin tab's badge.
- A question leaves the list when the expert corrects it or dismisses it; the screen decides, the row only renders.
