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
