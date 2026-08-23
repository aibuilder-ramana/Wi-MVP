package com.wi.app.data.local

/** A phone contact on the user's device (names + numbers, no imports yet). */
data class Contact(val name: String, val phone: String)

/**
 * Stand-in for the contacts imported from the user's mobile (see the Import
 * flow on the Assistant tab). Search matches name substring or any digits of
 * the phone number. "Bob"/"Alice" entries match the demo users already on Wi.
 */
object MockContacts {

    val all: List<Contact> = emptyList()

    /** Name substring or phone-digit substring, case-insensitive. Empty query returns everyone. */
    fun search(query: String): List<Contact> {
        val q = query.trim().lowercase()
        if (q.isEmpty()) return all
        val qDigits = q.filter { it.isDigit() }
        return all.filter { c ->
            c.name.lowercase().contains(q) ||
                (qDigits.isNotEmpty() && c.phone.filter { it.isDigit() }.contains(qDigits))
        }
    }
}