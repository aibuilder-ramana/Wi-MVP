package com.wi.app.data.remote

import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.Path
import retrofit2.http.Query

/** Gmail API v1 — read-only, scoped to gmail.readonly. */
interface GmailApi {

    @GET("gmail/v1/users/me/messages")
    suspend fun listMessages(
        @Header("Authorization") auth: String,
        @Query("maxResults") maxResults: Int = 20,
        @Query("labelIds") labelIds: String = "INBOX",
    ): GmailListResponse

    @GET("gmail/v1/users/me/messages/{id}")
    suspend fun getMessage(
        @Header("Authorization") auth: String,
        @Path("id") id: String,
        @Query("format") format: String = "metadata",
        @Query("metadataHeaders") headers: List<String> = listOf("Subject", "From", "To", "Date"),
    ): GmailMessage
}

data class GmailListResponse(
    val messages: List<GmailMessageRef>? = null,
    val nextPageToken: String? = null,
)

data class GmailMessageRef(val id: String, val threadId: String? = null)

data class GmailMessage(
    val id: String,
    val threadId: String? = null,
    val snippet: String? = null,
    val labelIds: List<String>? = null,
    val payload: GmailPayload? = null,
)

data class GmailPayload(val headers: List<GmailHeader>? = null)

data class GmailHeader(val name: String, val value: String)

fun GmailMessage.header(name: String): String? =
    payload?.headers?.firstOrNull { it.name.equals(name, ignoreCase = true) }?.value
