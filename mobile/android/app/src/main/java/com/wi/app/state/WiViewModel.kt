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
    private var importJob: Job? = null

    init {
        viewModelScope.launch {
            val profile = db.userProfileDao().get()
            if (profile != null) {
                val msgs = db.chatMessageDao().observeAll().first().map { ChatMsg(it.role, it.body) }
                val briefs = db.customBriefDao().observeAll().first().map {
                    CustomBriefUi(it.label, it.prompt, it.sources.split(",").filter(String::isNotBlank), it.cadence)
                }
                _state.update {
                    it.copy(
                        screen = Screen.HOME,
                        name = profile.firstName,
                        imported = profile.hasImported,
                        messages = msgs,
                        customBriefs = if (briefs.isEmpty()) it.customBriefs else briefs,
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
            if (_state.value.screen == Screen.SPLASH) _state.update { it.copy(screen = Screen.PHONE) }
        }
    }

    fun goToPhone() {
        splashTimerJob?.cancel()
        _state.update { it.copy(screen = Screen.PHONE) }
        loadSimNumbers()
    }

    fun loadSimNumbers() {
        val ctx = getApplication<Application>()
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
        _state.update { it.copy(simNumbers = distinct) }
        // Auto-fill phone if empty and we have a SIM number
        if (_state.value.phone.isBlank() && distinct.isNotEmpty()) {
            val digits = distinct.first().filter { it.isDigit() }.takeLast(10)
            if (digits.length >= 10) _state.update { it.copy(phone = digits.takeLast(10)) }
        }
    }

    fun selectSimNumber(number: String) {
        val digits = number.filter { it.isDigit() }.takeLast(10)
        _state.update { it.copy(phone = digits) }
    }

    // ---- Phone / OTP — real OTP via POST /api/auth/send-otp + verify ----

    fun setPhone(value: String) = _state.update { it.copy(phone = value, otpError = null) }

    fun setOtpCode(value: String) {
        val digits = value.filter { it.isDigit() }.take(6)
        _state.update { it.copy(otpCode = digits, otpError = null, filled = digits.length) }
    }

    fun goToOtp() {
        if (_state.value.phone.count { it.isDigit() } < 8) return
        val rawPhone = _state.value.phone
        _state.update { it.copy(screen = Screen.OTP, otpSending = true, otpError = null, otpCode = "", filled = 0, smsIn = false) }
        smsJob?.cancel()
        smsJob = viewModelScope.launch {
            runCatching { api.sendOtp(SendOtpRequest(rawPhone)) }
                .onSuccess { res ->
                    // For testing without Twilio, backend returns code in message like "code: 123456"
                    val hint = res.message.substringAfter("code: ", "").substringBefore(" ").takeIf { it.length == 6 }
                    _state.update { s -> s.copy(otpSending = false, smsIn = true, otpError = hint?.let { "Test code: $it (from SMS log)" }) }
                }
                .onFailure { t ->
                    _state.update { s -> s.copy(otpSending = false, otpError = ChatApiFactory.messageOf(t), smsIn = true) }
                }
        }
    }

    fun backToPhone() {
        _state.update { it.copy(screen = Screen.PHONE, otpError = null) }
    }

    fun resend() {
        val phone = _state.value.phone
        _state.update { it.copy(otpSending = true, otpError = null) }
        smsJob?.cancel()
        smsJob = viewModelScope.launch {
            runCatching { api.sendOtp(SendOtpRequest(phone)) }
                .onSuccess { res ->
                    val hint = res.message.substringAfter("code: ", "").substringBefore(" ").takeIf { it.length == 6 }
                    _state.update { s -> s.copy(otpSending = false, smsIn = true, otpError = hint?.let { "Test code: $it" }) }
                }
                .onFailure { t -> _state.update { s -> s.copy(otpSending = false, otpError = ChatApiFactory.messageOf(t)) } }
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
            runCatching { api.verifyOtp(VerifyOtpRequest(s.phone, s.otpCode)) }
                .onSuccess { user ->
                    _state.update {
                        it.copy(
                            otpSending = false,
                            verifiedUserId = user.id,
                            verifiedPhone = user.phone,
                            phone = user.phone,
                            screen = Screen.MEET,
                            otpError = null,
                        )
                    }
                    // Also persist phone for ChatViewModel bootstrap
                    // ChatViewModel will observe UserProfile and register, but we can also ensure local DB has phone
                }
                .onFailure { t ->
                    _state.update { it.copy(otpSending = false, otpError = ChatApiFactory.messageOf(t)) }
                }
        }
    }

    // Keep for backwards compat with old OtpScreen filled/smsIn
    private fun sendSms() = resend()

    // ---- Meet / Privacy ----

    fun setName(value: String) = _state.update { it.copy(name = value) }

    fun goToPrivacy() {
        if (_state.value.name.trim().isNotEmpty()) {
            _state.update { it.copy(screen = Screen.PRIVACY) }
        }
    }

    fun goToHome() {
        val firstName = _state.value.name.trim()
        val s = _state.value
        val phoneToSave = s.verifiedPhone ?: run {
            val digits = s.phone.filter { it.isDigit() }
            "+91$digits".takeIf { digits.isNotEmpty() }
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
        _state.update { it.copy(screen = Screen.HOME) }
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
        val label = LABELS[key] ?: return
        closeAllMenus()
        appendUserMessage(label)
        setThinking(true)
        viewModelScope.launch {
            val reply = runCatching { bridge.runBrief(key, userNameOrFallback()) }
                .getOrElse { FALLBACK_REPLY }
            setThinking(false)
            appendWiMessage(reply)
        }
    }

    fun sendCustom(entry: CustomBriefUi) {
        closeAllMenus()
        _state.update { it.copy(galleryView = GalleryView.LIST) }
        appendUserMessage(entry.label)
        setThinking(true)
        viewModelScope.launch {
            val reply = runCatching {
                bridge.runCustomBrief(entry.label, entry.instructions, entry.sources, entry.cadence, userNameOrFallback())
            }.getOrElse { FALLBACK_REPLY }
            setThinking(false)
            appendWiMessage(reply)
        }
    }

    private fun closeAllMenus() = _state.update { it.copy(briefMenu = false, briefGallery = false) }
    private fun setThinking(value: Boolean) = _state.update { it.copy(thinking = value) }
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

    // ---- Import sheet ----

    fun openImport() = _state.update {
        it.copy(
            importOpen = true,
            impStep = ImportStep.SOURCES,
            progress = 0,
            osPrompt = false,
            grantedMessages = false,
            grantedContacts = false,
        )
    }

    fun closeImport() = _state.update { it.copy(importOpen = false) }
    fun toggleMsgSource() = _state.update { it.copy(srcMessages = !it.srcMessages) }
    fun toggleConSource() = _state.update { it.copy(srcContacts = !it.srcContacts) }

    fun startImport() {
        val s = _state.value
        if (!s.srcMessages && !s.srcContacts) return
        if (!requestPermissionsIfNeeded()) runImport()
    }

    /** Returns true if a (simulated) permission prompt was shown and import should wait. */
    private fun requestPermissionsIfNeeded(): Boolean {
        val s = _state.value
        val needMsg = s.srcMessages && !s.grantedMessages
        val needCon = s.srcContacts && !s.grantedContacts
        if (needMsg || needCon) {
            _state.update { it.copy(osPrompt = true) }
            return true
        }
        return false
    }

    fun allowPerm() {
        _state.update { it.copy(osPrompt = false, grantedMessages = it.srcMessages, grantedContacts = it.srcContacts) }
        runImport()
    }

    fun denyPerm() = _state.update { it.copy(osPrompt = false, impStep = ImportStep.SOURCES) }

    private fun runImport() {
        importJob?.cancel()
        _state.update {
            it.copy(
                impStep = ImportStep.IMPORTING,
                progress = 0,
                impPhase = if (it.srcMessages) "Reading messages" else "Reading contacts",
            )
        }
        importJob = viewModelScope.launch {
            while (true) {
                delay(90)
                val s = _state.value
                val next = s.progress + 4
                var phase = s.impPhase
                if (next > 55 && s.srcContacts) phase = "Reading contacts"
                if (next >= 100) {
                    _state.update { it.copy(progress = 100, impStep = ImportStep.DONE, impPhase = phase, imported = true) }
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

    override fun onCleared() {
        splashTimerJob?.cancel()
        smsJob?.cancel()
        importJob?.cancel()
        super.onCleared()
    }

    private companion object {
        const val FALLBACK_REPLY = "I couldn't pull that brief just now — check your connection and try again."
    }
}
