package com.wi.app.data.remote

import com.squareup.moshi.Moshi
import com.squareup.moshi.kotlin.reflect.KotlinJsonAdapterFactory
import com.wi.app.BuildConfig
import org.json.JSONObject
import retrofit2.Retrofit
import retrofit2.converter.moshi.MoshiConverterFactory
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.POST
import retrofit2.http.PUT
import retrofit2.http.Path
import retrofit2.http.Query

// DTOs mirror the Wi-MVP backend records (ChatDtos / UserDtos) 1:1.
data class UserDto(
    val id: Long,
    val phone: String,
    val displayName: String,
    val createdAt: String,
    val lastActiveAt: String? = null,
    val media: List<MediaDto> = emptyList(),
    /** Base64 Tink public keyset for E2E-encrypting direct messages to this user — null if
     *  they haven't generated/uploaded one yet (older app version). */
    val publicKey: String? = null,
)

data class MediaDto(val id: Long, val kind: String, val url: String, val contentType: String, val sizeBytes: Long, val createdAt: String)

data class ThreadDto(
    val id: Long,
    val kind: String,
    val title: String?,
    val createdBy: Long,
    val acceptedMembers: Long,
    val otherMemberName: String? = null,
    val memberNames: List<String> = emptyList(),
    val messageCount: Long = 0,
    val lastMessageBody: String? = null,
    val lastMessageSenderName: String? = null,
    val lastMessageAt: String? = null,
    val lastMessageEncrypted: Boolean = false,
)

data class MemberDto(
    val id: Long,
    val userId: Long,
    val displayName: String,
    val phone: String,
    val status: String,
    val canAddMembers: Boolean,
    val joinedAt: String,
    val lastActiveAt: String? = null,
)

data class MessageDto(
    val id: Long,
    val threadId: Long,
    val senderId: Long,
    val body: String,
    val encrypted: Boolean = false,
    val sentAt: String,
    val media: List<MediaDto> = emptyList(),
)

data class MessagePageDto(
    val messages: List<MessageDto>,
    val hasMore: Boolean,
)

data class ApprovalDto(
    val id: Long,
    val threadId: Long,
    val threadTitle: String?,
    val candidateId: Long,
    val requestedBy: Long,
    val requesterName: String?,
    val status: String,
)

data class VibeDto(
    val id: Long,
    val topic: String,
    val description: String,
    val createdBy: Long,
    val status: String,
    val threadId: Long? = null,
)

data class InvitationResponse(
    val id: Long,
    val threadId: Long,
    val inviteePhone: String,
    val invitedBy: Long,
    val status: String,
)

data class RecommendationDto(
    val id: Long,
    val vibePostId: Long,
    val suggestedUserId: Long,
    val displayName: String?,
    val phone: String?,
    val score: Double,
    val state: String,
)

data class RegisterRequest(val phone: String, val displayName: String)
data class DirectRequest(val inviteePhone: String, val title: String? = null)
data class GroupRequest(val title: String, val memberPhones: List<String>)
data class VibeRequest(val topic: String, val description: String)
data class VibeDecisionRequest(val action: String, val personId: Long? = null)
data class InviteRequest(val inviteePhone: String)
data class ApproveRequest(val approve: Boolean)
data class UpdateTitleRequest(val title: String)
data class AddMemberRequest(val newUserId: Long)
data class SendMessageRequest(val body: String, val encrypted: Boolean = false)
data class UpdatePublicKeyRequest(val publicKey: String)
data class SendOtpRequest(val phone: String)
data class SendOtpResponse(val sent: Boolean, val message: String)
data class VerifyOtpRequest(val phone: String, val code: String, val displayName: String? = null)
data class UpdateNameRequest(val displayName: String)

/** The /api contact surface of the Wi-MVP chat backend. */
interface ChatApi {

    @POST("api/auth/send-otp")
    suspend fun sendOtp(@Body request: SendOtpRequest): SendOtpResponse

    @POST("api/auth/verify-otp")
    suspend fun verifyOtp(@Body request: VerifyOtpRequest): UserDto

    @PUT("api/auth/users/{userId}/name")
    suspend fun updateName(@Path("userId") userId: Long, @Body request: UpdateNameRequest): UserDto

