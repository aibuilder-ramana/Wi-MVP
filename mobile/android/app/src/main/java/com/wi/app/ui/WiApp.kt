package com.wi.app.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import android.app.Activity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.wi.app.state.ChatRoute
import com.wi.app.state.ChatViewModel
import com.wi.app.state.Screen
import com.wi.app.state.WiViewModel
import com.wi.app.ui.chat.ChatScreen
import com.wi.app.ui.chat.DirectChatScreen
import com.wi.app.ui.chat.NewChatSheet
import com.wi.app.ui.chat.ThreadInfoScreen
import com.wi.app.ui.chat.VibeFlowScreen
import com.wi.app.ui.screens.BriefGallery
import com.wi.app.ui.screens.ContactsIntroScreen
import com.wi.app.ui.screens.HomeScreen
import com.wi.app.ui.screens.ImportSheet
import com.wi.app.ui.screens.MeetScreen
import com.wi.app.ui.screens.OsPermissionDialog
import com.wi.app.ui.screens.OtpScreen
import com.wi.app.ui.screens.PhoneScreen
import com.wi.app.ui.screens.PrivacyScreen
import com.wi.app.ui.screens.SplashScreen

/**
 * Top-level screen router — switches on state.screen (docs/screens.md), then
 * layers Home's overlays (brief menu/gallery, import sheet, permission
 * dialog) on top, matching the mockup's stacked-overlay structure. The chat
 * detail screens (thread, info, new group, vibe) replace the Home surface
 * entirely while chatState.route is not None.
 */
