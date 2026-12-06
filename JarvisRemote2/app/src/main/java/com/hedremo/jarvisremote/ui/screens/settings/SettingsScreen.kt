package com.hedremo.jarvisremote.ui.screens.settings

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import com.hedremo.jarvisremote.notifications.NotificationInbox
import com.hedremo.jarvisremote.notifications.PocketSocial
import com.hedremo.jarvisremote.notifications.MessagingApp
import com.hedremo.jarvisremote.social.AndroidSocialBrowser
import com.hedremo.jarvisremote.social.SocialDirectory
import com.hedremo.jarvisremote.social.SocialLoginActivity
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.launch
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavController
import com.hedremo.jarvisremote.ui.components.JarvisCard
import com.hedremo.jarvisremote.ui.components.BackScaffold
import com.hedremo.jarvisremote.ui.theme.JarvisCyan
import com.hedremo.jarvisremote.ui.theme.JarvisGreen
import com.hedremo.jarvisremote.ui.theme.JarvisRed
import com.hedremo.jarvisremote.ui.theme.TextDim
import com.hedremo.jarvisremote.ui.theme.TextPrimary

@Composable
fun SettingsScreen(navController: NavController) {
    val viewModel: SettingsViewModel = viewModel()
    val state by viewModel.uiState.collectAsState()
    val context = LocalContext.current

    BackScaffold(navController) {
        Column(
            modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp)
        ) {
            Text("SETTINGS", color = TextDim, style = androidx.compose.material3.MaterialTheme.typography.labelSmall)

            JarvisCard {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text("Pocket Mode", color = TextPrimary)
                        Text(
                            "Keeps the Gemini Live voice session active for headset commands while the screen is locked.",
                            color = TextDim,
                            style = androidx.compose.material3.MaterialTheme.typography.labelSmall
                        )
                    }
                    Switch(
                        checked = state.pocketModeEnabled,
                        onCheckedChange = viewModel::setPocketMode
                    )
                }
            }

            PocketAccountCard(MessagingApp.WHATSAPP)
            PocketAccountCard(MessagingApp.INSTAGRAM)

            JarvisCard {
                Column(
                    modifier = Modifier.fillMaxWidth().padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(12.dp)
                    ) {
                        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text("Stealth Inbox", color = TextPrimary)
                            Text(
                                if (state.notificationAccessGranted) "Notification Access connected"
                                else "Notification Access required",
                                color = if (state.notificationAccessGranted) JarvisGreen else JarvisRed,
                                style = androidx.compose.material3.MaterialTheme.typography.labelSmall
                            )
                        }
                        Switch(
                            checked = state.stealthInboxEnabled,
                            onCheckedChange = viewModel::setStealthInbox
                        )
                    }
                    Text(
                        "Captures supported notifications silently. Notifications with a live Reply button stay available for Pocket Mode.",
                        color = TextDim,
                        style = androidx.compose.material3.MaterialTheme.typography.labelSmall
                    )
                    OutlinedButton(
                        onClick = { context.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("Open Notification Access") }
                }
            }

            // ── Gemini API key ──
            JarvisCard {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Gemini API Key", color = TextPrimary)
                    Text(
                        if (state.hasKey) "A key is saved (encrypted on-device)."
                        else "No key set — Vesper's voice needs this.",
                        color = if (state.hasKey) JarvisGreen else TextDim
                    )
                    OutlinedTextField(
                        value = state.apiKeyInput,
                        onValueChange = viewModel::onKeyInputChange,
                        label = { Text("Paste API key") },
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        modifier = Modifier.fillMaxWidth(),
                        colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = JarvisCyan)
                    )
                    Button(
                        onClick = { viewModel.saveKey() },
                        modifier = Modifier.fillMaxWidth(),
                        colors = ButtonDefaults.buttonColors(containerColor = JarvisCyan)
                    ) { Text("Save key") }
                    if (state.hasKey) {
                        OutlinedButton(onClick = { viewModel.clearKey() }, modifier = Modifier.fillMaxWidth()) {
                            Text("Remove key", color = JarvisRed)
                        }
                    }
                    state.status?.let { Text(it, color = TextDim) }
                    Text(
                        "Get a key at aistudio.google.com/apikey. It's stored encrypted via the Android Keystore and never leaves the device except to Google's API when you talk to Vesper.",
                        color = TextDim,
                        style = androidx.compose.material3.MaterialTheme.typography.labelSmall
                    )
                }
            }

            // ── YouTube Data API key ──
            JarvisCard {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("YouTube API Key", color = TextPrimary)
                    Text(
                        if (state.hasYtKey) "Saved — Vesper can play exact videos."
                        else "Optional — lets Vesper play the exact video instead of the results page.",
                        color = if (state.hasYtKey) JarvisGreen else TextDim
                    )
                    OutlinedTextField(
                        value = state.ytKeyInput,
                        onValueChange = viewModel::onYtKeyInputChange,
                        label = { Text("Paste YouTube Data API key") },
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        modifier = Modifier.fillMaxWidth(),
                        colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = JarvisCyan)
                    )
                    Button(
                        onClick = { viewModel.saveYtKey() },
                        modifier = Modifier.fillMaxWidth(),
                        colors = ButtonDefaults.buttonColors(containerColor = JarvisCyan)
                    ) { Text("Save YouTube key") }
                    Text(
                        "Free from console.cloud.google.com → enable 'YouTube Data API v3' → create an API key. Stored encrypted on-device.",
                        color = TextDim,
                        style = androidx.compose.material3.MaterialTheme.typography.labelSmall
                    )
                }
            }

            // ── Google Maps Platform key ──
            JarvisCard {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Google Maps / Places Key", color = TextPrimary)
                    Text(
                        if (state.hasMapsKey) "Saved - nearby place search is ready."
                        else "Optional - needed to name nearby shops and rank them by distance.",
                        color = if (state.hasMapsKey) JarvisGreen else TextDim
                    )
                    OutlinedTextField(
                        value = state.mapsKeyInput,
                        onValueChange = viewModel::onMapsKeyInputChange,
                        label = { Text("Paste Google Maps Platform API key") },
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        modifier = Modifier.fillMaxWidth(),
                        colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = JarvisCyan)
                    )
                    Button(
                        onClick = { viewModel.saveMapsKey() },
                        modifier = Modifier.fillMaxWidth(),
                        colors = ButtonDefaults.buttonColors(containerColor = JarvisCyan)
                    ) { Text("Save Maps key") }
                    if (state.hasMapsKey) {
                        OutlinedButton(onClick = { viewModel.clearMapsKey() }, modifier = Modifier.fillMaxWidth()) {
                            Text("Remove Maps key", color = JarvisRed)
                        }
                    }
                    Text(
                        "Enable Places API (New) for spoken nearby results. Turn-by-turn navigation uses the installed Google Maps app.",
                        color = TextDim,
                        style = androidx.compose.material3.MaterialTheme.typography.labelSmall
                    )
                }
            }

            // ── Permission shortcuts ──
            JarvisCard {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Permissions", color = TextPrimary)
                    Text(
                        "These can't be granted from a normal popup — open each and enable JarvisRemote. All are needed for Vesper to actually do things.",
                        color = TextDim,
                        style = androidx.compose.material3.MaterialTheme.typography.labelSmall
                    )
                    OutlinedButton(
                        onClick = {
                            context.startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION).apply {
                                data = android.net.Uri.parse("package:${context.packageName}")
                            })
                        },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("Display over other apps  (opens apps/music!)") }
                    OutlinedButton(
                        onClick = { context.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("Notification access  (reads calls/messages)") }
                    OutlinedButton(
                        onClick = { context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("Accessibility  (for WhatsApp send)") }
                    OutlinedButton(
                        onClick = { context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
                            data = android.net.Uri.parse("package:${context.packageName}")
                        }) },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("Mic / phone / contacts / location") }
                    Text(
                        "For nearby search with the phone in your pocket, set Location to 'Allow all the time'. Android requires this choice on the app's system page.",
                        color = TextDim,
                        style = androidx.compose.material3.MaterialTheme.typography.labelSmall
                    )
                }
            }
        }
    }
}

