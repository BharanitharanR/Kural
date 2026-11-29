package com.kural.app.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

val Terracotta = Color(0xFFB8462E)
val Paper = Color(0xFFF7F2E8)
val Ink = Color(0xFF231F1A)
val Leaf = Color(0xFF2F6B3A)
val Mist = Color(0xFFEDE5D6)

private val colors = lightColorScheme(
    primary = Terracotta,
    onPrimary = Color.White,
    secondary = Leaf,
    onSecondary = Color.White,
    background = Paper,
    onBackground = Ink,
    surface = Color.White,
    onSurface = Ink,
    surfaceVariant = Mist,
    onSurfaceVariant = Color(0xFF5A5148),
)

/** Large type throughout: the people using Kural may not read small text easily. */
private val type = Typography(
    displaySmall = TextStyle(fontSize = 44.sp, fontWeight = FontWeight.Black, letterSpacing = 6.sp),
    headlineSmall = TextStyle(fontSize = 28.sp, fontWeight = FontWeight.SemiBold, lineHeight = 36.sp),
    titleLarge = TextStyle(fontSize = 26.sp, fontWeight = FontWeight.SemiBold, lineHeight = 34.sp),
    bodyLarge = TextStyle(fontSize = 24.sp, lineHeight = 34.sp),
    bodyMedium = TextStyle(fontSize = 20.sp, lineHeight = 28.sp),
    labelLarge = TextStyle(fontSize = 24.sp, fontWeight = FontWeight.Bold),
)

@Composable
fun KuralTheme(content: @Composable () -> Unit) =
    MaterialTheme(colorScheme = colors, typography = type, content = content)
