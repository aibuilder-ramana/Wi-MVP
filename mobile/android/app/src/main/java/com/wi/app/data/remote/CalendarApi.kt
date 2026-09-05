package com.wi.app.data.remote

import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.Query

/** Google Calendar API v3 — read-only, scoped to calendar.events.readonly. */
interface CalendarApi {

    // Google rejects orderBy/timeMin combined with syncToken (incremental sync returns changes
    // in an unspecified order, not sorted by start time) — so both call shapes share one method
    // with nullable params: pass orderBy+timeMin for a full pull, or syncToken alone to go
    // incremental, never both.
    @GET("calendar/v3/calendars/primary/events")
    suspend fun listEvents(
        @Header("Authorization") auth: String,
        @Query("maxResults") maxResults: Int = 20,
        @Query("orderBy") orderBy: String? = null,
        @Query("singleEvents") singleEvents: Boolean = true,
        @Query("timeMin") timeMin: String? = null,
        @Query("syncToken") syncToken: String? = null,
    ): CalendarListResponse
}

/** [nextSyncToken] is only present once all pages of a sync have been read — store it and pass
 *  it back as [CalendarApi.listEvents]'s syncToken next time for an incremental pull. */
data class CalendarListResponse(val items: List<CalendarEvent>? = null, val nextSyncToken: String? = null)

data class CalendarEvent(
    val id: String,
    val summary: String? = null,
    val description: String? = null,
    val location: String? = null,
    val start: CalendarEventTime? = null,
    val end: CalendarEventTime? = null,
    val attendees: List<CalendarAttendee>? = null,
    val hangoutLink: String? = null,
)

data class CalendarEventTime(val dateTime: String? = null, val date: String? = null)

data class CalendarAttendee(val email: String? = null, val displayName: String? = null)
