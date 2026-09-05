package com.wi.app.ui.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Send
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.data.remote.MessageDto
import com.wi.app.state.ThreadDetail
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkFaintest
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiScreenBg

/** WhatsApp-style thread screen: header, bubble list, input bar. */
@Composable
fun ChatScreen(
    detail: ThreadDetail?,
    myUserId: Long?,
    sending: Boolean,
    onBack: () -> Unit,
    onOpenInfo: () -> Unit,
    onSend: (String) -> Unit,
    onLoadMore: () -> Unit = {},
    error: String?,
    loading: Boolean = false,
) {
    var draft by remember { mutableStateOf("") }
    val listState = rememberLazyListState()
    val messages = detail?.messages?.sortedBy { it.sentAt }?.distinctBy { it.id } ?: emptyList()

    // Keyed on the newest message's id, not messages.size — prepending older history (loading
    // more, on scroll-up) also grows the list, but must never yank the view back down to the
    // bottom the way a genuinely new incoming/sent message should.
    LaunchedEffect(messages.lastOrNull()?.id) {
        if (messages.isNotEmpty()) listState.animateScrollToItem(messages.size - 1)
    }

    // Ask for older history once the user scrolls near the top of what's loaded.
    LaunchedEffect(listState, detail?.thread?.id) {
        androidx.compose.runtime.snapshotFlow { listState.firstVisibleItemIndex }
            .collect { firstVisible ->
                if (firstVisible <= 2 && detail?.hasMoreOlder == true && !detail.loadingOlder) {
                    onLoadMore()
                }
            }
    }

    Column(modifier = Modifier.fillMaxSize().background(WiScreenBg).imePadding()) {
        ChatHeader(detail = detail, myUserId = myUserId, onBack = onBack, onOpenInfo = onOpenInfo)

        when {
            loading && messages.isEmpty() -> {
                Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        androidx.compose.material3.CircularProgressIndicator(modifier = Modifier.size(28.dp), color = WiPrimaryButtonBg)
                        Spacer(Modifier.height(8.dp))
                        Text("Loading messages…", color = WiInkFaint, fontSize = 13.sp)
                    }
                }
            }
            detail != null && messages.isEmpty() -> {
                Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                    Text(
                        if (detail.thread.kind == "VIBE" || detail.thread.kind == "GROUP") "Say hi to the group" else "Say hi — start the conversation",
                        color = WiInkFaint,
                        fontSize = 15.sp,
                    )
                }
            }
            else -> {
                LazyColumn(
                    state = listState,
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 18.dp, vertical = 14.dp),
                    verticalArrangement = Arrangement.spacedBy(2.dp),
                ) {
                    if (detail?.loadingOlder == true) {
                        item(key = "loading-older") {
                            Box(modifier = Modifier.fillMaxWidth().padding(vertical = 10.dp), contentAlignment = Alignment.Center) {
                                androidx.compose.material3.CircularProgressIndicator(modifier = Modifier.size(20.dp), color = WiPrimaryButtonBg, strokeWidth = 2.dp)
                            }
                        }
                    }
                    items(messages.size, key = { messages[it].id }) { idx ->
                        val msg = messages[idx]
                        val prev = messages.getOrNull(idx - 1)
                        val showName = ! (msg.senderId == myUserId) && (prev == null || prev.senderId != msg.senderId)
                        val senderName = if (showName) detail?.members?.firstOrNull { it.userId == msg.senderId }?.displayName else null
                        MessageBubble(msg, mine = msg.senderId == myUserId, senderName = senderName, showName = showName)
                    }
                }
            }
        }

        error?.let {
            Text(
                it,
                color = Color(0xFFB3261E),
                fontSize = 12.sp,
                modifier = Modifier.padding(horizontal = 20.dp, vertical = 4.dp),
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }

        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 8.dp)
                .clip(RoundedCornerShape(28.dp))
                .background(Color.White)
                .padding(start = 16.dp, end = 6.dp, top = 4.dp, bottom = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            OutlinedTextField(
                value = draft,
                onValueChange = { draft = it },
                placeholder = { Text("Message", color = WiInkFaintest) },
                modifier = Modifier.weight(1f),
                maxLines = 4,
                shape = RoundedCornerShape(24.dp),
            )
            Spacer(Modifier.width(8.dp))
            Box(
                modifier = Modifier
                    .size(44.dp)
                    .clip(CircleShape)
                    .background(WiPrimaryButtonBg.copy(alpha = if (draft.isBlank() || sending) 0.5f else 1f))
                    .clickable(enabled = draft.isNotBlank() && !sending) {
                        onSend(draft.trim())
                        draft = ""
                    },
                contentAlignment = Alignment.Center,
            ) {
                Icon(Icons.Filled.Send, contentDescription = "Send", tint = Color.White, modifier = Modifier.size(20.dp))
            }
        }
    }
}

