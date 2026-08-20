package com.wi.app.ui.chat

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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Group
import androidx.compose.material.icons.filled.PersonAdd
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.data.remote.ApprovalDto
import com.wi.app.data.remote.ThreadDto
import com.wi.app.state.ChatUiState
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkFaintest
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiPurpleAccentLight

/** The real Chats tab: pending approval requests + the user's threads. */
@Composable
fun ChatListTab(
    chatState: ChatUiState,
    onOpenThread: (Long) -> Unit,
    onOpenInfo: (Long) -> Unit,
    onStartDirect: (String) -> Unit,
    onOpenNewGroup: () -> Unit,
    onOpenVibe: () -> Unit,
    onDecideApproval: (threadId: Long, approve: Boolean) -> Unit,
) {
    var directDialog by remember { mutableStateOf(false) }
    var phoneInput by remember { mutableStateOf("") }

    LazyColumn(modifier = Modifier.padding(horizontal = 22.dp, vertical = 18.dp)) {
        if (chatState.approvals.isNotEmpty()) {
            item {
                Text("PENDING REQUESTS", color = WiInkFaintest, fontWeight = FontWeight.Bold, fontSize = 12.sp, letterSpacing = 1.sp)
                Spacer(Modifier.height(8.dp))
            }
            items(chatState.approvals) { a ->
                ApprovalRequestCard(a, onDecide = { approve -> onDecideApproval(a.threadId, approve) })
                Spacer(Modifier.height(12.dp))
            }
            item { Spacer(Modifier.height(8.dp)) }
        }
        item {
            Text("BREWING", color = WiInkFaintest, fontWeight = FontWeight.Bold, fontSize = 12.sp, letterSpacing = 1.sp)
            Spacer(Modifier.height(12.dp))
        }
        if (chatState.threads.isEmpty()) {
            item {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(20.dp))
                        .background(Color.White)
                        .padding(22.dp),
                ) {
                    Text("No chats yet. Start a direct chat, create a group, or let a vibe find people for you.", color = WiInkFaint, fontSize = 14.sp, lineHeight = 20.sp)
                }
                Spacer(Modifier.height(16.dp))
            }
        } else {
            items(chatState.threads) { t ->
                ThreadListCard(
                    thread = t,
                    onClick = { onOpenThread(t.id) },
                    onInfo = { onOpenInfo(t.id) },
                )
                Spacer(Modifier.height(14.dp))
            }
        }
        item {
            StartChatRow(
                onDirect = { directDialog = true },
                onGroup = onOpenNewGroup,
                onVibe = onOpenVibe,
            )
            Spacer(Modifier.height(16.dp))
        }
    }

    if (directDialog) {
        AlertDialog(
            onDismissRequest = { directDialog = false },
            title = { Text("Start a direct chat") },
            text = {
                Column {
                    Text("Phone number of the person (e.g. +910000000002).", color = WiInkFaint, fontSize = 13.sp)
                    Spacer(Modifier.height(10.dp))
                    OutlinedTextField(
                        value = phoneInput,
                        onValueChange = { phoneInput = it },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            },
            confirmButton = {
                TextButton(
                    enabled = phoneInput.isNotBlank(),
                    onClick = {
                        onStartDirect(phoneInput.trim())
                        phoneInput = ""
                        directDialog = false
                    },
                ) { Text("Start", color = WiPrimaryButtonBg) }
            },
            dismissButton = {
                TextButton(onClick = { directDialog = false }) { Text("Cancel", color = WiInkFaint) }
            },
        )
    }
}

@Composable
private fun ApprovalRequestCard(request: ApprovalDto, onDecide: (approve: Boolean) -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(Color(0xFFF6F3FB))
            .padding(16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .size(42.dp)
                .clip(CircleShape)
                .background(Color(avatarColor(request.requesterName ?: "?"))),
            contentAlignment = Alignment.Center,
        ) {
            Text(initials(request.requesterName ?: "?"), color = Color.White, fontWeight = FontWeight.Bold, fontSize = 15.sp)
        }
        Spacer(Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(request.threadTitle ?: "Chat request", color = WiInk, fontWeight = FontWeight.Bold, fontSize = 15.sp)
            Text("${request.requesterName ?: "Someone"} wants you in this group", color = WiInkFaint, fontSize = 13.sp)
        }
        Row {
            Box(
                modifier = Modifier
                    .size(38.dp)
                    .clip(CircleShape)
                    .background(WiGreenAccent)
                    .clickable { onDecide(true) },
                contentAlignment = Alignment.Center,
            ) { Icon(Icons.Filled.Check, contentDescription = "Approve", tint = Color.White, modifier = Modifier.size(20.dp)) }
            Spacer(Modifier.width(8.dp))
            Box(
                modifier = Modifier
                    .size(38.dp)
                    .clip(CircleShape)
                    .background(Color(0xFFE8E3ED))
                    .clickable { onDecide(false) },
                contentAlignment = Alignment.Center,
            ) { Icon(Icons.Filled.Close, contentDescription = "Decline", tint = WiInkFaint, modifier = Modifier.size(20.dp)) }
        }
    }
}

