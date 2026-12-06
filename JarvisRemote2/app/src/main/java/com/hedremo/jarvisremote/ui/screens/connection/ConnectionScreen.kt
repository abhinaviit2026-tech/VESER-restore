package com.hedremo.jarvisremote.ui.screens.connection

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedTextField
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.platform.LocalContext
import com.hedremo.jarvisremote.model.PreferencesManager
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import androidx.compose.material3.Text
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.navigation.NavController
import com.hedremo.jarvisremote.network.NetworkManager
import com.hedremo.jarvisremote.ui.components.JarvisCard
import com.hedremo.jarvisremote.ui.components.BackScaffold
import com.hedremo.jarvisremote.ui.theme.JarvisCyan
import com.hedremo.jarvisremote.ui.theme.TextDim
import com.hedremo.jarvisremote.ui.theme.TextPrimary

@Composable
fun ConnectionScreen(navController: NavController) {
    val context = LocalContext.current
    val prefs = remember(context) { PreferencesManager(context.applicationContext) }
    val scope = rememberCoroutineScope()
    var host by rememberSaveable { mutableStateOf("") }
    var code by rememberSaveable { mutableStateOf("") }
    var result by remember { mutableStateOf("") }
    var connected by remember { mutableStateOf(NetworkManager.isConnected) }
    var busy by remember { mutableStateOf(false) }
    LaunchedEffect(prefs) {
        val config = prefs.configFlow.first()
        host = if (config.mode.name == "REMOTE") config.remoteUrl.ifBlank { config.address } else config.address
        NetworkManager.applyConnection(config)
        connected = NetworkManager.ping()
    }
    BackScaffold(navController) {
        Column(modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("CONNECTION", color = TextDim, style = androidx.compose.material3.MaterialTheme.typography.labelSmall)
            JarvisCard {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Mode: ${NetworkManager.mode}", color = TextPrimary)
                    Text("Address: ${NetworkManager.serverAddress}", color = TextPrimary)
                    Text("Status: ${if (connected) "Connected" else "Disconnected"}", color = TextPrimary)
                }
            }
            OutlinedTextField(
                value = host, onValueChange = { host = it }, label = { Text("PC address") },
                modifier = Modifier.fillMaxWidth(), singleLine = true,
            )
            OutlinedTextField(
                value = code, onValueChange = { code = it.filter(Char::isDigit).take(6) },
                label = { Text("Six-digit pairing code") }, modifier = Modifier.fillMaxWidth(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), singleLine = true,
            )
            Button(
                enabled = code.length == 6 && host.isNotBlank() && !busy,
                onClick = {
                    scope.launch {
                        busy = true
                        try {
                            val saved = prefs.configFlow.first()
                            val address = host.trim()
                            val config = if (saved.mode.name == "REMOTE") saved.copy(remoteUrl = address)
                                else saved.copy(address = address)
                            NetworkManager.pair(config.resolvedUrl, code, android.os.Build.MODEL).fold(
                                onSuccess = { token ->
                                    val paired = config.copy(authToken = token, autoConnect = true)
                                    prefs.save(paired)
                                    NetworkManager.applyConnection(paired)
                                    connected = NetworkManager.ping()
                                    code = ""
                                    result = if (connected) "Paired and connected" else "Pairing saved. Recheck the PC connection."
                                },
                                onFailure = { result = it.message ?: "Pairing failed" },
                            )
                        } finally { busy = false }
                    }
                },
            ) { Text("Pair PC") }
            if (result.isNotBlank()) Text(result, color = TextPrimary)
            Button(
                onClick = { navController.popBackStack() },
                modifier = Modifier.fillMaxWidth(),
                colors = ButtonDefaults.buttonColors(containerColor = JarvisCyan)
            ) { Text("Back") }
        }
    }
}
