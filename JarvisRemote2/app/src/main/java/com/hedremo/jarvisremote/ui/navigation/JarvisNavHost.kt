package com.hedremo.jarvisremote.ui.navigation

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.navigation.NavHostController
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import com.hedremo.jarvisremote.ui.screens.apps.AppsScreen
import com.hedremo.jarvisremote.ui.screens.chat.ChatScreen
import com.hedremo.jarvisremote.ui.screens.connection.ConnectionScreen
import com.hedremo.jarvisremote.ui.screens.contacts.ContactsScreen
import com.hedremo.jarvisremote.ui.screens.history.HistoryScreen
import com.hedremo.jarvisremote.ui.screens.home.HomeScreen
import com.hedremo.jarvisremote.ui.screens.home.HomeWebViewCache
import com.hedremo.jarvisremote.ui.screens.music.MusicScreen
import com.hedremo.jarvisremote.ui.screens.pcremote.PcRemoteHubScreen
import com.hedremo.jarvisremote.ui.screens.settings.SettingsScreen
import com.hedremo.jarvisremote.ui.screens.voice.VoiceScreen

@Composable
fun JarvisNavHost(
    onOpenSwiggy: () -> Unit,
    navController: NavHostController = rememberNavController(),
) {
    val homeView = remember { HomeWebViewCache() }
    DisposableEffect(homeView) { onDispose { homeView.destroy() } }
    NavHost(
        navController = navController,
        startDestination = Destination.Home.route,
        enterTransition = { EnterTransition.None },
        exitTransition = { ExitTransition.None },
    ) {
        composable(Destination.Home.route) { HomeScreen(navController, homeView) }
        composable(Destination.Voice.route) { VoiceScreen(navController) }
        composable(Destination.Chat.route) { ChatScreen(navController) }
        composable(Destination.PcChat.route) { ChatScreen(navController, useDesktop = true) }
        composable(Destination.Apps.route) { AppsScreen(navController) }
        composable(Destination.Music.route) { MusicScreen(navController) }
        composable(Destination.Connection.route) { ConnectionScreen(navController) }
        composable(Destination.History.route) { HistoryScreen(navController) }
        composable(Destination.Settings.route) { SettingsScreen(navController) }
        composable(Destination.PcRemoteHub.route) { PcRemoteHubScreen(navController, onOpenSwiggy) }
        composable(Destination.Contacts.route) { ContactsScreen(navController) }
        composable(Destination.Schedule.route) { HomeScreen(navController, remember { HomeWebViewCache() }.also { cache ->
            DisposableEffect(cache) { onDispose { cache.destroy() } }
        }) }
        composable(Destination.Cowork.route) { HomeScreen(navController, remember { HomeWebViewCache() }.also { cache ->
            DisposableEffect(cache) { onDispose { cache.destroy() } }
        }) }
        composable(Destination.Plan.route) { HomeScreen(navController, remember { HomeWebViewCache() }.also { cache ->
            DisposableEffect(cache) { onDispose { cache.destroy() } }
        }) }
    }
}
