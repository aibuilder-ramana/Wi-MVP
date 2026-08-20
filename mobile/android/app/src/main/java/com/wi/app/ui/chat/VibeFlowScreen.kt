package com.wi.app.ui.chat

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
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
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
import com.wi.app.data.remote.RecommendationDto
import com.wi.app.state.VibeFlow
import com.wi.app.ui.components.PrimaryButton
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkFaintest
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiScreenBg

/**
 * Vibe flow (flowchart: describe -> recommended people -> refine by adding /
 * removing -> done creates the thread with pending approvals).
 */
@Composable
fun VibeFlowScreen(
    vibe: VibeFlow?,
    onBack: () -> Unit,
    onCreate: (description: String) -> Unit,
    onAddContacts: (List<Contact>) -> Unit,
    onRemove: (personId: Long) -> Unit,
    onDone: () -> Unit,
    error: String?,
) {
    var description by remember { mutableStateOf("") }
    var query by remember { mutableStateOf("") }
    var picked by remember { mutableStateOf(emptyList<Contact>()) }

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
            Text("Vibe", color = WiInk, fontWeight = FontWeight.Bold, fontSize = 17.sp)
        }

        if (vibe == null) {
            DescribeStep(
                description = description,
                onDescriptionChange = { description = it },
                onCreate = { onCreate(description.trim()) },
                modifier = Modifier.weight(1f),
            )
        } else {
            RefineStep(
                vibe = vibe,
                query = query,
                onQueryChange = { query = it },
                picked = picked,
                onToggleContact = { c ->
                    picked = if (picked.any { it.phone == c.phone }) picked.filterNot { it.phone == c.phone }
                    else picked + c
                },
                onAddContacts = {
                    onAddContacts(picked)
                    picked = emptyList()
                    query = ""
                },
                onRemove = onRemove,
                onDone = onDone,
                modifier = Modifier.weight(1f),
            )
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

@Composable
private fun DescribeStep(
    description: String,
    onDescriptionChange: (String) -> Unit,
    onCreate: () -> Unit,
    modifier: Modifier,
) {
    Column(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 22.dp, vertical = 18.dp),
    ) {
        Text("Describe the vibe", color = WiInk, fontWeight = FontWeight.Bold, fontSize = 21.sp)
        Spacer(Modifier.height(6.dp))
        Text("Who do you want in this? Wi suggests people and you refine the list.", color = WiInkFaint, fontSize = 14.sp, lineHeight = 20.sp)
        Spacer(Modifier.height(16.dp))
        OutlinedTextField(
            value = description,
            onValueChange = onDescriptionChange,
            placeholder = { Text("e.g. Weekend brunch crew — close friends who love food exploring", color = WiInkFaintest) },
            minLines = 4,
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(22.dp))
        PrimaryButton(
            text = "Find people",
            onClick = onCreate,
            enabled = description.isNotBlank(),
        )
    }
}

@Composable
private fun RefineStep(
    vibe: VibeFlow,
    query: String,
    onQueryChange: (String) -> Unit,
    picked: List<Contact>,
    onToggleContact: (Contact) -> Unit,
    onAddContacts: () -> Unit,
    onRemove: (Long) -> Unit,
    onDone: () -> Unit,
    modifier: Modifier,
) {
    LazyColumn(
        modifier = modifier.fillMaxWidth(),
        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 22.dp, vertical = 16.dp),
    ) {
        item {
            Text("Refine \"${vibe.description.take(36)}\"" + if (vibe.description.length > 36) "…" else "", color = WiInk, fontWeight = FontWeight.Bold, fontSize = 17.sp, maxLines = 1)
            Spacer(Modifier.height(6.dp))
            Text("${vibe.recommendations.size} people suggested", color = WiInkFaint, fontSize = 13.sp)
            Spacer(Modifier.height(14.dp))
        }
        if (vibe.recommendations.isEmpty()) {
            item {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(20.dp))
                        .background(White)
                        .padding(20.dp),
                ) {
                    Text("No suggestions yet — pick people from your contacts below.", color = WiInkFaint, fontSize = 14.sp)
                }
                Spacer(Modifier.height(12.dp))
            }
        } else {
            items(vibe.recommendations) { rec ->
                RecommendationCard(rec, onRemove = { onRemove(rec.id) })
                Spacer(Modifier.height(12.dp))
            }
        }
        item {
            Spacer(Modifier.height(2.dp))
            Text("FROM YOUR CONTACTS", color = WiInkFaintest, fontWeight = FontWeight.Bold, fontSize = 12.sp, letterSpacing = 1.sp)
            Spacer(Modifier.height(10.dp))
            ContactPicker(
                query = query,
                onQueryChange = onQueryChange,
                isSelected = { c -> picked.any { it.phone == c.phone } },
                onToggle = onToggleContact,
                listHeight = 250,
            )
            Spacer(Modifier.height(16.dp))
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(16.dp))
                    .background(WiPrimaryButtonBg)
                    .clickable(enabled = picked.isNotEmpty() && !vibe.adding) { onAddContacts() }
                    .padding(vertical = 14.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    if (vibe.adding) "Adding…" else if (picked.isEmpty()) "Add from contacts" else "Add ${picked.size} to this vibe",
                    color = White,
                    fontWeight = FontWeight.Bold,
                )
            }
            Spacer(Modifier.height(22.dp))
            if (vibe.refined) {
                PrimaryButton(text = "Done — create group", onClick = onDone, enabled = !vibe.finalizing)
            } else {
                PrimaryButton(text = "Create group", onClick = onDone, enabled = !vibe.finalizing)
            }
            Spacer(Modifier.height(20.dp))
        }
    }
}

@Composable
private fun RecommendationCard(rec: RecommendationDto, onRemove: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(White)
            .padding(horizontal = 14.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Avatar(seed = rec.displayName ?: "?", size = 42)
        Spacer(Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(rec.displayName ?: "Wi user", color = WiInk, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
            if (!rec.phone.isNullOrBlank()) {
                Spacer(Modifier.height(2.dp))
                Text(rec.phone.orEmpty(), color = WiInkFaint, fontSize = 12.sp)
            }
        }
        Text("${(rec.score * 10).toInt()}/10", color = WiGreenAccent, fontWeight = FontWeight.Bold, fontSize = 13.sp)
        Spacer(Modifier.width(10.dp))
        IconButton(onClick = onRemove) {
            Icon(Icons.Filled.Close, contentDescription = "Remove", tint = WiInkFaint)
        }
    }
}