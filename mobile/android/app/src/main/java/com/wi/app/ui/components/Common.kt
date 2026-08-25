package com.wi.app.ui.components

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowForward
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wi.app.state.ChatMsg
import com.wi.app.ui.theme.WiInk
import com.wi.app.ui.theme.WiPrimaryButtonBg
import com.wi.app.ui.theme.WiPrimaryButtonText

private val WiGreenGradTop = Color(0xFF97C92A)
private val WiGreenGradBottom = Color(0xFF7EAA1D)

/** Primary CTA in the mockup's btn-primary style: green pill, navy text, soft glow. */
@Composable
fun PrimaryButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
) {
    val bg = if (enabled) {
        Brush.verticalGradient(listOf(WiGreenGradTop, WiGreenGradBottom))
    } else {
        Brush.verticalGradient(listOf(Color(0xFFE3E0D2), Color(0xFFD6D2C2)))
    }
    Box(
        modifier = modifier
            .height(56.dp)
            .shadow(if (enabled) 10.dp else 0.dp, RoundedCornerShape(28.dp), clip = false, spotColor = WiPrimaryButtonBg.copy(alpha = 0.35f))
            .clip(RoundedCornerShape(28.dp))
            .background(bg)
            .clickable(enabled = enabled, onClick = onClick)
            .padding(start = 26.dp, end = 10.dp),
        contentAlignment = Alignment.Center,
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
            Text(
                text,
                color = WiPrimaryButtonText,
                fontWeight = FontWeight.ExtraBold,
                fontSize = 15.sp,
                letterSpacing = 0.2.sp,
            )
            Spacer(12.dp)
            Box(
                modifier = Modifier
                    .size(36.dp)
                    .shadow(3.dp, CircleShape, clip = false, spotColor = WiPrimaryButtonText.copy(alpha = 0.3f))
                    .clip(CircleShape)
                    .background(Color.White),
                contentAlignment = Alignment.Center,
            ) {
                Icon(Icons.Filled.ArrowForward, contentDescription = null, tint = WiPrimaryButtonText, modifier = Modifier.size(19.dp))
            }
        }
    }
}

@Composable
fun Spacer(width: androidx.compose.ui.unit.Dp) {
    Box(modifier = Modifier.size(width, 0.dp))
}

/** Three dots that pulse in sequence — the splash screen and "thinking" indicator. */
@Composable
fun DotPulse(color: Color, dotSize: androidx.compose.ui.unit.Dp = 9.dp) {
    Row(horizontalArrangement = Arrangement.spacedBy(9.dp)) {
        repeat(3) { index ->
            val transition = rememberInfiniteTransition(label = "dot$index")
            val alpha by transition.animateFloat(
                initialValue = 0.3f,
                targetValue = 1f,
                animationSpec = infiniteRepeatable(
                    animation = tween(1200, delayMillis = index * 200, easing = LinearEasing),
                    repeatMode = RepeatMode.Reverse,
                ),
                label = "dotAlpha$index",
            )
            Box(
                modifier = Modifier
                    .size(dotSize)
                    .clip(CircleShape)
                    .background(color.copy(alpha = alpha)),
            )
        }
    }
}

/** A single chat bubble — user turns right/green, Wi turns left/white (docs/screens.md §6a). */
@Composable
fun ChatBubble(message: ChatMsg, modifier: Modifier = Modifier) {
    val isUser = message.role == "user"
    Row(modifier = modifier, horizontalArrangement = if (isUser) Arrangement.End else Arrangement.Start) {
        Box(
            modifier = Modifier
                .clip(
                    RoundedCornerShape(
                        topStart = 22.dp,
                        topEnd = 22.dp,
                        bottomStart = if (isUser) 22.dp else 8.dp,
                        bottomEnd = if (isUser) 8.dp else 22.dp,
                    ),
                )
                .background(if (isUser) WiPrimaryButtonBg else Color.White)
                .padding(horizontal = 18.dp, vertical = 15.dp),
        ) {
            Text(
                text = message.text,
                color = if (isUser) WiPrimaryButtonText else WiInk,
                fontSize = MaterialTheme.typography.bodyMedium.fontSize,
                lineHeight = MaterialTheme.typography.bodyMedium.lineHeight,
            )
        }
    }
}
