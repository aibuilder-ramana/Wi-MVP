package com.wi.app.state

import android.Manifest
import android.app.Application
import android.content.pm.PackageManager
import android.os.Build
import android.telephony.SubscriptionManager
import android.telephony.TelephonyManager
import androidx.core.content.ContextCompat
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.wi.app.ai.PythonBridge
import com.wi.app.data.ChatMessageEntity
import com.wi.app.data.CustomBriefEntity
import com.wi.app.data.UserProfileEntity
import com.wi.app.data.WiDatabase
import com.wi.app.data.remote.ChatApi
import com.wi.app.data.remote.ChatApiFactory
import com.wi.app.data.remote.header
import com.wi.app.data.remote.SendOtpRequest
import com.wi.app.data.remote.UpdateNameRequest
import com.wi.app.data.remote.VerifyOtpRequest
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/**
 * 1:1 port of the `Component` class's state + methods in
 * design/Wi-MVP.dc.html's script block (see docs/screens.md). Unlike the
 * mockup's in-memory state, the user profile, chat log, and custom briefs
 * persist to Room so they survive an app restart (CRITERIA.md §4/§5).
 */
class WiViewModel(application: Application) : AndroidViewModel(application) {

    private val db = WiDatabase.get(application)
    private val bridge = PythonBridge.get(application)
    private val api: ChatApi = ChatApiFactory.create()

    private val _state = MutableStateFlow(WiUiState())
    val state: StateFlow<WiUiState> = _state.asStateFlow()

    private var splashTimerJob: Job? = null
    private var smsJob: Job? = null
    private var resendCooldownJob: Job? = null
    private var importJob: Job? = null

    init {
        val byok = bridge.byokSettings()
        _state.update {
            it.copy(
                cloudLlm = byok.cloudLlm,
                byokConfigured = byok.configured,
                byokVerified = byok.verified,
            )
        }
        viewModelScope.launch {
            val profile = db.userProfileDao().get()
            if (profile != null) {
                val msgs = db.chatMessageDao().observeAll().first().map { ChatMsg(it.role, it.body) }
                val briefs = db.customBriefDao().observeAll().first().map {
                    CustomBriefUi(it.label, it.prompt, it.sources.split(",").filter(String::isNotBlank), it.cadence)
                }
                // The OS permission itself persists across app restarts even though this
                // in-memory toggle state doesn't — without this check, Contacts would show as
                // "off" in Personalize Wi every time the app is reopened, even though access was
                // already granted and would work instantly if you just flipped it back on.
                val hasContacts = hasRealContactsPermission()
                _state.update {
                    it.copy(
                        screen = Screen.HOME,
                        name = profile.firstName,
                        imported = profile.hasImported,
                        messages = msgs,
                        customBriefs = if (briefs.isEmpty()) it.customBriefs else briefs,
                        srcContacts = hasContacts,
                        grantedContacts = hasContacts,
                    )
                }
            } else {
                startSplashTimers()
            }
        }
    }

    // ---- Splash ----

    private fun startSplashTimers() {
        splashTimerJob = viewModelScope.launch {
            delay(2900)
            if (_state.value.screen == Screen.SPLASH) _state.update { it.copy(splashFrozen = true) }
            delay(700) // 3600ms total, matching the mockup
            if (_state.value.screen == Screen.SPLASH) {
                _state.update { it.copy(screen = Screen.PHONE) }
                loadSimNumbers()
            }
        }
    }

    fun goToPhone() {
        splashTimerJob?.cancel()
        _state.update { it.copy(screen = Screen.PHONE) }
        loadSimNumbers()
    }

    fun setCountryCode(value: String) = _state.update { it.copy(countryCode = value) }

