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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Color.Companion.White
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.data.local.Contact
import com.wi.app.data.local.MockContacts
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
) {
    Column(modifier = modifier.fillMaxWidth()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(
                modifier = Modifier
                    .size(40.dp)
                    .clip(CircleShape)
                    .background(WiGreenAccent.copy(alpha = 0.18f)),
                contentAlignment = Alignment.Center,
            ) { Icon(Icons.Filled.Search, contentDescription = null, tint = WiGreenAccent, modifier = Modifier.size(18.dp)) }
            Spacer(Modifier.width(10.dp))
            OutlinedTextField(
                value = query,
                onValueChange = onQueryChange,
                placeholder = { Text("Search contacts", color = WiInkFaintest) },
                singleLine = true,
                modifier = Modifier.weight(1f),
            )
        }
        Spacer(Modifier.height(10.dp))
        val results = if (query.isBlank()) emptyList() else MockContacts.search(query)
        if (query.isBlank()) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(16.dp))
                    .background(White)
                    .padding(18.dp),
            ) {
                Text("Type a name or number to find people.", color = WiInkFaint, fontSize = 13.sp)
            }
        } else if (results.isEmpty()) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(16.dp))
                    .background(White)
                    .padding(18.dp),
            ) {
                Text("No contacts match \"$query\".", color = WiInkFaint, fontSize = 13.sp)
            }
        } else {
            LazyColumn(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(max = listHeight.dp)
                    .clip(RoundedCornerShape(16.dp))
                    .background(White),
            ) {
                items(results, key = { it.phone }) { c ->
                    ContactRow(
                        contact = c,
                        selected = isSelected(c),
                        onClick = { onToggle(c) },
                    )
                }
            }
        }
    }
}

@Composable
private fun ContactRow(contact: Contact, selected: Boolean, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Avatar(seed = contact.name, size = 38)
        Spacer(Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(contact.name, color = WiInk, fontWeight = FontWeight.SemiBold, fontSize = 15.sp, maxLines = 1)
            Spacer(Modifier.height(2.dp))
            Text(formatPhone(contact.phone), color = WiInkFaint, fontSize = 12.sp)
        }
        if (selected) {
            Box(
                modifier = Modifier
                    .size(24.dp)
                    .clip(CircleShape)
                    .background(WiGreenAccent),
                contentAlignment = Alignment.Center,
            ) { Icon(Icons.Filled.Check, contentDescription = "Selected", tint = Color.White, modifier = Modifier.size(15.dp)) }
        }
    }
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