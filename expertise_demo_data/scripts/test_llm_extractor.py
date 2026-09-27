"""Small, bounded (5-call) verification of the new LLM-based
extract_transaction() against real known samples before deploying -
same real emails the earlier regex version was tested against, so
results are directly comparable.
"""
import asyncio

from wi_ingestion.finance.parser import extract_transaction

SAMPLES = [
    ("A payment was made using your Credit Card",
     "HDFC Bank Dear Customer, Greetings from HDFC Bank. We would like to inform you that Rs. 842.50 has been debited from your HDFC Bank Card towards ZOMATO on 21 Sep, 2026 at 06:16:10. Important Note: If you did not authorise this transaction, please act immediately.",
     "HDFC Bank InstaAlerts <alerts@hdfcbank.bank.in>"),
    ("A payment was made using your Credit Card",
     "ICICI Bank Dear Customer, Greetings from ICICI Bank. We would like to inform you that Rs. 3120.00 has been debited from your ICICI Bank Card towards IRCTC on 12 Sep, 2026 at 06:16:10. This is a system-generated email.",
     "ICICI Bank Alerts <alerts@icicibank.com>"),
    ("You have done a UPI txn. Check details!",
     "SBI Dear Customer, your UPI transaction of Rs. 3002.29 to IRCTC was successful on 12 Sep, 2026 at 06:16:10. Your available balance has been updated.",
     "SBI Card <alerts@sbicard.com>"),
    ("Hello there", "Just checking in, no money mentioned here at all.", "friend@example.com"),
    # A deliberately NEW/unseen bank wording, never in any prompt/pattern -
    # this is the actual point: would a regex have caught this? No. Can
    # the LLM version? This is the real test.
    ("Your Axis Bank account statement",
     "Dear Customer, an amount of USD 58.20 was charged to your Axis Bank Debit Card at NETFLIX.COM on 3 October 2026. Contact us if this wasn't you.",
     "Axis Bank Alerts <noreply@axisbank.com>"),
]


async def main():
    for subject, body, sender in SAMPLES:
        result = await extract_transaction(subject, body, sender)
        print(f"{subject[:40]!r} -> {result}")


asyncio.run(main())
