package com.wi.app.state

// Ported 1:1 from the `state` object and renderVals() in
// design/Wi-MVP.dc.html's script block — see docs/screens.md for the
// human-readable screen-by-screen walkthrough this state drives.

enum class Screen { SPLASH, PHONE, OTP, MEET, PRIVACY, HOME }
enum class Tab { ASSISTANT, CHATS }
enum class ImportStep { SOURCES, IMPORTING, DONE }
enum class GalleryView { LIST, CREATE }

data class ChatMsg(val role: String, val text: String) // role: "user" | "wi"

// Holds the raw form fields rather than a pre-assembled prompt string: prompt
// assembly (see the "Use these data sources… Cadence: … Title this brief…"
// template) lives once, in wi_agent.briefs.build_custom_brief_prompt — tested
// in applications/wi_agent/tests/test_briefs.py — not duplicated here.
data class CustomBriefUi(
    val label: String,
    val instructions: String,
    val sources: List<String> = emptyList(),
    val cadence: String = "On demand",
)

data class NewBriefForm(
    val name: String = "",
    val sources: List<String> = emptyList(),
    val cadence: String = "On demand",
    val instructions: String = "",
)

data class LiveThreadPerson(val initial: String, val colorHex: Long)
data class LiveThread(val meta: String, val title: String, val quote: String, val people: List<LiveThreadPerson>)
data class CoolThread(val meta: String, val title: String, val quote: String)

data class WiUiState(
    val screen: Screen = Screen.SPLASH,
    val splashFrozen: Boolean = false,

    // Phone/OTP
    val filled: Int = 0,
    val smsIn: Boolean = false,

    // Meet
    val name: String = "",

    // Home
    val tab: Tab = Tab.ASSISTANT,
    val messages: List<ChatMsg> = emptyList(),
    val thinking: Boolean = false,
    val imported: Boolean = false,

    // Brief menu / gallery
    val briefMenu: Boolean = false,
    val briefGallery: Boolean = false,
    val galleryView: GalleryView = GalleryView.LIST,
    val customBriefs: List<CustomBriefUi> = listOf(
        CustomBriefUi(
            label = "Family & Friends Pulse",
            instructions = "Summarize recent messages from my close family and friends, highlight " +
                "anything that needs a reply or a follow-up, and flag important upcoming dates.",
            sources = listOf("Messages", "Contacts"),
            cadence = "Each morning",
        ),
    ),
    val nb: NewBriefForm = NewBriefForm(),

    // Import sheet
    val importOpen: Boolean = false,
    val impStep: ImportStep = ImportStep.SOURCES,
    val srcMessages: Boolean = true,
    val srcContacts: Boolean = true,
    val osPrompt: Boolean = false,
    val grantedMessages: Boolean = false,
    val grantedContacts: Boolean = false,
    val progress: Int = 0,
    val impPhase: String = "",
)

val SOURCES = listOf("Messages", "Emails", "Calendar", "Contacts", "LinkedIn", "Bank/UPI")
val WHENS = listOf("Morning", "Evening", "Weekly", "On demand")

val BRIEFS: Map<String, String> = mapOf(
    "day" to "Give me my Day Ahead brief.",
    "recap" to "Give me Yesterday's Recap.",
    "travel" to "Give me my Travel Brief for my upcoming trip.",
    "meeting" to "Give me my Weekly Meeting Brief.",
    "spending" to "Give me my Monthly Spending Brief.",
    "payments" to "Give me my Pending Payments Brief.",
)

val LABELS: Map<String, String> = mapOf(
    "day" to "Day Ahead Brief",
    "recap" to "Yesterday's Recap",
    "travel" to "Travel Brief",
    "meeting" to "Weekly Meeting Brief",
    "spending" to "Monthly Spending Brief",
    "payments" to "Pending Payments Brief",
)

// Static mock content for the Chats tab (docs/screens.md §6b — illustrative, not real device data).
val LIVE_THREADS = listOf(
    LiveThread(
        meta = "8 replies · 14m",
        title = "Weekend brunch — Mission or Hayes?",
        quote = "Marisol mentioned Plow has shorter waits now",
        people = listOf(
            LiveThreadPerson("S", 0xFFC0397A),
            LiveThreadPerson("M", 0xFFD4881F),
            LiveThreadPerson("L", 0xFF2D6FDB),
            LiveThreadPerson("D", 0xFF4A7610),
        ),
    ),
    LiveThread(
        meta = "12 replies · 3h",
        title = "Help me pick a wedding venue",
        quote = "Mom: outdoor in October is risky in NorCal",
        people = listOf(
            LiveThreadPerson("A", 0xFFC0397A),
            LiveThreadPerson("D", 0xFF2D6FDB),
            LiveThreadPerson("N", 0xFF1F7A5A),
            LiveThreadPerson("J", 0xFF8A6A12),
        ),
    ),
)

val COOL_THREADS = listOf(
    CoolThread("5 replies · 2d", "Which laptop should I buy?", "Budget is around \$1,500, mostly for design work"),
    CoolThread("3 replies · 4d", "Plan a weekend near Hyderabad", "Somewhere green, under 4 hours drive"),
)
