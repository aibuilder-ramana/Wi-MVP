"""3 financial emails with heavy real-style boilerplate (dispute
procedures, "do not reply", helpline numbers) - the exact pattern that
caused a real false positive earlier this session, when noise
classification was still keyword-based. Classification is now a direct
LLM judgment call (no keyword list at all), but that's still worth
proving on content shaped exactly like the case that broke the old
approach. Writes its own file (noise_stress_emails.json) - combined into
staged_raw_items.json by assemble_staged_items.py, not appended directly,
so this stays safely rerunnable.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

NOW = datetime.now(timezone.utc)
SOURCE_DATA_DIR = Path(__file__).resolve().parent.parent / "source_data"

BOILERPLATE_EMAILS = [
    {
        "merchant": "ZOMATO",
        "amount": 842.50,
        "bank": "HDFC Bank",
        "days_ago": 3,
        "extra_boilerplate": (
            "Important Note: If you did not authorise this transaction, please act immediately. "
            "Your safety is our top priority, and we are here to help. What You Can Do: "
            "Report Unauthorised Transaction, Call HDFC Bank Helpline at 1800 258 6161, "
            "Submit the Online Dispute Form, Email us at: cc.disputes@hdfc.bank.in. "
            "Block Your Credit Card: Via NetBanking or via SMS. "
            "(This is a system-generated email. Please do not reply.) "
            "For more details on Service charges and Fees, click here. (c) HDFC Bank"
        ),
    },
    {
        "merchant": "IRCTC",
        "amount": 3120.00,
        "bank": "ICICI Bank",
        "days_ago": 12,
        "extra_boilerplate": (
            "This is a system-generated email, please do not reply to this email. "
            "For any queries, please call our 24x7 customer care or visit your nearest ICICI Bank branch. "
            "ICICI Bank Limited. Registered Office: ICICI Bank Towers, Mumbai. "
            "This communication is intended solely for the addressee and is confidential."
        ),
    },
    {
        "merchant": "APOLLO PHARMACY",
        "amount": 415.00,
        "bank": "SBI",
        "days_ago": 1,
        "extra_boilerplate": (
            "Please do not reply to this automated email. If this transaction was not authorised by you, "
            "please block your card immediately via the SBI Card app or call 1860-500-1290. "
            "SBI Card values your relationship and is committed to your financial security."
        ),
    },
]

emails = []
for i, item in enumerate(BOILERPLATE_EMAILS, start=1):
    occurred_at = NOW - timedelta(days=item["days_ago"], hours=6, minutes=15)
    body = (
        f"{item['bank']} Dear Customer, Greetings from {item['bank']}. We would like to inform you that "
        f"Rs. {item['amount']:.2f} has been debited from your {item['bank']} Card towards {item['merchant']} "
        f"on {occurred_at.strftime('%d %b, %Y')} at {occurred_at.strftime('%H:%M:%S')}. "
        f"{item['extra_boilerplate']}"
    )
    msg_id = f"synth_noise_stress_email_{i:02d}"
    emails.append({
        "id": msg_id,
        "thread_id": msg_id,
        "history_id": "",
        "subject": "A payment was made using your Credit Card",
        "from": f"{item['bank']} Alerts <alerts@{item['bank'].lower().replace(' ', '')}.example.com>",
        "to": "jj8951887@gmail.com",
        "cc": "",
        "date": occurred_at.isoformat(),
        "body_text": body,
        "body_html": "",
        "labels": ["INBOX"],
        "internal_date": occurred_at.isoformat(),
        "snippet": body[:200],
        "raw_payload": {},
        "_synthetic_category": "finance_transaction",
        "_synthetic_bank": item["bank"],
        "_synthetic_merchant": item["merchant"],
        "_synthetic_amount": item["amount"],
        "_synthetic_date_bucket": "noise_stress_test",
    })

with open(SOURCE_DATA_DIR / "noise_stress_emails.json", "w") as f:
    json.dump(emails, f, indent=2)

print(f"Generated {len(emails)} noise-stress-test emails -> {SOURCE_DATA_DIR / 'noise_stress_emails.json'}")
for e in emails:
    print(f"  {e['id']}: {e['_synthetic_merchant']} Rs.{e['_synthetic_amount']} - heavy boilerplate, must NOT be skipped")
