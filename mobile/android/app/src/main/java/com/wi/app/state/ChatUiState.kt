package com.wi.app.state

import com.wi.app.data.remote.ApprovalDto
import com.wi.app.data.remote.MemberDto
import com.wi.app.data.remote.MessageDto
import com.wi.app.data.remote.RecommendationDto
import com.wi.app.data.remote.ThreadDto

/** Full-screen destinations layered on top of the Home tabs. */
sealed interface ChatRoute {
    data object None : ChatRoute
    data object Vibe : ChatRoute
    data object Direct : ChatRoute
    data class Thread(val threadId: Long) : ChatRoute
    data class Info(val threadId: Long) : ChatRoute
}

/** The thread the user is currently in, with its roster and messages. */
data class ThreadDetail(
    val thread: ThreadDto,
    val members: List<MemberDto> = emptyList(),
    val messages: List<MessageDto> = emptyList(),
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
)