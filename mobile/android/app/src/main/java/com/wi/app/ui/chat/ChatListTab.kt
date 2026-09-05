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
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AddComment
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextFieldDefaults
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
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.data.remote.ApprovalDto
import com.wi.app.data.remote.ThreadDto
import com.wi.app.state.ChatUiState
import com.wi.app.ui.theme.WiBorder
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkFaintest

/** The real Chats tab: pending approval requests + the user's threads, grouped by kind. */
@Composable
fun ChatListTab(
    chatState: ChatUiState,
    onOpenThread: (Long) -> Unit,
    onOpenNewChat: () -> Unit,
    onDecideApproval: (threadId: Long, approve: Boolean) -> Unit,
) {
    var query by remember { mutableStateOf("") }
    val filtered = remember(chatState.threads, query) {
        val q = query.trim().lowercase()
        if (q.isEmpty()) chatState.threads
        else chatState.threads.filter { t ->
            // Match the same fallback text each card actually displays (Direct/GroupThreadCard),
            // so searching for what's on screen ("Direct chat", "Group chat") isn't a dead end.
            val displayName = if (t.kind == "SELF") "You" else t.title ?: t.otherMemberName ?: if (t.kind == "DIRECT") "Direct chat" else "Group chat"
            displayName.lowercase().contains(q) ||
                t.memberNames.any { name -> name.lowercase().contains(q) } ||
                (t.lastMessageBody ?: "").lowercase().contains(q)
        }
    }
    val directs = filtered.filter { it.kind == "DIRECT" || it.kind == "SELF" }
    val groups = filtered.filter { it.kind != "DIRECT" && it.kind != "SELF" }

    LazyColumn(modifier = Modifier.padding(horizontal = 22.dp, vertical = 18.dp)) {
        item {
            SearchAndNewChatRow(query = query, onQueryChange = { query = it }, onOpenNewChat = onOpenNewChat)
            Spacer(Modifier.height(18.dp))
        }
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
        if (chatState.threads.isEmpty()) {
            item {
                Text("DIRECT", color = WiInkFaintest, fontWeight = FontWeight.Bold, fontSize = 12.sp, letterSpacing = 1.sp)
                Spacer(Modifier.height(12.dp))
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(20.dp))
                        .background(Color.Transparent)
                        .padding(22.dp),
                ) {
                    Text("No chats yet. Tap the button above to start a conversation with someone from your contacts.", color = WiInkFaint, fontSize = 14.sp, lineHeight = 20.sp)
                }
                Spacer(Modifier.height(16.dp))
            }
        } else {
            if (directs.isNotEmpty()) {
                item {
                    Text("DIRECT", color = WiInkFaintest, fontWeight = FontWeight.Bold, fontSize = 12.sp, letterSpacing = 1.sp)
                    Spacer(Modifier.height(12.dp))
                }
                items(directs, key = { "d${it.id}" }) { t ->
                    ThreadListCard(thread = t, onClick = { onOpenThread(t.id) })
                    Spacer(Modifier.height(10.dp))
                }
            }
            if (groups.isNotEmpty()) {
                item {
                    Spacer(Modifier.height(if (directs.isNotEmpty()) 6.dp else 0.dp))
                    Text("BREWING", color = WiInkFaintest, fontWeight = FontWeight.Bold, fontSize = 12.sp, letterSpacing = 1.sp)
                    Spacer(Modifier.height(12.dp))
                }
                items(groups, key = { "g${it.id}" }) { t ->
                    GroupThreadCard(thread = t, onClick = { onOpenThread(t.id) })
                    Spacer(Modifier.height(10.dp))
                }
            }
        }
    }
}

