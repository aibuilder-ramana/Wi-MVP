package com.wi.app.ui.screens

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import com.wi.app.R
import com.wi.app.ui.components.DotPulse
import com.wi.app.ui.theme.WiGreenDot
import com.wi.app.ui.theme.WiSplashBg

/** Screen 1: Splash — plays the transition gif, freezes to the logo, then auto-advances. */
@Composable
fun SplashScreen(splashFrozen: Boolean, onTap: () -> Unit) {
    BoxWithConstraints(
        modifier = Modifier
            .fillMaxSize()
            .background(WiSplashBg)
            .clickable(onClick = onTap),
    ) {
        Box(modifier = Modifier.fillMaxSize()) {
            Box(modifier = Modifier.align(Alignment.Center)) {
                if (!splashFrozen) {
                    AsyncImage(
                        model = "android.resource://com.wi.app/${R.raw.wi_transition}",
                        contentDescription = "We + Ai becomes Wi",
                        modifier = Modifier
                            .fillMaxWidth(0.88f)
                            .padding(horizontal = 24.dp),
                        contentScale = ContentScale.FillWidth,
                    )
                } else {
                    Image(
                        painter = painterResource(R.drawable.wi_logo),
                        contentDescription = "Wi",
                        modifier = Modifier.fillMaxWidth(0.52f),
                        contentScale = ContentScale.FillWidth,
                    )
                }
            }
            Box(modifier = Modifier.align(Alignment.BottomCenter).padding(bottom = 88.dp)) {
                DotPulse(color = WiGreenDot)
            }
        }
    }
}
