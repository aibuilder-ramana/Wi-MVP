package com.wi.app.ui.screens

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.ChatBubble
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.R
import com.wi.app.state.CoolThread
import com.wi.app.state.LiveThread
import com.wi.app.state.Tab
import com.wi.app.state.WiUiState
import com.wi.app.ui.components.ChatBubble
import com.wi.app.ui.components.DotPulse
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiGreenDot
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkFaintest
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiPurpleAccentLight
import com.wi.app.ui.theme.WiScreenBg

/** Screen 6: Home — header + two tabs + bottom nav (docs/screens.md §6). */
@Composable
fun HomeScreen(
    state: WiUiState,
    onPickAssistant: () -> Unit,
    onPickChats: () -> Unit,
    onOpenImport: () -> Unit,
    onSparkleClick: () -> Unit,
) {
    Column(modifier = Modifier.fillMaxSize().background(WiScreenBg)) {
        HomeHeader(name = state.name)

        Box(modifier = Modifier.weight(1f)) {
            when (state.tab) {
                Tab.ASSISTANT -> AssistantTab(state, onOpenImport = onOpenImport)
                Tab.CHATS -> ChatsTab()
            }
        }

        if (state.tab == Tab.ASSISTANT) {
            InputBar(onSparkleClick = onSparkleClick)
        }

        BottomNav(tab = state.tab, onPickAssistant = onPickAssistant, onPickChats = onPickChats)
    }
}

@Composable
private fun HomeHeader(name: String) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 22.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Image(painter = painterResource(R.drawable.wi_logo), contentDescription = "Wi", modifier = Modifier.height(30.dp))
        Spacer(Modifier.width(10.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(modifier = Modifier.size(8.dp).background(WiGreenDot, CircleShape))
            Spacer(Modifier.width(6.dp))
            Text("ready", color = WiGreenAccent, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
        }
        Spacer(Modifier.weight(1f))
        Icon(Icons.Filled.MoreVert, contentDescription = null, tint = WiInk)
        Spacer(Modifier.width(14.dp))
        Box(
            modifier = Modifier
                .size(40.dp)
                .clip(CircleShape)
                .background(Brush.linearGradient(listOf(Color(0xFF4F8BFF), Color(0xFF8A4FD6)))),
            contentAlignment = Alignment.Center,
        ) {
            Text((name.trim().firstOrNull() ?: 'R').uppercaseChar().toString(), color = Color.White, fontWeight = FontWeight.Bold)
        }
    }
}

@Composable
private fun AssistantTab(state: WiUiState, onOpenImport: () -> Unit) {
    LazyColumn(modifier = Modifier.fillMaxSize().padding(horizontal = 22.dp)) {
        if (!state.imported) {
            item {
                Spacer(Modifier.height(6.dp))
                PersonalizePromoCard(onClick = onOpenImport)
            }
        }
        item {
            Spacer(Modifier.height(6.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Image(painter = painterResource(R.drawable.wi_logo), contentDescription = "Wi", modifier = Modifier.size(20.dp))
                Spacer(Modifier.width(10.dp))
                Text("WI", color = WiInkFaint, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
            }
            Spacer(Modifier.height(10.dp))
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(topStart = 22.dp, topEnd = 22.dp, bottomStart = 8.dp, bottomEnd = 22.dp))
                    .background(Color.White)
                    .padding(horizontal = 22.dp, vertical = 20.dp),
            ) {
                Text(
                    "Hey ${state.name.trim().ifEmpty { "there" }}! I'm Wi, your personal AI assistant.\n\nHow can I help? Ask me anything.",
                    color = WiInk,
                    fontWeight = FontWeight.Medium,
                    fontSize = 19.sp,
                    lineHeight = 28.sp,
                )
            }
            Spacer(Modifier.height(16.dp))
        }
        items(state.messages) { msg ->
            ChatBubble(msg, modifier = Modifier.fillMaxWidth().padding(bottom = 16.dp))
        }
        if (state.thinking) {
            item {
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(topStart = 22.dp, topEnd = 22.dp, bottomStart = 8.dp, bottomEnd = 22.dp))
                        .background(Color.White)
                        .padding(horizontal = 20.dp, vertical = 18.dp),
                ) {
                    DotPulse(color = Color(0xFFB7C08F), dotSize = 8.dp)
                }
                Spacer(Modifier.height(16.dp))
            }
        }
        item { Spacer(Modifier.height(12.dp)) }
    }
}

@Composable
private fun PersonalizePromoCard(onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(22.dp))
            .background(Brush.linearGradient(listOf(Color(0xFFEFEAFB), Color(0xFFE4ECFB))))
            .clickable(onClick = onClick)
            .padding(18.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .size(52.dp)
                .clip(RoundedCornerShape(15.dp))
                .background(Brush.linearGradient(listOf(Color(0xFF8A4FD6), Color(0xFF6A5AE0)))),
            contentAlignment = Alignment.Center,
        ) {
            Icon(Icons.Filled.Description, contentDescription = null, tint = Color.White)
        }
        Spacer(Modifier.width(15.dp))
        Text(
            "Personalize Wi, by importing your messages & contacts",
            color = WiInkFaint,
            fontSize = 15.sp,
            lineHeight = 20.sp,
            modifier = Modifier.weight(1f),
        )
        Icon(Icons.Filled.ChevronRight, contentDescription = null, tint = WiPurpleAccentLight)
    }
    Spacer(Modifier.height(4.dp))
}

