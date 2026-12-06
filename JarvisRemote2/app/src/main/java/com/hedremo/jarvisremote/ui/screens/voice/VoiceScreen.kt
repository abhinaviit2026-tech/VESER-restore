package com.hedremo.jarvisremote.ui.screens.voice

import android.content.Intent
import android.os.Build
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.MicOff
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.navigation.NavController
import com.hedremo.jarvisremote.service.VesperService
import com.hedremo.jarvisremote.ui.components.BackScaffold
import com.hedremo.jarvisremote.ui.components.JarvisCard
import com.hedremo.jarvisremote.ui.navigation.Destination
import com.hedremo.jarvisremote.ui.theme.JarvisCyan
import com.hedremo.jarvisremote.ui.theme.JarvisGreen
import com.hedremo.jarvisremote.ui.theme.JarvisRed
import com.hedremo.jarvisremote.ui.theme.TextDim
import com.hedremo.jarvisremote.ui.theme.TextPrimary

/**
 * Vesper has no on-screen conversation UI by design — it lives in the background and shows its
 * status in the notification bar. This screen is just the on/off switch and a pointer to Settings.
 */
@Composable
fun VoiceScreen(navController: NavController) {
    val context = LocalContext.current
    var running by remember { mutableStateOf(false) }

    BackScaffold(navController) {
        Column(
            modifier = Modifier.fillMaxSize().padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center
        ) {
            Icon(
                if (running) Icons.Filled.Mic else Icons.Filled.MicOff,
                contentDescription = null,
                tint = if (running) JarvisGreen else TextDim,
                modifier = Modifier.size(72.dp)
            )
            Text(
                if (running) "Vesper is listening" else "Vesper is off",
                color = if (running) JarvisGreen else TextDim,
                modifier = Modifier.padding(top = 16.dp),
                textAlign = TextAlign.Center
            )
            Text(
                "Tap Start, then just talk — Vesper listens silently (no beeps) and replies out loud. Status shows in the notification bar; there's no separate screen. Tap Stop when you're done.",
                color = TextDim,
                textAlign = TextAlign.Center,
                modifier = Modifier.padding(top = 8.dp)
            )

            Button(
                onClick = {
                    val intent = Intent(context, VesperService::class.java).apply {
                        action = if (running) VesperService.ACTION_STOP else VesperService.ACTION_START
                    }
                    if (running) {
                        context.startService(intent)
                    } else {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O)
                            ContextCompat.startForegroundService(context, intent)
                        else context.startService(intent)
                    }
                    running = !running
                },
                colors = ButtonDefaults.buttonColors(
                    containerColor = if (running) JarvisRed else JarvisGreen
                ),
                modifier = Modifier.padding(top = 32.dp)
            ) { Text(if (running) "Stop Vesper" else "Start Vesper") }

            JarvisCard(
                onClick = { navController.navigate(Destination.Settings.route) },
                modifier = Modifier.padding(top = 24.dp)
            ) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("⚙  Settings", color = TextPrimary)
                    Text("Set your Gemini API key & grant permissions", color = TextDim)
                }
            }
        }
    }
}
