package com.wi.app.ui.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import android.Manifest
import android.content.pm.PackageManager
import android.provider.ContactsContract
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Color.Companion.White
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.wi.app.data.local.Contact
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkFaintest

/**
 * Searchable picker over the user's (mock) imported contacts. Tapping a row
 * toggles selection; checked contacts show a green check. Used everywhere
 * people are added (new direct/group chat, vibe refine, group info).
 */
@Composable
fun ContactPicker(
    query: String,
    onQueryChange: (String) -> Unit,
    isSelected: (Contact) -> Boolean,
    onToggle: (Contact) -> Unit,
    modifier: Modifier = Modifier,
    listHeight: Int = 320,
    subtitle: (Contact) -> String = { formatPhone(it.phone) },
    showChevron: Boolean = false,
) {
    Column(modifier = modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(50))
                .background(White)
                .border(1.dp, WiInkFaintest.copy(alpha = 0.3f), RoundedCornerShape(50))
                .padding(horizontal = 16.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(Icons.Filled.Search, contentDescription = null, tint = WiInkFaintest, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(8.dp))
            OutlinedTextField(
                value = query,
                onValueChange = onQueryChange,
                placeholder = { Text("Search contacts", color = WiInkFaintest) },
                singleLine = true,
                colors = androidx.compose.material3.TextFieldDefaults.colors(
                    focusedContainerColor = Color.Transparent,
                    unfocusedContainerColor = Color.Transparent,
                    focusedIndicatorColor = Color.Transparent,
                    unfocusedIndicatorColor = Color.Transparent,
                ),
                modifier = Modifier.fillMaxWidth(),
            )
        }
        Spacer(Modifier.height(10.dp))
        val context = LocalContext.current
        // Seeded once from the real OS state, then only ever updated by the launcher's callback
        // below — checking permission again on every recomposition and re-deriving "granted"
        // from that is what silently stranded this at its very first (often false) reading,
        // even after the user granted it, since nothing forced a recheck.
        var hasPermission by remember {
            mutableStateOf(ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CONTACTS) == PackageManager.PERMISSION_GRANTED)
        }
        val permissionLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            hasPermission = granted
        }
        LaunchedEffect(Unit) {
            if (!hasPermission) permissionLauncher.launch(Manifest.permission.READ_CONTACTS)
        }
        // Re-read the device's contacts every time this screen comes back into the foreground —
        // e.g. the user backgrounds Wi, adds a contact in the Contacts app, then returns to this
        // still-open picker — instead of only ever loading once when it was first shown.
        val lifecycleOwner = LocalLifecycleOwner.current
        var resumeTick by remember { mutableStateOf(0) }
        DisposableEffect(lifecycleOwner) {
            val observer = LifecycleEventObserver { _, event ->
                if (event == Lifecycle.Event.ON_RESUME) resumeTick++
            }
            lifecycleOwner.lifecycle.addObserver(observer)
            onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
        }
        val deviceContacts = remember(context, hasPermission, resumeTick) {
            if (!hasPermission) emptyList()
            else loadDeviceContacts(context)
        }
        // If no real contacts (or no permission), fallback to empty (mocks removed)
        val allContacts = deviceContacts
        val results = remember(query, allContacts) {
            val q = query.trim().lowercase()
            if (q.isEmpty()) allContacts
            else {
                val qDigits = q.filter { it.isDigit() }
                allContacts.filter { c ->
                    c.name.lowercase().contains(q) ||
                        (qDigits.isNotEmpty() && c.phone.filter { it.isDigit() }.contains(qDigits))
                }
            }
        }
        if (results.isEmpty()) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(16.dp))
                    .background(White)
                    .padding(18.dp),
            ) {
                Text(if (query.isBlank()) "No contacts on this device." else "No contacts match \"$query\".", color = WiInkFaint, fontSize = 13.sp)
            }
        } else {
            LazyColumn(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(max = listHeight.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                items(results, key = { it.phone }) { c ->
                    ContactRow(
                        contact = c,
                        subtitle = subtitle(c),
                        selected = isSelected(c),
                        showChevron = showChevron,
                        onClick = { onToggle(c) },
                    )
                }
            }
        }
    }
}

@Composable
private fun ContactRow(contact: Contact, subtitle: String, selected: Boolean, showChevron: Boolean, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(18.dp))
            .background(White)
            .clickable(onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Avatar(seed = contact.name, size = 44)
        Spacer(Modifier.width(14.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(contact.name, color = WiInk, fontWeight = FontWeight.Bold, fontSize = 16.sp, maxLines = 1)
            Spacer(Modifier.height(2.dp))
            Text(subtitle, color = WiInkFaint, fontSize = 13.sp)
        }
        if (selected) {
            Box(
                modifier = Modifier
                    .size(24.dp)
                    .clip(CircleShape)
                    .background(WiGreenAccent),
                contentAlignment = Alignment.Center,
            ) { Icon(Icons.Filled.Check, contentDescription = "Selected", tint = Color.White, modifier = Modifier.size(15.dp)) }
        } else if (showChevron) {
            Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null, tint = WiInkFaintest, modifier = Modifier.size(20.dp))
        }
    }
}

private fun loadDeviceContacts(context: android.content.Context): List<Contact> {
    val list = mutableListOf<Contact>()
    val resolver = context.contentResolver
    val uri = ContactsContract.CommonDataKinds.Phone.CONTENT_URI
    val projection = arrayOf(
        ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME,
        ContactsContract.CommonDataKinds.Phone.NUMBER,
    )
    val sort = "${ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME} ASC"
    resolver.query(uri, projection, null, null, sort)?.use { c ->
        val nameIdx = c.getColumnIndex(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME)
        val phoneIdx = c.getColumnIndex(ContactsContract.CommonDataKinds.Phone.NUMBER)
        while (c.moveToNext()) {
            val name = if (nameIdx >= 0) c.getString(nameIdx) ?: "" else ""
            val phone = if (phoneIdx >= 0) c.getString(phoneIdx) ?: "" else ""
            if (name.isNotBlank() && phone.isNotBlank()) {
                list.add(Contact(name.trim(), phone.trim()))
            }
        }
    }
    // De-dupe by phone digits, keep first name
    return list.distinctBy { it.phone.filter { ch -> ch.isDigit() } }.sortedBy { it.name.lowercase() }
}

/** "+91 91000 00032" style display without changing the stored value. */
fun formatPhone(phone: String): String {
    val d = phone.filter { it.isDigit() }
    return buildString {
        if (phone.startsWith("+")) append("+91 ")
        append(d.take(2)).append(' ').append(d.drop(2).take(5)).append(' ')
        append(d.drop(7))
    }.trim()
}