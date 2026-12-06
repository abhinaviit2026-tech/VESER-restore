package com.hedremo.jarvisremote.ui.screens.history

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.navigation.NavController
import com.hedremo.jarvisremote.CommandStore
import com.hedremo.jarvisremote.ui.components.JarvisCard
import com.hedremo.jarvisremote.ui.components.BackScaffold
import com.hedremo.jarvisremote.ui.theme.JarvisCyan
import com.hedremo.jarvisremote.ui.theme.JarvisRed
import com.hedremo.jarvisremote.ui.theme.TextDim
import com.hedremo.jarvisremote.ui.theme.TextPrimary

@Composable
fun HistoryScreen(navController: NavController) {
    var items by remember { mutableStateOf(CommandStore.history.toList()) }

    BackScaffold(navController) {
        Column(modifier = Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text("COMMAND HISTORY", color = TextDim, style = androidx.compose.material3.MaterialTheme.typography.labelSmall)
                Button(
                    onClick = { CommandStore.history.clear(); items = emptyList() },
                    colors = ButtonDefaults.buttonColors(containerColor = JarvisRed)
                ) { Text("Clear") }
            }
            LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(items) { cmd ->
                    JarvisCard {
                        Column(modifier = Modifier.padding(12.dp)) {
                            Text(cmd.shortText, color = TextPrimary)
                            Text(cmd.reply, color = JarvisCyan)
                            Text(cmd.formattedTime, color = TextDim, style = androidx.compose.material3.MaterialTheme.typography.labelSmall)
                        }
                    }
                }
            }
        }
    }
}
