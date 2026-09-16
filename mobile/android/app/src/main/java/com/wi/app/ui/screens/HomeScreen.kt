package com.wi.app.ui.screens

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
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
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.Forum
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.lazy.rememberLazyListState
import com.wi.app.R
import com.wi.app.state.Tab
import com.wi.app.state.WiUiState
import com.wi.app.ui.components.ChatBubble
import com.wi.app.ui.components.DotPulse
import com.wi.app.ui.theme.WiBorder
import com.wi.app.ui.theme.WiGreenAccent
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiInkFaint
import com.wi.app.ui.theme.WiInkFaintest
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiScreenBg

/** Screen 6: Home — header + two tabs + bottom nav (docs/screens.md §6). */
@Composable
fun HomeScreen(
    state: WiUiState,
    chatState: com.wi.app.state.ChatUiState,
    onPickAssistant: () -> Unit,
    onPickChats: () -> Unit,
    onOpenImport: () -> Unit,
    onSparkleClick: () -> Unit,
    onAskInputChange: (String) -> Unit,
    onSubmitAsk: () -> Unit,
    onMicClick: () -> Unit,
    onRunCustom: (com.wi.app.state.CustomBriefUi) -> Unit,
    onRunDay: () -> Unit,
    onRunRecap: () -> Unit,
    onRunTravel: () -> Unit,
    onRunSpending: () -> Unit,
    onOpenGallery: () -> Unit,
    onOpenThread: (Long) -> Unit,
    onOpenNewChat: () -> Unit,
    onDecideApproval: (threadId: Long, approve: Boolean) -> Unit,
) {
    Column(modifier = Modifier.fillMaxSize().background(WiScreenBg)) {
        HomeHeader(name = state.name, onProfileClick = onOpenImport)
        androidx.compose.material3.HorizontalDivider(color = WiBorder)

        Box(modifier = Modifier.weight(1f)) {
            when (state.tab) {
                Tab.ASSISTANT -> AssistantTab(
                    state = state,
                    onRunCustom = onRunCustom,
                    onRunDay = onRunDay,
                    onRunRecap = onRunRecap,
                    onRunTravel = onRunTravel,
                    onRunSpending = onRunSpending,
                    onOpenGallery = onOpenGallery,
                )
                Tab.CHATS -> ChatsTab(
                    chatState = chatState,
                    onOpenThread = onOpenThread,
                    onOpenNewChat = onOpenNewChat,
                    onDecideApproval = onDecideApproval,
                )
            }
        }

        if (state.tab == Tab.ASSISTANT) {
            InputBar(
                value = state.askInput,
                onValueChange = onAskInputChange,
                onSubmit = onSubmitAsk,
                sendEnabled = !state.awaitingResponse,
                onMicClick = onMicClick,
                onSparkleClick = onSparkleClick,
            )
        }

        BottomNav(tab = state.tab, onPickAssistant = onPickAssistant, onPickChats = onPickChats)
    }
}

/** The avatar doubles as the "Personalize Wi" entry point — toggling data sources there
 *  replaces the old forced first-run import prompt (docs: no more blocking onboarding step). */
@Composable
private fun HomeHeader(name: String, onProfileClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(start = 22.dp, end = 22.dp, top = 16.dp, bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Image(painter = painterResource(R.drawable.wi_logo), contentDescription = "Wi", modifier = Modifier.height(62.dp))
        Spacer(Modifier.weight(1f))
        Box(
            modifier = Modifier
                .size(40.dp)
                .clip(CircleShape)
                .background(Brush.linearGradient(listOf(Color(0xFF4F8BFF), Color(0xFF8A4FD6))))
                .clickable(onClick = onProfileClick),
            contentAlignment = Alignment.Center,
        ) {
            Text((name.trim().firstOrNull() ?: 'R').uppercaseChar().toString(), color = Color.White, fontWeight = FontWeight.Bold)
        }
    }
}

