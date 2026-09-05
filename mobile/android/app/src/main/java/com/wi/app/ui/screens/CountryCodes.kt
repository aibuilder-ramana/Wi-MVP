package com.wi.app.ui.screens

data class CountryDialCode(val name: String, val flag: String, val dialCode: String, val iso: String)

// Dial codes per ITU-T E.164 country calling codes — flag + name to disambiguate the several
// countries that share a dial code (e.g. +1 for US/Canada, +44 for UK/Isle of Man/Jersey). `iso`
// is the ISO 3166-1 alpha-2 code TelephonyManager.getSimCountryIso() returns, used to map a SIM's
// country straight to a dial code for auto-detection.
val COUNTRY_DIAL_CODES: List<CountryDialCode> = listOf(
    CountryDialCode("India", "🇮🇳", "+91", "in"),
    CountryDialCode("United States", "🇺🇸", "+1", "us"),
    CountryDialCode("Canada", "🇨🇦", "+1", "ca"),
    CountryDialCode("United Kingdom", "🇬🇧", "+44", "gb"),
    CountryDialCode("Australia", "🇦🇺", "+61", "au"),
    CountryDialCode("New Zealand", "🇳🇿", "+64", "nz"),
    CountryDialCode("United Arab Emirates", "🇦🇪", "+971", "ae"),
    CountryDialCode("Saudi Arabia", "🇸🇦", "+966", "sa"),
    CountryDialCode("Qatar", "🇶🇦", "+974", "qa"),
    CountryDialCode("Kuwait", "🇰🇼", "+965", "kw"),
    CountryDialCode("Bahrain", "🇧🇭", "+973", "bh"),
    CountryDialCode("Oman", "🇴🇲", "+968", "om"),
    CountryDialCode("Singapore", "🇸🇬", "+65", "sg"),
    CountryDialCode("Malaysia", "🇲🇾", "+60", "my"),
    CountryDialCode("Indonesia", "🇮🇩", "+62", "id"),
    CountryDialCode("Thailand", "🇹🇭", "+66", "th"),
    CountryDialCode("Philippines", "🇵🇭", "+63", "ph"),
    CountryDialCode("Vietnam", "🇻🇳", "+84", "vn"),
    CountryDialCode("Japan", "🇯🇵", "+81", "jp"),
    CountryDialCode("South Korea", "🇰🇷", "+82", "kr"),
    CountryDialCode("China", "🇨🇳", "+86", "cn"),
    CountryDialCode("Hong Kong", "🇭🇰", "+852", "hk"),
    CountryDialCode("Taiwan", "🇹🇼", "+886", "tw"),
    CountryDialCode("Pakistan", "🇵🇰", "+92", "pk"),
    CountryDialCode("Bangladesh", "🇧🇩", "+880", "bd"),
    CountryDialCode("Sri Lanka", "🇱🇰", "+94", "lk"),
    CountryDialCode("Nepal", "🇳🇵", "+977", "np"),
    CountryDialCode("Germany", "🇩🇪", "+49", "de"),
    CountryDialCode("France", "🇫🇷", "+33", "fr"),
    CountryDialCode("Spain", "🇪🇸", "+34", "es"),
    CountryDialCode("Italy", "🇮🇹", "+39", "it"),
    CountryDialCode("Portugal", "🇵🇹", "+351", "pt"),
    CountryDialCode("Netherlands", "🇳🇱", "+31", "nl"),
    CountryDialCode("Belgium", "🇧🇪", "+32", "be"),
    CountryDialCode("Switzerland", "🇨🇭", "+41", "ch"),
    CountryDialCode("Austria", "🇦🇹", "+43", "at"),
    CountryDialCode("Sweden", "🇸🇪", "+46", "se"),
    CountryDialCode("Norway", "🇳🇴", "+47", "no"),
    CountryDialCode("Denmark", "🇩🇰", "+45", "dk"),
    CountryDialCode("Finland", "🇫🇮", "+358", "fi"),
    CountryDialCode("Ireland", "🇮🇪", "+353", "ie"),
    CountryDialCode("Poland", "🇵🇱", "+48", "pl"),
    CountryDialCode("Greece", "🇬🇷", "+30", "gr"),
    CountryDialCode("Turkey", "🇹🇷", "+90", "tr"),
    CountryDialCode("Russia", "🇷🇺", "+7", "ru"),
    CountryDialCode("Ukraine", "🇺🇦", "+380", "ua"),
    CountryDialCode("Israel", "🇮🇱", "+972", "il"),
    CountryDialCode("Egypt", "🇪🇬", "+20", "eg"),
    CountryDialCode("South Africa", "🇿🇦", "+27", "za"),
    CountryDialCode("Nigeria", "🇳🇬", "+234", "ng"),
    CountryDialCode("Kenya", "🇰🇪", "+254", "ke"),
    CountryDialCode("Ghana", "🇬🇭", "+233", "gh"),
    CountryDialCode("Brazil", "🇧🇷", "+55", "br"),
    CountryDialCode("Mexico", "🇲🇽", "+52", "mx"),
    CountryDialCode("Argentina", "🇦🇷", "+54", "ar"),
    CountryDialCode("Chile", "🇨🇱", "+56", "cl"),
    CountryDialCode("Colombia", "🇨🇴", "+57", "co"),
    CountryDialCode("Peru", "🇵🇪", "+51", "pe"),
)

/** Maps a SIM/network ISO country code (e.g. "in", "us") to its dial code, for auto-detecting
 *  the country selector from TelephonyManager without asking the user to pick it every time. */
fun dialCodeForIso(iso: String): String? =
    COUNTRY_DIAL_CODES.firstOrNull { it.iso.equals(iso, ignoreCase = true) }?.dialCode
