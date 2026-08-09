package com.wi.app.ui.theme

import androidx.compose.material3.Typography
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

// The design uses Google Fonts "Poppins" (400/500/600/700/800). Swapping in
// the real Poppins family via the Downloadable Fonts API is a follow-up —
// this uses the system default so the app runs with no extra setup for now.
val WiFontFamily = FontFamily.Default

val WiTypography = Typography(
    headlineLarge = TextStyle(fontFamily = WiFontFamily, fontWeight = FontWeight.ExtraBold, fontSize = 34.sp, letterSpacing = (-0.5).sp),
    headlineMedium = TextStyle(fontFamily = WiFontFamily, fontWeight = FontWeight.ExtraBold, fontSize = 30.sp, letterSpacing = (-0.5).sp),
    bodyLarge = TextStyle(fontFamily = WiFontFamily, fontWeight = FontWeight.Normal, fontSize = 17.sp, lineHeight = 25.sp),
    bodyMedium = TextStyle(fontFamily = WiFontFamily, fontWeight = FontWeight.Normal, fontSize = 15.sp, lineHeight = 21.sp),
    labelLarge = TextStyle(fontFamily = WiFontFamily, fontWeight = FontWeight.SemiBold, fontSize = 16.sp),
    labelMedium = TextStyle(fontFamily = WiFontFamily, fontWeight = FontWeight.SemiBold, fontSize = 13.sp),
)
