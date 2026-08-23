package com.wi.app.state

import android.Manifest
import android.app.Application
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.telephony.SmsManager
import androidx.core.content.ContextCompat
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.wi.app.data.WiDatabase
import com.wi.app.data.local.Contact
import com.wi.app.data.remote.ChatApi
import com.wi.app.data.remote.ChatApiFactory
import com.wi.app.data.remote.DirectRequest
import com.wi.app.data.remote.GroupRequest
import com.wi.app.data.remote.InviteRequest
import com.wi.app.data.remote.RegisterRequest
import com.wi.app.data.remote.SendMessageRequest
import com.wi.app.data.remote.ThreadDto
import com.wi.app.data.remote.VibeRequest
import com.wi.app.data.remote.VibeDecisionRequest
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.filter
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/**
 * Drives the real chat surface of the UI: registers the device's user with
 * the backend (idempotent POST /api/users), then polls the read APIs every
 * couple of seconds so multi-device flows work end to end without shipping
 * a STOMP client yet (topics exist on the backend — a follow-up).
 */
class ChatViewModel(application: Application) : AndroidViewModel(application) {

    private val db = WiDatabase.get(application)
    private val api: ChatApi = ChatApiFactory.create()

    private val _state = MutableStateFlow(ChatUiState())
    val state: StateFlow<ChatUiState> = _state.asStateFlow()

    private var pollJob: Job? = null

    init {
        viewModelScope.launch {
            db.userProfileDao().observe()
                .filter { it != null && !it.phoneNumber.isNullOrBlank() }
                .first()?.let { bootstrap(it.phoneNumber.orEmpty(), it.firstName) }
        }
    }

    /** Registers on the backend (idempotent) and starts polling. */
    fun bootstrap(phone: String, displayName: String) {
        _state.update { it.copy(bootstrapping = true, myPhone = phone, myName = displayName) }
        viewModelScope.launch {
            runCatching { api.register(RegisterRequest(phone, displayName)) }
                .onSuccess { user ->
                    _state.update {
                        it.copy(
                            bootstrapping = false,
                            ready = true,
                            myUserId = user.id,
                            myName = user.displayName,
                        )
                    }
                    startPolling()
                }
                .onFailure { t ->
                    _state.update { it.copy(bootstrapping = false, error = ChatApiFactory.messageOf(t)) }
                }
        }
    }

    fun retryBootstrap() = bootstrap(_state.value.myPhone, _state.value.myName)

    // ---- Navigation ----

    fun backToChats() {
        _state.update { it.copy(route = ChatRoute.None, detail = null, notice = null) }
        refreshForCurrentRoute()
    }

    fun openThread(threadId: Long) {
        _state.update { it.copy(route = ChatRoute.Thread(threadId)) }
        refreshForCurrentRoute()
    }

    fun openInfo(threadId: Long) {
        _state.update { it.copy(route = ChatRoute.Info(threadId)) }
        refreshForCurrentRoute()
    }

    fun openVibe() = _state.update { it.copy(route = ChatRoute.Vibe) }

    fun openDirect() = _state.update { it.copy(route = ChatRoute.Direct) }

    fun clearError() = _state.update { it.copy(error = null) }

    // ---- Threads ----

    /** One picked contact starts a direct chat; more than one becomes a group named by the user. */
    fun startChat(chatName: String, contacts: List<Contact>) {
        if (contacts.isEmpty()) return
        val trimmedName = chatName.trim()
        if (contacts.size == 1) {
            startDirect(contacts[0].phone, trimmedName.ifEmpty { null })
        } else {
            val fallback = contacts.take(2).joinToString(", ") { it.name } +
                if (contacts.size > 2) " +${contacts.size - 2}" else ""
            createGroup(trimmedName.ifEmpty { fallback }, contacts.map { it.phone })
        }
    }

    fun startDirect(inviteePhone: String, title: String? = null) {
        val me = _state.value.myUserId ?: return
        viewModelScope.launch {
            runCatching { api.startDirect(me, DirectRequest(inviteePhone, title)) }
                .onSuccess {
                    // If invitee not on Wi, backend created invitation (acceptedMembers==1). Fire device SMS invite.
                    if (it.acceptedMembers <= 1) sendSmsInvite(inviteePhone, title ?: "a direct chat", it.id)
                    openThread(it.id)
                }
                .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
        }
    }

