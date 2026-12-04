"""The questions Wi asks before answering, per topic - written and reviewed
by people, not generated (agent/tools/answers/clarify/in_answer.py uses them).

Each topic has:
- description and examples: how the model recognises it;
- questions, most important first: only facts that change the answer.
  Each has `ask` (the words sent) and `assume` (what Wi uses, and says,
  when the user skips it).

Wi asks once, all questions in one message ("answer what you can - anything
you skip, I'll assume and tell you"), never a second round. How many it
asks depends on how big the request is (MAX_QUESTIONS).

A question that fits no topic is "other": the model writes up to 3
questions itself, and the log records a short generic label for it
(never the user's words), so a kind that keeps coming up can be added here.

To add or change a topic: edit this file; tests/test_clarify_topics.py
checks its shape.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Question:
    key: str
    ask: str
    assume: str


@dataclass(frozen=True)
class Topic:
    key: str
    description: str
    examples: tuple[str, ...]
    questions: tuple[Question, ...]


# How big the request is -> at most how many questions, in the one message.
MAX_QUESTIONS = {"instant": 0, "simple": 1, "multi_step": 4, "goal": 6}
COMPLEXITIES = tuple(MAX_QUESTIONS)

OTHER = "other"
MAX_OTHER_QUESTIONS = 3


def _q(key: str, ask: str, assume: str) -> Question:
    return Question(key, ask, assume)


TOPICS: tuple[Topic, ...] = (
    # --- Plans and decisions -------------------------------------------------
    Topic("trip", "Planning a trip or holiday: where, when, with whom.",
          ("plan a holiday for my family", "weekend getaway ideas", "trip to Kerala in January"), (
              _q("destination", "Where would you like to go?", "2-3 good options within easy reach of their city"),
              _q("days", "When, and for how many days?", "a 3-day weekend in the coming month"),
              _q("people", "How many people - any kids or elders?", "2 adults"),
              _q("budget", "Rough budget?", "mid-range"),
              _q("from_where", "Where will you travel from?", "their city"),
          )),
    Topic("event", "Planning a party, celebration, wedding or other gathering.",
          ("plan my son's birthday party", "organise a bachelor party", "ideas for our anniversary dinner"), (
              _q("occasion_date", "What's the occasion, and when?", "a weekend evening in the coming month"),
              _q("guests", "How many guests?", "about 15 people"),
              _q("budget", "Rough budget?", "mid-range"),
              _q("place", "In which city, at home or at a venue?", "their city, at a venue"),
          )),
    Topic("big_purchase", "Choosing something expensive to buy: a car, phone, laptop, appliance or furniture.",
          ("which car should I buy", "suggest a laptop for me", "best fridge to buy"), (
              _q("budget", "What's your budget?", "the mid-range price band for it"),
              _q("use", "What will you mainly use it for?", "everyday family use"),
              _q("must_haves", "Any must-haves or deal-breakers?", "none in particular"),
          )),
    Topic("home_services", "Repairs, renovation, moving or finding someone to do work at home.",
          ("renovate my kitchen", "find a plumber", "help me move houses"), (
              _q("job", "What exactly needs doing?", "the most common version of the job"),
              _q("home", "What kind of home is it (flat or house, size)?", "a 2-bedroom flat"),
              _q("budget", "Rough budget?", "mid-range"),
              _q("when", "By when?", "within the next few weeks"),
          )),

    # --- Money and legal -----------------------------------------------------
    Topic("health_insurance", "Choosing or changing health insurance.",
          ("help me pick a health insurance plan", "is my health cover enough"), (
              _q("who", "Who should the plan cover?", "them and their spouse"),
              _q("ages", "Their ages?", "early 30s"),
              _q("budget", "Yearly budget for the premium?", "a mid-range premium"),
              _q("conditions", "Any existing health conditions?", "none"),
          )),
    Topic("investing", "Investing or saving money: where to put it and how.",
          ("how should I invest my savings", "where to invest 5 lakh", "start a SIP"), (
              _q("amount", "How much, and is it a lump sum or monthly?", "a lump sum of moderate size"),
              _q("goal_when", "What's it for, and when will you need it?", "long-term wealth, 5+ years"),
              _q("risk", "How comfortable are you with ups and downs (low/medium/high)?", "medium risk"),
          )),
    Topic("tax", "Income tax: filing, saving tax, regimes, notices.",
          ("how can I save tax this year", "old or new regime", "help me file my return"), (
              _q("income", "What kind of income - salary, business, rent, capital gains?", "salary only"),
              _q("regime", "Old or new tax regime, if you know?", "compare both"),
              _q("deductions", "Any investments or deductions already made this year?", "none yet"),
          )),
    Topic("loan_debt", "Taking a loan, managing EMIs or getting out of debt.",
          ("should I take a personal loan", "how to clear my credit card debt", "home loan advice"), (
              _q("what", "What loan or debt, and how much?", "a moderate personal loan"),
              _q("income", "Your monthly income, roughly?", "a typical salaried income"),
              _q("existing", "Any EMIs you already pay?", "none"),
          )),
    Topic("legal_issue", "A legal problem: tenancy, property, consumer, employment or family law.",
          ("my landlord isn't returning my deposit", "my employer hasn't paid me", "property dispute with relatives"), (
              _q("what_when", "What happened, and when?", "it happened recently"),
              _q("papers", "Is there anything in writing (agreement, emails, receipts)?", "a basic written agreement"),
              _q("amount", "How much money is involved, if any?", "a moderate amount"),
              _q("outcome", "What outcome do you want?", "to settle it without going to court"),
          )),

    # --- Health, family and pets --------------------------------------------
    Topic("health_symptoms", "A health problem or symptom that isn't an emergency.",
          ("I've had a mild headache since yesterday", "my back hurts when I sit", "what to do for acidity"), (
              _q("who_age", "Who is it for, and how old are they?", "the user, an adult"),
              _q("since", "Since when, and is it getting better or worse?", "a few days, about the same"),
              _q("conditions", "Any existing conditions or regular medicines?", "none"),
          )),
    Topic("parenting", "A child's health, behaviour, routine, development or care.",
          ("my toddler won't sleep", "my son is struggling at school", "how to handle tantrums"), (
              _q("age", "How old is your child?", "a young child"),
              _q("what_since", "What's happening, and since when?", "it started recently"),
              _q("tried", "Anything you've already tried?", "nothing yet"),
          )),
    Topic("pet_care", "A pet's health, food, behaviour or care.",
          ("my dog keeps scratching his ears", "what should I feed my kitten", "my cat stopped eating"), (
              _q("pet", "What pet, breed and age?", "an adult dog"),
              _q("what_since", "What's happening, and since when?", "it started recently"),
              _q("other_signs", "Any other signs - eating, energy, vomiting?", "none"),
          )),
    Topic("relationships", "A relationship, family or friendship situation.",
          ("my parents and I keep fighting", "how to talk to my partner about money", "a friend stopped talking to me"), (
              _q("who", "Who is involved?", "someone close to them"),
              _q("what", "What's been happening?", "ongoing tension"),
              _q("outcome", "What would you like to happen?", "to resolve it calmly"),
          )),

    # --- Goals (plan, track, measure) ---------------------------------------
    Topic("weight_loss", "Losing weight or changing body composition, over weeks or months.",
          ("help me lose weight", "I want to lose 8 kg", "make me a plan to get fit for my wedding"), (
              _q("now_target", "Your current weight and your target?", "a 5 kg loss"),
              _q("by_when", "By when?", "in about 3 months"),
              _q("health", "Any health conditions or injuries?", "none"),
              _q("routine", "How active are you now, and how do you usually eat?", "lightly active, a typical home diet"),
              _q("diet_type", "Vegetarian, vegan, eggs, non-veg?", "vegetarian"),
              _q("tried", "What have you tried before?", "nothing structured"),
          )),
    Topic("fitness", "Getting fitter or stronger: training for strength, stamina, a run or a sport.",
          ("make me a workout plan", "train for a 10k", "build muscle"), (
              _q("goal", "What's the goal - strength, stamina, an event?", "general fitness"),
              _q("level", "How fit are you now?", "a beginner"),
              _q("time", "How many days a week, and how long each time?", "3 days, 45 minutes"),
              _q("access", "Gym, home equipment, or nothing?", "home, no equipment"),
              _q("injuries", "Any injuries or pain?", "none"),
          )),
    Topic("nutrition", "Eating better: a diet plan, meal ideas, eating for a condition (not mainly weight loss).",
          ("make me a healthy meal plan", "diet for PCOS", "high protein vegetarian meals"), (
              _q("goal", "What's the goal - energy, a condition, muscle, general health?", "general health"),
              _q("diet_type", "Vegetarian, vegan, eggs, non-veg?", "vegetarian"),
              _q("restrictions", "Any allergies or foods you avoid?", "none"),
              _q("cooking", "How much time do you have to cook?", "about 30 minutes a meal"),
          )),
    Topic("job_hunt", "Finding a new job.",
          ("help me find a job", "I want to switch jobs", "get me a PM role"), (
              _q("current", "Your current role and years of experience?", "a mid-level professional"),
              _q("target", "What role are you aiming for?", "a similar role, one level up"),
              _q("where_pay", "Which city or remote, and what salary range?", "their city, a modest raise"),
              _q("timeline", "How soon do you need it?", "within 3 months"),
              _q("status", "Is your resume ready, and have you applied anywhere yet?", "resume needs work, no applications yet"),
          )),
    Topic("interview_prep", "Preparing for interviews (system design, coding, case, behavioural).",
          ("prepare me for system design interviews", "help me crack product manager interviews"), (
              _q("role_level", "Which role and level, at which companies?", "a mid-level role at large tech companies"),
              _q("date", "When is the interview?", "in about 4 weeks"),
              _q("experience", "Your experience so far?", "a few years in the field"),
              _q("weak", "Which areas feel weakest?", "not sure yet"),
              _q("hours", "How many hours a week can you practise?", "about 6 hours"),
          )),
    Topic("career_change", "Moving to a different field or career.",
          ("I want to move into AI", "switch from sales to marketing", "should I quit to start something"), (
              _q("from_to", "From what to what?", "a related field"),
              _q("why_when", "Why, and by when?", "within a year"),
              _q("runway", "Can you study or job-hunt while working, or do you have savings to switch?", "keep working while switching"),
              _q("skills", "Which skills for the new field do you already have?", "some basics"),
          )),
    Topic("learn_skill", "Learning a skill: a language, coding, an instrument, a tool.",
          ("teach me Python", "I want to learn Spanish", "learn guitar"), (
              _q("why", "What do you want to be able to do with it?", "use it at work or day-to-day"),
              _q("level", "Where are you starting from?", "a beginner"),
              _q("hours", "How many hours a week?", "about 5 hours"),
              _q("deadline", "Any deadline?", "no fixed deadline"),
          )),
    Topic("education", "Higher education or admissions: courses, colleges, studying abroad, entrance exams.",
          ("which college should I apply to", "MS in the US or Germany", "prepare for CAT"), (
              _q("student", "Current level and grades?", "a recent graduate with good grades"),
              _q("target", "Which course, and where (country or city)?", "a master's in their field"),
              _q("budget", "Budget for fees and living?", "moderate, with a loan if needed"),
              _q("timeline", "Which intake or exam date?", "the next intake"),
          )),
    Topic("school_choice", "Choosing a school or preschool for a child.",
          ("which school should I put my son in", "good preschools near me"), (
              _q("age", "Your child's age or grade?", "starting primary school"),
              _q("board", "Any board preference (CBSE, ICSE, IB, state)?", "CBSE"),
              _q("budget", "Yearly fee budget?", "mid-range"),
          )),
    Topic("business_growth", "Growing a business or team: sales, marketing, hiring, launching.",
          ("help me build a sales team", "how do I get my first 100 customers", "plan a product launch"), (
              _q("what_who", "What do you sell, and to whom?", "a B2B product to small businesses"),
              _q("now_target", "Where are you now (revenue, team) and where do you want to be?", "early stage, aiming to double"),
              _q("budget", "Budget for this?", "a lean budget"),
              _q("timeline", "By when?", "the next 6 months"),
              _q("leads", "Where do customers come from today?", "founder network and referrals"),
          )),
)

BY_KEY: dict[str, Topic] = {topic.key: topic for topic in TOPICS}
KEYS: tuple[str, ...] = (*BY_KEY, OTHER)


def catalog() -> str:
    """The topic list, as the model reads it."""
    lines = [f"- {t.key}: {t.description} (e.g. {'; '.join(t.examples)}) - details: "
             f"{', '.join(q.key for q in t.questions)}" for t in TOPICS]
    lines.append(f"- {OTHER}: anything that fits none of these")
    return "\n".join(lines)