    fun loadSimNumbers() {
        val ctx = getApplication<Application>()
        // Auto-detect the SIM's country every time this screen is reached — not just once — so
        // switching SIMs (or a fresh install on a different region's device) always defaults to
        // the right dial code instead of silently sticking to whatever was hardcoded before.
        detectSimCountryCode(ctx)?.let { code -> _state.update { it.copy(countryCode = code) } }
        val hasPerm = ContextCompat.checkSelfPermission(ctx, Manifest.permission.READ_PHONE_NUMBERS) == PackageManager.PERMISSION_GRANTED ||
                ContextCompat.checkSelfPermission(ctx, Manifest.permission.READ_PHONE_STATE) == PackageManager.PERMISSION_GRANTED
        if (!hasPerm) {
            _state.update { it.copy(simNumbers = emptyList()) }
            return
        }
        val numbers = mutableListOf<String>()
        try {
            val sm = ctx.getSystemService(SubscriptionManager::class.java)
            if (sm != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP_MR1) {
                @Suppress("MissingPermission")
                val infos = sm.activeSubscriptionInfoList
                infos?.forEach { info ->
                    val num = info.number
                    if (!num.isNullOrBlank()) numbers.add(num)
                }
            }
        } catch (_: Exception) {}
        if (numbers.isEmpty()) {
            try {
                val tm = ctx.getSystemService(TelephonyManager::class.java)
                @Suppress("MissingPermission")
                val line = tm?.line1Number
                if (!line.isNullOrBlank()) numbers.add(line)
            } catch (_: Exception) {}
        }
        val distinct = numbers.map { it.trim() }.filter { it.isNotBlank() }.distinct()
        // Never silently auto-fill, even with just one candidate — always show the picker and
        // only fill the field once the user actually taps one.
        _state.update { it.copy(simNumbers = distinct) }
    }

    /** SIM country ISO (works even without SIM number access) first, network country as a
     *  fallback for SIM-less devices/emulators — neither call needs a runtime permission. */
    private fun detectSimCountryCode(ctx: Application): String? {
        val tm = try { ctx.getSystemService(TelephonyManager::class.java) } catch (_: Exception) { null } ?: return null
        val iso = tm.simCountryIso?.takeIf { it.isNotBlank() } ?: tm.networkCountryIso?.takeIf { it.isNotBlank() }
        return iso?.let { com.wi.app.ui.screens.dialCodeForIso(it) }
    }

    fun selectSimNumber(number: String) {
        val digits = number.filter { it.isDigit() }.takeLast(10)
        _state.update { it.copy(phone = digits) }
    }

    // ---- Phone / OTP — real OTP via POST /api/auth/send-otp + verify ----

    fun setPhone(value: String) = _state.update { it.copy(phone = value, otpError = null) }

    /** Full E.164 number ("+91" + "9876543210") — every backend call must send this, not the
     *  bare digits, since PhoneUtils.normalize() on the server only defaults to +91 when no "+"
     *  prefix is present at all; without it, every non-Indian number would get silently
     *  mis-normalized to +91. */
    private fun fullPhone(s: WiUiState) = s.countryCode + s.phone.filter { it.isDigit() }

    fun setOtpCode(value: String) {
        val digits = value.filter { it.isDigit() }.take(6)
        _state.update { it.copy(otpCode = digits, otpError = null, filled = digits.length) }
    }

    fun goToOtp() {
        if (_state.value.phone.count { it.isDigit() } < 8) return
        val rawPhone = fullPhone(_state.value)
        _state.update { it.copy(screen = Screen.OTP, otpSending = true, otpError = null, otpCode = "", filled = 0, smsIn = false) }
        smsJob?.cancel()
        smsJob = viewModelScope.launch {
            runCatching { api.sendOtp(SendOtpRequest(rawPhone)) }
                .onSuccess { res ->
                    val code = res.message.substringAfter("code: ", "").substringBefore(" ").takeIf { it.length == 6 } ?: ""
                    _state.update { s -> s.copy(otpSending = false, smsIn = true, otpCode = code, filled = code.length, otpError = null) }
                    startResendCooldown()
                }
                .onFailure { t ->
                    _state.update { s -> s.copy(otpSending = false, otpError = ChatApiFactory.messageOf(t), smsIn = true) }
                }
        }
    }

    fun backToPhone() {
        resendCooldownJob?.cancel()
        _state.update { it.copy(screen = Screen.PHONE, otpError = null, resendCooldownSeconds = 0) }
    }

    fun resend() {
        if (_state.value.resendCooldownSeconds > 0) return
        val phone = fullPhone(_state.value)
        _state.update { it.copy(otpSending = true, otpError = null) }
        smsJob?.cancel()
        smsJob = viewModelScope.launch {
            runCatching { api.sendOtp(SendOtpRequest(phone)) }
                .onSuccess { res ->
                    val code = res.message.substringAfter("code: ", "").substringBefore(" ").takeIf { it.length == 6 } ?: ""
                    _state.update { s -> s.copy(otpSending = false, smsIn = true, otpCode = code, filled = code.length, otpError = null) }
                    startResendCooldown()
                }
                .onFailure { t -> _state.update { s -> s.copy(otpSending = false, otpError = ChatApiFactory.messageOf(t)) } }
        }
    }

    private val RESEND_COOLDOWN_SECONDS = 30