@Composable
private fun ChatHeader(detail: ThreadDetail?, myUserId: Long?, onBack: () -> Unit, onOpenInfo: () -> Unit) {
    val name = chatTitle(detail, myUserId)
    // Direct chats show the other person's last-seen; groups show a member count instead.
    val subtitle = when {
        detail == null -> "…"
        detail.thread.kind == "SELF" -> "Notes to self"
        detail.thread.kind == "DIRECT" -> {
            val other = detail.members.firstOrNull { it.userId != myUserId }
            if (other != null) lastSeenLabel(other.lastActiveAt) else null
        }
        else -> "${detail.thread.acceptedMembers} members"
    }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .background(Color.White)
            .padding(horizontal = 12.dp, vertical = 16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .size(40.dp)
                .clip(CircleShape)
                .background(WiScreenBg)
                .clickable(onClick = onBack),
            contentAlignment = Alignment.Center,
        ) {
            Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = WiInk, modifier = Modifier.size(20.dp))
        }
        Spacer(Modifier.width(10.dp))
        Avatar(seed = name, size = 44)
        Spacer(Modifier.width(14.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(name, color = WiInk, fontWeight = FontWeight.Bold, fontSize = 18.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (subtitle != null) {
                Text(subtitle, color = WiInkFaint, fontSize = 14.sp)
            }
        }
        // Direct/self chats have nothing to manage here (it's just the two of you, or just
        // you) — the info icon only earns its place for groups, where there's a roster to
        // view/edit.
        if (detail?.thread?.kind != "DIRECT" && detail?.thread?.kind != "SELF") {
            IconButton(onClick = onOpenInfo) {
                Icon(Icons.Filled.Info, contentDescription = "Info", tint = WiInkFaint)
            }
        }
    }
}

fun chatTitle(detail: ThreadDetail?, myUserId: Long?) = when {
    detail == null -> "Chat"
    detail.thread.kind == "SELF" -> "You"
    !detail.thread.title.isNullOrBlank() -> detail.thread.title.orEmpty()
    else -> detail.members.firstOrNull { it.userId != myUserId && it.status == "ACCEPTED" }?.displayName
        ?: detail.members.firstOrNull { it.userId != myUserId }?.displayName
        // Members haven't loaded yet (e.g. right when the screen opens, before the async fetch
        // resolves) — the thread itself already carries the other member's name, seeded
        // synchronously from the chat list, so use that instead of a generic placeholder.
        ?: detail.thread.otherMemberName
        ?: "Direct chat"
}

@Composable
private fun MessageBubble(msg: MessageDto, mine: Boolean, senderName: String? = null, showName: Boolean = true) {
    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = if (mine) Arrangement.End else Arrangement.Start) {
        Column(horizontalAlignment = if (mine) Alignment.End else Alignment.Start) {
            if (showName && !mine && senderName != null) {
                Text(senderName, color = WiGreenAccent, fontWeight = FontWeight.SemiBold, fontSize = 12.sp, modifier = Modifier.padding(start = 4.dp, bottom = 2.dp))
            }
            Box(
                modifier = Modifier
                    .widthIn(max = 280.dp)
                    .clip(
                        RoundedCornerShape(
                            topStart = 20.dp,
                            topEnd = 20.dp,
                            bottomStart = if (mine) 20.dp else 6.dp,
                            bottomEnd = if (mine) 6.dp else 20.dp,
                        ),
                    )
                    .background(if (mine) WiPrimaryButtonBg else Color.White)
                    .padding(horizontal = 16.dp, vertical = 10.dp),
            ) {
                Text(msg.body, color = WiInk, fontSize = 16.sp, lineHeight = 22.sp)
            }
            Spacer(Modifier.height(3.dp))
            Text(friendlyTime(msg.sentAt), color = WiInkFaintest, fontSize = 11.sp)
        }
    }
}