"""Custom entity/edge ontology for Wi's Gmail/Calendar knowledge graph -
passed into GraphService.add_episode() (see service.py)."""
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


class Commitment(BaseModel):
    due_date: Optional[str] = Field(None, description="ISO 8601 date the commitment is due, if mentioned.")
    status: Optional[str] = Field(None, description="One of open, done, overdue - only if determinable from context.")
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


class Preference(BaseModel):
    context: Optional[str] = Field(
        None, description="What the preference is about, e.g. food, scheduling, travel, communication style."
    )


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


class Booking(BaseModel):
    confirmation_number: Optional[str] = Field(None, description="Booking/confirmation/reference number, if present.")
    booking_type: Optional[str] = Field(
        None, description="What kind of booking, e.g. flight, hotel, restaurant, ticket, medical appointment."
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


class Issue(BaseModel):
    status: Optional[str] = Field(None, description="One of open, in_progress, done, merged - if determinable.")
    priority: Optional[str] = Field(None, description="Priority label, e.g. urgent, high, medium, low, if mentioned.")
    issue_type: Optional[str] = Field(None, description="One of issue, pull_request, task - if determinable.")


class Project(BaseModel):
    platform: Optional[str] = Field(None, description="Where it lives, e.g. linear, github, notion, if determinable.")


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
    "Preference": Preference,
    "Transaction": Transaction,
    "Booking": Booking,
    "Account": Account,
    "Shipment": Shipment,
    "Issue": Issue,
    "Project": Project,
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
    detail: Optional[str] = Field(None, description="What they were notified about, if not evident from the fact itself.")


class Offered(BaseModel):
    detail: Optional[str] = Field(None, description="What was offered (a job, a deal, a service), if mentioned.")


class Contacts(BaseModel):
    detail: Optional[str] = Field(None, description="Any short additional detail about the contact relationship.")


class Requested(BaseModel):
    detail: Optional[str] = Field(None, description="What was requested, if not evident from the fact itself.")


class Forwarded(BaseModel):
    detail: Optional[str] = Field(None, description="Any short additional detail about what was forwarded.")


class Sent(BaseModel):
    detail: Optional[str] = Field(None, description="What was sent, if not evident from the fact itself.")


class AsksAdviceFrom(BaseModel):
    detail: Optional[str] = Field(None, description="What advice was asked for, if mentioned.")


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


class Billed(BaseModel):
    detail: Optional[str] = Field(None, description="Any short additional detail about the billing.")


class Booked(BaseModel):
    detail: Optional[str] = Field(None, description="Any short additional detail about the booking.")


class SubscribedTo(BaseModel):
    plan: Optional[str] = Field(None, description="Subscription plan or tier, if mentioned.")


class Ordered(BaseModel):
    item: Optional[str] = Field(None, description="What was ordered, if mentioned.")


class AssignedTo(BaseModel):
    detail: Optional[str] = Field(None, description="Any short additional detail about the assignment.")


class BelongsTo(BaseModel):
    detail: Optional[str] = Field(None, description="Any short additional detail about the relationship.")


class ContributesTo(BaseModel):
    role: Optional[str] = Field(None, description="The person's role on the project, e.g. maintainer, contributor, reviewer.")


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
    "OFFERED": Offered,
    "CONTACTS": Contacts,
    "REQUESTED": Requested,
    "FORWARDED": Forwarded,
    "SENT": Sent,
    "ASKS_ADVICE_FROM": AsksAdviceFrom,
    "ATTENDS": Attends,
    "ORGANIZED": Organized,
    "COMMITTED_TO": CommittedTo,
    "MENTIONED_IN": MentionedIn,
    "ABOUT": About,
    "SHARED": Shared,
    "LOCATED_AT": LocatedAt,
    "HAS_PREFERENCE": HasPreference,
    "PAID": Paid,
    "BILLED": Billed,
    "BOOKED": Booked,
    "SUBSCRIBED_TO": SubscribedTo,
    "ORDERED": Ordered,
    "ASSIGNED_TO": AssignedTo,
    "BELONGS_TO": BelongsTo,
    "CONTRIBUTES_TO": ContributesTo,
    "TAKES": Takes,
    "HAS_CONDITION": HasCondition,
}

EDGE_TYPE_MAP: Dict[Tuple[str, str], list] = {
    ("Person", "Organization"): ["EMPLOYED_BY", "RESIGNED_FROM", "APPOINTED_AS", "REQUESTED"],
    ("Organization", "Person"): ["NOTIFIED", "OFFERED"],
    ("Person", "Event"): ["ATTENDS", "ORGANIZED"],
    ("Person", "Commitment"): ["COMMITTED_TO"],
    ("Person", "Person"): ["MENTIONED_IN", "NOTIFIED", "OFFERED", "CONTACTS", "REQUESTED", "SENT", "ASKS_ADVICE_FROM"],
    ("Person", "Topic"): ["ABOUT"],
    ("Event", "Topic"): ["ABOUT"],
    ("Commitment", "Topic"): ["ABOUT"],
    ("Document", "Topic"): ["ABOUT"],
    ("Transaction", "Topic"): ["ABOUT"],
    ("Booking", "Topic"): ["ABOUT"],
    ("Account", "Topic"): ["ABOUT"],
    ("Shipment", "Topic"): ["ABOUT"],
    ("Issue", "Topic"): ["ABOUT"],
    ("Project", "Topic"): ["ABOUT"],
    ("Medication", "Topic"): ["ABOUT"],
    ("HealthCondition", "Topic"): ["ABOUT"],
    ("Person", "Document"): ["SHARED", "NEEDS_ACCESS_TO", "FORWARDED"],
    ("Event", "Location"): ["LOCATED_AT"],
    ("Organization", "Location"): ["LOCATED_AT"],
    ("Person", "Location"): ["LOCATED_AT"],
    ("Booking", "Location"): ["LOCATED_AT"],
    ("Shipment", "Location"): ["LOCATED_AT"],
    ("Person", "Preference"): ["HAS_PREFERENCE"],
    ("Person", "Transaction"): ["PAID"],
    ("Organization", "Transaction"): ["BILLED"],
    ("Person", "Booking"): ["BOOKED"],
    ("Person", "Account"): ["SUBSCRIBED_TO", "NEEDS_ACCESS_TO"],
    ("Person", "Shipment"): ["ORDERED"],
    ("Issue", "Person"): ["ASSIGNED_TO"],
    ("Issue", "Project"): ["BELONGS_TO"],
    ("Person", "Project"): ["CONTRIBUTES_TO"],
    ("Person", "Medication"): ["TAKES"],
    ("Person", "HealthCondition"): ["HAS_CONDITION"],
}
