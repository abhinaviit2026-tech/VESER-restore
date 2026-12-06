package com.hedremo.jarvisremote.ui.screens.music

import android.widget.Toast
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavController
import com.hedremo.jarvisremote.ui.components.BackScaffold
import com.hedremo.jarvisremote.ui.components.JarvisCard
import com.hedremo.jarvisremote.ui.theme.JarvisCyan
import com.hedremo.jarvisremote.ui.theme.TextDim

@Composable
fun MusicScreen(navController: NavController) {
    val viewModel: MusicViewModel = viewModel()
    val state by viewModel.uiState.collectAsState()
    val context = LocalContext.current

    LaunchedEffect(state.lastResult) {
        state.lastResult?.let { Toast.makeText(context, it, Toast.LENGTH_SHORT).show() }
    }

    BackScaffold(navController) {
        Column(modifier = Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            Text("MUSIC CONTROL", color = TextDim, style = androidx.compose.material3.MaterialTheme.typography.labelSmall)

            OutlinedTextField(
                value = state.songQuery,
                onValueChange = viewModel::onSongQueryChange,
                label = { Text("Song name") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
                colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = JarvisCyan)
            )
            Button(
                onClick = { viewModel.playSong() },
                modifier = Modifier.fillMaxWidth(),
                colors = ButtonDefaults.buttonColors(containerColor = JarvisCyan)
            ) { Text("PLAY") }

            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
                Button(onClick = { viewModel.previous() }) { Text("⏮") }
                Button(onClick = { viewModel.playPause() }) { Text("⏯") }
                Button(onClick = { viewModel.next() }) { Text("⏭") }
            }

            JarvisCard {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("Volume: ${state.volume.toInt()}%", color = TextDim)
                    Slider(
                        value = state.volume,
                        onValueChange = viewModel::onVolumeChange,
                        valueRange = 0f..100f,
                        colors = SliderDefaults.colors(thumbColor = JarvisCyan, activeTrackColor = JarvisCyan)
                    )
                }
            }

            Text("MOOD", color = TextDim, style = androidx.compose.material3.MaterialTheme.typography.labelSmall)
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(moods) { mood ->
                    AssistChip(onClick = { viewModel.selectMood(mood) }, label = { Text(mood) })
                }
            }
        }
    }
}
