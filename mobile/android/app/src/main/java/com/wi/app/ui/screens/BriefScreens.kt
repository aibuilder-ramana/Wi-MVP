package com.wi.app.ui.screens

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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.AccountBalance
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.Flight
import androidx.compose.material.icons.filled.Groups
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Receipt
import androidx.compose.material.icons.filled.WbSunny
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.state.CustomBriefUi
import com.wi.app.state.NewBriefForm
import com.wi.app.state.SOURCES
import com.wi.app.state.WHENS
import com.wi.app.ui.theme.WiAmberAccent
import com.wi.app.ui.theme.WiAmberChip
import com.wi.app.ui.theme.WiBlueAccent
import com.wi.app.ui.theme.WiBlueChip
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiGreenChip
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkMuted
import com.wi.app.ui.theme.WiInputBorderFocus
import com.wi.app.ui.theme.WiPurpleAccentLight
import com.wi.app.ui.theme.WiRedAccent
import com.wi.app.ui.theme.WiRedChip

/** Quick popup menu opened by the sparkle button (docs/screens.md §6c). */
@Composable
fun BriefMenu(
    customBriefs: List<CustomBriefUi>,
    onRunCustom: (CustomBriefUi) -> Unit,
    onRunDay: () -> Unit,
    onRunRecap: () -> Unit,
    onRunTravel: () -> Unit,
    onRunSpending: () -> Unit,
    onOpenGallery: () -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(22.dp))
            .background(Color.White)
            .padding(8.dp),
    ) {
        Row(modifier = Modifier.padding(10.dp, 8.dp, 10.dp, 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Filled.AutoAwesome, contentDescription = null, tint = WiBlueAccent, modifier = Modifier.size(15.dp))
            Spacer(Modifier.width(7.dp))
            Text("WI BRIEFS", color = WiInkFaint, fontWeight = FontWeight.Black, fontSize = 11.sp, letterSpacing = 0.8.sp)
        }
        customBriefs.forEach { brief ->
            MenuRow(icon = Icons.Filled.Description, iconBg = WiBlueChip, iconTint = WiBlueAccent, label = brief.label, tag = "Custom") {
                onRunCustom(brief)
            }
        }
        MenuRow(icon = Icons.Filled.WbSunny, iconBg = WiAmberChip, iconTint = WiAmberAccent, label = "Day Ahead", onClick = onRunDay)
        MenuRow(icon = Icons.Filled.History, iconBg = WiGreenChip, iconTint = WiGreenAccent, label = "Yesterday's Recap", onClick = onRunRecap)
        MenuRow(icon = Icons.Filled.Flight, iconBg = WiBlueChip, iconTint = WiBlueAccent, label = "Travel Brief", onClick = onRunTravel)
        MenuRow(icon = Icons.Filled.AccountBalance, iconBg = com.wi.app.ui.theme.WiPurpleChip, iconTint = WiPurpleAccentLight, label = "Monthly Spending", onClick = onRunSpending)
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clickable(onClick = onOpenGallery)
                .padding(vertical = 13.dp),
            horizontalArrangement = Arrangement.Center,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("All Wi Briefs", color = WiPurpleAccentLight, fontWeight = FontWeight.Bold, fontSize = 14.sp)
            Icon(Icons.Filled.ChevronRight, contentDescription = null, tint = WiPurpleAccentLight, modifier = Modifier.size(16.dp))
        }
    }
}

@Composable
private fun MenuRow(icon: ImageVector, iconBg: Color, iconTint: Color, label: String, tag: String? = null, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .clickable(onClick = onClick)
            .padding(11.dp, 11.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(modifier = Modifier.size(34.dp).clip(RoundedCornerShape(10.dp)).background(iconBg), contentAlignment = Alignment.Center) {
            Icon(icon, contentDescription = null, tint = iconTint, modifier = Modifier.size(18.dp))
        }
        Spacer(Modifier.width(13.dp))
        Text(label, color = WiInk, fontWeight = FontWeight.SemiBold, fontSize = 16.sp, modifier = Modifier.weight(1f))
        if (tag != null) {
            Box(modifier = Modifier.clip(RoundedCornerShape(50)).background(WiBlueChip).padding(horizontal = 7.dp, vertical = 3.dp)) {
                Text(tag.uppercase(), color = WiBlueAccent, fontWeight = FontWeight.Black, fontSize = 9.sp)
            }
        }
    }
}

