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
import androidx.compose.material.icons.filled.Chat
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.Send
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.state.PendingInvite
import com.wi.app.ui.theme.WiBorder
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiScreenBg

/** ${name} isn't on Wi yet — offer the 3 ways to reach them instead of guessing one for them. */
@Composable
fun InviteOptionsSheet(
    invite: PendingInvite,
    onCopyLink: () -> Unit,
    onSendSms: () -> Unit,
    onSendWhatsApp: () -> Unit,
    onClose: () -> Unit,
) {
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
            Text("Invite ${invite.name}", color = WiInk, fontWeight = FontWeight.ExtraBold, fontSize = 22.sp, modifier = Modifier.weight(1f))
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
        Text("${invite.name} isn't on Wi yet. Send them an invite to start chatting.", color = WiInkFaint, fontSize = 14.sp, lineHeight = 19.sp)
        Spacer(Modifier.height(18.dp))
        InviteRow(Icons.Filled.ContentCopy, "Copy link", onCopyLink)
        Spacer(Modifier.height(10.dp))
        InviteRow(Icons.Filled.Chat, "Send via SMS", onSendSms)
        Spacer(Modifier.height(10.dp))
        InviteRow(Icons.Filled.Send, "Send via WhatsApp", onSendWhatsApp)
    }
}

@Composable
private fun InviteRow(icon: ImageVector, label: String, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(18.dp))
            .background(Color.White)
            .clickable(onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .size(38.dp)
                .clip(CircleShape)
                .background(WiGreenAccent.copy(alpha = 0.14f)),
            contentAlignment = Alignment.Center,
        ) { Icon(icon, contentDescription = null, tint = WiGreenAccent, modifier = Modifier.size(18.dp)) }
        Spacer(Modifier.width(14.dp))
        Text(label, color = WiInk, fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
    }
}