@Composable
private fun AssistantTab(
    state: WiUiState,
    onRunCustom: (com.wi.app.state.CustomBriefUi) -> Unit,
    onRunDay: () -> Unit,
    onRunRecap: () -> Unit,
    onRunTravel: () -> Unit,
    onRunSpending: () -> Unit,
    onOpenGallery: () -> Unit,
) {
    Column(modifier = Modifier.fillMaxSize()) {
        val listState = rememberLazyListState()
        // header(1) + messages + thinking-dots(0 or 1) + trailing spacer(1) —
        // the index of that trailing spacer is always the true bottom.
        val bottomIndex = 1 + state.messages.size + (if (state.thinking) 1 else 0)
        // Re-fires on every new message AND on every streamed delta (the last
        // message's text growing word-by-word), so the view follows the
        // reply as it's typed rather than only jumping down once it's
        // finished — same "stays pinned to the newest content" feel as
        // ChatGPT. Keying on size+thinking+lastText (not the message list
        // itself) keeps this from re-triggering on unrelated recompositions.
        // Instant, not animated: an animation restarting on every single
        // streamed word (several times a second) fights itself and looks
        // jittery rather than smooth — a plain jump keeps the bottom
        // pinned cleanly as content grows.
        LaunchedEffect(state.messages.size, state.thinking, state.messages.lastOrNull()?.text) {
            listState.scrollToItem(bottomIndex)
        }
        LazyColumn(
            state = listState,
            modifier = Modifier.weight(1f).fillMaxWidth().padding(horizontal = 22.dp),
        ) {
            item {
                Spacer(Modifier.height(14.dp))
                Box(
                    modifier = Modifier
                        .size(44.dp)
                        .clip(CircleShape)
                        .background(Color.White)
                        .border(1.5.dp, Brush.linearGradient(listOf(Color(0xFF4F8BFF), Color(0xFF8A4FD6), WiPrimaryButtonBg)), CircleShape)
                        .padding(4.dp),
                ) {
                    Image(painter = painterResource(R.drawable.wi_logo), contentDescription = "Wi", modifier = Modifier.fillMaxSize())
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
                        fontWeight = FontWeight.Bold,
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
        // Pinned below the scrollable conversation, just above the input bar (not a list item)
        // so opening it never inserts itself between existing messages.
        if (state.briefMenu) {
            Box(modifier = Modifier.padding(horizontal = 22.dp, vertical = 12.dp)) {
                BriefMenu(
                    customBriefs = state.customBriefs,
                    onRunCustom = onRunCustom,
                    onRunDay = onRunDay,
                    onRunRecap = onRunRecap,
                    onRunTravel = onRunTravel,
                    onRunSpending = onRunSpending,
                    onOpenGallery = onOpenGallery,
                )
            }
        }
    }
}

/** The Chats tab wires the real backend surface (threads, approvals, start flows). */
@Composable
private fun ChatsTab(
    chatState: com.wi.app.state.ChatUiState,
    onOpenThread: (Long) -> Unit,
    onOpenNewChat: () -> Unit,
    onDecideApproval: (threadId: Long, approve: Boolean) -> Unit,
) {
    com.wi.app.ui.chat.ChatListTab(
        chatState = chatState,
        onOpenThread = onOpenThread,
        onOpenNewChat = onOpenNewChat,
        onDecideApproval = onDecideApproval,
    )
}

@Composable
private fun InputBar(
    value: String,
    onValueChange: (String) -> Unit,
    onSubmit: () -> Unit,
    sendEnabled: Boolean,
    onMicClick: () -> Unit,
    onSparkleClick: () -> Unit,
) {
    val keyboardController = LocalSoftwareKeyboardController.current
    // A harmless place to send focus on submit. hide() alone doesn't reliably
    // keep the IME down while the text field still holds focus (Android tends
    // to re-show it), so focus has to actually move - but focusManager.
    // clearFocus() hands it to the next focusable view in the hierarchy (the
    // header's profile avatar), and the same Enter keypress that fired Send
    // goes on to activate whatever's now focused, which opened Personalize Wi.
    // Routing focus onto this zero-size, non-interactive sink instead avoids
    // landing on anything a stray key event could trigger.
    val focusSink = remember { FocusRequester() }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 20.dp, vertical = 10.dp)
            .clip(RoundedCornerShape(30.dp))
            .background(Color.White)
            .padding(start = 22.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(modifier = Modifier.weight(1f)) {
            if (value.isEmpty()) {
                Text("Ask Wi anything", color = WiInkFaintest, fontSize = 17.sp)
            }
            Box(
                modifier = Modifier
                    .size(0.dp)
                    .focusRequester(focusSink)
                    .focusable(),
            )
            // Typing is always allowed, including while a reply is in flight
            // (ChatGPT-style queueing of the *next* thought) — only the Send
            // affordance is gated. While a reply is pending, the field drops
            // its IME "Send" action (imeAction = None) so the keyboard can't
            // fire a submit on top of the in-flight one; WiViewModel.submitAsk
            // enforces the same guard server-side of this UI as a backstop.
            BasicTextField(
                value = value,
                onValueChange = onValueChange,
                singleLine = true,
                textStyle = TextStyle(fontSize = 17.sp, color = WiInk),
                cursorBrush = SolidColor(WiInk),
                keyboardOptions = KeyboardOptions(imeAction = if (sendEnabled) ImeAction.Send else ImeAction.None),
                keyboardActions = KeyboardActions(onSend = {
                    if (sendEnabled) {
                        onSubmit()
                        // Dismiss on send - the reply streams into the
                        // conversation, not back into this field, so there's
                        // nothing left to type into until the next thought;
                        // keeping the keyboard up just eats screen space the
                        // reply needs.
                        focusSink.requestFocus()
                        keyboardController?.hide()
                    }
                }),
                modifier = Modifier.fillMaxWidth(),
            )
        }
        Box(
            modifier = Modifier
                .size(46.dp)
                .clip(CircleShape)
                .background(Color(0xFFEAF3D6))
                .clickable(onClick = onMicClick),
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
        NavCircle(selected = tab == Tab.ASSISTANT, bordered = true, onClick = onPickAssistant) {
            Image(painter = painterResource(R.drawable.wi_logo), contentDescription = "Assistant", modifier = Modifier.size(44.dp))
        }
        Spacer(Modifier.width(40.dp))
        NavCircle(selected = tab == Tab.CHATS, onClick = onPickChats) {
            Icon(Icons.Filled.Forum, contentDescription = "Chats", tint = com.wi.app.ui.theme.WiPrimaryButtonText, modifier = Modifier.size(30.dp))
        }
    }
}

@Composable
private fun NavCircle(selected: Boolean, onClick: () -> Unit, bordered: Boolean = false, content: @Composable () -> Unit) {
    Box(
        modifier = Modifier
            .size(60.dp)
            .clip(CircleShape)
            .background(WiPrimaryButtonBg.copy(alpha = if (selected) 1f else 0.45f))
            .then(if (bordered) Modifier.border(2.5.dp, com.wi.app.ui.theme.WiBlueAccent, CircleShape) else Modifier)
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
        content = { content() },
    )
}
