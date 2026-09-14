package com.wi.app.ui.screens

import androidx.compose.foundation.Image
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.LocationOn
import androidx.compose.material.icons.filled.People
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
import com.wi.app.ui.theme.WiScreenBg

/** Screen 5b: asked once, right after Privacy — [onImport] fires the real READ_CONTACTS
 *  request; [onSkip] moves straight to Home without touching it. Either way this is the last
 *  onboarding step, so both paths land on Home next. */
@Composable
fun ContactsIntroScreen(onImport: () -> Unit, onSkip: () -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(WiScreenBg)
            .padding(horizontal = 26.dp, vertical = 22.dp),
    ) {
        Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
            Image(painter = painterResource(R.drawable.wi_think), contentDescription = "Wi", modifier = Modifier.width(150.dp))
        }
        Spacer(Modifier.height(14.dp))
        Text(
            "Wi can serve you better with your contacts",
            style = MaterialTheme.typography.headlineMedium,
            fontSize = 27.sp,
            color = WiInk,
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(14.dp))
        Text(
            "If I understand who's who in your circle, I can tell family from work, spot who matters most, and keep your briefs personal.",
            color = WiInkMuted,
            fontSize = 15.sp,
            lineHeight = 21.sp,
            modifier = Modifier.fillMaxWidth(),
        )

        Spacer(Modifier.height(22.dp))
        Column(verticalArrangement = Arrangement.spacedBy(11.dp)) {
            ContactsFeatureRow(
                icon = Icons.Filled.People,
                iconBg = WiGreenChip,
                iconTint = WiGreenAccent,
                title = "Know your people by name, not numbers",
            )
            ContactsFeatureRow(
                icon = Icons.Filled.LocationOn,
                iconBg = WiBlueChip,
                iconTint = WiBlueAccent,
                title = "Stays on your phone, revoke any time",
            )
        }

        Spacer(Modifier.weight(1f))
        PrimaryButton(text = "Import my contacts", onClick = onImport, modifier = Modifier.fillMaxWidth())
        Spacer(Modifier.height(12.dp))
        Text(
            "Maybe later",
            color = WiInkMuted,
            fontWeight = FontWeight.SemiBold,
            fontSize = 16.sp,
            textAlign = androidx.compose.ui.text.style.TextAlign.Center,
            modifier = Modifier
                .fillMaxWidth()
                .clickable(onClick = onSkip)
                .padding(8.dp),
        )
    }
}

@Composable
private fun ContactsFeatureRow(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    iconBg: Color,
    iconTint: Color,
    title: String,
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
        Text(title, fontWeight = FontWeight.Bold, fontSize = 15.5.sp, color = WiInk)
    }
}
