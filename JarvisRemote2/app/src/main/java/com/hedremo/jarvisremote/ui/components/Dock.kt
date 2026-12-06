package com.hedremo.jarvisremote.ui.components

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/**
 * macOS-style dock, ported from the provided dock.css / dock.jsx. A floating, centered dark panel
 * of rounded items; the pressed item magnifies. Used only on Home.
 */

// Palette straight from dock.css
private val DockPanelBg = Color(0xFF120F17)
private val DockBorder = Color(0xFF222222)

data class DockAction(val emoji: String, val label: String, val onClick: () -> Unit)

@Composable
fun Dock(items: List<DockAction>, modifier: Modifier = Modifier) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(16.dp))
            .background(DockPanelBg)
            .border(BorderStroke(1.dp, DockBorder), RoundedCornerShape(16.dp))
            .padding(horizontal = 8.dp, vertical = 8.dp)
    ) {
        Row(
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalAlignment = Alignment.Bottom
        ) {
            items.forEach { DockItem(it) }
        }
    }
}

@Composable
private fun DockItem(action: DockAction) {
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    // Magnify on press (touch analog of the dock's hover magnification).
    val size by animateFloatAsState(
        targetValue = if (pressed) 62f else 50f,
        animationSpec = spring(dampingRatio = 0.55f, stiffness = 500f),
        label = "dockSize"
    )

    Box(contentAlignment = Alignment.Center) {
        Box(
            modifier = Modifier
                .size(size.dp)
                .clip(RoundedCornerShape(10.dp))
                .background(DockPanelBg)
                .border(BorderStroke(1.dp, DockBorder), RoundedCornerShape(10.dp))
                .clickable(interactionSource = interaction, indication = null) { action.onClick() },
            contentAlignment = Alignment.Center
        ) {
            Text(action.emoji, fontSize = 22.sp)
        }
    }
}
