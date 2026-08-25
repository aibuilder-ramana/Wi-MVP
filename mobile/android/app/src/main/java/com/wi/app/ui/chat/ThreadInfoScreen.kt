package com.wi.app.ui.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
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
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.PersonRemove
import androidx.compose.material.icons.filled.Verified
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.activity.compose.BackHandler
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Color.Companion.White
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.data.local.Contact
import com.wi.app.data.remote.MemberDto
import com.wi.app.state.ThreadDetail
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiGreenDot
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiScreenBg

/** Group info: roster with statuses, admin can edit title/description and add/remove, delete group; non-admin can only withdraw (leave). */
@Composable
fun ThreadInfoScreen(
    detail: ThreadDetail?,
    myUserId: Long?,
    onBack: () -> Unit,
    onAddContact: (Contact) -> Unit,
    onRemoveMember: (Long) -> Unit,
    onLeave: () -> Unit,
    onDelete: () -> Unit = {},
    onUpdateTitle: (String) -> Unit = {},
    error: String?,
    notice: String?,
) {
    var query by remember { mutableStateOf("") }
    var editTitle by remember(detail?.thread?.title) { mutableStateOf(detail?.thread?.title.orEmpty()) }
    val me = detail?.members?.firstOrNull { it.userId == myUserId }
    val iCanAdd = me?.canAddMembers == true
    val groupName = detail?.thread?.title?.takeIf { it.isNotBlank() } ?: "Group"

    BackHandler(onBack = onBack)

    Column(modifier = Modifier.fillMaxSize().background(WiScreenBg)) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .background(White)
                .padding(horizontal = 8.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onBack) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = WiInk)
            }
            Text(groupName, color = WiInk, fontWeight = FontWeight.Bold, fontSize = 17.sp, maxLines = 1, modifier = Modifier.weight(1f))
            if (iCanAdd) {
                IconButton(onClick = { onUpdateTitle(editTitle.trim()) }) {
                    Icon(Icons.Filled.ChevronRight, contentDescription = "Edit", tint = WiGreenAccent)
                }
            }
        }

        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 22.dp, vertical = 18.dp),
        ) {
            item {
                // Title — visible for all, editable only by admin
                if (detail != null) {
                    if (iCanAdd) {
                        androidx.compose.material3.OutlinedTextField(
                            value = editTitle,
                            onValueChange = { editTitle = it },
                            label = { Text("Group name") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Spacer(Modifier.height(8.dp))
                        Row {
                            Spacer(Modifier.weight(1f))
                            androidx.compose.material3.TextButton(
                                onClick = { onUpdateTitle(editTitle.trim()) },
                                enabled = editTitle.trim().isNotEmpty() && editTitle.trim() != detail.thread.title,
                            ) { Text("Save") }
                        }
                        Spacer(Modifier.height(12.dp))
                    } else {
                        if (!detail.thread.title.isNullOrBlank()) {
                            Text(detail.thread.title.orEmpty(), color = WiInk, fontWeight = FontWeight.Bold, fontSize = 16.sp)
                            Spacer(Modifier.height(4.dp))
                        }
                    }
                }
                val total = detail?.members?.size ?: 0
                Text("$total members", color = WiInk, fontWeight = FontWeight.Bold, fontSize = 15.sp)
                Spacer(Modifier.height(4.dp))
                Text("Accepted join to chat; pending members show once they approve.", color = WiInkFaint, fontSize = 12.sp)
                Spacer(Modifier.height(8.dp))
                if (error != null || notice != null) {
                    Text(
                        notice ?: error.orEmpty(),
                        color = if (notice != null) WiGreenAccent else Color(0xFFB3261E),
                        fontSize = 13.sp,
                        maxLines = 3,
                    )
                    Spacer(Modifier.height(8.dp))
                }
                Spacer(Modifier.height(4.dp))
            }
            items(detail?.members.orEmpty()) { member ->
                MemberRow(member = member, isSelf = member.userId == myUserId, iCanAdd = iCanAdd, onRemove = { onRemoveMember(member.userId) })
                Spacer(Modifier.height(10.dp))
            }
            if (iCanAdd) {
                item {
                    Spacer(Modifier.height(8.dp))
                    Text("ADD MEMBERS", color = com.wi.app.ui.theme.WiInkFaintest, fontWeight = FontWeight.Bold, fontSize = 12.sp, letterSpacing = 1.sp)
                    Spacer(Modifier.height(4.dp))
                    Text("Tap a contact to add them. People not on Wi get an invitation they can accept when they sign up.", color = WiInkFaint, fontSize = 12.sp)
                    Spacer(Modifier.height(10.dp))
                    ContactPicker(
                        query = query,
                        onQueryChange = { query = it },
                        isSelected = { false },
                        onToggle = { c ->
                            onAddContact(c)
                            query = ""
                        },
                        listHeight = 260,
                    )
                }
            }
        }

        if (iCanAdd) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 22.dp, vertical = 16.dp)
                    .clip(RoundedCornerShape(20.dp))
                    .background(Color(0xFFB3261E))
                    .clickable(onClick = onDelete)
                    .padding(vertical = 18.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text("Delete group", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 16.sp)
            }
        } else {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 22.dp, vertical = 16.dp)
                    .clip(RoundedCornerShape(20.dp))
                    .background(White)
                    .clickable(onClick = onLeave)
                    .padding(vertical = 18.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text("Leave thread", color = Color(0xFFB3261E), fontWeight = FontWeight.Bold, fontSize = 16.sp)
            }
        }
    }
}

@Composable
private fun MemberRow(member: MemberDto, isSelf: Boolean, iCanAdd: Boolean, onRemove: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(White)
            .padding(horizontal = 14.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Avatar(seed = member.displayName, size = 40)
        Spacer(Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(member.displayName + if (isSelf) " (you)" else "", color = WiInk, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                if (member.canAddMembers) {
                    Spacer(Modifier.width(6.dp))
                    Icon(Icons.Filled.Verified, contentDescription = "Admin", tint = WiGreenAccent, modifier = Modifier.size(15.dp))
                }
            }
            Spacer(Modifier.height(2.dp))
            Text(
                when (member.status) {
                    "ACCEPTED" -> "on Wi · joined"
                    "PENDING_APPROVAL" -> "awaiting approval"
                    else -> member.status
                },
                color = if (member.status == "ACCEPTED") WiGreenDot else com.wi.app.ui.theme.WiInkFaint,
                fontSize = 12.sp,
            )
        }
        if (iCanAdd && !isSelf) {
            IconButton(onClick = onRemove) {
                Icon(Icons.Filled.PersonRemove, contentDescription = "Remove", tint = WiInkFaint)
            }
        }
    }
}