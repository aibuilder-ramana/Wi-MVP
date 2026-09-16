package com.wi.app.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Chat
import androidx.compose.material.icons.filled.Contacts
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.state.ImportStep
import com.wi.app.ui.components.PrimaryButton
import com.wi.app.ui.theme.WiBlueAccent
import com.wi.app.ui.theme.WiBlueChip
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiGreenChip
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkMuted
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiRedAccent
import com.wi.app.ui.theme.WiScreenBg

/** The "Personalize Wi" import bottom sheet — sources → (simulated) permission → progress → done. */
@Composable
fun ImportSheet(
    step: ImportStep,
    srcMessages: Boolean,
    srcContacts: Boolean,
    progress: Int,
    impPhase: String,
    grantedMessages: Boolean,
    grantedContacts: Boolean,
    onToggleMessages: () -> Unit,
    onToggleContacts: () -> Unit,
    onDone: () -> Unit,
    srcGmail: Boolean = false,
    srcCalendar: Boolean = false,
    grantedGmail: Boolean = false,
    grantedCalendar: Boolean = false,
    onToggleGmail: () -> Unit = {},
    onToggleCalendar: () -> Unit = {},
    name: String = "",
    onSaveName: (String) -> Unit = {},
    cloudLlm: String = "ANTHROPIC",
    byokDraft: String = "",
    byokConfigured: Boolean = false,
    byokVerified: Boolean = false,
    byokVerifying: Boolean = false,
    byokStatus: String? = null,
    onCloudLlmChange: (String) -> Unit = {},
    onByokDraftChange: (String) -> Unit = {},
    onVerifyByok: () -> Unit = {},
    onRemoveByok: () -> Unit = {},
    impError: String? = null,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(topStart = 30.dp, topEnd = 30.dp))
            .background(WiScreenBg)
            .verticalScroll(rememberScrollState())
            .padding(24.dp, 14.dp, 24.dp, 30.dp),
    ) {
        Box(
            modifier = Modifier
                .align(Alignment.CenterHorizontally)
                .padding(bottom = 18.dp)
                .clip(RoundedCornerShape(3.dp))
                .background(Color(0x2E0F2436)),
        ) { Box(modifier = Modifier.size(44.dp, 5.dp)) }

        when (step) {
            ImportStep.SOURCES -> SourcesStep(
                srcMessages, srcContacts, srcGmail, srcCalendar,
                onToggleMessages, onToggleContacts, onToggleGmail, onToggleCalendar,
                name, onSaveName, cloudLlm, byokDraft, byokConfigured,
                byokVerified, byokVerifying, byokStatus, onCloudLlmChange,
                onByokDraftChange, onVerifyByok, onRemoveByok,
            )
            ImportStep.IMPORTING -> ImportingStep(progress, impPhase)
            ImportStep.DONE -> DoneStep(grantedMessages, grantedContacts, grantedGmail, grantedCalendar, onDone, impError)
        }
    }
}

@Composable
private fun SourcesStep(
    srcMessages: Boolean,
    srcContacts: Boolean,
    srcGmail: Boolean,
    srcCalendar: Boolean,
    onToggleMessages: () -> Unit,
    onToggleContacts: () -> Unit,
    onToggleGmail: () -> Unit,
    onToggleCalendar: () -> Unit,
    name: String,
    onSaveName: (String) -> Unit,
    cloudLlm: String,
    byokDraft: String,
    byokConfigured: Boolean,
    byokVerified: Boolean,
    byokVerifying: Boolean,
    byokStatus: String?,
    onCloudLlmChange: (String) -> Unit,
    onByokDraftChange: (String) -> Unit,
    onVerifyByok: () -> Unit,
    onRemoveByok: () -> Unit,
) {
    Text("Personalize Wi", fontWeight = FontWeight.ExtraBold, fontSize = 24.sp, color = WiInk)
    Spacer(Modifier.height(8.dp))
    Text(
        "Turn on what you want Wi to use. Everything stays on your device — flip a switch and it starts right away.",
        color = WiInkMuted,
        fontSize = 15.sp,
        lineHeight = 21.sp,
    )
    Spacer(Modifier.height(20.dp))
    NameRow(name = name, onSave = onSaveName)
    Spacer(Modifier.height(16.dp))
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        SourceRow("Messages", "Sort noise from what matters", Icons.Filled.Chat, WiBlueChip, WiBlueAccent, srcMessages, onToggleMessages)
        SourceRow("Contacts", "Know who's who in your circle", Icons.Filled.Contacts, WiGreenChip, WiGreenAccent, srcContacts, onToggleContacts)
        SourceRow("Gmail", "Understand your emails", Icons.Filled.Chat, WiBlueChip, WiBlueAccent, srcGmail, onToggleGmail)
        SourceRow("Calendar", "Know your schedule", Icons.Filled.CalendarMonth, WiGreenChip, WiGreenAccent, srcCalendar, onToggleCalendar)
    }
    Spacer(Modifier.height(24.dp))
    ByokSettings(
        cloudLlm = cloudLlm,
        keyDraft = byokDraft,
        configured = byokConfigured,
        verified = byokVerified,
        verifying = byokVerifying,
        status = byokStatus,
        onProviderChange = onCloudLlmChange,
        onKeyChange = onByokDraftChange,
        onVerify = onVerifyByok,
        onRemove = onRemoveByok,
    )
}

