package com.wi.app.ui.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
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
import androidx.compose.material3.CircularProgressIndicator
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
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Color.Companion.White
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.data.local.Contact
import com.wi.app.data.remote.RecommendationDto
import com.wi.app.state.VibeFlow
import com.wi.app.ui.components.PrimaryButton
import com.wi.app.ui.theme.WiBorder
import com.wi.app.ui.theme.WiCardShadow
import com.wi.app.ui.theme.WiGreenChip
import com.wi.app.ui.theme.WiGreenChipText
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkFaintest
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiPrimaryButtonText
import com.wi.app.ui.theme.WiScreenBg
import kotlin.math.roundToInt

private val VibeSuggestions = listOf(
    "Which laptop should I buy?",
    "Plan a weekend near Hyderabad",
    "Help me pick a birthday gift",
    "Should I switch jobs this year?",
)

/**
 * Vibe flow (flowchart: describe -> recommended people -> refine by adding /
 * removing -> done creates the thread with pending approvals).
 * Styling follows the mobile mockup's Vibes screen (ask bar, % fit chips, cards).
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
                .padding(horizontal = 8.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onBack) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = WiInk)
            }
            Text("Vibes", color = WiInk, fontWeight = FontWeight.ExtraBold, fontSize = 24.sp)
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
                    // Keep it direct — single pick only
                    picked = if (picked.any { it.phone == c.phone }) emptyList()
                    else listOf(c)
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

@OptIn(ExperimentalLayoutApi::class)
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
            .padding(horizontal = 22.dp, vertical = 12.dp),
    ) {
        Text("Need something? Ask your circle — Wi finds who can help.", color = WiInkFaint, fontSize = 14.sp, lineHeight = 20.sp)
        Spacer(Modifier.height(16.dp))
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(22.dp))
                .shadow(4.dp, RoundedCornerShape(22.dp), clip = false, spotColor = WiCardShadow)
                .background(White)
                .border(1.5.dp, WiBorder, RoundedCornerShape(22.dp))
                .padding(start = 16.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = description,
                    onValueChange = onDescriptionChange,
                    placeholder = { Text("What do you need help with?", color = WiInkFaintest) },
                    singleLine = true,
                    shape = RoundedCornerShape(0.dp),
                    colors = TextFieldDefaults.colors(
                        focusedContainerColor = Color.Transparent,
                        unfocusedContainerColor = Color.Transparent,
                        focusedIndicatorColor = Color.Transparent,
                        unfocusedIndicatorColor = Color.Transparent,
                        disabledIndicatorColor = Color.Transparent,
                    ),
                    modifier = Modifier.weight(1f),
                )
                AskPill(enabled = description.isNotBlank(), onClick = onCreate)
            }
        }
        Spacer(Modifier.height(14.dp))
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            VibeSuggestions.forEach { s ->
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(100.dp))
                        .background(White)
                        .border(1.dp, WiBorder, RoundedCornerShape(100.dp))
                        .clickable {
                            onDescriptionChange(s)
                            onCreate()
                        }
                        .padding(horizontal = 14.dp, vertical = 9.dp),
                ) {
                    Text(s, color = WiInk, fontWeight = FontWeight.Medium, fontSize = 13.sp)
                }
            }
        }
    }
}

@Composable
private fun AskPill(enabled: Boolean, onClick: () -> Unit) {
    Box(
        modifier = Modifier
            .height(42.dp)
            .clip(RoundedCornerShape(20.dp))
            .shadow(if (enabled) 4.dp else 0.dp, RoundedCornerShape(20.dp), clip = false, spotColor = WiPrimaryButtonBg.copy(alpha = 0.35f))
            .background(WiPrimaryButtonBg.copy(alpha = if (enabled) 1f else 0.45f))
            .clickable(enabled = enabled, onClick = onClick)
            .padding(horizontal = 16.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text("Ask", color = WiPrimaryButtonText, fontWeight = FontWeight.Bold, fontSize = 14.sp)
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
    val loading = !vibe.loaded && !vibe.adding && !vibe.finalizing
    LazyColumn(
        modifier = modifier.fillMaxWidth(),
        contentPadding = PaddingValues(horizontal = 22.dp, vertical = 14.dp),
    ) {
        item {
            Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth()) {
                Text("These friends can help", color = WiInk, fontWeight = FontWeight.ExtraBold, fontSize = 17.sp)
                Spacer(Modifier.height(6.dp))
                Text("On \"${vibe.description.let { if (it.length > 36) it.take(36) + "…" else it }}\"", color = WiInkFaint, fontSize = 13.sp, textAlign = TextAlign.Center)
                if (!loading && vibe.recommendations.isNotEmpty()) {
                    Spacer(Modifier.height(4.dp))
                    val n = vibe.recommendations.size
                    Text("$n ${if (n == 1) "person" else "people"} suggested", color = WiInkFaintest, fontSize = 12.sp)
                }
            }
            Spacer(Modifier.height(14.dp))
        }

        if (loading) {
            item {
                Column(
                    horizontalAlignment = Alignment.CenterHorizontally,
                    modifier = Modifier.fillMaxWidth().padding(vertical = 18.dp),
                ) {
                    CircularProgressIndicator(
                        color = WiPrimaryButtonBg,
                        strokeWidth = 3.5.dp,
                        modifier = Modifier.size(34.dp),
                    )
                    Spacer(Modifier.height(14.dp))
                    Text("Checking your circle…", color = WiInk, fontWeight = FontWeight.ExtraBold, fontSize = 17.sp)
                    Spacer(Modifier.height(6.dp))
                    Text(
                        "Matching \"${vibe.description.take(42)}\" with people who actually know.",
                        color = WiInkFaint,
                        fontSize = 13.sp,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.fillMaxWidth(0.85f),
                    )
                }
                Spacer(Modifier.height(10.dp))
            }
        } else if (vibe.recommendations.isEmpty()) {
            item {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(20.dp))
                        .background(White)
                        .padding(20.dp),
                ) {
                    Text("No one in your circle fits yet — add people from your contacts below.", color = WiInkFaint, fontSize = 14.sp, lineHeight = 20.sp)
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
                    .clip(RoundedCornerShape(24.dp))
                    .shadow(if (picked.isNotEmpty()) 4.dp else 0.dp, RoundedCornerShape(24.dp), clip = false, spotColor = WiPrimaryButtonBg.copy(alpha = 0.35f))
                    .background(WiPrimaryButtonBg.copy(alpha = if (picked.isNotEmpty() && !vibe.adding) 1f else 0.45f))
                    .clickable(enabled = picked.isNotEmpty() && !vibe.adding) { onAddContacts() }
                    .padding(vertical = 15.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    if (vibe.adding) "Adding…" else if (picked.isEmpty()) "Add to vibe" else "Add ${picked.first().name}",
                    color = WiPrimaryButtonText,
                    fontWeight = FontWeight.Bold,
                )
            }
            Spacer(Modifier.height(22.dp))
            PrimaryButton(text = if (vibe.refined) "Done — create group" else "Create group", onClick = onDone, enabled = !vibe.finalizing)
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
        Box(
            modifier = Modifier
                .clip(CircleShape)
                .border(2.dp, WiPrimaryButtonBg, CircleShape),
        ) {
            Avatar(seed = rec.displayName ?: "?", size = 44)
        }
        Spacer(Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(rec.displayName ?: "Wi user", color = WiInk, fontWeight = FontWeight.ExtraBold, fontSize = 15.sp)
            if (!rec.phone.isNullOrBlank()) {
                Spacer(Modifier.height(3.dp))
                Text(rec.phone.orEmpty(), color = WiInkFaint, fontSize = 12.sp)
            }
        }
        Text(
            "${(rec.score * 100).roundToInt()}% fit",
            color = WiGreenChipText,
            fontWeight = FontWeight.Bold,
            fontSize = 12.sp,
            modifier = Modifier
                .clip(RoundedCornerShape(100.dp))
                .background(WiGreenChip)
                .padding(horizontal = 9.dp, vertical = 4.dp),
        )
        Spacer(Modifier.width(10.dp))
        IconButton(onClick = onRemove) {
            Icon(Icons.Filled.Close, contentDescription = "Remove", tint = WiInkFaint)
        }
    }
}