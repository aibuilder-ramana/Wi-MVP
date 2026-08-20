package com.wi.app.ui.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Color.Companion.White
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.data.local.Contact
import com.wi.app.ui.components.PrimaryButton
import com.wi.app.ui.theme.WiBorder
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkFaintest
import com.wi.app.ui.theme.WiScreenBg

/**
 * Standalone "start a direct chat" page: name the chat (optional) and pick
 * people. One person -> direct 1:1 chat; more than one -> a group with the
 * chosen name. Mirrors the vibe flow's page structure.
 */
@Composable
fun DirectChatScreen(
    onBack: () -> Unit,
    onCreate: (name: String, contacts: List<Contact>) -> Unit,
    error: String?,
) {
    var name by remember { mutableStateOf("") }
    var query by remember { mutableStateOf("") }
    var picked by remember { mutableStateOf(emptyList<Contact>()) }

    Column(modifier = Modifier.fillMaxSize().background(WiScreenBg)) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onBack) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = WiInk)
            }
            Text("Direct", color = WiInk, fontWeight = FontWeight.ExtraBold, fontSize = 24.sp)
        }

        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 22.dp),
        ) {
            Text("Name this chat and pick the people. One person keeps it a 1:1 chat; more than one creates a group.", color = WiInkFaint, fontSize = 14.sp, lineHeight = 20.sp)
            Spacer(Modifier.height(18.dp))

            Text("CHAT NAME (OPTIONAL)", color = WiInkFaintest, fontWeight = FontWeight.Bold, fontSize = 12.sp, letterSpacing = 1.sp)
            Spacer(Modifier.height(8.dp))
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(20.dp))
                    .background(White)
                    .border(1.5.dp, WiBorder, RoundedCornerShape(20.dp))
                    .padding(horizontal = 14.dp),
            ) {
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    placeholder = { Text("e.g. Weekend runs", color = WiInkFaintest) },
                    singleLine = true,
                    shape = RoundedCornerShape(0.dp),
                    colors = TextFieldDefaults.colors(
                        focusedContainerColor = Color.Transparent,
                        unfocusedContainerColor = Color.Transparent,
                        focusedIndicatorColor = Color.Transparent,
                        unfocusedIndicatorColor = Color.Transparent,
                        disabledIndicatorColor = Color.Transparent,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                )
            }
            Spacer(Modifier.height(18.dp))

            Text("ADD PEOPLE", color = WiInkFaintest, fontWeight = FontWeight.Bold, fontSize = 12.sp, letterSpacing = 1.sp)
            Spacer(Modifier.height(8.dp))
            ContactPicker(
                query = query,
                onQueryChange = { query = it },
                isSelected = { c -> picked.any { it.phone == c.phone } },
                onToggle = { c ->
                    picked = if (picked.any { it.phone == c.phone }) picked.filterNot { it.phone == c.phone }
                    else picked + c
                },
                listHeight = 300,
            )
            Spacer(Modifier.height(10.dp))
            Text(
                when {
                    picked.isEmpty() -> "Picking one person keeps it direct."
                    picked.size == 1 -> "Starting a direct chat with ${picked[0].name}."
                    else -> {
                        val title = name.trim().ifEmpty { picked.take(2).joinToString(", ") { it.name } + if (picked.size > 2) " +${picked.size - 2}" else "" }
                        "Group \"$title\" with ${picked.size} people."
                    }
                },
                color = WiInkFaintest,
                fontSize = 12.sp,
            )
            Spacer(Modifier.height(20.dp))
            PrimaryButton(
                text = if (picked.size > 1) "Create group" else "Start chat",
                onClick = { onCreate(name, picked) },
                enabled = picked.isNotEmpty(),
            )
            Spacer(Modifier.height(24.dp))
        }

        error?.let {
            Text(
                it,
                color = Color(0xFFB3261E),
                fontSize = 13.sp,
                maxLines = 2,
                modifier = Modifier.padding(horizontal = 22.dp, vertical = 4.dp),
            )
        }
    }
}