/** Full-screen "Wi Briefs" gallery bottom sheet — list + create views (docs/screens.md §6d). */
@Composable
fun BriefGallery(
    isCreateView: Boolean,
    customBriefs: List<CustomBriefUi>,
    nb: NewBriefForm,
    onOpenCreate: () -> Unit,
    onBackToList: () -> Unit,
    onRunCustom: (CustomBriefUi) -> Unit,
    onRunDay: () -> Unit,
    onRunRecap: () -> Unit,
    onRunTravel: () -> Unit,
    onRunMeeting: () -> Unit,
    onRunSpending: () -> Unit,
    onRunPayments: () -> Unit,
    onNbNameChange: (String) -> Unit,
    onNbInstructionsChange: (String) -> Unit,
    onNbToggleSource: (String) -> Unit,
    onNbSetCadence: (String) -> Unit,
    onCreate: () -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp))
            .background(com.wi.app.ui.theme.WiScreenBg)
            .padding(22.dp, 12.dp, 22.dp, 26.dp),
    ) {
        Box(
            modifier = Modifier
                .align(Alignment.CenterHorizontally)
                .width(40.dp)
                .padding(bottom = 14.dp)
                .clip(RoundedCornerShape(3.dp))
                .background(Color(0xFFCDD2CC)),
        ) { Box(modifier = Modifier.size(40.dp, 5.dp)) }

        if (!isCreateView) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Filled.AutoAwesome, contentDescription = null, tint = WiPurpleAccentLight)
                Spacer(Modifier.width(9.dp))
                Text("Wi Briefs", fontWeight = FontWeight.ExtraBold, fontSize = 23.sp, color = WiInk, modifier = Modifier.weight(1f))
                Row(
                    modifier = Modifier
                        .clip(RoundedCornerShape(50))
                        .background(WiBlueAccent)
                        .clickable(onClick = onOpenCreate)
                        .padding(15.dp, 9.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Brew a brief", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                }
            }
            Spacer(Modifier.height(6.dp))
            Text("Insights about your day, meetings, finances, travel & more.", color = WiInkMuted, fontSize = 14.sp)
            Spacer(Modifier.height(18.dp))

            // A plain Column, not LazyColumn — this is a short, fixed set of category cards, and
            // an unbounded LazyColumn here was stretching to fill all available height (the full
            // screen), instead of sizing itself to how much content it actually has.
            Column {
                if (customBriefs.isNotEmpty()) {
                    SectionLabel("Your briefs")
                    Column(verticalArrangement = Arrangement.spacedBy(9.dp)) {
                        customBriefs.forEach { brief ->
                            CustomBriefListRow(brief, onClick = { onRunCustom(brief) })
                        }
                    }
                    Spacer(Modifier.height(16.dp))
                    SectionLabel("By Wi", tint = WiGreenAccent)
                }
                GalleryCategory("Your day") {
                    GalleryTile("Day Ahead", Icons.Filled.WbSunny, WiAmberChip, WiAmberAccent, Modifier.weight(1f), onRunDay)
                    GalleryTile("Yesterday's Recap", Icons.Filled.History, WiGreenChip, WiGreenAccent, Modifier.weight(1f), onRunRecap)
                }
                GalleryCategory("Meetings & travel") {
                    GalleryTile("Weekly Meeting Brief", Icons.Filled.Groups, WiBlueChip, WiBlueAccent, Modifier.weight(1f), onRunMeeting)
                    GalleryTile("Travel Brief", Icons.Filled.Flight, WiBlueChip, WiBlueAccent, Modifier.weight(1f), onRunTravel)
                }
                GalleryCategory("Money") {
                    GalleryTile("Monthly Spending", Icons.Filled.AccountBalance, com.wi.app.ui.theme.WiPurpleChip, WiPurpleAccentLight, Modifier.weight(1f), onRunSpending)
                    GalleryTile("Pending Payments", Icons.Filled.Receipt, WiRedChip, WiRedAccent, Modifier.weight(1f), onRunPayments)
                }
            }
        } else {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    modifier = Modifier
                        .size(34.dp)
                        .clip(CircleShape)
                        .background(Color.White)
                        .clickable(onClick = onBackToList),
                    contentAlignment = Alignment.Center,
                ) { Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = WiInk) }
                Spacer(Modifier.width(10.dp))
                Text("New brief", fontWeight = FontWeight.ExtraBold, fontSize = 22.sp, color = WiInk)
            }
            Spacer(Modifier.height(5.dp))
            Text("Tell Wi what to gather. It'll build a reusable brief for you.", color = WiInkMuted, fontSize = 13.sp)

            Spacer(Modifier.height(14.dp))
            FieldLabel("Name it")
            TextField(
                value = nb.name,
                onValueChange = onNbNameChange,
                placeholder = { Text("e.g. Morning Money Check") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth().border(2.dp, WiInputBorderFocus, RoundedCornerShape(14.dp)),
                colors = fieldColors(),
                shape = RoundedCornerShape(14.dp),
            )

            Spacer(Modifier.height(14.dp))
            FieldLabel("Sources")
            ChipRow {
                SOURCES.forEach { source ->
                    val selected = nb.sources.contains(source)
                    Chip(label = source, selected = selected, selectedBg = com.wi.app.ui.theme.WiPrimaryButtonBg, onClick = { onNbToggleSource(source) })
                }
            }

            Spacer(Modifier.height(14.dp))
            FieldLabel("When?")
            ChipRow {
                WHENS.forEach { w ->
                    val selected = nb.cadence == w
                    Chip(label = w, selected = selected, selectedBg = WiInk, onClick = { onNbSetCadence(w) })
                }
            }

            Spacer(Modifier.height(14.dp))
            FieldLabel("Instructions")
            TextField(
                value = nb.instructions,
                onValueChange = onNbInstructionsChange,
                placeholder = { Text("Tell Wi exactly what to do…") },
                modifier = Modifier.fillMaxWidth().border(2.dp, WiInputBorderFocus, RoundedCornerShape(14.dp)),
                colors = fieldColors(),
                shape = RoundedCornerShape(14.dp),
                minLines = 3,
            )

            Spacer(Modifier.height(16.dp))
            val ready = nb.name.trim().isNotEmpty() && nb.instructions.trim().isNotEmpty()
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(22.dp))
                    .background(WiBlueAccent.copy(alpha = if (ready) 1f else 0.5f))
                    .clickable(enabled = ready, onClick = onCreate)
                    .padding(15.dp),
                horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(Icons.Filled.AutoAwesome, contentDescription = null, tint = Color.White, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(9.dp))
                Text("Create & run brief", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 16.sp)
            }
        }
    }
}

