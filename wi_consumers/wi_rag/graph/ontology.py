"""Custom entity/edge ontology for Wi's Gmail/Calendar knowledge graph -
passed into GraphService.add_episode() (see service.py) on EVERY episode,
so its size is a real, repeated cost/latency driver, not a one-time one -
kept as lean as possible without losing real distinguishing signal.

Trimmed 2026-09 from 45 types (16 entities + 29 edges) to 33 (12 + 21):
  - Booking merged into Event (a booking IS an event with a time - only
    added confirmation_number/booking_type, which Event now carries).
  - Preference merged into Topic (Topic's own `category` field already
    served the same purpose - HAS_PREFERENCE now targets Topic directly).
  - Issue/Project (and their ASSIGNED_TO/BELONGS_TO/CONTRIBUTES_TO edges)
    removed entirely - GitHub/Linear-ticket-shaped, a narrow professional-
    tool scenario, not central to a personal assistant.
  - OFFERED folded into NOTIFIED, ASKS_ADVICE_FROM into REQUESTED,
    FORWARDED into SENT - each was a narrow specialization of an already-
    validated-by-real-frequency broader edge, with no structured field
    beyond a generic "detail" string the broader edge's own detail field
    already covers.
  - PAID/BILLED merged into one PAID edge - the two were only ever
    encoding transaction direction, which Transaction's own
    transaction_type field (payment/charge/refund/invoice) already does;
    having both was pure duplication of that one signal.
Medication/HealthCondition were deliberately left alone - narrower than
most of this ontology, but a real feature for the users who need it, not
redundant with anything else here.

Tiered growth (2026-09, see ENTITY_TIERS/EDGE_TIERS below): unreviewed,
fully-automatic schema growth was found to reintroduce the exact
inconsistency problem this ontology exists to prevent (e.g. per-episode
LLM extraction inventing a `category` value instead of using a fixed
bucket). Every type here is one of:
  - "core": foundational, load-bearing for many other types' edges.
    Changing one is a breaking change for everything built on it - treat
    a modification here the same as a migration, never a quick edit.
  - "domain": feature-specific, safe to add a new one of these when a
    real, recurring pattern justifies it - but never redefine an
    existing one's meaning, only add alongside it (same reasoning as the
    2026-09 trim above: merge/remove only after confirming nothing
    real depends on the old shape).
  - "experimental": added but not yet trusted at full scale - validate
    against a small real sample (extraction rate, whether it's actually
    being populated - a type existing in this file guarantees nothing by
    itself, see PushToGraph's entity_types= passthrough) before treating
    it as trustworthy, then reclassify to "domain" once confirmed.
Adding a new entity/edge type must also update whichever extraction
context needs to know to look for it - a type existing here is necessary
but not sufficient; nothing reads these tier labels automatically, they
document intent for whoever changes this file next.
"""
from typing import Dict, Optional, Tuple, Type

from pydantic import BaseModel, Field


class Person(BaseModel):
    """A specific, named individual human - a colleague, family member, friend, service
    provider, or anyone else mentioned by name. Not a generic role or relation (e.g.
    "the manager") unless named."""
    email: Optional[str] = Field(None, description="The person's email address, if known.")
    role: Optional[str] = Field(None, description="The person's job title or role, if mentioned.")
    relationship: Optional[str] = Field(
        None, description="How this person relates to the user, e.g. colleague, family, friend, doctor, client."
    )


class Organization(BaseModel):
    """A specific, named company, institution, government body, or other organization -
    not a generic category like "a bank" or "the government" unless it's actually named."""
    domain: Optional[str] = Field(None, description="The organization's email domain or website, if known.")