    /** "Resend code" is disabled for a short cooldown after every send — otherwise a user could
     *  hammer the SMS provider (or, in dev, just re-trigger a fresh code before reading the one
     *  they already have) by tapping it repeatedly. */
    private fun startResendCooldown() {
        resendCooldownJob?.cancel()
        _state.update { it.copy(resendCooldownSeconds = RESEND_COOLDOWN_SECONDS) }
        resendCooldownJob = viewModelScope.launch {
            while (_state.value.resendCooldownSeconds > 0) {
                delay(1000)
                _state.update { it.copy(resendCooldownSeconds = (it.resendCooldownSeconds - 1).coerceAtLeast(0)) }
            }
        }
    }

    fun verifyOtp() {
        val s = _state.value
        if (s.otpCode.length != 6) {
            _state.update { it.copy(otpError = "Enter 6-digit code") }
            return
        }
        _state.update { it.copy(otpSending = true, otpError = null) }
        viewModelScope.launch {
            runCatching { api.verifyOtp(VerifyOtpRequest(fullPhone(s), s.otpCode)) }
                .onSuccess { user ->
                    // The backend already has a real name for this phone (e.g. this device was
                    // uninstalled and reinstalled, or a second device signed in with the same
                    // number) — a brand-new user's displayName defaults to their bare phone
                    // number (see OtpService.verifyOtp), so that's the signal a name was never
                    // actually set, not just "empty". Skip re-asking for it in that case.
                    val hasRealName = user.displayName.isNotBlank() && user.displayName != user.phone
                    _state.update {
                        it.copy(
                            otpSending = false,
                            verifiedUserId = user.id,
                            verifiedPhone = user.phone,
                            phone = user.phone,
                            name = if (hasRealName) user.displayName else it.name,
                            screen = if (hasRealName) Screen.PRIVACY else Screen.MEET,
                            otpError = null,
                        )
                    }
                }
                .onFailure { t ->
                    _state.update { it.copy(otpSending = false, otpError = ChatApiFactory.messageOf(t)) }
                }
        }
    }

    // ---- Meet / Privacy ----

    fun setName(value: String) = _state.update { it.copy(name = value) }

    fun goToPrivacy() {
        if (_state.value.name.trim().isNotEmpty()) {
            _state.update { it.copy(screen = Screen.PRIVACY) }
        }
    }

    fun goToContacts() = _state.update { it.copy(screen = Screen.CONTACTS) }

    /** Result of the real READ_CONTACTS request from the onboarding Contacts screen — a
     *  single-source, one-shot version of the "Personalize Wi" multi-stage import wizard
     *  (allowPerm/denyPerm below), since this screen only ever asks about contacts and always
     *  proceeds straight to Home afterward either way. Setting srcContacts/grantedContacts here
     *  is what keeps the Personalize Wi toggle panel showing Contacts as already on, and is also
     *  why the New Chat contact picker won't ask for this permission again — it checks the real
     *  OS grant fresh each time, not a copy of this flag. */
    fun onboardContactsResult(granted: Boolean) {
        _state.update { it.copy(srcContacts = granted, grantedContacts = granted) }
        goToHome()
    }

    fun goToHome() {
        val firstName = _state.value.name.trim()
        val s = _state.value
        val phoneToSave = s.verifiedPhone ?: run {
            val digits = s.phone.filter { it.isDigit() }
            "${s.countryCode}$digits".takeIf { digits.isNotEmpty() }
        }
        val userId = s.verifiedUserId
        viewModelScope.launch {
            // Update backend Wi DB with username if OTP verified
            if (userId != null && firstName.isNotBlank()) {
                runCatching { api.updateName(userId, UpdateNameRequest(firstName)) }
                    .onFailure { t -> _state.update { s -> s.copy(otpError = ChatApiFactory.messageOf(t)) } }
            }
            db.userProfileDao().insert(
                UserProfileEntity(
                    firstName = firstName,
                    phoneNumber = phoneToSave,
                    onboardedAt = System.currentTimeMillis(),
                    hasImported = false,
                ),
            )
        }
        // The onboarding Contacts screen (Screen.CONTACTS) already asked about contacts
        // specifically before this ever runs; Gmail/Calendar/Messages stay opt-in from the
        // profile avatar's Personalize Wi toggle panel, not asked during onboarding.
        _state.update { it.copy(screen = Screen.HOME) }
        viewModelScope.launch {
            val ctx = getApplication<Application>()
            if (com.wi.app.auth.GoogleAuthManager.hasGmailAndCalendar(ctx)) {
                _state.update { it.copy(grantedGmail = true, grantedCalendar = true) }
            }
        }
    }

