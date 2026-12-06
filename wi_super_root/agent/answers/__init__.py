"""Answering a question - everything behind the get_answer tool
(agent/tools/answers/get_answer_tool.py), which only receives the model's
call:

    run.py          answer(): the steps, in order, until one has the reply
    steps/          one file per step (its __init__ lists the order):
                    already asked? -> clarify first -> score -> follow-up
                    -> write the answer -> the plan offer
    criticality/    the wi-criticality score of the complete question
    write/          how the answer is written: research.py + exa.py (deep,
                    with sources) or web_search.py (the quick answer)
    plan.py         the buttons around an answer: Just suggest, Make it a
                    plan, the weekly check-in

Clarification itself is agent/clarify/question.py (shared with the other
use cases).
"""