@Composable
private fun SectionLabel(text: String, tint: Color = WiInkFaint) {
    Text(text.uppercase(), color = tint, fontWeight = FontWeight.Black, fontSize = 11.sp, letterSpacing = 0.8.sp, modifier = Modifier.padding(bottom = 9.dp))
}

@Composable
private fun FieldLabel(text: String) {
    Text(text, color = WiGreenAccent, fontWeight = FontWeight.Bold, fontSize = 12.sp, modifier = Modifier.padding(bottom = 7.dp))
}

@Composable
private fun ChipRow(content: @Composable androidx.compose.foundation.layout.RowScope.() -> Unit) {
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), content = content)
}

@Composable
private fun Chip(label: String, selected: Boolean, selectedBg: Color, onClick: () -> Unit) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(50))
            .background(if (selected) selectedBg else Color.White)
            .border(1.5.dp, if (selected) selectedBg else Color(0x24102436), RoundedCornerShape(50))
            .clickable(onClick = onClick)
            .padding(13.dp, 8.dp),
    ) {
        Text(label, color = if (selected) Color.White else WiInk, fontWeight = FontWeight.SemiBold, fontSize = 13.sp)
    }
}

@Composable
private fun CustomBriefListRow(brief: CustomBriefUi, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(15.dp))
            .background(WiBlueChip)
            .clickable(onClick = onClick)
            .padding(14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(modifier = Modifier.size(34.dp).clip(RoundedCornerShape(10.dp)).background(Color(0xFFDBE8FB)), contentAlignment = Alignment.Center) {
            Icon(Icons.Filled.Description, contentDescription = null, tint = WiBlueAccent, modifier = Modifier.size(17.dp))
        }
        Spacer(Modifier.width(12.dp))
        Text(brief.label, color = WiInk, fontWeight = FontWeight.Bold, fontSize = 15.sp, modifier = Modifier.weight(1f))
        Box(modifier = Modifier.clip(RoundedCornerShape(50)).background(Color(0xFFDBE8FB)).padding(9.dp, 4.dp)) {
            Text("CUSTOM", color = WiBlueAccent, fontWeight = FontWeight.Black, fontSize = 10.sp)
        }
    }
}

@Composable
private fun GalleryCategory(title: String, content: @Composable androidx.compose.foundation.layout.RowScope.() -> Unit) {
    SectionLabel(title)
    Row(horizontalArrangement = Arrangement.spacedBy(11.dp), content = content)
    Spacer(Modifier.height(16.dp))
}

@Composable
private fun GalleryTile(label: String, icon: ImageVector, iconBg: Color, iconTint: Color, modifier: Modifier, onClick: () -> Unit) {
    Column(
        modifier = modifier
            .clip(RoundedCornerShape(16.dp))
            .background(Color.White)
            .clickable(onClick = onClick)
            .padding(14.dp),
    ) {
        Box(modifier = Modifier.size(34.dp).clip(RoundedCornerShape(10.dp)).background(iconBg), contentAlignment = Alignment.Center) {
            Icon(icon, contentDescription = null, tint = iconTint, modifier = Modifier.size(18.dp))
        }
        Spacer(Modifier.height(10.dp))
        Text(label, color = WiInk, fontWeight = FontWeight.Bold, fontSize = 14.sp, lineHeight = 17.sp)
    }
}

@Composable
private fun fieldColors() = TextFieldDefaults.colors(
    focusedContainerColor = Color.White,
    unfocusedContainerColor = Color.White,
    focusedIndicatorColor = Color.Transparent,
    unfocusedIndicatorColor = Color.Transparent,
)