@Composable
private fun ChatsTab() {
    LazyColumn(modifier = Modifier.fillMaxSize().padding(horizontal = 22.dp, vertical = 18.dp)) {
        item {
            Text("BREWING", color = WiInkFaintest, fontWeight = FontWeight.Bold, fontSize = 12.sp, letterSpacing = 1.sp)
            Spacer(Modifier.height(12.dp))
        }
        items(com.wi.app.state.LIVE_THREADS) { thread -> LiveThreadCard(thread); Spacer(Modifier.height(14.dp)) }
        item {
            Spacer(Modifier.height(8.dp))
            Text("COOLING", color = WiInkFaintest, fontWeight = FontWeight.Bold, fontSize = 12.sp, letterSpacing = 1.sp)
            Spacer(Modifier.height(12.dp))
        }
        items(com.wi.app.state.COOL_THREADS) { thread -> CoolThreadCard(thread); Spacer(Modifier.height(14.dp)) }
    }
}

@Composable
private fun LiveThreadCard(thread: LiveThread) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(Color.White)
            .padding(horizontal = 18.dp, vertical = 16.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Row(
                modifier = Modifier.clip(RoundedCornerShape(50)).background(WiPrimaryButtonBg.copy(alpha = 0.15f)).padding(horizontal = 10.dp, vertical = 5.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(modifier = Modifier.size(7.dp).background(WiGreenDot, CircleShape))
                Spacer(Modifier.width(6.dp))
                Text("LIVE", color = WiGreenAccent, fontWeight = FontWeight.Black, fontSize = 11.sp)
            }
            Spacer(Modifier.width(10.dp))
            Text(thread.meta, color = WiInkFaint, fontSize = 13.sp)
        }
        Spacer(Modifier.height(12.dp))
        Text(thread.title, fontWeight = FontWeight.Bold, fontSize = 20.sp, color = WiInk)
        Spacer(Modifier.height(8.dp))
        Text("You: \"${thread.quote}\"", color = WiInkFaint, fontSize = 15.sp)
        Spacer(Modifier.height(14.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            thread.people.forEachIndexed { i, p ->
                Box(
                    modifier = Modifier
                        .offset(x = if (i == 0) 0.dp else (-8).dp)
                        .size(30.dp)
                        .clip(CircleShape)
                        .background(Color(p.colorHex))
                        .border(2.dp, Color.White, CircleShape),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(p.initial, color = Color.White, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                }
            }
            Spacer(Modifier.weight(1f))
            Icon(Icons.Filled.AutoAwesome, contentDescription = null, tint = WiPurpleAccentLight, modifier = Modifier.size(16.dp))
            Spacer(Modifier.width(6.dp))
            Text("+1 suggested", color = WiPurpleAccentLight, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
        }
    }
}

@Composable
private fun CoolThreadCard(thread: CoolThread) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(Color(0xFFFBFAF6))
            .padding(horizontal = 18.dp, vertical = 15.dp),
    ) {
        Text(thread.meta, color = WiInkFaint, fontSize = 13.sp)
        Spacer(Modifier.height(8.dp))
        Text(thread.title, fontWeight = FontWeight.Bold, fontSize = 18.sp, color = Color(0xFF3D4750))
        Spacer(Modifier.height(6.dp))
        Text("You: \"${thread.quote}\"", color = WiInkFaint, fontSize = 14.sp)
    }
}

@Composable
private fun InputBar(onSparkleClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 20.dp, vertical = 10.dp)
            .clip(RoundedCornerShape(30.dp))
            .background(Color.White)
            .padding(start = 22.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text("Ask Wi anything", color = WiInkFaintest, fontSize = 17.sp, modifier = Modifier.weight(1f))
        Box(
            modifier = Modifier.size(46.dp).clip(CircleShape).background(Color(0xFFEAF3D6)),
            contentAlignment = Alignment.Center,
        ) {
            Icon(Icons.Filled.Mic, contentDescription = "Voice input", tint = WiGreenAccent)
        }
        Spacer(Modifier.width(9.dp))
        Box(
            modifier = Modifier
                .size(46.dp)
                .clip(CircleShape)
                .background(Brush.linearGradient(listOf(Color(0xFF4F8BFF), Color(0xFF2D6FDB))))
                .clickable(onClick = onSparkleClick),
            contentAlignment = Alignment.Center,
        ) {
            Icon(Icons.Filled.AutoAwesome, contentDescription = "Wi Briefs", tint = Color.White)
        }
    }
}

@Composable
private fun BottomNav(tab: Tab, onPickAssistant: () -> Unit, onPickChats: () -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = 12.dp),
        horizontalArrangement = Arrangement.Center,
    ) {
        NavCircle(selected = tab == Tab.ASSISTANT, onClick = onPickAssistant) {
            Image(painter = painterResource(R.drawable.wi_logo), contentDescription = "Assistant", modifier = Modifier.size(34.dp))
        }
        Spacer(Modifier.width(40.dp))
        NavCircle(selected = tab == Tab.CHATS, onClick = onPickChats) {
            Icon(Icons.Filled.ChatBubble, contentDescription = "Chats", tint = com.wi.app.ui.theme.WiPrimaryButtonText, modifier = Modifier.size(28.dp))
        }
    }
}

@Composable
private fun NavCircle(selected: Boolean, onClick: () -> Unit, content: @Composable () -> Unit) {
    Box(
        modifier = Modifier
            .size(62.dp)
            .clip(CircleShape)
            .background(WiPrimaryButtonBg.copy(alpha = if (selected) 1f else 0.45f))
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
        content = { content() },
    )
}
