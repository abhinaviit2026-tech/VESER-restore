package com.hedremo.jarvisremote.ui.components

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Scaffold
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.navigation.NavController
import com.hedremo.jarvisremote.ui.backgrounds.ParticleTorusBackground
import com.hedremo.jarvisremote.ui.backgrounds.RayShaderBackground
import com.hedremo.jarvisremote.ui.theme.JarvisCyan

/** Home screen chrome: animated particle/torus field background. */
@Composable
fun HomeBackgroundScaffold(
    bottomBar: @Composable () -> Unit = {},
    content: @Composable () -> Unit
) {
    Scaffold(
        containerColor = Color.Transparent,
        bottomBar = bottomBar
    ) { padding ->
        Box(modifier = Modifier.fillMaxSize()) {
            ParticleTorusBackground(modifier = Modifier.fillMaxSize())
            Box(modifier = Modifier.fillMaxSize().padding(padding)) {
                content()
            }
        }
    }
}

/** Secondary-screen chrome: corner ray-shader background used everywhere except Home. */
@Composable
fun RaysBackgroundScaffold(
    bottomBar: @Composable () -> Unit = {},
    content: @Composable () -> Unit
) {
    Scaffold(
        containerColor = Color.Transparent,
        bottomBar = bottomBar
    ) { padding ->
        Box(modifier = Modifier.fillMaxSize()) {
            RayShaderBackground(modifier = Modifier.fillMaxSize())
            Box(modifier = Modifier.fillMaxSize().padding(padding)) {
                content()
            }
        }
    }
}

/**
 * Secondary-screen chrome with only a back button (no bottom nav). Used on every screen except
 * Home — Home owns the dock; everything else just navigates back.
 */
@Composable
fun BackScaffold(
    navController: NavController,
    content: @Composable () -> Unit
) {
    Scaffold(containerColor = Color.Transparent) { padding ->
        Box(modifier = Modifier.fillMaxSize()) {
            RayShaderBackground(modifier = Modifier.fillMaxSize())
            Box(modifier = Modifier.fillMaxSize().padding(padding)) {
                content()
            }
            IconButton(
                onClick = { navController.popBackStack() },
                modifier = Modifier.align(Alignment.TopStart).padding(8.dp)
            ) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = JarvisCyan)
            }
        }
    }
}