    // ---- Home: tabs ----

    fun pickAssistant() = _state.update { it.copy(tab = Tab.ASSISTANT) }
    fun pickChats() = _state.update { it.copy(tab = Tab.CHATS) }

    // ---- Brief menu / gallery ----

    fun sparkleClick() = _state.update {
        if (it.briefMenu) it.copy(briefMenu = false, briefGallery = true, galleryView = GalleryView.LIST)
        else it.copy(briefMenu = true)
    }

    fun closeMenus() = _state.update { it.copy(briefMenu = false, briefGallery = false) }
    fun openGallery() = _state.update { it.copy(briefMenu = false, briefGallery = true, galleryView = GalleryView.LIST) }
    fun openCreate() = _state.update { it.copy(galleryView = GalleryView.CREATE) }
    fun backToGallery() = _state.update { it.copy(galleryView = GalleryView.LIST) }

    fun nbSetName(value: String) = _state.update { it.copy(nb = it.nb.copy(name = value)) }
    fun nbSetInstructions(value: String) = _state.update { it.copy(nb = it.nb.copy(instructions = value)) }

    fun nbToggleSource(source: String) = _state.update {
        val sources = if (it.nb.sources.contains(source)) it.nb.sources - source else it.nb.sources + source
        it.copy(nb = it.nb.copy(sources = sources))
    }

    fun nbSetCadence(cadence: String) = _state.update { it.copy(nb = it.nb.copy(cadence = cadence)) }

    fun createBrief() {
        val nb = _state.value.nb
        if (nb.name.trim().isEmpty() || nb.instructions.trim().isEmpty()) return
        val entry = CustomBriefUi(
            label = nb.name.trim(),
            instructions = nb.instructions.trim(),
            sources = nb.sources,
            cadence = nb.cadence,
        )
        _state.update { it.copy(customBriefs = it.customBriefs + entry, nb = NewBriefForm()) }
        viewModelScope.launch {
            db.customBriefDao().insert(
                CustomBriefEntity(
                    label = entry.label,
                    prompt = entry.instructions,
                    sources = entry.sources.joinToString(","),
                    cadence = entry.cadence,
                    createdAt = System.currentTimeMillis(),
                ),
            )
        }
        sendCustom(entry)
    }

    // ---- Running briefs ----

    fun runDay() = sendBrief("day")
    fun runRecap() = sendBrief("recap")
    fun runTravel() = sendBrief("travel")
    fun runMeeting() = sendBrief("meeting")
    fun runSpending() = sendBrief("spending")
    fun runPayments() = sendBrief("payments")

    fun sendBrief(key: String) {
        if (_state.value.awaitingResponse) return
        val label = LABELS[key] ?: return
        closeAllMenus()
        appendUserMessage(label)
        setThinking(true)
        setAwaiting(true)
        viewModelScope.launch {
            val reply = runCatching { bridge.runBrief(key, userNameOrFallback()) }
                .onFailure { android.util.Log.e("PythonBridge", "runBrief($key) failed", it) }
                .getOrElse { FALLBACK_REPLY }
            setThinking(false)
            setAwaiting(false)
            appendWiMessage(reply)
        }
    }

    fun sendCustom(entry: CustomBriefUi) {
        if (_state.value.awaitingResponse) return
        closeAllMenus()
        _state.update { it.copy(galleryView = GalleryView.LIST) }
        appendUserMessage(entry.label)
        setThinking(true)
        setAwaiting(true)
        viewModelScope.launch {
            val reply = runCatching {
                bridge.runCustomBrief(entry.label, entry.instructions, entry.sources, entry.cadence, userNameOrFallback())
            }.onFailure { android.util.Log.e("PythonBridge", "runCustomBrief(${entry.label}) failed", it) }
                .getOrElse { FALLBACK_REPLY }
            setThinking(false)
            setAwaiting(false)
            appendWiMessage(reply)
        }
    }

    fun setAskInput(value: String) = _state.update { it.copy(askInput = value) }

    fun voiceInputUnavailable() = appendWiMessage("No voice input app found on this device.")

