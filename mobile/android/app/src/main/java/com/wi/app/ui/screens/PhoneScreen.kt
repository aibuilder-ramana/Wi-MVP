@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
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
    countryCode: String = "+91",
    onCountryCodeChange: (String) -> Unit = {},
    simNumbers: List<String> = emptyList(),
    onSimSelect: (String) -> Unit = {},
    onPermissionResult: () -> Unit = {},
) {
    val digits = phone.count { it.isDigit() }
    var showCountryPicker by remember { mutableStateOf(false) }
    var showSimPicker by remember { mutableStateOf(false) }
    val selectedFlag = COUNTRY_DIAL_CODES.firstOrNull { it.dialCode == countryCode }?.flag ?: "🌐"
    val context = LocalContext.current
    val hasPhonePerm = ContextCompat.checkSelfPermission(context, Manifest.permission.READ_PHONE_NUMBERS) == PackageManager.PERMISSION_GRANTED ||
            ContextCompat.checkSelfPermission(context, Manifest.permission.READ_PHONE_STATE) == PackageManager.PERMISSION_GRANTED
    // Requesting this on every visit to the screen, unprompted, showed the OS's generic "Allow Wi
    // to make and manage phone calls?" wording (Android's fixed label for this permission group)
    // before the user had done anything — alarming for an app that never makes calls, just reads
    // the SIM's own number. Now only requested from an explicit tap below, where a permission
    // prompt following a tap on "Use my number" is expected instead of surprising.
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { granted ->
        if (granted.values.any { it }) onPermissionResult()
    }
    // Show every number the system found (one or several) and let the user tap the one they
    // want — never silently pre-fill, even when there's only a single candidate.
    LaunchedEffect(simNumbers) {
        if (simNumbers.isNotEmpty()) showSimPicker = true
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

        Spacer(Modifier.height(14.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(20.dp))
                    .background(Color.White)
                    .clickable { showCountryPicker = true }
                    .padding(horizontal = 16.dp, vertical = 12.dp),
            ) {
                Text("$selectedFlag $countryCode", fontWeight = FontWeight.SemiBold, fontSize = 19.sp, color = WiInk)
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

        Spacer(Modifier.height(12.dp))
        Text(
            "Use my number",
            color = WiGreenAccent,
            fontWeight = FontWeight.SemiBold,
            fontSize = 15.sp,
            modifier = Modifier.clickable {
                if (hasPhonePerm) onPermissionResult()
                else launcher.launch(arrayOf(Manifest.permission.READ_PHONE_NUMBERS, Manifest.permission.READ_PHONE_STATE))
            },
        )

        Spacer(Modifier.weight(1f))
        PrimaryButton(text = "Next", onClick = onNext, modifier = Modifier.fillMaxWidth(), enabled = digits >= 8)
    }

    if (showCountryPicker) {
        CountryCodePickerSheet(
            onPick = { onCountryCodeChange(it); showCountryPicker = false },
            onClose = { showCountryPicker = false },
        )
    }

    if (showSimPicker) {
        SimPickerSheet(
            numbers = simNumbers,
            onPick = { onSimSelect(it); showSimPicker = false },
            onClose = { showSimPicker = false },
        )
    }
}

/** Dual-SIM devices report more than one line — rather than silently guessing which one the
 *  user meant, let them pick. */
@Composable
private fun SimPickerSheet(numbers: List<String>, onPick: (String) -> Unit, onClose: () -> Unit) {
    ModalBottomSheet(onDismissRequest = onClose, sheetState = rememberModalBottomSheetState()) {
        Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 22.dp, vertical = 8.dp)) {
            Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text("Which number is yours?", color = WiInk, fontWeight = FontWeight.ExtraBold, fontSize = 20.sp, modifier = Modifier.weight(1f))
                Box(
                    modifier = Modifier
                        .size(32.dp)
                        .clip(CircleShape)
                        .background(Color(0xFFEFEBE3))
                        .clickable(onClick = onClose),
                    contentAlignment = Alignment.Center,
                ) { Icon(Icons.Filled.Close, contentDescription = "Close", tint = WiInkFaint, modifier = Modifier.size(16.dp)) }
            }
            Spacer(Modifier.height(12.dp))
            numbers.forEach { number ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { onPick(number) }
                        .padding(vertical = 16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(number, color = WiInk, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
                }
            }
            Spacer(Modifier.height(8.dp))
        }
    }
}

@Composable
private fun CountryCodePickerSheet(onPick: (String) -> Unit, onClose: () -> Unit) {
    var query by remember { mutableStateOf("") }
    val filtered = remember(query) {
        val q = query.trim()
        if (q.isEmpty()) COUNTRY_DIAL_CODES
        else COUNTRY_DIAL_CODES.filter { it.name.contains(q, ignoreCase = true) || it.dialCode.contains(q) }
    }
    ModalBottomSheet(onDismissRequest = onClose, sheetState = rememberModalBottomSheetState()) {
        Column(modifier = Modifier.fillMaxWidth().padding(horizontal = 22.dp, vertical = 8.dp)) {
            Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text("Country", color = WiInk, fontWeight = FontWeight.ExtraBold, fontSize = 22.sp, modifier = Modifier.weight(1f))
                Box(
                    modifier = Modifier
                        .size(32.dp)
                        .clip(CircleShape)
                        .background(Color(0xFFEFEBE3))
                        .clickable(onClick = onClose),
                    contentAlignment = Alignment.Center,
                ) { Icon(Icons.Filled.Close, contentDescription = "Close", tint = WiInkFaint, modifier = Modifier.size(16.dp)) }
            }
            Spacer(Modifier.height(12.dp))
            OutlinedTextField(
                value = query,
                onValueChange = { query = it },
                placeholder = { Text("Search country or code", color = WiInkFaintest) },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(20.dp),
            )
            Spacer(Modifier.height(12.dp))
            LazyColumn(modifier = Modifier.height(420.dp)) {
                items(filtered) { c ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable { onPick(c.dialCode) }
                            .padding(vertical = 14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(c.flag, fontSize = 20.sp)
                        Spacer(Modifier.width(12.dp))
                        Text(c.name, color = WiInk, fontSize = 16.sp, modifier = Modifier.weight(1f))
                        Text(c.dialCode, color = WiInkFaint, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
        }
    }
}
