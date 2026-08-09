package com.wi.app.ui.screens

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.weight
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowBack
import androidx.compose.material.icons.filled.Check
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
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
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaintest
import com.wi.app.ui.theme.WiInkMuted
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiScreenBg

/** Screen 3: OTP verify — simulated SMS timer, no real telephony (docs/screens.md §3). */
@Composable
fun OtpScreen(filled: Int, smsIn: Boolean, onBack: () -> Unit, onResend: () -> Unit) {
    val waiting = !smsIn || filled < 6
    val done = filled >= 6

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(WiScreenBg)
            .padding(horizontal = 30.dp, vertical = 24.dp),
    ) {
        IconButton(onClick = onBack) {
            Icon(Icons.Filled.ArrowBack, contentDescription = "Back", tint = WiInk)
        }
        Spacer(Modifier.height(6.dp))
        Image(
            painter = painterResource(R.drawable.wi_thumbsup),
            contentDescription = "Wi",
            modifier = Modifier.height(112.dp),
        )
        Spacer(Modifier.height(14.dp))
        Text("Enter the code", style = MaterialTheme.typography.headlineLarge, color = WiInk)
        Spacer(Modifier.height(16.dp))
        Text(
            "We sent a 6-digit code to +1 (555) 012-3456.",
            style = MaterialTheme.typography.bodyLarge,
            color = WiInkMuted,
        )

        Spacer(Modifier.height(28.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            repeat(6) { index ->
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .aspectRatio(1f / 1.15f)
                        .clip(RoundedCornerShape(16.dp))
                        .background(Color.White),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        if (index < filled) "•" else "",
                        fontWeight = FontWeight.Bold,
                        fontSize = 26.sp,
                        color = WiInk,
                    )
                }
            }
        }

        Spacer(Modifier.height(22.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (done) {
                Icon(Icons.Filled.Check, contentDescription = null, tint = WiPrimaryButtonBg)
                Spacer(Modifier.width(10.dp))
                Text("Verified — signing you in…", color = WiGreenAccent, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
            } else if (waiting) {
                CircularProgressIndicator(modifier = Modifier.size(16.dp), strokeWidth = 2.5.dp, color = WiPrimaryButtonBg)
                Spacer(Modifier.width(10.dp))
                Text("Waiting for SMS…", color = WiGreenAccent, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
            }
        }

        Spacer(Modifier.height(14.dp))
        if (smsIn && !done) {
            Text(
                "Didn't get it? Resend code",
                color = WiInkFaintest,
                fontSize = 14.sp,
                modifier = Modifier.clickable(onClick = onResend),
            )
        }

        Spacer(Modifier.weight(1f))
        Text(
            "Demo mockup — no real SMS is sent. Auto-verifies on arrival.",
            color = WiInkFaintest,
            fontSize = 13.sp,
            modifier = Modifier.fillMaxWidth(),
            textAlign = androidx.compose.ui.text.style.TextAlign.Center,
        )
    }
}