@Composable
private fun ThreadListCard(thread: ThreadDto, onClick: () -> Unit, onInfo: () -> Unit) {
    val name = thread.title ?: "Direct chat"
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(Color.White)
            .clickable(onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Avatar(seed = name, size = 46)
        Spacer(Modifier.width(13.dp))
        Column(modifier = Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    name,
                    color = WiInk,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    maxLines = 1,
                    modifier = Modifier.weight(1f, fill = false),
                )
            }
            Spacer(Modifier.height(4.dp))
            val preview = thread.lastMessageBody ?: "No messages yet"
            Text(
                if (preview.startsWith("You:")) preview else "${thread.lastMessageSenderName ?: ""}: $preview".removePrefix(": "),
                color = WiInkFaint,
                fontSize = 13.sp,
                maxLines = 1,
            )
        }
        Spacer(Modifier.width(8.dp))
        Column(horizontalAlignment = Alignment.End) {
            Text(relativeTime(thread.lastMessageAt), color = WiInkFaintest, fontSize = 12.sp)
            Spacer(Modifier.height(8.dp))
            Row(modifier = Modifier.clickable(onClick = onInfo), verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Filled.Group, contentDescription = "Info", tint = WiInkFaintest, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(3.dp))
                Text("${thread.acceptedMembers}", color = WiInkFaintest, fontSize = 12.sp)
            }
        }
    }
}

@Composable
fun Avatar(seed: String, size: Int = 40, border: Boolean = false) {
    Box(
        modifier = Modifier
            .size(size.dp)
            .clip(CircleShape)
            .background(Color(avatarColor(seed)))
            .then(if (border) Modifier.border(2.dp, Color.White, CircleShape) else Modifier),
        contentAlignment = Alignment.Center,
    ) {
        Text(initials(seed), color = Color.White, fontWeight = FontWeight.Bold, fontSize = (size * 0.38f).sp)
    }
}

@Composable
private fun StartChatRow(onDirect: () -> Unit, onGroup: () -> Unit, onVibe: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(Color(0xFFF6F3FB))
            .padding(14.dp),
        horizontalArrangement = Arrangement.SpaceEvenly,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        StartPill(icon = { Icon(Icons.Filled.PersonAdd, null, tint = WiPurpleAccentLight, modifier = Modifier.size(20.dp)) }, label = "Direct", onClick = onDirect)
        StartPill(icon = { Icon(Icons.Filled.Group, null, tint = Color(0xFF2D6FDB), modifier = Modifier.size(20.dp)) }, label = "Group", onClick = onGroup)
        StartPill(icon = { Icon(Icons.Filled.AutoAwesome, null, tint = Color(0xFF8A4FD6), modifier = Modifier.size(20.dp)) }, label = "Vibe", onClick = onVibe)
    }
}

@Composable
private fun StartPill(icon: @Composable () -> Unit, label: String, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .clip(RoundedCornerShape(50))
            .background(Color.White)
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        icon()
        Spacer(Modifier.width(7.dp))
        Text(label, color = WiInk, fontWeight = FontWeight.SemiBold, fontSize = 14.sp, style = MaterialTheme.typography.bodyMedium)
    }
}