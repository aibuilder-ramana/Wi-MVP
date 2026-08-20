package com.wi.app.data.local

/** A phone contact on the user's device (names + numbers, no imports yet). */
data class Contact(val name: String, val phone: String)

/**
 * Stand-in for the contacts imported from the user's mobile (see the Import
 * flow on the Assistant tab). Search matches name substring or any digits of
 * the phone number. "Bob"/"Alice" entries match the demo users already on Wi.
 */
object MockContacts {

    val all: List<Contact> = listOf(
        Contact("Bob", "910000000032"),
        Contact("Alice", "+919100000000310"),
        Contact("Priya Sharma", "919175231400"),
        Contact("Rohan Mehta", "919801324488"),
        Contact("Sneha Iyer", "919560818270"),
        Contact("Arjun Nair", "919876543210"),
        Contact("Kavita Rao", "919617553010"),
        Contact("Vikram Singh", "919717205601"),
        Contact("Ananya Gupta", "919345678901"),
        Contact("Ishaan Kapoor", "919580440120"),
        Contact("Meera Pillai", "919733412087"),
        Contact("Aditya Verma", "919823456701"),
        Contact("Farah Khan", "919207651903"),
        Contact("Nikhil Reddy", "919489012376"),
        Contact("Divya Menon", "919611223344"),
        Contact("Sahil Kulkarni", "919987654320"),
        Contact("Ritika Joshi", "919210987654"),
        Contact("Aman Chauhan", "919344556677"),
        Contact("Tanvi Desai", "919855443322"),
        Contact("Yash Bhatia", "919122334455"),
    )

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