class Event(BaseModel):
    """A specific occurrence with a time or date - a meeting, appointment, or booking
    (flight, hotel, restaurant, ticket, medical appointment). Distinct from a Commitment:
    an Event is a scheduled occurrence with a start/end time, not a promised future action."""
    start_time: Optional[str] = Field(None, description="ISO 8601 start time of the meeting/event.")
    end_time: Optional[str] = Field(None, description="ISO 8601 end time of the meeting/event.")
    location: Optional[str] = Field(None, description="Physical location or meeting link, if mentioned.")
    confirmation_number: Optional[str] = Field(
        None, description="Booking/confirmation/reference number, if this event is also a booking (flight, hotel, restaurant, ticket, medical appointment)."
    )
    booking_type: Optional[str] = Field(
        None, description="If this event is a booking, what kind - e.g. flight, hotel, restaurant, ticket, medical appointment."
    )


class Commitment(BaseModel):
    """A specific promise, task, or obligation someone has taken on or been asked to take
    on - e.g. "send the contract by Friday." Distinct from an Event: a Commitment is an
    agreed action with a due date, not a scheduled occurrence with a start/end time."""
    due_date: Optional[str] = Field(None, description="ISO 8601 date the commitment is due, if mentioned.")
    status: Optional[str] = Field(None, description="One of open, done, overdue - only if determinable from context.")
    # Distinct from `status` above: status tracks TASK LIFECYCLE (has the
    # already-agreed thing been done yet), modality tracks whether it was
    # ever actually agreed to in the first place. "I might send it Friday"
    # and "I will send it Friday" both describe the same due_date/owner,
    # but only one is a real commitment - without this, both read as
    # identical facts to the graph.
    modality: Optional[str] = Field(
        None,
        description="One of proposed, promised, confirmed, declined, fulfilled - only if determinable from context.",
    )
    owner: Optional[str] = Field(
        None, description="Who is responsible: 'me' if the user committed to do it, 'other' if it's owed to the user."
    )


class Topic(BaseModel):
    """The subject matter or theme something is about - an activity, interest, or
    category (e.g. "ceramics", "road cycling") rather than a named person, place, or
    organization."""
    category: Optional[str] = Field(
        None, description="A short category for the topic, if evident, e.g. finance, travel, work, health."
    )


class Document(BaseModel):
    """A specific named or referenced file or record - a contract, invoice,
    presentation, spreadsheet, or ticket. Distinct from a Transaction: a Document
    describes or evidences a transaction, it is not the payment/charge itself."""
    document_type: Optional[str] = Field(
        None, description="What kind of document it is, e.g. invoice, contract, presentation, spreadsheet, ticket."
    )
    url: Optional[str] = Field(None, description="A link to the document, if one appears in the text.")


class Location(BaseModel):
    """A specific physical place or address - a city, venue, office, or other named
    location."""
    address: Optional[str] = Field(None, description="A street address or general area, if mentioned.")


class Transaction(BaseModel):
    """A specific financial movement with an amount - a payment, charge, refund,
    receipt, or invoice. Distinct from an Account: a Transaction is a single movement,
    not the ongoing subscription/membership it might be a payment toward."""
    amount: Optional[str] = Field(None, description="The amount involved, as written, e.g. '$49.99'.")
    currency: Optional[str] = Field(None, description="Currency code or symbol, if stated separately from the amount.")
    transaction_type: Optional[str] = Field(
        None, description="One of payment, charge, refund, receipt, or invoice (unpaid, owed) - if determinable."
    )
    due_date: Optional[str] = Field(None, description="For an invoice/bill, when payment is due, if mentioned.")
    reference_number: Optional[str] = Field(
        None, description="Order number, invoice number, or receipt number, if present."
    )


class Account(BaseModel):
    """An ongoing subscription, membership, utility, or login account - the recurring
    relationship a Transaction might be a single payment toward, not the payment itself."""
    account_type: Optional[str] = Field(
        None, description="What kind of account, e.g. subscription, membership, utility, login."
    )
    renewal_date: Optional[str] = Field(None, description="ISO 8601 renewal or expiry date, if mentioned.")


class Shipment(BaseModel):
    """A specific package or delivery in transit - has a tracking number, carrier, or
    delivery status. Distinct from the Transaction that paid for it."""
    tracking_number: Optional[str] = Field(None, description="Package tracking number, if present.")
    carrier: Optional[str] = Field(None, description="Shipping carrier, e.g. FedEx, UPS, USPS, DHL, if mentioned.")
    status: Optional[str] = Field(
        None, description="One of ordered, shipped, out_for_delivery, delivered - if determinable."
    )