    private fun sendSmsInvite(phone: String, threadTitle: String, threadId: Long) {
        val ctx = getApplication<Application>()
        val body = "${_state.value.myName} invited you to '$threadTitle' on Wi. Join: https://wi-backend-z5d0.onrender.com/invite/$threadId — Install Wi and sign up with this number to accept."
        try {
            if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.SEND_SMS) == PackageManager.PERMISSION_GRANTED) {
                SmsManager.getDefault().sendTextMessage(phone, null, body, null, null)
                _state.update { it.copy(notice = "Invite SMS sent to $phone") }
            } else {
                // Fallback to SMS composer intent (no permission needed)
                val intent = Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:$phone")).apply {
                    putExtra("sms_body", body)
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                ctx.startActivity(intent)
            }
        } catch (e: Exception) {
            _state.update { it.copy(notice = "Invite created for $phone — SMS not sent (${e.message})") }
        }
    }

    fun createGroup(title: String, memberPhones: List<String>) {
        val me = _state.value.myUserId ?: return
        viewModelScope.launch {
            runCatching { api.createGroup(me, GroupRequest(title, memberPhones)) }
                .onSuccess { openThread(it.id) }
                .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
        }
    }

    fun sendMessage(text: String) {
        val me = _state.value.myUserId ?: return
        val threadId = (_state.value.route as? ChatRoute.Thread)?.threadId ?: return
        if (text.isBlank() || _state.value.sending) return
        _state.update { it.copy(sending = true) }
        viewModelScope.launch {
            runCatching { api.sendMessage(me, threadId, SendMessageRequest(text)) }
                .onSuccess { refreshForCurrentRoute() }
                .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
            _state.update { it.copy(sending = false) }
        }
    }

    fun decideApproval(threadId: Long, approve: Boolean) {
        val me = _state.value.myUserId ?: return
        viewModelScope.launch {
            runCatching { api.decideApproval(me, threadId, com.wi.app.data.remote.ApproveRequest(approve)) }
                .onSuccess { refreshForCurrentRoute() }
                .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
        }
    }

    // ---- Members / info ----

    fun resolvePhoneToUserId(phone: String, onFound: (Long) -> Unit) {
        viewModelScope.launch {
            runCatching { api.userByPhone(phone) }
                .onSuccess { onFound(it.id) }
                .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
        }
    }

    fun addMemberByUserId(threadId: Long, userId: Long) {
        val me = _state.value.myUserId ?: return
        viewModelScope.launch {
            runCatching { api.addMember(me, threadId, com.wi.app.data.remote.AddMemberRequest(userId)) }
                .onSuccess { refreshForCurrentRoute() }
                .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
        }
    }

    /**
     * Add a picked contact to a thread: already on Wi -> member immediately;
     * not on Wi yet -> an invitation is sent and resolves when they sign up.
     */
    fun addContactToThread(threadId: Long, contact: Contact) {
        val me = _state.value.myUserId ?: return
        viewModelScope.launch {
            runCatching { api.userByPhone(contact.phone) }
                .onSuccess { user ->
                    runCatching { api.addMember(me, threadId, com.wi.app.data.remote.AddMemberRequest(user.id)) }
                        .onSuccess {
                            _state.update { it.copy(notice = "Added ${user.displayName} to the thread") }
                            refreshForCurrentRoute()
                        }
                        .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
                }
                .onFailure {
                    runCatching { api.inviteToThread(me, threadId, InviteRequest(contact.phone)) }
                        .onSuccess {
                            _state.update { it.copy(notice = "Invite sent to ${contact.name} — they join when they sign up") }
                            sendSmsInvite(contact.phone, "group chat", threadId)
                        }
                        .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
                }
        }
    }

    fun removeMember(threadId: Long, memberUserId: Long) {
        val me = _state.value.myUserId ?: return
        if (memberUserId == me) return
        viewModelScope.launch {
            runCatching { api.removeMember(me, threadId, memberUserId) }
                .onSuccess { refreshForCurrentRoute() }
                .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
        }
    }

    fun updateTitle(threadId: Long, newTitle: String) {
        val me = _state.value.myUserId ?: return
        if (newTitle.isBlank()) return
        viewModelScope.launch {
            runCatching { api.updateTitle(me, threadId, com.wi.app.data.remote.UpdateTitleRequest(newTitle)) }
                .onSuccess { refreshForCurrentRoute() }
                .onFailure { t -> _state.update { it.copy(error = com.wi.app.data.remote.ChatApiFactory.messageOf(t)) } }
        }
    }

    fun leaveThread(threadId: Long) {
        val me = _state.value.myUserId ?: return
        viewModelScope.launch {
            runCatching { api.leaveThread(me, threadId) }
                .onSuccess { backToChats() }
                .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
        }
    }

    fun deleteThread(threadId: Long) {
        val me = _state.value.myUserId ?: return
        viewModelScope.launch {
            runCatching { api.deleteThread(me, threadId) }
                .onSuccess { backToChats() }
                .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
        }
    }

    // ---- Vibe flow ----

    fun createVibeFlow(description: String) {
        val me = _state.value.myUserId ?: return
        _state.update { it.copy(vibe = VibeFlow(vibeId = -1, topic = "vibe", description = description)) }
        viewModelScope.launch {
            runCatching { api.createVibe(me, VibeRequest("vibe", description)) }
                .onSuccess { vibe ->
                    _state.update { it.copy(vibe = VibeFlow(vibe.id, vibe.topic, vibe.description)) }
                    loadRecommendations(vibe.id)
                }
                .onFailure { t ->
                    _state.update { it.copy(error = ChatApiFactory.messageOf(t), vibe = null) }
                }
        }
    }

    fun loadRecommendations(vibeId: Long) {
        viewModelScope.launch {
            runCatching { api.recommendations(vibeId) }
                .onSuccess { recs -> _state.update { it.copy(vibe = it.vibe?.copy(recommendations = recs, loaded = true)) } }
                .onFailure { t ->
                    _state.update { it.copy(error = ChatApiFactory.messageOf(t), vibe = it.vibe?.copy(loaded = true)) }
                }
        }
    }

    /**
     * Add contacts (picked from the searchable contact list) into the vibe:
     * each is resolved to a Wi user by phone, then added via the decide API.
     */
    fun vibeAddContacts(contacts: List<Contact>) {
        if (contacts.isEmpty()) return
        val vibeId = _state.value.vibe?.vibeId ?: return
        val me = _state.value.myUserId ?: return
        _state.update { it.copy(vibe = it.vibe?.copy(adding = true)) }
        viewModelScope.launch {
            var failed: String? = null
            for (c in contacts) {
                val userId = runCatching { api.userByPhone(c.phone) }.getOrNull()?.id
                if (userId == null) {
                    failed = "Couldn't find ${c.name} on Wi yet — they need to join first."
                    break
                }
                runCatching { api.decideVibe(me, vibeId, VibeDecisionRequest("add", userId)) }
                    .onFailure { t -> failed = ChatApiFactory.messageOf(t) }
                if (failed != null) break
            }
            _state.update { it.copy(vibe = it.vibe?.copy(adding = false), error = failed) }
            if (failed == null) loadRecommendations(vibeId)
        }
    }

    /** Drop a recommendation card (takes the recommendation id, see backend decide "remove"). */
    fun vibeRemove(personId: Long) {
        val vibeId = _state.value.vibe?.vibeId ?: return
        val me = _state.value.myUserId ?: return
        viewModelScope.launch {
            runCatching { api.decideVibe(me, vibeId, VibeDecisionRequest("remove", personId)) }
                .onSuccess { loadRecommendations(vibeId) }
                .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
        }
    }

    /** Finalize: backend creates the thread with pending-approval members. */
    fun finishVibe() {
        val vibeId = _state.value.vibe?.vibeId ?: return
        val me = _state.value.myUserId ?: return
        _state.update { it.copy(vibe = it.vibe?.copy(finalizing = true)) }
        viewModelScope.launch {
            runCatching { api.decideVibe(me, vibeId, VibeDecisionRequest("done")) }
                .onSuccess { vibe ->
                    val threadId = vibe.threadId
                    _state.update { it.copy(vibe = null) }
                    if (threadId != null) openThread(threadId)
                }
                .onFailure { t ->
                    _state.update {
                        it.copy(error = ChatApiFactory.messageOf(t), vibe = it.vibe?.copy(finalizing = false))
                    }
                }
        }
    }

    // ---- Polling ----

    private fun startPolling() {
        if (pollJob != null) return
        pollJob = viewModelScope.launch {
            while (true) {
                refreshForCurrentRoute()
                delay(2000)
            }
        }
    }

    private fun refreshForCurrentRoute() {
        val s = _state.value
        if (!s.ready) return
        viewModelScope.launch {
            val me = s.myUserId ?: return@launch
            val threads = runCatching { api.myThreads(me) }.getOrNull()
            val approvals = runCatching { api.pendingApprovals(me) }.getOrNull()
            val detail = when (val route = s.route) {
                is ChatRoute.Thread -> fetchDetail(route.threadId)
                is ChatRoute.Info -> fetchDetail(route.threadId)
                else -> null
            }
            val refreshedDetail = (detail as? DetailResult.Ok)?.value
            if (detail is DetailResult.Error) {
                _state.update { it.copy(error = detail.message) }
                return@launch
            }
            _state.update {
                it.copy(
                    threads = threads ?: it.threads,
                    approvals = approvals ?: it.approvals,
                    detail = refreshedDetail ?: it.detail,
                )
            }
        }
    }

    private sealed interface DetailResult {
        data class Ok(val value: ThreadDetail) : DetailResult
        data class Error(val message: String) : DetailResult
    }

    private suspend fun fetchDetail(threadId: Long): DetailResult {
        return runCatching {
            val thread = api.myThreads(_state.value.myUserId).firstOrNull { it.id == threadId }
                ?: ThreadDto(id = threadId, kind = "", title = null, createdBy = -1, acceptedMembers = 0)
            val members = api.members(threadId)
            val messages = api.messages(threadId)
            ThreadDetail(thread, members.filter { it.status != "REMOVED" && it.status != "LEFT" }, messages)
        }.fold(
            onSuccess = { DetailResult.Ok(it) },
            onFailure = { DetailResult.Error(ChatApiFactory.messageOf(it)) },
        )
    }

    override fun onCleared() {
        pollJob?.cancel()
        super.onCleared()
    }
}