@Composable
private fun ByokSettings(
    cloudLlm: String,
    keyDraft: String,
    configured: Boolean,
    verified: Boolean,
    verifying: Boolean,
    status: String?,
    onProviderChange: (String) -> Unit,
    onKeyChange: (String) -> Unit,
    onVerify: () -> Unit,
    onRemove: () -> Unit,
) {
    Text("Cloud AI (BYOK)", fontWeight = FontWeight.ExtraBold, fontSize = 19.sp, color = WiInk)
    Spacer(Modifier.height(5.dp))
    Text(
        "Use your own verified cloud key. If that provider fails, Wi automatically uses your hosted AI.",
        color = WiInkMuted,
        fontSize = 14.sp,
        lineHeight = 19.sp,
    )
    Spacer(Modifier.height(12.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        listOf("ANTHROPIC", "OPENAI").forEach { provider ->
            val selected = cloudLlm == provider
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(18.dp))
                    .background(if (selected) WiPrimaryButtonBg else Color.White)
                    .border(1.dp, if (selected) WiPrimaryButtonBg else Color(0x330F2436), RoundedCornerShape(18.dp))
                    .clickable(enabled = !verifying) { onProviderChange(provider) }
                    .padding(horizontal = 15.dp, vertical = 9.dp),
            ) {
                Text(
                    if (provider == "ANTHROPIC") "Anthropic" else "OpenAI",
                    color = if (selected) Color.White else WiInk,
                    fontWeight = FontWeight.Bold,
                    fontSize = 13.sp,
                )
            }
        }
    }
    Spacer(Modifier.height(12.dp))
    OutlinedTextField(
        value = keyDraft,
        onValueChange = onKeyChange,
        label = { Text(if (configured && verified) "Replace verified API key" else "API key") },
        placeholder = { Text(if (configured && verified) "Verified key is stored securely" else "Paste your key") },
        singleLine = true,
        enabled = !verifying,
        visualTransformation = PasswordVisualTransformation(),
        modifier = Modifier.fillMaxWidth(),
        trailingIcon = {
            if (verified && keyDraft.isEmpty()) {
                Icon(
                    Icons.Filled.Check,
                    contentDescription = "API key verified",
                    tint = WiGreenAccent,
                    modifier = Modifier.size(28.dp),
                )
            }
        },
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
        keyboardActions = KeyboardActions(onDone = { if (keyDraft.isNotBlank()) onVerify() }),
    )
    Spacer(Modifier.height(10.dp))
    PrimaryButton(
        text = if (verifying) "Verifying…" else "Verify key",
        onClick = onVerify,
        enabled = keyDraft.isNotBlank() && !verifying,
        modifier = Modifier.fillMaxWidth(),
    )
    if (configured) {
        TextButton(onClick = onRemove, enabled = !verifying) {
            Text("Remove BYOK")
        }
    }
    val currentStatus: String? = status ?: when {
        verified -> null
        configured -> "Key is stored but not verified"
        else -> "No BYOK configured — Wi hosted AI is active"
    }
    if (currentStatus != null) {
        Text(
            currentStatus,
            color = if (verified) WiGreenAccent else WiInkMuted,
            fontSize = 13.sp,
            modifier = Modifier.padding(top = 4.dp),
        )
    }
}

/** Editing this is the one place a name change happens — the backend stores it once on the
 *  User row, so it's what every other person already sees you as in their chats too, no separate
 *  per-chat update needed. */
@Composable
private fun NameRow(name: String, onSave: (String) -> Unit) {
    var draft by remember(name) { mutableStateOf(name) }
    val dirty = draft.trim().isNotEmpty() && draft.trim() != name
    Row(verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(
            value = draft,
            onValueChange = { draft = it },
            label = { Text("Your name") },
            singleLine = true,
            modifier = Modifier.weight(1f),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { if (dirty) onSave(draft.trim()) }),
        )
        if (dirty) {
            Spacer(Modifier.width(10.dp))
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(50))
                    .background(WiPrimaryButtonBg)
                    .clickable { onSave(draft.trim()) }
                    .padding(horizontal = 16.dp, vertical = 14.dp),
            ) {
                Text("Save", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 13.sp)
            }
        }
    }
}