    /** Same-request-in-flight guard, ChatGPT-style: typing stays free (askInput
     *  is never disabled), but a new ask/brief is refused — not queued, not
     *  cancelling the one in progress — until [awaitingResponse] drops back to
     *  false, which only happens once the in-flight call actually finishes
     *  (reply, fallback, or its own network timeout). See WiUiState.awaitingResponse. */
    fun submitAsk() {
        val text = _state.value.askInput.trim()
        if (text.isEmpty() || _state.value.awaitingResponse) return
        closeAllMenus()
        _state.update { it.copy(askInput = "") }
        appendUserMessage(text)
        setThinking(true)
        setAwaiting(true)
        viewModelScope.launch {
            // Set once the first delta arrives, from inside the onDelta
            // callback below — null the whole time if the client never
            // streams (offline/Anthropic/plain-HTTP-bridge fallback) or
            // fails before producing anything.
            var streamingId: Long? = null
            val result = runCatching {
                bridge.runPromptStreaming(text, userNameOrFallback()) { delta ->
                    // Turn off "thinking" the instant real content starts
                    // arriving, not after the whole stream finishes — the
                    // dots render unconditionally after the last message, so
                    // leaving them on during streaming would show a growing
                    // answer AND "still thinking" at the same time. Note this
                    // does NOT clear awaitingResponse — Send stays blocked
                    // until the reply is fully done, not just first-token.
                    val id = streamingId ?: startStreamingWiMessage().also {
                        streamingId = it
                        setThinking(false)
                    }
                    appendStreamingDelta(id, delta)
                }
            }.onFailure { android.util.Log.e("PythonBridge", "runPromptStreaming failed", it) }
            setThinking(false) // no-op if a delta already turned it off; needed if none ever arrived
            setAwaiting(false)
            val finalText = result.getOrNull()
            when {
                finalText != null -> finalizeWiMessage(streamingId, finalText)
                streamingId != null -> finalizeWiMessage(streamingId, FALLBACK_REPLY)
                else -> appendWiMessage(FALLBACK_REPLY)
            }
        }
    }

    private fun closeAllMenus() = _state.update { it.copy(briefMenu = false, briefGallery = false) }
    private fun setThinking(value: Boolean) = _state.update { it.copy(thinking = value) }
    private fun setAwaiting(value: Boolean) = _state.update { it.copy(awaitingResponse = value) }
    private fun userNameOrFallback() = _state.value.name.trim().ifEmpty { "there" }

    private fun appendUserMessage(text: String) {
        _state.update { it.copy(messages = it.messages + ChatMsg("user", text)) }
        viewModelScope.launch {
            db.chatMessageDao().insert(ChatMessageEntity(role = "user", body = text, briefKey = null, createdAt = System.currentTimeMillis()))
        }
    }

    private fun appendWiMessage(text: String) {
        _state.update { it.copy(messages = it.messages + ChatMsg("wi", text)) }
        viewModelScope.launch {
            db.chatMessageDao().insert(ChatMessageEntity(role = "wi", body = text, briefKey = null, createdAt = System.currentTimeMillis()))
        }
    }

    /** Adds an empty Wi bubble to reveal deltas into; returns its id so later
     *  deltas (and the final text) can target it precisely rather than by
     *  list position. Not persisted here — see [finalizeWiMessage], which
     *  writes the one Room row once the full reply is known, same as
     *  [appendWiMessage] does for non-streaming replies. */
    private fun startStreamingWiMessage(): Long {
        val msg = ChatMsg(role = "wi", text = "")
        _state.update { it.copy(messages = it.messages + msg) }
        return msg.id
    }

    private fun appendStreamingDelta(id: Long, delta: String) {
        _state.update { state ->
            state.copy(messages = state.messages.map { if (it.id == id) it.copy(text = it.text + delta) else it })
        }
    }

    /** Sets a streaming bubble's final (markdown-cleaned) text and persists
     *  it — the same single Room write [appendWiMessage] does, run exactly
     *  once here regardless of how many deltas arrived. */
    private fun finalizeWiMessage(id: Long?, finalText: String) {
        if (id == null) {
            appendWiMessage(finalText)
            return
        }
        _state.update { state ->
            state.copy(messages = state.messages.map { if (it.id == id) it.copy(text = finalText) else it })
        }
        viewModelScope.launch {
            db.chatMessageDao().insert(ChatMessageEntity(role = "wi", body = finalText, briefKey = null, createdAt = System.currentTimeMillis()))
        }
    }

    // ---- Import sheet ----

    private fun hasRealContactsPermission() =
        ContextCompat.checkSelfPermission(getApplication(), Manifest.permission.READ_CONTACTS) == PackageManager.PERMISSION_GRANTED

