package com.wi.app.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable

private val WiColorScheme = lightColorScheme(
    primary = WiPrimaryButtonBg,
    onPrimary = WiPrimaryButtonText,
    background = WiScreenBg,
    surface = WiScreenBg,
    onBackground = WiInk,
    onSurface = WiInk,
)

// The source design has no dark variant, so this theme is always light,
// regardless of the device's system setting.
@Composable
fun WiTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = WiColorScheme,
        typography = WiTypography,
        content = content,
    )
}