    @PUT("api/users/{userId}/public-key")
    suspend fun updatePublicKey(@Path("userId") userId: Long, @Body request: UpdatePublicKeyRequest): UserDto

    @POST("api/users")
    suspend fun register(@Body request: RegisterRequest): UserDto

    /** Idempotent in the backend: re-registering with the same phone returns the same user. */
    @GET("api/users/by-phone/{phone}")
    suspend fun userByPhone(@Path("phone") phone: String): UserDto

    /** All registered Wi users (with last-seen) — backs the "New chat" contact picker. */
    @GET("api/users")
    suspend fun listUsers(): List<UserDto>

    @GET("api/threads")
    suspend fun myThreads(@Header("X-User-Id") userId: Long?): List<ThreadDto>

    /** A single thread by id — avoids fetching the whole thread list just to read one entry,
     *  used wherever the caller already knows which thread it wants (e.g. re-fetching an open
     *  conversation's detail). */
    @GET("api/threads/{threadId}")
    suspend fun thread(@Header("X-User-Id") userId: Long?, @Path("threadId") threadId: Long): ThreadDto

    @POST("api/threads/direct")
    suspend fun startDirect(@Header("X-User-Id") userId: Long?, @Body request: DirectRequest): ThreadDto

    @POST("api/threads/groups")
    suspend fun createGroup(@Header("X-User-Id") userId: Long?, @Body request: GroupRequest): ThreadDto

    /** [before] pages backward into history (a message id cursor); [after] fetches only what's
     *  newer than a message id already held locally (mutually exclusive with before); omit both
     *  for the latest page. */
    @GET("api/threads/{threadId}/messages")
    suspend fun messages(
        @Header("X-User-Id") userId: Long?,
        @Path("threadId") threadId: Long,
        @Query("before") before: Long? = null,
        @Query("after") after: Long? = null,
        @Query("limit") limit: Int = 100,
    ): MessagePageDto

    @POST("api/threads/{threadId}/messages")
    suspend fun sendMessage(
        @Header("X-User-Id") userId: Long?,
        @Path("threadId") threadId: Long,
        @Body request: SendMessageRequest,
    ): MessageDto

    @GET("api/threads/{threadId}/members")
    suspend fun members(@Header("X-User-Id") userId: Long?, @Path("threadId") threadId: Long): List<MemberDto>

    @PUT("api/threads/{threadId}")
    suspend fun updateTitle(@Header("X-User-Id") userId: Long?, @Path("threadId") threadId: Long, @Body request: UpdateTitleRequest): ThreadDto

    @POST("api/threads/{threadId}/members")
    suspend fun addMember(@Header("X-User-Id") userId: Long?, @Path("threadId") threadId: Long, @Body request: AddMemberRequest): Unit

    @DELETE("api/threads/{threadId}/members/{memberUserId}")
    suspend fun removeMember(@Header("X-User-Id") userId: Long?, @Path("threadId") threadId: Long, @Path("memberUserId") memberUserId: Long): Unit

    @POST("api/threads/{threadId}/leave")
    suspend fun leaveThread(@Header("X-User-Id") userId: Long?, @Path("threadId") threadId: Long): Unit

    @DELETE("api/threads/{threadId}")
    suspend fun deleteThread(@Header("X-User-Id") userId: Long?, @Path("threadId") threadId: Long): Unit

    @GET("api/approvals/pending")
    suspend fun pendingApprovals(@Header("X-User-Id") userId: Long?): List<ApprovalDto>

    @POST("api/threads/{threadId}/approvals/decide")
    suspend fun decideApproval(
        @Header("X-User-Id") userId: Long?,
        @Path("threadId") threadId: Long,
        @Body request: ApproveRequest,
    ): ApprovalDto

    @POST("api/vibes")
    suspend fun createVibe(@Header("X-User-Id") userId: Long?, @Body request: VibeRequest): VibeDto

    @GET("api/vibes/{vibeId}/recommendations")
    suspend fun recommendations(@Path("vibeId") vibeId: Long): List<RecommendationDto>

    @POST("api/vibes/{vibeId}/decide")
    suspend fun decideVibe(@Header("X-User-Id") userId: Long?, @Path("vibeId") vibeId: Long, @Body request: VibeDecisionRequest): VibeDto

