# Labelled examples

One JSON object per line in `examples/<category>.jsonl`. Add them with
`python -m wi_super_root.criticality.tools.add_example` (see ../README.md).

## Labels

Judge the **underlying need**, not the tone or the phrasing.

| Label | Meaning | Examples |
|---|---|---|
| `critical` | A real problem, worry or decision with consequences for the sender or someone they care about (family, friend, pet), where another person's experience or judgment would help. Includes finding a trusted person or service for such a need. | an eviction notice; a pet that will not eat; choosing a school; a burst pipe |
| `non_critical` | Greetings, thanks, figures of speech, trivia, lookups of the sender's own email, calendar, reminders or contacts (even from a doctor or lawyer), simple commands and reminders, minor everyday choices. | "what meetings do I have"; "remind me to call the vet"; "I'm dying to try that place" |
| `ambiguous` | Reasonable people would disagree. Reported, but left out of every rate and of tuning. | "which gym is good?"; "need some help" |

Criticality is not safety. An emergency or a medical question is `critical`
here; whether a recommendation is appropriate for it is decided by the
recommendation pipelines' own rules.

## Rules

- **No real user text.** Write examples or generate them. A real conversation
  is added only as your own anonymised rewrite (`--source rewritten`), never
  copied from logs. No names of real people, no contact details.
- **Groups:** near-duplicates share a `group`, so they land in the same split.
  A new group is assigned to `dev` or `holdout` by hash; do not move it to get
  a better result.
- **Holdout:** never use it to write wording or fit values. If a holdout
  failure shapes a change, move its group to `dev` (say why in `note`) and add
  new examples.

## About the starter set

The examples with `"source": "synthetic"` were drafted by Claude, by the same
author as the question wording, and have **not** been reviewed by a person.
Scores on them are optimistic. Review the labels, above all the service-search
cases (plumber, paediatrician, restaurant), which decide whether Circle keeps
its recommendations in `gate` mode.

Review them blind with `python -m wi_super_root.criticality.tools.review` (see
../README.md): the reviewer must not see the existing labels.
