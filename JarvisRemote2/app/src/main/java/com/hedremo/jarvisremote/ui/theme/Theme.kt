package com.hedremo.jarvisremote.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable

private val JarvisColorScheme = darkColorScheme(
    primary = JarvisCyan,
    onPrimary = JarvisBgDark,
    secondary = JarvisBlueLight,
    onSecondary = JarvisBgDark,
    background = JarvisBgDark,
    onBackground = TextPrimary,
    surface = JarvisBgCard,
    onSurface = TextPrimary,
    surfaceVariant = JarvisBgSurface,
    onSurfaceVariant = TextSecondary,
    error = JarvisRed,
    outline = CardStroke,
)

@Composable
fun JarvisRemoteTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit
) {
    MaterialTheme(
        colorScheme = JarvisColorScheme,
        typography = JarvisTypography,
        content = content
    )
}
