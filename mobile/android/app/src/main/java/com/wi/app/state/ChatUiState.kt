package com.wi.app.state

import com.wi.app.data.remote.ApprovalDto
import com.wi.app.data.remote.MemberDto
import com.wi.app.data.remote.MessageDto
import com.wi.app.data.remote.RecommendationDto
import com.wi.app.data.remote.ThreadDto
import com.wi.app.data.remote.UserDto

/** Full-screen destinations layered on top of the Home tabs. */
sealed interface ChatRoute {
    data object None : ChatRoute
    data object Vibe : ChatRoute
    data object Direct : ChatRoute
    data class Thread(val threadId: Long) : ChatRoute
    data class Info(val threadId: Long) : ChatRoute
}

/** The thread the user is currently in, with its roster and messages.
 *  [hasMoreOlder] and [loadingOlder] back the "scroll to top loads more history" flow. */
data class ThreadDetail(
    val thread: ThreadDto,
    val members: List<MemberDto> = emptyList(),
    val messages: List<MessageDto> = emptyList(),
    val hasMoreOlder: Boolean = false,
    val loadingOlder: Boolean = false,
)

/** The vibe flow in progress (docs: description -> recommendations -> refine -> done). */
data class VibeFlow(
    val vibeId: Long,
    val topic: String,
    val description: String,
    val recommendations: List<RecommendationDto> = emptyList(),
    val loaded: Boolean = false,
    val finalizing: Boolean = false,
    val refined: Boolean = false,
    val adding: Boolean = false,
)

/** A just-created direct thread whose invitee isn't on Wi yet — offers copy-link/SMS/WhatsApp. */
data class PendingInvite(
    val phone: String,
    val name: String,
    val message: String,
)

data class ChatUiState(
    val route: ChatRoute = ChatRoute.None,
    val ready: Boolean = false,
    val bootstrapping: Boolean = false,
    val myUserId: Long? = null,
    val myPhone: String = "",
    val myName: String = "",
    val threads: List<ThreadDto> = emptyList(),
    val approvals: List<ApprovalDto> = emptyList(),
    val detail: ThreadDetail? = null,
    val detailLoading: Boolean = false,
    val vibe: VibeFlow? = null,
    val sending: Boolean = false,
    val error: String? = null,
    val notice: String? = null,
    /** "New chat" bottom sheet — searchable device contacts, tap one to start a direct chat.
     *  wiUsers is fetched purely to show real "Last seen" for contacts already on Wi. */
    val showNewChat: Boolean = false,
    val newChatQuery: String = "",
    val wiUsers: List<UserDto> = emptyList(),
    val pendingInvite: PendingInvite? = null,
)