    @POST("api/vibes/{vibeId}/invite")
    suspend fun vibeInvite(@Header("X-User-Id") userId: Long?, @Path("vibeId") vibeId: Long, @Body request: InviteRequest): Unit
}

/**
 * DNS resolution failing (java.net.UnknownHostException) always happens before a single byte of
 * the request is sent — unlike a timeout or dropped connection mid-request, there's no risk of a
 * duplicate side effect (double-sent message, double-created thread) from retrying, regardless of
 * HTTP method. This is the actual common case behind "No internet" showing up even on a real,
 * working WiFi connection: a brief DNS blip (waking from doze, roaming between APs, router
 * hiccup) that resolves itself within a second — every call site used to need its own explicit
 * retry wrapper to tolerate this (most didn't have one); handling it once here covers all of them.
 */
private class DnsRetryInterceptor : okhttp3.Interceptor {
    override fun intercept(chain: okhttp3.Interceptor.Chain): okhttp3.Response {
        val request = chain.request()
        return try {
            chain.proceed(request)
        } catch (e: java.net.UnknownHostException) {
            Thread.sleep(1000)
            chain.proceed(request)
        }
    }
}

object ChatApiFactory {

    // ChatViewModel and WiViewModel each used to call create() independently, so every instance
    // got its own OkHttpClient/connection pool — neither could reuse the other's warm keep-alive
    // connection to the same host, doubling TLS handshakes for no reason. One shared client fixes
    // that; built lazily so it's only spun up once something actually needs it.
    private val instance: ChatApi by lazy {
        val moshi = Moshi.Builder()
            .add(KotlinJsonAdapterFactory())
            .build()
        val client = okhttp3.OkHttpClient.Builder()
            .connectTimeout(60, java.util.concurrent.TimeUnit.SECONDS)
            .readTimeout(60, java.util.concurrent.TimeUnit.SECONDS)
            .writeTimeout(60, java.util.concurrent.TimeUnit.SECONDS)
            .addInterceptor(DnsRetryInterceptor())
            .build()
        Retrofit.Builder()
            .baseUrl(BuildConfig.API_BASE_URL)
            .client(client)
            .addConverterFactory(MoshiConverterFactory.create(moshi))
            .build()
            .create(ChatApi::class.java)
    }

    fun create(): ChatApi = instance

    /**
     * Human-readable failure for the UI, or null if there's nothing the user can act on and it
     * should just fail silently instead of showing backend/plumbing noise. The backend's
     * GlobalExceptionHandler draws the same line server-side: IllegalArgumentException/validation
     * failures (400) carry a real reason as the plain-text body (e.g. "Group limit reached:
     * maximum 8 members per group") — show that. Its catch-all handler (500) wraps whatever
     * unexpected exception it caught as "Unexpected error: ..." — that's an internal bug detail,
     * not something the user caused or can do anything about, so it's suppressed.
     */
    fun messageOf(t: Throwable): String? {
        val raw = t.message ?: ""
        if (raw.contains("No address associated with hostname", ignoreCase = true) ||
            raw.contains("Unable to resolve host", ignoreCase = true) ||
            raw.contains("UnknownHostException", ignoreCase = true)
        ) {
            return "No internet — check WiFi/mobile data. Can't reach ${com.wi.app.BuildConfig.API_BASE_URL}"
        }
        if (raw.contains("timeout", ignoreCase = true) || raw.contains("SocketTimeout", ignoreCase = true)) {
            return "Request timed out — tap retry"
        }
        if (t is retrofit2.HttpException) {
            if (t.code() >= 500) return null
            // For a 4xx, retrofit2.HttpException.message is just the HTTP status line
            // ("HTTP 400 Bad Request") — it never contains the actual server error; read the
            // plain-text response body GlobalExceptionHandler attaches instead.
            val body = runCatching { t.response()?.errorBody()?.string() }.getOrNull()?.trim()
            if (!body.isNullOrBlank()) {
                return if (body.startsWith("{")) {
                    runCatching { JSONObject(body).optString("message").takeIf { it.isNotBlank() } }.getOrNull()
                        ?: body.take(150)
                } else {
                    body.take(150)
                }
            }
            return null
        }
        return raw.substringAfter(": ").take(120).ifBlank { null }
    }
}