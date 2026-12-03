"""Wi Experts onboarding: the expert side of a user and the taxonomy that
names what experts do (wi_common.db.models.expert). Additive: new tables
only, nothing reads them until the expert onboarding API is deployed behind
its flags. Seeds the launch taxonomy (five domains, nine expertises, the
credential rules per market for vet, financial planner and tax expert).

Revision ID: a9c4e2f7b1d8
Revises: f3c8a1d5e7b9
Create Date: 2026-12-03 17:00:00.000000

"""
from datetime import UTC, datetime
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'a9c4e2f7b1d8'
down_revision: Union[str, None] = 'f3c8a1d5e7b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _ts() -> list[sa.Column]:
    return [
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    ]


def _expert_fk() -> sa.Column:
    return sa.Column('expert_id', sa.UUID(as_uuid=True), sa.ForeignKey('experts.id', ondelete='CASCADE'),
                     nullable=False)


# Frozen copy of the launch taxonomy (decision log D2, D8, D12). Later changes
# go through the internal taxonomy endpoints, not migrations.
_DOMAINS = [
    ('education', 'Education'),
    ('pet_care', 'Pet care'),
    ('financial_planning', 'Financial planning'),
    ('taxes', 'Taxes'),
    ('non_critical_health', 'Non-critical health'),
]

_VET = {
    'IN': {'registers': ['State Veterinary Council', "Indian Veterinary Practitioners' Register (VCI)"],
           'number_label': 'Registration number',
           'what': "Your registration as a veterinary practitioner, looked up in the council's register."},
    'US': {'registers': ['State veterinary board'],
           'number_label': 'Licence number and state',
           'what': "Your state veterinary licence, looked up on the board's site."},
}
_FINANCIAL_PLANNER = {
    'IN': {'registers': ['SEBI (Investment Adviser)'],
           'number_label': 'SEBI registration number',
           'what': "Your SEBI registration as an Investment Adviser, looked up in SEBI's list."},
    'US': {'registers': ['SEC / state (IAPD)'],
           'number_label': 'CRD number',
           'what': 'Your registration as an investment adviser representative, looked up on IAPD.'},
}
_TAX_EXPERT = {
    'IN': {'registers': ['ICAI (Chartered Accountant)', 'GST practitioner enrolment'],
           'number_label': 'Membership or enrolment number',
           'what': 'Your ICAI membership or GST practitioner enrolment, looked up in the official register.'},
    'US': {'registers': ['State board of accountancy (CPA)', 'IRS (Enrolled Agent)', 'State bar (tax attorney)'],
           'number_label': 'Licence or enrolment number',
           'what': 'Your CPA licence, Enrolled Agent status or bar membership, looked up at the source.'},
}

# (id, domain, name, recruiting, credential_rules, describe)
_EXPERTISES = [
    ('education_consultant', 'education', 'Education consultant', True, None,
     "Guides families on a child's school path: choosing a school, board or subjects, study habits and plans, "
     'exams to aim for, college or university applications.'),
    ('career_coach', 'education', 'Career coach', True, None,
     'Helps young people choose a career path and adults change theirs: career direction, job search, interviews, '
     'CVs, salary negotiation, returning to work.'),
    ('early_childhood', 'education', 'Early childhood educator', False, None,
     'Works with young children and their parents: kindergarten, pre-school, toddler routines and behaviour, '
     'school readiness.'),
    ('veterinarian', 'pet_care', 'Veterinarian', True, _VET,
     'A qualified vet: pet health, symptoms and behaviour changes, nutrition by age and breed, check-ups and vaccines.'),
    ('dog_walker', 'pet_care', 'Dog walker', False, None,
     'Walks and exercises dogs; may also pet-sit.'),
    ('financial_planner', 'financial_planning', 'Financial planner', True, _FINANCIAL_PLANNER,
     'Gives financial planning or investment advice: saving, investing, paying off debt, buying a home, '
     'funding education, retirement.'),
    ('tax_expert', 'taxes', 'Tax expert', True, _TAX_EXPERT,
     'Advises on taxes: filing returns, deductions and credits, salaried, self-employed or several sources of '
     'income, tax planning through the year.'),
    ('nutrition', 'non_critical_health', 'Nutrition coach', True, None,
     'General nutrition guidance for healthy people: eating habits, meal planning, weight. '
     'Not treating a medical condition.'),
    ('personal_trainer', 'non_critical_health', 'Personal trainer', True, None,
     'Coaches exercise: strength, mobility, fitness routines, getting back into training.'),
]