class Medication(BaseModel):
    """A specific named drug or prescription someone takes. Distinct from a
    HealthCondition, which is what the medication may be treating."""
    dosage: Optional[str] = Field(None, description="Dose and unit, if mentioned, e.g. '10mg twice daily'.")
    refill_date: Optional[str] = Field(None, description="ISO 8601 date the prescription needs refilling, if mentioned.")


class HealthCondition(BaseModel):
    """A specific named allergy, diagnosis, symptom, or injury. Distinct from a
    Medication, which is what may be taken to treat it."""
    condition_type: Optional[str] = Field(
        None, description="One of allergy, diagnosis, symptom, injury - if determinable."
    )
    since_date: Optional[str] = Field(None, description="ISO 8601 date it was first mentioned or diagnosed, if known.")


ENTITY_TYPES: Dict[str, Type[BaseModel]] = {
    "Person": Person,
    "Organization": Organization,
    "Event": Event,
    "Commitment": Commitment,
    "Topic": Topic,
    "Document": Document,
    "Location": Location,
    "Transaction": Transaction,
    "Account": Account,
    "Shipment": Shipment,
    "Medication": Medication,
    "HealthCondition": HealthCondition,
}


class EmployedBy(BaseModel):
    """A Person currently works at an Organization. Use RESIGNED_FROM instead once
    they've left."""
    title: Optional[str] = Field(None, description="The person's job title at the organization, if mentioned.")


class ResignedFrom(BaseModel):
    """A Person has left or is leaving an Organization they were previously employed by."""
    new_position: Optional[str] = Field(
        None, description="The role/organization they're moving to, if mentioned."
    )


class AppointedAs(BaseModel):
    """A Person was appointed or promoted to a specific title or role at an
    Organization."""
    title: Optional[str] = Field(None, description="The role/title they were appointed to, if mentioned.")


class NeedsAccessTo(BaseModel):
    """A Person requires or has requested access to a Document or Account they don't
    yet have."""
    reason: Optional[str] = Field(None, description="Why access is needed, if mentioned.")


class Notified(BaseModel):
    """An Organization or Person informed a Person of something - a plain
    notification, or an offer (a job, deal, or service)."""
    detail: Optional[str] = Field(
        None, description="What they were notified about, if not evident from the fact itself - covers plain notifications as well as offers (a job, a deal, a service)."
    )


class Contacts(BaseModel):
    """Two people are in direct contact or communication with each other, independent
    of any specific message sent."""
    detail: Optional[str] = Field(None, description="Any short additional detail about the contact relationship.")


class Requested(BaseModel):
    """A Person asked an Organization or another Person for something, or asked
    another Person for advice."""
    detail: Optional[str] = Field(
        None, description="What was requested, if not evident from the fact itself - covers plain requests as well as asking someone for advice."
    )


class Sent(BaseModel):
    """A Person sent or forwarded something (a message, a Document) to another Person."""
    detail: Optional[str] = Field(
        None, description="What was sent, if not evident from the fact itself - covers both sending something originally and forwarding something already received."
    )


class Attends(BaseModel):
    """A Person is attending or was invited to an Event, with an optional RSVP
    status."""
    response_status: Optional[str] = Field(
        None, description="RSVP status if known: accepted, declined, tentative, or needsAction."
    )


class Organized(BaseModel):
    """A Person organized or is hosting an Event."""
    detail: Optional[str] = Field(None, description="Any short additional detail about how they organized it.")


class CommittedTo(BaseModel):
    """A Person made a Commitment - an agreed action with a due date."""
    made_on: Optional[str] = Field(None, description="ISO 8601 date the commitment was made, if determinable.")


class MentionedIn(BaseModel):
    """A Person or other entity was referenced inside a Document, without a stronger
    relationship (sender, owner, attendee) applying."""
    detail: Optional[str] = Field(None, description="Any short additional detail about the mention.")


