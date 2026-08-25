package com.wi.app.ui.chat

import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit

val TIME_FMT = DateTimeFormatter.ofPattern("HH:mm")
val DAY_FMT = DateTimeFormatter.ofPattern("d MMM")

/** "14:05" for today, "3 Aug" otherwise. */
fun friendlyTime(iso: String?): String {
    if (iso.isNullOrBlank()) return ""
    return runCatching {
        val t = Instant.parse(iso).atZone(ZoneId.systemDefault())
        if (t.toLocalDate() == LocalDate.now()) t.format(TIME_FMT) else t.format(DAY_FMT)
    }.getOrNull() ?: ""
}

/** "now", "3m", "2h" style relative time for the thread list. */
fun relativeTime(iso: String?): String {
    if (iso.isNullOrBlank()) return ""
    return runCatching {
        val minutes = ChronoUnit.MINUTES.between(Instant.parse(iso), Instant.now())
        when {
            minutes <= 0 -> "now"
            minutes < 60 -> "${minutes}m"
            minutes < 60 * 24 -> "${minutes / 60}h"
            else -> "${minutes / (60 * 24)}d"
        }
    }.getOrNull() ?: ""
}

val AVATAR_COLORS = longArrayOf(0xFFC0397A, 0xFFD4881F, 0xFF2D6FDB, 0xFF4A7610, 0xFF1F7A5A, 0xFF8A6A12, 0xFF7B3FA0, 0xFFC25E3A)

fun avatarColor(seed: String): Long = AVATAR_COLORS[((seed.hashCode() % AVATAR_COLORS.size) + AVATAR_COLORS.size) % AVATAR_COLORS.size]

fun initials(name: String): String =
    name.trim().split(Regex("\\s+")).filter { it.isNotBlank() }.take(2)
        .joinToString("") { it.firstOrNull()?.uppercaseChar()?.toString() ?: "" }
        .ifEmpty { "?" }