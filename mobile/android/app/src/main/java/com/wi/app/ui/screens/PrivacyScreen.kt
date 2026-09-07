package com.wi.app.ui.screens

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Message
import androidx.compose.material.icons.filled.Shield
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.R
import com.wi.app.ui.components.PrimaryButton
import com.wi.app.ui.theme.WiBlueAccent
import com.wi.app.ui.theme.WiBlueChip
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiGreenChip
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkMuted
import com.wi.app.ui.theme.WiPurpleAccent
import com.wi.app.ui.theme.WiPurpleChip
import com.wi.app.ui.theme.WiScreenBg

/** Screen 5: Privacy — static explainer cards, "Let's go" advances to Home. */
@Composable
fun PrivacyScreen(name: String, onNext: () -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(WiScreenBg)
            .padding(horizontal = 26.dp, vertical = 22.dp),
    ) {
        Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
            Image(painter = painterResource(R.drawable.wi_zoom), contentDescription = "Wi", modifier = Modifier.width(104.dp))
        }
        Spacer(Modifier.height(8.dp))
        Text(
            "Your privacy",
            style = MaterialTheme.typography.headlineMedium,
            fontSize = 30.sp,
            color = WiInk,
            modifier = Modifier.fillMaxWidth(),
            textAlign = TextAlign.Center,
        )
        Spacer(Modifier.height(8.dp))
        Text(
            "$name, Wi is built with privacy at its core. Here's what that means for you.",
            color = WiInkMuted,
            fontSize = 15.sp,
            modifier = Modifier.fillMaxWidth(),
            textAlign = TextAlign.Center,
        )

        Spacer(Modifier.height(20.dp))
        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
            PrivacyInfoCard(
                icon = Icons.Filled.Lock,
                iconBg = WiGreenChip,
                iconTint = WiGreenAccent,
                title = "Your imported data stays on your phone.",
            )
            PrivacyInfoCard(
                icon = Icons.Filled.Message,
                iconBg = WiPurpleChip,
                iconTint = WiPurpleAccent,
                title = "All conversations are encrypted and secure.",
            )
            PrivacyInfoCard(
                icon = Icons.Filled.Shield,
                iconBg = WiBlueChip,
                iconTint = WiBlueAccent,
                title = "Never stored or trained on",
                body = "Wi's AI models never persist or train on your data.",
            )
            PrivacyInfoCard(
                icon = Icons.Filled.AccountCircle,
                iconBg = WiPurpleChip,
                iconTint = WiPurpleAccent,
                title = "You stay in control",
                body = "Grant or revoke access to any source at any time from Settings.",
            )
        }

        Spacer(Modifier.weight(1f))
        PrimaryButton(text = "Let's go", onClick = onNext, modifier = Modifier.fillMaxWidth())
    }
}

@Composable
private fun PrivacyInfoCard(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    iconBg: Color,
    iconTint: Color,
    title: String,
    body: String? = null,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(18.dp))
            .background(Color.White)
            .padding(16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .size(40.dp)
                .clip(RoundedCornerShape(12.dp))
                .background(iconBg),
            contentAlignment = Alignment.Center,
        ) {
            Icon(icon, contentDescription = null, tint = iconTint, modifier = Modifier.size(20.dp))
        }
        Spacer(Modifier.width(13.dp))
        Column {
            Text(title, fontWeight = FontWeight.Bold, fontSize = 15.5.sp, color = WiInk)
            if (body != null) {
                Spacer(Modifier.height(3.dp))
                Text(body, fontSize = 13.5.sp, color = WiInkMuted, lineHeight = 18.sp)
            }
        }
    }
}
