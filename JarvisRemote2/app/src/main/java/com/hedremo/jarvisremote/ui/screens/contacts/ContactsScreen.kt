package com.hedremo.jarvisremote.ui.screens.contacts

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavController
import com.hedremo.jarvisremote.ui.components.BackScaffold
import com.hedremo.jarvisremote.ui.components.JarvisCard
import com.hedremo.jarvisremote.ui.theme.JarvisCyan
import com.hedremo.jarvisremote.ui.theme.JarvisRed
import com.hedremo.jarvisremote.ui.theme.TextDim
import com.hedremo.jarvisremote.ui.theme.TextPrimary

@Composable
fun ContactsScreen(navController: NavController) {
    val viewModel: ContactsViewModel = viewModel()
    val state by viewModel.uiState.collectAsState()

    BackScaffold(navController) {
        Column(modifier = Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("VESPER CONTACTS", color = TextDim, style = androidx.compose.material3.MaterialTheme.typography.labelSmall)
            Text(
                "Save people here so Vesper can call them by name (\"call Mom\").",
                color = TextDim,
                style = androidx.compose.material3.MaterialTheme.typography.labelSmall
            )

            JarvisCard {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = state.nameInput,
                        onValueChange = viewModel::onNameChange,
                        label = { Text("Name") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                        colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = JarvisCyan)
                    )
                    OutlinedTextField(
                        value = state.numberInput,
                        onValueChange = viewModel::onNumberChange,
                        label = { Text("Phone number") },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                        modifier = Modifier.fillMaxWidth(),
                        colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = JarvisCyan)
                    )
                    Button(
                        onClick = { viewModel.save() },
                        modifier = Modifier.fillMaxWidth(),
                        colors = ButtonDefaults.buttonColors(containerColor = JarvisCyan)
                    ) { Text("Save contact") }
                    state.status?.let { Text(it, color = TextDim) }
                }
            }

            LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(state.contacts) { c ->
                    JarvisCard {
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Column {
                                Text(c.name, color = TextPrimary)
                                Text(c.number, color = TextDim)
                            }
                            IconButton(onClick = { viewModel.delete(c.name) }) {
                                Icon(Icons.Filled.Delete, contentDescription = "Delete", tint = JarvisRed)
                            }
                        }
                    }
                }
            }
        }
    }
}
