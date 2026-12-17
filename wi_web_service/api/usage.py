"""/usage mockup's endpoint - GET a snapshot of the current user's Wi
credit balance and AI usage. There is no metering or billing system wired
up yet (no usage-event table, no Stripe integration), so this returns a
fixed, internally-consistent mock snapshot - the per-activity breakdown
and the today/month totals it returns all actually sum to the headline
numbers, which is the whole point of a page about where credits go. Swap
this out for a real query once usage events and billing exist; the page
and the sidebar balance chip only depend on this response shape.
"""
from typing import List

from fastapi import APIRouter
from pydantic import BaseModel

from wi_common.db.models import User
from wi_web_service.auth.session import CurrentUser

router = APIRouter(prefix="/api/usage", tags=["usage"])


class ActivityRow(BaseModel):
    key: str
    name: str
    unit_price: float
    count: int
    total: float


class DailySpend(BaseModel):
    day: int
    amount: float


class TodayActivity(BaseModel):
    time: str
    activity: str
    description: str
    cost: float
    key: str


class UsageResponse(BaseModel):
    balance: float
    auto_refill_enabled: bool
    auto_refill_amount: float
    auto_refill_trigger: float
    payment_method_last4: str
    today_total: float
    last_7_days_total: float
    month_total: float
    previous_month_total: float
    month_activity_count: int
    daily_spend: list[DailySpend]
    activity_breakdown: list[ActivityRow]
    today_activity: list[TodayActivity]


@router.get("", response_model=UsageResponse)
async def get_usage(user: User = CurrentUser) -> UsageResponse:
    return _MOCK_SNAPSHOT


# Sep 1 - Sep 29: sums to month_total ($4.86), with day 18 as the high
# ($0.46) and day 29 matching today_total ($0.15).
_DAILY_SPEND = [
    0.12, 0.16, 0.14, 0.17, 0.18, 0.10, 0.08, 0.21, 0.12, 0.12,
    0.24, 0.15, 0.21, 0.15, 0.18, 0.10, 0.18, 0.46, 0.22, 0.16,
    0.20, 0.18, 0.09, 0.20, 0.17, 0.13, 0.08, 0.21, 0.15,
]

_ACTIVITY_BREAKDOWN = [
    ActivityRow(key="query", name="Regular Query", unit_price=0.01, count=142, total=1.42),
    ActivityRow(key="brief", name="Standard Brief", unit_price=0.02, count=54, total=1.08),
    ActivityRow(key="custom", name="Custom Brief", unit_price=0.05, count=18, total=0.90),
    ActivityRow(key="find", name="Find & Recommendations", unit_price=0.02, count=48, total=0.96),
    ActivityRow(key="research", name="Deep Research", unit_price=0.10, count=5, total=0.50),
]

# 267 activities / $4.86 total - matches _ACTIVITY_BREAKDOWN exactly, and
# today's 8 rows below sum to $0.15 ($0.02+$0.01+$0.02+$0.05+$0.01+$0.02+$0.01+$0.01).
_TODAY_ACTIVITY = [
    TodayActivity(time="8:02 AM", activity="Standard Brief", description="Day Ahead Brief", cost=0.02, key="brief"),
    TodayActivity(time="9:16 AM", activity="Regular Query", description="What meetings do I have today?", cost=0.01, key="query"),
    TodayActivity(time="10:21 AM", activity="Find & Recommendations", description="Who do I know in immigration law?", cost=0.02, key="find"),
    TodayActivity(time="11:04 AM", activity="Custom Brief", description="Upcoming travel summary", cost=0.05, key="custom"),
    TodayActivity(time="1:48 PM", activity="Regular Query", description="Summarize recent emails from John", cost=0.01, key="query"),
    TodayActivity(time="3:12 PM", activity="Find & Recommendations", description="AI infrastructure expertise", cost=0.02, key="find"),
    TodayActivity(time="5:31 PM", activity="Regular Query", description="Tomorrow's schedule", cost=0.01, key="query"),
    TodayActivity(time="7:10 PM", activity="Other AI", description="Email analysis", cost=0.01, key="other"),
]

_MOCK_SNAPSHOT = UsageResponse(
    balance=7.42,
    auto_refill_enabled=True,
    auto_refill_amount=5.00,
    auto_refill_trigger=5.00,
    payment_method_last4="4242",
    today_total=0.15,
    last_7_days_total=1.28,
    month_total=4.86,
    previous_month_total=4.21,
    month_activity_count=267,
    daily_spend=[DailySpend(day=i + 1, amount=v) for i, v in enumerate(_DAILY_SPEND)],
    activity_breakdown=_ACTIVITY_BREAKDOWN,
    today_activity=_TODAY_ACTIVITY,
)
