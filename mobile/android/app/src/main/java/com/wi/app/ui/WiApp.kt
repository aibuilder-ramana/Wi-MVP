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
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.wi.app.state.Screen
import com.wi.app.state.WiViewModel
import com.wi.app.ui.screens.BriefGallery
import com.wi.app.ui.screens.BriefMenu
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
 * dialog) on top, matching the mockup's stacked-overlay structure.
 */
@Composable
fun WiApp(viewModel: WiViewModel) {
    val state by viewModel.state.collectAsStateWithLifecycle()

    Box(modifier = Modifier.fillMaxSize()) {
        when (state.screen) {
            Screen.SPLASH -> SplashScreen(splashFrozen = state.splashFrozen, onTap = viewModel::goToPhone)
            Screen.PHONE -> PhoneScreen(onNext = viewModel::goToOtp)
            Screen.OTP -> OtpScreen(
                filled = state.filled,
                smsIn = state.smsIn,
                onBack = viewModel::backToPhone,
                onResend = viewModel::resend,
            )
            Screen.MEET -> MeetScreen(name = state.name, onNameChange = viewModel::setName, onNext = viewModel::goToPrivacy)
            Screen.PRIVACY -> PrivacyScreen(name = state.name.trim().ifEmpty { "there" }, onNext = viewModel::goToHome)
            Screen.HOME -> {
                HomeScreen(
                    state = state,
                    onPickAssistant = viewModel::pickAssistant,
                    onPickChats = viewModel::pickChats,
                    onOpenImport = viewModel::openImport,
                    onSparkleClick = viewModel::sparkleClick,
                )

                if (state.briefMenu) {
                    Box(modifier = Modifier.fillMaxSize().clickable(onClick = viewModel::closeMenus))
                    Box(
                        modifier = Modifier
                            .align(Alignment.BottomCenter)
                            .padding(horizontal = 22.dp)
                            .padding(bottom = 190.dp)
                            .fillMaxWidth(),
                    ) {
                        BriefMenu(
                            customBriefs = state.customBriefs,
                            onRunCustom = viewModel::sendCustom,
                            onRunDay = viewModel::runDay,
                            onRunRecap = viewModel::runRecap,
                            onRunTravel = viewModel::runTravel,
                            onRunSpending = viewModel::runSpending,
                            onOpenGallery = viewModel::openGallery,
                        )
                    }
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
                            progress = state.progress,
                            impPhase = state.impPhase,
                            grantedMessages = state.grantedMessages,
                            grantedContacts = state.grantedContacts,
                            onToggleMessages = viewModel::toggleMsgSource,
                            onToggleContacts = viewModel::toggleConSource,
                            onStartImport = viewModel::startImport,
                            onDone = viewModel::closeImport,
                        )
                    }

                    if (state.osPrompt) {
                        val title = listOfNotNull(
                            "Messages".takeIf { state.srcMessages },
                            "Contacts".takeIf { state.srcContacts },
                        ).joinToString(" & ").ifEmpty { "Data" }
                        Box(modifier = Modifier.fillMaxSize().background(Color(0x590F2436)), contentAlignment = Alignment.Center) {
                            OsPermissionDialog(title = title, onDeny = viewModel::denyPerm, onAllow = viewModel::allowPerm)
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