@Composable
private fun PocketAccountCard(app: MessagingApp) {
    val context = LocalContext.current
    val inbox = remember(context) { NotificationInbox.get(context) }
    val social = remember(context) { PocketSocial(context, inbox) }
    val title = app.displayName
    val directory = remember(context) { SocialDirectory(context) }
    val scope = rememberCoroutineScope()
    var syncing by remember { mutableStateOf(false) }
    var contact by remember { mutableStateOf("") }
    var nickname by remember { mutableStateOf("") }
    var older by remember { mutableStateOf(0) }
    var result by remember { mutableStateOf("") }

    JarvisCard {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("$title on Android", color = TextPrimary)
            Text("Link $title Web on this device. Vesper saves contacts after login.", color = TextDim)
            OutlinedButton(onClick = { context.startActivity(SocialLoginActivity.intent(context, app)) }) {
                Text("Link $title Web on Android")
            }
            OutlinedButton(enabled = !syncing, onClick = {
                syncing = true
                scope.launch {
                    try {
                        result = "Saved ${AndroidSocialBrowser.sync(context, app)} $title contacts."
                    } catch (cancelled: kotlinx.coroutines.CancellationException) {
                        throw cancelled
                    } catch (error: Exception) {
                        result = error.message ?: "Contact sync failed."
                    } finally {
                        syncing = false
                    }
                }
            }) { Text(if (syncing) "Syncing in background?" else "Sync $title contacts") }
            OutlinedButton(onClick = {
                val contacts = directory.contacts(app)
                result = if (contacts.isEmpty()) "No saved web contacts yet."
                    else "${contacts.size} saved contacts\n" + contacts.take(20).joinToString("\n") {
                        if (it.username.isBlank()) it.name else "${it.name} (@${it.username})"
                    }
            }) { Text("View saved contacts") }
            OutlinedButton(onClick = {
                context.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
            }) { Text("Notification Access") }
            OutlinedTextField(
                value = contact, onValueChange = { contact = it; older = 0 },
                label = { Text("Exact chat name") }, modifier = Modifier.fillMaxWidth(), singleLine = true,
            )
            OutlinedTextField(
                value = nickname, onValueChange = { nickname = it },
                label = { Text("$title nickname") }, modifier = Modifier.fillMaxWidth(), singleLine = true,
            )
            OutlinedButton(enabled = contact.isNotBlank() && nickname.isNotBlank(), onClick = {
                result = runCatching { social.saveNickname(app, contact, nickname) }
                    .getOrElse { it.message ?: "Could not save nickname." }
            }) { Text("Save $title nickname") }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = {
                    older = 0
                    result = social.history(app, contact)
                }) { Text("Read notifications") }
                OutlinedButton(onClick = {
                    older += 4
                    result = social.history(app, contact, older)
                }) { Text("Older") }
            }
            if (result.isNotBlank()) Text(result, color = TextDim)
        }
    }
}