class About(BaseModel):
    """An entity's content or subject relates to a Topic - what something is about,
    not who it involves."""
    detail: Optional[str] = Field(None, description="Why this relates to the topic, if evident from the text.")


class Shared(BaseModel):
    """A Person shared a Document with another Person, e.g. via attachment, link, or
    forward."""
    via: Optional[str] = Field(None, description="How it was shared, e.g. email attachment, link, forwarded message.")


class LocatedAt(BaseModel):
    """An entity (Person, Organization, Event, Shipment) is physically located at or
    associated with a Location."""
    role: Optional[str] = Field(
        None, description="How the entity relates to the location, e.g. headquarters, meeting venue, home address."
    )


class HasPreference(BaseModel):
    """A Person likes, dislikes, or requires something related to a Topic."""
    strength: Optional[str] = Field(None, description="How strongly held, if determinable: like, dislike, requirement.")


class Paid(BaseModel):
    """A Person or Organization paid, was charged, or was refunded - either directly
    between two parties (e.g. a bank debiting an account towards a merchant, with no
    separately named Transaction entity) or in connection with a Transaction entity
    when one is separately named (e.g. via an explicit invoice). A payment is
    fundamentally a relationship between two parties with its own attributes, not
    always a third nameable object - these fields exist here (duplicating
    Transaction's) because extraction was confirmed, live, to never produce a
    Transaction node for a plain bank-alert email: the amount has nothing to attach
    to as a node, since it is not itself an extractable entity."""
    method: Optional[str] = Field(None, description="Payment method, if mentioned, e.g. card, bank transfer, UPI.")
    amount: Optional[str] = Field(None, description="The amount involved, as written, e.g. '$49.99'.")
    currency: Optional[str] = Field(None, description="Currency code or symbol, if stated separately from the amount.")
    transaction_type: Optional[str] = Field(
        None, description="One of payment, charge, refund, receipt, or invoice (unpaid, owed) - if determinable."
    )
    due_date: Optional[str] = Field(None, description="For an invoice/bill, when payment is due, if mentioned.")
    reference_number: Optional[str] = Field(
        None, description="Order number, invoice number, or receipt number, if present."
    )


class SubscribedTo(BaseModel):
    """A Person holds or has signed up for an Account (subscription, membership,
    utility, login)."""
    plan: Optional[str] = Field(None, description="Subscription plan or tier, if mentioned.")


class Ordered(BaseModel):
    """A Person placed an order that resulted in, or will result in, a Shipment."""
    item: Optional[str] = Field(None, description="What was ordered, if mentioned.")


class Takes(BaseModel):
    """A Person takes or has been prescribed a Medication."""
    since: Optional[str] = Field(None, description="ISO 8601 date the person started taking it, if mentioned.")


class HasCondition(BaseModel):
    """A Person has a HealthCondition (allergy, diagnosis, symptom, injury)."""
    severity: Optional[str] = Field(None, description="How severe, if determinable, e.g. mild, moderate, severe.")


EDGE_TYPES: Dict[str, Type[BaseModel]] = {
    "EMPLOYED_BY": EmployedBy,
    "RESIGNED_FROM": ResignedFrom,
    "APPOINTED_AS": AppointedAs,
    "NEEDS_ACCESS_TO": NeedsAccessTo,
    "NOTIFIED": Notified,
    "CONTACTS": Contacts,
    "REQUESTED": Requested,
    "SENT": Sent,
    "ATTENDS": Attends,
    "ORGANIZED": Organized,
    "COMMITTED_TO": CommittedTo,
    "MENTIONED_IN": MentionedIn,
    "ABOUT": About,
    "SHARED": Shared,
    "LOCATED_AT": LocatedAt,
    "HAS_PREFERENCE": HasPreference,
    "PAID": Paid,
    "SUBSCRIBED_TO": SubscribedTo,
    "ORDERED": Ordered,
    "TAKES": Takes,
    "HAS_CONDITION": HasCondition,
}

