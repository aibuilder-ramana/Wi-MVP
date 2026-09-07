package com.wi.app.data

import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "gmail_message")
data class GmailMessageEntity(
    @PrimaryKey val id: String,
    val threadId: String?,
    val subject: String?,
    val fromAddr: String?,
    val toAddr: String?,
    val date: Long?,
    val snippet: String?,
    val bodyText: String?,
    val labelIds: String?,
    val syncedAt: Long = System.currentTimeMillis(),
)

/** A device contact captured by the "Personalize Wi" Contacts toggle — separate from the New
 *  Chat picker's device contacts, which are always a live ContentResolver read and never stored.
 *  Phone is the primary key since that's the actual identity Wi cares about (matching a contact
 *  to a Wi user/thread), and re-importing naturally de-dupes/refreshes by it. */
@Entity(tableName = "imported_contact")
data class ImportedContactEntity(
    @PrimaryKey val phone: String,
    val name: String,
    val importedAt: Long = System.currentTimeMillis(),
)

@Entity(tableName = "calendar_event")
data class CalendarEventEntity(
    @PrimaryKey val id: String,
    val calendarId: String,
    val title: String?,
    val description: String?,
    val location: String?,
    val startMs: Long?,
    val endMs: Long?,
    val attendeesJson: String?,
    val hangoutLink: String?,
    val isAllDay: Boolean = false,
    val syncedAt: Long = System.currentTimeMillis(),
)
