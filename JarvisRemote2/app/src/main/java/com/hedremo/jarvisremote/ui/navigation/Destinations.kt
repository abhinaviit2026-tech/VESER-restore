package com.hedremo.jarvisremote.ui.navigation

sealed class Destination(val route: String) {
    object Home : Destination("home")
    object Voice : Destination("voice")
    object Chat : Destination("chat")
    object PcChat : Destination("pc_chat")
    object Apps : Destination("apps")
    object Music : Destination("music")
    object Connection : Destination("connection")
    object History : Destination("history")
    object Settings : Destination("settings")
    object PcRemoteHub : Destination("pc_remote_hub")
    object Contacts : Destination("contacts")
    object Schedule : Destination("schedule")
    object Cowork : Destination("cowork")
    object Plan : Destination("plan")
}

data class BottomNavItem(val destination: Destination, val label: String, val emoji: String)

val bottomNavItems = listOf(
    BottomNavItem(Destination.Home, "Vesper", "◉"),
    BottomNavItem(Destination.Chat, "Chat", "💬"),
    BottomNavItem(Destination.PcRemoteHub, "PC", "🖥"),
    BottomNavItem(Destination.Apps, "Apps", "📱"),
)