def upgrade() -> None:
    domains = op.create_table(
        'taxonomy_domains',
        sa.Column('id', sa.String(length=64), primary_key=True),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        *_ts(),
        sa.CheckConstraint("status IN ('known', 'new')", name='ck_taxonomy_domains_status'),
    )
    expertises = op.create_table(
        'taxonomy_expertises',
        sa.Column('id', sa.String(length=64), primary_key=True),
        sa.Column('domain_id', sa.String(length=64), sa.ForeignKey('taxonomy_domains.id', ondelete='RESTRICT'),
                  nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('describe', sa.Text(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('recruiting', sa.Boolean(), nullable=False),
        # none_as_null: Python None must be SQL NULL ("no credential"), not JSON null.
        sa.Column('credential_rules', postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column('merged_into_id', sa.String(length=64),
                  sa.ForeignKey('taxonomy_expertises.id', ondelete='SET NULL'), nullable=True),
        *_ts(),
        sa.CheckConstraint("status IN ('known', 'new')", name='ck_taxonomy_expertises_status'),
    )
    op.create_index('ix_taxonomy_expertises_domain', 'taxonomy_expertises', ['domain_id'])

    op.create_table(
        'experts',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        sa.Column('user_id', sa.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False,
                  unique=True),
        sa.Column('market', sa.String(length=2), nullable=False),
        sa.Column('lifecycle', sa.String(length=16), nullable=False),
        sa.Column('blocked_reason', sa.Text(), nullable=True),
        sa.Column('first_name', sa.String(length=60), nullable=True),
        sa.Column('last_name', sa.String(length=60), nullable=True),
        sa.Column('email', sa.String(length=320), nullable=True),
        sa.Column('avatar_url', sa.String(length=500), nullable=True),
        sa.Column('google_sub', sa.String(length=255), nullable=True, unique=True),
        sa.Column('verified_name', sa.String(length=160), nullable=True),
        sa.Column('about_you', postgresql.JSONB(), nullable=True),
        sa.Column('profile', postgresql.JSONB(), nullable=True),
        sa.Column('profile_inputs_hash', sa.String(length=64), nullable=True),
        sa.Column('profile_generated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('profile_edited_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('registered_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('silver_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('gold_at', sa.DateTime(timezone=True), nullable=True),
        *_ts(),
        sa.CheckConstraint("market IN ('IN', 'US')", name='ck_experts_market'),
        sa.CheckConstraint("lifecycle IN ('onboarding', 'registered', 'silver', 'gold')", name='ck_experts_lifecycle'),
    )
    op.create_index('ix_experts_market_lifecycle', 'experts', ['market', 'lifecycle'])
    op.create_index('ix_experts_updated_at', 'experts', ['updated_at'])

    op.create_table(
        'expert_sources',
        sa.Column('expert_id', sa.UUID(as_uuid=True), sa.ForeignKey('experts.id', ondelete='CASCADE'),
                  primary_key=True),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('linkedin_url', sa.String(length=512), nullable=True),
        sa.Column('file_name', sa.String(length=255), nullable=True),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('extracted_at', sa.DateTime(timezone=True), nullable=False),
        *_ts(),
        sa.CheckConstraint("kind IN ('linkedin', 'resume')", name='ck_expert_sources_kind'),
    )
    op.create_table(
        'expert_offerings',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        _expert_fk(),
        sa.Column('duration_minutes', sa.Integer(), nullable=False),
        sa.Column('price_minor', sa.Integer(), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        *_ts(),
        sa.UniqueConstraint('expert_id', 'duration_minutes', name='uq_expert_offerings_duration'),
        sa.CheckConstraint('duration_minutes BETWEEN 10 AND 240', name='ck_expert_offerings_duration'),
        sa.CheckConstraint('price_minor > 0', name='ck_expert_offerings_price'),
        sa.CheckConstraint("currency IN ('INR', 'USD')", name='ck_expert_offerings_currency'),
    )
    op.create_table(
        'expert_consents',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        _expert_fk(),
        sa.Column('kind', sa.String(length=32), nullable=False),
        sa.Column('market', sa.String(length=2), nullable=False),
        sa.Column('version', sa.String(length=32), nullable=False),
        sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('terms', 'privacy_notice', 'id_check', 'voice')", name='ck_expert_consents_kind'),
        sa.CheckConstraint("market IN ('IN', 'US')", name='ck_expert_consents_market'),
    )
    op.create_index('ix_expert_consents_expert_kind', 'expert_consents', ['expert_id', 'kind'])
    op.create_table(
        'expert_identity_checks',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        _expert_fk(),
        sa.Column('method', sa.String(length=32), nullable=False),
        sa.Column('provider_ref', sa.String(length=128), nullable=True),
        sa.Column('document_type', sa.String(length=32), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('failure', sa.String(length=32), nullable=True),
        sa.Column('confidence', sa.Float(), nullable=True),
        sa.Column('matched_name', sa.String(length=160), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("document_type IN ('aadhaar', 'pan', 'passport', 'driving_licence', 'state_id')",
                           name='ck_expert_identity_checks_document'),
        sa.CheckConstraint("status IN ('pending', 'verified', 'failed')", name='ck_expert_identity_checks_status'),
        sa.CheckConstraint(
            "failure IS NULL OR failure IN ('unreadable', 'not_genuine', 'name_mismatch', 'expired', 'other')",
            name='ck_expert_identity_checks_failure'),
        sa.UniqueConstraint('method', 'provider_ref', name='uq_expert_identity_checks_provider_ref'),
    )
    op.create_index('ix_expert_identity_checks_expert_created', 'expert_identity_checks', ['expert_id', 'created_at'])
    op.create_table(
        'expert_expertises',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        _expert_fk(),
        sa.Column('expertise_id', sa.String(length=64), sa.ForeignKey('taxonomy_expertises.id', ondelete='RESTRICT'),
                  nullable=False),
        sa.Column('title', sa.String(length=60), nullable=False),
        sa.Column('covers', postgresql.JSONB(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('rank', sa.SmallInteger(), nullable=False),
        *_ts(),
        sa.UniqueConstraint('expert_id', 'expertise_id', name='uq_expert_expertises_expert_expertise'),
        sa.CheckConstraint("status IN ('proposed', 'confirmed', 'not_me')", name='ck_expert_expertises_status'),
    )
    op.create_table(
        'expert_credentials',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        sa.Column('expert_expertise_id', sa.UUID(as_uuid=True),
                  sa.ForeignKey('expert_expertises.id', ondelete='CASCADE'), nullable=False),
        sa.Column('register', sa.String(length=120), nullable=False),
        sa.Column('registration_number', sa.String(length=60), nullable=False),
        sa.Column('name_on_register', sa.String(length=120), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('checked_by', sa.String(length=120), nullable=True),
        sa.Column('checked_register_url', sa.String(length=512), nullable=True),
        sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('recheck_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'verified', 'rejected')", name='ck_expert_credentials_status'),
    )
    op.create_index('ix_expert_credentials_expertise_created', 'expert_credentials',
                    ['expert_expertise_id', 'created_at'])

    now = datetime.now(UTC)
    op.bulk_insert(domains, [
        {'id': d, 'name': name, 'status': 'known', 'created_at': now, 'updated_at': now} for d, name in _DOMAINS
    ])
    op.bulk_insert(expertises, [
        {'id': e, 'domain_id': domain, 'name': name, 'describe': describe, 'status': 'known',
         'recruiting': recruiting, 'credential_rules': rules, 'merged_into_id': None,
         'created_at': now, 'updated_at': now}
        for e, domain, name, recruiting, rules, describe in _EXPERTISES
    ])


def downgrade() -> None:
    op.drop_index('ix_expert_credentials_expertise_created', table_name='expert_credentials')
    op.drop_table('expert_credentials')
    op.drop_table('expert_expertises')
    op.drop_index('ix_expert_identity_checks_expert_created', table_name='expert_identity_checks')
    op.drop_table('expert_identity_checks')
    op.drop_index('ix_expert_consents_expert_kind', table_name='expert_consents')
    op.drop_table('expert_consents')
    op.drop_table('expert_offerings')
    op.drop_table('expert_sources')
    op.drop_index('ix_experts_updated_at', table_name='experts')
    op.drop_index('ix_experts_market_lifecycle', table_name='experts')
    op.drop_table('experts')
    op.drop_index('ix_taxonomy_expertises_domain', table_name='taxonomy_expertises')
    op.drop_table('taxonomy_expertises')
    op.drop_table('taxonomy_domains')
