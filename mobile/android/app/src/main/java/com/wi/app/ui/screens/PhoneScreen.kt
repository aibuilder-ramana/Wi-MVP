package com.wi.app.ui.screens

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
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
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.wi.app.R
import com.wi.app.ui.components.PrimaryButton
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiGreenDot
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkFaintest
import com.wi.app.ui.theme.WiInkMuted
import com.wi.app.ui.theme.WiScreenBg

/** Screen 2: Phone number entry (docs/screens.md §2). The number becomes the user's identity on the chat backend via idempotent POST /api/users. */
@Composable
fun PhoneScreen(
    phone: String,
    onPhoneChange: (String) -> Unit,
    onNext: () -> Unit,
    simNumbers: List<String> = emptyList(),
    onSimSelect: (String) -> Unit = {},
    onPermissionResult: () -> Unit = {},
) {
    val digits = phone.count { it.isDigit() }
    val context = LocalContext.current
    val hasPhonePerm = ContextCompat.checkSelfPermission(context, Manifest.permission.READ_PHONE_NUMBERS) == PackageManager.PERMISSION_GRANTED ||
            ContextCompat.checkSelfPermission(context, Manifest.permission.READ_PHONE_STATE) == PackageManager.PERMISSION_GRANTED
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { granted ->
        if (granted.values.any { it }) onPermissionResult()
    }
    LaunchedEffect(Unit) {
        if (!hasPhonePerm) {
            launcher.launch(arrayOf(Manifest.permission.READ_PHONE_NUMBERS, Manifest.permission.READ_PHONE_STATE))
        }
    }
    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(WiScreenBg)
            .padding(horizontal = 30.dp, vertical = 24.dp),
    ) {
        Image(
            painter = painterResource(R.drawable.wi_wave),
            contentDescription = "Wi",
            modifier = Modifier.height(78.dp),
        )
        Spacer(Modifier.height(16.dp))
        Text("Enter your\nphone number", style = MaterialTheme.typography.headlineLarge, color = WiInk)
        Spacer(Modifier.height(16.dp))
        Text(
            "Wi will send you a one-time SMS to verify your number.",
            style = MaterialTheme.typography.bodyLarge,
            color = WiInkMuted,
        )

        Spacer(Modifier.height(34.dp))
        if (simNumbers.isNotEmpty()) {
            Text("Tap a SIM number to use it:", color = WiInkFaint, fontSize = 12.sp, fontWeight = FontWeight.Medium)
            Spacer(Modifier.height(8.dp))
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(simNumbers) { sim ->
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(20.dp))
                            .background(if (phone.filter { it.isDigit() }.takeLast(10) == sim.filter { it.isDigit() }.takeLast(10)) WiGreenAccent else Color.White)
                            .clickable { onSimSelect(sim) }
                            .padding(horizontal = 14.dp, vertical = 10.dp),
                    ) {
                        Text(sim, color = if (phone.filter { it.isDigit() }.takeLast(10) == sim.filter { it.isDigit() }.takeLast(10)) Color.White else WiInk, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
            Spacer(Modifier.height(12.dp))
        } else {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(modifier = Modifier.size(8.dp).background(WiGreenDot, RoundedCornerShape(50)))
                Spacer(Modifier.width(8.dp))
                Text(
                    if (hasPhonePerm) "No SIM numbers found — enter manually" else "Allow phone permission to auto-detect SIM",
                    color = WiGreenAccent, fontWeight = FontWeight.Medium, fontSize = 13.sp
                )
            }
            Spacer(Modifier.height(12.dp))
        }

        Spacer(Modifier.height(14.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(20.dp))
                    .background(Color.White)
                    .padding(horizontal = 16.dp, vertical = 12.dp),
            ) {
                Text("🇮🇳 +91", fontWeight = FontWeight.SemiBold, fontSize = 19.sp, color = WiInk)
            }
            OutlinedTextField(
                value = phone,
                onValueChange = { onPhoneChange(it.filter { c -> c.isDigit() || c == '+' }.take(15)) },
                placeholder = { Text("9876543210", color = WiInkFaintest) },
                singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                modifier = Modifier.weight(1f),
                shape = RoundedCornerShape(20.dp),
            )
        }

        Spacer(Modifier.height(16.dp))
        Text("Carrier SMS rates may apply.", color = WiInkFaint, fontSize = 14.sp)

        Spacer(Modifier.weight(1f))
        PrimaryButton(text = "Next", onClick = onNext, modifier = Modifier.fillMaxWidth(), enabled = digits >= 8)
    }
}