@Composable
private fun SearchAndNewChatRow(query: String, onQueryChange: (String) -> Unit, onOpenNewChat: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Row(
            modifier = Modifier
                .weight(1f)
                .clip(RoundedCornerShape(50))
                .background(Color.White)
                .border(1.dp, WiBorder, RoundedCornerShape(50))
                .padding(horizontal = 16.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(Icons.Filled.Search, contentDescription = null, tint = WiInkFaintest, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(8.dp))
            OutlinedTextField(
                value = query,
                onValueChange = onQueryChange,
                placeholder = { Text("Search conversations", color = WiInkFaintest) },
                singleLine = true,
                colors = TextFieldDefaults.colors(
                    focusedContainerColor = Color.Transparent,
                    unfocusedContainerColor = Color.Transparent,
                    focusedIndicatorColor = Color.Transparent,
                    unfocusedIndicatorColor = Color.Transparent,
                ),
                modifier = Modifier.fillMaxWidth(),
            )
        }
        Spacer(Modifier.width(10.dp))
        Box(
            modifier = Modifier
                .size(44.dp)
                .clip(CircleShape)
                .background(WiGreenAccent)
                .clickable(onClick = onOpenNewChat),
            contentAlignment = Alignment.Center,
        ) { Icon(Icons.Filled.AddComment, contentDescription = "New chat", tint = Color.White, modifier = Modifier.size(22.dp)) }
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
private fun ThreadListCard(thread: ThreadDto, onClick: () -> Unit) {
    val name = if (thread.kind == "SELF") "You" else thread.title ?: thread.otherMemberName ?: "Direct chat"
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
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    name,
                    color = WiInk,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    maxLines = 1,
                    overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false),
                )
                Spacer(Modifier.width(8.dp))
                Text(relativeTime(thread.lastMessageAt), color = WiInkFaintest, fontSize = 12.sp)
            }
            val preview = thread.lastMessageBody
            if (!preview.isNullOrBlank()) {
                Spacer(Modifier.height(3.dp))
                Text(
                    if (preview.startsWith("You:")) preview else "${thread.lastMessageSenderName ?: ""}: $preview".removePrefix(": "),
                    color = WiInkFaint,
                    fontSize = 13.sp,
                    maxLines = 1,
                    overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                )
            }
        }
    }
}

/** Group/topic threads get the richer card — reply count, quoted last message, avatar stack of
 *  participants — since there's more going on than a 1:1 chat's simple name+preview line. */
@Composable
private fun GroupThreadCard(thread: ThreadDto, onClick: () -> Unit) {
    val name = thread.title ?: "Group chat"
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(Color.White)
            .clickable(onClick = onClick)
            .padding(horizontal = 18.dp, vertical = 16.dp),
    ) {
        val replies = if (thread.messageCount == 1L) "1 reply" else "${thread.messageCount} replies"
        Text(
            if (thread.lastMessageAt != null) "$replies · ${relativeTime(thread.lastMessageAt)}" else replies,
            color = WiInkFaintest,
            fontSize = 12.sp,
        )
        Spacer(Modifier.height(6.dp))
        Text(name, color = WiInk, fontWeight = FontWeight.Bold, fontSize = 17.sp, maxLines = 2)
        val preview = thread.lastMessageBody
        if (!preview.isNullOrBlank()) {
            Spacer(Modifier.height(4.dp))
            Text(
                if (preview.startsWith("You:")) preview else "${thread.lastMessageSenderName ?: ""}: $preview".removePrefix(": "),
                color = WiInkFaint,
                fontSize = 13.sp,
                maxLines = 1,
                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
            )
        }
        if (thread.memberNames.isNotEmpty()) {
            Spacer(Modifier.height(12.dp))
            AvatarStack(names = thread.memberNames)
        }
    }
}

/** Overlapping avatar row, mockup-style — caps at 4 shown plus a "+N" tail. */
@Composable
private fun AvatarStack(names: List<String>) {
    val shown = names.take(4)
    Row {
        shown.forEachIndexed { i, n ->
            Box(modifier = Modifier.padding(start = if (i == 0) 0.dp else (-10).dp)) {
                Avatar(seed = n, size = 28, border = true)
            }
        }
        if (names.size > shown.size) {
            Box(modifier = Modifier.padding(start = (-10).dp)) {
                Box(
                    modifier = Modifier
                        .size(28.dp)
                        .clip(CircleShape)
                        .background(Color(0xFFE8E3ED))
                        .border(2.dp, Color.White, CircleShape),
                    contentAlignment = Alignment.Center,
                ) {
                    Text("+${names.size - shown.size}", color = WiInkFaint, fontWeight = FontWeight.Bold, fontSize = 11.sp)
                }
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