    fun openImport() {
        // Contacts may have been granted from somewhere else entirely (e.g. the New Chat
        // contact picker, or the onboarding Contacts screen) since this panel was last open —
        // re-check the real OS grant here instead of blindly resetting to false, otherwise the
        // toggle shows Contacts as off even though it's actually already granted and working.
        val hasContacts = hasRealContactsPermission()
        _state.update {
            it.copy(
                importOpen = true,
                impStep = ImportStep.SOURCES,
                importStage = 0,
                progress = 0,
                osPrompt = false,
                srcContacts = hasContacts,
                grantedMessages = false,
                grantedContacts = hasContacts,
                grantedGmail = false,
                grantedCalendar = false,
                touchedMessages = false,
                touchedContacts = false,
                touchedGmail = false,
                touchedCalendar = false,
                impFailedGmail = false,
                impFailedCalendar = false,
                impError = null,
                signInFailureReason = null,
            )
        }
    }

    fun closeImport() = _state.update { it.copy(importOpen = false, byokStatus = null) }

    fun setCloudLlm(provider: String) {
        if (provider == _state.value.cloudLlm) return
        bridge.clearByok()
        _state.update {
            it.copy(
                cloudLlm = provider,
                byokDraft = "",
                byokConfigured = false,
                byokVerified = false,
                byokStatus = "Enter and verify a key for $provider.",
            )
        }
    }

    fun setByokDraft(value: String) = _state.update {
        it.copy(byokDraft = value, byokStatus = null)
    }

    fun verifyByok() {
        val provider = _state.value.cloudLlm
        val key = _state.value.byokDraft.trim()
        val previouslyConfigured = _state.value.byokConfigured
        val previouslyVerified = _state.value.byokVerified
        if (key.isEmpty() || _state.value.byokVerifying) return
        _state.update { it.copy(byokVerifying = true, byokStatus = null) }
        viewModelScope.launch {
            val result = runCatching { bridge.verifyAndSaveByok(provider, key) }
            if (result.getOrDefault(false)) {
                _state.update {
                    it.copy(
                        byokDraft = "",
                        byokConfigured = true,
                        byokVerified = true,
                        byokVerifying = false,
                        byokStatus = "Verification successful — ${if (provider == "ANTHROPIC") "Anthropic" else "OpenAI"} key is valid.",
                    )
                }
            } else {
                val failure = result.exceptionOrNull()
                if (failure != null) {
                    android.util.Log.e("BYOK", "Cloud key verification failed", failure)
                }
                val detail = failure
                    ?.let { error -> generateSequence(error) { it.cause }.last().message }
                    ?.takeIf { it.isNotBlank() }
                _state.update {
                    it.copy(
                        byokConfigured = previouslyConfigured,
                        byokVerified = previouslyVerified,
                        byokVerifying = false,
                        byokStatus = if (previouslyVerified) {
                            "New key verification failed. Your previous verified key remains active."
                        } else if (detail != null) {
                            "Key verification failed: $detail"
                        } else {
                            "Key verification failed. Wi hosted AI will continue to be used."
                        },
                    )
                }
            }
        }
    }

    fun removeByok() {
        bridge.clearByok()
        _state.update {
            it.copy(
                byokDraft = "",
                byokConfigured = false,
                byokVerified = false,
                byokVerifying = false,
                byokStatus = "BYOK removed. Wi hosted AI is active.",
            )
        }
    }

    fun toggleMsgSource() = _state.update { it.copy(srcMessages = !it.srcMessages, touchedMessages = true) }
    fun toggleConSource() = _state.update { it.copy(srcContacts = !it.srcContacts, touchedContacts = true) }
    fun toggleGmailSource() = _state.update { it.copy(srcGmail = !it.srcGmail, touchedGmail = true) }
    fun toggleCalendarSource() = _state.update { it.copy(srcCalendar = !it.srcCalendar, touchedCalendar = true) }

    fun startImport() {
        val s = _state.value
        if (!s.srcMessages && !s.srcContacts && !s.srcGmail && !s.srcCalendar) return
        if (!requestPermissionsIfNeeded()) runImport()
    }

