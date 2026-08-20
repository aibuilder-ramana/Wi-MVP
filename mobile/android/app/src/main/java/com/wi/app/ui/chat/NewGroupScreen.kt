package com.wi.app.ui.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Color.Companion.White
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.ui.components.PrimaryButton
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkFaintest
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiScreenBg

/** Create a group chat: title + member phones; on-Wi numbers join immediately, others get invited. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun NewGroupScreen(
    onBack: () -> Unit,
    onCreate: (title: String, phones: List<String>) -> Unit,
    error: String?,
) {
    var title by remember { mutableStateOf("") }
    var phone by remember { mutableStateOf("") }
    val phones = remember { mutableStateListOf<String>() }

    Column(modifier = Modifier.fillMaxSize().background(WiScreenBg)) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .background(White)
                .padding(horizontal = 8.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onBack) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = WiInk)
            }
            Text("New group", color = WiInk, fontWeight = FontWeight.Bold, fontSize = 17.sp)
        }

        Column(
            modifier = Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 22.dp, vertical = 18.dp),
        ) {
            Text("Group name", color = WiInkFaint, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(8.dp))
            OutlinedTextField(
                value = title,
                onValueChange = { title = it },
                placeholder = { Text("e.g. Weekend hike crew", color = WiInkFaintest) },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )

            Spacer(Modifier.height(18.dp))
            Text("Members (max 8) — add by phone", color = WiInkFaint, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(8.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = phone,
                    onValueChange = { phone = it },
                    placeholder = { Text("+91…", color = WiInkFaintest) },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                    modifier = Modifier.weight(1f),
                )
                Spacer(Modifier.width(10.dp))
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(16.dp))
                        .background(WiPrimaryButtonBg)
                        .clickable(enabled = phone.isNotBlank() && phones.size < 7) {
                            if (!phones.contains(phone.trim())) phones.add(phone.trim())
                            phone = ""
                        }
                        .padding(horizontal = 16.dp, vertical = 12.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(Icons.Filled.Add, contentDescription = "Add", tint = White)
                }
            }

            if (phones.isNotEmpty()) {
                Spacer(Modifier.height(14.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    phones.forEachIndexed { index, p ->
                        PhoneChip(phone = p, onRemove = { phones.removeAt(index) })
                    }
                }
            }

            error?.let {
                Spacer(Modifier.height(12.dp))
                Text(it, color = Color(0xFFB3261E), fontSize = 13.sp, maxLines = 2)
            }
            Spacer(Modifier.height(24.dp))
            PrimaryButton(
                text = if (phones.isEmpty()) "Create group" else "Create with ${phones.size} member${if (phones.size > 1) "s" else ""}",
                onClick = { onCreate(title.trim(), phones.toList()) },
                enabled = title.isNotBlank(),
            )
        }
    }
}

@Composable
private fun PhoneChip(phone: String, onRemove: () -> Unit) {
    Row(
        modifier = Modifier
            .clip(RoundedCornerShape(50))
            .background(Color(0xFFF6F3FB))
            .padding(start = 14.dp, end = 6.dp, top = 7.dp, bottom = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(phone, color = WiInk, fontSize = 14.sp, fontWeight = FontWeight.Medium)
        IconButton(onClick = onRemove, modifier = Modifier.size(26.dp)) {
            Icon(Icons.Filled.Close, contentDescription = "Remove", tint = WiInkFaint, modifier = Modifier.size(15.dp))
        }
    }
}