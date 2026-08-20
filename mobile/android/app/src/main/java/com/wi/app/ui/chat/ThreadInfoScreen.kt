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
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.PersonRemove
import androidx.compose.material.icons.filled.Verified
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.data.remote.MemberDto
import com.wi.app.state.ThreadDetail
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiGreenDot
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiScreenBg

/** Group info: roster with statuses, admin add/remove, leave. */
@Composable
fun ThreadInfoScreen(
    detail: ThreadDetail?,
    myUserId: Long?,
    onBack: () -> Unit,
    onResolvePhone: (String, (Long) -> Unit) -> Unit,
    onAddMember: (Long) -> Unit,
    onRemoveMember: (Long) -> Unit,
    onLeave: () -> Unit,
) {
    var phone by remember { mutableStateOf("") }
    val me = detail?.members?.firstOrNull { it.userId == myUserId }
    val iCanAdd = me?.canAddMembers == true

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
            Text("Group info", color = WiInk, fontWeight = FontWeight.Bold, fontSize = 17.sp)
        }

        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 22.dp, vertical = 18.dp),
        ) {
            item {
                val total = detail?.members?.size ?: 0
                Text("$total members", color = WiInk, fontWeight = FontWeight.Bold, fontSize = 15.sp)
                Spacer(Modifier.height(4.dp))
                Text("Accepted join to chat; pending members show once they approve.", color = WiInkFaint, fontSize = 12.sp)
                Spacer(Modifier.height(12.dp))
            }
            items(detail?.members.orEmpty()) { member ->
                MemberRow(member = member, isSelf = member.userId == myUserId, iCanAdd = iCanAdd, onRemove = { onRemoveMember(member.userId) })
                Spacer(Modifier.height(10.dp))
            }
            if (iCanAdd) {
                item {
                    Spacer(Modifier.height(8.dp))
                    Text("ADD MEMBERS", color = com.wi.app.ui.theme.WiInkFaintest, fontWeight = FontWeight.Bold, fontSize = 12.sp, letterSpacing = 1.sp)
                    Spacer(Modifier.height(8.dp))
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        OutlinedTextField(
                            value = phone,
                            onValueChange = { phone = it },
                            placeholder = { Text("Phone number", color = com.wi.app.ui.theme.WiInkFaintest) },
                            singleLine = true,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                            modifier = Modifier.weight(1f),
                        )
                        Spacer(Modifier.width(10.dp))
                        Box(
                            modifier = Modifier
                                .clip(RoundedCornerShape(16.dp))
                                .background(WiPrimaryButtonBg)
                                .clickable(enabled = phone.isNotBlank()) {
                                    onResolvePhone(phone.trim()) { userId -> onAddMember(userId) }
                                    phone = ""
                                }
                                .padding(horizontal = 18.dp, vertical = 14.dp),
                            contentAlignment = Alignment.Center,
                        ) { Text("Add", color = White, fontWeight = FontWeight.Bold) }
                    }
                }
            }
        }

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