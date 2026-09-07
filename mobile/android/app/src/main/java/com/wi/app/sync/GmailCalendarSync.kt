package com.wi.app.sync

import android.content.Context
import com.wi.app.auth.GoogleAuthManager
import com.wi.app.data.CalendarEventEntity
import com.wi.app.data.GmailMessageEntity
import com.wi.app.data.WiDatabase
import com.wi.app.data.remote.CalendarApi
import com.wi.app.data.remote.CalendarEventTime
import com.wi.app.data.remote.GmailApi
import com.wi.app.data.remote.GmailMessageRef
import com.wi.app.data.remote.header

/**
 * The actual on-device Gmail/Calendar pull — real OAuth2 token, real Google REST calls, written
 * straight into the local Room database. Shared by both the interactive "Personalize Wi" import
 * (one-shot, on toggle) and [GmailCalendarSyncWorker] (daily, in the background), so there's one
 * copy of this logic instead of two that can drift apart.
 */
object GmailCalendarSync {

    /** First sync ever (no stored historyId): full pull of the recent inbox, then capture the
     *  mailbox's current historyId as the baseline. Every sync after that: ask the History API
     *  for only what's been added since that baseline — a stale/unknown id (Gmail keeps ~1 week
     *  of history) falls back to a fresh full pull instead of failing outright. */
    suspend fun syncGmail(context: Context, db: WiDatabase): Boolean {
        val token = runCatching { GoogleAuthManager.getAccessToken(context) }.getOrNull()
        if (token == null) {
            android.util.Log.w("GmailSync", "No access token — consent likely not granted or needs to be re-confirmed")
            return false
        }
        try {
            val api = googleRetrofit("https://gmail.googleapis.com/").create(GmailApi::class.java)
            val auth = "Bearer $token"
            val storedHistoryId = db.userProfileDao().get()?.gmailHistoryId

            suspend fun fullPull(): Pair<List<GmailMessageRef>, String?> {
                val refs = api.listMessages(auth).messages ?: emptyList()
                val baseline = runCatching { api.getProfile(auth).historyId }.getOrNull()
                return refs to baseline
            }

            val (refs, newHistoryId) = if (storedHistoryId == null) {
                fullPull()
            } else {
                try {
                    val history = api.listHistory(auth, startHistoryId = storedHistoryId)
                    val added = history.history.orEmpty().flatMap { it.messagesAdded.orEmpty() }.mapNotNull { it.message }
                    added to (history.historyId ?: storedHistoryId)
                } catch (e: retrofit2.HttpException) {
                    if (e.code() == 404) fullPull() else throw e
                }
            }

            val entities = refs.mapNotNull { ref ->
                runCatching { api.getMessage(auth, ref.id) }.getOrNull()?.let { msg ->
                    GmailMessageEntity(
                        id = msg.id,
                        threadId = msg.threadId,
                        subject = msg.header("Subject"),
                        fromAddr = msg.header("From"),
                        toAddr = msg.header("To"),
                        date = msg.header("Date")?.let { parseRfc2822Date(it) },
                        snippet = msg.snippet,
                        bodyText = null,
                        labelIds = msg.labelIds?.joinToString(","),
                    )
                }
            }
            if (entities.isNotEmpty()) db.gmailMessageDao().upsertAll(entities)
            newHistoryId?.let { hid -> db.userProfileDao().get()?.let { db.userProfileDao().update(it.copy(gmailHistoryId = hid)) } }
            return true
        } catch (e: Exception) {
            android.util.Log.e("GmailSync", "Gmail sync failed", e)
            return false
        }
    }

    /** Same shape as [syncGmail]: first sync captures Calendar's nextSyncToken as a baseline,
     *  every sync after that passes it back for an incremental "what changed" pull. A 410 means
     *  the token expired (Google's documented signal) — clear it and fall back to a full pull. */
    suspend fun syncCalendar(context: Context, db: WiDatabase): Boolean {
        val token = runCatching { GoogleAuthManager.getAccessToken(context) }.getOrNull()
        if (token == null) {
            android.util.Log.w("CalendarSync", "No access token — consent likely not granted or needs to be re-confirmed")
            return false
        }
        try {
            val api = googleRetrofit("https://www.googleapis.com/").create(CalendarApi::class.java)
            val auth = "Bearer $token"
            val storedSyncToken = db.userProfileDao().get()?.calendarSyncToken

            suspend fun fullPull() = api.listEvents(auth = auth, orderBy = "startTime", timeMin = java.time.Instant.now().toString())

            val response = if (storedSyncToken == null) {
                fullPull()
            } else {
                try {
                    api.listEvents(auth = auth, syncToken = storedSyncToken)
                } catch (e: retrofit2.HttpException) {
                    if (e.code() == 410) {
                        db.userProfileDao().get()?.let { db.userProfileDao().update(it.copy(calendarSyncToken = null)) }
                        fullPull()
                    } else throw e
                }
            }

            val items = response.items ?: emptyList()
            val entities = items.map { event ->
                val (startMs, allDay) = parseCalendarTime(event.start)
                val (endMs, _) = parseCalendarTime(event.end)
                CalendarEventEntity(
                    id = event.id,
                    calendarId = "primary",
                    title = event.summary,
                    description = event.description,
                    location = event.location,
                    startMs = startMs,
                    endMs = endMs,
                    attendeesJson = event.attendees?.joinToString(",") { it.email ?: it.displayName.orEmpty() },
                    hangoutLink = event.hangoutLink,
                    isAllDay = allDay,
                )
            }
            if (entities.isNotEmpty()) db.calendarEventDao().upsertAll(entities)
            response.nextSyncToken?.let { newToken -> db.userProfileDao().get()?.let { db.userProfileDao().update(it.copy(calendarSyncToken = newToken)) } }
            return true
        } catch (e: Exception) {
            android.util.Log.e("CalendarSync", "Calendar sync failed", e)
            return false
        }
    }

    private fun googleRetrofit(baseUrl: String): retrofit2.Retrofit =
        retrofit2.Retrofit.Builder()
            .baseUrl(baseUrl)
            .addConverterFactory(retrofit2.converter.moshi.MoshiConverterFactory.create())
            .build()

    private fun parseRfc2822Date(value: String): Long? =
        runCatching { java.time.ZonedDateTime.parse(value, java.time.format.DateTimeFormatter.RFC_1123_DATE_TIME).toInstant().toEpochMilli() }.getOrNull()

    /** Returns (epochMillis, isAllDay). Calendar API gives dateTime for timed events, date-only for all-day. */
    private fun parseCalendarTime(time: CalendarEventTime?): Pair<Long?, Boolean> {
        if (time == null) return null to false
        time.dateTime?.let { return runCatching { java.time.Instant.parse(it).toEpochMilli() }.getOrNull() to false }
        time.date?.let { return runCatching { java.time.LocalDate.parse(it).atStartOfDay(java.time.ZoneOffset.UTC).toInstant().toEpochMilli() }.getOrNull() to true }
        return null to false
    }
}
