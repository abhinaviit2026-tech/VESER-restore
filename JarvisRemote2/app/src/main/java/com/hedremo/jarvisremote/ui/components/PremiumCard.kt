package com.hedremo.jarvisremote.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.hedremo.jarvisremote.ui.theme.JarvisBgCard
import com.hedremo.jarvisremote.ui.theme.JarvisBgSurface
import com.hedremo.jarvisremote.ui.theme.JarvisCyan

/**
 * Flat, solid, premium card — no frosted glass / translucency. A hairline accent border when
 * [accent] is set. Replaces the old translucent JarvisCard look.
 */
@Composable
fun PremiumCard(
    modifier: Modifier = Modifier,
    accent: Boolean = false,
    onClick: (() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit
) {
    Card(
        modifier = if (onClick != null) modifier.clickable(onClick = onClick) else modifier,
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(
            containerColor = if (accent) JarvisBgSurface else JarvisBgCard
        ),
        border = if (accent) BorderStroke(1.dp, JarvisCyan.copy(alpha = 0.4f)) else null,
        content = content
    )
}