@Composable
fun WiApp(viewModel: WiViewModel, chatViewModel: ChatViewModel) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val chatState by chatViewModel.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val googleLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        // resultCode alone can't distinguish "user tapped Cancel" from a real failure (e.g. an
        // unregistered OAuth client failing near-instantly with DEVELOPER_ERROR, no account
        // picker ever shown) — parse the actual outcome so a real problem surfaces visibly
        // instead of just being treated as a plain decline.
        when (val outcome = com.wi.app.auth.GoogleAuthManager.resultToOutcome(result.data)) {
            is com.wi.app.auth.GoogleAuthManager.SignInOutcome.Success -> viewModel.onGoogleAuthGranted()
            is com.wi.app.auth.GoogleAuthManager.SignInOutcome.Failure -> viewModel.denyPermWithReason(outcome.reason)
        }
    }
    // System speech-to-text (handled by a separate app/activity — no RECORD_AUDIO permission
    // needed in this manifest) — transcribes into the same real "Ask Wi anything" field.
    val speechLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode == Activity.RESULT_OK) {
            val spoken = result.data
                ?.getStringArrayListExtra(android.speech.RecognizerIntent.EXTRA_RESULTS)
                ?.firstOrNull()
            if (!spoken.isNullOrBlank()) viewModel.setAskInput(spoken)
        }
    }
    // The real READ_CONTACTS grant — without this, toggling "Contacts" on in Personalize Wi only
    // flips app state (the OsPermissionDialog below is themed UI, not an actual permission
    // request), so ContactPicker elsewhere would still see the permission as ungranted and have
    // to ask again from scratch.
    val contactsPermissionLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) viewModel.allowPerm() else viewModel.denyPerm()
    }
    // A separate launcher from the one above: the onboarding Contacts screen only ever asks
    // about contacts and always proceeds to Home next, unlike the Personalize Wi wizard's
    // multi-stage allowPerm/denyPerm (which advances to Gmail/Calendar afterward).
    val onboardContactsPermissionLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        viewModel.onboardContactsResult(granted)
    }
    val onMicClick: () -> Unit = {
        val intent = android.content.Intent(android.speech.RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(android.speech.RecognizerIntent.EXTRA_LANGUAGE_MODEL, android.speech.RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(android.speech.RecognizerIntent.EXTRA_PROMPT, "Ask Wi anything")
        }
        try {
            speechLauncher.launch(intent)
        } catch (_: android.content.ActivityNotFoundException) {
            viewModel.voiceInputUnavailable()
        }
    }

    // System back: overlays first, then chat routes, then screens — only quit on Home with no overlay
    BackHandler(enabled = true) {
        when {
            state.importOpen -> viewModel.closeImport()
            chatState.pendingInvite != null -> chatViewModel.dismissPendingInvite()
            chatState.showNewChat -> chatViewModel.closeNewChat()
            state.briefGallery -> viewModel.closeMenus()
            state.briefMenu -> viewModel.closeMenus()
            chatState.route is ChatRoute.Info -> {
                val id = (chatState.route as ChatRoute.Info).threadId
                chatViewModel.openThread(id)
            }
            chatState.route != ChatRoute.None -> chatViewModel.backToChats()
            state.screen == Screen.HOME -> {
                // Don't quit automatically — stay on Home (user can press home button to leave app)
            }
            state.screen == Screen.CONTACTS -> viewModel.backToPhone()
            state.screen == Screen.PRIVACY -> viewModel.backToPhone()
            state.screen == Screen.MEET -> viewModel.backToPhone()
            state.screen == Screen.OTP -> viewModel.backToPhone()
            state.screen == Screen.PHONE -> {} // Stay, don't quit
            state.screen == Screen.SPLASH -> viewModel.goToPhone()
        }
    }

    Box(modifier = Modifier.fillMaxSize()) {
        when (state.screen) {
            Screen.SPLASH -> SplashScreen(splashFrozen = state.splashFrozen, onTap = viewModel::goToPhone)
            Screen.PHONE -> PhoneScreen(
                phone = state.phone,
                onPhoneChange = viewModel::setPhone,
                onNext = viewModel::goToOtp,
                countryCode = state.countryCode,
                onCountryCodeChange = viewModel::setCountryCode,
                simNumbers = state.simNumbers,
                onSimSelect = viewModel::selectSimNumber,
                onPermissionResult = viewModel::loadSimNumbers,
            )
            Screen.OTP -> OtpScreen(
                phone = "${state.countryCode} ${state.phone}",
                otpCode = state.otpCode,
                otpSending = state.otpSending,
                otpError = state.otpError,
                onCodeChange = viewModel::setOtpCode,
                onVerify = viewModel::verifyOtp,
                filled = state.filled,
                smsIn = state.smsIn,
                resendCooldownSeconds = state.resendCooldownSeconds,
                onBack = viewModel::backToPhone,
                onResend = viewModel::resend,
            )
            Screen.MEET -> MeetScreen(name = state.name, onNameChange = viewModel::setName, onNext = viewModel::goToPrivacy)
            Screen.PRIVACY -> PrivacyScreen(name = state.name.trim().ifEmpty { "there" }, onNext = viewModel::goToContacts)
            Screen.CONTACTS -> ContactsIntroScreen(
                onImport = { onboardContactsPermissionLauncher.launch(android.Manifest.permission.READ_CONTACTS) },
                onSkip = viewModel::goToHome,
            )
            Screen.HOME -> {
                when (val route = chatState.route) {
                    is ChatRoute.Thread -> ChatScreen(
                        detail = chatState.detail,
                        myUserId = chatState.myUserId,
                        sending = chatState.sending,
                        onBack = chatViewModel::backToChats,
                        onOpenInfo = { chatViewModel.openInfo(route.threadId) },
                        onSend = chatViewModel::sendMessage,
                        onLoadMore = { chatViewModel.loadOlderMessages(route.threadId) },
                        error = chatState.error,
                        loading = chatState.detailLoading,
                    )

                    is ChatRoute.Info -> ThreadInfoScreen(
                        detail = chatState.detail,
                        myUserId = chatState.myUserId,
                        onBack = chatViewModel::backToChats,
                        onAddContact = { contact -> chatViewModel.addContactToThread(route.threadId, contact) },
                        onRemoveMember = { userId -> chatViewModel.removeMember(route.threadId, userId) },
                        onLeave = { chatViewModel.leaveThread(route.threadId) },
                        onDelete = { chatViewModel.deleteThread(route.threadId) },
                        onUpdateTitle = { newTitle -> chatViewModel.updateTitle(route.threadId, newTitle) },
                        error = chatState.error,
                        notice = chatState.notice,
                    )

                    is ChatRoute.Vibe -> VibeFlowScreen(
                        vibe = chatState.vibe,
                        onBack = chatViewModel::backToChats,
                        onCreate = chatViewModel::createVibeFlow,
                        onAddContacts = chatViewModel::vibeAddContacts,
                        onRemove = chatViewModel::vibeRemove,
                        onDone = chatViewModel::finishVibe,
                        error = chatState.error,
                    )

                    is ChatRoute.Direct -> DirectChatScreen(
                        onBack = chatViewModel::backToChats,
                        onCreate = chatViewModel::startChat,
                        error = chatState.error,
                    )

                    ChatRoute.None -> HomeScreen(
                        state = state,
                        chatState = chatState,
                        onPickAssistant = viewModel::pickAssistant,
                        onPickChats = viewModel::pickChats,
                        onOpenImport = viewModel::openImport,
                        onSparkleClick = viewModel::sparkleClick,
                        onAskInputChange = viewModel::setAskInput,
                        onSubmitAsk = viewModel::submitAsk,
                        onMicClick = onMicClick,
                        onRunCustom = viewModel::sendCustom,
                        onRunDay = viewModel::runDay,
                        onRunRecap = viewModel::runRecap,
                        onRunTravel = viewModel::runTravel,
                        onRunSpending = viewModel::runSpending,
                        onOpenGallery = viewModel::openGallery,
                        onOpenThread = chatViewModel::openThread,
                        onOpenNewChat = chatViewModel::openNewChat,
                        onDecideApproval = chatViewModel::decideApproval,
                    )
                }

                AnimatedVisibility(
                    visible = state.briefGallery,
                    enter = fadeIn() + slideInVertically(initialOffsetY = { it }),
                    exit = fadeOut() + slideOutVertically(targetOffsetY = { it }),
                    modifier = Modifier.align(Alignment.BottomCenter).fillMaxSize(),
                ) {
                    SheetScrim(onDismiss = viewModel::closeMenus) {
                        BriefGallery(
                            isCreateView = state.galleryView == com.wi.app.state.GalleryView.CREATE,
                            customBriefs = state.customBriefs,
                            nb = state.nb,
                            onOpenCreate = viewModel::openCreate,
                            onBackToList = viewModel::backToGallery,
                            onRunCustom = viewModel::sendCustom,
                            onRunDay = viewModel::runDay,
                            onRunRecap = viewModel::runRecap,
                            onRunTravel = viewModel::runTravel,
                            onRunMeeting = viewModel::runMeeting,
                            onRunSpending = viewModel::runSpending,
                            onRunPayments = viewModel::runPayments,
                            onNbNameChange = viewModel::nbSetName,
                            onNbInstructionsChange = viewModel::nbSetInstructions,
                            onNbToggleSource = viewModel::nbToggleSource,
                            onNbSetCadence = viewModel::nbSetCadence,
                            onCreate = viewModel::createBrief,
                        )
                    }
                }

                AnimatedVisibility(
                    visible = state.importOpen,
                    enter = fadeIn() + slideInVertically(initialOffsetY = { it }),
                    exit = fadeOut() + slideOutVertically(targetOffsetY = { it }),
                    modifier = Modifier.fillMaxSize(),
                ) {
                    SheetScrim(onDismiss = viewModel::closeImport) {
                        ImportSheet(
                            step = state.impStep,
                            srcMessages = state.srcMessages,
                            srcContacts = state.srcContacts,
                            srcGmail = state.srcGmail,
                            srcCalendar = state.srcCalendar,
                            progress = state.progress,
                            impPhase = state.impPhase,
                            // Only report a source as part of "You're all set" if this session's
                            // own actions actually touched it — otherwise a source that was
                            // already granted from before (and so is silently active again via
                            // openImport()'s real-permission resync) shows up as "just imported"
                            // even when the user only meant to toggle something else this time.
                            // Gmail/Calendar are further gated on the sync itself having actually
                            // succeeded — consent (grantedX) can be true while the data pull still
                            // fails (bad token, network), which used to still claim "imported".
                            grantedMessages = state.grantedMessages && state.touchedMessages,
                            grantedContacts = state.grantedContacts && state.touchedContacts,
                            grantedGmail = state.grantedGmail && state.touchedGmail && !state.impFailedGmail,
                            grantedCalendar = state.grantedCalendar && state.touchedCalendar && !state.impFailedCalendar,
                            impError = state.impError,
                            // Toggling a source on immediately kicks off its permission + extraction —
                            // no separate "Import" button to press (startImport() is a no-op once
                            // nothing is selected, and idempotent for already-granted sources).
                            onToggleMessages = { viewModel.toggleMsgSource(); viewModel.startImport() },
                            onToggleContacts = { viewModel.toggleConSource(); viewModel.startImport() },
                            onToggleGmail = { viewModel.toggleGmailSource(); viewModel.startImport() },
                            onToggleCalendar = { viewModel.toggleCalendarSource(); viewModel.startImport() },
                            onDone = viewModel::closeImport,
                            name = chatState.myName.ifBlank { state.name },
                            onSaveName = { newName ->
                                chatViewModel.updateMyDisplayName(newName)
                                viewModel.setName(newName)
                            },
                            cloudLlm = state.cloudLlm,
                            byokDraft = state.byokDraft,
                            byokConfigured = state.byokConfigured,
                            byokVerified = state.byokVerified,
                            byokVerifying = state.byokVerifying,
                            byokStatus = state.byokStatus,
                            onCloudLlmChange = viewModel::setCloudLlm,
                            onByokDraftChange = viewModel::setByokDraft,
                            onVerifyByok = viewModel::verifyByok,
                            onRemoveByok = viewModel::removeByok,
                        )
                    }

                    if (state.osPrompt) {
                        // Scoped to whichever stage is actually active — NOT every toggled
                        // source. Otherwise this dialog's "needs Google?" check reads stale
                        // Gmail/Calendar state and launches the real Google sign-in during the
                        // Contacts stage, and its wording keeps mentioning Gmail/Calendar on a
                        // later, unrelated retry too.
                        val needsGoogle = state.importStage == 1
                        val title = when (state.importStage) {
                            0 -> listOfNotNull("Contacts".takeIf { state.srcContacts })
                            1 -> listOfNotNull("Gmail".takeIf { state.srcGmail }, "Calendar".takeIf { state.srcCalendar })
                            2 -> listOfNotNull("Messages".takeIf { state.srcMessages })
                            else -> emptyList()
                        }.joinToString(" & ").ifEmpty { "Data" }
                        Box(modifier = Modifier.fillMaxSize().background(Color(0x590F2436)), contentAlignment = Alignment.Center) {
                            OsPermissionDialog(
                                title = title,
                                onDeny = viewModel::denyPerm,
                                onAllow = {
                                    if (needsGoogle) {
                                        // Dismiss first — otherwise this dialog stays tappable while the
                                        // system account picker loads, and each extra tap launches another one.
                                        viewModel.dismissOsPrompt()
                                        try {
                                            val intent = com.wi.app.auth.GoogleAuthManager.getSignInIntent(context)
                                            googleLauncher.launch(intent)
                                        } catch (_: Exception) {
                                            viewModel.allowPerm()
                                        }
                                    } else if (state.importStage == 0) {
                                        // Contacts stage — fire the real system permission request
                                        // instead of just flipping app state.
                                        viewModel.dismissOsPrompt()
                                        contactsPermissionLauncher.launch(android.Manifest.permission.READ_CONTACTS)
                                    } else {
                                        viewModel.allowPerm()
                                    }
                                }
                            )
                        }
                    }
                }

                AnimatedVisibility(
                    visible = chatState.showNewChat,
                    enter = fadeIn() + slideInVertically(initialOffsetY = { it }),
                    exit = fadeOut() + slideOutVertically(targetOffsetY = { it }),
                    modifier = Modifier.fillMaxSize(),
                ) {
                    SheetScrim(onDismiss = chatViewModel::closeNewChat) {
                        NewChatSheet(
                            query = chatState.newChatQuery,
                            onQueryChange = chatViewModel::onNewChatQueryChange,
                            wiUsers = chatState.wiUsers,
                            onPick = chatViewModel::startChatWithContact,
                            onClose = chatViewModel::closeNewChat,
                        )
                    }
                }

                val invite = chatState.pendingInvite
                AnimatedVisibility(
                    visible = invite != null,
                    enter = fadeIn() + slideInVertically(initialOffsetY = { it }),
                    exit = fadeOut() + slideOutVertically(targetOffsetY = { it }),
                    modifier = Modifier.fillMaxSize(),
                ) {
                    if (invite != null) {
                        SheetScrim(onDismiss = chatViewModel::dismissPendingInvite) {
                            com.wi.app.ui.chat.InviteOptionsSheet(
                                invite = invite,
                                onCopyLink = chatViewModel::copyInviteLink,
                                onSendSms = chatViewModel::sendInviteViaSms,
                                onSendWhatsApp = chatViewModel::sendInviteViaWhatsApp,
                                onClose = chatViewModel::dismissPendingInvite,
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun SheetScrim(onDismiss: () -> Unit, content: @Composable () -> Unit) {
    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(Color(0x730F2436))
                .clickable(onClick = onDismiss),
        )
        Box(modifier = Modifier.align(Alignment.BottomCenter)) {
            content()
        }
    }
}