    /**
     * Sequential: Contacts (0) -> Gmail+Calendar (1) -> Messages (2) -> done (3).
     * Advances importStage to the next stage that actually needs a permission, skipping any
     * stage whose source wasn't even selected — the old version required importStage to already
     * exactly equal the stage being checked, so deselecting Contacts (stage 0) left it stuck
     * there forever and silently skipped the Gmail/Calendar/Messages stages entirely instead of
     * moving on to them. Single source of truth for stage advancement; allowPerm/denyPerm/
     * onGoogleAuthGranted only need to record what got decided and call this again.
     */
    private fun requestPermissionsIfNeeded(): Boolean {
        var stage = _state.value.importStage
        while (stage <= 2) {
            val s = _state.value
            val needed = when (stage) {
                0 -> s.srcContacts && !s.grantedContacts
                1 -> (s.srcGmail && !s.grantedGmail) || (s.srcCalendar && !s.grantedCalendar)
                2 -> s.srcMessages && !s.grantedMessages
                else -> false
            }
            if (needed) {
                _state.update { it.copy(importStage = stage, osPrompt = true) }
                return true
            }
            stage++
        }
        _state.update { it.copy(importStage = stage) }
        return false
    }

    private fun advanceImportStage() {
        _state.update { it.copy(osPrompt = false, importStage = it.importStage + 1) }
        if (!requestPermissionsIfNeeded()) runImport()
    }

    fun allowPerm() {
        val s = _state.value
        when (s.importStage) {
            0 -> _state.update { it.copy(grantedContacts = s.srcContacts) }
            1 -> _state.update { it.copy(grantedGmail = s.srcGmail, grantedCalendar = s.srcCalendar) }
            2 -> _state.update { it.copy(grantedMessages = s.srcMessages) }
        }
        advanceImportStage()
    }

    /** Dismiss the OS-permission dialog before launching the Google sign-in screen — otherwise
     *  it stays tappable underneath while the system account picker loads, and each extra tap
     *  launches another sign-in intent, stacking multiple account pickers. */
    fun dismissOsPrompt() = _state.update { it.copy(osPrompt = false) }

    /** Denying must turn the toggle back off — otherwise the switch stays "on" for a source
     *  that was never actually granted, and the next run treats it as already decided. */
    fun denyPerm() {
        when (_state.value.importStage) {
            0 -> _state.update { it.copy(srcContacts = false) }
            1 -> _state.update { it.copy(srcGmail = false, srcCalendar = false) }
            2 -> _state.update { it.copy(srcMessages = false) }
        }
        advanceImportStage()
    }

    /** Same as [denyPerm], but for when the real Google sign-in activity result came back with
     *  an actual failure reason (not just resultCode != OK) — e.g. DEVELOPER_ERROR, meaning this
     *  app's package name + signing certificate isn't registered as an OAuth Android client for
     *  the Google Cloud project backing these scopes. Recorded separately from impError since
     *  runImport() (which may still run right after, e.g. for an already-granted Contacts) resets
     *  that field at its start. */
    fun denyPermWithReason(reason: String) {
        _state.update { it.copy(srcGmail = false, srcCalendar = false, signInFailureReason = reason) }
        advanceImportStage()
    }

    // Called from UI after Google OAuth returns with gmail/calendar scopes granted.
    // osPrompt is already false by this point (dismissed before launching sign-in), so this no
    // longer gates on it — it always advances past the gmail/calendar stage.
    fun onGoogleAuthGranted() {
        _state.update { it.copy(grantedGmail = it.srcGmail, grantedCalendar = it.srcCalendar) }
        if (_state.value.importStage == 1) {
            advanceImportStage()
        }
    }

