# ProgressSteps

A short checklist that shows AI or verification work happening, step by step.

- 3–4 steps, each a plain sentence of what's happening ("Searching the web for Priya Sharma").
- States: waiting (empty ring, `text-muted`), working (spinner, `ink`), done (green tick that scales in, `ink`).
- Pair with a pulsing Wi logo above and reveal results (chips) as they're found. Put the list in an `aria-live="polite"` region.
- The next button appears only when all steps are done; never fake long waits in production — steps should reflect real progress.
