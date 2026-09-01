package com.wi.app.ui.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.runtime.remember
import com.wi.app.data.local.Contact
import com.wi.app.data.remote.UserDto
import com.wi.app.ui.theme.WiBorder
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiScreenBg

/** Last 10 digits — tolerates +91/0/space formatting differences between device contacts and backend phones. */
private fun normPhone(phone: String) = phone.filter { it.isDigit() }.takeLast(10)

/**
 * "New chat" bottom sheet — imports the device's contacts (same picker used by the group-info
 * "add member" flow) and starts a direct conversation the moment one is tapped. wiUsers is only
 * used to show a real "Last seen" on contacts already on Wi; whether the tapped contact is
 * actually on Wi is resolved server-side by startDirect/startChat — if they're not, ChatViewModel
 * surfaces the copy-link/SMS/WhatsApp invite choice instead of guessing for them here.
 */
@Composable
fun NewChatSheet(
    query: String,
    onQueryChange: (String) -> Unit,
    wiUsers: List<UserDto>,
    onPick: (Contact) -> Unit,
    onClose: () -> Unit,
) {
    val wiUsersByPhone = remember(wiUsers) { wiUsers.associateBy { normPhone(it.phone) } }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp))
            .background(WiScreenBg)
            .padding(horizontal = 22.dp, vertical = 18.dp),
    ) {
        Box(
            modifier = Modifier
                .align(Alignment.CenterHorizontally)
                .width(40.dp)
                .heightIn(min = 4.dp)
                .clip(RoundedCornerShape(50))
                .background(WiBorder)
                .padding(vertical = 2.dp),
        )
        Spacer(Modifier.height(16.dp))
        Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text("New chat", color = WiInk, fontWeight = FontWeight.ExtraBold, fontSize = 24.sp, modifier = Modifier.weight(1f))
            Box(
                modifier = Modifier
                    .size(32.dp)
                    .clip(CircleShape)
                    .background(Color(0xFFEFEBE3))
                    .clickable(onClick = onClose),
                contentAlignment = Alignment.Center,
            ) { Icon(Icons.Filled.Close, contentDescription = "Close", tint = WiInkFaint, modifier = Modifier.size(16.dp)) }
        }
        Spacer(Modifier.height(6.dp))
        Text("Pick someone to start a conversation with.", color = WiInkFaint, fontSize = 14.sp)
        Spacer(Modifier.height(16.dp))
        ContactPicker(
            query = query,
            onQueryChange = onQueryChange,
            isSelected = { false },
            onToggle = onPick,
            listHeight = 420,
            subtitle = { c -> wiUsersByPhone[normPhone(c.phone)]?.let { lastSeenLabel(it.lastActiveAt) } ?: "Not on Wi yet" },
            showChevron = true,
        )
        Spacer(Modifier.height(12.dp))
    }
}