@Composable
private fun SourceRow(
    title: String,
    subtitle: String,
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    iconBg: Color,
    iconTint: Color,
    checked: Boolean,
    onToggle: () -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(Color.White)
            .border(2.dp, if (checked) WiPrimaryButtonBg else Color(0x1F0F2436), RoundedCornerShape(20.dp))
            .clickable(onClick = onToggle)
            .padding(18.dp, 16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(modifier = Modifier.size(44.dp).clip(RoundedCornerShape(13.dp)).background(iconBg), contentAlignment = Alignment.Center) {
            Icon(icon, contentDescription = null, tint = iconTint, modifier = Modifier.size(22.dp))
        }
        Spacer(Modifier.width(14.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(title, fontWeight = FontWeight.Bold, fontSize = 16.sp, color = WiInk)
            Text(subtitle, fontSize = 13.sp, color = WiInkMuted)
        }
        Switch(
            checked = checked,
            onCheckedChange = { onToggle() },
            colors = SwitchDefaults.colors(checkedTrackColor = WiPrimaryButtonBg, checkedThumbColor = Color.White),
        )
    }
}

@Composable
private fun ImportingStep(progress: Int, impPhase: String) {
    Column(modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        CircularProgressIndicator(modifier = Modifier.size(64.dp), strokeWidth = 5.dp, color = WiPrimaryButtonBg)
        Spacer(Modifier.height(22.dp))
        Text("Importing on your device…", fontWeight = FontWeight.ExtraBold, fontSize = 22.sp, color = WiInk)
        Spacer(Modifier.height(8.dp))
        Text("$impPhase…", color = WiInkMuted, fontSize = 14.sp)
        Spacer(Modifier.height(20.dp))
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(8.dp)
                .clip(RoundedCornerShape(5.dp))
                .background(Color(0xFFE2E1D6)),
        ) {
            Box(
                modifier = Modifier
                    .fillMaxWidth(progress / 100f)
                    .height(8.dp)
                    .clip(RoundedCornerShape(5.dp))
                    .background(WiPrimaryButtonBg),
            )
        }
    }
}

@Composable
private fun DoneStep(
    grantedMessages: Boolean,
    grantedContacts: Boolean,
    grantedGmail: Boolean = false,
    grantedCalendar: Boolean = false,
    onDone: () -> Unit,
    impError: String? = null,
) {
    val summary = listOfNotNull(
        "Messages".takeIf { grantedMessages },
        "Contacts".takeIf { grantedContacts },
        "Gmail".takeIf { grantedGmail },
        "Calendar".takeIf { grantedCalendar },
    ).joinToString(" & ").ifEmpty { "Nothing" }

    Column(modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            modifier = Modifier.size(66.dp).clip(CircleShape).background(WiPrimaryButtonBg),
            contentAlignment = Alignment.Center,
        ) {
            Icon(Icons.Filled.Check, contentDescription = null, tint = Color.White, modifier = Modifier.size(34.dp))
        }
        Spacer(Modifier.height(20.dp))
        Text("You're all set", fontWeight = FontWeight.ExtraBold, fontSize = 24.sp, color = WiInk)
        Spacer(Modifier.height(8.dp))
        Text(
            "$summary imported. Wi now understands your world — and it never left your phone.",
            color = WiInkMuted,
            fontSize = 15.sp,
            textAlign = TextAlign.Center,
        )
        if (impError != null) {
            Spacer(Modifier.height(14.dp))
            Text(impError, color = WiRedAccent, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center)
        }
        Spacer(Modifier.height(24.dp))
        PrimaryButton(text = "Done", onClick = onDone, modifier = Modifier.fillMaxWidth())
    }
}

/** A Compose dialog styled like an iOS system permission sheet — UI theater, not a real permission request (docs/screens.md §6e). */
@Composable
fun OsPermissionDialog(title: String, onDeny: () -> Unit, onAllow: () -> Unit) {
    Box(
        modifier = Modifier
            .width(270.dp)
            .clip(RoundedCornerShape(20.dp))
            .background(Color(0xF5F8F7F4)),
    ) {
        Column {
            Column(modifier = Modifier.padding(18.dp, 20.dp, 18.dp, 16.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Text("“Wi” Would Like to Access Your $title", fontWeight = FontWeight.Bold, fontSize = 16.sp, color = WiInk, textAlign = TextAlign.Center)
                Spacer(Modifier.height(6.dp))
                Text(
                    "Wi reads them on-device to sort noise from what matters and know who’s who. Nothing is uploaded.",
                    color = Color(0xFF3D4750),
                    fontSize = 13.sp,
                    lineHeight = 18.sp,
                    textAlign = TextAlign.Center,
                )
            }
            Row(modifier = Modifier.border(0.5.dp, Color(0x1F0F2436))) {
                Text(
                    "Don't Allow",
                    color = WiBlueAccent,
                    fontSize = 16.sp,
                    modifier = Modifier.weight(1f).clickable(onClick = onDeny).padding(13.dp),
                    textAlign = TextAlign.Center,
                )
                Box(modifier = Modifier.width(0.5.dp).background(Color(0x1F0F2436)))
                Text(
                    "Allow",
                    color = WiBlueAccent,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    modifier = Modifier.weight(1f).clickable(onClick = onAllow).padding(13.dp),
                    textAlign = TextAlign.Center,
                )
            }
        }
    }
}
