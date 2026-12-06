package com.hedremo.jarvisremote.ui.screens.chat

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavController
import com.hedremo.jarvisremote.ui.backgrounds.RayShaderBackground
import com.hedremo.jarvisremote.ui.components.PremiumCard
import com.hedremo.jarvisremote.ui.theme.JarvisCyan
import com.hedremo.jarvisremote.ui.theme.TextDim
import com.hedremo.jarvisremote.ui.theme.TextPrimary

@Composable
fun ChatScreen(navController: NavController, useDesktop: Boolean = false) {
    val viewModel: ChatViewModel = viewModel()
    val state by viewModel.uiState.collectAsState()
    val listState = rememberLazyListState()
    val messages = if (useDesktop) state.messages.drop(1) else state.messages

    val pickFile = rememberLauncherForActivityResult(
        ActivityResultContracts.GetContent()
    ) { uri -> uri?.let { viewModel.attach(it) } }

    LaunchedEffect(messages.size) {
        if (messages.isNotEmpty()) listState.animateScrollToItem(messages.lastIndex)
    }

    Scaffold(
        containerColor = Color.Transparent
    ) { padding ->
        Box(modifier = Modifier.fillMaxSize()) {
            RayShaderBackground(modifier = Modifier.fillMaxSize())
            Column(modifier = Modifier.fillMaxSize().padding(padding)) {
                Row(modifier = Modifier.fillMaxWidth().padding(horizontal = 4.dp, vertical = 2.dp)) {
                    IconButton(onClick = { navController.popBackStack() }) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = JarvisCyan)
                    }
                    Text(if (useDesktop) "VESER on PC" else "Vesper", color = JarvisCyan, modifier = Modifier.align(Alignment.CenterVertically))
                }
                LazyColumn(
                    state = listState,
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    items(messages) { message ->
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = if (message.isUser) Arrangement.End else Arrangement.Start
                        ) {
                            PremiumCard(
                                accent = message.isUser,
                                modifier = Modifier.widthIn(max = 300.dp)
                            ) {
                                Column(modifier = Modifier.padding(12.dp)) {
                                    message.attachmentLabel?.let {
                                        Text("📎 $it", color = JarvisCyan, modifier = Modifier.padding(bottom = 4.dp))
                                    }
                                    if (message.text.isNotBlank()) Text(message.text, color = TextPrimary)
                                }
                            }
                        }
                    }
                    if (state.isTyping) {
                        item { Text("Vesper is typing…", color = JarvisCyan, modifier = Modifier.padding(8.dp)) }
                    }
                }

                // Attachment chip
                state.pendingAttachmentName?.let { name ->
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text("📎 $name", color = JarvisCyan, modifier = Modifier.weight(1f))
                        IconButton(onClick = { viewModel.clearAttachment() }) {
                            Icon(Icons.Filled.Close, contentDescription = "Remove", tint = TextDim)
                        }
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth().padding(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp)
                ) {
                    if (!useDesktop) {
                        IconButton(onClick = { pickFile.launch("*/*") }) {
                            Icon(Icons.Filled.Add, contentDescription = "Attach", tint = JarvisCyan)
                        }
                    }
                    OutlinedTextField(
                        value = state.input,
                        onValueChange = viewModel::onInputChange,
                        modifier = Modifier.weight(1f),
                        placeholder = { Text("Message Vesper…") },
                        colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = JarvisCyan)
                    )
                    IconButton(onClick = { viewModel.send(useDesktop) }) {
                        Icon(Icons.AutoMirrored.Filled.Send, contentDescription = "Send", tint = JarvisCyan)
                    }
                }
            }
        }
    }
}