    private fun runImport() {
        importJob?.cancel()
        // Match the actual execution order below (Gmail, Calendar, Contacts, Messages) — this
        // used to check Messages/Contacts before Gmail/Calendar, so toggling Gmail while Contacts
        // was already active (e.g. granted earlier) showed "Reading contacts…" first even though
        // Gmail was what was actually about to run, and Contacts wasn't touched this session.
        val initialPhase = when {
            _state.value.srcGmail -> "Reading Gmail"
            _state.value.srcCalendar -> "Reading Calendar"
            _state.value.srcContacts -> "Reading contacts"
            _state.value.srcMessages -> "Reading messages"
            else -> "Importing"
        }
        _state.update {
            it.copy(
                impStep = ImportStep.IMPORTING,
                progress = 0,
                impPhase = initialPhase,
                impError = null,
            )
        }
        importJob = viewModelScope.launch {
            // Extract all 4: SMS, Contacts, Gmail, Calendar — store as of now, further processing later
            val s0 = _state.value
            val failed = mutableListOf<String>()
            if (s0.srcGmail && s0.grantedGmail) {
                if (runCatching { syncGmail() }.getOrDefault(false) != true) failed += "Gmail"
                _state.update { it.copy(progress = 20, impPhase = "Reading Gmail") }
                delay(300)
            }
            if (s0.srcCalendar && s0.grantedCalendar) {
                if (runCatching { syncCalendar() }.getOrDefault(false) != true) failed += "Calendar"
                _state.update { it.copy(progress = 35, impPhase = "Reading Calendar") }
                delay(300)
            }
            if (s0.srcContacts && s0.grantedContacts) {
                runCatching { extractContactsAndStore() }
                _state.update { it.copy(progress = 55, impPhase = "Reading contacts") }
                delay(300)
            }
            if (s0.srcMessages && s0.grantedMessages) {
                runCatching { extractSmsAndStore() }
                _state.update { it.copy(progress = 70, impPhase = "Reading messages") }
                delay(300)
            }
            // Only sources this session actually touched are worth mentioning in a failure —
            // a stale/expired Gmail token failing silently in the background shouldn't surface
            // as an error on a completion screen the user didn't ask this session to show.
            val relevantFailures = failed.filter {
                (it == "Gmail" && s0.touchedGmail) || (it == "Calendar" && s0.touchedCalendar)
            }
            val impError = s0.signInFailureReason?.let { "Google sign-in failed: $it" }
                ?: if (relevantFailures.isNotEmpty()) {
                    "Couldn't reach ${relevantFailures.joinToString(" or ")} — check your connection and Google account, then try again."
                } else null
            // Simulated remaining progress for your read system
            while (true) {
                delay(90)
                val s = _state.value
                val next = s.progress + 4
                var phase = s.impPhase
                if (next > 55 && s.srcContacts) phase = "Reading contacts"
                if (next > 75 && s.srcMessages) phase = "Reading messages"
                if (next >= 100) {
                    _state.update {
                        it.copy(
                            progress = 100, impStep = ImportStep.DONE, impPhase = phase, imported = true,
                            impError = impError,
                            impFailedGmail = failed.contains("Gmail"),
                            impFailedCalendar = failed.contains("Calendar"),
                        )
                    }
                    val name = _state.value.name.trim()
                    if (name.isNotEmpty()) {
                        db.userProfileDao().get()?.let { db.userProfileDao().update(it.copy(hasImported = true)) }
                    }
                    break
                }
                _state.update { it.copy(progress = next, impPhase = phase) }
            }
        }
    }

    private suspend fun syncGmail() =
        com.wi.app.sync.GmailCalendarSync.syncGmail(getApplication(), db)

    private suspend fun syncCalendar() =
        com.wi.app.sync.GmailCalendarSync.syncCalendar(getApplication(), db)

    private suspend fun extractContactsAndStore() {
        try {
            val ctx = getApplication<Application>()
            if (androidx.core.content.ContextCompat.checkSelfPermission(ctx, android.Manifest.permission.READ_CONTACTS) != android.content.pm.PackageManager.PERMISSION_GRANTED) return
            val list = mutableListOf<com.wi.app.data.local.Contact>()
            ctx.contentResolver.query(android.provider.ContactsContract.CommonDataKinds.Phone.CONTENT_URI, arrayOf(android.provider.ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME, android.provider.ContactsContract.CommonDataKinds.Phone.NUMBER), null, null, null)?.use { c ->
                val nIdx = c.getColumnIndex(android.provider.ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME)
                val pIdx = c.getColumnIndex(android.provider.ContactsContract.CommonDataKinds.Phone.NUMBER)
                while (c.moveToNext()) {
                    val n = c.getString(nIdx) ?: ""
                    val p = c.getString(pIdx) ?: ""
                    if (n.isNotBlank() && p.isNotBlank()) list.add(com.wi.app.data.local.Contact(n, p))
                }
            }
            val entities = list
                .distinctBy { it.phone }
                .map { com.wi.app.data.ImportedContactEntity(phone = it.phone, name = it.name) }
            db.importedContactDao().upsertAll(entities)
        } catch (e: Exception) { android.util.Log.e("Import", "Contacts extract failed", e) }
    }

    /** Simulated on purpose — no READ_SMS permission, no ContentResolver query (docs/screens.md §7). */
    private suspend fun extractSmsAndStore() {
        android.util.Log.d("Import", "SMS extract skipped — simulated, not a real device read")
    }

    override fun onCleared() {
        splashTimerJob?.cancel()
        smsJob?.cancel()
        importJob?.cancel()
        resendCooldownJob?.cancel()
        super.onCleared()
    }

    private companion object {
        const val FALLBACK_REPLY = "I couldn't pull that brief just now — check your connection and try again."
    }
}
