package com.wi.app.data.remote

import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.Query

/** Google Calendar API v3 — read-only, scoped to calendar.events.readonly. */
interface CalendarApi {

    @GET("calendar/v3/calendars/primary/events")
    suspend fun listEvents(
        @Header("Authorization") auth: String,
        @Query("maxResults") maxResults: Int = 20,
        @Query("orderBy") orderBy: String = "startTime",
        @Query("singleEvents") singleEvents: Boolean = true,
        @Query("timeMin") timeMin: String,
    ): CalendarListResponse
}

data class CalendarListResponse(val items: List<CalendarEvent>? = null)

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
