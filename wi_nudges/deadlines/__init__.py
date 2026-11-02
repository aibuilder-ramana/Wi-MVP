"""Nudges Phase 2.a: a due date found in a just-ingested email becomes ONE
question to the user ("want a reminder?"), and a yes becomes an ordinary
private reminder. Modules, in the order an email meets them:

  intake       the Kafka handler: gates, then a stored suggestion
  detect       keyword prefilter, the one model call, validation
  dates        deterministic date reading (the model's date is never trusted)
  plan         when the reminder would fire
  fingerprint  telling a repeat of the same bill from a different bill
  store        every query on deadline_suggestions
  sender       asks the question, crash-safe
  answers      yes / no / details, and the lifecycle sweeps
  texts        every word the user sees
"""
