"""Pure rules of the Wi Experts onboarding: which market a phone belongs to,
the suggested prices, the price limits and the consent texts in force. No
I/O, so they're cheap to test and the same everywhere they're used.
"""
import math
import re
import unicodedata

MARKETS = ("IN", "US")
CURRENCY = {"IN": "INR", "US": "USD"}

# +1 is shared by the US, Canada and most of the Caribbean (the North
# American Numbering Plan). These area codes are NOT the US, so they don't
# open the US market. US territories (Puerto Rico 787/939, USVI 340, Guam
# 671, Northern Marianas 670, American Samoa 684) stay US. Source: NANPA's
# area code list (nationalnanpa.com); re-check when Canada adds codes. When
# unsure a code is left out: wrongly accepting a Canadian overlay is less
# harmful than refusing a US expert.
NON_US_NANP_AREA_CODES = frozenset({
    # Canada
    "204", "226", "236", "249", "250", "263", "289", "306", "343", "354", "365", "367", "368", "382",
    "403", "416", "418", "428", "431", "437", "438", "450", "468", "474", "506", "514", "519", "548",
    "579", "581", "584", "587", "600", "604", "613", "639", "647", "672", "683", "705", "709", "742",
    "753", "778", "780", "782", "807", "819", "825", "867", "873", "879", "902", "905", "942",
    # Caribbean and Atlantic countries in the plan
    "242", "246", "264", "268", "284", "345", "441", "473", "649", "658", "664", "721", "758", "767", "784",
    "809", "829", "849", "868", "869", "876",
})


def market_of_phone(phone_number: str | None) -> str | None:
    """"IN" for an Indian mobile (+91 + 10 digits), "US" for a +1 number
    outside the non-US area codes above, otherwise None."""
    digits = re.sub(r"\D", "", phone_number or "")
    if len(digits) == 12 and digits.startswith("91"):
        return "IN"
    if len(digits) == 11 and digits.startswith("1") and digits[1:4] not in NON_US_NANP_AREA_CODES:
        return "US"
    return None


# The browser's time zone decides the v2 market silently (D42): India's
# zones are India; any other one is US. Never None, never asked.
INDIA_TIMEZONES = frozenset({"Asia/Kolkata", "Asia/Calcutta"})


def market_of_timezone(tz: str | None) -> str:
    return "IN" if (tz or "").strip() in INDIA_TIMEZONES else "US"


def _ascii_words(*parts: str | None) -> list[str]:
    raw = " ".join(part for part in parts if part)
    ascii_text = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    return [re.sub(r"[^a-z0-9]", "", word.lower()) for word in ascii_text.split()]


def linkedin_guesses(first_name: str | None, last_name: str | None) -> list[str]:
    """The LinkedIn profile URLs guessed from the Google name (D42): at most
    three, never verified until the expert picks one. Lowercase, accents
    dropped, only letters and numbers."""
    words = [word for word in _ascii_words(first_name, last_name) if word]
    if not words:
        return []
    if len(words) == 1:
        slugs = [words[0]]
    elif len(words) == 2:
        slugs = [f"{words[0]}-{words[1]}", "".join(words), f"{words[1]}-{words[0]}"]
    else:
        slugs = ["-".join(words), f"{words[0]}-{words[-1]}", f"{words[0]}{words[-1]}"]
    urls: list[str] = []
    for slug in slugs:
        url = f"https://www.linkedin.com/in/{slug}"
        if url not in urls:
            urls.append(url)
    return urls[:3]


# --- Prices (minor units: paise, cents) -------------------------------------
# A fixed, orientative curve, not AI and not market data: the hourly rate Wi
# suggests, and shorter calls cost more per minute (30 min = 60% of the hour).
# The front shows these; it never computes them.

HOURLY_MINOR = {"INR": 200_000, "USD": 12_000}          # ₹2,000 · US$120
STEP_MINOR = {"INR": 5_000, "USD": 500}                 # ₹50 · $5
PRICE_LIMITS_MINOR = {"INR": (5_000, 10_000_000), "USD": (500, 200_000)}  # ₹50–₹100,000 · $5–$2,000
SUGGESTED_DURATIONS = (15, 30, 45, 60)
_HALF_HOUR_SHARE = 0.6


def suggested_price_minor(minutes: int, currency: str) -> int:
    hourly, step = HOURLY_MINOR[currency], STEP_MINOR[currency]
    curve = math.log(_HALF_HOUR_SHARE) / math.log(0.5)
    return max(step, int(round(hourly * (minutes / 60) ** curve / step)) * step)


def price_error(price_minor: int, currency: str) -> str | None:
    low, high = PRICE_LIMITS_MINOR[currency]
    if not low <= price_minor <= high:
        return f"price must be between {low} and {high} ({currency} minor units)"
    if price_minor % STEP_MINOR[currency]:
        return f"price must be a multiple of {STEP_MINOR[currency]} ({currency} minor units)"
    return None


# --- Consents ----------------------------------------------------------------
# The version in force of each text, per market. Bump it when a text changes:
# the API then asks the expert to accept the new one. Placeholder dates until
# the legal texts are written and reviewed (India: DPDP Act; US: state laws).

CONSENT_KINDS = ("terms", "privacy_notice", "id_check", "voice")
REQUIRED_TO_START = ("terms", "privacy_notice")
CURRENT_CONSENTS: dict[str, dict[str, str]] = {
    "IN": {"terms": "2026-12-01", "privacy_notice": "2026-12-01", "id_check": "2026-12-01", "voice": "2026-12-01"},
    "US": {"terms": "2026-12-01", "privacy_notice": "2026-12-01", "id_check": "2026-12-01", "voice": "2026-12-01"},
}
