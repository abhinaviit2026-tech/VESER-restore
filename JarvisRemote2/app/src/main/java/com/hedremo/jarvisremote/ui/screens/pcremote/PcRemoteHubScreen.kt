package com.hedremo.jarvisremote.ui.screens.pcremote

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.navigation.NavController
import android.content.Intent
import com.hedremo.jarvisremote.AtlasActivity
import com.hedremo.jarvisremote.VoiceActivity
import com.hedremo.jarvisremote.ScreenMirrorActivity
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import com.hedremo.jarvisremote.ui.components.BackScaffold
import com.hedremo.jarvisremote.ui.components.JarvisCard
import com.hedremo.jarvisremote.ui.navigation.Destination
import com.hedremo.jarvisremote.ui.theme.TextDim
import com.hedremo.jarvisremote.ui.theme.TextPrimary

@Composable
fun PcRemoteHubScreen(navController: NavController, onOpenSwiggy: () -> Unit) {
    val context = LocalContext.current

    BackScaffold(navController) {
        Column(modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("PC REMOTE CONTROL", color = TextDim, style = androidx.compose.material3.MaterialTheme.typography.labelSmall)

            JarvisCard(onClick = { context.startActivity(Intent(context, ScreenMirrorActivity::class.java)) }) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("🖥  Screen Mirror", color = TextPrimary)
                    Text("Live mirror + touch/keyboard control", color = TextDim)
                }
            }
            JarvisCard(onClick = { context.startActivity(Intent(context, AtlasActivity::class.java)) }) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("Atlas", color = TextPrimary)
                    Text("Maps and PC route handoff", color = TextDim)
                }
            }
            JarvisCard(onClick = onOpenSwiggy) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("Swiggy", color = TextPrimary)
                    Text("Open the PC Swiggy workspace", color = TextDim)
                }
            }
            JarvisCard(onClick = { context.startActivity(Intent(context, VoiceActivity::class.java)) }) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("PC voice", color = TextPrimary)
                    Text("Talk to VESER on your PC", color = TextDim)
                }
            }
            JarvisCard(onClick = { navController.navigate(Destination.PcChat.route) }) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("PC chat", color = TextPrimary)
                    Text("Send commands to VESER on your PC", color = TextDim)
                }
            }
            JarvisCard(onClick = { navController.navigate(Destination.Apps.route) }) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("📱  Apps", color = TextPrimary)
                    Text("Open/close apps on the PC", color = TextDim)
                }
            }
            JarvisCard(onClick = { navController.navigate(Destination.Music.route) }) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("🎵  Music", color = TextPrimary)
                    Text("Playback + mood-based suggestions", color = TextDim)
                }
            }
            JarvisCard(onClick = { navController.navigate(Destination.Connection.route) }) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("🔌  Connection", color = TextPrimary)
                    Text("View connection status", color = TextDim)
                }
            }
            JarvisCard(onClick = { navController.navigate(Destination.History.route) }) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("🕓  History", color = TextPrimary)
                    Text("Past commands & replies", color = TextDim)
                }
            }
        }
    }
}