EDGE_TYPE_MAP: Dict[Tuple[str, str], list] = {
    ("Person", "Organization"): ["EMPLOYED_BY", "RESIGNED_FROM", "APPOINTED_AS", "REQUESTED", "PAID"],
    ("Organization", "Person"): ["NOTIFIED"],
    ("Person", "Event"): ["ATTENDS", "ORGANIZED"],
    ("Person", "Commitment"): ["COMMITTED_TO"],
    ("Person", "Person"): ["MENTIONED_IN", "NOTIFIED", "CONTACTS", "REQUESTED", "SENT"],
    ("Person", "Topic"): ["ABOUT", "HAS_PREFERENCE"],
    ("Event", "Topic"): ["ABOUT"],
    ("Commitment", "Topic"): ["ABOUT"],
    ("Document", "Topic"): ["ABOUT"],
    ("Transaction", "Topic"): ["ABOUT"],
    ("Account", "Topic"): ["ABOUT"],
    ("Shipment", "Topic"): ["ABOUT"],
    ("Medication", "Topic"): ["ABOUT"],
    ("HealthCondition", "Topic"): ["ABOUT"],
    ("Person", "Document"): ["SHARED", "NEEDS_ACCESS_TO", "SENT"],
    ("Event", "Location"): ["LOCATED_AT"],
    ("Organization", "Location"): ["LOCATED_AT"],
    ("Person", "Location"): ["LOCATED_AT"],
    ("Shipment", "Location"): ["LOCATED_AT"],
    ("Person", "Transaction"): ["PAID"],
    ("Organization", "Transaction"): ["PAID"],
    # A bank-alert email's amount is a relationship between two Organizations
    # (the bank, the merchant) with no separately named Transaction entity -
    # confirmed live via the progressive graph-growth test (2026-09), where
    # 10/10 real transaction emails produced zero Transaction nodes. Without
    # this pairing, the edge still got named "PAID" (the model's own
    # SCREAMING_SNAKE_CASE fallback happened to match), but never received
    # typed attribute extraction, so amount/reference_number only ever
    # existed as unstructured fact text - see Paid's own docstring above.
    ("Organization", "Organization"): ["PAID"],
    ("Person", "Account"): ["SUBSCRIBED_TO", "NEEDS_ACCESS_TO"],
    ("Person", "Shipment"): ["ORDERED"],
    ("Person", "Medication"): ["TAKES"],
    ("Person", "HealthCondition"): ["HAS_CONDITION"],
}

# See this module's docstring for what each tier means and why it exists.
# Every key here must exist in ENTITY_TYPES/EDGE_TYPES - no entry means
# "not yet classified", not "safe to ignore".
ENTITY_TIERS: Dict[str, str] = {
    "Person": "core",
    "Organization": "core",
    "Event": "core",
    "Location": "core",
    "Topic": "domain",
    "Commitment": "domain",
    "Document": "domain",
    "Transaction": "domain",
    "Account": "domain",
    "Shipment": "domain",
    "Medication": "domain",
    "HealthCondition": "domain",
}

EDGE_TIERS: Dict[str, str] = {
    "EMPLOYED_BY": "core",
    "RESIGNED_FROM": "core",
    "APPOINTED_AS": "core",
    "ATTENDS": "core",
    "ORGANIZED": "core",
    "MENTIONED_IN": "core",
    "CONTACTS": "core",
    "LOCATED_AT": "core",
    "NEEDS_ACCESS_TO": "domain",
    "NOTIFIED": "domain",
    "REQUESTED": "domain",
    "SENT": "domain",
    "COMMITTED_TO": "domain",
    "ABOUT": "domain",
    "SHARED": "domain",
    "HAS_PREFERENCE": "domain",
    "PAID": "domain",
    "SUBSCRIBED_TO": "domain",
    "ORDERED": "domain",
    "TAKES": "domain",
    "HAS_CONDITION": "domain",
}

