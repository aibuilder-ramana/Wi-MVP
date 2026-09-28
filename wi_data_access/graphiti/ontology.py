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
    email: Optional[str] = Field(None, description="The person's email address, if known.")
    role: Optional[str] = Field(None, description="The person's job title or role, if mentioned.")
    relationship: Optional[str] = Field(
        None, description="How this person relates to the user, e.g. colleague, family, friend, doctor, client."
    )


class Organization(BaseModel):
    domain: Optional[str] = Field(None, description="The organization's email domain or website, if known.")


class Event(BaseModel):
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
    category: Optional[str] = Field(
        None, description="A short category for the topic, if evident, e.g. finance, travel, work, health."
    )


class Document(BaseModel):
    document_type: Optional[str] = Field(
        None, description="What kind of document it is, e.g. invoice, contract, presentation, spreadsheet, ticket."
    )
    url: Optional[str] = Field(None, description="A link to the document, if one appears in the text.")


class Location(BaseModel):
    address: Optional[str] = Field(None, description="A street address or general area, if mentioned.")


class Transaction(BaseModel):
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
    account_type: Optional[str] = Field(
        None, description="What kind of account, e.g. subscription, membership, utility, login."
    )
    renewal_date: Optional[str] = Field(None, description="ISO 8601 renewal or expiry date, if mentioned.")


class Shipment(BaseModel):
    tracking_number: Optional[str] = Field(None, description="Package tracking number, if present.")
    carrier: Optional[str] = Field(None, description="Shipping carrier, e.g. FedEx, UPS, USPS, DHL, if mentioned.")
    status: Optional[str] = Field(
        None, description="One of ordered, shipped, out_for_delivery, delivered - if determinable."
    )


class Medication(BaseModel):
    dosage: Optional[str] = Field(None, description="Dose and unit, if mentioned, e.g. '10mg twice daily'.")
    refill_date: Optional[str] = Field(None, description="ISO 8601 date the prescription needs refilling, if mentioned.")


class HealthCondition(BaseModel):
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
    title: Optional[str] = Field(None, description="The person's job title at the organization, if mentioned.")


class ResignedFrom(BaseModel):
    new_position: Optional[str] = Field(
        None, description="The role/organization they're moving to, if mentioned."
    )


class AppointedAs(BaseModel):
    title: Optional[str] = Field(None, description="The role/title they were appointed to, if mentioned.")


class NeedsAccessTo(BaseModel):
    reason: Optional[str] = Field(None, description="Why access is needed, if mentioned.")


class Notified(BaseModel):
    detail: Optional[str] = Field(
        None, description="What they were notified about, if not evident from the fact itself - covers plain notifications as well as offers (a job, a deal, a service)."
    )


class Contacts(BaseModel):
    detail: Optional[str] = Field(None, description="Any short additional detail about the contact relationship.")


class Requested(BaseModel):
    detail: Optional[str] = Field(
        None, description="What was requested, if not evident from the fact itself - covers plain requests as well as asking someone for advice."
    )


class Sent(BaseModel):
    detail: Optional[str] = Field(
        None, description="What was sent, if not evident from the fact itself - covers both sending something originally and forwarding something already received."
    )


class Attends(BaseModel):
    response_status: Optional[str] = Field(
        None, description="RSVP status if known: accepted, declined, tentative, or needsAction."
    )


class Organized(BaseModel):
    detail: Optional[str] = Field(None, description="Any short additional detail about how they organized it.")


class CommittedTo(BaseModel):
    made_on: Optional[str] = Field(None, description="ISO 8601 date the commitment was made, if determinable.")


class MentionedIn(BaseModel):
    detail: Optional[str] = Field(None, description="Any short additional detail about the mention.")


class About(BaseModel):
    detail: Optional[str] = Field(None, description="Why this relates to the topic, if evident from the text.")


class Shared(BaseModel):
    via: Optional[str] = Field(None, description="How it was shared, e.g. email attachment, link, forwarded message.")


class LocatedAt(BaseModel):
    role: Optional[str] = Field(
        None, description="How the entity relates to the location, e.g. headquarters, meeting venue, home address."
    )


class HasPreference(BaseModel):
    strength: Optional[str] = Field(None, description="How strongly held, if determinable: like, dislike, requirement.")


class Paid(BaseModel):
    method: Optional[str] = Field(None, description="Payment method, if mentioned, e.g. card, bank transfer, UPI.")


class SubscribedTo(BaseModel):
    plan: Optional[str] = Field(None, description="Subscription plan or tier, if mentioned.")


class Ordered(BaseModel):
    item: Optional[str] = Field(None, description="What was ordered, if mentioned.")


class Takes(BaseModel):
    since: Optional[str] = Field(None, description="ISO 8601 date the person started taking it, if mentioned.")


class HasCondition(BaseModel):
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
    ("Person", "Organization"): ["EMPLOYED_BY", "RESIGNED_FROM", "APPOINTED_AS", "REQUESTED"],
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
