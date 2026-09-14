package com.wi.app.state

import android.app.Application
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.wi.app.data.ChatMemberCacheEntity
import com.wi.app.data.ChatMessageCacheEntity
import com.wi.app.data.ChatThreadCacheEntity
import com.wi.app.data.WiDatabase
import com.wi.app.data.local.Contact
import com.wi.app.data.remote.ChatApi
import com.wi.app.data.remote.ChatApiFactory
import com.wi.app.data.remote.DirectRequest
import com.wi.app.data.remote.GroupRequest
import com.wi.app.data.remote.InviteRequest
import com.wi.app.data.remote.MemberDto
import com.wi.app.data.remote.MessageDto
import com.wi.app.data.remote.RegisterRequest
import com.wi.app.data.remote.SendMessageRequest
import com.wi.app.data.remote.ThreadDto
import com.wi.app.data.remote.UpdateNameRequest
import com.wi.app.data.remote.UpdatePublicKeyRequest
import com.wi.app.crypto.E2eCrypto
import com.wi.app.data.remote.VibeRequest
import com.wi.app.data.remote.VibeDecisionRequest
import com.wi.app.ui.chat.normPhone
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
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
    private var refreshJob: Job? = null
    private var webSocket: com.wi.app.data.remote.ChatWebSocket? = null
    private var userEventsSocket: com.wi.app.data.remote.UserEventsSocket? = null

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
                    ThreadDto(
                        id = e.id, kind = e.kind, title = e.title ?: e.inviteeName, createdBy = e.createdBy, acceptedMembers = e.acceptedMembers,
                        otherMemberName = e.otherMemberName,
                        memberNames = e.memberNames.split(",").filter { it.isNotBlank() },
                        messageCount = e.messageCount,
                        lastMessageBody = e.lastMessageBody, lastMessageSenderName = e.lastMessageSenderName,
                        // e.updatedAt is a sort-order key only — for a thread with no messages yet
                        // it's a placeholder (Long.MIN_VALUE + id, not a real time), never a value
                        // to show the user. Only surface it as lastMessageAt when there's an
                        // actual last message to attach that time to.
                        lastMessageAt = if (e.lastMessageBody != null) java.time.Instant.ofEpochMilli(e.updatedAt).toString() else null,
                    )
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
                // Decryption needs a suspend DB read (own-message fallback to the local cache),
                // so both the UI update and the cache write move inside one coroutine instead of
                // updating the UI synchronously with still-encrypted bodies.
                viewModelScope.launch {
                    val sorted = decryptAll(history.sortedBy { it.sentAt }.distinctBy { it.id })
                    _state.update { s ->
                        val d = s.detail
                        if (d != null && d.thread.id == threadId) {
                            val fresh = d.copy(messages = sorted)
                            cacheDetail(fresh)
                            s.copy(detail = fresh)
                        } else s
                    }
                    val entities = sorted.map { m ->
                        val epoch = try { java.time.Instant.parse(m.sentAt).toEpochMilli() } catch (_: Exception) { System.currentTimeMillis() }
                        ChatMessageCacheEntity(id = m.id, threadId = threadId, senderId = m.senderId, body = m.body, sentAt = epoch, pending = false)
                    }
                    if (entities.isNotEmpty()) db.chatMessageCacheDao().insertAll(entities)
                }
            },
            onNewMessage = { msg ->
                viewModelScope.launch {
                    val decrypted = if (msg.encrypted) msg.copy(body = decryptedBody(msg)) else msg
                    _state.update { s ->
                        val d = s.detail
                        if (d != null && d.thread.id == threadId) {
                            if (d.messages.any { it.id == decrypted.id }) {
                                s
                            } else {
                                val fresh = d.copy(messages = (d.messages + decrypted).sortedBy { it.sentAt }.distinctBy { it.id })
                                cacheDetail(fresh)
                                s.copy(detail = fresh)
                            }
                        } else s
                    }
                    val epoch = try { java.time.Instant.parse(decrypted.sentAt).toEpochMilli() } catch (_: Exception) { System.currentTimeMillis() }
                    db.chatMessageCacheDao().insert(ChatMessageCacheEntity(id = decrypted.id, threadId = threadId, senderId = decrypted.senderId, body = decrypted.body, sentAt = epoch, pending = false))
                }
            }
        ).also { it.connect(threadId) }
    }

    private fun disconnectWs() {
        webSocket?.disconnect()
        webSocket = null
    }

    /** Resolves what to actually show/cache for a message — the server never decrypts anything,
     *  so every message arriving from it (REST or WebSocket) passes through this before being
     *  displayed or written to the local cache. Plaintext (and any un-encrypted GROUP/VIBE/SELF
     *  message) passes through unchanged. For your OWN encrypted messages, only the local cache
     *  written at send time can supply the plaintext back — E2E means only the RECIPIENT's key
     *  can decrypt it, not yours — so this falls back to a placeholder if that local copy is gone
     *  (e.g. a different device). Any other decrypt failure (corrupt data, key mismatch) also
     *  fails soft rather than crashing the message list. */
    private suspend fun decryptedBody(msg: MessageDto): String {
        if (!msg.encrypted) return msg.body
        if (msg.senderId == _state.value.myUserId) {
            return db.chatMessageCacheDao().getById(msg.id)?.body ?: "🔒 Sent from another device"
        }
        return E2eCrypto.decrypt(getApplication(), msg.body) ?: "🔒 Unable to decrypt this message"
    }

    private suspend fun decryptAll(list: List<MessageDto>): List<MessageDto> =
        list.map { if (it.encrypted) it.copy(body = decryptedBody(it)) else it }

    /** Registers on the backend (idempotent) and starts polling. */
    fun bootstrap(phone: String, displayName: String) {
        _state.update { it.copy(bootstrapping = true, myPhone = phone, myName = displayName) }
        viewModelScope.launch {
            // App launch commonly races the device's WiFi/mobile data still coming up (post-boot,
            // post-background-resume) — a DNS/connection blip here shouldn't block the whole app
            // behind an error. register() is idempotent server-side, so retrying is safe even if
            // the first attempt actually landed and only the response was lost.
            retryOnTransientFailure { api.register(RegisterRequest(phone, displayName)) }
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
                    // Independent of the per-thread WebSocket (connectWs/disconnectWs), which only
                    // ever runs while a specific thread is open — this one stays connected for the
                    // whole session so the thread LIST can update the moment a message lands
                    // anywhere, not just wait for the next poll tick.
                    com.wi.app.data.remote.UserEventsSocket(user.id) { refreshForCurrentRoute() }
                        .also { userEventsSocket = it }
                        .connect()
                    // Generating a keypair (if this device doesn't have one yet) and publishing
                    // the public half is a one-time, best-effort setup step for E2E-encrypting
                    // direct messages — a failure here just means this device falls back to
                    // sending/receiving plaintext, not a reason to block startup.
                    val ctx = getApplication<Application>()
                    E2eCrypto.ensureKeypair(ctx)
                    E2eCrypto.publicKeyBase64(ctx)?.let { pubKey ->
                        runCatching { api.updatePublicKey(user.id, UpdatePublicKeyRequest(pubKey)) }
                    }
                }
                .onFailure { t ->
                    _state.update { it.copy(bootstrapping = false, error = ChatApiFactory.messageOf(t)) }
                }
        }
    }

    /** Changes the user's display name — the one thing every other person sees you as, in their
     *  thread list and inside every conversation with you. The backend stores this once on the
     *  User row itself and every thread/message response resolves it fresh at read time, so
     *  there's no separate "propagate to every chat" step needed here: the moment this call
     *  succeeds, every other person's next fetch already reflects it. */
    fun updateMyDisplayName(newName: String) {
        val trimmed = newName.trim()
        if (trimmed.isEmpty() || trimmed == _state.value.myName) return
        val userId = _state.value.myUserId ?: return
        viewModelScope.launch {
            runCatching { api.updateName(userId, UpdateNameRequest(trimmed)) }
                .onSuccess {
                    _state.update { it.copy(myName = trimmed) }
                    runCatching { db.userProfileDao().get()?.let { p -> db.userProfileDao().update(p.copy(firstName = trimmed)) } }
                }
        }
    }

    // ---- Navigation ----

    fun backToChats() {
        disconnectWs()
        _state.update { it.copy(route = ChatRoute.None, detail = null, notice = null) }
        refreshForCurrentRoute()
    }

    private var currentThreadJob: Job? = null

    // The last fully-loaded ThreadDetail seen for each thread this session — Compose tears down
    // and rebuilds the whole chat screen (and its local "have I positioned this yet" state) every
    // time you navigate away and back, so even re-opening a thread you were just looking at moments
    // ago used to reset messages to empty and redo the whole "wait for the cache read, then
    // scroll to bottom" dance from scratch, flashing blank in between. Keeping this here (survives
    // navigation, unlike Compose's remember state) lets a revisit skip straight to the already-known
    // content with no gap.
    private val lastKnownDetail = mutableMapOf<Long, ThreadDetail>()
    private fun cacheDetail(detail: ThreadDetail?) {
        if (detail != null) lastKnownDetail[detail.thread.id] = detail
    }

    fun openThread(threadId: Long) {
        currentThreadJob?.cancel()
        // Show the name/title instantly from what's already in memory (the home-screen list
        // that was just tapped from) — no reason to wait on an async DB read just to render the
        // header when we already have it synchronously, right now. Prefer a full previously-loaded
        // detail (this session) over the bare thread-list metadata, which carries no messages.
        val known = _state.value.threads.firstOrNull { it.id == threadId }
        val remembered = lastKnownDetail[threadId]
        _state.update { s ->
            s.copy(
                route = ChatRoute.Thread(threadId),
                detail = remembered ?: known?.let { ThreadDetail(it, emptyList(), emptyList()) } ?: s.detail?.takeIf { it.thread.id == threadId },
                detailLoading = remembered == null,
            )
        }
        currentThreadJob = viewModelScope.launch {
            // Three independent reads — run them concurrently instead of one after another,
            // since each one's overhead was compounding sequentially into the visible delay
            // before a thread's messages appear.
            val cachedThread = async { db.chatThreadCacheDao().getById(threadId) }
            val cachedMsgs = async { db.chatMessageCacheDao().getForThread(threadId) }
            val cachedMembers = async { db.chatMemberCacheDao().getForThread(threadId) }
            val thread = cachedThread.await()
            val msgsRaw = cachedMsgs.await()
            val membersRaw = cachedMembers.await()
            if (thread != null) {
                val dto = ThreadDto(id = thread.id, kind = thread.kind, title = thread.title ?: thread.inviteeName, createdBy = thread.createdBy, acceptedMembers = thread.acceptedMembers, otherMemberName = thread.otherMemberName)
                val msgs = msgsRaw.map { e: ChatMessageCacheEntity -> MessageDto(id = e.id, threadId = e.threadId, senderId = e.senderId, body = e.body, sentAt = java.time.Instant.ofEpochMilli(e.sentAt).toString(), media = emptyList()) }
                    .sortedBy { it.sentAt }.distinctBy { it.id }
                val members = membersRaw.map { e: ChatMemberCacheEntity -> MemberDto(id = e.userId, userId = e.userId, displayName = e.displayName, phone = e.phone, status = e.status, canAddMembers = e.canAddMembers, joinedAt = e.joinedAt, lastActiveAt = e.lastActiveAt) }
                // Having a cached thread row at all is enough to render — a brand-new chat with
                // zero messages/members yet is a real, valid state (not "still loading"), and the
                // background refresh below silently fills in anything actually missing. Treating
                // emptiness itself as "loading" was stranding freshly-created chats on a spinner.
                val fresh = ThreadDetail(dto, members, msgs)
                _state.update { it.copy(route = ChatRoute.Thread(threadId), detail = fresh, detailLoading = false) }
                cacheDetail(fresh)
            }
        }
        // Background fetch from backend (single server) then WS live
        refreshForCurrentRoute()
        connectWs(threadId)
    }

    private var loadOlderJob: Job? = null

    /** Called when the user scrolls to the top of an open thread — fetches the page of
     *  history just before the oldest message currently loaded. No-op if there's nothing
     *  older left, or a load is already in flight. */
    fun loadOlderMessages(threadId: Long) {
        val current = _state.value.detail
        if (current == null || current.thread.id != threadId) return
        if (!current.hasMoreOlder || current.loadingOlder) return
        val me = _state.value.myUserId ?: return
        val oldestId = current.messages.minByOrNull { it.sentAt }?.id ?: return
        _state.update { s -> s.copy(detail = s.detail?.takeIf { it.thread.id == threadId }?.copy(loadingOlder = true) ?: s.detail) }
        loadOlderJob?.cancel()
        loadOlderJob = viewModelScope.launch {
            val result = retryOnTransientFailure { api.messages(me, threadId, before = oldestId) }
            result.onSuccess { page ->
                val decryptedPage = decryptAll(page.messages)
                _state.update { s ->
                    val d = s.detail
                    if (d == null || d.thread.id != threadId) return@update s
                    val merged = (decryptedPage + d.messages).distinctBy { it.id }.sortedBy { it.sentAt }
                    val fresh = d.copy(messages = merged, hasMoreOlder = page.hasMore, loadingOlder = false)
                    cacheDetail(fresh)
                    s.copy(detail = fresh)
                }
                val msgEntities = decryptedPage.map { m ->
                    val epoch = try { java.time.Instant.parse(m.sentAt).toEpochMilli() } catch (_: Exception) { System.currentTimeMillis() }
                    ChatMessageCacheEntity(id = m.id, threadId = threadId, senderId = m.senderId, body = m.body, sentAt = epoch, pending = false)
                }
                if (msgEntities.isNotEmpty()) runCatching { db.chatMessageCacheDao().insertAll(msgEntities) }
            }.onFailure {
                if (it is kotlinx.coroutines.CancellationException) throw it
                _state.update { s -> s.copy(detail = s.detail?.takeIf { d -> d.thread.id == threadId }?.copy(loadingOlder = false) ?: s.detail) }
            }
        }
    }

    fun openInfo(threadId: Long) {
        disconnectWs()
        _state.update { it.copy(route = ChatRoute.Info(threadId)) }
        refreshForCurrentRoute()
    }

    fun openVibe() = _state.update { it.copy(route = ChatRoute.Vibe) }

    fun openDirect() = _state.update { it.copy(route = ChatRoute.Direct) }

    fun clearError() = _state.update { it.copy(error = null) }

    // ---- New chat (device contacts — tap one to start a direct chat) ----

    fun openNewChat() {
        _state.update { it.copy(showNewChat = true, newChatQuery = "") }
        // Purely to show real "Last seen" on contacts already on Wi — the picker itself still
        // sources from device contacts, this just enriches rows when there's a phone match.
        viewModelScope.launch {
            runCatching { api.listUsers() }.onSuccess { users -> _state.update { it.copy(wiUsers = users) } }
        }
    }

    fun closeNewChat() = _state.update { it.copy(showNewChat = false) }

    fun onNewChatQueryChange(query: String) = _state.update { it.copy(newChatQuery = query) }

    fun startChatWithContact(contact: Contact) {
        closeNewChat()
        startChat("", listOf(contact))
    }

    // ---- Threads ----

    /** One picked contact starts a direct chat; more than one becomes a group named by the user. */
    fun startChat(chatName: String, contacts: List<Contact>) {
        if (contacts.isEmpty()) return
        val trimmedName = chatName.trim()
        if (contacts.size == 1) {
            startDirect(contacts[0].phone, trimmedName.ifEmpty { null }, contacts[0].name)
        } else {
            val fallback = contacts.take(2).joinToString(", ") { it.name } +
                if (contacts.size > 2) " +${contacts.size - 2}" else ""
            createGroup(trimmedName.ifEmpty { fallback }, contacts.map { it.phone })
        }
    }

    fun startDirect(inviteePhone: String, title: String? = null, contactName: String? = null) {
        val me = _state.value.myUserId ?: return
        // This person isn't a registered Wi user — starting a "direct chat" against a phone
        // number the backend has never seen just creates a permanently empty, creator-only
        // thread (no one to ever accept it). Skip thread creation entirely and go straight to
        // the invite flow instead.
        val isOnWi = _state.value.wiUsers.any { normPhone(it.phone) == normPhone(inviteePhone) }
        if (!isOnWi) {
            offerInvite(inviteePhone, title ?: contactName ?: "them")
            return
        }
        // Optimistic local: show thread instantly with phone as unique id + name from contacts
        val optimisticId = -System.currentTimeMillis()
        val optimistic = ThreadDto(id = optimisticId, kind = "DIRECT", title = title ?: contactName, createdBy = me, acceptedMembers = 1)
        viewModelScope.launch {
            // Save to local cache for instant UI + persistence
            runCatching {
                // inviteeName must fall back to contactName here, same as the in-memory
                // `optimistic` ThreadDto above (title = title ?: contactName) — starting a chat
                // by tapping a contact always has title == null (no explicit title was typed), so
                // writing inviteeName = title alone persisted a blank name to the local cache.
                // The always-running observeAll() Flow collector then immediately re-derived
                // _state.threads from that same blank row, clobbering the correct in-memory name
                // and showing the "Direct chat" fallback for a moment until the onSuccess handler
                // corrected it moments later.
                db.chatThreadCacheDao().upsert(
                    ChatThreadCacheEntity(id = optimisticId, kind = "DIRECT", title = title, createdBy = me, acceptedMembers = 1, inviteeName = title ?: contactName, inviteePhone = inviteePhone, updatedAt = System.currentTimeMillis())
                )
            }
            _state.update { it.copy(threads = listOf(optimistic) + it.threads) }
            openThread(optimisticId)
            runCatching { api.startDirect(me, DirectRequest(inviteePhone, title)) }
                .onSuccess { real ->
                    // Replace optimistic with real from backend, keep local name
                    db.chatThreadCacheDao().deleteById(optimisticId)
                    db.chatThreadCacheDao().upsert(
                        ChatThreadCacheEntity(id = real.id, kind = real.kind, title = real.title ?: title, createdBy = real.createdBy, acceptedMembers = real.acceptedMembers, inviteeName = title ?: contactName, inviteePhone = inviteePhone, updatedAt = System.currentTimeMillis())
                    )
                    _state.update { s ->
                        s.copy(threads = s.threads.map { if (it.id == optimisticId) real.copy(title = real.title ?: title ?: contactName) else it })
                    }
                    // Re-point the open thread at the real id instead of just patching route —
                    // this also fetches its detail immediately (rather than waiting for the next
                    // 2s poll tick) and reconnects the WebSocket, which until now was still
                    // pointed at the optimistic id and would never receive live pushes. Only do
                    // this if the user is still looking at the thread they just created.
                    val currentRoute = _state.value.route
                    if (currentRoute is ChatRoute.Thread && currentRoute.threadId == optimisticId) {
                        openThread(real.id)
                    }
                    // A SELF ("notes to self") thread only ever has one member — the creator —
                    // by design, not because the invitee hasn't accepted yet, so it must never
                    // trigger the invite sheet.
                    if (real.kind == "DIRECT" && real.acceptedMembers <= 1) offerInvite(inviteePhone, title ?: contactName ?: "them", real.id)
                }
                .onFailure { t ->
                    // The create failed server-side — nothing will ever retry this on its own
                    // (polling only re-fetches existing threads, it doesn't retry creation), so
                    // the optimistic placeholder must be torn down now or it's stuck forever.
                    runCatching { db.chatThreadCacheDao().deleteById(optimisticId) }
                    _state.update { s ->
                        s.copy(
                            threads = s.threads.filterNot { it.id == optimisticId },
                            route = if (s.route is ChatRoute.Thread && s.route.threadId == optimisticId) ChatRoute.None else s.route,
                            detail = s.detail?.takeIf { it.thread.id != optimisticId },
                            error = ChatApiFactory.messageOf(t),
                        )
                    }
                }
        }
    }

    /** The invitee isn't on Wi yet — offer copy-link/SMS/WhatsApp instead of guessing which the
     *  user wants (a prior version auto-opened the SMS composer; not everyone uses SMS to invite). */
    /** [threadId] null means no thread exists to link to at all — the direct-chat "this person
     *  isn't on Wi yet" case, which (as of the fix below) never provisions one in the first
     *  place. Non-null is the group "add member" case, where a real thread already exists and
     *  is worth linking to directly. */
    private fun offerInvite(phone: String, name: String, threadId: Long? = null) {
        val base = com.wi.app.BuildConfig.API_BASE_URL.trimEnd('/')
        val link = if (threadId != null) "$base/invite/$threadId" else base
        val message = if (threadId != null) {
            "${_state.value.myName} invited you to chat on Wi. Join: $link — Install Wi and sign up with this number to accept."
        } else {
            "${_state.value.myName} wants to chat with you on Wi. Install the app and sign up with this number to get started: $link"
        }
        _state.update { it.copy(pendingInvite = PendingInvite(phone = phone, name = name, message = message)) }
    }

    fun dismissPendingInvite() = _state.update { it.copy(pendingInvite = null) }

    fun copyInviteLink() {
        val invite = _state.value.pendingInvite ?: return
        val ctx = getApplication<Application>()
        val clipboard = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        clipboard.setPrimaryClip(ClipData.newPlainText("Wi invite", invite.message))
        // Android 13+ already shows its own "Copied" overlay on setPrimaryClip, but older
        // versions don't — this Toast is the only feedback the user gets there.
        android.widget.Toast.makeText(ctx, "Invite link copied", android.widget.Toast.LENGTH_SHORT).show()
        _state.update { it.copy(notice = "Invite link copied", pendingInvite = null) }
    }

    fun sendInviteViaSms() {
        val invite = _state.value.pendingInvite ?: return
        val ctx = getApplication<Application>()
        try {
            val intent = Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:${invite.phone}")).apply {
                putExtra("sms_body", invite.message)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            ctx.startActivity(intent)
            _state.update { it.copy(notice = "Invite SMS composer opened for ${invite.phone}", pendingInvite = null) }
        } catch (e: Exception) {
            _state.update { it.copy(notice = "Couldn't open SMS (${e.message})", pendingInvite = null) }
        }
    }

    fun sendInviteViaWhatsApp() {
        val invite = _state.value.pendingInvite ?: return
        val ctx = getApplication<Application>()
        try {
            val digits = invite.phone.filter { it.isDigit() }
            val encoded = java.net.URLEncoder.encode(invite.message, "UTF-8")
            val intent = Intent(Intent.ACTION_VIEW, Uri.parse("https://wa.me/$digits?text=$encoded")).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            ctx.startActivity(intent)
            _state.update { it.copy(notice = "Opening WhatsApp for ${invite.phone}", pendingInvite = null) }
        } catch (e: Exception) {
            _state.update { it.copy(notice = "Couldn't open WhatsApp (${e.message})", pendingInvite = null) }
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
                .onFailure { t ->
                    // Same reasoning as startDirect's failure path — tear down the optimistic
                    // placeholder now, it will never be cleaned up on its own otherwise.
                    runCatching { db.chatThreadCacheDao().deleteById(optimisticId) }
                    _state.update { s ->
                        s.copy(
                            threads = s.threads.filterNot { it.id == optimisticId },
                            route = if (s.route is ChatRoute.Thread && s.route.threadId == optimisticId) ChatRoute.None else s.route,
                            detail = s.detail?.takeIf { it.thread.id != optimisticId },
                            error = ChatApiFactory.messageOf(t),
                        )
                    }
                }
        }
    }

    // Recipient's E2E public key, keyed by userId — a fresh lookup on every single send (the
    // previous behavior) added a full network round-trip to the highest-frequency action in the
    // app, for a key that essentially never changes. Refetched if the cached entry is older than
    // recipientKeyTtlMs, bounding how long a key rotation could stay stale instead of caching it
    // forever.
    private val recipientKeyCache = mutableMapOf<Long, Pair<String?, Long>>()
    private val recipientKeyTtlMs = 5 * 60_000L

    private suspend fun recipientPublicKey(otherUserId: Long, otherPhone: String): String? {
        val cached = recipientKeyCache[otherUserId]
        if (cached != null && System.currentTimeMillis() - cached.second < recipientKeyTtlMs) return cached.first
        val key = runCatching { api.userByPhone(otherPhone) }.getOrNull()?.publicKey
        recipientKeyCache[otherUserId] = key to System.currentTimeMillis()
        return key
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
            // Encrypt to the other member's public key for DIRECT threads only (group/self/vibe
            // threads stay plaintext in this phase). Best-effort: no key yet, or any crypto
            // failure, just falls back to sending plaintext rather than blocking the send.
            val detail = _state.value.detail
            val (bodyToSend, encrypted) = if (detail?.thread?.id == threadId && detail.thread.kind == "DIRECT") {
                val otherMember = detail.members.firstOrNull { it.userId != me }
                val recipientKey = otherMember?.let { m -> recipientPublicKey(m.userId, m.phone) }
                val ciphertext = recipientKey?.let { E2eCrypto.encrypt(text, it) }
                if (ciphertext != null) ciphertext to true else text to false
            } else {
                text to false
            }
            runCatching { api.sendMessage(me, threadId, SendMessageRequest(bodyToSend, encrypted)) }
                .onSuccess { real ->
                    val epoch = try { java.time.Instant.parse(real.sentAt).toEpochMilli() } catch (_: Exception) { System.currentTimeMillis() }
                    // Cache/display the plaintext already held locally — `real.body` is ciphertext
                    // when `encrypted` is true (only the recipient's key can decrypt it, not ours).
                    db.chatMessageCacheDao().insert(ChatMessageCacheEntity(id = real.id, threadId = threadId, senderId = me, body = text, sentAt = epoch, pending = false))
                    // Remove optimistic and add real, sorted
                    runCatching { db.chatMessageCacheDao().deleteById(optimisticId) }
                    val displayMsg = real.copy(body = text)
                    _state.update { s ->
                        val d = s.detail
                        if (d != null && d.thread.id == threadId) {
                            val filtered = d.messages.filter { it.id != optimisticId }
                            val fresh = d.copy(messages = (filtered + displayMsg).sortedBy { it.sentAt }.distinctBy { it.id })
                            cacheDetail(fresh)
                            s.copy(detail = fresh)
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

    /**
     * Add a picked contact to a thread: already on Wi -> member immediately;
     * not on Wi yet -> an invitation is sent and resolves when they sign up.
     */
    fun addContactToThread(threadId: Long, contact: Contact) {
        val me = _state.value.myUserId ?: return
        viewModelScope.launch {
            retryOnTransientFailure { api.userByPhone(contact.phone) }
                .onSuccess { user ->
                    runCatching { api.addMember(me, threadId, com.wi.app.data.remote.AddMemberRequest(user.id)) }
                        .onSuccess {
                            _state.update { it.copy(notice = "Added ${user.displayName} to the thread") }
                            refreshForCurrentRoute()
                        }
                        .onFailure { t -> _state.update { it.copy(error = ChatApiFactory.messageOf(t)) } }
                }
                .onFailure {
                    // contact isn't registered yet — no backend endpoint to record this invite
                    // against an existing thread, so just offer the same copy-link/SMS/WhatsApp choice.
                    offerInvite(contact.phone, contact.name, threadId)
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
                    // Remove from local cache instantly for lag-free UI — thread, its messages, its members.
                    runCatching { db.chatThreadCacheDao().deleteById(threadId) }
                    runCatching { db.chatMessageCacheDao().clearForThread(threadId) }
                    runCatching { db.chatMemberCacheDao().clearForThread(threadId) }
                    lastKnownDetail.remove(threadId)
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
                    runCatching { db.chatMessageCacheDao().clearForThread(threadId) }
                    runCatching { db.chatMemberCacheDao().clearForThread(threadId) }
                    lastKnownDetail.remove(threadId)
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
            var hadFailure = false
            for (c in contacts) {
                val userId = retryOnTransientFailure { api.userByPhone(c.phone) }.getOrNull()?.id
                if (userId == null) {
                    failed = "Couldn't find ${c.name} on Wi yet — they need to join first."
                    hadFailure = true
                    break
                }
                val decideResult = runCatching { api.decideVibe(me, vibeId, VibeDecisionRequest("add", userId)) }
                decideResult.onFailure { t -> failed = ChatApiFactory.messageOf(t) }
                if (decideResult.isFailure) {
                    hadFailure = true
                    break
                }
            }
            _state.update { it.copy(vibe = it.vibe?.copy(adding = false), error = failed) }
            if (!hadFailure) loadRecommendations(vibeId)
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
        val requestedRoute = s.route
        // Cancel any in-flight refresh before starting a new one — otherwise rapidly switching
        // threads piles up overlapping requests, and whichever happens to resolve last wins
        // regardless of whether it's still the thread the user is looking at.
        refreshJob?.cancel()
        refreshJob = viewModelScope.launch {
            val me = s.myUserId ?: return@launch
            val threads = runCatching { api.myThreads(me) }.getOrNull()
            // Persist to local cache for next cold start / lag-free
            threads?.let { list ->
                // inviteeName/inviteePhone are local-only (never sent to the backend, since the
                // shared ChatThread.title is visible to both members of a direct chat — writing
                // your private contact-book name for someone into it would leak that name to
                // them). upsertAll below does a full-row REPLACE, so without carrying these over
                // from the existing cached row, every periodic refresh would silently wipe them
                // back to null within a couple seconds of a chat being created.
                val existingById = runCatching { db.chatThreadCacheDao().getAll() }.getOrDefault(emptyList()).associateBy { it.id }
                val entities = list.map { t ->
                    // Real last-activity time, not "now" — keeps the list order stable across
                    // refreshes. Threads with no messages yet sort deterministically by id
                    // instead of jittering with a fresh timestamp every poll.
                    val activityMs = t.lastMessageAt?.let { runCatching { java.time.Instant.parse(it).toEpochMilli() }.getOrNull() }
                        ?: (Long.MIN_VALUE + t.id)
                    val existing = existingById[t.id]
                    // The list preview snippet needs the same decrypt-or-placeholder treatment as
                    // an open thread's messages — this response's lastMessageBody is ciphertext
                    // whenever lastMessageEncrypted is set. (Own outgoing messages fall back to
                    // the placeholder here rather than the local cache, unlike decryptedBody() for
                    // an open thread — cheap enough to accept for a list snippet.)
                    val lastMessageBody = if (t.lastMessageEncrypted && t.lastMessageBody != null) {
                        E2eCrypto.decrypt(getApplication(), t.lastMessageBody) ?: "🔒 Encrypted message"
                    } else t.lastMessageBody
                    ChatThreadCacheEntity(
                        id = t.id, kind = t.kind, title = t.title, createdBy = t.createdBy, acceptedMembers = t.acceptedMembers,
                        otherMemberName = t.otherMemberName, memberNames = t.memberNames.joinToString(","), messageCount = t.messageCount,
                        lastMessageBody = lastMessageBody, lastMessageSenderName = t.lastMessageSenderName,
                        updatedAt = activityMs,
                        inviteeName = existing?.inviteeName, inviteePhone = existing?.inviteePhone,
                    )
                }
                runCatching { db.chatThreadCacheDao().upsertAll(entities) }
                runCatching { db.chatThreadCacheDao().deleteNotIn(list.map { it.id }) }
                // Warm every thread's messages/members in the background as soon as the list is
                // known — not lazily on open — so tapping into a chat is a cache read, not a
                // network round trip with a loading spinner.
                prefetchThreadDetails(list)
            }
            val approvals = runCatching { api.pendingApprovals(me) }.getOrNull()
            // Pending approvals aren't tied to whichever single thread is open — always safe to
            // apply. The thread list itself is deliberately NOT set here from the raw network
            // response (which has no stable order) — it's driven solely by the local cache's
            // observeAll() Flow (fixed id-based order), already updated by the upsertAll above.
            _state.update { it.copy(approvals = approvals ?: it.approvals) }

            val detail = when (requestedRoute) {
                is ChatRoute.Thread -> fetchDetail(requestedRoute.threadId)
                is ChatRoute.Info -> fetchDetail(requestedRoute.threadId)
                else -> return@launch
            }

            // Only apply detail/loading/error state if the user is still on the route this fetch
            // was for — a slow, now-irrelevant response (or failure) must never clobber whatever
            // thread the user has since switched to.
            val currentRoute = _state.value.route
            val stillRelevant = when (requestedRoute) {
                is ChatRoute.Thread -> currentRoute is ChatRoute.Thread && currentRoute.threadId == requestedRoute.threadId
                is ChatRoute.Info -> currentRoute is ChatRoute.Info && currentRoute.threadId == requestedRoute.threadId
                else -> false
            }
            if (!stillRelevant) return@launch

            when (detail) {
                is DetailResult.Stale -> {
                    val staleId = requestedRoute.let { r -> when (r) { is ChatRoute.Thread -> r.threadId; is ChatRoute.Info -> r.threadId; else -> null } }
                    if (staleId != null) {
                        runCatching { db.chatThreadCacheDao().deleteById(staleId) }
                        runCatching { db.chatMessageCacheDao().clearForThread(staleId) }
                        runCatching { db.chatMemberCacheDao().clearForThread(staleId) }
                        lastKnownDetail.remove(staleId)
                    }
                    _state.update {
                        it.copy(
                            route = ChatRoute.None,
                            detail = null,
                            detailLoading = false,
                            threads = it.threads.filterNot { t -> t.id == staleId },
                            notice = "That chat is no longer available",
                        )
                    }
                }
                is DetailResult.Error -> _state.update { it.copy(error = detail.message, detailLoading = false) }
                is DetailResult.Silent -> _state.update { it.copy(detailLoading = false) }
                is DetailResult.Ok -> {
                    val d = detail.value.let { it.copy(messages = decryptAll(it.messages)) }
                    // fetchDetail() only ever asks for the latest page — if the user has scrolled
                    // up and loaded older history into the open thread, a plain replace here would
                    // silently discard it on the next 2s poll tick. Merge instead of overwrite.
                    val existing = _state.value.detail?.takeIf { it.thread.id == d.thread.id }?.messages ?: emptyList()
                    val merged = (existing + d.messages).distinctBy { it.id }.sortedBy { it.sentAt }
                    val msgEntities = merged.map { m: MessageDto ->
                        val epoch = try { java.time.Instant.parse(m.sentAt).toEpochMilli() } catch (_: Exception) { System.currentTimeMillis() }
                        ChatMessageCacheEntity(id = m.id, threadId = d.thread.id, senderId = m.senderId, body = m.body, sentAt = epoch, pending = false)
                    }
                    if (msgEntities.isNotEmpty()) runCatching { db.chatMessageCacheDao().insertAll(msgEntities) }
                    val memberEntities = d.members.map { m: MemberDto -> ChatMemberCacheEntity(threadId = d.thread.id, userId = m.userId, displayName = m.displayName, phone = m.phone, status = m.status, canAddMembers = m.canAddMembers, joinedAt = m.joinedAt, lastActiveAt = m.lastActiveAt) }
                    if (memberEntities.isNotEmpty()) runCatching { db.chatMemberCacheDao().upsertAll(memberEntities) }
                    // If we already had more loaded than this fresh (latest-only) fetch returned,
                    // trust the flag we already had — it reflects history further back than this
                    // page's window even knows about.
                    val hasMoreOlder = if (merged.size > d.messages.size) {
                        _state.value.detail?.hasMoreOlder ?: d.hasMoreOlder
                    } else d.hasMoreOlder
                    val fresh = d.copy(messages = merged, hasMoreOlder = hasMoreOlder)
                    _state.update { it.copy(detail = fresh, detailLoading = false) }
                    cacheDetail(fresh)
                }
            }
        }
    }

    // Per-thread "what's the newest message we've actually pulled into the local cache" marker —
    // not just a one-time "have we ever fetched this thread" flag. The cheap thread-list poll
    // already reports each thread's lastMessageAt; comparing against this catches new activity
    // in a thread the user isn't currently looking at and refreshes it in the background,
    // instead of only ever hydrating a thread once and leaving it stale until manually reopened
    // (which showed up as "the new message is visible in the chat list, but slow to appear once
    // I actually open the chat" — the open-thread fetch was doing that catch-up fetch itself,
    // instead of it having already happened before the user got there).
    private val syncedMessageMarkers = mutableMapOf<Long, String?>()
    // The highest message id we've actually pulled into the cache per thread — once set, a
    // resync fetches only messages after this id instead of re-downloading the whole latest
    // page just to pick up one new message.
    private val lastSyncedMessageId = mutableMapOf<Long, Long>()
    private var prefetchJob: Job? = null

    /** Background-hydrates any thread whose reported last-message time has moved past what we've
     *  already pulled into the local cache, one at a time and staggered so a user with many
     *  threads doesn't fire them all at once. */
    private fun prefetchThreadDetails(threads: List<ThreadDto>) {
        val me = _state.value.myUserId ?: return
        val toFetch = threads.filter { syncedMessageMarkers[it.id] != it.lastMessageAt }
        if (toFetch.isEmpty() || prefetchJob?.isActive == true) return
        prefetchJob = viewModelScope.launch {
            for (t in toFetch) {
                runCatching {
                    val afterId = lastSyncedMessageId[t.id]
                    val messages = if (afterId == null) {
                        // First time warming this thread — members rarely change, so this is
                        // also the only point we bother fetching them at all here.
                        val members = api.members(me, t.id)
                        val memberEntities = members.filter { it.status != "REMOVED" && it.status != "LEFT" }.map { m ->
                            ChatMemberCacheEntity(threadId = t.id, userId = m.userId, displayName = m.displayName, phone = m.phone, status = m.status, canAddMembers = m.canAddMembers, joinedAt = m.joinedAt, lastActiveAt = m.lastActiveAt)
                        }
                        if (memberEntities.isNotEmpty()) db.chatMemberCacheDao().upsertAll(memberEntities)
                        api.messages(me, t.id).messages
                    } else {
                        // Already warmed — pull only what's new since the last message we cached.
                        api.messages(me, t.id, after = afterId).messages
                    }
                    val decryptedMessages = decryptAll(messages)
                    val msgEntities = decryptedMessages.map { m ->
                        val epoch = try { java.time.Instant.parse(m.sentAt).toEpochMilli() } catch (_: Exception) { System.currentTimeMillis() }
                        ChatMessageCacheEntity(id = m.id, threadId = t.id, senderId = m.senderId, body = m.body, sentAt = epoch, pending = false)
                    }
                    if (msgEntities.isNotEmpty()) db.chatMessageCacheDao().insertAll(msgEntities)
                    messages.maxOfOrNull { it.id }?.let { lastSyncedMessageId[t.id] = it }
                }.onSuccess { syncedMessageMarkers[t.id] = t.lastMessageAt }
                delay(150)
            }
        }
    }

    private sealed interface DetailResult {
        data class Ok(val value: ThreadDetail) : DetailResult
        data class Error(val message: String) : DetailResult
        /** The backend rejected us outright (400/403/404) — the thread was deleted, or this is a
         * stale local cache entry pointing at an id that no longer means what it used to. Retrying
         * won't help; the caller should drop it rather than show a permanent error. */
        object Stale : DetailResult
        /** Failed, but messageOf() decided it's backend/plumbing noise (e.g. a raw 500) rather
         * than something the user can act on — stop the loader and say nothing. */
        object Silent : DetailResult
    }

    /**
     * Runs a read-only call, retrying once after a brief delay on a transient failure (dropped
     * connection, DNS blip, Render free-tier hiccup) before treating it as real — safe for reads
     * since there's no duplicate-side-effect risk, unlike retrying a POST/DELETE. A deterministic
     * HTTP rejection won't change on retry, so those pass through immediately.
     */
    private suspend fun <T> retryOnTransientFailure(block: suspend () -> T): Result<T> {
        var result = runCatching { block() }
        val firstFailure = result.exceptionOrNull()
        if (firstFailure != null &&
            firstFailure !is kotlinx.coroutines.CancellationException &&
            firstFailure !is retrofit2.HttpException
        ) {
            delay(1500)
            result = runCatching { block() }
        }
        return result
    }

    private suspend fun fetchDetail(threadId: Long): DetailResult {
        val result = retryOnTransientFailure {
            coroutineScope {
                val me = _state.value.myUserId
                // Three independent reads (two network, one local) — run them concurrently
                // instead of one after another. This path only ever runs a real network
                // round-trip when a thread's messages aren't cached locally yet (a freshly
                // created or newly-deduped direct chat, never one already warmed by
                // prefetchThreadDetails) — sequential round-trips here was exactly the "why does
                // starting a chat with an existing number feel slower" latency. api.thread() (a
                // single thread by id) also replaces fetching the requester's ENTIRE thread list
                // just to find one entry, which was wasted server work and payload on every call.
                val threadDeferred = async { api.thread(me, threadId) }
                val membersDeferred = async { api.members(me, threadId) }
                val pageDeferred = async { api.messages(me, threadId) }
                val cachedTitleDeferred = async { db.chatThreadCacheDao().getById(threadId)?.let { it.title ?: it.inviteeName } }
                val rawThread = threadDeferred.await()
                // api.thread() returns the server's raw title, which is always null for a 1:1
                // chat (the client never sends one) — without re-applying the same local-contact-name
                // merge every other path in this file does, this periodic refresh (every ~2s) was
                // clobbering an already-correctly-displayed saved contact name with the fallback
                // (the other person's own live Wi display name) on the very next poll tick.
                val thread = rawThread.copy(title = rawThread.title ?: cachedTitleDeferred.await())
                val members = membersDeferred.await()
                val page = pageDeferred.await()
                ThreadDetail(
                    thread, members.filter { it.status != "REMOVED" && it.status != "LEFT" },
                    page.messages, hasMoreOlder = page.hasMore,
                )
            }
        }
        return result.fold(
            onSuccess = { DetailResult.Ok(it) },
            onFailure = {
                // runCatching also catches CancellationException — must rethrow it, never show it
                // as an error. Otherwise cancelling this fetch (e.g. refreshJob replaced by a
                // newer one) surfaces "StandaloneCoroutine was cancelled" as a visible error.
                if (it is kotlinx.coroutines.CancellationException) throw it
                if (it is retrofit2.HttpException && it.code() in intArrayOf(400, 403, 404)) {
                    DetailResult.Stale
                } else {
                    ChatApiFactory.messageOf(it)?.let { msg -> DetailResult.Error(msg) } ?: DetailResult.Silent
                }
            },
        )
    }

    override fun onCleared() {
        pollJob?.cancel()
        refreshJob?.cancel()
        disconnectWs()
        userEventsSocket?.disconnect()
        super.onCleared()
    }
}