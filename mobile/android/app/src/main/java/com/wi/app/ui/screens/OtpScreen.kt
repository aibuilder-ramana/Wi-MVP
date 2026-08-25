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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowBack
import androidx.compose.material.icons.filled.Check
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.R
import com.wi.app.ui.components.PrimaryButton
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkFaintest
import com.wi.app.ui.theme.WiInkMuted
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiScreenBg

/** Screen 3: OTP verify — real OTP via POST /api/auth/send-otp + verify (H2 in-mem on Render, stub SMS if Twilio not set). */
@Composable
fun OtpScreen(
    phone: String = "+1 (555) 012-3456",
    otpCode: String = "",
    otpSending: Boolean = false,
    otpError: String? = null,
    onCodeChange: (String) -> Unit = {},
    onVerify: () -> Unit = {},
    filled: Int = otpCode.length,
    smsIn: Boolean = true,
    onBack: () -> Unit,
    onResend: () -> Unit
) {
    val displayPhone = if (phone.isNotBlank()) phone else "+1 (555) 012-3456"
    val waiting = otpSending
    val done = false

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
            "We sent a 6-digit code to $displayPhone.",
            style = MaterialTheme.typography.bodyLarge,
            color = WiInkMuted,
        )
        if (!otpError.isNullOrBlank()) {
            Spacer(Modifier.height(8.dp))
            Text(otpError, color = Color(0xFFD32F2F), fontSize = 13.sp, fontWeight = FontWeight.Medium)
        }
        if (otpSending) {
            Spacer(Modifier.height(8.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(modifier = Modifier.size(14.dp), strokeWidth = 2.dp, color = WiPrimaryButtonBg)
                Spacer(Modifier.width(8.dp))
                Text("Sending code…", color = WiInkFaint, fontSize = 13.sp)
            }
        }

        Spacer(Modifier.height(28.dp))
        // 6 boxes visual + hidden text field for real input
        OutlinedTextField(
            value = otpCode,
            onValueChange = { onCodeChange(it.filter { c -> c.isDigit() }.take(6)) },
            placeholder = { Text("123456", color = WiInkFaintest) },
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(16.dp),
        )
        Spacer(Modifier.height(16.dp))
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
                        if (index < otpCode.length) otpCode[index].toString() else if (index < filled) "•" else "",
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
                Text("Sending…", color = WiGreenAccent, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
            }
        }

        Spacer(Modifier.height(14.dp))
        Text(
            "Didn't get it? Resend code",
            color = WiInkFaintest,
            fontSize = 14.sp,
            modifier = Modifier.clickable(onClick = onResend),
        )

        Spacer(Modifier.height(18.dp))
        PrimaryButton(
            text = if (otpSending) "Verifying…" else "Verify",
            onClick = onVerify,
            modifier = Modifier.fillMaxWidth(),
            enabled = otpCode.length == 6 && !otpSending
        )

        Spacer(Modifier.weight(1f))
        Text(
            "Real OTP: code sent via SMS (Twilio) or stub 123456 if not configured. Expires in 5 min.",
            color = WiInkFaintest,
            fontSize = 11.sp,
            modifier = Modifier.fillMaxWidth(),
            textAlign = androidx.compose.ui.text.style.TextAlign.Center,
        )
    }
}