assert set(ENTITY_TIERS) == set(ENTITY_TYPES), "every entity type needs a tier classification"
assert set(EDGE_TIERS) == set(EDGE_TYPES), "every edge type needs a tier classification"

# Whether an edge type represents a single current-state value (a new fact
# with a different target correctly supersedes the old one - e.g. an office
# move) or a repeatable event (many simultaneously-true facts to different
# targets are the normal, expected case - e.g. many separate payments).
# Graphiti's own edge-contradiction detection casts a text-similarity net
# across ALL of a source entity's edges of a given relation name, regardless
# of target - confirmed live (progressive graph-growth test, 2026-09): 10
# real, independent HDFC "PAID" transactions to 10 different merchants
# collapsed to only the single most-recent one ever staying visible, each
# new payment silently invalidating the previous one. See
# edge_invalidation_patches.py, which enforces this classification
# deterministically (a same-target requirement for a "repeatable" type's
# invalidation) rather than relying on the LLM's dedupe_edges.resolve_edge
# judgment alone - that prompt already has the right general instruction (a
# worked example matching this exact shape) and still got it wrong 9/9 times
# on real templated data.
EDGE_INVALIDATION_MODE: Dict[str, str] = {
    "EMPLOYED_BY": "current_state",
    "RESIGNED_FROM": "repeatable",
    "APPOINTED_AS": "repeatable",
    "NEEDS_ACCESS_TO": "repeatable",
    "NOTIFIED": "repeatable",
    "CONTACTS": "repeatable",
    "REQUESTED": "repeatable",
    "SENT": "repeatable",
    "ATTENDS": "repeatable",
    "ORGANIZED": "repeatable",
    "COMMITTED_TO": "repeatable",
    "MENTIONED_IN": "repeatable",
    "ABOUT": "repeatable",
    "SHARED": "repeatable",
    "LOCATED_AT": "current_state",
    "HAS_PREFERENCE": "repeatable",
    "PAID": "repeatable",
    "SUBSCRIBED_TO": "repeatable",
    "ORDERED": "repeatable",
    "TAKES": "repeatable",
    "HAS_CONDITION": "repeatable",
}
assert set(EDGE_INVALIDATION_MODE) == set(EDGE_TYPES), (
    "every edge type needs an invalidation-mode classification"
)

# Passed as add_episode's custom_extraction_instructions (a real, supported
# graphiti_core parameter that was simply never wired up before) - each line
# here is a confirmed live gap (scale test, 2026-09), not a hypothetical:
# - A shipment tracking number was correctly extracted as its own entity but
#   classified as plain "Entity" rather than Shipment, both for a "shipped"
#   and a "delivered" notification.
# - A subscription plan name ("Spotify Premium") was correctly extracted as
#   its own entity, separate from the underlying Organization ("Spotify"),
#   but likewise classified as plain "Entity" rather than Account.
# - Two genuinely hobby-shaped emails (a photography meetup, a cooking
#   class) produced an Organization and an Event each, but no Topic entity
#   at all for the activity itself - a real recall gap, not misclassification.
CUSTOM_EXTRACTION_INSTRUCTIONS = """
Additional classification guidance:
- A shipment tracking or reference number (e.g. "tracking 784512309") is a
  Shipment entity, named by that number if nothing else identifies it -
  never leave it generically typed as plain "Entity".
- A subscription or membership plan name (e.g. "Spotify Premium", "Notion
  Plus") is an Account entity, separate from the underlying Organization
  (e.g. "Spotify") even when both are mentioned in the same message -
  extract both, and never leave the plan name generically typed.
- The general subject, activity, or interest something is about (a hobby,
  a class subject, a recurring theme) should be extracted as its own Topic
  entity IN ADDITION TO any Organization or Event mentioned around it - do
  not extract only the organizing entity/event and skip the topic itself.
  This applies even to a purely transactional message with no explicit
  "hobby"/"interest" language - e.g. "Your registration for the Thai
  cooking class is confirmed" should still extract "cooking" as a Topic,
  the same way "ceramics" or "photography" would be extracted from a
  workshop or meetup registration.
"""
