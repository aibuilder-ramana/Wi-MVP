"""Small, dedicated batch of synthetic bank-alert-style emails - added
because the main expertise dataset has zero financial content, and we
need something to build real date-range-filtered golden test cases
against (the exact "HDFC spends last week" class of question this
session spent a lot of time debugging).

Dates are generated as offsets from "now" at run time, not hardcoded -
so "last week"/"last month" boundaries stay meaningful whenever this
actually gets ingested. If ingestion happens long after this is
generated, rerun this script first so the offsets stay fresh.
"""
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

random.seed(20260924)

NOW = datetime.now(timezone.utc)
TO_ADDRESS = "jj8951887@gmail.com"
SOURCE_DATA_DIR = Path(__file__).resolve().parent.parent / "source_data"

BANKS = [
    {"name": "HDFC Bank", "sender": "HDFC Bank InstaAlerts", "email": "alerts@hdfcbank.bank.in", "card_suffix": "4750"},
    {"name": "ICICI Bank", "sender": "ICICI Bank Alerts", "email": "alerts@icicibank.com", "card_suffix": "9182"},
    {"name": "SBI", "sender": "SBI Card", "email": "alerts@sbicard.com", "card_suffix": "2231"},
]
MERCHANTS = ["ZOMATO", "SWIGGY", "AMAZON", "UBER", "BIGBASKET", "MYNTRA", "IRCTC", "APOLLO PHARMACY"]

# (days_ago, count) buckets: some in the last week, some in the last
# month but not the last week, some older than a month - so a
# date-filtered question actually has to exclude something to be a real
# test, not a trivial "everything matches" case.
DATE_BUCKETS = [
    ("last_week", 0, 6, 6),
    ("last_month_not_last_week", 8, 28, 6),
    ("older_than_month", 35, 75, 6),
]

emails = []
idx = 0
for bucket_name, min_days, max_days, count in DATE_BUCKETS:
    for _ in range(count):
        idx += 1
        bank = random.choice(BANKS)
        merchant = random.choice(MERCHANTS)
        amount = round(random.uniform(150, 4500), 2)
        days_ago = random.randint(min_days, max_days)
        occurred_at = NOW - timedelta(days=days_ago, hours=random.randint(0, 23), minutes=random.randint(0, 59))
        txn_type = random.choice(["debit", "upi"])

        if txn_type == "debit":
            subject = "A payment was made using your Credit Card"
            body = (
                f"{bank['name']} Dear Customer, Greetings from {bank['name']}. We would like to inform you "
                f"that Rs. {amount:.2f} has been debited from your {bank['name']} Credit Card ending "
                f"{bank['card_suffix']} towards {merchant} on "
                f"{occurred_at.strftime('%d %b, %Y')} at {occurred_at.strftime('%H:%M:%S')}. "
                f"If you did not authorise this transaction, please contact us immediately. "
                f"(This is a system-generated email.)"
            )
        else:
            subject = "You have done a UPI txn. Check details!"
            body = (
                f"{bank['name']} Dear Customer, your UPI transaction of Rs. {amount:.2f} to {merchant} "
                f"was successful on {occurred_at.strftime('%d %b, %Y')} at {occurred_at.strftime('%H:%M:%S')}. "
                f"Your available balance has been updated. (This is a system-generated email.)"
            )

        msg_id = f"synth_finance_email_{idx:04d}"
        emails.append({
            "id": msg_id,
            "thread_id": msg_id,
            "history_id": "",
            "subject": subject,
            "from": f"{bank['sender']} <{bank['email']}>",
            "to": TO_ADDRESS,
            "cc": "",
            "date": occurred_at.isoformat(),
            "body_text": body,
            "body_html": "",
            "labels": ["INBOX"],
            "internal_date": occurred_at.isoformat(),
            "snippet": body[:200],
            "raw_payload": {},
            "_synthetic_category": "finance_transaction",
            "_synthetic_bank": bank["name"],
            "_synthetic_merchant": merchant,
            "_synthetic_amount": amount,
            "_synthetic_date_bucket": bucket_name,
        })

with open(SOURCE_DATA_DIR / "financial_emails.json", "w") as f:
    json.dump(emails, f, indent=2)

by_bucket = {}
for e in emails:
    by_bucket.setdefault(e["_synthetic_date_bucket"], []).append(e)
print(f"Generated {len(emails)} financial emails (reference 'now' = {NOW.isoformat()}):")
for bucket, items in by_bucket.items():
    print(f"  {bucket}: {len(items)}")
print(f"Written to {SOURCE_DATA_DIR / 'financial_emails.json'}")
