package com.wi.app.state

import android.app.Application
import android.content.Intent
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.wi.app.data.ChatMessageCacheEntity
import com.wi.app.data.ChatThreadCacheEntity
import com.wi.app.data.WiDatabase
import com.wi.app.data.local.Contact
import com.wi.app.data.remote.ChatApi
import com.wi.app.data.remote.ChatApiFactory
import com.wi.app.data.remote.DirectRequest
import com.wi.app.data.remote.GroupRequest
import com.wi.app.data.remote.InviteRequest
import com.wi.app.data.remote.MessageDto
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
    private var webSocket: com.wi.app.data.remote.ChatWebSocket? = null

    init {
        viewModelScope.launch {
            db.userProfileDao().observe()
                .filter { it != null && !it.phoneNumber.isNullOrBlank() }
                .first()?.let { bootstrap(it.phoneNumber.orEmpty(), it.firstName) }
        }
        // Observe local thread cache for instant UI (number is unique id, name from local)
        viewModelScope.launch {
            db.chatThreadCacheDao().observeAll().collect { cached ->
                val dtos = cached.map { e ->
                    ThreadDto(id = e.id, kind = e.kind, title = e.title ?: e.inviteeName, createdBy = e.createdBy, acceptedMembers = e.acceptedMembers)
                }
                // Merge with any optimistic threads not yet in cache (negative ids)
                _state.update { s ->
                    val remoteIds = dtos.map { it.id }.toSet()
                    val keepOptimistic = s.threads.filter { it.id < 0 && it.id !in remoteIds }
                    s.copy(threads = (dtos + keepOptimistic).distinctBy { it.id })
                }
            }
        }
    }

    private fun connectWs(threadId: Long) {
        val me = _state.value.myUserId ?: return
        webSocket?.disconnect()
        webSocket = com.wi.app.data.remote.ChatWebSocket(me,
            onHistory = { history ->
                val sorted = history.sortedBy { it.sentAt }.distinctBy { it.id }
                _state.update { s ->
                    val d = s.detail
                    if (d != null && d.thread.id == threadId) {
                        s.copy(detail = d.copy(messages = sorted))
                    } else s
                }
                viewModelScope.launch {
                    val entities = sorted.map { m ->
                        val epoch = try { java.time.Instant.parse(m.sentAt).toEpochMilli() } catch (_: Exception) { System.currentTimeMillis() }
                        ChatMessageCacheEntity(id = m.id, threadId = threadId, senderId = m.senderId, body = m.body, sentAt = epoch, pending = false)
                    }
                    if (entities.isNotEmpty()) db.chatMessageCacheDao().insertAll(entities)
                }
            },
            onNewMessage = { msg ->
                _state.update { s ->
                    val d = s.detail
                    if (d != null && d.thread.id == threadId) {
                        if (d.messages.any { it.id == msg.id }) s else s.copy(detail = d.copy(messages = (d.messages + msg).sortedBy { it.sentAt }.distinctBy { it.id }))
                    } else s
                }
                viewModelScope.launch {
                    val epoch = try { java.time.Instant.parse(msg.sentAt).toEpochMilli() } catch (_: Exception) { System.currentTimeMillis() }
                    db.chatMessageCacheDao().insert(ChatMessageCacheEntity(id = msg.id, threadId = threadId, senderId = msg.senderId, body = msg.body, sentAt = epoch, pending = false))
                }
            }
        ).also { it.connect(threadId) }
    }

    private fun disconnectWs() {
        webSocket?.disconnect()
        webSocket = null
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
        disconnectWs()
        _state.update { it.copy(route = ChatRoute.None, detail = null, notice = null) }
        refreshForCurrentRoute()
    }

    private var currentThreadJob: Job? = null

    fun openThread(threadId: Long) {
        currentThreadJob?.cancel()
        // Instant from local cache (no lag) — show title/messages immediately, then background fetch with loader
        currentThreadJob = viewModelScope.launch {
            val cachedThread = db.chatThreadCacheDao().getById(threadId)
            val cachedMsgs = db.chatMessageCacheDao().getForThread(threadId)
            // Only update if still on same thread (avoid quick switch showing wrong group)
            if (_state.value.route !is ChatRoute.Thread || (_state.value.route as ChatRoute.Thread).threadId != threadId) {
                // Route changed while loading cache, don't overwrite
                if (cachedThread != null) {
                    val dto = ThreadDto(id = cachedThread.id, kind = cachedThread.kind, title = cachedThread.title ?: cachedThread.inviteeName, createdBy = cachedThread.createdBy, acceptedMembers = cachedThread.acceptedMembers)
                    val msgs = cachedMsgs.map { MessageDto(id = it.id, threadId = it.threadId, senderId = it.senderId, body = it.body, sentAt = java.time.Instant.ofEpochMilli(it.sentAt).toString(), media = emptyList()) }
                        .sortedBy { it.sentAt }.distinctBy { it.id }
                    val members = emptyList<com.wi.app.data.remote.MemberDto>()
                    // Double-check still same thread before updating
                    if ((_state.value.route as? ChatRoute.Thread)?.threadId == threadId) {
                        _state.update { it.copy(detail = ThreadDetail(dto, members, msgs), detailLoading = cachedMsgs.isEmpty()) }
                    }
                }
                return@launch
            }
            if (cachedThread != null) {
                val dto = ThreadDto(id = cachedThread.id, kind = cachedThread.kind, title = cachedThread.title ?: cachedThread.inviteeName, createdBy = cachedThread.createdBy, acceptedMembers = cachedThread.acceptedMembers)
                val msgs = cachedMsgs.map { MessageDto(id = it.id, threadId = it.threadId, senderId = it.senderId, body = it.body, sentAt = java.time.Instant.ofEpochMilli(it.sentAt).toString(), media = emptyList()) }
                    .sortedBy { it.sentAt }.distinctBy { it.id }
                val members = emptyList<com.wi.app.data.remote.MemberDto>()
                _state.update { it.copy(route = ChatRoute.Thread(threadId), detail = ThreadDetail(dto, members, msgs), detailLoading = cachedMsgs.isEmpty()) }
            } else {
                _state.update { it.copy(route = ChatRoute.Thread(threadId), detailLoading = true) }
            }
        }
        // Background fetch from backend (single server) then WS live
        refreshForCurrentRoute()
        connectWs(threadId)
    }

    fun openInfo(threadId: Long) {
        disconnectWs()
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
        // Optimistic local: show thread instantly with phone as unique id + name from contacts
        val inviteeName = _state.value.threads.firstOrNull { it.id == me }?.title // fallback, will resolve via contacts
        val optimisticId = -System.currentTimeMillis()
        val optimistic = ThreadDto(id = optimisticId, kind = "DIRECT", title = title ?: inviteeName, createdBy = me, acceptedMembers = 1)
        viewModelScope.launch {
            // Save to local cache for instant UI + persistence
            runCatching {
                db.chatThreadCacheDao().upsert(
                    ChatThreadCacheEntity(id = optimisticId, kind = "DIRECT", title = title, createdBy = me, acceptedMembers = 1, inviteeName = title, inviteePhone = inviteePhone, updatedAt = System.currentTimeMillis())
                )
            }
            _state.update { it.copy(threads = listOf(optimistic) + it.threads) }
            openThread(optimisticId)
            runCatching { api.startDirect(me, DirectRequest(inviteePhone, title)) }
                .onSuccess { real ->
                    // Replace optimistic with real from backend, keep local name
                    db.chatThreadCacheDao().deleteById(optimisticId)
                    db.chatThreadCacheDao().upsert(
                        ChatThreadCacheEntity(id = real.id, kind = real.kind, title = real.title ?: title, createdBy = real.createdBy, acceptedMembers = real.acceptedMembers, inviteeName = title, inviteePhone = inviteePhone, updatedAt = System.currentTimeMillis())
                    )
                    _state.update { s ->
                        s.copy(threads = s.threads.map { if (it.id == optimisticId) real.copy(title = real.title ?: title) else it }, route = ChatRoute.Thread(real.id))
                    }
                    if (real.acceptedMembers <= 1) sendSmsInvite(inviteePhone, title ?: "a direct chat", real.id)
                }
                .onFailure { t ->
                    // Keep optimistic but mark error; will retry on poll
                    _state.update { it.copy(error = ChatApiFactory.messageOf(t)) }
                }
        }
    }

    private fun sendSmsInvite(phone: String, threadTitle: String, threadId: Long) {
        val ctx = getApplication<Application>()
        val body = "${_state.value.myName} invited you to '$threadTitle' on Wi. Join: https://wi-backend-z5d0.onrender.com/invite/$threadId — Install Wi and sign up with this number to accept."
        try {
            // No SEND_SMS permission needed — use system SMS composer (avoids sensitive permission warning)
            val intent = Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:$phone")).apply {
                putExtra("sms_body", body)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            ctx.startActivity(intent)
            _state.update { it.copy(notice = "Invite SMS composer opened for $phone") }
        } catch (e: Exception) {
            _state.update { it.copy(notice = "Invite created for $phone — open SMS to send (${e.message})") }
        }
    }

    fun createGroup(title: String, memberPhones: List<String>) {
        val me = _state.value.myUserId ?: return
        val optimisticId = -System.currentTimeMillis()
        val optimistic = ThreadDto(id = optimisticId, kind = "GROUP", title = title, createdBy = me, acceptedMembers = 1)
        viewModelScope.launch {
            db.chatThreadCacheDao().upsert(
                ChatThreadCacheEntity(id = optimisticId, kind = "GROUP", title = title, createdBy = me, acceptedMembers = 1, updatedAt = System.currentTimeMillis())
            )
            _state.update { it.copy(threads = listOf(optimistic) + it.threads) }
            openThread(optimisticId)
            runCatching { api.createGroup(me, GroupRequest(title, memberPhones)) }
                .onSuccess { real ->
                    db.chatThreadCacheDao().deleteById(optimisticId)
                    db.chatThreadCacheDao().upsert(
                        ChatThreadCacheEntity(id = real.id, kind = real.kind, title = real.title, createdBy = real.createdBy, acceptedMembers = real.acceptedMembers, updatedAt = System.currentTimeMillis())
                    )
                    _state.update { s -> s.copy(threads = s.threads.map { if (it.id == optimisticId) real else it }, route = ChatRoute.Thread(real.id)) }
                }
                .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
        }
    }

    fun sendMessage(text: String) {
        val me = _state.value.myUserId ?: return
        val threadId = (_state.value.route as? ChatRoute.Thread)?.threadId ?: return
        if (text.isBlank() || _state.value.sending) return
        val optimisticId = -System.currentTimeMillis()
        val optimisticMsg = MessageDto(id = optimisticId, threadId = threadId, senderId = me, body = text, sentAt = java.time.Instant.now().toString(), media = emptyList())
        viewModelScope.launch {
            db.chatMessageCacheDao().insert(ChatMessageCacheEntity(id = optimisticId, threadId = threadId, senderId = me, body = text, sentAt = System.currentTimeMillis(), pending = true))
            _state.update { s ->
                val d = s.detail
                if (d != null && d.thread.id == threadId) {
                    s.copy(detail = d.copy(messages = (d.messages + optimisticMsg).sortedBy { it.sentAt }.distinctBy { it.id }), sending = true)
                } else s.copy(sending = true)
            }
            runCatching { api.sendMessage(me, threadId, SendMessageRequest(text)) }
                .onSuccess { real ->
                    val epoch = try { java.time.Instant.parse(real.sentAt).toEpochMilli() } catch (_: Exception) { System.currentTimeMillis() }
                    db.chatMessageCacheDao().insert(ChatMessageCacheEntity(id = real.id, threadId = threadId, senderId = me, body = real.body, sentAt = epoch, pending = false))
                    // Remove optimistic and add real, sorted
                    runCatching { db.chatMessageCacheDao().deleteById(optimisticId) }
                    _state.update { s ->
                        val d = s.detail
                        if (d != null && d.thread.id == threadId) {
                            val filtered = d.messages.filter { it.id != optimisticId }
                            s.copy(detail = d.copy(messages = (filtered + real).sortedBy { it.sentAt }.distinctBy { it.id }))
                        } else s
                    }
                    refreshForCurrentRoute()
                }
                .onFailure { t ->
                    runCatching { db.chatMessageCacheDao().deleteById(optimisticId) }
                    _state.update { it.copy(error = ChatApiFactory.messageOf(t)) }
                }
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
                .onSuccess {
                    // Remove from local cache instantly for lag-free UI
                    runCatching { db.chatThreadCacheDao().deleteById(threadId) }
                    backToChats()
                }
                .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
        }
    }

    fun deleteThread(threadId: Long) {
        val me = _state.value.myUserId ?: return
        viewModelScope.launch {
            runCatching { api.deleteThread(me, threadId) }
                .onSuccess {
                    runCatching { db.chatThreadCacheDao().deleteById(threadId) }
                    backToChats()
                }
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
        // Show loader if we are in a thread and have no cached detail
        if (s.route is ChatRoute.Thread && s.detail == null) {
            _state.update { it.copy(detailLoading = true) }
        }
        viewModelScope.launch {
            val me = s.myUserId ?: return@launch
            val threads = runCatching { api.myThreads(me) }.getOrNull()
            // Persist to local cache for next cold start / lag-free
            threads?.let { list ->
                val entities = list.map { t ->
                    ChatThreadCacheEntity(id = t.id, kind = t.kind, title = t.title, createdBy = t.createdBy, acceptedMembers = t.acceptedMembers, updatedAt = System.currentTimeMillis())
                }
                runCatching { db.chatThreadCacheDao().upsertAll(entities) }
            }
            val approvals = runCatching { api.pendingApprovals(me) }.getOrNull()
            val detail = when (val route = s.route) {
                is ChatRoute.Thread -> fetchDetail(route.threadId)
                is ChatRoute.Info -> fetchDetail(route.threadId)
                else -> null
            }
            val refreshedDetail = (detail as? DetailResult.Ok)?.value
            if (detail is DetailResult.Error) {
                // Only update error if still on same route
                val currentRoute = _state.value.route
                if (currentRoute is ChatRoute.Thread && detail is DetailResult.Error) {
                    // Check if error is for current thread, else ignore
                }
                _state.update { it.copy(error = detail.message, detailLoading = false) }
                return@launch
            }
            // Also cache messages locally for instant detail — sorted, deduped by id
            refreshedDetail?.let { d ->
                // Only update detail if still on same thread (avoid quick switch showing wrong group)
                val currentRoute = _state.value.route
                if (currentRoute is ChatRoute.Thread && currentRoute.threadId != d.thread.id) {
                    // Route changed, don't overwrite with old group's detail
                    return@launch
                }
                if (currentRoute is ChatRoute.Info && (currentRoute as ChatRoute.Info).threadId != d.thread.id) {
                    return@launch
                }
                val sorted = d.messages.sortedBy { it.sentAt }.distinctBy { it.id }
                val msgs = sorted.map { m ->
                    val epoch = try { java.time.Instant.parse(m.sentAt).toEpochMilli() } catch (_: Exception) { System.currentTimeMillis() }
                    ChatMessageCacheEntity(id = m.id, threadId = d.thread.id, senderId = m.senderId, body = m.body, sentAt = epoch, pending = false)
                }
                if (msgs.isNotEmpty()) runCatching { db.chatMessageCacheDao().insertAll(msgs) }
                val deduped = d.copy(messages = sorted)
                _state.update {
                    it.copy(
                        threads = threads ?: it.threads,
                        approvals = approvals ?: it.approvals,
                        detail = deduped,
                        detailLoading = false,
                    )
                }
                return@launch
            }
            _state.update {
                it.copy(
                    threads = threads ?: it.threads,
                    approvals = approvals ?: it.approvals,
                    detail = refreshedDetail ?: it.detail,
                    detailLoading = false,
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
            val me = _state.value.myUserId
            val thread = api.myThreads(me).firstOrNull { it.id == threadId }
                ?: ThreadDto(id = threadId, kind = "", title = null, createdBy = -1, acceptedMembers = 0)
            val members = api.members(threadId)
            val messages = api.messages(me, threadId)
            ThreadDetail(thread, members.filter { it.status != "REMOVED" && it.status != "LEFT" }, messages)
        }.fold(
            onSuccess = { DetailResult.Ok(it) },
            onFailure = { DetailResult.Error(ChatApiFactory.messageOf(it)) },
        )
    }

    override fun onCleared() {
        pollJob?.cancel()
        disconnectWs()
        super.onCleared()
    }
}